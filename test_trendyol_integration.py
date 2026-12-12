import json
import os
import unittest
from unittest.mock import patch

import requests

import market_discovery as md
import trendyol_integration as ti


def _fake_response(status_code: int, text: str = "", headers: dict | None = None) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = text.encode("utf-8")
    if headers:
        resp.headers.update(headers)
    return resp


class TestTrendyolAndProductionDiscovery(unittest.TestCase):
    def setUp(self):
        ti.TRENDYOL_CIRCUIT_BREAKER.reset()
        ti.TRENDYOL_PRODUCT_CACHE.clear()
        md.N11_CIRCUIT_BREAKER.reset()
        md.SEARCH_RESULT_CACHE.clear()

    # --- 1. Fiyat, puan ve yorum normalizasyonu ---
    def test_price_rating_and_review_normalization(self):
        self.assertEqual(ti.parse_tr_price("1.402,50 TL"), 1402.5)
        self.assertEqual(ti.parse_tr_price("294,90 TL"), 294.9)
        self.assertEqual(ti.parse_tr_price("₺587"), 587.0)
        self.assertEqual(ti.parse_tr_price("299,90 TL - 499,90 TL"), 299.9)
        cur, orig = ti.parse_tr_price_pair("287,90 TL 279,90 TL")
        self.assertEqual((cur, orig), (279.9, 287.9))
        self.assertIsNone(ti.parse_tr_price("0 TL"))
        self.assertIsNone(ti.parse_tr_price("-50 TL"))
        self.assertIsNone(ti.parse_tr_price(None))

        self.assertEqual(ti.parse_rating_value("4,6"), 4.6)
        self.assertIsNone(ti.parse_rating_value("6.2"))
        self.assertIsNone(ti.parse_rating_value(0))
        self.assertIsNone(ti.parse_rating_value(""))

        self.assertEqual(ti.parse_review_count("1,2B"), 1200)
        self.assertEqual(ti.parse_review_count("(918)"), 918)
        self.assertIsNone(ti.parse_review_count(""))
        self.assertIsNone(ti.parse_review_count(None))

    # --- 2. 403 -> blocked + circuit breaker (retry YOK) ---
    def test_403_returns_blocked_and_circuit_breaker_prevents_retry(self):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            return _fake_response(403, "<html><title>Just a moment...</title></html>", {"Server": "cloudflare"})

        with patch("market_discovery.requests.get", side_effect=fake_get):
            res1 = md.search_market("c vitamini serum", platforms=["Trendyol"], platform_timeout=10.0)
            self.assertEqual(res1["platforms"]["Trendyol"]["status"], "blocked")
            self.assertEqual(res1["platforms"]["Trendyol"]["items"], [])
            first_calls = len(calls)
            self.assertGreaterEqual(first_calls, 1)

            res2 = md.search_market("c vitamini serum", platforms=["Trendyol"], platform_timeout=10.0)
            self.assertEqual(res2["platforms"]["Trendyol"]["status"], "blocked")
            self.assertEqual(len(calls), first_calls)

    # --- 3. 5xx retry backoff vs 403 no-retry ---
    def test_5xx_retries_with_backoff_then_succeeds(self):
        attempts = {"n": 0}
        n11_ld = json.dumps({
            "@type": "ItemList",
            "itemListElement": [{
                "item": {
                    "@type": "Product",
                    "name": "N11 Test Serum",
                    "url": "https://www.n11.com/urun/test-serum-1",
                    "offers": {"price": "249.90"},
                    "aggregateRating": {"ratingValue": "4.5", "reviewCount": "120"},
                }
            }],
        })
        ok_html = f'<html><script type="application/ld+json">{n11_ld}</script></html>'

        def fake_get(url, **kwargs):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return _fake_response(503, "Service Unavailable")
            return _fake_response(200, ok_html)

        with patch("market_discovery.requests.get", side_effect=fake_get):
            res = md.search_market("serum", platforms=["N11"], platform_timeout=10.0)
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(res["platforms"]["N11"]["status"], "ok")
        self.assertEqual(res["platforms"]["N11"]["count"], 1)

    # --- 4. Durum siniflandirma: empty & parse_error ---
    def test_n11_status_classification_empty_and_parse_error(self):
        with patch("market_discovery.requests.get", return_value=_fake_response(200, "<html><body>Aramanızla eşleşen sonuç bulunamadı</body></html>")):
            res_empty = md.search_market("xyz_olmayan_urun", platforms=["N11"], platform_timeout=10.0)
        self.assertEqual(res_empty["platforms"]["N11"]["status"], "empty")

        with patch("market_discovery.requests.get", return_value=_fake_response(200, "<html><body><div>Bilinmeyen yeni HTML</div></body></html>")):
            res_parse = md.search_market("serum", platforms=["N11"], platform_timeout=10.0)
        self.assertEqual(res_parse["platforms"]["N11"]["status"], "parse_error")

    # --- 5. Tekillestirme ve fiyat eleme sayaclari ---
    def test_dedup_and_invalid_price_dropping_counts(self):
        raw = [
            md._make_item("N11", 1, "Serum A", "https://www.n11.com/urun/a-1", "299,90 TL", rating=4.5, review_count=100),
            md._make_item("N11", 2, "Serum A Tekrar", "https://www.n11.com/urun/a-1?ref=x", "299,90 TL", rating=4.5, review_count=100),
            md._make_item("N11", 3, "Fiyatsiz Serum", "https://www.n11.com/urun/b-2", "0 TL"),
            md._make_item("N11", 4, "Link Eksik", "", "199 TL"),
            md._make_item("N11", 5, "Serum C", "https://www.n11.com/urun/c-3", "₺587"),
        ]
        clean, stats = md._normalize_and_filter_items(raw, limit=15, platform="N11")
        self.assertEqual(stats["found_raw"], 5)
        self.assertEqual(stats["shown"], 2)
        self.assertEqual(stats["deduped"], 1)
        self.assertEqual(stats["dropped"], 2)
        self.assertEqual(stats["dropped_reasons"]["fiyat_gecersiz"], 1)
        self.assertEqual(stats["dropped_reasons"]["url_eksik"], 1)
        self.assertEqual(len(clean), 2)
        self.assertIsNone(clean[1]["review_count"])  # Eksik yorum 0 degil None

    # --- 6. Platform izolasyonu & arama onbellegi ---
    def test_platform_isolation_and_search_cache(self):
        orig_amz = md._PLATFORM_ADAPTERS["Amazon TR"]
        call_cnt = {"amz": 0}
        try:
            def mock_amz(kw, limit=15, sort_by="relevance", timeout_sec=30.0):
                call_cnt["amz"] += 1
                return [
                    md._make_item("Amazon TR", 1, "Amazon Serum 1", "https://www.amazon.com.tr/dp/B000000001", 299.0, "Amazon.com.tr", 4.5, 250),
                    md._make_item("Amazon TR", 2, "Amazon Serum 2", "https://www.amazon.com.tr/dp/B000000002", 450.0, "Amazon.com.tr", 4.7, 500),
                ]

            md._PLATFORM_ADAPTERS["Amazon TR"] = mock_amz
            with patch(
                "market_discovery.requests.get",
                return_value=_fake_response(403, "<title>Just a moment...</title>", {"Server": "cloudflare"}),
            ):
                res1 = md.search_market("serum", platforms=["Trendyol", "Amazon TR"], platform_timeout=10.0, use_cache=True)
                res2 = md.search_market("serum", platforms=["Trendyol", "Amazon TR"], platform_timeout=10.0, use_cache=True)

            self.assertEqual(res1["platforms"]["Trendyol"]["status"], "blocked")
            self.assertEqual(res1["platforms"]["Amazon TR"]["status"], "ok")
            self.assertEqual(len(res1["results_df"]), 2)
            self.assertEqual(call_cnt["amz"], 1)  # 2. arama onbellekten geldi
            self.assertTrue(res2["platforms"]["Amazon TR"]["cached"])
        finally:
            md._PLATFORM_ADAPTERS["Amazon TR"] = orig_amz

    # --- 7. Manuel link JSON-LD parse & cache & 403 fallback ---
    def test_manual_link_json_ld_parse_and_403_fallback(self):
        sample_html = """
        <html><head>
        <script type="application/ld+json">
        {
          "@type": "Product",
          "name": "Örnek C Vitamini Serum 30 ml",
          "brand": {"@type": "Brand", "name": "DemoBrand"},
          "offers": {"price": "349.90", "seller": {"name": "Resmi Mağaza"}},
          "aggregateRating": {"ratingValue": "4.7", "reviewCount": "845"}
        }
        </script>
        </head></html>
        """
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            return _fake_response(200, sample_html)

        rl = ti.RateLimiter(min_interval_sec=0.0)
        cb = ti.CircuitBreaker(cooldown_sec=60.0)
        cache = ti.TTLCache(ttl_sec=60.0)
        url = "https://www.trendyol.com/demobrand/ornek-c-vitamini-serum-p-123456?boutiqueId=99"

        with patch("trendyol_integration.requests.get", side_effect=fake_get):
            r1 = ti.fetch_trendyol_product_url(url, rate_limiter=rl, circuit_breaker=cb, cache=cache)
            r2 = ti.fetch_trendyol_product_url(url, rate_limiter=rl, circuit_breaker=cb, cache=cache)

        self.assertEqual(r1["status"], "ok")
        self.assertTrue(r2["cached"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(list(r1["item"].keys()), md.RESULT_COLUMNS)
        self.assertEqual(r1["item"]["price"], 349.9)

        # 403 fallback (retry yok)
        cb2 = ti.CircuitBreaker(cooldown_sec=60.0)
        calls403 = []
        with patch("trendyol_integration.requests.get", side_effect=lambda u, **kw: (calls403.append(u), _fake_response(403, "<title>Just a moment...</title>", {"Server": "cloudflare"}))[1]):
            res_b = ti.fetch_trendyol_product_urls(
                ["https://www.trendyol.com/a/u1-p-111", "https://www.trendyol.com/b/u2-p-222", "https://www.trendyol.com/a/u1-p-111?x=1"],
                rate_limiter=rl,
                circuit_breaker=cb2,
                cache=ti.TTLCache(ttl_sec=60.0),
            )
        self.assertEqual(res_b["status"], "blocked")
        self.assertEqual(len(res_b["manual_needed"]), 2)
        self.assertEqual(res_b["duplicates_skipped"], 1)
        self.assertEqual(len(calls403), 1)

    # --- 8. Elle giris & CSV import ---
    def test_manual_entry_and_csv_import_schema_parity(self):
        tpl_df, tpl_warns = ti.parse_trendyol_csv(ti.get_trendyol_csv_template())
        self.assertEqual(len(tpl_df), 1)
        self.assertEqual(list(tpl_df.columns), md.RESULT_COLUMNS)
        self.assertEqual(tpl_warns, [])

        semi_csv = (
            "Ürün Adı;Link;Fiyat;Puan;Yorum Sayısı;Satıcı\n"
            "Serum Alpha;https://www.trendyol.com/x/alpha-p-10;310,90;4,6;420;Mağaza A\n"
            ";;;;;\n"
            "Serum Beta;https://www.trendyol.com/x/beta-p-20;₺587;;1,2B;Mağaza B\n"
            "Serum Beta Tekrar;https://www.trendyol.com/x/beta-p-20?ref=2;₺587;;1,2B;Mağaza B\n"
        )
        df, warns = ti.parse_trendyol_csv(semi_csv)
        self.assertEqual(len(df), 2)
        self.assertEqual(list(df.columns), md.RESULT_COLUMNS)
        self.assertEqual(df.iloc[0]["price"], 310.9)
        self.assertEqual(df.iloc[1]["price"], 587.0)
        self.assertEqual(df.iloc[1]["review_count"], 1200)
        self.assertTrue(df.iloc[1]["rating"] is None or str(df.iloc[1]["rating"]) == "nan")
        self.assertEqual(len(warns), 2)  # bos satir + tekrarli link

    # --- 9. Trendyol Arama Sayfasi Aktarimi (HTML / HAR / Cloudflare tespiti / tekillestirme) ---
    def test_trendyol_saved_page_html_cards_dedup_and_normalization(self):
        fixture_html = """
        <!DOCTYPE html>
        <html lang="tr"><body>
          <div class="p-card-wrppr">
            <a href="/purest/c-vitamini-serum-p-1001?boutiqueId=1">
              <img src="https://cdn.dsmcdn.com/img/1001.jpg" />
              <span class="prdct-desc-cntnr-ttl">The Purest</span>
              <span class="prdct-desc-cntnr-name">C Vitamini Serum 30 ml</span>
              <div class="prc-box-orgnl">420,00 TL</div>
              <div class="prc-box-dscntd">294,90 TL</div>
              <span class="rating-score">4,6</span>
              <span class="ratingCount">(1,2B)</span>
            </a>
          </div>
          <div class="p-card-wrppr">
            <a href="/purest/c-vitamini-serum-p-1001?boutiqueId=99">
              <span class="prdct-desc-cntnr-ttl">The Purest</span>
              <span class="prdct-desc-cntnr-name">C Vitamini Serum 30 ml Tekrar</span>
              <div class="prc-box-dscntd">294,90 TL</div>
            </a>
          </div>
          <div class="p-card-wrppr">
            <a href="/loreal/revitalift-serum-p-2002">
              <img src="https://cdn.dsmcdn.com/img/2002.jpg" />
              <span class="prdct-desc-cntnr-ttl">L'Oreal Paris</span>
              <span class="prdct-desc-cntnr-name">Revitalift Serum</span>
              <div class="prc-box-dscntd">₺587</div>
            </a>
          </div>
          <div class="p-card-wrppr">
            <a href="/marka/fiyatsiz-urun-p-3003">
              <span class="prdct-desc-cntnr-name">Fiyatsiz Urun</span>
              <div class="prc-box-dscntd">0 TL</div>
            </a>
          </div>
        </body></html>
        """
        res = ti.parse_trendyol_saved_page(fixture_html, filename="trendyol_arama.html")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["found_raw"], 4)
        self.assertEqual(res["shown"], 2)
        self.assertEqual(res["deduped"], 1)
        self.assertEqual(res["dropped"], 1)
        self.assertEqual(res["dropped_reasons"]["fiyat_gecersiz"], 1)
        self.assertTrue(bool(res["imported_at"]))

        it0, it1 = res["items"][0], res["items"][1]
        self.assertEqual(list(it0.keys()), md.RESULT_COLUMNS)
        self.assertEqual(it0["source_label"], "Trendyol (aktarım)")
        self.assertEqual(it0["brand"], "The Purest")
        self.assertEqual(it0["price"], 294.9)
        self.assertEqual(it0["original_price"], 420.0)
        self.assertEqual(it0["rating"], 4.6)
        self.assertEqual(it0["review_count"], 1200)
        self.assertEqual(it0["image_url"], "https://cdn.dsmcdn.com/img/1001.jpg")

        self.assertEqual(it1["price"], 587.0)
        self.assertIsNone(it1["rating"])
        self.assertIsNone(it1["review_count"])  # Eksik yorum None kalmali

    def test_trendyol_saved_page_challenge_and_empty_and_har(self):
        cf_html = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>cf-browser-verification</body></html>"
        r_cf = ti.parse_trendyol_saved_page(cf_html, filename="blocked.html")
        self.assertEqual(r_cf["status"], "blocked")
        self.assertIn("Engel", r_cf["message"])

        r_empty = ti.parse_trendyol_saved_page("   ", filename="empty.html")
        self.assertEqual(r_empty["status"], "error")

        har_payload = json.dumps({
            "log": {
                "entries": [{
                    "request": {"url": "https://apigw.trendyol.com/discovery-web-searchgw-service/v2/api/infinite-scroll/sr?q=serum"},
                    "response": {
                        "status": 200,
                        "content": {
                            "text": json.dumps({
                                "result": {
                                    "products": [{
                                        "name": "HAR Serum 30 ml",
                                        "brand": {"name": "HarBrand"},
                                        "url": "/harbrand/har-serum-p-99001",
                                        "price": {"discountedPrice": 1402.5, "originalPrice": 1650.0},
                                        "ratingScore": {"averageRating": 4.8, "totalCount": 310},
                                        "merchantName": "HarMagaza",
                                        "images": ["/ty1/99001.jpg"],
                                    }]
                                }
                            })
                        },
                    },
                }]
            }
        })
        r_har = ti.parse_trendyol_saved_page(har_payload, filename="capture.har")
        self.assertEqual(r_har["status"], "ok")
        self.assertEqual(r_har["shown"], 1)
        self.assertEqual(r_har["items"][0]["price"], 1402.5)
        self.assertEqual(r_har["items"][0]["source_label"], "Trendyol (aktarım)")

    # --- 10. Resmi API adaptoru & olu endpoint temizligi ---
    def test_partner_api_adapter_and_no_dead_endpoints(self):
        with patch.dict(os.environ, {"TRENDYOL_SUPPLIER_ID": "", "TRENDYOL_API_KEY": "", "TRENDYOL_API_SECRET": ""}, clear=False):
            adapter = ti.TrendyolPartnerAPIAdapter.from_env()
            self.assertFalse(adapter.is_configured())
            self.assertEqual(adapter.get_status()["status"], "not_configured")
            self.assertEqual(adapter.fetch_seller_products()["status"], "not_configured")

        for fname in ("market_discovery.py", "trendyol_integration.py"):
            with open(fname, "r", encoding="utf-8") as f:
                self.assertNotIn("public.trendyol.com", f.read())

    # --- 11. Hepsiburada bulut (headless/HTTP JSON-LD) fallback & 403 -> blocked ---
    def test_hepsiburada_cloud_http_fallback_and_blocked(self):
        md.HB_CIRCUIT_BREAKER.reset()
        hb_ld = json.dumps({
            "@type": "ItemList",
            "itemListElement": [{
                "item": {
                    "@type": "Product",
                    "name": "HB Bulut Test Serum 30 ml",
                    "url": "https://www.hepsiburada.com/hb-test-serum-p-HBCV000012345",
                    "offers": {"price": "349.90"},
                    "brand": {"name": "HBBrand"},
                    "aggregateRating": {"ratingValue": "4.6", "reviewCount": "210"},
                }
            }],
        })
        ok_html = f'<html><script type="application/ld+json">{hb_ld}</script></html>'

        with patch("market_discovery._can_use_local_chrome", return_value=False), \
             patch("market_discovery.requests.head", return_value=_fake_response(200)), \
             patch("market_discovery.sync_playwright", side_effect=RuntimeError("Chromium not installed in cloud")), \
             patch("market_discovery.requests.get", return_value=_fake_response(200, ok_html)):
            res_ok = md.search_market("serum", platforms=["Hepsiburada"], platform_timeout=10.0)

        self.assertEqual(res_ok["platforms"]["Hepsiburada"]["status"], "ok")
        self.assertEqual(res_ok["platforms"]["Hepsiburada"]["count"], 1)
        self.assertEqual(res_ok["platforms"]["Hepsiburada"]["items"][0]["price"], 349.9)

        md.HB_CIRCUIT_BREAKER.reset()
        with patch("market_discovery._can_use_local_chrome", return_value=False), \
             patch("market_discovery.requests.head", return_value=_fake_response(200)), \
             patch("market_discovery.sync_playwright", side_effect=RuntimeError("Chromium not installed in cloud")), \
             patch("market_discovery.requests.get", return_value=_fake_response(403, "<title>Just a moment...</title>", {"Server": "cloudflare"})):
            res_blk = md.search_market("serum", platforms=["Hepsiburada"], platform_timeout=10.0)

        self.assertEqual(res_blk["platforms"]["Hepsiburada"]["status"], "blocked")
        self.assertEqual(res_blk["platforms"]["Hepsiburada"]["items"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
