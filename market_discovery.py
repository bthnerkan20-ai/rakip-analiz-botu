from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
import math
import os
import re
import shutil
import sys
import threading
import time
from urllib.parse import quote_plus, urljoin, urlparse

import numpy as np
import pandas as pd
import requests
from lxml import html as lhtml
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from scraper import (
    CLOUD_WAF_403_HINT,
    HEADERS,
    find_system_chromium,
    get_configured_proxy,
    get_playwright_proxy,
    get_requests_proxies,
    launch_chromium,
)
from trendyol_integration import (
    RESULT_COLUMNS,
    TRENDYOL_CIRCUIT_BREAKER,
    CircuitBreaker,
    TTLCache,
    parse_rating_value,
    parse_review_count,
    parse_tr_price,
    parse_tr_price_pair,
)

logger = logging.getLogger("marjmetrik.discovery")

DEFAULT_PLATFORM_TIMEOUT = 30.0
DEFAULT_TOTAL_TIMEOUT = 45.0
REQUEST_TIMEOUT = (6, 12)  # (connect_timeout, read_timeout) saniye
PLAYWRIGHT_LAUNCH_TIMEOUT_MS = 12000
PLAYWRIGHT_ELEMENT_TIMEOUT_MS = 3500

SUPPORTED_PLATFORMS = ["Trendyol", "Hepsiburada", "Amazon TR", "N11"]

SORT_OPTIONS = {
    "Önerilen": "relevance",
    "En Çok Satan": "bestseller",
    "Fiyat: Artan": "price_asc",
    "Yüksek Puan": "rating",
}

N11_CIRCUIT_BREAKER = CircuitBreaker(cooldown_sec=900.0)
HB_CIRCUIT_BREAKER = CircuitBreaker(cooldown_sec=900.0)
SEARCH_RESULT_CACHE = TTLCache(ttl_sec=300.0, max_size=256)

# Geriye dönük uyumlu yardımcılar
_parse_int_count = parse_review_count
_parse_rating = parse_rating_value


class AccessRestrictedError(RuntimeError):
    """HTTP 403/429 veya Cloudflare/WAF/CAPTCHA erişim kısıtlamasını temsil eder."""

    def __init__(self, message: str, status_code: int | None = None, provider: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.provider = provider


class EmptyResultsError(RuntimeError):
    """Arama sayfası normal yüklendi ancak gerçekten 0 sonuç döndü."""


class ParseError(RuntimeError):
    """Sayfa HTTP 200 döndü ancak beklenen HTML/JSON ürün yapısı ayrıştırılamadı."""


class NotConfiguredError(RuntimeError):
    """Resmi API anahtarı veya yapılandırma eksik olduğunda fırlatılır."""


class MarketplaceHttpError(RuntimeError):
    """Beklenmeyen HTTP durum kodu veya yönlendirme hatasını temsil eder."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _classify_request_exception(exc: Exception, platform: str, url: str) -> Exception:
    host = urlparse(url).netloc or url
    if isinstance(exc, requests.exceptions.SSLError):
        return ConnectionError(f"{platform} SSL/TLS hatası ({host}): {exc}")
    if isinstance(exc, requests.exceptions.TooManyRedirects):
        return MarketplaceHttpError(f"{platform} aşırı yönlendirme hatası ({host}): {exc}")
    if isinstance(exc, requests.exceptions.Timeout):
        return TimeoutError(f"{platform} istek zaman aşımına uğradı ({host}).")
    if isinstance(exc, requests.exceptions.ConnectionError):
        msg = str(exc)
        if "NameResolutionError" in msg or "getaddrinfo failed" in msg:
            return ConnectionError(f"{platform} DNS çözümleme hatası ({host} çözümlenemedi)")
        return ConnectionError(f"{platform} ağ bağlantı hatası ({host}): {msg[:120]}")
    return MarketplaceHttpError(f"{platform} HTTP istek hatası ({host}): {exc}")


def _is_access_challenge(resp: requests.Response) -> tuple[bool, str]:
    server = (resp.headers.get("Server") or "").lower()
    cf_mitigated = (resp.headers.get("cf-mitigated") or "").lower()
    body_head = (resp.text or "")[:2000].lower()
    is_cf = (
        "cloudflare" in server
        or bool(cf_mitigated)
        or "just a moment" in body_head
        or "cf-browser-verification" in body_head
        or "attention required! | cloudflare" in body_head
    )
    if resp.status_code == 429:
        return True, "Cloudflare/Rate-Limit" if is_cf else "Rate-Limit"
    if resp.status_code == 403:
        return True, "Cloudflare" if is_cf else "WAF/Erişim Kısıtlaması"
    if is_cf and ("just a moment" in body_head or cf_mitigated == "challenge" or "attention required! | cloudflare" in body_head):
        return True, "Cloudflare"
    if "verify you are human" in body_head or ("captcha" in body_head and len(resp.text or "") < 25000):
        return True, "CAPTCHA"
    return False, ""


def _http_get_with_retry(
    url: str,
    headers: dict,
    deadline: float,
    platform: str,
    circuit_breaker: CircuitBreaker | None = None,
    breaker_key: str | None = None,
    max_retries: int = 2,
) -> requests.Response:
    """
    Timeout korumalı HTTP GET:
    - 403/429 veya challenge durumunda RETRY YAPMAZ ve circuit breaker'ı açar.
    - Yalnızca 5xx ve geçici timeout durumlarında sınırlı üstel bekleme (backoff) ile tekrar dener.
    """
    if circuit_breaker is not None and breaker_key:
        opened, info = circuit_breaker.is_open(breaker_key)
        if opened:
            code = info.get("status_code", 403) if info else 403
            prov = info.get("reason", "Erişim Kısıtlaması") if info else "Erişim Kısıtlaması"
            raise AccessRestrictedError(
                f"{platform} erişim kısıtlaması (HTTP {code} — {prov}): devre kesici aktif.",
                status_code=code,
                provider=prov,
            )

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        rem = deadline - time.monotonic()
        if rem <= 1.0:
            raise last_exc or TimeoutError(f"{platform} istek zaman aşımına uğradı.")
        timeout_pair = (min(REQUEST_TIMEOUT[0], rem), min(REQUEST_TIMEOUT[1], rem))
        try:
            resp = requests.get(
                url,
                headers=headers,
                proxies=get_requests_proxies(),
                timeout=timeout_pair,
                allow_redirects=True,
            )
            restricted, provider = _is_access_challenge(resp)
            if restricted:
                if circuit_breaker is not None and breaker_key:
                    circuit_breaker.trip(breaker_key, resp.status_code, provider)
                return resp
            if resp.status_code >= 500 and attempt < max_retries:
                backoff = min(0.6 * (2 ** attempt), max(0.0, deadline - time.monotonic() - 1.5))
                if backoff > 0.1:
                    time.sleep(backoff)
                    continue
            return resp
        except requests.exceptions.Timeout as exc:
            last_exc = _classify_request_exception(exc, platform, url)
            if attempt < max_retries:
                backoff = min(0.6 * (2 ** attempt), max(0.0, deadline - time.monotonic() - 1.5))
                if backoff > 0.1:
                    time.sleep(backoff)
                    continue
            raise last_exc from exc
        except requests.exceptions.RequestException as exc:
            raise _classify_request_exception(exc, platform, url) from exc

    raise last_exc or TimeoutError(f"{platform} isteği tamamlanamadı.")


def canonicalize_url(url: str, platform: str = "") -> str:
    """Ürün URL'sini temiz ve veritabanı dostu (<=500 karakter) hale getirir."""
    if not url:
        return ""
    u = str(url).strip()
    if u.startswith("//"):
        u = "https:" + u
    p_low = (platform or u).lower()

    if "amazon." in u.lower() or "amazon" in p_low:
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", u, re.IGNORECASE)
        if m:
            return f"https://www.amazon.com.tr/dp/{m.group(1).upper()}"

    parsed = urlparse(u)
    if not parsed.netloc:
        return ""
    clean = f"{parsed.scheme or 'https'}://{parsed.netloc}{parsed.path}".rstrip("/")
    if "trendyol" in p_low:
        m_merch = re.search(r"merchantId=(\d+)", u)
        if m_merch:
            clean = f"{clean}?merchantId={m_merch.group(1)}"
    return clean[:500]


def extract_url_key(url: str) -> str:
    """Farklı query parametrelerine rağmen aynı ürünü yakalamak için platform anahtarı üretir."""
    if not url:
        return ""
    u = str(url).strip().lower()
    if "trendyol" in u:
        m = re.search(r"-p-(\d+)", u)
        if m:
            return f"ty:{m.group(1)}"
    if "hepsiburada" in u:
        m = re.search(r"-p[m]?-([a-z0-9]+)", u)
        if m:
            return f"hb:{m.group(1)}"
    if "amazon." in u:
        m = re.search(r"/(?:dp|gp/product)/([a-z0-9]{10})", u)
        if m:
            return f"amz:{m.group(1)}"
    if "n11.com" in u:
        parsed = urlparse(u)
        return f"n11:{parsed.path.rstrip('/')}"
    parsed = urlparse(u)
    return f"{parsed.netloc}{parsed.path.rstrip('/')}"


def _make_item(
    platform: str,
    rank: int,
    name: str,
    url: str,
    price=None,
    seller: str = "",
    rating=None,
    review_count=None,
    is_sponsored: bool = False,
    brand: str = "",
    original_price=None,
    image_url: str = "",
    source_label: str | None = None,
    imported_at: str | None = None,
) -> dict:
    parsed_price, inferred_orig = parse_tr_price_pair(price)
    parsed_orig = parse_tr_price(original_price) if original_price is not None else inferred_orig
    if parsed_orig is not None and parsed_price is not None and parsed_orig <= parsed_price:
        parsed_orig = None

    clean_brand = re.sub(r"\s+", " ", str(brand or "")).strip()[:100] or None
    clean_seller = re.sub(r"\s+", " ", str(seller or "")).strip()[:120] or None
    clean_img = str(image_url or "").strip()[:500] or None

    return {
        "platform": platform,
        "rank": int(rank),
        "name": re.sub(r"\s+", " ", str(name or "")).strip()[:250],
        "brand": clean_brand,
        "seller": clean_seller,
        "price": parsed_price,
        "original_price": parsed_orig,
        "rating": parse_rating_value(rating),
        "review_count": parse_review_count(review_count),
        "url": canonicalize_url(url, platform),
        "image_url": clean_img,
        "is_sponsored": bool(is_sponsored),
        "source_label": source_label or platform,
        "imported_at": imported_at,
    }


def _normalize_and_filter_items(items: list[dict], limit: int, platform: str = "") -> tuple[list[dict], dict]:
    """
    Ham ürün listesini kalite süzgecinden geçirir (geçersiz/sıfır fiyat, eksik link/ad eleme)
    ve URL bazlı tekilleştirme uygular; tüm sayaçları tutarlı biçimde döndürür.
    """
    found_raw = len(items)
    seen = set()
    clean = []
    deduped = 0
    dropped = 0
    dropped_reasons: dict[str, int] = {}

    for it in items:
        url = str(it.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            dropped += 1
            dropped_reasons["url_eksik"] = dropped_reasons.get("url_eksik", 0) + 1
            continue
        name = str(it.get("name") or "").strip()
        if not name:
            dropped += 1
            dropped_reasons["ad_eksik"] = dropped_reasons.get("ad_eksik", 0) + 1
            continue
        price = it.get("price")
        if price is None or not isinstance(price, (int, float)) or price <= 0:
            dropped += 1
            dropped_reasons["fiyat_gecersiz"] = dropped_reasons.get("fiyat_gecersiz", 0) + 1
            logger.info("[%s] Geçersiz/eksik fiyat nedeniyle elendi: %s", platform, name[:60])
            continue

        key = extract_url_key(url) or url
        if key in seen:
            deduped += 1
            continue
        seen.add(key)

        if len(clean) >= limit:
            # Limit üstü kırpma (hata değil, limit seçimi)
            continue

        item_copy = dict(it)
        item_copy["rank"] = len(clean) + 1
        clean.append(item_copy)

    stats = {
        "found_raw": found_raw,
        "shown": len(clean),
        "deduped": deduped,
        "dropped": dropped,
        "dropped_reasons": dropped_reasons,
    }
    return clean, stats


def _dedupe_items(items: list[dict], limit: int) -> list[dict]:
    clean, _ = _normalize_and_filter_items(items, limit)
    return clean


def _remaining_ms(deadline: float, cap_ms: int = 20000, floor_ms: int = 1500) -> int:
    rem = int((deadline - time.monotonic()) * 1000)
    if rem <= 0:
        return 0
    return max(floor_ms, min(cap_ms, rem))


def _format_stats_message(stats: dict, cached: bool = False) -> str:
    shown = stats.get("shown", 0)
    raw = stats.get("found_raw", shown)
    deduped = stats.get("deduped", 0)
    dropped = stats.get("dropped", 0)
    reasons = stats.get("dropped_reasons") or {}

    parts = [f"bulundu: {raw}", f"gösterilen: {shown}"]
    if deduped > 0:
        parts.append(f"tekrar: {deduped}")
    if dropped > 0:
        r_txt = ", ".join(f"{k}:{v}" for k, v in reasons.items())
        parts.append(f"elenen: {dropped} ({r_txt})" if r_txt else f"elenen: {dropped}")
    msg = " / ".join(parts)
    return f"{msg} [önbellek]" if cached else msg


# ==================== TRENDYOL ARAMA ====================
def _parse_trendyol_json_products(products: list, limit: int) -> list[dict]:
    items = []
    for idx, prod in enumerate(products, start=1):
        if not isinstance(prod, dict):
            continue
        raw_url = prod.get("url", "")
        full_url = urljoin("https://www.trendyol.com", raw_url) if raw_url else ""
        brand_obj = prod.get("brand") or {}
        brand_name = brand_obj.get("name", "") if isinstance(brand_obj, dict) else str(brand_obj or "")
        raw_name = str(prod.get("name") or "").strip()
        full_name = f"{brand_name} {raw_name}".strip() if (brand_name and brand_name.lower() not in raw_name.lower()) else raw_name

        price_obj = prod.get("price") or {}
        if isinstance(price_obj, dict):
            price_val = price_obj.get("discountedPrice") or price_obj.get("sellingPrice") or price_obj.get("originalPrice")
            orig_val = price_obj.get("originalPrice")
        else:
            price_val, orig_val = price_obj, None

        rating_obj = prod.get("ratingScore") or {}
        rating = rating_obj.get("averageRating") if isinstance(rating_obj, dict) else None
        rev_cnt = (
            (rating_obj.get("totalCount") or rating_obj.get("totalRatingCount"))
            if isinstance(rating_obj, dict)
            else None
        )

        seller_name = prod.get("merchantName") or brand_name or ""
        is_spon = bool(prod.get("isSponsored") or prod.get("advert") or prod.get("adId") or (prod.get("cpcInfo") is not None))

        items.append(
            _make_item(
                platform="Trendyol",
                rank=idx,
                name=full_name,
                url=full_url,
                price=price_val,
                original_price=orig_val,
                brand=brand_name,
                seller=seller_name,
                rating=rating,
                review_count=rev_cnt,
                is_sponsored=is_spon,
            )
        )
    return _dedupe_items(items, limit)


def _parse_trendyol_html(html: str, limit: int) -> list[dict]:
    """HTTP 200 dönen Trendyol arama HTML yanıtından gömülü durum veya JSON-LD verisini ayrıştırır."""
    if not html:
        return []

    m_state = re.search(r"window\.__SEARCH_APP_INITIAL_STATE__\s*=\s*(\{.*?\});\s*</script>", html, re.DOTALL)
    if m_state:
        try:
            state = json.loads(m_state.group(1))
            prods = state.get("products") or (state.get("result") or {}).get("products") or []
            parsed = _parse_trendyol_json_products(prods, limit)
            if parsed:
                return parsed
        except (ValueError, TypeError):
            pass

    items = []
    for raw_ld in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(raw_ld.strip())
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("@type") == "ItemList":
                for elem in node.get("itemListElement", []):
                    prod = elem.get("item", elem) if isinstance(elem, dict) else {}
                    if not isinstance(prod, dict):
                        continue
                    offers = prod.get("offers") or {}
                    if isinstance(offers, list) and offers:
                        offers = offers[0]
                    price = offers.get("price") if isinstance(offers, dict) else None
                    agg = prod.get("aggregateRating") or {}
                    brand_name = (prod.get("brand") or {}).get("name", "") if isinstance(prod.get("brand"), dict) else ""
                    items.append(
                        _make_item(
                            platform="Trendyol",
                            rank=len(items) + 1,
                            name=prod.get("name", ""),
                            url=urljoin("https://www.trendyol.com", str(prod.get("url", ""))),
                            price=price,
                            brand=brand_name,
                            seller=brand_name,
                            rating=agg.get("ratingValue") if isinstance(agg, dict) else None,
                            review_count=(agg.get("reviewCount") or agg.get("ratingCount")) if isinstance(agg, dict) else None,
                            is_sponsored=False,
                        )
                    )
    return _dedupe_items(items, limit)


def search_trendyol(
    keyword: str,
    limit: int = 15,
    sort_by: str = "relevance",
    timeout_sec: float = DEFAULT_PLATFORM_TIMEOUT,
    circuit_breaker=TRENDYOL_CIRCUIT_BREAKER,
) -> dict:
    """
    Trendyol arama verisini yalnızca standart HTTP istekleriyle ve makul zaman aşımıyla çeker.
    403/429 veya Cloudflare erişim kısıtlaması varsa korumayı aşmaya çalışmaz,
    retry yapmaz (circuit breaker açılır) ve `blocked` durumunu açıkça raporlar.
    """
    if circuit_breaker is not None:
        opened, info = circuit_breaker.is_open("trendyol:search")
        if opened:
            code = info.get("status_code", 403) if info else 403
            prov = info.get("reason", "Cloudflare") if info else "Cloudflare"
            raise AccessRestrictedError(
                f"Trendyol erişim kısıtlaması (HTTP {code} — {prov}): "
                "Erişim kısıtlı; manuel link, arama sayfası aktarımı, CSV veya resmi API kullanın.",
                status_code=code,
                provider=prov,
            )

    deadline = time.monotonic() + max(5.0, float(timeout_sec))
    q = quote_plus(keyword.strip())
    sst_map = {
        "relevance": "",
        "bestseller": "BEST_SELLER",
        "price_asc": "PRICE_BY_ASC",
        "rating": "MOST_RATED",
    }
    sst = sst_map.get(sort_by, "")
    sst_param = f"&sst={sst}" if sst else ""

    api_url = (
        "https://apigw.trendyol.com/discovery-web-searchgw-service/v2/api/infinite-scroll/sr"
        f"?q={q}&pi=1&culture=tr-TR&userGenderId=1&pId=0&isLegalRequirementConfirmed=false"
        f"&searchStrategyType=DEFAULT&productStampType=TypeA&scoringAlgorithmId=2"
        f"&fixSlotProductAdsIncluded=true{sst_param}"
    )
    search_html_url = f"https://www.trendyol.com/sr?q={q}{sst_param}"

    api_headers = {**HEADERS, "Origin": "https://www.trendyol.com", "Referer": search_html_url}
    html_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }

    last_error: Exception | None = None

    # 1) API uç noktası (403'te retry yok)
    api_blocked = bool(circuit_breaker and circuit_breaker.is_open("trendyol:search_api")[0])
    if not api_blocked:
        try:
            resp = _http_get_with_retry(
                api_url,
                headers=api_headers,
                deadline=deadline,
                platform="Trendyol",
                circuit_breaker=circuit_breaker,
                breaker_key="trendyol:search_api",
                max_retries=1,
            )
            restricted, provider = _is_access_challenge(resp)
            if restricted:
                last_error = AccessRestrictedError(
                    f"Trendyol erişim kısıtlaması (HTTP {resp.status_code} — {provider}): arama API kapalı.",
                    status_code=resp.status_code,
                    provider=provider,
                )
            elif resp.status_code == 200:
                payload = resp.json()
                products = (payload.get("result") or {}).get("products") or []
                raw_items = _parse_trendyol_json_products(products, max(limit, len(products)))
                clean, stats = _normalize_and_filter_items(raw_items, limit, "Trendyol")
                if clean:
                    return {"status": "ok", "items": clean, "stats": stats, "message": _format_stats_message(stats)}
            else:
                last_error = MarketplaceHttpError(f"Trendyol API HTTP {resp.status_code}", status_code=resp.status_code)
        except Exception as exc:
            last_error = exc

    # 2) Standart arama HTML (403'te retry yok, koruma aşma yok)
    try:
        resp_html = _http_get_with_retry(
            search_html_url,
            headers=html_headers,
            deadline=deadline,
            platform="Trendyol",
            circuit_breaker=circuit_breaker,
            breaker_key="trendyol:search",
            max_retries=1,
        )
        restricted, provider = _is_access_challenge(resp_html)
        if restricted:
            if circuit_breaker is not None:
                circuit_breaker.trip("trendyol:search", resp_html.status_code, provider)
            raise AccessRestrictedError(
                f"Trendyol erişim kısıtlaması (HTTP {resp_html.status_code} — {provider}): "
                "Erişim kısıtlı; manuel link, arama sayfası aktarımı, CSV veya resmi API kullanın.",
                status_code=resp_html.status_code,
                provider=provider,
            )
        if resp_html.status_code == 200:
            raw_items = _parse_trendyol_html(resp_html.text, limit * 2)
            clean, stats = _normalize_and_filter_items(raw_items, limit, "Trendyol")
            if clean:
                return {"status": "ok", "items": clean, "stats": stats, "message": _format_stats_message(stats)}
            low = resp_html.text.lower()
            if any(k in low for k in ["sonuç bulunamadı", "ürün bulunamadı"]):
                raise EmptyResultsError("Trendyol aramasında eşleşen ürün bulunamadı.")
            raise ParseError("Trendyol sayfası HTTP 200 döndü ancak ürün yapısı ayrıştırılamadı.")
        raise MarketplaceHttpError(f"Trendyol arama sayfası HTTP {resp_html.status_code}", status_code=resp_html.status_code)
    except (AccessRestrictedError, EmptyResultsError, ParseError, MarketplaceHttpError):
        raise
    except Exception as exc:
        raise (last_error if isinstance(last_error, AccessRestrictedError) else exc) from exc


# ==================== HEPSİBURADA ARAMA (YEREL CHROME + BULUT HEADLESS/HTTP FALLBACK) ====================
def _can_use_local_chrome() -> bool:
    """Yerel masaüstü Chrome kullanılabiliyorsa True; headless Linux bulut ortamında False döner."""
    if os.getenv("HEPSIBURADA_HEADLESS", "").strip().lower() in ("1", "true", "yes"):
        return False
    if sys.platform == "win32":
        return True
    if sys.platform == "darwin":
        return os.path.exists("/Applications/Google Chrome.app")
    has_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
    has_chrome = bool(shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chromium"))
    return has_display and has_chrome


def _parse_hepsiburada_html(html_text: str) -> list[dict]:
    """HTTP 200 dönen Hepsiburada HTML yanıtından JSON-LD veya lxml DOM ile ürün ayrıştırır."""
    if not html_text:
        return []

    items = []
    # 1) JSON-LD ItemList / Product
    for raw_ld in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_text, re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(raw_ld.strip())
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("@type") == "ItemList":
                for idx, elem in enumerate(node.get("itemListElement", []), start=1):
                    prod = elem.get("item", elem) if isinstance(elem, dict) else {}
                    if not isinstance(prod, dict):
                        continue
                    raw_url = str(prod.get("url") or "").strip()
                    if not raw_url:
                        continue
                    offers = prod.get("offers") or {}
                    if isinstance(offers, list) and offers:
                        offers = offers[0]
                    price = parse_tr_price(offers.get("price") or offers.get("lowPrice")) if isinstance(offers, dict) else None
                    brand_obj = prod.get("brand") or {}
                    brand = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else str(brand_obj or "").strip()
                    agg = prod.get("aggregateRating") or {}
                    rating = parse_rating_value(agg.get("ratingValue")) if isinstance(agg, dict) else None
                    rev_cnt = parse_review_count(agg.get("reviewCount") or agg.get("ratingCount")) if isinstance(agg, dict) else None
                    img = prod.get("image")
                    if isinstance(img, list) and img:
                        img = img[0]
                    items.append(
                        _make_item(
                            platform="Hepsiburada",
                            rank=idx,
                            name=str(prod.get("name") or "").strip(),
                            url=urljoin("https://www.hepsiburada.com", raw_url),
                            price=price,
                            brand=brand,
                            seller=brand,
                            rating=rating,
                            review_count=rev_cnt,
                            image_url=str(img or ""),
                        )
                    )
    if items:
        return items

    # 2) lxml DOM kart yedeği
    try:
        doc = lhtml.fromstring(html_text)
        cards = doc.xpath("//li[starts-with(@id,'i')] | //*[@data-test-id='product-card-item']")
        if not cards:
            cards = doc.xpath("//a[contains(@href,'-p-') or contains(@href,'-pm-')]")
        for idx, card in enumerate(cards, start=1):
            link_el = card if card.tag == "a" else (card.xpath(".//a[contains(@href,'-p-') or contains(@href,'-pm-')]") or [None])[0]
            if link_el is None:
                continue
            href = (link_el.get("href") or "").strip()
            if not href:
                continue
            full_url = urljoin("https://www.hepsiburada.com", href)
            title_txt = " ".join(card.xpath(".//*[@data-test-id='product-card-name']//text() | .//h3//text() | .//h2//text()")).strip()
            name = title_txt or (link_el.get("title") or "").strip()
            full_txt = " ".join(t.strip() for t in card.itertext() if t.strip())
            tl_matches = re.findall(r"(?:₺\s*)?\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*(?:TL|₺)", full_txt, re.IGNORECASE)
            cur_p, orig_p = parse_tr_price_pair(" ".join(tl_matches[:2])) if tl_matches else (None, None)
            m_rc = re.search(r"\((\d[\d.]*)\)", full_txt)
            rev_cnt = parse_review_count(m_rc.group(1)) if m_rc else None
            m_rt = re.search(r"\b([1-4][.,]\d|5[.,]0)\b", full_txt)
            rating = parse_rating_value(m_rt.group(1)) if m_rt else None
            imgs = card.xpath(".//img/@src | .//img/@data-src")
            img_url = next((str(im).strip() for im in imgs if str(im).strip().startswith("http")), "")
            items.append(
                _make_item(
                    platform="Hepsiburada",
                    rank=idx,
                    name=name,
                    url=full_url,
                    price=cur_p,
                    original_price=orig_p,
                    rating=rating,
                    review_count=rev_cnt,
                    image_url=img_url,
                    is_sponsored=("reklam" in full_txt.lower() or "sponsorlu" in full_txt.lower()),
                )
            )
    except Exception as exc:
        logger.warning("[Hepsiburada] HTTP DOM ayrıştırma hatası: %s", exc)
    return items


def _fetch_hepsiburada_http_fallback(
    search_url: str,
    limit: int,
    deadline: float,
    circuit_breaker=HB_CIRCUIT_BREAKER,
) -> dict:
    """Tarayıcı kullanılamadığında veya bulutta standart HTTP + JSON-LD/DOM yedeğini dener."""
    hb_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }
    resp = _http_get_with_retry(
        search_url,
        headers=hb_headers,
        deadline=deadline,
        platform="Hepsiburada",
        circuit_breaker=circuit_breaker,
        breaker_key="hepsiburada:http",
        max_retries=1,
    )
    restricted, provider = _is_access_challenge(resp)
    if restricted:
        raise AccessRestrictedError(
            f"Hepsiburada bulut/HTTP erişim kısıtlaması (HTTP {resp.status_code} — {provider}).",
            status_code=resp.status_code,
            provider=provider,
        )
    if resp.status_code != 200:
        raise MarketplaceHttpError(f"Hepsiburada HTTP {resp.status_code} yanıtı döndürdü.", status_code=resp.status_code)

    raw_items = _parse_hepsiburada_html(resp.text)
    clean, stats = _normalize_and_filter_items(raw_items, limit, "Hepsiburada")
    if clean:
        return {"status": "ok", "items": clean, "stats": stats, "message": f"{_format_stats_message(stats)} [HTTP]"}
    low = resp.text.lower()
    if any(k in low for k in ["sonuç bulunamadı", "ürün bulunamadı"]):
        raise EmptyResultsError("Hepsiburada aramasında eşleşen ürün bulunamadı.")
    raise ParseError("Hepsiburada HTTP 200 döndü ancak bulut/HTTP yedeğinde ürün kartı ayrıştırılamadı.")


def search_hepsiburada(
    keyword: str,
    limit: int = 15,
    sort_by: str = "relevance",
    timeout_sec: float = DEFAULT_PLATFORM_TIMEOUT,
    circuit_breaker=HB_CIRCUIT_BREAKER,
) -> dict:
    # Chrome kapanışına her zaman >=2.5 sn pay bırak (zombi süreç önleme)
    internal_budget = max(6.0, float(timeout_sec) - 2.5)
    deadline = time.monotonic() + internal_budget
    q = quote_plus(keyword.strip())
    sort_map = {
        "relevance": "",
        "bestseller": "&siralama=coksatan",
        "price_asc": "&siralama=artanfiyat",
        "rating": "&siralama=enyuksekpuan",
    }
    search_url = f"https://www.hepsiburada.com/ara?q={q}{sort_map.get(sort_by, '')}"

    try:
        requests.head("https://www.hepsiburada.com", headers=HEADERS, timeout=(4, 5), allow_redirects=True)
    except requests.exceptions.ConnectionError as exc:
        raise _classify_request_exception(exc, "Hepsiburada", search_url) from exc
    except requests.exceptions.Timeout as exc:
        raise TimeoutError(f"Hepsiburada bağlantı zaman aşımı: {exc}") from exc
    except requests.exceptions.RequestException:
        pass

    nav_ms = _remaining_ms(deadline, cap_ms=20000)
    if nav_ms <= 0:
        raise TimeoutError(f"Hepsiburada zaman aşımı ({timeout_sec:.0f} sn).")

    raw_items = []
    browser = None
    context = None
    page = None
    page_status = None
    page_text_low = ""
    pw_unavailable = False
    mode_tag = "local-chrome"

    try:
        with sync_playwright() as p:
            try:
                if _can_use_local_chrome():
                    try:
                        local_kwargs = {
                            "channel": "chrome",
                            "headless": False,
                            "timeout": min(PLAYWRIGHT_LAUNCH_TIMEOUT_MS, nav_ms),
                            "args": ["--disable-blink-features=AutomationControlled", "--window-position=-2400,-2400"],
                        }
                        proxy_cfg = get_playwright_proxy()
                        if proxy_cfg:
                            local_kwargs["proxy"] = proxy_cfg
                        browser = p.chromium.launch(**local_kwargs)
                    except Exception as chrome_exc:
                        logger.info("[Hepsiburada] Yerel Chrome başlatılamadı (%s), headless Chromium deneniyor.", chrome_exc)
                        browser = None

                if browser is None:
                    mode_tag = "headless-chromium"
                    browser = launch_chromium(
                        p,
                        headless=True,
                        timeout=min(PLAYWRIGHT_LAUNCH_TIMEOUT_MS, nav_ms),
                        extra_args=["--no-sandbox", "--disable-dev-shm-usage"],
                    )

                context = browser.new_context(
                    user_agent=HEADERS["User-Agent"],
                    locale="tr-TR",
                    viewport={"width": 1366, "height": 768},
                )
                context.set_default_timeout(PLAYWRIGHT_ELEMENT_TIMEOUT_MS)
                context.set_default_navigation_timeout(nav_ms)
                page = context.new_page()

                resp = page.goto(search_url, wait_until="domcontentloaded", timeout=nav_ms)
                page_status = resp.status if resp else None
                page.wait_for_timeout(min(3000, max(500, _remaining_ms(deadline, cap_ms=3000, floor_ms=500))))

                if page_status in (403, 429):
                    raise AccessRestrictedError(
                        f"Hepsiburada erişim kısıtlaması (HTTP {page_status}, {mode_tag}).",
                        status_code=page_status,
                    )

                cards = page.locator("li[id^='i'], [data-test-id='product-card-item']")
                count = cards.count()
                for i in range(min(count, limit + 12)):
                    if time.monotonic() >= deadline:
                        break
                    card = cards.nth(i)
                    try:
                        link_el = card.locator("a[href*='-p-'], a[href*='-pm-']").first
                        href = link_el.get_attribute("href") if link_el.count() > 0 else ""
                        if not href:
                            continue
                        full_url = urljoin("https://www.hepsiburada.com", href)

                        title_el = card.locator("[data-test-id='product-card-name'], h3, h2").first
                        name = title_el.inner_text().strip() if title_el.count() > 0 else (link_el.get_attribute("title") or "").strip()

                        price = None
                        orig_price = None
                        for psel in ["[data-test-id='price-current-price']", "[data-test-id='final-price-1']", "[class*='price']"]:
                            pel = card.locator(psel).first
                            if pel.count() > 0:
                                price, orig_price = parse_tr_price_pair(pel.inner_text())
                                if price:
                                    break

                        card_txt = card.inner_text()
                        if price is None:
                            m_tl = re.findall(r"(?:₺\s*)?\d{1,3}(?:\.\d{3})*(?:,\d{2})?\s*(?:TL|₺)", card_txt)
                            if m_tl:
                                price, orig_price = parse_tr_price_pair(" ".join(m_tl[:2]))

                        rating = None
                        rev_cnt = None
                        m_rc = re.search(r"\((\d[\d.]*)\)", card_txt)
                        if m_rc:
                            rev_cnt = parse_review_count(m_rc.group(1))
                        m_rt = re.search(r"\b([1-4][.,]\d|5[.,]0)\b", card_txt)
                        if m_rt:
                            rating = parse_rating_value(m_rt.group(1))

                        img_el = card.locator("img").first
                        img_url = (img_el.get_attribute("src") or "") if img_el.count() > 0 else ""
                        is_spon = "reklam" in card_txt.lower() or "sponsorlu" in card_txt.lower()
                        raw_items.append(
                            _make_item(
                                platform="Hepsiburada",
                                rank=i + 1,
                                name=name,
                                url=full_url,
                                price=price,
                                original_price=orig_price,
                                seller="",
                                rating=rating,
                                review_count=rev_cnt,
                                image_url=img_url,
                                is_sponsored=is_spon,
                            )
                        )
                    except Exception:
                        continue

                if not raw_items:
                    try:
                        page_text_low = (page.title() + " " + page.content()[:5000]).lower()
                    except Exception:
                        page_text_low = ""
            except PlaywrightTimeoutError as exc:
                if not raw_items:
                    raise TimeoutError(f"Hepsiburada sayfa yükleme zaman aşımı ({timeout_sec:.0f} sn).") from exc
            finally:
                for obj in (page, context, browser):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass
    except (AccessRestrictedError, TimeoutError):
        raise
    except Exception as pw_exc:
        logger.warning("[Hepsiburada] Playwright çalıştırılamadı (%s), HTTP/JSON-LD yedeğine geçiliyor.", pw_exc)
        pw_unavailable = True

    clean, stats = _normalize_and_filter_items(raw_items, limit, "Hepsiburada")
    if clean:
        return {"status": "ok", "items": clean, "stats": stats, "message": _format_stats_message(stats)}

    if pw_unavailable and (deadline - time.monotonic()) > 2.0:
        return _fetch_hepsiburada_http_fallback(search_url, limit, deadline, circuit_breaker=circuit_breaker)

    if any(k in page_text_low for k in ["just a moment", "captcha", "access denied", "blocked"]):
        raise AccessRestrictedError(
            f"Hepsiburada erişim kısıtlaması ({mode_tag}, güvenlik doğrulaması).",
            status_code=page_status or 403,
        )
    if any(k in page_text_low for k in ["sonuç bulunamadı", "ürün bulunamadı"]):
        raise EmptyResultsError("Hepsiburada aramasında eşleşen ürün bulunamadı.")

    # Bulutta headless Chromium 0 kart döndürdüyse HTTP/JSON-LD yedeğini dene
    if mode_tag == "headless-chromium" and (deadline - time.monotonic()) > 2.5:
        return _fetch_hepsiburada_http_fallback(search_url, limit, deadline, circuit_breaker=circuit_breaker)

    raise ParseError("Hepsiburada sayfası yüklendi ancak ürün kartları ayrıştırılamadı.")


# ==================== AMAZON TR ARAMA ====================
AMAZON_CAPTCHA_MARKERS = (
    "validatecaptcha",
    "opfcaptcha",
    "api-services-support@amazon.com",
    "robot check",
    "enter the characters",
    "captcha",
)

_AMAZON_QUERY_STOPWORDS = {
    "ve", "ile", "icin", "için", "veya", "bir", "bu", "da", "de",
    "en", "ml", "gr", "kg", "lt", "adet",
}


def _is_amazon_captcha_html(html_text: str) -> bool:
    low = (html_text or "").lower()
    return any(marker in low for marker in AMAZON_CAPTCHA_MARKERS)


def _simplify_amazon_query(keyword: str, max_words: int = 4) -> str | None:
    raw_words = re.findall(r"[0-9A-Za-zÇĞİÖŞÜçğıöşü]+", str(keyword or ""))
    if len(raw_words) < 5:
        return None
    meaningful = [w for w in raw_words if len(w) >= 2 and w.lower() not in _AMAZON_QUERY_STOPWORDS]
    selected = meaningful[:max_words] if len(meaningful) >= 2 else raw_words[:max_words]
    simplified = " ".join(selected).strip()
    if not simplified or simplified.lower() == str(keyword or "").strip().lower():
        return None
    return simplified


def build_autosync_search_url(platform: str, keyword: str, sort_by: str = "relevance") -> str:
    """Eklenti otomatik tarama köprüsü (`mm_autosync=1`) için doğrudan pazaryeri arama URL'si üretir."""
    q = quote_plus((keyword or "").strip())
    p = (platform or "").strip()
    if p == "Amazon TR":
        sort_map = {
            "relevance": "",
            "bestseller": "&s=exact-aware-popularity-rank",
            "price_asc": "&s=price-asc-rank",
            "rating": "&s=review-rank",
        }
        return f"https://www.amazon.com.tr/s?k={q}{sort_map.get(sort_by, '')}&mm_autosync=1"
    if p == "Trendyol":
        sst_map = {
            "relevance": "",
            "bestseller": "&sst=BEST_SELLER",
            "price_asc": "&sst=PRICE_BY_ASC",
            "rating": "&sst=MOST_RATED",
        }
        return f"https://www.trendyol.com/sr?q={q}{sst_map.get(sort_by, '')}&mm_autosync=1"
    if p == "Hepsiburada":
        sort_map = {
            "relevance": "",
            "bestseller": "&siralama=coksatan",
            "price_asc": "&siralama=artanfiyat",
            "rating": "&siralama=yorumsayisi",
        }
        return f"https://www.hepsiburada.com/ara?q={q}{sort_map.get(sort_by, '')}&mm_autosync=1"
    if p == "N11":
        sort_map = {
            "relevance": "",
            "bestseller": "&srt=SALES_VOLUME",
            "price_asc": "&srt=PRICE_LOW",
            "rating": "&srt=REVIEWS",
        }
        return f"https://www.n11.com/arama?q={q}{sort_map.get(sort_by, '')}&mm_autosync=1"
    return f"https://www.google.com/search?q={q}&mm_autosync=1"


def _load_amazon_search_page(page, url: str, limit: int, deadline: float) -> tuple[list[dict], int | None, str]:
    nav_ms = _remaining_ms(deadline, cap_ms=20000)
    resp = page.goto(url, wait_until="domcontentloaded", timeout=nav_ms)
    page_status = resp.status if resp else None
    page.wait_for_timeout(min(2500, max(500, _remaining_ms(deadline, cap_ms=2500, floor_ms=500))))

    if page_status in (403, 429):
        raise AccessRestrictedError(f"Amazon TR erişim kısıtlaması (HTTP {page_status}).", status_code=page_status)

    raw_items = []
    cards = page.locator('[data-component-type="s-search-result"]')
    count = cards.count()
    for i in range(min(count, limit + 12)):
        if time.monotonic() >= deadline:
            break
        card = cards.nth(i)
        try:
            asin = (card.get_attribute("data-asin") or "").strip()
            title_el = card.locator("h2 span, h2 a span").first
            name = title_el.inner_text().strip() if title_el.count() > 0 else ""

            link_el = card.locator("h2 a, a.a-link-normal[href*='/dp/']").first
            href = link_el.get_attribute("href") if link_el.count() > 0 else ""
            if asin and len(asin) == 10:
                full_url = f"https://www.amazon.com.tr/dp/{asin}"
            elif href:
                full_url = urljoin("https://www.amazon.com.tr", href)
            else:
                continue

            price_el = card.locator(".a-price .a-offscreen").first
            price = parse_tr_price(price_el.inner_text()) if price_el.count() > 0 else None

            orig_el = card.locator(".a-price.a-text-price .a-offscreen").first
            orig_price = parse_tr_price(orig_el.inner_text()) if orig_el.count() > 0 else None

            rate_el = card.locator("span.a-icon-alt").first
            rating = parse_rating_value(rate_el.inner_text()) if rate_el.count() > 0 else None

            rc_el = card.locator("a[href*='#customerReviews'] span, span.s-underline-text").first
            rev_cnt = parse_review_count(rc_el.inner_text()) if rc_el.count() > 0 else None

            img_el = card.locator("img.s-image").first
            img_url = (img_el.get_attribute("src") or "") if img_el.count() > 0 else ""

            spon_el = card.locator(".puis-sponsored-label-text, span:has-text('Sponsorlu')").first
            is_spon = spon_el.count() > 0

            raw_items.append(
                _make_item(
                    platform="Amazon TR",
                    rank=i + 1,
                    name=name,
                    url=full_url,
                    price=price,
                    original_price=orig_price,
                    seller="Amazon.com.tr",
                    rating=rating,
                    review_count=rev_cnt,
                    image_url=img_url,
                    is_sponsored=is_spon,
                )
            )
        except Exception:
            continue

    page_text_low = ""
    if not raw_items:
        try:
            page_text_low = (page.title() + " " + page.content()[:30000]).lower()
        except Exception:
            page_text_low = ""
    return raw_items, page_status, page_text_low


def search_amazon_tr(
    keyword: str,
    limit: int = 15,
    sort_by: str = "relevance",
    timeout_sec: float = DEFAULT_PLATFORM_TIMEOUT,
) -> dict:
    internal_budget = max(6.0, float(timeout_sec) - 2.0)
    deadline = time.monotonic() + internal_budget
    q = quote_plus(keyword.strip())
    sort_map = {
        "relevance": "",
        "bestseller": "&s=exact-aware-popularity-rank",
        "price_asc": "&s=price-asc-rank",
        "rating": "&s=review-rank",
    }
    sort_param = sort_map.get(sort_by, "")
    search_url = f"https://www.amazon.com.tr/s?k={q}{sort_param}"

    try:
        requests.head(
            "https://www.amazon.com.tr",
            headers=HEADERS,
            proxies=get_requests_proxies(),
            timeout=(4, 5),
            allow_redirects=True,
        )
    except requests.exceptions.ConnectionError as exc:
        raise _classify_request_exception(exc, "Amazon TR", search_url) from exc
    except requests.exceptions.Timeout as exc:
        raise TimeoutError(f"Amazon TR bağlantı zaman aşımı: {exc}") from exc
    except requests.exceptions.RequestException:
        pass

    nav_ms = _remaining_ms(deadline, cap_ms=20000)
    if nav_ms <= 0:
        raise TimeoutError(f"Amazon TR zaman aşımı ({timeout_sec:.0f} sn).")

    raw_items = []
    browser = None
    context = None
    page = None
    page_status = None
    page_text_low = ""
    used_simplified_kw = ""

    with sync_playwright() as p:
        try:
            browser = launch_chromium(
                p,
                headless=True,
                timeout=min(PLAYWRIGHT_LAUNCH_TIMEOUT_MS, nav_ms),
                extra_args=["--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                user_agent=HEADERS["User-Agent"],
                locale="tr-TR",
                viewport={"width": 1366, "height": 768},
            )
            context.set_default_timeout(PLAYWRIGHT_ELEMENT_TIMEOUT_MS)
            context.set_default_navigation_timeout(nav_ms)
            page = context.new_page()
            page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            raw_items, page_status, page_text_low = _load_amazon_search_page(page, search_url, limit, deadline)

            if not raw_items:
                if _is_amazon_captcha_html(page_text_low):
                    raise AccessRestrictedError(
                        "Amazon TR bot/CAPTCHA koruması tespit edildi.",
                        status_code=403,
                        provider="Amazon CAPTCHA",
                    )
                simplified_kw = _simplify_amazon_query(keyword)
                if simplified_kw and (deadline - time.monotonic()) > 3.5:
                    fallback_url = f"https://www.amazon.com.tr/s?k={quote_plus(simplified_kw)}{sort_param}"
                    raw_items, page_status, page_text_low = _load_amazon_search_page(page, fallback_url, limit, deadline)
                    if raw_items:
                        used_simplified_kw = simplified_kw
        except PlaywrightTimeoutError as exc:
            if not raw_items:
                raise TimeoutError(f"Amazon TR sayfa yükleme zaman aşımı ({timeout_sec:.0f} sn).") from exc
        finally:
            for obj in (page, context, browser):
                if obj is not None:
                    try:
                        obj.close()
                    except Exception:
                        pass

    clean, stats = _normalize_and_filter_items(raw_items, limit, "Amazon TR")
    if clean:
        msg = _format_stats_message(stats)
        if used_simplified_kw:
            msg = f"{msg} [sadeleştirilmiş sorgu: '{used_simplified_kw}']"
        return {"status": "ok", "items": clean, "stats": stats, "message": msg}
    if _is_amazon_captcha_html(page_text_low):
        raise AccessRestrictedError(
            "Amazon TR bot/CAPTCHA koruması tespit edildi.",
            status_code=403,
            provider="Amazon CAPTCHA",
        )
    if any(k in page_text_low for k in ["sonuç yok", "sonuç bulunamadı", "no results for"]):
        raise EmptyResultsError("Amazon TR aramasında eşleşen ürün bulunamadı.")
    raise ParseError("Amazon TR sayfası yüklendi ancak ürün kartları ayrıştırılamadı.")


# ==================== N11 ARAMA (STANDART HTTP + JSON-LD + LXML YEDEK) ====================
def _parse_n11_html(html_text: str) -> list[dict]:
    """
    N11 arama sayfası HTML'inden ürünleri ayrıştırır:
      1) DOM haritası (div.searchResults a[href*='/urun/']) ile yorum sayısı & çift fiyat zenginleştirme
      2) Öncelik: application/ld+json @type=ItemList (20 yapılandırılmış Product)
      3) Yedek: lxml DOM kart seçicileri (div.searchResults a[href*='/urun/'], a[href*='/urun/'])
    """
    if not html_text:
        return []

    # DOM kartlarından URL -> (price, orig_price, rating, review_count, image, name) haritası çıkar
    dom_by_key: dict[str, dict] = {}
    dom_items: list[dict] = []
    try:
        doc = lhtml.fromstring(html_text)
        a_nodes = doc.xpath("//div[contains(@class,'searchResults')]//a[contains(@href,'/urun/')]")
        if not a_nodes:
            a_nodes = doc.xpath("//a[contains(@href,'/urun/')]")
        for idx, a in enumerate(a_nodes, start=1):
            href = (a.get("href") or "").strip()
            if not href:
                continue
            full_url = canonicalize_url(urljoin("https://www.n11.com", href), "N11")
            if not full_url:
                continue
            key = extract_url_key(full_url)
            txt_parts = [t.strip() for t in a.itertext() if t.strip()]
            full_txt = " | ".join(txt_parts)

            # Ad: h3 / title attribute / en uzun fiyat dışı metin
            h3_txt = " ".join(a.xpath(".//h3//text() | .//h2//text()")).strip()
            name = h3_txt or (a.get("title") or "").strip()
            if not name:
                candidates = [p for p in txt_parts if len(p) >= 12 and "TL" not in p and "KARGO" not in p.upper() and not p.startswith("(")]
                name = candidates[0] if candidates else ""

            # Fiyatlar (ör. "287,90 TL | 279,90 TL" -> cur=279.90, orig=287.90)
            tl_matches = re.findall(r"(?:₺\s*)?\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*(?:TL|₺)", full_txt, re.IGNORECASE)
            cur_p, orig_p = parse_tr_price_pair(" ".join(tl_matches[:2])) if tl_matches else (None, None)

            # Yorum sayısı "(392)"
            m_rc = re.search(r"\((\d[\d.,]*\s*(?:[bBkK]|bin)?)\)", full_txt)
            rev_cnt = parse_review_count(m_rc.group(1)) if m_rc else None

            # Puan (varsa)
            rating = None
            m_rt = re.search(r"\b([1-4][.,]\d|5[.,]0)\b", full_txt)
            if m_rt and not re.search(r"\d[.,]\d\s*(?:ML|GR|KG|LT|TL)", full_txt, re.IGNORECASE):
                rating = parse_rating_value(m_rt.group(1))

            imgs = a.xpath(".//img/@src | .//img/@data-src")
            img_url = next((str(im).strip() for im in imgs if str(im).strip().startswith("http")), "")
            is_spon = "sponsorlu" in full_txt.lower() or "reklam" in full_txt.lower()

            entry = _make_item(
                platform="N11",
                rank=idx,
                name=name,
                url=full_url,
                price=cur_p,
                original_price=orig_p,
                rating=rating,
                review_count=rev_cnt,
                image_url=img_url,
                is_sponsored=is_spon,
            )
            if key and key not in dom_by_key:
                dom_by_key[key] = entry
            dom_items.append(entry)
    except Exception as exc:
        logger.warning("[N11] DOM ön ayrıştırma hatası: %s", exc)

    # 1) Öncelik: JSON-LD ItemList (resmi yapısal veri)
    ld_items: list[dict] = []
    for raw_ld in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_text, re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(raw_ld.strip())
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "ItemList":
                continue
            for idx, elem in enumerate(node.get("itemListElement", []), start=1):
                prod = elem.get("item", elem) if isinstance(elem, dict) else {}
                if not isinstance(prod, dict):
                    continue
                raw_url = str(prod.get("url") or "").strip()
                if not raw_url:
                    continue
                full_url = canonicalize_url(urljoin("https://www.n11.com", raw_url), "N11")
                key = extract_url_key(full_url)
                dom_extra = dom_by_key.get(key) or {}

                offers = prod.get("offers") or {}
                if isinstance(offers, list) and offers:
                    offers = offers[0]
                if not isinstance(offers, dict):
                    offers = {}
                price = parse_tr_price(offers.get("price") or offers.get("lowPrice")) or dom_extra.get("price")
                orig_price = dom_extra.get("original_price")

                brand_obj = prod.get("brand") or {}
                brand = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else str(brand_obj or "").strip()
                seller_obj = offers.get("seller") or {}
                seller = str(seller_obj.get("name") or "").strip() if isinstance(seller_obj, dict) else ""

                agg = prod.get("aggregateRating") or {}
                rating = parse_rating_value(agg.get("ratingValue")) if isinstance(agg, dict) else dom_extra.get("rating")
                rev_cnt = (
                    parse_review_count(agg.get("reviewCount") or agg.get("ratingCount"))
                    if isinstance(agg, dict)
                    else None
                )
                if rev_cnt is None:
                    rev_cnt = dom_extra.get("review_count")

                img = prod.get("image")
                if isinstance(img, list) and img:
                    img = img[0]
                img_url = str(img or dom_extra.get("image_url") or "")

                ld_items.append(
                    _make_item(
                        platform="N11",
                        rank=idx,
                        name=str(prod.get("name") or dom_extra.get("name") or "").strip(),
                        url=full_url,
                        price=price,
                        original_price=orig_price,
                        brand=brand,
                        seller=seller or brand,
                        rating=rating,
                        review_count=rev_cnt,
                        image_url=img_url,
                        is_sponsored=bool(dom_extra.get("is_sponsored", False)),
                    )
                )

    return ld_items if ld_items else dom_items


def search_n11(
    keyword: str,
    limit: int = 15,
    sort_by: str = "relevance",
    timeout_sec: float = DEFAULT_PLATFORM_TIMEOUT,
    circuit_breaker=N11_CIRCUIT_BREAKER,
) -> dict:
    """
    N11 arama sonuçlarını standart HTTP + JSON-LD ItemList + lxml DOM yedeği ile çeker.
    Sonucu net sınıflar: ok | empty | blocked | parse_error | error.
    """
    deadline = time.monotonic() + max(5.0, float(timeout_sec))
    q = quote_plus(keyword.strip())
    sort_map = {
        "relevance": "",
        "bestseller": "&srt=SALES_VOLUME",
        "price_asc": "&srt=PRICE_LOW",
        "rating": "&srt=REVIEWS",
    }
    search_url = f"https://www.n11.com/arama?q={q}{sort_map.get(sort_by, '')}"
    n11_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }

    resp = _http_get_with_retry(
        search_url,
        headers=n11_headers,
        deadline=deadline,
        platform="N11",
        circuit_breaker=circuit_breaker,
        breaker_key="n11:search",
        max_retries=2,
    )
    redirects = len(resp.history)
    logger.info("[N11] status=%s redirects=%d len=%d url=%s", resp.status_code, redirects, len(resp.text), resp.url)

    restricted, provider = _is_access_challenge(resp)
    if restricted:
        raise AccessRestrictedError(
            f"N11 erişim kısıtlaması (HTTP {resp.status_code} — {provider}).",
            status_code=resp.status_code,
            provider=provider,
        )

    if resp.status_code != 200:
        raise MarketplaceHttpError(f"N11 arama sayfası HTTP {resp.status_code} yanıtı döndürdü.", status_code=resp.status_code)

    raw_items = _parse_n11_html(resp.text)
    clean, stats = _normalize_and_filter_items(raw_items, limit, "N11")
    logger.info("[N11] parsed=%s", stats)

    if clean:
        return {"status": "ok", "items": clean, "stats": stats, "message": _format_stats_message(stats)}

    low = resp.text.lower()
    if any(k in low for k in ["sonuç bulunamadı", "ürün bulunamadı", "aramanızla eşleşen", "0 ürün bulundu"]):
        raise EmptyResultsError(f"N11 aramasında '{keyword}' için eşleşen ürün bulunamadı.")
    raise ParseError(
        f"N11 HTTP 200 döndü ({len(resp.text)} byte) ancak geçerli ürün ayrıştırılamadı "
        f"(ham: {stats['found_raw']}, elenen: {stats['dropped']})."
    )


# ==================== ORKESTRATÖR (PARALEL + ÖNBELLEK + İZOLASYON) ====================
_PLATFORM_ADAPTERS = {
    "Trendyol": search_trendyol,
    "Hepsiburada": search_hepsiburada,
    "Amazon TR": search_amazon_tr,
    "N11": search_n11,
}


def _run_adapter_with_timeout(adapter, keyword: str, limit: int, sort_by: str, timeout_sec: float):
    """
    Adaptörü daemon thread içinde çalıştırıp sert duvar saati zaman aşımı uygular.
    Bir site bloklanır veya kilitlenirse diğer platformların çalışmasını engellemez.
    """
    box = {"result": None, "error": None}

    def _worker():
        try:
            try:
                box["result"] = adapter(keyword, limit=limit, sort_by=sort_by, timeout_sec=timeout_sec)
            except TypeError:
                box["result"] = adapter(keyword, limit=limit, sort_by=sort_by)
        except Exception as exc:
            box["error"] = exc

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=max(1.0, float(timeout_sec)))
    if t.is_alive():
        return None, TimeoutError(f"Zaman aşımı ({timeout_sec:.0f} sn sınırı aşıldı)")
    return box["result"], box["error"]


def _classify_adapter_status(exc: Exception) -> str:
    if isinstance(exc, AccessRestrictedError):
        return "blocked"
    if isinstance(exc, EmptyResultsError):
        return "empty"
    if isinstance(exc, ParseError):
        return "parse_error"
    if isinstance(exc, NotConfiguredError):
        return "not_configured"
    return "error"


def _format_adapter_error(exc: Exception) -> str:
    if isinstance(exc, AccessRestrictedError):
        base = str(exc).strip()
        if exc.status_code == 403 and not get_configured_proxy() and CLOUD_WAF_403_HINT not in base:
            return f"{base} {CLOUD_WAF_403_HINT}."
        return base
    if isinstance(exc, (EmptyResultsError, ParseError, NotConfiguredError, MarketplaceHttpError)):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return f"Zaman aşımı: {str(exc)[:140]}"
    if isinstance(exc, (ConnectionError, requests.exceptions.ConnectionError)):
        txt = str(exc).strip()
        if "DNS" in txt or "SSL/TLS" in txt:
            return f"Bağlantı hatası: {txt[:150]}"
        return "Bağlantı/erişim hatası (ağ erişimi yok veya site yanıt vermiyor)"
    return f"Beklenmeyen hata: {str(exc)[:140]}"


def _execute_single_platform(
    plat: str,
    kw: str,
    max_per_platform: int,
    sort_by: str,
    platform_timeout: float,
    use_cache: bool,
) -> dict:
    cache_key = f"{kw.lower()}|{plat}|{int(max_per_platform)}|{sort_by}"
    t0 = time.monotonic()
    if use_cache:
        cached_entry = SEARCH_RESULT_CACHE.get(cache_key)
        if cached_entry is not None:
            entry = dict(cached_entry)
            entry["cached"] = True
            entry["duration_sec"] = 0.0
            if "[önbellek]" not in entry.get("message", ""):
                entry["message"] = f"{entry.get('message', '')} [önbellek]".strip()
            return entry

    adapter = _PLATFORM_ADAPTERS[plat]
    found, err = _run_adapter_with_timeout(
        adapter,
        kw,
        limit=int(max_per_platform),
        sort_by=sort_by,
        timeout_sec=float(platform_timeout),
    )
    elapsed = round(time.monotonic() - t0, 2)

    if err is not None:
        st_code = _classify_adapter_status(err)
        entry = {
            "platform": plat,
            "status": st_code,
            "ok": False,
            "count": 0,
            "found_raw": 0,
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "duration_sec": elapsed,
            "cached": False,
            "message": _format_adapter_error(err),
            "items": [],
        }
    elif isinstance(found, dict) and "status" in found:
        items = list(found.get("items") or [])
        stats = found.get("stats") or {
            "found_raw": len(items),
            "shown": len(items),
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
        }
        st_code = str(found.get("status") or ("ok" if items else "empty"))
        entry = {
            "platform": plat,
            "status": st_code,
            "ok": st_code == "ok",
            "count": len(items),
            "found_raw": int(stats.get("found_raw", len(items))),
            "deduped": int(stats.get("deduped", 0)),
            "dropped": int(stats.get("dropped", 0)),
            "dropped_reasons": dict(stats.get("dropped_reasons") or {}),
            "duration_sec": elapsed,
            "cached": False,
            "message": str(found.get("message") or _format_stats_message(stats)),
            "items": items,
        }
    else:
        raw_list = list(found or [])
        items, stats = _normalize_and_filter_items(raw_list, int(max_per_platform), plat)
        st_code = "ok" if items else "empty"
        entry = {
            "platform": plat,
            "status": st_code,
            "ok": bool(items),
            "count": len(items),
            "found_raw": stats["found_raw"],
            "deduped": stats["deduped"],
            "dropped": stats["dropped"],
            "dropped_reasons": stats["dropped_reasons"],
            "duration_sec": elapsed,
            "cached": False,
            "message": _format_stats_message(stats) if items else "Arama sonuçsuz (0 ürün).",
            "items": items,
        }

    # Yalnızca kararlı sonuçları kısa süreli önbelleğe al (geçici ağ hatalarını önbellekleme)
    if use_cache and entry["status"] in ("ok", "empty", "blocked"):
        SEARCH_RESULT_CACHE.set(cache_key, entry)
    return entry


def search_market(
    keyword: str,
    platforms: list[str] | None = None,
    max_per_platform: int = 15,
    sort_by: str = "relevance",
    on_progress=None,
    platform_timeout: float = DEFAULT_PLATFORM_TIMEOUT,
    total_timeout: float = DEFAULT_TOTAL_TIMEOUT,
    use_cache: bool = False,
) -> dict:
    """
    Verilen anahtar kelimeyi seçili pazaryerlerinde PARALEL olarak tarar.
    Platform başına `platform_timeout` (30 sn) ve toplamda `total_timeout` (45 sn) sınırı uygular;
    bir platform patlasa bile diğer platformları etkilemez.
    """
    kw = (keyword or "").strip()
    if not kw:
        return {"keyword": "", "results_df": pd.DataFrame(columns=RESULT_COLUMNS), "status": [], "platforms": {}}

    selected = [p for p in (platforms or ["Trendyol"]) if p in _PLATFORM_ADAPTERS]
    if not selected:
        selected = ["Trendyol"]

    platforms_map: dict[str, dict] = {}
    t_start = time.monotonic()
    completed = 0

    if on_progress:
        try:
            on_progress(", ".join(selected), 0, len(selected))
        except Exception:
            pass

    if len(selected) == 1:
        plat = selected[0]
        platforms_map[plat] = _execute_single_platform(
            plat, kw, max_per_platform, sort_by, min(platform_timeout, total_timeout), use_cache
        )
        completed = 1
    else:
        pool = ThreadPoolExecutor(max_workers=min(4, len(selected)))
        try:
            fut_to_plat = {
                pool.submit(
                    _execute_single_platform,
                    plat,
                    kw,
                    max_per_platform,
                    sort_by,
                    float(platform_timeout),
                    use_cache,
                ): plat
                for plat in selected
            }
            try:
                for fut in as_completed(fut_to_plat, timeout=max(2.0, float(total_timeout))):
                    plat = fut_to_plat[fut]
                    try:
                        platforms_map[plat] = fut.result()
                    except Exception as exc:
                        platforms_map[plat] = {
                            "platform": plat,
                            "status": _classify_adapter_status(exc),
                            "ok": False,
                            "count": 0,
                            "found_raw": 0,
                            "deduped": 0,
                            "dropped": 0,
                            "dropped_reasons": {},
                            "duration_sec": round(time.monotonic() - t_start, 2),
                            "cached": False,
                            "message": _format_adapter_error(exc),
                            "items": [],
                        }
                    completed += 1
                    if on_progress:
                        try:
                            on_progress(plat, completed, len(selected))
                        except Exception:
                            pass
            except TimeoutError:
                pass
            # Toplam süre dolduğunda bitmeyen platformları zaman aşımı olarak işaretle
            for fut, plat in fut_to_plat.items():
                if plat not in platforms_map:
                    fut.cancel()
                    platforms_map[plat] = {
                        "platform": plat,
                        "status": "error",
                        "ok": False,
                        "count": 0,
                        "found_raw": 0,
                        "deduped": 0,
                        "dropped": 0,
                        "dropped_reasons": {},
                        "duration_sec": round(time.monotonic() - t_start, 2),
                        "cached": False,
                        "message": f"Zaman aşımı: toplam tarama süresi ({total_timeout:.0f} sn) aşıldı.",
                        "items": [],
                    }
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    # Seçim sırasını koru ve tüm platform sonuçlarını birleştir
    status_list = [platforms_map[p] for p in selected]
    all_items = []
    for entry in status_list:
        all_items.extend(entry.get("items") or [])

    if on_progress:
        try:
            on_progress("Tamamlandı", len(selected), len(selected))
        except Exception:
            pass

    df = pd.DataFrame(all_items, columns=RESULT_COLUMNS) if all_items else pd.DataFrame(columns=RESULT_COLUMNS)
    return {
        "keyword": kw,
        "results_df": df,
        "status": status_list,
        "platforms": platforms_map,
    }


# ==================== PAZAR RÖNTGENİ & FIRSAT SKORU ====================
def mark_tracked_products(df: pd.DataFrame, existing_urls: list[str]) -> pd.DataFrame:
    """Veritabanında zaten kayıtlı olan ürünleri URL anahtarına göre işaretler."""
    out = df.copy()
    if out.empty:
        out["tracked"] = pd.Series(dtype=bool)
        return out
    tracked_keys = {extract_url_key(u) for u in (existing_urls or []) if u}
    tracked_raw = {str(u).strip().rstrip("/").lower() for u in (existing_urls or []) if u}
    out["tracked"] = out["url"].apply(
        lambda u: (extract_url_key(u) in tracked_keys) or (str(u).strip().rstrip("/").lower() in tracked_raw)
    )
    return out


def summarize_market(df: pd.DataFrame) -> dict:
    """Arama sonuçları için özet pazar istatistiklerini hesaplar (eksik değerleri 0'a zorlamaz)."""
    if df is None or df.empty:
        return {
            "total_products": 0,
            "priced_count": 0,
            "median_price": None,
            "mean_price": None,
            "min_price": None,
            "max_price": None,
            "q1_price": None,
            "q3_price": None,
            "avg_rating": None,
            "total_reviews": 0,
            "median_reviews": None,
            "unique_sellers": 0,
            "sponsored_count": 0,
        }

    prices = pd.to_numeric(df["price"], errors="coerce").dropna()
    ratings = pd.to_numeric(df["rating"], errors="coerce").dropna()
    reviews = pd.to_numeric(df["review_count"], errors="coerce").dropna()
    sellers = df["seller"].dropna().astype(str).str.strip() if "seller" in df.columns else pd.Series(dtype=str)
    unique_sellers = int(sellers[(sellers != "") & (sellers.str.lower() != "none")].nunique())

    return {
        "total_products": int(len(df)),
        "priced_count": int(len(prices)),
        "median_price": round(float(prices.median()), 2) if not prices.empty else None,
        "mean_price": round(float(prices.mean()), 2) if not prices.empty else None,
        "min_price": round(float(prices.min()), 2) if not prices.empty else None,
        "max_price": round(float(prices.max()), 2) if not prices.empty else None,
        "q1_price": round(float(prices.quantile(0.25)), 2) if len(prices) >= 2 else (round(float(prices.min()), 2) if not prices.empty else None),
        "q3_price": round(float(prices.quantile(0.75)), 2) if len(prices) >= 2 else (round(float(prices.max()), 2) if not prices.empty else None),
        "avg_rating": round(float(ratings.mean()), 2) if not ratings.empty else None,
        "total_reviews": int(reviews.sum()) if not reviews.empty else 0,
        "median_reviews": int(round(float(reviews.median()))) if not reviews.empty else None,
        "unique_sellers": unique_sellers,
        "sponsored_count": int(df["is_sponsored"].fillna(False).astype(bool).sum()) if "is_sponsored" in df.columns else 0,
    }


def compute_opportunity_score(df: pd.DataFrame) -> dict:
    """
    Anahtar kelime pazarı için 0-100 arası yorumlanabilir Fırsat / Giriş Skoru hesaplar:
    - Talep Gücü (0-40): Toplam ve medyan yorum hacmi
    - Giriş Kolaylığı (0-35): Dev rakiplerin (500+ yorum) baskın olmaması + satıcı çeşitliliği
    - Kalite Açığı (0-25): İlk sayfada puanı < 4.4 olan ürün oranı + fiyat makası
    """
    if df is None or df.empty:
        return {
            "score": 0,
            "label": "Veri Yok",
            "demand_score": 0,
            "entry_score": 0,
            "quality_gap_score": 0,
            "reasons": ["Fırsat analizi için önce bir anahtar kelime taraması yapın."],
        }

    organic = df[~df["is_sponsored"].fillna(False).astype(bool)] if "is_sponsored" in df.columns else df
    pool = organic if len(organic) >= 3 else df

    reviews = pd.to_numeric(pool["review_count"], errors="coerce").dropna()
    ratings = pd.to_numeric(pool["rating"], errors="coerce").dropna()
    prices = pd.to_numeric(pool["price"], errors="coerce").dropna()

    total_rev = float(reviews.sum()) if not reviews.empty else 0.0
    med_rev = float(reviews.median()) if not reviews.empty else 0.0

    demand_from_total = min(25.0, math.log10(max(1.0, total_rev + 1.0)) * 7.2)
    demand_from_med = min(15.0, math.log10(max(1.0, med_rev + 1.0)) * 6.0)
    demand_score = round(min(40.0, demand_from_total + demand_from_med), 1)

    giant_ratio = float((reviews >= 500).mean()) if not reviews.empty else 0.0
    mid_barrier_ratio = float((reviews >= 200).mean()) if not reviews.empty else 0.0
    barrier_penalty = giant_ratio * 22.0 + mid_barrier_ratio * 8.0
    sellers = pool["seller"].dropna().astype(str).str.strip() if "seller" in pool.columns else pd.Series(dtype=str)
    non_empty_sellers = sellers[(sellers != "") & (sellers.str.lower() != "none")]
    seller_div = (non_empty_sellers.nunique() / max(1, len(non_empty_sellers))) if len(non_empty_sellers) > 0 else 0.5
    entry_score = round(max(4.0, min(35.0, 27.0 - barrier_penalty + seller_div * 8.0)), 1)

    if not ratings.empty:
        weak_rating_ratio = float((ratings < 4.4).mean())
        quality_part = min(17.0, weak_rating_ratio * 28.0 + (4.0 if ratings.mean() < 4.5 else 1.5))
    else:
        weak_rating_ratio = 0.0
        quality_part = 8.0

    price_spread_part = 0.0
    if len(prices) >= 3 and prices.median() > 0:
        iqr_ratio = float((prices.quantile(0.75) - prices.quantile(0.25)) / prices.median())
        price_spread_part = min(8.0, iqr_ratio * 12.0)
    quality_gap_score = round(min(25.0, quality_part + price_spread_part), 1)

    total_score = int(round(max(0.0, min(100.0, demand_score + entry_score + quality_gap_score))))
    if total_score >= 68:
        label = "Yüksek Fırsat"
    elif total_score >= 45:
        label = "Dengeli Pazar"
    else:
        label = "Doygun / Zorlu"

    reasons = []
    if total_rev >= 1000:
        reasons.append(f"Güçlü talep sinyali: ilk sayfada toplam {int(total_rev):,} değerlendirme bulunuyor.".replace(",", "."))
    elif total_rev >= 150:
        reasons.append(f"Orta düzey talep: toplam {int(total_rev):,} değerlendirme (medyan {int(med_rev)}).".replace(",", "."))
    else:
        reasons.append("Yorum hacmi düşük veya sınırlı: niş ya da yeni gelişen bir arama terimi olabilir.")

    if giant_ratio >= 0.45:
        reasons.append(f"Yüksek rekabet bariyeri: yorumlu ürünlerin %{giant_ratio * 100:.0f}'i 500+ yorumlu yerleşik lider.")
    elif giant_ratio <= 0.15:
        reasons.append("Giriş bariyeri makul: ilk sayfada aşırı baskın dev marka/ürün yoğunluğu düşük.")
    else:
        reasons.append(f"Karma rekabet: ürünlerin %{giant_ratio * 100:.0f}'i yüksek yorumlu güçlü rakiplerden oluşuyor.")

    if not ratings.empty and weak_rating_ratio >= 0.30:
        reasons.append(f"Kalite açığı fırsatı: ürünlerin %{weak_rating_ratio * 100:.0f}'i 4.4 yıldız altında — daha iyi ürün/paketleme ile ayrışma şansı var.")
    elif not ratings.empty:
        reasons.append(f"Müşteri memnuniyeti yüksek (ort. {ratings.mean():.2f} ⭐); fiyat veya marka konumlandırması kritik.")

    return {
        "score": total_score,
        "label": label,
        "demand_score": demand_score,
        "entry_score": entry_score,
        "quality_gap_score": quality_gap_score,
        "reasons": reasons,
    }


def build_platform_comparison(df: pd.DataFrame) -> pd.DataFrame:
    """Platform / kaynak bazlı pazar özet kıyaslama tablosu üretir."""
    if df is None or df.empty:
        return pd.DataFrame(
            columns=["Platform", "Ürün Sayısı", "Medyan Fiyat (TL)", "En Düşük (TL)", "En Yüksek (TL)", "Ort. Puan", "Toplam Yorum", "Medyan Yorum"]
        )

    grp_col = "source_label" if ("source_label" in df.columns and df["source_label"].notna().any()) else "platform"
    rows = []
    for plat, grp in df.groupby(grp_col):
        prices = pd.to_numeric(grp["price"], errors="coerce").dropna()
        ratings = pd.to_numeric(grp["rating"], errors="coerce").dropna()
        revs = pd.to_numeric(grp["review_count"], errors="coerce").dropna()
        rows.append({
            "Platform": plat,
            "Ürün Sayısı": int(len(grp)),
            "Medyan Fiyat (TL)": round(float(prices.median()), 2) if not prices.empty else None,
            "En Düşük (TL)": round(float(prices.min()), 2) if not prices.empty else None,
            "En Yüksek (TL)": round(float(prices.max()), 2) if not prices.empty else None,
            "Ort. Puan": round(float(ratings.mean()), 2) if not ratings.empty else None,
            "Toplam Yorum": int(revs.sum()) if not revs.empty else 0,
            "Medyan Yorum": int(round(float(revs.median()))) if not revs.empty else None,
        })
    return pd.DataFrame(rows).sort_values("Ürün Sayısı", ascending=False).reset_index(drop=True)
