import json
import re
import requests
from playwright.sync_api import sync_playwright

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
}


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


def fetch_product_price(url: str) -> dict | None:
    """Trendyol ve Hepsiburada ürün sayfalarından fiyat ve stok bilgisini çeker."""
    is_hb = "hepsiburada" in url.lower()

    with sync_playwright() as p:
        launch_kwargs = {
            "headless": not is_hb,
            "args": ["--disable-blink-features=AutomationControlled"] + (["--window-position=-2400,-2400"] if is_hb else []),
        }
        if is_hb:
            launch_kwargs["channel"] = "chrome"
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=HEADERS["User-Agent"],
            locale="tr-TR",
            viewport={"width": 1366, "height": 768},
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(3000 if is_hb else 2000)

            # 1) Öncelikli yöntem: JSON-LD (Hem Trendyol hem Hepsiburada destekler)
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
                        if isinstance(offers, list):
                            offers = offers[0]
                        price_raw = offers.get("price") or offers.get("lowPrice")
                        price = _parse_tr_price(price_raw)
                        availability = str(offers.get("availability", "")).lower()

                        in_stock = "outofstock" not in availability
                        if in_stock:
                            sold_out_sel = (
                                "button:has-text('Tükendi'), button:has-text('Stokta Yok'), "
                                ".add-to-basket-button.disabled, [data-test-id='out-of-stock']"
                            )
                            if page.locator(sold_out_sel).count() > 0:
                                in_stock = False

                        if price:
                            return {
                                "name": item.get("name", "Bilinmeyen Ürün"),
                                "price": price,
                                "in_stock": in_stock,
                            }

            # 2) Hepsiburada DOM yedeği (JSON-LD bulunamazsa)
            if is_hb:
                price_selectors = [
                    '[data-test-id="price-current-price"]',
                    '[data-bind*="markupText"]',
                    'span[id="offering-price"]',
                ]
                for sel in price_selectors:
                    el = page.locator(sel).first
                    if el.count() > 0:
                        price = _parse_tr_price(el.inner_text())
                        if price:
                            title_el = page.locator("h1").first
                            name = title_el.inner_text().strip() if title_el.count() > 0 else "Hepsiburada Ürünü"
                            in_stock = page.locator("button:has-text('Tükendi'), [data-test-id='out-of-stock']").count() == 0
                            return {"name": name, "price": price, "in_stock": in_stock}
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
            resp = requests.get(api_url, headers=HEADERS, timeout=10)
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
        browser = p.chromium.launch(headless=True)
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
                resp = requests.get(api_url, headers=HEADERS, timeout=10)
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
        browser = p.chromium.launch(headless=True)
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
            resp = requests.get(api_url, headers=hb_headers, timeout=12)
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
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled", "--window-position=-2400,-2400"],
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
            resp = requests.get(api_url, headers=hb_headers, timeout=12)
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
def fetch_reviews(url: str, platform: str = "", max_reviews: int = 30) -> list[dict]:
    low = f"{platform} {url}".lower()
    if "hepsiburada" in low:
        return fetch_hepsiburada_reviews(url, max_reviews=max_reviews)
    if "trendyol" in low:
        return fetch_trendyol_reviews(url, max_reviews=max_reviews)
    return []


def fetch_questions(url: str, platform: str = "", max_questions: int = 25) -> list[dict]:
    low = f"{platform} {url}".lower()
    if "hepsiburada" in low:
        return fetch_hepsiburada_questions(url, max_questions=max_questions)
    if "trendyol" in low:
        return fetch_trendyol_questions(url, max_questions=max_questions)
    return []