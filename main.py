import sys
import zlib
import pandas as pd
import pyodbc
from analytics import analyze_price_anomaly
from notifier import send_telegram_message
from alerts import load_alert_config, log_alert
from scraper import fetch_product_price, fetch_questions, fetch_reviews

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

CONN_STR = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    "SERVER=localhost;"
    "DATABASE=RakipAnalizDb;"
    "Trusted_Connection=yes;"
    "TrustServerCertificate=yes;"
)


def ensure_tables(cur):
    cur.execute("""
        IF COL_LENGTH('dbo.PriceHistory', 'in_stock') IS NULL
            ALTER TABLE dbo.PriceHistory ADD in_stock BIT DEFAULT 1;
    """)
    cur.execute("""
        IF OBJECT_ID('dbo.Questions', 'U') IS NULL
        CREATE TABLE dbo.Questions (
            question_id INT IDENTITY(1,1) PRIMARY KEY,
            product_id INT NOT NULL,
            external_question_id NVARCHAR(100) NULL,
            question_text NVARCHAR(MAX) NOT NULL,
            answer_text NVARCHAR(MAX) NULL,
            scraped_at DATETIME DEFAULT GETDATE(),
            FOREIGN KEY (product_id) REFERENCES Products(product_id)
        );
    """)


def classify_review(rating: int, text: str) -> tuple[str, str]:
    if rating >= 4:
        return "Olumlu", "Olumlu"
    t = text.replace("I", "ı").replace("İ", "i").lower()
    if any(k in t for k in ["kargo", "paket", "kutu", "akıt", "sızıntı", "kırık", "dökül", "ezik", "geç geldi"]):
        return "Olumsuz", "Kargo/Paketleme"
    if any(k in t for k in ["bozuk", "kalitesiz", "orijinal değil", "sahte", "koku", "sivilce", "alerji", "yanma", "işe yaram", "etki"]):
        return "Olumsuz", "Kalite/Kusur"
    if any(k in t for k in ["fiyat", "pahalı", "değmez"]):
        return "Olumsuz", "Fiyat/Performans"
    if any(k in t for k in ["yanlış", "eksik", "farklı ürün"]):
        return "Olumsuz", "Yanlış/Eksik Ürün"
    return "Olumsuz", "Diğer Şikayet"


def _fit_str(val, max_len):
    s = "" if val is None else str(val)
    return s[:max_len] if (max_len and max_len > 0 and len(s) > max_len) else s


def _normalize_ext_id(raw_id, text: str, col_meta: dict):
    dtype = col_meta["data_type"].lower()
    s_id = str(raw_id or "").strip()
    if dtype in ("int", "bigint", "smallint"):
        if s_id.isdigit():
            val = int(s_id)
            return (zlib.crc32(s_id.encode("utf-8")) & 0x7FFFFFFF) if (dtype == "int" and val > 2147483647) else val
        return zlib.crc32(f"{s_id}:{text}".encode("utf-8")) & 0x7FFFFFFF
    if not s_id:
        s_id = f"hash_{zlib.crc32(text.encode('utf-8')) & 0x7FFFFFFF}"
    return _fit_str(s_id, col_meta["max_len"])


def run_tracker():
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        ensure_tables(cur)
        conn.commit()

        cur.execute("""
            SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH
            FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Reviews'
        """)
        rev_meta = {r[0].lower(): {"name": r[0], "data_type": r[1], "max_len": r[2]} for r in cur.fetchall()}
        ext_col_meta = next((rev_meta[c] for c in ("external_review_id", "source_review_id", "platform_review_id", "trendyol_review_id") if c in rev_meta), None)
        text_max = rev_meta.get("review_text", {}).get("max_len")
        sent_max = rev_meta.get("sentiment", {}).get("max_len")
        cat_max = rev_meta.get("complaint_category", {}).get("max_len")

        cur.execute("SELECT product_id, platform, product_name, product_url FROM Products")
        for product_id, platform, product_name, url in cur.fetchall():
            print(f"[TARANIYOR] {product_name} ({platform})")
            try:
                data = fetch_product_price(url)
                if data:
                    new_price = data["price"]
                    new_stock = 1 if data.get("in_stock", True) else 0
                    cur.execute("SELECT TOP 1 price, in_stock FROM PriceHistory WHERE product_id = ? ORDER BY scraped_at DESC", (product_id,))
                    prev_row = cur.fetchone()
                    cur.execute("INSERT INTO PriceHistory (product_id, price, in_stock) VALUES (?, ?, ?)", (product_id, new_price, new_stock))
                    conn.commit()

                    cur.execute("SELECT scraped_at, price FROM PriceHistory WHERE product_id = ? ORDER BY scraped_at ASC", (product_id,))
                    anomali = analyze_price_anomaly(pd.DataFrame.from_records(cur.fetchall(), columns=["scraped_at", "price"]))

                    alert_cfg = load_alert_config()
                    if prev_row:
                        old_price = float(prev_row[0])
                        old_stock = int(prev_row[1]) if prev_row[1] is not None else 1
                        _price_alert_sent = False

                        if old_price > 0 and new_price < old_price:
                            diff = ((old_price - new_price) / old_price) * 100
                            if alert_cfg.get("notify_price", True) and diff >= float(alert_cfg.get("price_drop_pct", 5.0)):
                                send_telegram_message(
                                    f"\U0001f4c9 [MarjMetrik] F\u0130YAT SAVA\u015eI / D\u00dc\u015e\u00dc\u015e! ({anomali['badge']})\n"
                                    f"Platform: {platform} | \u00dcr\u00fcn: {product_name}\n"
                                    f"Eski: {old_price:.2f} TL -> Yeni: {new_price:.2f} TL (-%{diff:.1f})\n"
                                    f"Ort: {anomali['mean']:.2f} TL | Z: {anomali['z_score']:+.2f}\nLink: {url}"
                                )
                                log_alert("Fiyat D\u00fc\u015f\u00fc\u015f\u00fc", product_name, platform, f"{old_price:.2f} -> {new_price:.2f} TL (-%{diff:.1f})")
                                _price_alert_sent = True

                        elif old_price > 0 and new_price > old_price:
                            diff_up = ((new_price - old_price) / old_price) * 100
                            if alert_cfg.get("notify_price", True) and diff_up >= float(alert_cfg.get("price_rise_pct", 10.0)):
                                send_telegram_message(
                                    f"\U0001f4c8 [MarjMetrik] RAK\u0130P F\u0130YAT ARTIRDI! ({anomali['badge']})\n"
                                    f"Platform: {platform} | \u00dcr\u00fcn: {product_name}\n"
                                    f"Eski: {old_price:.2f} TL -> Yeni: {new_price:.2f} TL (+%{diff_up:.1f})\n"
                                    f"Ort: {anomali['mean']:.2f} TL | Z: {anomali['z_score']:+.2f}\nLink: {url}"
                                )
                                log_alert("Fiyat Art\u0131\u015f\u0131", product_name, platform, f"{old_price:.2f} -> {new_price:.2f} TL (+%{diff_up:.1f})")
                                _price_alert_sent = True

                        if (not _price_alert_sent) and alert_cfg.get("notify_zscore", True) and anomali.get("count", 0) >= 3 and abs(anomali.get("z_score", 0.0)) >= 2.0:
                            send_telegram_message(
                                f"\u26a1 [MarjMetrik] Z-SKORU ANOMAL\u0130S\u0130! ({anomali['badge']})\n"
                                f"Platform: {platform} | \u00dcr\u00fcn: {product_name}\n"
                                f"G\u00fcncel: {new_price:.2f} TL | Ort: {anomali['mean']:.2f} TL | Z: {anomali['z_score']:+.2f}\nLink: {url}"
                            )
                            log_alert("Z-Skoru Anomalisi", product_name, platform, f"{new_price:.2f} TL (Z: {anomali['z_score']:+.2f})")

                        if alert_cfg.get("notify_stock", True):
                            if old_stock == 1 and new_stock == 0:
                                send_telegram_message(
                                    f"\U0001f6a8 [MarjMetrik] FIRSAT: RAK\u0130P STO\u011eU T\u00dcKEND\u0130! ({platform})\n"
                                    f"\u00dcr\u00fcn: {product_name}\nFiyat/reklam avantaj\u0131 i\u00e7in f\u0131rsat a\u00e7\u0131k.\nLink: {url}"
                                )
                                log_alert("Stok T\u00fckendi", product_name, platform, "Rakip stok d\u0131\u015f\u0131 kald\u0131 (F\u0131rsat)")
                            elif old_stock == 0 and new_stock == 1:
                                send_telegram_message(
                                    f"\u2705 [MarjMetrik] \u00dcR\u00dcN TEKRAR STO\u011eA G\u0130RD\u0130! ({platform})\n"
                                    f"\u00dcr\u00fcn: {product_name} ({new_price:.2f} TL)\nLink: {url}"
                                )
                                log_alert("Sto\u011fa Girdi", product_name, platform, f"Tekrar stokta ({new_price:.2f} TL)")

                alert_cfg = load_alert_config()
                yeni_yorum = 0
                yeni_kriz_yorum = 0
                for rev in fetch_reviews(url, platform=platform, max_reviews=30):
                    try:
                        clean_text = _fit_str(rev.get("text", ""), text_max)
                        if not clean_text:
                            continue
                        rating = int(rev.get("rating", 5))
                        sentiment, category = classify_review(rating, clean_text)
                        sentiment, category = _fit_str(sentiment, sent_max), _fit_str(category, cat_max)

                        if ext_col_meta:
                            ext_col = ext_col_meta["name"]
                            ext_val = _normalize_ext_id(rev.get("id"), clean_text, ext_col_meta)
                            cur.execute(
                                f"SELECT 1 FROM Reviews WHERE {ext_col} = ? OR (product_id = ? AND CAST(review_text AS NVARCHAR(MAX)) = ?)",
                                (ext_val, product_id, clean_text),
                            )
                            if cur.fetchone():
                                continue
                            cur.execute(
                                f"INSERT INTO Reviews (product_id, {ext_col}, rating, sentiment, complaint_category, review_text) VALUES (?, ?, ?, ?, ?, ?)",
                                (product_id, ext_val, rating, sentiment, category, clean_text),
                            )
                        else:
                            cur.execute("SELECT 1 FROM Reviews WHERE product_id = ? AND CAST(review_text AS NVARCHAR(MAX)) = ?", (product_id, clean_text))
                            if cur.fetchone():
                                continue
                            cur.execute(
                                "INSERT INTO Reviews (product_id, rating, sentiment, complaint_category, review_text) VALUES (?, ?, ?, ?, ?)",
                                (product_id, rating, sentiment, category, clean_text),
                            )
                        yeni_yorum += 1
                        if rating <= 2:
                            yeni_kriz_yorum += 1
                    except Exception:
                        continue

                yeni_soru = 0
                for q in fetch_questions(url, platform=platform, max_questions=25):
                    try:
                        q_text = str(q.get("question", "")).strip()
                        if not q_text:
                            continue
                        cur.execute("SELECT 1 FROM Questions WHERE product_id = ? AND CAST(question_text AS NVARCHAR(MAX)) = ?", (product_id, q_text))
                        if cur.fetchone():
                            continue
                        cur.execute(
                            "INSERT INTO Questions (product_id, external_question_id, question_text, answer_text) VALUES (?, ?, ?, ?)",
                            (product_id, _fit_str(q.get("id", ""), 100), q_text, str(q.get("answer", "")).strip()),
                        )
                        yeni_soru += 1
                    except Exception:
                        continue

                conn.commit()
                if alert_cfg.get("notify_crisis", True) and yeni_kriz_yorum >= int(alert_cfg.get("crisis_min_neg", 2)):
                    send_telegram_message(
                        f"\U0001f525 [MarjMetrik] YORUM KR\u0130Z\u0130 ALARMI! ({platform})\n"
                        f"\u00dcr\u00fcn: {product_name}\n"
                        f"Son taramada {yeni_kriz_yorum} adet yeni 1-2\u2b50 olumsuz yorum tespit edildi!\nLink: {url}"
                    )
                    log_alert("Yorum Krizi", product_name, platform, f"+{yeni_kriz_yorum} adet 1-2\u2b50 yeni olumsuz yorum")
                print(f"   -> +{yeni_yorum} yeni yorum, +{yeni_soru} yeni soru-cevap kaydedildi.")
            except Exception as e:
                print(f"   [ÜRÜN HATASI] {product_name}: {e}")


if __name__ == "__main__":
    run_tracker()