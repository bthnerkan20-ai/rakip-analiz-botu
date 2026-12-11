import io
import os
from datetime import datetime
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import pyodbc
import streamlit as st
from dotenv import load_dotenv
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from google import genai
from analytics import (
    analyze_price_anomaly,
    chi_square_complaint_test,
    compute_bollinger_bands,
    distinctive_words_log_odds,
    extract_ngrams,
    mann_whitney_rating_test,
    spearman_price_quality,
    wilson_lower_bound,
)
from main import ensure_tables, run_tracker
from notifier import send_telegram_document, send_telegram_message

load_dotenv()

st.set_page_config(page_title="Rakip & Yorum Analiz Paneli", page_icon="📊", layout="wide")

CONN_STR = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    "SERVER=localhost;"
    "DATABASE=RakipAnalizDb;"
    "Trusted_Connection=yes;"
    "TrustServerCertificate=yes;"
)


def init_db():
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        ensure_tables(cur)
        conn.commit()


def query_df(sql: str, params=None) -> pd.DataFrame:
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        cur.execute(sql, params or ())
        columns = [col[0] for col in cur.description]
        rows = cur.fetchall()
    return pd.DataFrame.from_records(rows, columns=columns)


def add_product(platform, name, seller, url, is_mine):
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO Products (platform, product_name, seller_name, product_url, is_my_product)
            VALUES (?, ?, ?, ?, ?)
        """, (platform, name, seller, url, 1 if is_mine else 0))
        conn.commit()


def update_product(product_id: int, platform: str, name: str, seller: str, url: str, is_mine: bool):
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE Products
            SET platform = ?, product_name = ?, seller_name = ?, product_url = ?, is_my_product = ?
            WHERE product_id = ?
        """, (platform, name, seller, url, 1 if is_mine else 0, product_id))
        conn.commit()


def delete_product(product_id: int):
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM Questions WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM Reviews WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM PriceHistory WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM Products WHERE product_id = ?", (product_id,))
        conn.commit()


def get_latest_price(product_id: int) -> float | None:
    df = query_df(
        "SELECT TOP 1 price FROM PriceHistory WHERE product_id = ? ORDER BY scraped_at DESC",
        (product_id,),
    )
    return float(df["price"].iloc[0]) if not df.empty else None


def format_reviews_for_ai(df: pd.DataFrame, limit: int = 30) -> str:
    if df.empty:
        return "Yorum bulunmuyor."
    lines = []
    for _, r in df.head(limit).iterrows():
        lines.append(f"- [{r['rating']}/5 ⭐ | {r['complaint_category']}] {r['review_text']}")
    return "\n".join(lines)


def format_questions_for_ai(df: pd.DataFrame, limit: int = 25) -> str:
    if df.empty:
        return "Soru-cevap bulunmuyor."
    lines = []
    for _, r in df.head(limit).iterrows():
        ans = r["answer_text"] if pd.notna(r["answer_text"]) and r["answer_text"] else "(Cevapsız)"
        lines.append(f"- Soru: {r['question_text']} | Cevap: {ans}")
    return "\n".join(lines)


def generate_ai_report(api_key: str, prompt: str) -> str:
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    return response.text


def clean_for_pdf(text: str) -> str:
    return "".join(ch for ch in text if ord(ch) < 0x2600)


def short_label(name: str, max_len: int = 22) -> str:
    return name if len(name) <= max_len else name[: max_len - 3] + "..."


def build_overview_chart(meta: dict, rev_a: pd.DataFrame, rev_b: pd.DataFrame) -> io.BytesIO:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 3.8), dpi=180)
    fig.patch.set_facecolor("white")

    lbl_a = short_label(meta["ad_a"], 18)
    lbl_b = short_label(meta["ad_b"], 18)
    color_a, color_b = "#2563EB", "#F97316"

    fiyatlar = [meta["fiyat_a"] or 0, meta["fiyat_b"] or 0]
    bars = ax1.bar([lbl_a, lbl_b], fiyatlar, color=[color_a, color_b], width=0.5)
    ax1.set_title("Güncel Fiyat Karşılaştırması (TL)", fontsize=10, fontweight="bold", pad=10)
    ax1.set_ylabel("Fiyat (TL)", fontsize=9)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    for bar, val in zip(bars, fiyatlar):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            val + (max(fiyatlar) * 0.03 if max(fiyatlar) > 0 else 1),
            f"{val:.2f} TL" if val > 0 else "Veri yok",
            ha="center", va="bottom", fontsize=8.5, fontweight="bold",
        )
    if max(fiyatlar) > 0:
        ax1.set_ylim(0, max(fiyatlar) * 1.18)

    stars = [1, 2, 3, 4, 5]
    counts_a = [int((rev_a["rating"] == s).sum()) if not rev_a.empty else 0 for s in stars]
    counts_b = [int((rev_b["rating"] == s).sum()) if not rev_b.empty else 0 for s in stars]

    x = np.arange(len(stars))
    w = 0.36
    ax2.bar(x - w / 2, counts_a, width=w, label=lbl_a, color=color_a)
    ax2.bar(x + w / 2, counts_b, width=w, label=lbl_b, color=color_b)
    ax2.set_title("Yıldız Puanı Dağılımı (1 - 5)", fontsize=10, fontweight="bold", pad=10)
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{s} Yıldız" for s in stars], fontsize=8.5)
    ax2.set_ylabel("Yorum Sayısı", fontsize=9)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(fontsize=7.5, frameon=False)

    plt.tight_layout(pad=1.5)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def build_complaint_chart(meta: dict, rev_a: pd.DataFrame, rev_b: pd.DataFrame) -> io.BytesIO | None:
    neg_a = rev_a[rev_a["rating"] <= 3]["complaint_category"].value_counts() if not rev_a.empty else pd.Series(dtype=int)
    neg_b = rev_b[rev_b["rating"] <= 3]["complaint_category"].value_counts() if not rev_b.empty else pd.Series(dtype=int)
    comp = pd.DataFrame({"a": neg_a, "b": neg_b}).fillna(0)

    if comp.empty:
        return None

    fig, ax = plt.subplots(figsize=(8.5, 3.2), dpi=180)
    fig.patch.set_facecolor("white")

    x = np.arange(len(comp.index))
    w = 0.35
    ax.bar(x - w / 2, comp["a"], width=w, label=short_label(meta["ad_a"], 22), color="#2563EB")
    ax.bar(x + w / 2, comp["b"], width=w, label=short_label(meta["ad_b"], 22), color="#F97316")

    ax.set_title("Olumsuz Yorum (1-3 Yıldız) Şikayet Kategorileri", fontsize=10, fontweight="bold", pad=10)
    ax.set_xticks(x)
    ax.set_xticklabels(comp.index, fontsize=8.5, rotation=12, ha="right")
    ax.set_ylabel("Şikayet Adedi", fontsize=9)
    ax.yaxis.get_major_locator().set_params(integer=True)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(fontsize=8, frameon=False)

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def create_pdf_report(meta: dict, ai_text: str, rev_a: pd.DataFrame, rev_b: pd.DataFrame) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    font_regular = r"C:\Windows\Fonts\arial.ttf"
    font_bold = r"C:\Windows\Fonts\arialbd.ttf"
    if os.path.exists(font_regular) and os.path.exists(font_bold):
        pdf.add_font("TRFont", "", font_regular)
        pdf.add_font("TRFont", "B", font_bold)
        font_name = "TRFont"
    else:
        font_name = "Helvetica"

    pdf.add_page()
    pdf.set_fill_color(30, 41, 59)
    pdf.rect(0, 0, 210, 28, style="F")
    pdf.set_xy(12, 7)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(font_name, "B", 15)
    pdf.cell(0, 8, "E-Ticaret Rakip & Yorum Analiz Raporu", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(12)
    pdf.set_font(font_name, "", 9)
    pdf.set_text_color(203, 213, 225)
    pdf.cell(0, 6, f"Olusturulma Tarihi: {meta['tarih']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(10)

    pdf.set_text_color(30, 41, 59)
    pdf.set_font(font_name, "B", 11)
    pdf.cell(0, 8, "1. Sayisal Karsilastirma Ozeti", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    fiyat_a_str = f"{meta['fiyat_a']:.2f} TL" if meta["fiyat_a"] else "Yok"
    fiyat_b_str = f"{meta['fiyat_b']:.2f} TL" if meta["fiyat_b"] else "Yok"

    pdf.set_fill_color(226, 232, 240)
    pdf.set_font(font_name, "B", 9.5)
    pdf.cell(85, 8, "  Urun", border=1, fill=True)
    pdf.cell(35, 8, "Guncel Fiyat", border=1, align="C", fill=True)
    pdf.cell(35, 8, "Ort. Puan", border=1, align="C", fill=True)
    pdf.cell(35, 8, "Sikayet Orani", border=1, align="C", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font(font_name, "", 9)
    pdf.cell(85, 8, "  " + clean_for_pdf(short_label(meta["ad_a"], 38)), border=1)
    pdf.cell(35, 8, fiyat_a_str, border=1, align="C")
    pdf.cell(35, 8, f"{meta['ort_a']:.2f} / 5", border=1, align="C")
    pdf.cell(35, 8, f"%{meta['neg_a']:.1f}", border=1, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.cell(85, 8, "  " + clean_for_pdf(short_label(meta["ad_b"], 38)), border=1)
    pdf.cell(35, 8, fiyat_b_str, border=1, align="C")
    pdf.cell(35, 8, f"{meta['ort_b']:.2f} / 5", border=1, align="C")
    pdf.cell(35, 8, f"%{meta['neg_b']:.1f}", border=1, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(6)

    pdf.set_font(font_name, "B", 11)
    pdf.cell(0, 8, "2. Fiyat ve Musteri Puani Dagilimi", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    chart1 = build_overview_chart(meta, rev_a, rev_b)
    pdf.image(chart1, x=10, w=190)

    pdf.ln(4)

    chart2 = build_complaint_chart(meta, rev_a, rev_b)
    if chart2:
        pdf.set_font(font_name, "B", 11)
        pdf.cell(0, 8, "3. Sikayet Kategorileri Karsilastirmasi", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.image(chart2, x=15, w=180)

    pdf.add_page()
    pdf.set_text_color(30, 41, 59)
    pdf.set_font(font_name, "B", 14)
    pdf.cell(0, 10, "Yapay Zeka Rakip & Strateji Analizi", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_draw_color(37, 99, 235)
    pdf.set_line_width(0.6)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    pdf.set_text_color(20, 20, 20)
    for raw_line in ai_text.splitlines():
        line = clean_for_pdf(raw_line).strip()
        if not line:
            pdf.ln(3)
            continue

        pdf.set_x(pdf.l_margin)
        if line.startswith("#"):
            pdf.set_font(font_name, "B", 11.5)
            pdf.set_text_color(30, 41, 59)
            pdf.multi_cell(0, 7, line.lstrip("#").replace("*", "").strip())
            pdf.set_text_color(20, 20, 20)
            pdf.ln(1)
        elif line.startswith("**") and line.endswith("**"):
            pdf.set_font(font_name, "B", 10.5)
            pdf.multi_cell(0, 6.5, line.replace("*", "").strip())
        else:
            pdf.set_font(font_name, "", 10)
            cleaned = line.replace("**", "")
            if cleaned.startswith("* "):
                cleaned = "• " + cleaned[2:]
            pdf.multi_cell(0, 6, cleaned)

    return bytes(pdf.output())


def send_long_telegram_message(text: str):
    limit = 3900
    while text:
        if len(text) <= limit:
            send_telegram_message(text)
            break
        split_at = text.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = limit
        send_telegram_message(text[:split_at])
        text = text[split_at:].lstrip()


def build_summary_table(products_df, all_prices_df, reviews_df, questions_df) -> pd.DataFrame:
    rows = []
    for _, p in products_df.iterrows():
        pid = int(p["product_id"])
        p_prices = all_prices_df[all_prices_df["product_id"] == pid] if not all_prices_df.empty else pd.DataFrame()
        p_revs = reviews_df[reviews_df["product_id"] == pid] if not reviews_df.empty else pd.DataFrame()
        p_qs = questions_df[questions_df["product_id"] == pid] if not questions_df.empty else pd.DataFrame()

        anomali = analyze_price_anomaly(p_prices[["scraped_at", "price"]] if not p_prices.empty else pd.DataFrame())
        son_fiyat = anomali["current"]

        stok_durum = "⚪ Bilinmiyor"
        stok_sureklilik = 100.0
        if not p_prices.empty:
            val_s = p_prices["in_stock"].iloc[-1]
            stok_durum = "🟢 Stokta" if (pd.isna(val_s) or bool(val_s)) else "🔴 Tükendi"
            stok_ser = p_prices["in_stock"].fillna(1).astype(int)
            stok_sureklilik = round(float(stok_ser.mean() * 100), 1)

        n_rev = len(p_revs)
        pos_rev = int((p_revs["rating"] >= 4).sum()) if n_rev > 0 else 0
        ort_puan = round(float(p_revs["rating"].mean()), 2) if n_rev > 0 else None
        wilson = wilson_lower_bound(pos_rev, n_rev) if n_rev > 0 else None
        sikayet_orani = round(len(p_revs[p_revs["rating"] <= 3]) / n_rev * 100, 1) if n_rev > 0 else 0.0

        kargo_sikayet = 0
        if n_rev > 0:
            kargo_sikayet = int(((p_revs["rating"] <= 3) & (p_revs["complaint_category"] == "Kargo/Paketleme")).sum())
        kargo_skoru = round(max(0.0, 100.0 - (kargo_sikayet / n_rev * 100)), 1) if n_rev > 0 else 100.0

        rows.append({
            "product_id": pid,
            "Tür": "⭐ Benim Ürünüm" if bool(p["is_my_product"]) else "🎯 Rakip",
            "Ürün Adı": p["product_name"],
            "Satıcı": p["seller_name"] or "-",
            "Platform": p["platform"],
            "Güncel Fiyat (TL)": son_fiyat,
            "Fiyat Durumu": anomali["badge"],
            "Volatilite (CV%)": round(anomali["cv_pct"], 1) if anomali["count"] >= 2 else 0.0,
            "Z-Skoru": round(anomali["z_score"], 2) if anomali["count"] >= 3 else None,
            "Stok": stok_durum,
            "Stok Sürekliliği (%)": stok_sureklilik,
            "Ort. Puan": ort_puan,
            "Wilson Skoru (%)": wilson,
            "Yorum": n_rev,
            "Şikayet (%)": sikayet_orani,
            "Kargo Skoru (%)": kargo_skoru,
            "Soru (S&C)": len(p_qs),
        })
    return pd.DataFrame(rows)


# Veritabanı tablolarını hazırla
init_db()

# --- SOL MENÜ ---
env_gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

with st.sidebar:
    st.header("🤖 Yapay Zeka Ayarı")
    if env_gemini_key:
        st.success("✅ Gemini API anahtarı `.env` dosyasından otomatik yüklendi.")
        override_key = st.text_input(
            "Farklı Anahtar Kullan (Opsiyonel)",
            type="password",
            placeholder="Boş bırakırsan .env kullanılır",
        )
        gemini_api_key = override_key.strip() or env_gemini_key
    else:
        gemini_api_key = st.text_input(
            "Gemini API Anahtarı",
            type="password",
            placeholder="AIzaSy...",
            help=".env dosyasına GEMINI_API_KEY eklersen otomatik yüklenir.",
        )

    st.divider()
    st.header("➕ Yeni Ürün Ekle")
    with st.form("add_product_form", clear_on_submit=True):
        platform = st.selectbox("Platform", ["Trendyol", "Hepsiburada"])
        p_name = st.text_input("Ürün Adı", placeholder="Örn: C Vitamini Serum")
        seller = st.text_input("Satıcı Adı", placeholder="Örn: Rakip Mağaza")
        url = st.text_input("Ürün Linki", placeholder="https://www.trendyol.com/...")
        is_mine = st.checkbox("Bu benim kendi ürünüm")
        submitted = st.form_submit_button("Veritabanına Kaydet")

        if submitted:
            if p_name and url:
                try:
                    add_product(platform, p_name, seller, url, is_mine)
                    st.success("Ürün eklendi!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Hata (Link zaten ekli olabilir): {e}")
            else:
                st.warning("Ürün adı ve linki zorunludur.")

    st.divider()
    st.header("🚀 Botu Çalıştır")
    if st.button("Fiyat, Yorum & Soruları Şimdi Tara", type="primary", width="stretch"):
        with st.spinner("Trendyol & Hepsiburada taranıyor (fiyat, stok, yorum ve soru-cevap)..."):
            run_tracker()
        st.success("Tarama tamamlandı!")
        st.rerun()


# --- ANA EKRAN ---
st.title("📊 E-Ticaret Rakip & Yorum Analiz Paneli")

products_df = query_df(
    "SELECT product_id, platform, product_name, seller_name, product_url, is_my_product FROM Products"
)
reviews_df = query_df("SELECT * FROM Reviews")
questions_df = query_df("SELECT * FROM Questions")
all_prices_df = query_df("SELECT product_id, price, in_stock, scraped_at FROM PriceHistory ORDER BY scraped_at ASC")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Takip Edilen Ürün", len(products_df))
c2.metric("Toplam Yorum", len(reviews_df))
olumsuz_toplam = len(reviews_df[reviews_df["rating"] <= 3]) if not reviews_df.empty else 0
c3.metric("Olumsuz Yorum (1-3 ⭐)", olumsuz_toplam)
c4.metric("Soru-Cevap (S&C)", len(questions_df))

st.divider()

if products_df.empty:
    st.info("Henüz ürün yok. Sol menüden ilk ürün linkini ekleyebilirsin.")
else:
    summary_df = build_summary_table(products_df, all_prices_df, reviews_df, questions_df)

    tab_lead, tab_lab, tab_single, tab_comp, tab_manage = st.tabs([
        "🏆 Liderlik Tablosu",
        "📐 İstatistik & Pazar Haritası",
        "📦 Tekil Ürün & S&C",
        "⚔️ Rakip Karşılaştırma & AI",
        "⚙️ Ürün Yönetimi",
    ])

    # ==================== SEKME 1: LİDERLİK TABLOSU ====================
    with tab_lead:
        st.subheader("🏆 Çoklu Rakip Pazar Liderlik Tablosu")

        l1, l2, l3, l4 = st.columns(4)
        fiyatli = summary_df.dropna(subset=["Güncel Fiyat (TL)"])
        puanli = summary_df.dropna(subset=["Ort. Puan"])
        wilsonli = summary_df.dropna(subset=["Wilson Skoru (%)"])
        yorumlu = summary_df[summary_df["Yorum"] > 0]

        if not fiyatli.empty:
            en_ucuz = fiyatli.loc[fiyatli["Güncel Fiyat (TL)"].idxmin()]
            l1.metric("💰 En Uygun Fiyat", f"{en_ucuz['Güncel Fiyat (TL)']:.2f} TL", delta=short_label(en_ucuz["Ürün Adı"], 22), delta_color="off")
        if not wilsonli.empty:
            en_guvenilir = wilsonli.loc[wilsonli["Wilson Skoru (%)"].idxmax()]
            l2.metric("🏅 Wilson Lideri", f"%{en_guvenilir['Wilson Skoru (%)']:.1f}", delta=short_label(en_guvenilir["Ürün Adı"], 22), delta_color="off")
        if not puanli.empty:
            en_yuksek = puanli.loc[puanli["Ort. Puan"].idxmax()]
            l3.metric("🌟 En Yüksek Puan", f"{en_yuksek['Ort. Puan']:.2f} / 5", delta=short_label(en_yuksek["Ürün Adı"], 22), delta_color="off")
        if not yorumlu.empty:
            en_temiz = yorumlu.loc[yorumlu["Şikayet (%)"].idxmin()]
            l4.metric("🛡️ En Düşük Şikayet", f"%{en_temiz['Şikayet (%)']:.1f}", delta=short_label(en_temiz["Ürün Adı"], 22), delta_color="off")

        sirala = st.selectbox(
            "Sıralama Ölçütü:",
            [
                "Wilson Skoru (En Güvenilir Lider)",
                "En Ucuzdan Pahalıya",
                "En Yüksek Puandan Düşüğe",
                "En Düşük Şikayet Oranı",
                "En Çok Yorum Alan",
            ],
        )

        lead_view = summary_df.drop(columns=["product_id", "Stok Sürekliliği (%)", "Kargo Skoru (%)"]).copy()
        if sirala == "Wilson Skoru (En Güvenilir Lider)":
            lead_view = lead_view.sort_values("Wilson Skoru (%)", ascending=False, na_position="last")
        elif sirala == "En Ucuzdan Pahalıya":
            lead_view = lead_view.sort_values("Güncel Fiyat (TL)", ascending=True, na_position="last")
        elif sirala == "En Yüksek Puandan Düşüğe":
            lead_view = lead_view.sort_values("Ort. Puan", ascending=False, na_position="last")
        elif sirala == "En Düşük Şikayet Oranı":
            lead_view = lead_view.sort_values("Şikayet (%)", ascending=True)
        else:
            lead_view = lead_view.sort_values("Yorum", ascending=False)

        st.dataframe(lead_view, width="stretch", hide_index=True)

        csv_bytes = lead_view.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "📥 Liderlik Tablosunu Excel/CSV Olarak İndir",
            data=csv_bytes,
            file_name=f"Pazar_Liderlik_Tablosu_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )

    # ==================== SEKME 2: İSTATİSTİK LABORATUVARI & PLOTLY HARİTALAR ====================
    with tab_lab:
        st.subheader("📐 İstatistiksel Laboratuvar & Görsel Pazar Haritası")

        st.markdown("### 1. Pazar Konumlandırma Haritası (4 Kadranlı Balon Grafiği)")
        map_df = summary_df.dropna(subset=["Güncel Fiyat (TL)", "Ort. Puan"]).copy()
        if not map_df.empty:
            y_ekseni = st.radio(
                "Y Ekseni Metriği",
                ["Ort. Puan", "Wilson Skoru (%)"],
                horizontal=True,
                key="map_y_axis",
            )
            map_df["Balon Boyutu"] = map_df["Yorum"].clip(lower=1)
            fig_map = px.scatter(
                map_df,
                x="Güncel Fiyat (TL)",
                y=y_ekseni,
                size="Balon Boyutu",
                color="Şikayet (%)",
                hover_name="Ürün Adı",
                text=map_df["Ürün Adı"].apply(lambda x: short_label(x, 18)),
                color_continuous_scale="RdYlGn_r",
                size_max=45,
                hover_data={
                    "Satıcı": True,
                    "Yorum": True,
                    "Wilson Skoru (%)": True,
                    "Volatilite (CV%)": True,
                    "Balon Boyutu": False,
                },
            )
            fig_map.update_traces(textposition="top center")

            mean_x = float(map_df["Güncel Fiyat (TL)"].mean())
            mean_y = float(map_df[y_ekseni].mean())
            fig_map.add_vline(x=mean_x, line_dash="dash", line_color="gray", annotation_text=f"Ort. Fiyat: {mean_x:.1f} TL")
            fig_map.add_hline(y=mean_y, line_dash="dash", line_color="gray", annotation_text=f"Ort: {mean_y:.2f}")
            fig_map.update_layout(height=450, margin=dict(t=30, b=20, l=20, r=20))
            st.plotly_chart(fig_map, width="stretch")

            corr_res = spearman_price_quality(summary_df)
            if corr_res["ok"]:
                st.info(
                    f"📈 **Spearman Korelasyonu (n={corr_res['n']}):** {corr_res['summary']} "
                    f"| Fiyat–Şikayet ilişkisi: ρ = {corr_res['rho_sikayet']:+.2f} (p = {corr_res['p_sikayet']:.3f})"
                )
            else:
                st.caption(f"ℹ️ {corr_res['message']}")
        else:
            st.info("Pazar haritası için hem fiyatı hem yorumu olan en az 1 ürün gerekir.")

        st.divider()

        viz_col1, viz_col2 = st.columns(2)

        with viz_col1:
            st.markdown("### 2. Çok Boyutlu Rakip Radar Grafiği")
            secili_radar = st.multiselect(
                "Radar grafiğinde kıyaslanacak ürünler (en fazla 4):",
                summary_df["Ürün Adı"].tolist(),
                default=summary_df["Ürün Adı"].tolist()[: min(3, len(summary_df))],
                max_selections=4,
            )
            if secili_radar:
                radar_df = summary_df[summary_df["Ürün Adı"].isin(secili_radar)].copy()
                fiyat_min = summary_df["Güncel Fiyat (TL)"].min()
                fiyat_max = summary_df["Güncel Fiyat (TL)"].max()

                eksenler = [
                    "Fiyat Avantajı",
                    "Ortalama Puan",
                    "Düşük Şikayet",
                    "Kargo/Paketleme",
                    "Stok Sürekliliği",
                ]
                fig_radar = go.Figure()
                for _, row in radar_df.iterrows():
                    if pd.notna(row["Güncel Fiyat (TL)"]) and pd.notna(fiyat_max) and fiyat_max > fiyat_min:
                        fiyat_skor = (1 - (row["Güncel Fiyat (TL)"] - fiyat_min) / (fiyat_max - fiyat_min)) * 100
                    else:
                        fiyat_skor = 75.0

                    puan_skor = (row["Ort. Puan"] / 5.0 * 100) if pd.notna(row["Ort. Puan"]) else 0.0
                    dusuk_sikayet = max(0.0, 100.0 - float(row["Şikayet (%)"]))
                    kargo_skor = float(row["Kargo Skoru (%)"])
                    stok_skor = float(row["Stok Sürekliliği (%)"])

                    vals = [fiyat_skor, puan_skor, dusuk_sikayet, kargo_skor, stok_skor]
                    fig_radar.add_trace(
                        go.Scatterpolar(
                            r=vals + [vals[0]],
                            theta=eksenler + [eksenler[0]],
                            fill="toself",
                            name=short_label(row["Ürün Adı"], 22),
                        )
                    )
                fig_radar.update_layout(
                    polar=dict(bgcolor="rgba(0,0,0,0)", radialaxis=dict(gridcolor="rgba(255,255,255,0.15)", tickfont=dict(color="#CCCCCC"), visible=True, range=[0, 100])),
                    height=400,
                    margin=dict(t=30, b=30, l=30, r=30),
                )
                st.plotly_chart(fig_radar, width="stretch")
            else:
                st.info("Radar grafiği için en az 1 ürün seç.")

        with viz_col2:
            st.markdown("### 3. Şikayet Kategorileri Isı Haritası (Heatmap)")
            neg_all = reviews_df[reviews_df["rating"] <= 3].copy() if not reviews_df.empty else pd.DataFrame()
            if not neg_all.empty:
                merged_neg = neg_all.merge(products_df[["product_id", "product_name"]], on="product_id", how="left")
                merged_neg["Kısa Ad"] = merged_neg["product_name"].apply(lambda x: short_label(str(x), 20))
                heat_ct = pd.crosstab(merged_neg["Kısa Ad"], merged_neg["complaint_category"])
                fig_heat = px.imshow(
                    heat_ct,
                    text_auto=True,
                    color_continuous_scale="Reds",
                    aspect="auto",
                    labels=dict(x="Şikayet Kategorisi", y="Ürün", color="Adet"),
                )
                fig_heat.update_layout(height=400, margin=dict(t=30, b=30, l=20, r=20))
                st.plotly_chart(fig_heat, width="stretch")
            else:
                st.success("Takip edilen ürünlerde olumsuz (1-3 ⭐) şikayet kaydı yok.")

        st.divider()

        st.markdown("### 4. Fiyat Dalgalanması (Box Plot) & Puan Yoğunluğu (Violin Plot)")
        dist_col1, dist_col2 = st.columns(2)
        with dist_col1:
            if not all_prices_df.empty:
                p_merged = all_prices_df.merge(products_df[["product_id", "product_name"]], on="product_id", how="left")
                p_merged["Kısa Ad"] = p_merged["product_name"].apply(lambda x: short_label(str(x), 18))
                p_merged["price"] = p_merged["price"].astype(float)
                fig_box = px.box(
                    p_merged,
                    x="Kısa Ad",
                    y="price",
                    color="Kısa Ad",
                    points="all",
                    labels={"price": "Fiyat (TL)", "Kısa Ad": "Ürün"},
                    title="Fiyat Dağılımı ve Aykırı Değerler",
                )
                fig_box.update_layout(showlegend=False, height=380)
                st.plotly_chart(fig_box, width="stretch")
            else:
                st.info("Fiyat geçmişi henüz yok.")

        with dist_col2:
            if not reviews_df.empty:
                r_merged = reviews_df.merge(products_df[["product_id", "product_name"]], on="product_id", how="left")
                r_merged["Kısa Ad"] = r_merged["product_name"].apply(lambda x: short_label(str(x), 18))
                fig_violin = px.violin(
                    r_merged,
                    x="Kısa Ad",
                    y="rating",
                    color="Kısa Ad",
                    box=True,
                    points="all",
                    labels={"rating": "Yıldız Puanı", "Kısa Ad": "Ürün"},
                    title="Müşteri Puanı Dağılım Yoğunluğu",
                )
                fig_violin.update_yaxes(range=[0.5, 5.5], dtick=1)
                fig_violin.update_layout(showlegend=False, height=380)
                st.plotly_chart(fig_violin, width="stretch")
            else:
                st.info("Yorum verisi henüz yok.")

        st.divider()

        st.markdown("### 5. İkili Hipotez Testleri (Mann-Whitney U & Ki-Kare) ve Ayırt Edici Kelimeler")
        if len(products_df) < 2:
            st.warning("Hipotez testleri ve Log-Odds analizi için en az 2 ürün eklemelisin.")
        else:
            u_list = products_df["product_name"].tolist()
            ht1, ht2 = st.columns(2)
            with ht1:
                lab_a = st.selectbox("A Ürünü", u_list, index=0, key="lab_a")
            with ht2:
                lab_b = st.selectbox("B Ürünü", u_list, index=1, key="lab_b")

            lab_id_a = int(products_df[products_df["product_name"] == lab_a]["product_id"].iloc[0])
            lab_id_b = int(products_df[products_df["product_name"] == lab_b]["product_id"].iloc[0])
            l_rev_a = reviews_df[reviews_df["product_id"] == lab_id_a] if not reviews_df.empty else pd.DataFrame()
            l_rev_b = reviews_df[reviews_df["product_id"] == lab_id_b] if not reviews_df.empty else pd.DataFrame()

            res_col1, res_col2 = st.columns(2)
            with res_col1:
                st.markdown("**📊 Mann-Whitney U Testi (Yıldız Puanı Farkı)**")
                mw = mann_whitney_rating_test(
                    l_rev_a["rating"] if not l_rev_a.empty else pd.Series(dtype=float),
                    l_rev_b["rating"] if not l_rev_b.empty else pd.Series(dtype=float),
                )
                if mw["ok"]:
                    if mw["significant"]:
                        st.success(mw["message"])
                    else:
                        st.info(mw["message"])
                    st.caption(f"U İstatistiği: **{mw['u_stat']:.1f}** | Etki Büyüklüğü (r): **{mw['effect_size']:+.3f}**")
                else:
                    st.warning(mw["message"])

            with res_col2:
                st.markdown("**📊 Ki-Kare Testi (Şikayet Kategorisi Dağılımı)**")
                chi = chi_square_complaint_test(l_rev_a, l_rev_b, short_label(lab_a, 18), short_label(lab_b, 18))
                if chi["ok"]:
                    if chi["significant"]:
                        st.success(chi["message"])
                    else:
                        st.info(chi["message"])
                    st.dataframe(chi["table"], width="stretch")
                else:
                    st.warning(chi["message"])

            st.markdown("**🔎 Ayırt Edici Kelime Analizi (Log-Odds Ratio)**")
            lo_filtre = st.radio(
                "Kelime Analizi Kapsamı:",
                ["Tüm Yorumlar", "Sadece Olumsuz (1-3 ⭐)"],
                horizontal=True,
                key="lo_filter",
            )
            txt_a = (
                l_rev_a[l_rev_a["rating"] <= 3]["review_text"].tolist()
                if lo_filtre == "Sadece Olumsuz (1-3 ⭐)" and not l_rev_a.empty
                else (l_rev_a["review_text"].tolist() if not l_rev_a.empty else [])
            )
            txt_b = (
                l_rev_b[l_rev_b["rating"] <= 3]["review_text"].tolist()
                if lo_filtre == "Sadece Olumsuz (1-3 ⭐)" and not l_rev_b.empty
                else (l_rev_b["review_text"].tolist() if not l_rev_b.empty else [])
            )

            lo_df = distinctive_words_log_odds(txt_a, txt_b, short_label(lab_a, 20), short_label(lab_b, 20), top_k=8)
            if not lo_df.empty:
                fig_lo = px.bar(
                    lo_df,
                    x="Log-Odds",
                    y="Kelime",
                    color="Özgü Olduğu Ürün",
                    orientation="h",
                    hover_data=["Sayı A", "Sayı B"],
                    title="Pozitif: A Ürününe Özgü | Negatif: B Ürününe Özgü Kelimeler",
                )
                fig_lo.add_vline(x=0, line_color="white", line_width=1)
                fig_lo.update_layout(height=420)
                st.plotly_chart(fig_lo, width="stretch")
            else:
                st.info("Log-Odds analizi için iki üründe de yeterli tekrarlanan kelime bulunamadı.")

    # ==================== SEKME 3: TEKİL ÜRÜN, BOLLİNGER & S&C ====================
    with tab_single:
        secilen_ad = st.selectbox("İncelemek istediğin ürünü seç:", products_df["product_name"].tolist())
        secilen_id = int(products_df[products_df["product_name"] == secilen_ad]["product_id"].iloc[0])

        prod_prices = all_prices_df[all_prices_df["product_id"] == secilen_id].copy() if not all_prices_df.empty else pd.DataFrame()
        prod_reviews = reviews_df[reviews_df["product_id"] == secilen_id] if not reviews_df.empty else pd.DataFrame()
        neg_reviews = prod_reviews[prod_reviews["rating"] <= 3] if not prod_reviews.empty else pd.DataFrame()
        prod_questions = questions_df[questions_df["product_id"] == secilen_id] if not questions_df.empty else pd.DataFrame()

        anomali = analyze_price_anomaly(prod_prices[["scraped_at", "price"]] if not prod_prices.empty else pd.DataFrame())

        stok_str = "⚪ Bilinmiyor"
        if not prod_prices.empty:
            val_s = prod_prices["in_stock"].iloc[-1]
            stok_str = "🟢 Stokta" if (pd.isna(val_s) or bool(val_s)) else "🔴 Tükendi"

        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Güncel Fiyat", f"{anomali['current']:.2f} TL" if anomali["current"] else "Yok")
        s2.metric("Stok Durumu", stok_str)
        s3.metric("Fiyat Durumu", anomali["badge"])
        s4.metric("Volatilite (CV%)", f"%{anomali['cv_pct']:.1f}" if anomali["count"] >= 2 else "-")
        s5.metric("Z-Skoru", f"{anomali['z_score']:+.2f}" if anomali["count"] >= 3 else "-", delta=f"Ort: {anomali['mean']:.2f} TL" if anomali["mean"] else None, delta_color="off")

        if anomali["is_fake_discount"]:
            st.warning(f"**Sahte İndirim Uyarısı:** {anomali['detail']}")
        elif anomali["status"] == "Gerçek Fırsat":
            st.success(f"**Fırsat Tespiti:** {anomali['detail']}")
        elif anomali["status"] == "Anormal Zam":
            st.error(f"**Anormal Zam Tespiti:** {anomali['detail']}")
        else:
            st.info(anomali["detail"])

        col_left, col_right = st.columns(2)
        with col_left:
            st.subheader("📈 Fiyat Trendi & Bollinger Bantları (±2σ)")
            if not prod_prices.empty:
                bb = compute_bollinger_bands(prod_prices[["scraped_at", "price"]], window=7)
                fig_bb = go.Figure()
                fig_bb.add_trace(go.Scatter(x=bb["scraped_at"], y=bb["upper"], mode="lines", line=dict(width=0), showlegend=False))
                fig_bb.add_trace(go.Scatter(
                    x=bb["scraped_at"], y=bb["lower"], mode="lines", line=dict(width=0),
                    fill="tonexty", fillcolor="rgba(59, 130, 246, 0.15)", name="±2σ Kanalı",
                ))
                fig_bb.add_trace(go.Scatter(
                    x=bb["scraped_at"], y=bb["ma"], mode="lines",
                    line=dict(color="#94A3B8", dash="dash"), name="Hareketli Ort.",
                ))
                fig_bb.add_trace(go.Scatter(
                    x=bb["scraped_at"], y=bb["price"], mode="lines+markers",
                    line=dict(color="#2563EB", width=2.5), name="Güncel Fiyat",
                ))
                fig_bb.update_layout(height=360, yaxis_title="Fiyat (TL)", margin=dict(t=20, b=20, l=20, r=20))
                st.plotly_chart(fig_bb, width="stretch")
            else:
                st.info("Bu ürün için henüz fiyat verisi yok.")

        with col_right:
            st.subheader("🔍 Şikayet Kategorileri (1-3 ⭐)")
            if not neg_reviews.empty:
                kat_df = neg_reviews["complaint_category"].value_counts().reset_index()
                kat_df.columns = ["Kategori", "Adet"]
                fig_kat = px.bar(kat_df, x="Kategori", y="Adet", color="Kategori", text="Adet")
                fig_kat.update_layout(showlegend=False, height=360, margin=dict(t=20, b=20, l=20, r=20))
                st.plotly_chart(fig_kat, width="stretch")
            else:
                st.success("Bu üründe 1-3 yıldızlı olumsuz şikayet bulunmadı.")

        st.divider()
        st.subheader("🧩 En Sık Geçen Yorum İfadeleri (N-Gram Analizi)")
        if not prod_reviews.empty:
            ng_col1, ng_col2 = st.columns(2)
            with ng_col1:
                ngram_tipi = st.radio("Kalıp Uzunluğu", [2, 3], format_func=lambda x: f"{x}'li Kelime Kalıpları", horizontal=True)
            with ng_col2:
                ngram_filtre = st.radio("Yorum Grubu", ["Tümü", "Sadece Olumsuz (1-3 ⭐)", "Sadece Olumlu (4-5 ⭐)"], horizontal=True)

            if ngram_filtre == "Sadece Olumsuz (1-3 ⭐)":
                hedef_metinler = neg_reviews["review_text"].tolist()
            elif ngram_filtre == "Sadece Olumlu (4-5 ⭐)":
                hedef_metinler = prod_reviews[prod_reviews["rating"] >= 4]["review_text"].tolist()
            else:
                hedef_metinler = prod_reviews["review_text"].tolist()

            ngram_df = extract_ngrams(hedef_metinler, n=ngram_tipi, top_k=10)
            if not ngram_df.empty:
                fig_ng = px.bar(
                    ngram_df.sort_values("Tekrar Sayısı"),
                    x="Tekrar Sayısı",
                    y="Kalıp İfade",
                    orientation="h",
                    text="Tekrar Sayısı",
                )
                fig_ng.update_layout(height=340, margin=dict(t=10, b=10, l=10, r=10))
                st.plotly_chart(fig_ng, width="stretch")
            else:
                st.info("Bu filtrede analiz edilecek yeterli yorum kalıbı bulunamadı.")
        else:
            st.info("N-Gram analizi için önce yorum çekilmelidir.")

        st.divider()
        st.subheader(f"❓ Müşteri Soruları & S&C Madenciliği ({len(prod_questions)} soru)")
        if not prod_questions.empty:
            qa_col1, qa_col2 = st.columns([1, 1])
            with qa_col1:
                st.markdown("**🔍 Sorularda En Sık Geçen Kalıplar**")
                qa_ngrams = extract_ngrams(prod_questions["question_text"].tolist(), n=2, top_k=8)
                if not qa_ngrams.empty:
                    fig_qng = px.bar(
                        qa_ngrams.sort_values("Tekrar Sayısı"),
                        x="Tekrar Sayısı",
                        y="Kalıp İfade",
                        orientation="h",
                        text="Tekrar Sayısı",
                    )
                    fig_qng.update_layout(height=300, margin=dict(t=10, b=10, l=10, r=10))
                    st.plotly_chart(fig_qng, width="stretch")
                else:
                    st.info("Kalıp çıkaracak kadar tekrarlayan soru bulunamadı.")

            with qa_col2:
                st.markdown("**🤖 Yapay Zeka S&C Dönüşüm Önerisi**")
                if st.button("Gemini ile Soru-Cevap İçgörüsü Üret", key="btn_qa_ai", type="primary"):
                    if not gemini_api_key:
                        st.error("Sol menüdeki 'Gemini API Anahtarı' alanına anahtarını yapıştır veya .env dosyasına ekle.")
                    else:
                        qa_prompt = f"""
Sen bir e-ticaret dönüşüm optimizasyonu (CRO) uzmanısın. Aşağıda '{secilen_ad}' ürünü için müşterilerin satıcıya sorduğu gerçek sorular ve cevaplar yer alıyor:

{format_questions_for_ai(prod_questions)}

Lütfen Türkçe ve maddeler halinde şu 3 başlıkta somut öneri ver:
1. Müşterilerin Satın Almadan Önce En Çok Tereddüt Ettiği 3 Konu
2. Ürün Açıklamasına Hemen Eklenmesi Gereken Eksik Bilgiler
3. Ürün Görsellerine (İnfografik) Yazılacak 3 Kısa Dönüşüm Artırıcı Mesaj
"""
                        with st.spinner("Gemini müşteri sorularını analiz ediyor..."):
                            try:
                                st.session_state[f"qa_ai_{secilen_id}"] = generate_ai_report(gemini_api_key, qa_prompt)
                            except Exception as e:
                                st.error(f"AI Hatası: {e}")

                if f"qa_ai_{secilen_id}" in st.session_state:
                    with st.container(border=True):
                        st.markdown(st.session_state[f"qa_ai_{secilen_id}"])

            with st.expander("📋 Kayıtlı Tüm Müşteri Sorularını ve Cevaplarını Gör", expanded=False):
                for _, qrow in prod_questions.iterrows():
                    with st.container(border=True):
                        st.markdown(f"**❓ Soru:** {qrow['question_text']}")
                        ans_val = qrow["answer_text"] if pd.notna(qrow["answer_text"]) and qrow["answer_text"] else "_Henüz cevaplanmamış_"
                        st.markdown(f"**💬 Satıcı Cevabı:** {ans_val}")
        else:
            st.info("Bu ürün için henüz soru-cevap çekilmemiş. Sol menüdeki 'Fiyat, Yorum & Soruları Şimdi Tara' butonuna basabilirsin.")

        st.divider()
        st.subheader("💬 Kayıtlı Yorumlar")
        if not prod_reviews.empty:
            col_f1, col_f2 = st.columns([2, 1])
            with col_f1:
                sadece_olumsuz = st.checkbox("Sadece olumsuz yorumları (1-3 ⭐) göster")
            with col_f2:
                gorunum = st.radio("Görünüm", ["Kart (Tam Metin)", "Tablo"], horizontal=True, label_visibility="collapsed")

            gosterilecek = neg_reviews if sadece_olumsuz else prod_reviews

            if gorunum == "Kart (Tam Metin)":
                for _, row in gosterilecek.iterrows():
                    with st.container(border=True):
                        yildiz = "⭐" * int(row["rating"])
                        ikon = "🔴" if row["rating"] <= 3 else "🟢"
                        tarih = str(row["scraped_at"])[:16]
                        st.markdown(f"{yildiz} **({row['rating']}/5)** &nbsp;|&nbsp; {ikon} **{row['complaint_category']}** &nbsp;|&nbsp; `{tarih}`")
                        st.write(row["review_text"])
            else:
                st.dataframe(
                    gosterilecek[["rating", "sentiment", "complaint_category", "review_text", "scraped_at"]],
                    width="stretch",
                    hide_index=True,
                )
        else:
            st.info("Bu ürün için henüz yorum çekilmemiş.")

    # ==================== SEKME 4: RAKİP KARŞILAŞTIRMA & AI ====================
    with tab_comp:
        if len(products_df) < 2:
            st.warning("Karşılaştırma yapmak için sol menüden en az 2 ürün eklemelisin.")
        else:
            urun_listesi = products_df["product_name"].tolist()
            sel1, sel2 = st.columns(2)
            with sel1:
                ad_a = st.selectbox("1. Ürün (Kendi Ürünün / Baz)", urun_listesi, index=0)
            with sel2:
                ad_b = st.selectbox("2. Ürün (Rakip)", urun_listesi, index=1)

            id_a = int(products_df[products_df["product_name"] == ad_a]["product_id"].iloc[0])
            id_b = int(products_df[products_df["product_name"] == ad_b]["product_id"].iloc[0])

            fiyat_a = get_latest_price(id_a)
            fiyat_b = get_latest_price(id_b)

            rev_a = reviews_df[reviews_df["product_id"] == id_a] if not reviews_df.empty else pd.DataFrame()
            rev_b = reviews_df[reviews_df["product_id"] == id_b] if not reviews_df.empty else pd.DataFrame()

            ort_a = rev_a["rating"].mean() if not rev_a.empty else 0
            ort_b = rev_b["rating"].mean() if not rev_b.empty else 0

            neg_oran_a = (len(rev_a[rev_a["rating"] <= 3]) / len(rev_a) * 100) if not rev_a.empty else 0
            neg_oran_b = (len(rev_b[rev_b["rating"] <= 3]) / len(rev_b) * 100) if not rev_b.empty else 0

            st.subheader("📌 Sayısal Kıyaslama")
            k1, k2 = st.columns(2)

            with k1:
                with st.container(border=True):
                    st.markdown(f"### 🟦 {ad_a}")
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Güncel Fiyat", f"{fiyat_a:.2f} TL" if fiyat_a else "Yok")
                    m2.metric("Ort. Puan", f"{ort_a:.2f} ⭐" if not rev_a.empty else "-")
                    m3.metric("Şikayet Oranı", f"%{neg_oran_a:.1f}")

            with k2:
                with st.container(border=True):
                    st.markdown(f"### 🟧 {ad_b}")
                    fark_str = None
                    if fiyat_a and fiyat_b:
                        fark_yuzde = ((fiyat_b - fiyat_a) / fiyat_a) * 100
                        fark_str = f"{fark_yuzde:+.1f}%"
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Güncel Fiyat", f"{fiyat_b:.2f} TL" if fiyat_b else "Yok", delta=fark_str)
                    m2.metric("Ort. Puan", f"{ort_b:.2f} ⭐" if not rev_b.empty else "-")
                    m3.metric("Şikayet Oranı", f"%{neg_oran_b:.1f}")

            st.subheader("📊 Şikayet Kategorileri Karşılaştırması")
            neg_a = rev_a[rev_a["rating"] <= 3]["complaint_category"].value_counts() if not rev_a.empty else pd.Series(dtype=int)
            neg_b = rev_b[rev_b["rating"] <= 3]["complaint_category"].value_counts() if not rev_b.empty else pd.Series(dtype=int)
            comp_df = pd.DataFrame({ad_a: neg_a, ad_b: neg_b}).fillna(0)
            if not comp_df.empty:
                comp_melt = comp_df.reset_index().melt(id_vars="complaint_category", var_name="Ürün", value_name="Adet")
                fig_comp = px.bar(comp_melt, x="complaint_category", y="Adet", color="Ürün", barmode="group")
                fig_comp.update_layout(height=360, xaxis_title="Kategori", margin=dict(t=20, b=20, l=20, r=20))
                st.plotly_chart(fig_comp, width="stretch")
            else:
                st.info("Karşılaştırılacak olumsuz şikayet verisi henüz yok.")

            st.divider()
            st.subheader("🤖 Yapay Zeka Rakip & Strateji Raporu")

            if st.button("Gemini ile Karşılaştırmalı Analiz Üret", type="primary"):
                if not gemini_api_key:
                    st.error("Lütfen sol menüdeki 'Gemini API Anahtarı' alanına anahtarını yapıştır veya .env dosyasına ekle.")
                else:
                    prompt = f"""
Sen deneyimli bir e-ticaret veri analisti ve satış stratejistisin. Aşağıdaki iki e-ticaret ürününün fiyat ve müşteri yorumlarını kıyasla.

1. ÜRÜN (BAZ): {ad_a}
Güncel Fiyat: {fiyat_a} TL | Ortalama Puan: {ort_a:.2f} | Şikayet Oranı: %{neg_oran_a:.1f}
Yorumlar:
{format_reviews_for_ai(rev_a)}

2. ÜRÜN (RAKİP): {ad_b}
Güncel Fiyat: {fiyat_b} TL | Ortalama Puan: {ort_b:.2f} | Şikayet Oranı: %{neg_oran_b:.1f}
Yorumlar:
{format_reviews_for_ai(rev_b)}

Lütfen Türkçe, maddeler halinde ve doğrudan aksiyon alınabilir şu 4 başlıkta rapor hazırla:
1. Fiyat ve Algı Konumlandırması (Kim pahalı, fiyat farkı yorumlara nasıl yansımış?)
2. Rakibin En Zayıf Noktaları (Müşteriler rakipte en çok neden şikayetçi?)
3. Bizim Ürünümüzün Güçlü ve Gelişime Açık Yönleri
4. Satışı Artıracak 3 Somut Aksiyon Önerisi (Ürün açıklaması, paketleme veya fiyat stratejisi)
"""
                    with st.spinner("Gemini yorumları analiz edip grafikli strateji raporunu hazırlıyor..."):
                        try:
                            st.session_state["ai_rapor"] = generate_ai_report(gemini_api_key, prompt)
                            st.session_state["ai_meta"] = {
                                "tarih": datetime.now().strftime("%d.%m.%Y %H:%M"),
                                "ad_a": ad_a,
                                "ad_b": ad_b,
                                "fiyat_a": fiyat_a,
                                "fiyat_b": fiyat_b,
                                "ort_a": ort_a,
                                "ort_b": ort_b,
                                "neg_a": neg_oran_a,
                                "neg_b": neg_oran_b,
                            }
                            st.session_state["ai_rev_a"] = rev_a.copy()
                            st.session_state["ai_rev_b"] = rev_b.copy()
                        except Exception as e:
                            st.error(f"AI Rapor Hatası: {e}")

            if "ai_rapor" in st.session_state:
                rapor_metni = st.session_state["ai_rapor"]
                meta = st.session_state["ai_meta"]
                s_rev_a = st.session_state["ai_rev_a"]
                s_rev_b = st.session_state["ai_rev_b"]

                with st.container(border=True):
                    st.markdown(rapor_metni)

                pdf_bytes = create_pdf_report(meta, rapor_metni, s_rev_a, s_rev_b)
                dosya_adi = f"Rakip_Analiz_Raporu_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"

                btn_col1, btn_col2, btn_col3 = st.columns(3)
                with btn_col1:
                    st.download_button(
                        label="📄 PDF Raporunu İndir",
                        data=pdf_bytes,
                        file_name=dosya_adi,
                        mime="application/pdf",
                        width="stretch",
                    )

                with btn_col2:
                    if st.button("📎 PDF'i Telegram'a Gönder", width="stretch"):
                        aciklama = f"📊 Rakip Analiz Raporu ({meta['tarih']})\n🟦 {meta['ad_a']} vs 🟧 {meta['ad_b']}"
                        ok = send_telegram_document(pdf_bytes, dosya_adi, aciklama)
                        if ok:
                            st.success("Grafikli PDF Telegram'a gönderildi!")
                        else:
                            st.error("PDF gönderilemedi, terminaldeki hatayı kontrol et.")

                with btn_col3:
                    if st.button("📲 Metni Telegram'a Gönder", width="stretch"):
                        baslik = (
                            f"🤖 AI RAKİP ANALİZ RAPORU ({meta['tarih']})\n"
                            f"🟦 {meta['ad_a']} vs 🟧 {meta['ad_b']}\n\n"
                        )
                        send_long_telegram_message(baslik + rapor_metni)
                        st.success("Rapor metni Telegram'a gönderildi!")

    # ==================== SEKME 5: ÜRÜN YÖNETİMİ ====================
    with tab_manage:
        st.subheader("⚙️ Kayıtlı Ürünleri Düzenle veya Sil")

        yonet_ad = st.selectbox("İşlem yapmak istediğin ürünü seç:", products_df["product_name"].tolist(), key="manage_select")
        secili_satir = products_df[products_df["product_name"] == yonet_ad].iloc[0]
        yonet_id = int(secili_satir["product_id"])

        with st.form("edit_product_form"):
            plat_list = ["Trendyol", "Hepsiburada"]
            mevcut_plat_idx = plat_list.index(secili_satir["platform"]) if secili_satir["platform"] in plat_list else 0

            e_plat = st.selectbox("Platform", plat_list, index=mevcut_plat_idx)
            e_name = st.text_input("Ürün Adı", value=str(secili_satir["product_name"] or ""))
            e_seller = st.text_input("Satıcı Adı", value=str(secili_satir["seller_name"] or ""))
            e_url = st.text_input("Ürün Linki", value=str(secili_satir["product_url"] or ""))
            e_mine = st.checkbox("Bu benim kendi ürünüm", value=bool(secili_satir["is_my_product"]))

            if st.form_submit_button("💾 Değişiklikleri Kaydet", type="primary"):
                if e_name and e_url:
                    try:
                        update_product(yonet_id, e_plat, e_name, e_seller, e_url, e_mine)
                        st.success("Ürün bilgileri güncellendi!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Güncelleme hatası: {e}")
                else:
                    st.warning("Ürün adı ve linki boş bırakılamaz.")

        st.divider()
        st.markdown("### 🗑️ Ürünü Kalıcı Olarak Sil")
        st.caption("Bu işlem seçili ürünü ve ona bağlı tüm fiyat geçmişini, yorumları ve soru-cevap kayıtlarını veritabanından siler.")
        onay = st.checkbox(f"'{yonet_ad}' ürününü ve tüm verilerini silmek istediğimi onaylıyorum.")
        if st.button("Ürünü Sil", disabled=not onay):
            delete_product(yonet_id)
            st.session_state.pop("ai_rapor", None)
            st.success("Ürün ve ilişkili tüm veriler silindi.")
            st.rerun()