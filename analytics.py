import math
import re
from collections import Counter
import numpy as np
import pandas as pd
from scipy import stats

TR_STOPWORDS = {
    "ve", "veya", "ama", "fakat", "ancak", "ile", "için", "gibi", "kadar", "daha",
    "çok", "en", "bir", "bu", "şu", "o", "da", "de", "ki", "mi", "mı", "mu", "mü",
    "ben", "sen", "biz", "siz", "bana", "sana", "beni", "olarak", "her", "hiç",
    "var", "yok", "olan", "oldu", "olmuş", "değil", "diye", "sonra", "önce",
    "zaten", "bile", "hem", "ise", "ne", "ya", "tüm", "hep", "az", "tam", "gerçekten",
    "ürün", "ürünü", "ürünün", "aldım", "geldi", "ettim", "olsun", "teşekkürler",
    "merhaba", "acaba", "iyi", "günler", "kolay", "gelsin", "ederim", "lütfen",
}


def tr_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def tokenize_tr(text: str) -> list[str]:
    if not isinstance(text, str):
        return []
    words = re.findall(r"[a-zçğıöşü]+", tr_lower(text))
    return [w for w in words if len(w) > 2 and w not in TR_STOPWORDS]


def extract_ngrams(texts: list[str], n: int = 2, top_k: int = 10) -> pd.DataFrame:
    """Metin listesinden en sık geçen n-gram (2'li veya 3'lü) kelime kalıplarını çıkarır."""
    counter = Counter()
    for raw in texts:
        filtered = tokenize_tr(raw)
        if len(filtered) >= n:
            for i in range(len(filtered) - n + 1):
                gram = " ".join(filtered[i : i + n])
                counter[gram] += 1

    if not counter:
        return pd.DataFrame(columns=["Kalıp İfade", "Tekrar Sayısı"])

    return pd.DataFrame(counter.most_common(top_k), columns=["Kalıp İfade", "Tekrar Sayısı"])


def wilson_lower_bound(positive: int, total: int, z: float = 1.96) -> float:
    """
    %95 güven aralıklı Wilson Alt Sınır Skoru (0-100 arası).
    Az yorumlu 5 yıldızlı ürünlerin çok yorumlu güçlü ürünleri geçmesini engeller.
    """
    if total <= 0:
        return 0.0
    p = positive / total
    denom = 1 + (z * z) / total
    center = p + (z * z) / (2 * total)
    margin = z * math.sqrt((p * (1 - p) + (z * z) / (4 * total)) / total)
    return round(max(0.0, (center - margin) / denom) * 100, 1)


def analyze_price_anomaly(price_df: pd.DataFrame) -> dict:
    """
    Fiyat serisi üzerinde Z-skoru, Değişim Katsayısı (CV%) ve sahte indirim analizi yapar.
    """
    if price_df is None or price_df.empty:
        return {
            "count": 0,
            "current": None,
            "mean": None,
            "std": 0.0,
            "cv_pct": 0.0,
            "min": None,
            "max": None,
            "z_score": 0.0,
            "pct_vs_mean": 0.0,
            "status": "Veri Yok",
            "badge": "⚪ Veri Yok",
            "detail": "Henüz fiyat geçmişi kaydedilmedi.",
            "is_fake_discount": False,
        }

    prices = price_df["price"].astype(float).reset_index(drop=True)
    n = len(prices)
    current = float(prices.iloc[-1])
    mean_val = float(prices.mean())
    std_val = float(prices.std(ddof=1)) if n >= 2 else 0.0
    cv_pct = (std_val / mean_val * 100) if mean_val > 0 else 0.0
    min_val = float(prices.min())
    max_val = float(prices.max())
    pct_vs_mean = ((current - mean_val) / mean_val * 100) if mean_val > 0 else 0.0
    z_score = ((current - mean_val) / std_val) if std_val > 0 else 0.0

    if n < 3:
        return {
            "count": n,
            "current": current,
            "mean": mean_val,
            "std": std_val,
            "cv_pct": cv_pct,
            "min": min_val,
            "max": max_val,
            "z_score": z_score,
            "pct_vs_mean": pct_vs_mean,
            "status": "Veri Birikiyor",
            "badge": "⏳ Veri Birikiyor",
            "detail": f"İstatistiksel anomali tespiti için en az 3 fiyat kaydı gerekir (mevcut: {n}).",
            "is_fake_discount": False,
        }

    prev = float(prices.iloc[-2])
    recent_peak = float(prices.tail(5).max())
    is_fake_discount = False

    if current < prev and recent_peak > mean_val * 1.04 and current >= mean_val * 0.97:
        is_fake_discount = True
        status = "Sahte İndirim Şüphesi"
        badge = "⚠️ Sahte İndirim"
        detail = (
            f"Fiyat {prev:.2f} TL'den {current:.2f} TL'ye düşmüş görünse de geçmiş ortalamanın "
            f"({mean_val:.2f} TL) belirgin altında değil (Z={z_score:+.2f}). Önce zam yapıp indirim gösterme ihtimali var."
        )
    elif z_score <= -1.5 or (current <= min_val and pct_vs_mean <= -8.0):
        status = "Gerçek Fırsat"
        badge = "🔥 Gerçek Fırsat"
        detail = (
            f"Güncel fiyat ortalamanın %{abs(pct_vs_mean):.1f} altında (Z={z_score:+.2f}). "
            f"İstatistiksel olarak anlamlı bir düşüş."
        )
    elif z_score >= 1.5 or pct_vs_mean >= 10.0:
        status = "Anormal Zam"
        badge = "🚨 Anormal Zam"
        detail = (
            f"Güncel fiyat geçmiş ortalamanın %{pct_vs_mean:.1f} üzerinde (Z={z_score:+.2f}). "
            f"Olağan dışı fiyat artışı."
        )
    else:
        status = "Stabil"
        badge = "✅ Stabil Fiyat"
        detail = (
            f"Fiyat geçmiş ortalama ({mean_val:.2f} TL) bandında normal seyrediyor "
            f"(Z={z_score:+.2f} | Volatilite CV: %{cv_pct:.1f})."
        )

    return {
        "count": n,
        "current": current,
        "mean": mean_val,
        "std": std_val,
        "cv_pct": cv_pct,
        "min": min_val,
        "max": max_val,
        "z_score": z_score,
        "pct_vs_mean": pct_vs_mean,
        "status": status,
        "badge": badge,
        "detail": detail,
        "is_fake_discount": is_fake_discount,
    }


def compute_bollinger_bands(price_df: pd.DataFrame, window: int = 7) -> pd.DataFrame:
    """Fiyat serisi için hareketli ortalama ve ±2 sigma Bollinger bantları hesaplar."""
    df = price_df.copy()
    df["price"] = df["price"].astype(float)
    df["scraped_at"] = pd.to_datetime(df["scraped_at"])
    df = df.sort_values("scraped_at").reset_index(drop=True)

    eff_window = min(window, max(2, len(df)))
    df["ma"] = df["price"].rolling(window=eff_window, min_periods=1).mean()
    df["std"] = df["price"].rolling(window=eff_window, min_periods=2).std().fillna(0.0)
    df["upper"] = df["ma"] + 2 * df["std"]
    df["lower"] = (df["ma"] - 2 * df["std"]).clip(lower=0)
    return df


def mann_whitney_rating_test(ratings_a: pd.Series, ratings_b: pd.Series) -> dict:
    """İki ürünün yıldız puanı dağılımları arasında Mann-Whitney U testi uygular."""
    a = ratings_a.dropna().astype(float).values
    b = ratings_b.dropna().astype(float).values

    if len(a) < 3 or len(b) < 3:
        return {
            "ok": False,
            "message": f"Mann-Whitney U testi için her iki üründe en az 3 yorum gerekir (Mevcut: {len(a)} ve {len(b)}).",
        }

    try:
        u_stat, p_val = stats.mannwhitneyu(a, b, alternative="two-sided")
        # Etki büyüklüğü (rank-biserial correlation)
        r_effect = 1 - (2 * u_stat) / (len(a) * len(b))
        significant = p_val < 0.05
        yorum = (
            f"p = {p_val:.4f} (< 0.05): İki ürünün müşteri puanı dağılımı istatistiksel olarak **anlamlı derecede farklı**."
            if significant
            else f"p = {p_val:.4f} (≥ 0.05): İki ürün arasındaki puan farkı istatistiksel olarak **anlamlı değil** (örneklem tesadüfü olabilir)."
        )
        return {
            "ok": True,
            "u_stat": float(u_stat),
            "p_value": float(p_val),
            "effect_size": float(r_effect),
            "significant": significant,
            "message": yorum,
        }
    except Exception as e:
        return {"ok": False, "message": f"Test hesaplanamadı: {e}"}


def chi_square_complaint_test(rev_a: pd.DataFrame, rev_b: pd.DataFrame, name_a: str, name_b: str) -> dict:
    """İki ürünün olumsuz yorum (1-3 ⭐) şikayet kategorileri dağılımına Ki-Kare testi uygular."""
    neg_a = rev_a[rev_a["rating"] <= 3]["complaint_category"].value_counts() if not rev_a.empty else pd.Series(dtype=int)
    neg_b = rev_b[rev_b["rating"] <= 3]["complaint_category"].value_counts() if not rev_b.empty else pd.Series(dtype=int)

    table = pd.DataFrame({name_a: neg_a, name_b: neg_b}).fillna(0).astype(int)
    table = table.loc[table.sum(axis=1) > 0]
    table = table.loc[:, table.sum(axis=0) > 0]

    if table.shape[0] < 2 or table.shape[1] < 2:
        return {
            "ok": False,
            "table": table,
            "message": "Ki-Kare testi için her iki üründe de en az 2 farklı şikayet kategorisi bulunmalıdır.",
        }

    try:
        chi2, p_val, dof, expected = stats.chi2_contingency(table.values)
        significant = p_val < 0.05
        low_expected = bool((expected < 5).any())
        yorum = (
            f"χ² = {chi2:.2f}, sd = {dof}, p = {p_val:.4f} (< 0.05): Şikayet türleri ürünlere göre **istatistiksel olarak farklılaşıyor**."
            if significant
            else f"χ² = {chi2:.2f}, sd = {dof}, p = {p_val:.4f} (≥ 0.05): Şikayet kategorisi dağılımları arasında **istatistiksel olarak anlamlı bir fark yok**."
        )
        if low_expected:
            yorum += " *(Not: Bazı hücrelerde beklenen frekans < 5 olduğu için yorum sayısı arttıkça test güçlenecektir.)*"
        return {
            "ok": True,
            "chi2": float(chi2),
            "p_value": float(p_val),
            "dof": int(dof),
            "significant": significant,
            "table": table,
            "message": yorum,
        }
    except Exception as e:
        return {"ok": False, "table": table, "message": f"Ki-Kare testi hesaplanamadı: {e}"}


def spearman_price_quality(summary_df: pd.DataFrame) -> dict:
    """Ürünler genelinde Fiyat–Ortalama Puan ve Fiyat–Şikayet Oranı Spearman korelasyonunu hesaplar."""
    valid = summary_df.dropna(subset=["Güncel Fiyat (TL)", "Ort. Puan"])
    if len(valid) < 3:
        return {
            "ok": False,
            "message": f"Fiyat-Kalite korelasyonu için fiyatı ve yorumu olan en az 3 ürün gerekir (Mevcut: {len(valid)}).",
        }

    if valid["Güncel Fiyat (TL)"].nunique() < 2 or valid["Ort. Puan"].nunique() < 2:
        return {
            "ok": False,
            "message": "Korelasyon hesaplamak için ürünler arasında fiyat ve puan çeşitliliği gerekir.",
        }

    rho_puan, p_puan = stats.spearmanr(valid["Güncel Fiyat (TL)"], valid["Ort. Puan"])
    rho_sikayet, p_sikayet = stats.spearmanr(valid["Güncel Fiyat (TL)"], valid["Şikayet (%)"])

    if abs(rho_puan) < 0.3:
        yon = "zayıf"
    elif abs(rho_puan) < 0.6:
        yon = "orta düzeyde"
    else:
        yon = "güçlü"

    isaret = "pozitif (pahalı ürünler daha yüksek puanlı)" if rho_puan > 0 else "negatif (pahalı ürünler daha düşük puanlı)"
    return {
        "ok": True,
        "n": len(valid),
        "rho_puan": float(rho_puan),
        "p_puan": float(p_puan),
        "rho_sikayet": float(rho_sikayet),
        "p_sikayet": float(p_sikayet),
        "summary": f"Fiyat ile puan arasında **{yon} {isaret}** bir Spearman ilişkisi var (ρ = {rho_puan:+.2f}, p = {p_puan:.3f}).",
    }


def distinctive_words_log_odds(
    texts_a: list[str],
    texts_b: list[str],
    name_a: str,
    name_b: str,
    top_k: int = 8,
    alpha: float = 1.0,
) -> pd.DataFrame:
    """
    Log-Odds Ratio (Laplace düzeltmeli) ile 1. ürüne ve 2. ürüne özgü ayırt edici kelimeleri bulur.
    Pozitif skor -> 1. ürüne özgü, Negatif skor -> 2. ürüne özgü.
    """
    cnt_a = Counter()
    cnt_b = Counter()
    for t in texts_a:
        cnt_a.update(tokenize_tr(t))
    for t in texts_b:
        cnt_b.update(tokenize_tr(t))

    vocab = set(cnt_a.keys()) | set(cnt_b.keys())
    if not vocab:
        return pd.DataFrame(columns=["Kelime", "Log-Odds", "Özgü Olduğu Ürün", "Sayı A", "Sayı B"])

    n_a = sum(cnt_a.values())
    n_b = sum(cnt_b.values())
    v_size = len(vocab)

    rows = []
    for w in vocab:
        if cnt_a[w] + cnt_b[w] < 2:
            continue
        p_a = (cnt_a[w] + alpha) / (n_a + alpha * v_size)
        p_b = (cnt_b[w] + alpha) / (n_b + alpha * v_size)
        odds_a = p_a / max(1e-9, 1 - p_a)
        odds_b = p_b / max(1e-9, 1 - p_b)
        log_odds = math.log(odds_a / odds_b)
        rows.append({
            "Kelime": w,
            "Log-Odds": round(log_odds, 3),
            "Özgü Olduğu Ürün": name_a if log_odds > 0 else name_b,
            "Sayı A": cnt_a[w],
            "Sayı B": cnt_b[w],
        })

    if not rows:
        return pd.DataFrame(columns=["Kelime", "Log-Odds", "Özgü Olduğu Ürün", "Sayı A", "Sayı B"])

    df = pd.DataFrame(rows)
    top_a = df[df["Log-Odds"] > 0].nlargest(top_k, "Log-Odds")
    top_b = df[df["Log-Odds"] < 0].nsmallest(top_k, "Log-Odds")
    return pd.concat([top_a, top_b], ignore_index=True).sort_values("Log-Odds")


def build_campaign_heatmap(all_prices_df: pd.DataFrame, products_df: pd.DataFrame) -> pd.DataFrame:
    """Haftanin gunlerine gore urunlerin kendi ortalamasina kiyasla fiyat sapma (%) matrisini uretir."""
    if all_prices_df.empty or products_df.empty:
        return pd.DataFrame()
    df = all_prices_df.copy()
    df["scraped_at"] = pd.to_datetime(df["scraped_at"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df = df.dropna(subset=["scraped_at", "price"])
    if df.empty:
        return pd.DataFrame()

    day_map = {
        0: "Pazartesi", 1: "Sal\u0131", 2: "\u00c7ar\u015famba",
        3: "Per\u015fembe", 4: "Cuma", 5: "Cumartesi", 6: "Pazar",
    }
    day_order = [day_map[i] for i in range(7)]
    df["gun"] = df["scraped_at"].dt.dayofweek.map(day_map)

    prod_avg = df.groupby("product_id")["price"].transform("mean")
    df["sapma_pct"] = ((df["price"] - prod_avg) / prod_avg.replace(0, np.nan)) * 100.0

    name_map = dict(zip(products_df["product_id"], products_df["product_name"].astype(str).str.slice(0, 28)))
    df["urun"] = df["product_id"].map(name_map).fillna(df["product_id"].astype(str))

    piv = df.pivot_table(index="urun", columns="gun", values="sapma_pct", aggfunc="mean")
    existing_days = [d for d in day_order if d in piv.columns]
    return piv[existing_days].round(2)


def build_sentiment_trend(reviews_df: pd.DataFrame) -> pd.DataFrame:
    """Yorumlarin tarih bazli olumsuz oran (%) ve hacim trendini uretir."""
    if reviews_df.empty or "scraped_at" not in reviews_df.columns:
        return pd.DataFrame()
    df = reviews_df.copy()
    df["tarih"] = pd.to_datetime(df["scraped_at"], errors="coerce").dt.date
    df["rating"] = pd.to_numeric(df["rating"], errors="coerce")
    df = df.dropna(subset=["tarih", "rating"])
    if df.empty:
        return pd.DataFrame()

    df["olumsuz"] = (df["rating"] <= 3).astype(int)
    grp = df.groupby("tarih").agg(
        toplam_yorum=("rating", "count"),
        olumsuz_sayisi=("olumsuz", "sum"),
        ort_puan=("rating", "mean"),
    ).reset_index()
    grp["sikayet_orani"] = (grp["olumsuz_sayisi"] / grp["toplam_yorum"] * 100.0).round(1)
    grp["ort_puan"] = grp["ort_puan"].round(2)
    return grp.sort_values("tarih")


_TR_MONTHS = {
    "ocak": 1, "subat": 2, "\u015fubat": 2, "mart": 3, "nisan": 4,
    "mayis": 5, "may\u0131s": 5, "haziran": 6, "temmuz": 7,
    "agustos": 8, "a\u011fustos": 8, "eylul": 9, "eyl\u00fcl": 9,
    "ekim": 10, "kasim": 11, "kas\u0131m": 11, "aralik": 12, "aral\u0131k": 12,
}


def _parse_tr_date(val) -> pd.Timestamp:
    if pd.isna(val):
        return pd.NaT
    s = str(val).strip()
    if not s:
        return pd.NaT
    dt = pd.to_datetime(s, errors="coerce", dayfirst=True)
    if pd.notna(dt):
        return dt
    low = tr_lower(s)
    m = re.search(r"(\d{1,2})\s+([a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc]+)\s+(\d{4})", low)
    if m:
        day, mon_str, yr = int(m.group(1)), m.group(2), int(m.group(3))
        mon = _TR_MONTHS.get(mon_str)
        if mon:
            try:
                return pd.Timestamp(year=yr, month=mon, day=day)
            except Exception:
                return pd.NaT
    return pd.NaT


def estimate_monthly_sales(p_revs: pd.DataFrame, price: float | None, review_rate: float = 0.035) -> dict:
    """
    Yorum hizi (review velocity) ve kategori yorum/satis donusum orani (varsayilan %3.5)
    kullanarak guven aralikli (alt-ust bant) tahmini aylik satis ve ciro hesaplar.
    """
    n_rev = len(p_revs) if (p_revs is not None and not p_revs.empty) else 0
    if n_rev == 0:
        return {
            "monthly_sales": None,
            "sales_low": None,
            "sales_high": None,
            "monthly_revenue": None,
            "rev_low": None,
            "rev_high": None,
            "band_str": "-",
            "confidence": "Veri Yok",
            "monthly_reviews": 0.0,
        }

    review_rate = max(0.01, min(0.15, float(review_rate)))
    dates = pd.Series(dtype="datetime64[ns]")
    if "review_date" in p_revs.columns:
        parsed = p_revs["review_date"].apply(_parse_tr_date).dropna()
        if len(parsed) >= 2:
            dates = parsed
    if dates.empty and "scraped_at" in p_revs.columns:
        parsed_s = pd.to_datetime(p_revs["scraped_at"], errors="coerce").dropna()
        if len(parsed_s) >= 2:
            dates = parsed_s

    now = pd.Timestamp.now()
    if not dates.empty:
        n_30 = int((dates >= (now - pd.Timedelta(days=30))).sum())
        n_90 = int((dates >= (now - pd.Timedelta(days=90))).sum())
        span_days = max(30.0, float((dates.max() - dates.min()).days))

        if n_30 >= 3:
            r_mo = float(n_30)
            conf = "Y\u00fcksek" if n_30 >= 8 else "Orta"
        elif n_90 >= 2:
            r_mo = float(n_90) / 3.0
            conf = "Orta"
        else:
            r_mo = float(len(dates)) / (span_days / 30.0)
            conf = "Orta" if len(dates) >= 10 else "D\u00fc\u015f\u00fck"
    else:
        r_mo = max(0.5, n_rev / 6.0)
        conf = "D\u00fc\u015f\u00fck"

    est_sales = max(1, int(round(r_mo / review_rate)))
    s_low = max(1, int(round(r_mo / (review_rate * 1.45))))
    s_high = max(s_low + 1, int(round(r_mo / (review_rate * 0.65))))

    has_price = (price is not None) and (not pd.isna(price)) and (float(price) > 0)
    est_rev = round(est_sales * float(price), 0) if has_price else None
    r_low = round(s_low * float(price), 0) if has_price else None
    r_high = round(s_high * float(price), 0) if has_price else None

    return {
        "monthly_sales": est_sales,
        "sales_low": s_low,
        "sales_high": s_high,
        "monthly_revenue": est_rev,
        "rev_low": r_low,
        "rev_high": r_high,
        "band_str": f"{s_low:,} - {s_high:,}".replace(",", "."),
        "confidence": conf,
        "monthly_reviews": round(r_mo, 1),
    }
