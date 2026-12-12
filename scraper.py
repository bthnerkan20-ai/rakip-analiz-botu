import json
import logging
import os
import re
import sys
from urllib.parse import urlparse
import requests
from playwright.sync_api import sync_playwright

logger = logging.getLogger("marjmetrik.scraper")

SYSTEM_CHROMIUM_PATHS = ("/usr/bin/chromium", "/usr/bin/chromium-browser")
CLOUD_WAF_403_HINT = (
    "Bulut sunucu IP'si WAF tarafından kısıtlandı; tarayıcınızdan kaydettiğiniz "
    ".html/.har dosyasını yükleyebilir veya yerelde çalıştırabilirsiniz"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
}


def find_system_chromium() -> str | None:
    """Returns system Chromium executable path on Linux cloud environments if available."""
    for path in SYSTEM_CHROMIUM_PATHS:
        if os.path.isfile(path):
            return path
    return None


def get_configured_proxy() -> str | None:
    """Reads optional PROXY_URL from environment or Streamlit secrets."""
    env_val = os.getenv("PROXY_URL", "").strip()
    if env_val:
        return env_val
    if "streamlit" in sys.modules:
        try:
            st_mod = sys.modules["streamlit"]
            if "PROXY_URL" in st_mod.secrets:
                sec_val = str(st_mod.secrets["PROXY_URL"] or "").strip()
                if sec_val:
                    return sec_val
        except Exception:
            pass
    return None


def get_requests_proxies() -> dict[str, str] | None:
    proxy = get_configured_proxy()
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def get_playwright_proxy() -> dict[str, str] | None:
    proxy = get_configured_proxy()
    if not proxy:
        return None
    parsed = urlparse(proxy)
    if parsed.username or parsed.password:
        scheme = parsed.scheme or "http"
        host = parsed.hostname or ""
        port_part = f":{parsed.port}" if parsed.port else ""
        cfg: dict[str, str] = {"server": f"{scheme}://{host}{port_part}"}
        if parsed.username:
            cfg["username"] = parsed.username
        if parsed.password:
            cfg["password"] = parsed.password
        return cfg
    return {"server": proxy}


def _can_use_desktop_chrome() -> bool:
    if os.getenv("HEPSIBURADA_HEADLESS", "").strip().lower() in ("1", "true", "yes"):
        return False
    if sys.platform == "win32":
        return True
    if sys.platform == "darwin":
        return os.path.exists("/Applications/Google Chrome.app")
    has_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
    return has_display and find_system_chromium() is None


def launch_chromium(
    playwright_obj,
    *,
    headless: bool = True,
    extra_args: list[str] | None = None,
    channel: str | None = None,
    timeout: int | None = None,
):
    """Launches Playwright Chromium, preferring system Chromium with sandbox-safe flags when present."""
    args = list(extra_args or [])
    sys_chromium = find_system_chromium()
    launch_kwargs: dict = {"headless": headless}

    if sys_chromium and (headless or channel is None):
        launch_kwargs["executable_path"] = sys_chromium
        for flag in ("--no-sandbox", "--disable-dev-shm-usage"):
            if flag not in args:
                args.append(flag)
    elif channel:
        launch_kwargs["channel"] = channel

    if args:
        launch_kwargs["args"] = args
    if timeout is not None:
        launch_kwargs["timeout"] = timeout
    proxy_cfg = get_playwright_proxy()
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg

    return playwright_obj.chromium.launch(**launch_kwargs)


def _safe_json_unescape(text: str) -> str:
    try:
        return json.loads(f'"{text}"').strip()
    except Exception:
        return text.strip()


def _parse_tr_price(raw_val) -> float | None:
    if raw_val is None:
        return None
    s = str(raw_val).strip()
    s = re.sub(r"[^\d.,]", "", s)
    if not s:
        return None
    # Örn: "1.299,90" -> "1299.90"
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _extract_hb_sku(url: str) -> str | None:
    match = re.search(r"-p[m]?-([A-Za-z0-9]+)", url, re.IGNORECASE)
    return match.group(1).upper() if match else None


def detect_platform(url: str) -> str:
    u = (url or "").lower()
    if "hepsiburada" in u:
        return "Hepsiburada"
    if "trendyol" in u:
        return "Trendyol"
    if "amazon." in u or "amzn." in u:
        return "Amazon TR"
    if "n11.com" in u:
        return "N11"
    return "Trendyol"


def fetch_product_price(url: str, *, _status_out: dict | None = None) -> dict | None:
    """Trendyol, Hepsiburada, Amazon TR ve N11 urun sayfalarindan fiyat, stok ve satici bilgisini ceker."""
    u_low = url.lower()
    is_hb = "hepsiburada" in u_low
    is_amz = ("amazon." in u_low) or ("amzn." in u_low)
    is_n11 = "n11.com" in u_low
    platform = detect_platform(url)
    use_headed = is_hb and _can_use_desktop_chrome()

    with sync_playwright() as p:
        browser = None
        if use_headed:
            try:
                browser = launch_chromium(
                    p,
                    headless=False,
                    channel="chrome",
                    extra_args=["--disable-blink-features=AutomationControlled", "--window-position=-2400,-2400"],
                )
            except Exception:
                browser = None
        if browser is None:
            browser = launch_chromium(
                p,
                headless=True,
                extra_args=["--disable-blink-features=AutomationControlled"],
            )
        context = browser.new_context(
            user_agent=HEADERS["User-Agent"],
            locale="tr-TR",
            viewport={"width": 1366, "height": 768},
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=35000)
            if resp and resp.status == 403:
                if _status_out is not None:
                    _status_out["status_code"] = 403
                if not get_configured_proxy():
                    logger.warning("[Scraper] HTTP 403 (%s): %s", platform, CLOUD_WAF_403_HINT)
                    if _status_out is not None:
                        _status_out["warning"] = CLOUD_WAF_403_HINT
            page.wait_for_timeout(3000 if (is_hb or is_amz) else 2000)

            # 1) Oncelikli yontem: JSON-LD (Trendyol, Hepsiburada, N11)
            scripts = page.locator('script[type="application/ld+json"]').all_inner_texts()
            for raw in scripts:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and item.get("@type") == "Product":
                        offers = item.get("offers", {})
                        if isinstance(offers, list) and offers:
                            offers = offers[0]
                        if not isinstance(offers, dict):
                            offers = {}
                        price_raw = offers.get("price") or offers.get("lowPrice")
                        price = _parse_tr_price(price_raw)
                        availability = str(offers.get("availability", "")).lower()
                        seller_obj = offers.get("seller") or item.get("brand") or {}
                        seller_name = seller_obj.get("name", "") if isinstance(seller_obj, dict) else str(seller_obj or "")

                        in_stock = "outofstock" not in availability
                        if in_stock:
                            sold_out_sel = (
                                "button:has-text('T\u00fckendi'), button:has-text('Stokta Yok'), "
                                ".add-to-basket-button.disabled, [data-test-id='out-of-stock']"
                            )
                            if page.locator(sold_out_sel).count() > 0:
                                in_stock = False

                        if price:
                            return {
                                "name": item.get("name", "Bilinmeyen \u00dcr\u00fcn"),
                                "price": price,
                                "in_stock": in_stock,
                                "seller": seller_name.strip(),
                                "platform": platform,
                            }

            # 2) Hepsiburada DOM yedegi
            if is_hb:
                for sel in ['[data-test-id="price-current-price"]', '[data-bind*="markupText"]', 'span[id="offering-price"]']:
                    el = page.locator(sel).first
                    if el.count() > 0:
                        price = _parse_tr_price(el.inner_text())
                        if price:
                            title_el = page.locator("h1").first
                            name = title_el.inner_text().strip() if title_el.count() > 0 else "Hepsiburada \u00dcr\u00fcn\u00fc"
                            in_stock = page.locator("button:has-text('T\u00fckendi'), [data-test-id='out-of-stock']").count() == 0
                            return {"name": name, "price": price, "in_stock": in_stock, "seller": "", "platform": platform}

            # 3) Amazon TR DOM tarayici
            if is_amz:
                amz_sels = [
                    "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
                    "#corePrice_feature_div .a-price .a-offscreen",
                    "#priceblock_ourprice",
                    "#priceblock_dealprice",
                    ".a-price .a-offscreen",
                ]
                price = None
                for sel in amz_sels:
                    el = page.locator(sel).first
                    if el.count() > 0:
                        price = _parse_tr_price(el.inner_text())
                        if price:
                            break
                title_el = page.locator("#productTitle, h1").first
                name = title_el.inner_text().strip() if title_el.count() > 0 else "Amazon TR \u00dcr\u00fcn\u00fc"
                seller_el = page.locator("#sellerProfileTriggerId, #merchant-info a").first
                seller_name = seller_el.inner_text().strip() if seller_el.count() > 0 else "Amazon.com.tr"
                avail_el = page.locator("#availability").first
                avail_txt = avail_el.inner_text().lower() if avail_el.count() > 0 else ""
                in_stock = not any(k in avail_txt for k in ["mevcut de\u011fil", "stokta yok", "t\u00fckendi", "unavailable"])
                if price:
                    return {"name": name, "price": price, "in_stock": in_stock, "seller": seller_name, "platform": platform}

            # 4) N11 DOM yedegi
            if is_n11:
                n11_sels = [".newPrice ins", 'meta[itemprop="price"]', ".priceContainer .newPrice", ".unf-p-summary-price"]
                price = None
                for sel in n11_sels:
                    el = page.locator(sel).first
                    if el.count() > 0:
                        raw_v = el.get_attribute("content") if sel.startswith("meta") else el.inner_text()
                        price = _parse_tr_price(raw_v)
                        if price:
                            break
                title_el = page.locator("h1.proName, h1").first
                name = title_el.inner_text().strip() if title_el.count() > 0 else "N11 \u00dcr\u00fcn\u00fc"
                seller_el = page.locator(".unf-p-seller-name, .sallerName, a[title*='Ma\u011faza']").first
                seller_name = seller_el.inner_text().strip() if seller_el.count() > 0 else ""
                in_stock = page.locator("button:has-text('T\u00fckendi'), .outOfStock, .soldOut").count() == 0
                if price:
                    return {"name": name, "price": price, "in_stock": in_stock, "seller": seller_name, "platform": platform}
        finally:
            browser.close()
    return None


# ==================== TRENDYOL YORUM & SORU-CEVAP ====================
def fetch_trendyol_reviews(url: str, max_reviews: int = 30) -> list[dict]:
    match = re.search(r"-p-(\d+)", url)
    content_id = match.group(1) if match else None
    merchant_match = re.search(r"merchantId=(\d+)", url)
    merchant_id = merchant_match.group(1) if merchant_match else ""

    if content_id:
        api_url = (
            f"https://apigw.trendyol.com/discovery-web-socialgw-service/api/review/{content_id}"
            f"?merchantId={merchant_id}&storefrontId=1&culture=tr-TR&order=5&orderBy=Direction&channelId=1&page=0&size={max_reviews}"
        )
        try:
            resp = requests.get(api_url, headers=HEADERS, proxies=get_requests_proxies(), timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("result", {}).get("productReviews", {}).get("content", [])
                reviews = []
                for item in content:
                    text = item.get("comment")
                    if text:
                        reviews.append({
                            "id": str(item.get("id")),
                            "rating": int(item.get("rate", 5)),
                            "text": text.strip(),
                        })
                if reviews:
                    return reviews[:max_reviews]
        except Exception:
            pass

    base_url = url.split("?")[0]
    reviews_url = base_url if base_url.endswith("/yorumlar") else f"{base_url}/yorumlar"
    collected = []

    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        page = browser.new_page(user_agent=HEADERS["User-Agent"])
        try:
            page.goto(reviews_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3000)
            html = page.content()

            scripts = page.locator('script[type="application/ld+json"]').all_inner_texts()
            for raw in scripts:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and "review" in item:
                        revs = item["review"] if isinstance(item["review"], list) else [item["review"]]
                        for idx, r in enumerate(revs):
                            body = r.get("reviewBody")
                            if body:
                                rating = r.get("reviewRating", {}).get("ratingValue", 5)
                                collected.append({
                                    "id": f"ld_{content_id}_{idx}",
                                    "rating": int(float(rating)),
                                    "text": body.strip(),
                                })

            if not collected:
                matches = re.findall(r'"id":(\d+).*?"rate":(\d+).*?"comment":"((?:\\.|[^"\\])*)"', html)
                for rid, rate, text in matches:
                    clean = _safe_json_unescape(text)
                    if clean:
                        collected.append({
                            "id": str(rid),
                            "rating": int(rate),
                            "text": clean,
                        })
        finally:
            browser.close()

    seen_texts = set()
    unique_reviews = []
    for r in collected:
        if r["text"] not in seen_texts:
            seen_texts.add(r["text"])
            unique_reviews.append(r)

    return unique_reviews[:max_reviews]


def fetch_trendyol_questions(url: str, max_questions: int = 25) -> list[dict]:
    match = re.search(r"-p-(\d+)", url)
    content_id = match.group(1) if match else None
    merchant_match = re.search(r"merchantId=(\d+)", url)
    merchant_id = merchant_match.group(1) if merchant_match else ""

    if content_id:
        endpoints = [
            f"https://apigw.trendyol.com/discovery-web-socialgw-service/api/questions/{content_id}/filter?merchantId={merchant_id}&storefrontId=1&culture=tr-TR&channelId=1&page=0&size={max_questions}",
            f"https://public-mdc.trendyol.com/discovery-web-socialgw-service/api/questions/{content_id}/filter?merchantId={merchant_id}&storefrontId=1&culture=tr-TR&channelId=1&page=0&size={max_questions}",
        ]
        for api_url in endpoints:
            try:
                resp = requests.get(api_url, headers=HEADERS, proxies=get_requests_proxies(), timeout=10)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data.get("result", {}).get("content", [])
                    questions = []
                    for item in content:
                        q_text = item.get("text")
                        ans_obj = item.get("answer") or {}
                        a_text = ans_obj.get("text") if isinstance(ans_obj, dict) else ""
                        if q_text:
                            questions.append({
                                "id": str(item.get("id", "")),
                                "question": q_text.strip(),
                                "answer": (a_text or "").strip(),
                            })
                    if questions:
                        return questions[:max_questions]
            except Exception:
                continue

    base_url = url.split("?")[0].rstrip("/")
    for suffix in ("/yorumlar", "/satici-sorulari"):
        if base_url.endswith(suffix):
            base_url = base_url[: -len(suffix)]
    qa_url = f"{base_url}/satici-sorulari"

    collected = []
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        page = browser.new_page(user_agent=HEADERS["User-Agent"])
        try:
            page.goto(qa_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3000)
            html = page.content()

            matches = re.findall(
                r'"id":(\d+)[^\}]{0,200}?"text":"((?:\\.|[^"\\])*)"[^\}]{0,400}?"answer":\{[^\}]{0,150}?"text":"((?:\\.|[^"\\])*)"',
                html,
            )
            for qid, q_raw, a_raw in matches:
                q_clean = _safe_json_unescape(q_raw)
                a_clean = _safe_json_unescape(a_raw)
                if len(q_clean) >= 5:
                    collected.append({"id": str(qid), "question": q_clean, "answer": a_clean})
        finally:
            browser.close()

    seen = set()
    unique_q = []
    for q in collected:
        if q["question"] not in seen:
            seen.add(q["question"])
            unique_q.append(q)

    return unique_q[:max_questions]


# ==================== HEPSİBURADA YORUM & SORU-CEVAP ====================
def fetch_hepsiburada_reviews(url: str, max_reviews: int = 30) -> list[dict]:
    """Hepsiburada Hermes API ve Playwright yedeği ile yorumları çeker."""
    sku = _extract_hb_sku(url)
    hb_headers = {**HEADERS, "Referer": url, "Origin": "https://www.hepsiburada.com"}

    if sku:
        api_url = (
            f"https://user-content-gw-hermes.hepsiburada.com/queryapi/v2/ApprovedUserContents"
            f"?skuList={sku}&page=0&size={max_reviews}&includeSiblingVariantContents=true"
        )
        try:
            resp = requests.get(api_url, headers=hb_headers, proxies=get_requests_proxies(), timeout=12)
            if resp.status_code == 200:
                payload = resp.json()
                rev_list = (
                    payload.get("data", {})
                    .get("approvedUserContent", {})
                    .get("approvedUserContentList", [])
                )
                reviews = []
                for item in rev_list:
                    rev_obj = item.get("review") or {}
                    text = rev_obj.get("content") if isinstance(rev_obj, dict) else ""
                    if text and len(text.strip()) >= 3:
                        reviews.append({
                            "id": f"hb_{item.get('id', '')}",
                            "rating": int(item.get("star", 5)),
                            "text": text.strip(),
                        })
                if reviews:
                    return reviews[:max_reviews]
        except Exception:
            pass

    # API yanıt vermezse Playwright ile -yorumlari sayfasından çek
    base_url = url.split("?")[0].rstrip("/")
    reviews_url = base_url if base_url.endswith("-yorumlari") else f"{base_url}-yorumlari"
    collected = []

    with sync_playwright() as p:
        browser = None
        if _can_use_desktop_chrome():
            try:
                browser = launch_chromium(
                    p,
                    headless=False,
                    channel="chrome",
                    extra_args=["--disable-blink-features=AutomationControlled", "--window-position=-2400,-2400"],
                )
            except Exception:
                browser = None
        if browser is None:
            browser = launch_chromium(
                p,
                headless=True,
                extra_args=["--disable-blink-features=AutomationControlled"],
            )
        context = browser.new_context(user_agent=HEADERS["User-Agent"], locale="tr-TR", viewport={"width": 1366, "height": 768})
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            page.goto(reviews_url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(3500)

            scripts = page.locator('script[type="application/ld+json"]').all_inner_texts()
            for raw in scripts:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and "review" in item:
                        revs = item["review"] if isinstance(item["review"], list) else [item["review"]]
                        for idx, r in enumerate(revs):
                            body = r.get("reviewBody")
                            if body:
                                rating = r.get("reviewRating", {}).get("ratingValue", 5)
                                collected.append({
                                    "id": f"hb_ld_{sku}_{idx}",
                                    "rating": int(float(rating)),
                                    "text": body.strip(),
                                })

            if not collected:
                cards = page.locator('[class*="ReviewCard-module"]').all()
                for idx, card in enumerate(cards[:max_reviews]):
                    try:
                        spans = card.locator("span").all_inner_texts()
                        longest = max((s.strip() for s in spans), key=len, default="")
                        if len(longest) >= 10:
                            stars = card.locator('[class*="star"], svg[fill="#F28B00"], svg[fill="#f28b00"]').count()
                            rating = stars if 1 <= stars <= 5 else 5
                            collected.append({
                                "id": f"hb_dom_{sku}_{idx}",
                                "rating": rating,
                                "text": longest,
                            })
                    except Exception:
                        continue
        finally:
            browser.close()

    seen = set()
    unique_revs = []
    for r in collected:
        if r["text"] not in seen:
            seen.add(r["text"])
            unique_revs.append(r)
    return unique_revs[:max_reviews]


def fetch_hepsiburada_questions(url: str, max_questions: int = 25) -> list[dict]:
    """Hepsiburada satıcı soru-cevap verisini API üzerinden çeker."""
    sku = _extract_hb_sku(url)
    if not sku:
        return []

    hb_headers = {**HEADERS, "Referer": url, "Origin": "https://www.hepsiburada.com"}
    endpoints = [
        f"https://user-content-gw-hermes.hepsiburada.com/queryapi/v2/ApprovedQuestions?skuList={sku}&page=0&size={max_questions}",
        f"https://user-content-gw-hermes.hepsiburada.com/queryapi/v2/Questions?sku={sku}&page=0&size={max_questions}",
    ]

    for api_url in endpoints:
        try:
            resp = requests.get(api_url, headers=hb_headers, proxies=get_requests_proxies(), timeout=12)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            data_node = payload.get("data") or {}
            q_list = (
                data_node.get("approvedQuestions", {}).get("approvedQuestionList")
                or data_node.get("content")
                or data_node.get("questions")
                or []
            )
            questions = []
            for idx, item in enumerate(q_list):
                q_text = item.get("question") or item.get("text") or ""
                if isinstance(q_text, dict):
                    q_text = q_text.get("content", "")
                answers = item.get("answers") or item.get("answer") or []
                a_text = ""
                if isinstance(answers, list) and answers:
                    first_a = answers[0]
                    a_text = first_a.get("answer") or first_a.get("text") or first_a.get("content") or ""
                elif isinstance(answers, dict):
                    a_text = answers.get("answer") or answers.get("text") or answers.get("content") or ""
                if q_text and len(str(q_text).strip()) >= 5:
                    questions.append({
                        "id": f"hb_q_{item.get('id', idx)}",
                        "question": str(q_text).strip(),
                        "answer": str(a_text).strip(),
                    })
            if questions:
                return questions[:max_questions]
        except Exception:
            continue

    return []


# ==================== ORTAK YÖNLENDİRİCİLER ====================
# ==================== AMAZON TR & N11 YORUM ====================
def fetch_amazon_reviews(url: str, max_reviews: int = 20) -> list[dict]:
    reviews = []
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True, extra_args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(user_agent=HEADERS["User-Agent"], locale="tr-TR", viewport={"width": 1366, "height": 768})
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(2500)
            cards = page.locator('[data-hook="review"]')
            for i in range(min(cards.count(), max_reviews)):
                card = cards.nth(i)
                rid = card.get_attribute("id") or f"amz_{i}"
                body_el = card.locator('[data-hook="review-body"]').first
                text = body_el.inner_text().strip() if body_el.count() > 0 else ""
                if not text:
                    continue
                rate_el = card.locator('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"]').first
                rate_txt = rate_el.inner_text() if rate_el.count() > 0 else "5"
                m = re.search(r"(\d)", rate_txt)
                rating = int(m.group(1)) if m else 5
                reviews.append({"id": rid, "rating": rating, "text": text})
        except Exception:
            pass
        finally:
            browser.close()
    return reviews


def fetch_n11_reviews(url: str, max_reviews: int = 20) -> list[dict]:
    reviews = []
    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True, extra_args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(user_agent=HEADERS["User-Agent"], locale="tr-TR", viewport={"width": 1366, "height": 768})
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(2000)
            # Once JSON-LD icindeki yorumlara bak
            for raw in page.locator('script[type="application/ld+json"]').all_inner_texts():
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and isinstance(item.get("review"), list):
                        for idx, rv in enumerate(item["review"][:max_reviews]):
                            txt = str(rv.get("reviewBody", "")).strip()
                            if not txt:
                                continue
                            rt = rv.get("reviewRating", {})
                            rating = int(float(rt.get("ratingValue", 5))) if isinstance(rt, dict) else 5
                            reviews.append({"id": f"n11_{idx}_{abs(hash(txt)) % 100000}", "rating": rating, "text": txt})
            # DOM yedegi
            if not reviews:
                cards = page.locator("li.comment, .review-item")
                for i in range(min(cards.count(), max_reviews)):
                    txt = cards.nth(i).locator("p").first.inner_text().strip() if cards.nth(i).locator("p").count() > 0 else ""
                    if txt:
                        reviews.append({"id": f"n11_dom_{i}_{abs(hash(txt)) % 100000}", "rating": 5, "text": txt})
        except Exception:
            pass
        finally:
            browser.close()
    return reviews[:max_reviews]


def fetch_product_meta(url: str) -> dict:
    """Linkten platform, urun adi, satici ve fiyat bilgisini otomatik ceker (Auto-Fill)."""
    plat = detect_platform(url)
    status_info: dict = {}
    data = fetch_product_price(url, _status_out=status_info)
    if data:
        return {
            "platform": data.get("platform") or plat,
            "name": str(data.get("name", "")).strip(),
            "seller": str(data.get("seller", "")).strip(),
            "price": data.get("price"),
            "in_stock": data.get("in_stock", True),
        }
    res = {"platform": plat, "name": "", "seller": "", "price": None, "in_stock": True}
    if status_info.get("warning"):
        res["warning"] = status_info["warning"]
    return res


def fetch_reviews(url: str, platform: str = "", max_reviews: int = 30) -> list[dict]:
    p = (platform or detect_platform(url)).lower()
    if "hepsiburada" in p or "hepsiburada" in url.lower():
        return fetch_hepsiburada_reviews(url, max_reviews=max_reviews)
    if "amazon" in p or "amazon." in url.lower() or "amzn." in url.lower():
        return fetch_amazon_reviews(url, max_reviews=min(max_reviews, 20))
    if "n11" in p or "n11.com" in url.lower():
        return fetch_n11_reviews(url, max_reviews=min(max_reviews, 20))
    return fetch_trendyol_reviews(url, max_reviews=max_reviews)


def fetch_questions(url: str, platform: str = "", max_questions: int = 25) -> list[dict]:
    p = (platform or detect_platform(url)).lower()
    if "hepsiburada" in p or "hepsiburada" in url.lower():
        return fetch_hepsiburada_questions(url, max_questions=max_questions)
    if "trendyol" in p or "trendyol" in url.lower():
        return fetch_trendyol_questions(url, max_questions=max_questions)
    return []
