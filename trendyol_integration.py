import base64
import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
from lxml import html as lhtml

from scraper import HEADERS

logger = logging.getLogger("marjmetrik.trendyol")

RESULT_COLUMNS = [
    "platform",
    "rank",
    "name",
    "brand",
    "seller",
    "price",
    "original_price",
    "rating",
    "review_count",
    "url",
    "image_url",
    "is_sponsored",
    "source_label",
    "imported_at",
]


class CircuitBreaker:
    """
    403/429 dönen uç noktalar için yeniden denemeyi engelleyen devre kesici.
    403 alındığında retry yapmaz; cooldown süresince hızlı şekilde `blocked` döner.
    """

    def __init__(self, cooldown_sec: float = 900.0):
        self.cooldown_sec = float(cooldown_sec)
        self._lock = threading.Lock()
        self._blocked: dict[str, dict] = {}

    def is_open(self, key: str) -> tuple[bool, dict | None]:
        now = time.monotonic()
        with self._lock:
            entry = self._blocked.get(key)
            if not entry:
                return False, None
            if now >= entry["until"]:
                self._blocked.pop(key, None)
                return False, None
            return True, dict(entry)

    def trip(self, key: str, status_code: int, reason: str, cooldown_sec: float | None = None):
        cd = self.cooldown_sec if cooldown_sec is None else float(cooldown_sec)
        with self._lock:
            self._blocked[key] = {
                "status_code": int(status_code),
                "reason": str(reason),
                "until": time.monotonic() + cd,
            }

    def reset(self, key: str | None = None):
        with self._lock:
            if key is None:
                self._blocked.clear()
            else:
                self._blocked.pop(key, None)


class RateLimiter:
    """Tekil sayfa istekleri arasında minimum bekleme süresi uygular."""

    def __init__(self, min_interval_sec: float = 1.5):
        self.min_interval_sec = float(min_interval_sec)
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            delta = now - self._last_ts
            if self._last_ts > 0 and delta < self.min_interval_sec:
                time.sleep(self.min_interval_sec - delta)
            self._last_ts = time.monotonic()


class TTLCache:
    """Aynı ürün linkine veya aramaya tekrar tekrar istek atılmasını önleyen bellek önbelleği."""

    def __init__(self, ttl_sec: float = 600.0, max_size: int = 256):
        self.ttl_sec = float(ttl_sec)
        self.max_size = int(max_size)
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, dict]] = {}

    def get(self, key: str) -> dict | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            exp, val = entry
            if now >= exp:
                self._store.pop(key, None)
                return None
            return dict(val)

    def set(self, key: str, value: dict):
        with self._lock:
            if len(self._store) >= self.max_size:
                oldest = next(iter(self._store))
                self._store.pop(oldest, None)
            self._store[key] = (time.monotonic() + self.ttl_sec, dict(value))

    def clear(self):
        with self._lock:
            self._store.clear()


TRENDYOL_CIRCUIT_BREAKER = CircuitBreaker(cooldown_sec=900.0)
TRENDYOL_RATE_LIMITER = RateLimiter(min_interval_sec=1.5)
TRENDYOL_PRODUCT_CACHE = TTLCache(ttl_sec=600.0)


def _single_price_token_to_float(token: str) -> float | None:
    s = re.sub(r"[^\d.,]", "", str(token or "").strip())
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = f"{parts[0]}.{parts[1]}"
        else:
            s = s.replace(",", "")
    elif "." in s:
        parts = s.split(".")
        # Örn: "1.402" (binlik ayırıcı) vs "294.90" (ondalık)
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            s = s.replace(".", "")
    try:
        val = float(s)
        return round(val, 2) if (math.isfinite(val) and val > 0) else None
    except ValueError:
        return None


def parse_tr_price_pair(raw_val) -> tuple[float | None, float | None]:
    """
    Türkçe ve uluslararası fiyat ifadelerini ayrıştırır:
      - "1.402,50 TL", "294,90 TL", "₺587" -> (fiyat, None)
      - Aralıklı fiyat: "299,90 TL - 499,90 TL" -> (299.9, None)
      - İndirimli / üstü çizili çift fiyat: "287,90 TL 279,90 TL" -> (279.9, 287.9)
      - Sıfır, negatif veya geçersiz değer -> (None, None)
    """
    if raw_val is None:
        return None, None
    if isinstance(raw_val, (int, float)):
        val = float(raw_val)
        return (round(val, 2), None) if (math.isfinite(val) and val > 0) else (None, None)

    s = str(raw_val).strip()
    if not s:
        return None, None

    # Negatif fiyat engelle
    if re.match(r"^\s*-\s*\d", s):
        return None, None

    # Aralıklı fiyat kontrolü: "299,90 TL - 499,90 TL" veya "299 - 499 TL"
    is_range = bool(re.search(r"\d\s*(?:TL|₺)?\s*[-–—]\s*(?:₺)?\s*\d", s, re.IGNORECASE))

    # Sayısal fiyat tokenlarını yakala (para birimi veya sayı)
    tokens = re.findall(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?", s)
    vals = []
    for tok in tokens:
        v = _single_price_token_to_float(tok)
        if v is not None and v > 0:
            vals.append(v)

    if not vals:
        return None, None
    if len(vals) == 1:
        return vals[0], None
    if is_range:
        return min(vals[0], vals[1]), None

    # Çift fiyat (üstü çizili + indirimli): düşük olan güncel, yüksek olan indirimsiz fiyat
    lo, hi = min(vals[0], vals[-1]), max(vals[0], vals[-1])
    if hi > lo:
        return lo, hi
    return lo, None


def parse_tr_price(raw_val) -> float | None:
    price, _ = parse_tr_price_pair(raw_val)
    return price


def parse_review_count(val) -> int | None:
    """
    Yorum sayısını int'e normalleştirir ("1,2B" -> 1200, "(918)" -> 918).
    Eksik/boş alan için 0 yerine None döndürür.
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = int(round(float(val)))
        return v if v >= 0 else None
    s = str(val).strip().lower()
    if not s or s in ("-", "none", "null", "nan", "yok"):
        return None
    m_bin = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:b|bin|k)\b", s)
    if m_bin:
        try:
            return max(0, int(round(float(m_bin.group(1).replace(",", ".")) * 1000)))
        except ValueError:
            return None
    digits = re.sub(r"[^\d]", "", s)
    return int(digits) if digits else None


def parse_rating_value(val) -> float | None:
    """0–5 aralığında puan döndürür; geçersiz veya eksikse None döner."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return round(v, 2) if 0.0 < v <= 5.0 else None
    s = str(val).strip()
    if not s or s.lower() in ("-", "none", "null", "nan", "yok"):
        return None
    m_over = re.search(r"üzerinden\s*(\d(?:[.,]\d+)?)", s, re.IGNORECASE)
    if m_over:
        try:
            v = float(m_over.group(1).replace(",", "."))
            return round(v, 2) if 0.0 < v <= 5.0 else None
        except ValueError:
            return None
    m = re.search(r"(\d(?:[.,]\d+)?)", s)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", "."))
        return round(v, 2) if 0.0 < v <= 5.0 else None
    except ValueError:
        return None


def _canonicalize_trendyol_url(url: str) -> str:
    if not url:
        return ""
    u = str(url).strip()
    if u.startswith("//"):
        u = "https:" + u
    elif u.startswith("/"):
        u = urljoin("https://www.trendyol.com", u)
    parsed = urlparse(u)
    if not parsed.netloc:
        return ""
    clean = f"{parsed.scheme or 'https'}://{parsed.netloc}{parsed.path}".rstrip("/")
    m_merch = re.search(r"merchantId=(\d+)", u)
    if m_merch:
        clean = f"{clean}?merchantId={m_merch.group(1)}"
    return clean[:500]


def is_trendyol_url(url: str) -> bool:
    if not url:
        return False
    host = (urlparse(str(url).strip()).netloc or "").lower()
    return host == "trendyol.com" or host.endswith(".trendyol.com")


def _extract_ty_key(url: str) -> str:
    u = str(url or "").strip().lower()
    m = re.search(r"-p-(\d+)", u)
    if m:
        return f"ty:{m.group(1)}"
    p = urlparse(u)
    return f"{p.netloc}{p.path.rstrip('/')}"


def _is_cf_or_access_block(resp: requests.Response) -> tuple[bool, str]:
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
    return False, ""


def is_challenge_html(html_text: str) -> tuple[bool, str]:
    """Kaydedilmiş/yapıştırılmış HTML'in Cloudflare/bot engel sayfası olup olmadığını tespit eder."""
    if not html_text:
        return False, ""
    head = html_text[:6000].lower()
    markers = [
        ("just a moment...", "Cloudflare doğrulama sayfası ('Just a moment...')"),
        ("<title>just a moment", "Cloudflare doğrulama sayfası"),
        ("cf-browser-verification", "Cloudflare tarayıcı doğrulama sayfası"),
        ("challenge-platform", "Cloudflare engel/challenge sayfası"),
        ("attention required! | cloudflare", "Cloudflare 403 engel sayfası"),
        ("enable javascript and cookies to continue", "Bot doğrulama engel sayfası"),
        ("verify you are human", "İnsan doğrulama (CAPTCHA) engel sayfası"),
    ]
    for needle, label in markers:
        if needle in head:
            # Gerçek ürün linki yoksa kesin engel sayfasıdır
            if "-p-" not in html_text or len(html_text) < 25000:
                return True, label
    return False, ""


def _slug_to_name(url: str) -> str:
    path = (urlparse(str(url or "")).path or "").rstrip("/")
    seg = path.split("/")[-1] if path else ""
    seg = re.sub(r"-p-\d+$", "", seg, flags=re.IGNORECASE).replace("-", " ").strip()
    return seg.title()[:120] if len(seg) >= 3 else "Trendyol Ürünü"


def build_manual_trendyol_item(
    name: str,
    url: str,
    price,
    rating=None,
    review_count=None,
    seller: str = "",
    brand: str = "",
    original_price=None,
    image_url: str = "",
    rank: int = 1,
    is_sponsored: bool = False,
    source_label: str = "Trendyol (manuel)",
    imported_at: str | None = None,
) -> dict:
    """
    Elle girilen, CSV'den okunan veya kaydedilmiş HTML'den aktarılan Trendyol ürününü
    diğer platformlarla birebir aynı RESULT_COLUMNS şemasına dönüştürür.
    """
    parsed_price, inferred_orig = parse_tr_price_pair(price)
    parsed_orig = parse_tr_price(original_price) if original_price is not None else inferred_orig
    if parsed_orig is not None and parsed_price is not None and parsed_orig <= parsed_price:
        parsed_orig = None

    clean_url = _canonicalize_trendyol_url(url) if (is_trendyol_url(url) or str(url or "").startswith("/")) else str(url or "").strip()[:500]
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()[:250]
    clean_brand = re.sub(r"\s+", " ", str(brand or "")).strip()[:100] or None
    clean_seller = re.sub(r"\s+", " ", str(seller or "")).strip()[:120] or None
    clean_img = str(image_url or "").strip()[:500] or None

    return {
        "platform": "Trendyol",
        "rank": int(rank),
        "name": clean_name,
        "brand": clean_brand,
        "seller": clean_seller,
        "price": parsed_price,
        "original_price": parsed_orig,
        "rating": parse_rating_value(rating),
        "review_count": parse_review_count(review_count),
        "url": clean_url,
        "image_url": clean_img,
        "is_sponsored": bool(is_sponsored),
        "source_label": source_label,
        "imported_at": imported_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def parse_product_json_ld(html: str, source_url: str) -> dict | None:
    """
    Tek bir Trendyol ürün sayfasının HTML içeriğindeki JSON-LD (`@type: Product`)
    bloğundan ürün adı, marka, fiyat, puan, yorum sayısı, satıcı ve görsel bilgisini ayrıştırır.
    """
    if not html:
        return None
    blocks = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.IGNORECASE,
    )
    for raw in blocks:
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        expanded = []
        for n in nodes:
            if isinstance(n, dict) and isinstance(n.get("@graph"), list):
                expanded.extend(n["@graph"])
            else:
                expanded.append(n)
        for node in expanded:
            if not isinstance(node, dict):
                continue
            node_type = node.get("@type")
            is_prod = node_type == "Product" or (isinstance(node_type, list) and "Product" in node_type)
            if not is_prod:
                continue

            name = str(node.get("name") or "").strip()
            offers = node.get("offers") or {}
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if not isinstance(offers, dict):
                offers = {}

            price_raw = offers.get("price") or offers.get("lowPrice") or offers.get("highPrice")
            price = parse_tr_price(price_raw)

            brand_obj = node.get("brand") or {}
            brand = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else str(brand_obj or "").strip()

            seller_obj = offers.get("seller") or brand_obj or {}
            seller = str(seller_obj.get("name") or "").strip() if isinstance(seller_obj, dict) else str(seller_obj or "").strip()

            agg = node.get("aggregateRating") or {}
            rating = parse_rating_value(agg.get("ratingValue")) if isinstance(agg, dict) else None
            rev_count = (
                parse_review_count(agg.get("reviewCount") or agg.get("ratingCount"))
                if isinstance(agg, dict)
                else None
            )
            img = node.get("image")
            if isinstance(img, list) and img:
                img = img[0]
            if isinstance(img, dict):
                img = img.get("url") or img.get("contentUrl") or ""

            url_val = str(offers.get("url") or node.get("url") or source_url).strip() or source_url
            if name or price is not None:
                return build_manual_trendyol_item(
                    name=name or _slug_to_name(source_url),
                    url=url_val,
                    price=price,
                    rating=rating,
                    review_count=rev_count,
                    seller=seller,
                    brand=brand,
                    image_url=str(img or ""),
                    source_label="Trendyol (manuel link)",
                )
    return None


def fetch_trendyol_product_url(
    url: str,
    timeout_sec: float = 12.0,
    use_cache: bool = True,
    rate_limiter: RateLimiter | None = TRENDYOL_RATE_LIMITER,
    circuit_breaker: CircuitBreaker | None = TRENDYOL_CIRCUIT_BREAKER,
    cache: TTLCache | None = TRENDYOL_PRODUCT_CACHE,
) -> dict:
    """
    Tek bir Trendyol ürün sayfasını standart HTTP + düşük hız + önbellek ile kontrol eder
    ve JSON-LD verisini ayrıştırır. 403/429 durumunda retry yapmaz ve `status='blocked'` döner.
    """
    raw_url = (url or "").strip()
    if not raw_url or not is_trendyol_url(raw_url):
        return {
            "status": "error",
            "message": "Geçerli bir Trendyol ürün linki girin (https://www.trendyol.com/...).",
            "item": None,
            "url": raw_url,
            "status_code": None,
            "cached": False,
        }

    canon_url = _canonicalize_trendyol_url(raw_url)
    if use_cache and cache is not None:
        cached = cache.get(canon_url)
        if cached is not None:
            cached["cached"] = True
            return cached

    breaker_key = "trendyol:product_page"
    if circuit_breaker is not None:
        opened, info = circuit_breaker.is_open(breaker_key)
        if opened:
            code = info.get("status_code", 403) if info else 403
            return {
                "status": "blocked",
                "message": (
                    f"Trendyol ürün sayfaları şu an erişime kısıtlı (HTTP {code}). "
                    "Bu ürün otomatik çekilemedi; bilgileri elle girebilirsiniz."
                ),
                "item": None,
                "url": canon_url,
                "status_code": code,
                "cached": False,
            }

    if rate_limiter is not None:
        rate_limiter.wait()

    req_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }

    try:
        resp = requests.get(
            canon_url,
            headers=req_headers,
            timeout=(min(5.0, timeout_sec), min(timeout_sec, 12.0)),
            allow_redirects=True,
        )
    except requests.exceptions.Timeout:
        return {
            "status": "error",
            "message": f"Trendyol ürün sayfası zaman aşımına uğradı ({timeout_sec:.0f} sn). Bilgileri elle girebilirsiniz.",
            "item": None,
            "url": canon_url,
            "status_code": None,
            "cached": False,
        }
    except requests.exceptions.SSLError as exc:
        return {
            "status": "error",
            "message": f"SSL/TLS bağlantı hatası: {str(exc)[:100]}",
            "item": None,
            "url": canon_url,
            "status_code": None,
            "cached": False,
        }
    except requests.exceptions.ConnectionError as exc:
        return {
            "status": "error",
            "message": f"Bağlantı/DNS hatası: {str(exc)[:100]}",
            "item": None,
            "url": canon_url,
            "status_code": None,
            "cached": False,
        }
    except requests.exceptions.RequestException as exc:
        return {
            "status": "error",
            "message": f"HTTP istek hatası: {str(exc)[:100]}",
            "item": None,
            "url": canon_url,
            "status_code": None,
            "cached": False,
        }

    blocked, provider = _is_cf_or_access_block(resp)
    if blocked:
        if circuit_breaker is not None:
            circuit_breaker.trip(breaker_key, resp.status_code, provider)
        return {
            "status": "blocked",
            "message": (
                f"Erişim kısıtlaması (HTTP {resp.status_code} — {provider}): "
                "Bu ürün otomatik çekilemedi, bilgileri elle girebilirsiniz."
            ),
            "item": None,
            "url": canon_url,
            "status_code": resp.status_code,
            "cached": False,
        }

    if resp.status_code != 200:
        return {
            "status": "error",
            "message": f"Trendyol sayfası HTTP {resp.status_code} yanıtı döndürdü. Bilgileri elle girebilirsiniz.",
            "item": None,
            "url": canon_url,
            "status_code": resp.status_code,
            "cached": False,
        }

    item = parse_product_json_ld(resp.text, canon_url)
    if not item:
        return {
            "status": "error",
            "message": "Sayfa açıldı (HTTP 200) ancak JSON-LD ürün verisi bulunamadı. Bilgileri elle girebilirsiniz.",
            "item": None,
            "url": canon_url,
            "status_code": 200,
            "cached": False,
        }

    res = {
        "status": "ok",
        "message": "Ürün bilgileri JSON-LD üzerinden çekildi.",
        "item": item,
        "url": canon_url,
        "status_code": 200,
        "cached": False,
    }
    if use_cache and cache is not None:
        cache.set(canon_url, res)
    return res


def fetch_trendyol_product_urls(
    urls: list[str],
    timeout_sec: float = 12.0,
    rate_limiter: RateLimiter | None = TRENDYOL_RATE_LIMITER,
    circuit_breaker: CircuitBreaker | None = TRENDYOL_CIRCUIT_BREAKER,
    cache: TTLCache | None = TRENDYOL_PRODUCT_CACHE,
) -> dict:
    """
    Birden fazla Trendyol ürün linkini sırayla düşük hızda işler.
    Tekrarlı linkleri eler; 403 devre kesici açılırsa kalan linkler için gereksiz istek atmaz.
    """
    clean_urls = []
    seen = set()
    duplicates_skipped = 0
    for raw in urls or []:
        u = str(raw or "").strip()
        if not u:
            continue
        key = _extract_ty_key(u) if is_trendyol_url(u) else u
        if key in seen:
            duplicates_skipped += 1
            continue
        seen.add(key)
        clean_urls.append(u)

    items = []
    manual_needed = []
    errors = []
    overall_status = "ok"

    for u in clean_urls:
        res = fetch_trendyol_product_url(
            u,
            timeout_sec=timeout_sec,
            rate_limiter=rate_limiter,
            circuit_breaker=circuit_breaker,
            cache=cache,
        )
        if res["status"] == "ok" and res.get("item"):
            item = dict(res["item"])
            item["rank"] = len(items) + 1
            items.append(item)
        elif res["status"] == "blocked":
            manual_needed.append({
                "url": res["url"],
                "suggested_name": _slug_to_name(res["url"]),
                "reason": res["message"],
            })
        else:
            errors.append({
                "url": res["url"],
                "suggested_name": _slug_to_name(res["url"]),
                "reason": res["message"],
            })

    if not items and manual_needed:
        overall_status = "blocked"
    elif not items and errors:
        overall_status = "error"

    return {
        "status": overall_status,
        "items": items,
        "manual_needed": manual_needed,
        "errors": errors,
        "duplicates_skipped": duplicates_skipped,
        "message": (
            f"{len(items)} ürün çekildi"
            + (f", {len(manual_needed)} ürün erişim kısıtı nedeniyle elle giriş bekliyor" if manual_needed else "")
            + (f", {len(errors)} linkte hata oluştu" if errors else "")
            + (f", {duplicates_skipped} tekrarlı link atlandı" if duplicates_skipped else "")
        ),
    }


# ==================== TRENDYOL ARAMA SAYFASI AKTARIMI (HTML / HAR) ====================
def _extract_products_from_json_list(products: list, imported_at: str) -> list[dict]:
    items = []
    for prod in products:
        if not isinstance(prod, dict):
            continue
        raw_url = str(prod.get("url") or prod.get("productUrl") or prod.get("link") or "").strip()
        if not raw_url:
            continue
        full_url = _canonicalize_trendyol_url(raw_url)
        brand_obj = prod.get("brand") or {}
        brand_name = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else str(brand_obj or "").strip()
        raw_name = str(prod.get("name") or prod.get("title") or "").strip()
        full_name = f"{brand_name} {raw_name}".strip() if (brand_name and brand_name.lower() not in raw_name.lower()) else raw_name

        price_obj = prod.get("price") or {}
        if isinstance(price_obj, dict):
            cur_p = parse_tr_price(
                price_obj.get("discountedPrice")
                or price_obj.get("sellingPrice")
                or price_obj.get("currentPrice")
                or price_obj.get("originalPrice")
            )
            orig_p = parse_tr_price(price_obj.get("originalPrice") or price_obj.get("marketPrice"))
        else:
            cur_p, orig_p = parse_tr_price_pair(price_obj)

        rating_obj = prod.get("ratingScore") or {}
        if isinstance(rating_obj, dict):
            rating = parse_rating_value(rating_obj.get("averageRating"))
            rev_cnt = parse_review_count(rating_obj.get("totalCount") or rating_obj.get("totalRatingCount"))
        else:
            rating = parse_rating_value(prod.get("rating"))
            rev_cnt = parse_review_count(prod.get("reviewCount"))

        seller_name = str(prod.get("merchantName") or prod.get("sellerName") or brand_name or "").strip()
        imgs = prod.get("images") or prod.get("image") or []
        img_url = ""
        if isinstance(imgs, list) and imgs:
            first_img = str(imgs[0])
            img_url = urljoin("https://cdn.dsmcdn.com/", first_img.lstrip("/")) if not first_img.startswith("http") else first_img
        elif isinstance(imgs, str):
            img_url = imgs

        is_spon = bool(prod.get("isSponsored") or prod.get("advert") or prod.get("adId") or prod.get("cpcInfo"))
        items.append(
            build_manual_trendyol_item(
                name=full_name or _slug_to_name(full_url),
                url=full_url,
                price=cur_p,
                original_price=orig_p,
                rating=rating,
                review_count=rev_cnt,
                seller=seller_name,
                brand=brand_name,
                image_url=img_url,
                is_sponsored=is_spon,
                source_label="Trendyol (aktarım)",
                imported_at=imported_at,
            )
        )
    return items


def _extract_embedded_json_products(html_text: str, imported_at: str) -> list[dict]:
    patterns = [
        r"window\.__SEARCH_APP_INITIAL_STATE__\s*=\s*(\{.*?\});\s*</script>",
        r'id=["\']__NEXT_DATA__["\'][^>]*>\s*(\{.*?\})\s*</script>',
    ]
    for pat in patterns:
        m = re.search(pat, html_text, re.DOTALL | re.IGNORECASE)
        if not m:
            continue
        try:
            state = json.loads(m.group(1))
        except ValueError:
            continue
        prods = (
            state.get("products")
            or (state.get("result") or {}).get("products")
            or (((state.get("props") or {}).get("pageProps") or {}).get("products"))
            or []
        )
        if isinstance(prods, list) and prods:
            items = _extract_products_from_json_list(prods, imported_at)
            if items:
                return items
    return []


def _extract_jsonld_items_from_html(html_text: str, imported_at: str) -> list[dict]:
    items = []
    for raw_ld in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.DOTALL | re.IGNORECASE,
    ):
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
                    if not isinstance(offers, dict):
                        offers = {}
                    price = parse_tr_price(offers.get("price") or offers.get("lowPrice"))
                    brand_obj = prod.get("brand") or {}
                    brand = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else str(brand_obj or "").strip()
                    seller_obj = offers.get("seller") or brand_obj or {}
                    seller = str(seller_obj.get("name") or "").strip() if isinstance(seller_obj, dict) else str(seller_obj or "").strip()
                    agg = prod.get("aggregateRating") or {}
                    rating = parse_rating_value(agg.get("ratingValue")) if isinstance(agg, dict) else None
                    rev_cnt = parse_review_count(agg.get("reviewCount") or agg.get("ratingCount")) if isinstance(agg, dict) else None
                    img = prod.get("image")
                    if isinstance(img, list) and img:
                        img = img[0]
                    raw_url = str(prod.get("url") or offers.get("url") or "").strip()
                    if not raw_url:
                        continue
                    items.append(
                        build_manual_trendyol_item(
                            name=str(prod.get("name") or "").strip() or _slug_to_name(raw_url),
                            url=raw_url,
                            price=price,
                            rating=rating,
                            review_count=rev_cnt,
                            seller=seller,
                            brand=brand,
                            image_url=str(img or ""),
                            source_label="Trendyol (aktarım)",
                            imported_at=imported_at,
                        )
                    )
            elif node.get("@type") == "Product":
                prod_item = parse_product_json_ld(f'<script type="application/ld+json">{raw_ld}</script>', "")
                if prod_item:
                    prod_item["source_label"] = "Trendyol (aktarım)"
                    prod_item["imported_at"] = imported_at
                    items.append(prod_item)
    return items


def _extract_dom_cards_from_html(html_text: str, imported_at: str) -> list[dict]:
    try:
        doc = lhtml.fromstring(html_text)
    except Exception:
        return []

    card_xpaths = [
        "//div[contains(@class,'p-card-wrppr')]",
        "//*[@data-testid='product-card']",
        "//div[contains(@class,'product-card')]",
        "//article[.//a[contains(@href,'-p-')]]",
        "//a[contains(@href,'-p-')]",
    ]
    cards = []
    for xp in card_xpaths:
        found = doc.xpath(xp)
        if found:
            cards = found
            break
    if not cards:
        return []

    items = []
    for card in cards:
        link_el = card if card.tag == "a" else (card.xpath(".//a[contains(@href,'-p-')]") or [None])[0]
        if link_el is None:
            continue
        href = (link_el.get("href") or "").strip()
        if not href:
            continue
        full_url = _canonicalize_trendyol_url(href)
        if not full_url:
            continue

        brand_txt = " ".join(card.xpath(".//*[contains(@class,'prdct-desc-cntnr-ttl') or contains(@class,'product-brand') or @data-testid='brand-name']//text()")).strip()
        title_txt = " ".join(card.xpath(".//*[contains(@class,'prdct-desc-cntnr-name') or contains(@class,'product-name') or @data-testid='product-name']//text()")).strip()
        if not title_txt:
            title_txt = (link_el.get("title") or "").strip()
        if not title_txt:
            h_txt = " ".join(card.xpath(".//h2//text() | .//h3//text() | .//span[contains(@class,'name')]//text()")).strip()
            title_txt = h_txt
        full_name = f"{brand_txt} {title_txt}".strip() if (brand_txt and brand_txt.lower() not in title_txt.lower()) else (title_txt or _slug_to_name(full_url))

        # İndirimli & indirimsiz fiyat seçicileri
        cur_p_txt = " ".join(card.xpath(".//*[contains(@class,'prc-box-dscntd') or contains(@class,'discounted-price') or contains(@class,'price-item') or @data-testid='price-current-price']//text()")).strip()
        orig_p_txt = " ".join(card.xpath(".//*[contains(@class,'prc-box-orgnl') or contains(@class,'original-price') or self::del or self::s]//text()")).strip()
        cur_price = parse_tr_price(cur_p_txt)
        orig_price = parse_tr_price(orig_p_txt)
        if cur_price is None:
            all_txt = " ".join(t.strip() for t in card.itertext() if t.strip())
            m_prices = re.findall(r"(?:₺\s*)?\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*(?:TL|₺)|₺\s*\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?", all_txt, re.IGNORECASE)
            if m_prices:
                cur_price, orig_inferred = parse_tr_price_pair(" ".join(m_prices[:2]))
                if orig_price is None:
                    orig_price = orig_inferred

        rating_txt = " ".join(card.xpath(".//*[contains(@class,'rating-score') or @data-testid='rating-score']//text()")).strip()
        rating = parse_rating_value(rating_txt)

        rc_txt = " ".join(card.xpath(".//*[contains(@class,'ratingCount') or contains(@class,'rating-count') or @data-testid='review-count']//text()")).strip()
        rev_cnt = parse_review_count(rc_txt)

        seller_txt = " ".join(card.xpath(".//*[contains(@class,'seller-name') or contains(@class,'merchant-name')]//text()")).strip() or brand_txt

        imgs = card.xpath(".//img/@src | .//img/@data-src")
        img_url = next((str(im).strip() for im in imgs if str(im).strip().startswith("http")), "")

        card_low = " ".join(card.itertext()).lower()
        is_spon = ("sponsorlu" in card_low) or ("reklam" in card_low)

        items.append(
            build_manual_trendyol_item(
                name=full_name,
                url=full_url,
                price=cur_price,
                original_price=orig_price,
                rating=rating,
                review_count=rev_cnt,
                seller=seller_txt,
                brand=brand_txt,
                image_url=img_url,
                is_sponsored=is_spon,
                source_label="Trendyol (aktarım)",
                imported_at=imported_at,
            )
        )
    return items


def parse_trendyol_saved_page(content, filename: str = "") -> dict:
    """
    Kullanıcının kendi tarayıcısından kaydettiği Trendyol arama sayfasını
    (HTML, sayfa kaynağı metni veya Chrome HAR dosyası) ayrıştırır.
    """
    imported_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    if isinstance(content, bytes):
        raw_text = content.decode("utf-8-sig", errors="replace")
    elif isinstance(content, str):
        raw_text = content.lstrip("\ufeff")
    elif hasattr(content, "read"):
        data = content.read()
        raw_text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else str(data).lstrip("\ufeff")
    else:
        return {
            "status": "error",
            "message": "Desteklenmeyen dosya veya metin formatı.",
            "items": [],
            "found_raw": 0,
            "shown": 0,
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "imported_at": imported_at,
        }

    if not raw_text or not raw_text.strip():
        return {
            "status": "error",
            "message": "Yüklenen dosya veya yapıştırılan sayfa kaynağı boş.",
            "items": [],
            "found_raw": 0,
            "shown": 0,
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "imported_at": imported_at,
        }

    raw_items: list[dict] = []
    stripped = raw_text.strip()

    # 1) HAR (HTTP Archive) JSON desteği
    if filename.lower().endswith(".har") or (stripped.startswith("{") and '"entries"' in stripped[:2000]):
        try:
            har = json.loads(stripped)
            entries = (har.get("log") or {}).get("entries") or []
            saw_block = False
            for ent in entries:
                req_url = str((ent.get("request") or {}).get("url") or "").lower()
                if "trendyol.com" not in req_url:
                    continue
                resp_obj = ent.get("response") or {}
                body = (resp_obj.get("content") or {}).get("text") or ""
                if not body:
                    continue
                if resp_obj.get("status") in (403, 429):
                    saw_block = True
                    continue
                if body.lstrip().startswith("{"):
                    try:
                        j = json.loads(body)
                        prods = (j.get("result") or {}).get("products") or j.get("products") or []
                        if prods:
                            raw_items.extend(_extract_products_from_json_list(prods, imported_at))
                    except ValueError:
                        pass
                elif "<html" in body.lower() or "p-card-wrppr" in body or "ld+json" in body:
                    raw_items.extend(_extract_embedded_json_products(body, imported_at))
                    if not raw_items:
                        raw_items.extend(_extract_jsonld_items_from_html(body, imported_at))
                    if not raw_items:
                        raw_items.extend(_extract_dom_cards_from_html(body, imported_at))
            if not raw_items and saw_block:
                return {
                    "status": "blocked",
                    "message": "Yüklenen HAR dosyasında yalnızca Trendyol erişim engeli (403/429) yanıtları bulunuyor.",
                    "items": [],
                    "found_raw": 0,
                    "shown": 0,
                    "deduped": 0,
                    "dropped": 0,
                    "dropped_reasons": {},
                    "imported_at": imported_at,
                }
        except ValueError as exc:
            return {
                "status": "error",
                "message": f"HAR dosyası geçerli JSON değil: {exc}",
                "items": [],
                "found_raw": 0,
                "shown": 0,
                "deduped": 0,
                "dropped": 0,
                "dropped_reasons": {},
                "imported_at": imported_at,
            }
    else:
        # 2) Cloudflare / engel sayfası tespiti
        blocked_flag, block_reason = is_challenge_html(raw_text)
        if blocked_flag:
            return {
                "status": "blocked",
                "message": (
                    f"Engel sayfası kaydedilmiş ({block_reason}). "
                    "Lütfen kendi tarayıcınızda ürünlerin listelendiği arama sayfası açıldıktan sonra sayfayı kaydedip yükleyin."
                ),
                "items": [],
                "found_raw": 0,
                "shown": 0,
                "deduped": 0,
                "dropped": 0,
                "dropped_reasons": {},
                "imported_at": imported_at,
            }

        # 3) HTML katmanlı ayrıştırma: gömülü JSON -> JSON-LD -> çoklu DOM kart seçicileri
        raw_items = _extract_embedded_json_products(raw_text, imported_at)
        if not raw_items:
            raw_items = _extract_jsonld_items_from_html(raw_text, imported_at)
        if not raw_items:
            raw_items = _extract_dom_cards_from_html(raw_text, imported_at)

    if not raw_items:
        low = raw_text.lower()
        if any(k in low for k in ["sonuç bulunamadı", "ürün bulunamadı", "aramanızla eşleşen"]):
            return {
                "status": "empty",
                "message": "Yüklenen arama sayfasında eşleşen ürün bulunamadı.",
                "items": [],
                "found_raw": 0,
                "shown": 0,
                "deduped": 0,
                "dropped": 0,
                "dropped_reasons": {},
                "imported_at": imported_at,
            }
        return {
            "status": "parse_error",
            "message": (
                "Yüklenen HTML içinde ürün bulunamadı. Doğru Trendyol arama sayfasını "
                "('Web Sayfası, Yalnızca HTML' veya sayfa kaynağı olarak) kaydettiğinizden emin olun."
            ),
            "items": [],
            "found_raw": 0,
            "shown": 0,
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "imported_at": imported_at,
        }

    # Kalite filtresi + URL tekilleştirme
    found_raw = len(raw_items)
    seen_keys = set()
    clean_items = []
    deduped = 0
    dropped = 0
    dropped_reasons: dict[str, int] = {}

    for it in raw_items:
        u = str(it.get("url") or "").strip()
        if not u.startswith(("http://", "https://")):
            dropped += 1
            dropped_reasons["url_eksik"] = dropped_reasons.get("url_eksik", 0) + 1
            continue
        if not str(it.get("name") or "").strip():
            dropped += 1
            dropped_reasons["ad_eksik"] = dropped_reasons.get("ad_eksik", 0) + 1
            continue
        p = it.get("price")
        if p is None or p <= 0:
            dropped += 1
            dropped_reasons["fiyat_gecersiz"] = dropped_reasons.get("fiyat_gecersiz", 0) + 1
            logger.info("Trendyol aktarım ürünü geçersiz fiyat nedeniyle elendi: %s", it.get("name"))
            continue
        key = _extract_ty_key(u)
        if key in seen_keys:
            deduped += 1
            continue
        seen_keys.add(key)
        it["rank"] = len(clean_items) + 1
        clean_items.append(it)

    if not clean_items:
        return {
            "status": "parse_error",
            "message": f"{found_raw} ham kayıt bulundu ancak geçerli fiyat/link içeren ürün çıkarılamadı ({dropped_reasons}).",
            "items": [],
            "found_raw": found_raw,
            "shown": 0,
            "deduped": deduped,
            "dropped": dropped,
            "dropped_reasons": dropped_reasons,
            "imported_at": imported_at,
        }

    return {
        "status": "ok",
        "message": f"{len(clean_items)} ürün aktarıldı (ham: {found_raw}, tekrar: {deduped}, elenen: {dropped})",
        "items": clean_items,
        "found_raw": found_raw,
        "shown": len(clean_items),
        "deduped": deduped,
        "dropped": dropped,
        "dropped_reasons": dropped_reasons,
        "imported_at": imported_at,
    }


# ==================== CSV İÇE AKTARIM ====================
_CSV_COL_ALIASES = {
    "name": ["urun_adi", "ürün adı", "urun adi", "name", "product_name", "baslik", "başlık", "urun"],
    "brand": ["marka", "brand"],
    "url": ["url", "link", "product_url", "urun_linki", "ürün linki", "urun linki"],
    "price": ["fiyat", "price", "fiyat_tl", "fiyat (tl)", "satis_fiyati"],
    "original_price": ["indirimsiz_fiyat", "eski_fiyat", "original_price"],
    "rating": ["puan", "rating", "yildiz", "yıldız", "ort_puan"],
    "review_count": ["yorum_sayisi", "yorum sayısı", "yorum", "review_count", "reviews", "degerlendirme"],
    "seller": ["satici", "satıcı", "seller", "magaza", "mağaza"],
    "image_url": ["gorsel", "görsel", "image", "image_url"],
    "is_sponsored": ["sponsorlu", "is_sponsored", "reklam"],
}


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", str(h or "").replace("\ufeff", "").strip().replace("İ", "i").replace("I", "ı").lower())


def get_trendyol_csv_template() -> str:
    """Kullanıcının indirip doldurabileceği standart Trendyol CSV şablonunu üretir."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["urun_adi", "url", "fiyat", "puan", "yorum_sayisi", "satici", "marka"])
    writer.writerow([
        "Örnek C Vitamini Serum 30 ml",
        "https://www.trendyol.com/ornek-marka/c-vitamini-serum-p-123456789",
        "299,90",
        "4,6",
        "1240",
        "Örnek Mağaza",
        "Örnek Marka",
    ])
    return buf.getvalue()


def parse_trendyol_csv(file_or_text) -> tuple[pd.DataFrame, list[str]]:
    """
    Yüklenen CSV dosyasını veya metnini ayrıştırıp RESULT_COLUMNS şemasında
    Trendyol DataFrame'i ve satır bazlı hata/uyarı raporunu döndürür.
    """
    if isinstance(file_or_text, bytes):
        raw_text = file_or_text.decode("utf-8-sig", errors="replace")
    elif isinstance(file_or_text, str):
        raw_text = file_or_text.lstrip("\ufeff")
    elif hasattr(file_or_text, "read"):
        content = file_or_text.read()
        raw_text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else str(content).lstrip("\ufeff")
    else:
        return pd.DataFrame(columns=RESULT_COLUMNS), ["Desteklenmeyen CSV girdisi."]

    if not raw_text.strip():
        return pd.DataFrame(columns=RESULT_COLUMNS), ["CSV içeriği boş."]

    first_line = raw_text.splitlines()[0]
    sep = ";" if first_line.count(";") > first_line.count(",") else ","

    try:
        raw_df = pd.read_csv(io.StringIO(raw_text), sep=sep, dtype=str)
    except Exception as exc:
        return pd.DataFrame(columns=RESULT_COLUMNS), [f"CSV okunamadı: {exc}"]

    if raw_df.empty:
        return pd.DataFrame(columns=RESULT_COLUMNS), ["CSV dosyasında veri satırı bulunamadı."]

    norm_to_orig = {_norm_header(c): c for c in raw_df.columns}
    col_map: dict[str, str] = {}
    for target, aliases in _CSV_COL_ALIASES.items():
        for alias in aliases:
            if _norm_header(alias) in norm_to_orig:
                col_map[target] = norm_to_orig[_norm_header(alias)]
                break

    warnings: list[str] = []
    if "name" not in col_map and "url" not in col_map:
        return pd.DataFrame(columns=RESULT_COLUMNS), [
            "CSV içinde en az 'urun_adi' (name) veya 'url' (link) sütunu bulunmalıdır."
        ]

    imported_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    items = []
    seen_keys = set()

    for idx, row in raw_df.iterrows():
        row_no = idx + 2
        raw_name = "" if "name" not in col_map or pd.isna(row[col_map["name"]]) else str(row[col_map["name"]]).strip()
        raw_url = "" if "url" not in col_map or pd.isna(row[col_map["url"]]) else str(row[col_map["url"]]).strip()
        if not raw_name and not raw_url:
            warnings.append(f"Satır {row_no}: ürün adı ve link boş olduğu için atlandı.")
            continue
        if not raw_name and raw_url:
            raw_name = _slug_to_name(raw_url)
        if not raw_url:
            raw_url = f"https://www.trendyol.com/manuel/{idx + 1}"
            warnings.append(f"Satır {row_no}: link eksikti, geçici yer tutucu atandı.")

        raw_price = None if "price" not in col_map or pd.isna(row[col_map["price"]]) else row[col_map["price"]]
        raw_orig = None if "original_price" not in col_map or pd.isna(row[col_map["original_price"]]) else row[col_map["original_price"]]
        raw_rating = None if "rating" not in col_map or pd.isna(row[col_map["rating"]]) else row[col_map["rating"]]
        raw_rev = None if "review_count" not in col_map or pd.isna(row[col_map["review_count"]]) else row[col_map["review_count"]]
        raw_seller = "" if "seller" not in col_map or pd.isna(row[col_map["seller"]]) else str(row[col_map["seller"]]).strip()
        raw_brand = "" if "brand" not in col_map or pd.isna(row[col_map["brand"]]) else str(row[col_map["brand"]]).strip()
        raw_img = "" if "image_url" not in col_map or pd.isna(row[col_map["image_url"]]) else str(row[col_map["image_url"]]).strip()
        raw_spon = False
        if "is_sponsored" in col_map and not pd.isna(row[col_map["is_sponsored"]]):
            raw_spon = str(row[col_map["is_sponsored"]]).strip().lower() in ("1", "true", "evet", "yes")

        item = build_manual_trendyol_item(
            name=raw_name,
            url=raw_url,
            price=raw_price,
            original_price=raw_orig,
            rating=raw_rating,
            review_count=raw_rev,
            seller=raw_seller,
            brand=raw_brand,
            image_url=raw_img,
            rank=len(items) + 1,
            is_sponsored=raw_spon,
            source_label="Trendyol (CSV)",
            imported_at=imported_at,
        )
        if raw_price is not None and str(raw_price).strip() and item["price"] is None:
            warnings.append(f"Satır {row_no}: '{raw_price}' geçerli pozitif fiyat olarak ayrıştırılamadı (None kaydedildi).")
        key = _extract_ty_key(item["url"])
        if key in seen_keys:
            warnings.append(f"Satır {row_no}: tekrarlı ürün linki atlandı ({item['name']}).")
            continue
        seen_keys.add(key)
        item["rank"] = len(items) + 1
        items.append(item)

    out_df = pd.DataFrame(items, columns=RESULT_COLUMNS) if items else pd.DataFrame(columns=RESULT_COLUMNS)
    return out_df, warnings


# ==================== RESMİ TRENDYOL SATICI / PARTNER API İSKELETİ ====================
class TrendyolPartnerAPIAdapter:
    """
    Resmi Trendyol Satıcı / Partner API istemci iskeleti.
    Kimlik bilgileri .env üzerinden okunur:
      - TRENDYOL_SUPPLIER_ID
      - TRENDYOL_API_KEY
      - TRENDYOL_API_SECRET
      - TRENDYOL_API_BASE_URL (opsiyonel, varsayılan: https://apigw.trendyol.com/integration)
    Anahtarlar tanımlı değilse adaptör devre dışı kalır ve ağ çağrısı yapmaz.
    """

    DEFAULT_BASE_URL = "https://apigw.trendyol.com/integration"

    def __init__(
        self,
        supplier_id: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
        base_url: str | None = None,
        timeout_sec: float = 15.0,
    ):
        self.supplier_id = (supplier_id if supplier_id is not None else os.getenv("TRENDYOL_SUPPLIER_ID", "")).strip()
        self.api_key = (api_key if api_key is not None else os.getenv("TRENDYOL_API_KEY", "")).strip()
        self.api_secret = (api_secret if api_secret is not None else os.getenv("TRENDYOL_API_SECRET", "")).strip()
        self.base_url = (base_url or os.getenv("TRENDYOL_API_BASE_URL", self.DEFAULT_BASE_URL)).strip().rstrip("/")
        self.timeout_sec = float(timeout_sec)

    @classmethod
    def from_env(cls) -> "TrendyolPartnerAPIAdapter":
        return cls()

    def is_configured(self) -> bool:
        return bool(self.supplier_id and self.api_key and self.api_secret)

    def _build_headers(self) -> dict[str, str]:
        token = base64.b64encode(f"{self.api_key}:{self.api_secret}".encode("utf-8")).decode("ascii")
        return {
            "Authorization": f"Basic {token}",
            "User-Agent": f"{self.supplier_id} - SelfIntegration",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def get_status(self) -> dict:
        if not self.is_configured():
            return {
                "status": "not_configured",
                "message": (
                    "Resmi Trendyol Satıcı/Partner API anahtarları (.env içinde "
                    "TRENDYOL_SUPPLIER_ID, TRENDYOL_API_KEY, TRENDYOL_API_SECRET) tanımlı değil."
                ),
                "items": [],
            }
        return {
            "status": "ok",
            "message": f"Trendyol Satıcı API yapılandırıldı (Supplier ID: {self.supplier_id}).",
            "items": [],
        }

    def fetch_seller_products(self, page: int = 0, size: int = 50, approved: bool = True) -> dict:
        if not self.is_configured():
            return self.get_status()
        endpoint = f"{self.base_url}/product/sellers/{self.supplier_id}/products"
        return {
            "status": "not_configured",
            "message": (
                f"Resmi API istemci iskeleti hazır ({endpoint}); canlı çağrı entegrasyonu "
                "onaylı satıcı anahtarları doğrulandığında etkinleştirilecektir."
            ),
            "items": [],
            "endpoint": endpoint,
            "params": {"page": int(page), "size": int(size), "approved": bool(approved)},
        }

    def fetch_product_questions(self, page: int = 0, size: int = 50) -> dict:
        if not self.is_configured():
            return self.get_status()
        endpoint = f"{self.base_url}/qna/sellers/{self.supplier_id}/questions/filter"
        return {
            "status": "not_configured",
            "message": f"Soru-Cevap API iskeleti hazır ({endpoint}).",
            "items": [],
            "endpoint": endpoint,
            "params": {"page": int(page), "size": int(size)},
        }
