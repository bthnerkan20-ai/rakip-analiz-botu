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
from scraper import detect_platform, fetch_product_meta
from notifier import send_telegram_document, send_telegram_message

load_dotenv()

st.set_page_config(page_title="Rakip & Yorum Analiz Paneli", page_icon="📊", layout="wide")

# === MODERN SAAS TEMA & PLOTLY PALETI ===
import plotly.io as pio
pio.templates["saas_dark"] = go.layout.Template(
    layout=go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, Segoe UI, sans-serif", color="#E2E8F0", size=12),
        colorway=["#00E5FF", "#FF5252", "#FFB300", "#00E676", "#E040FB", "#38BDF8"],
        xaxis=dict(gridcolor="rgba(255,255,255,0.07)", zerolinecolor="rgba(255,255,255,0.15)"),
        yaxis=dict(gridcolor="rgba(255,255,255,0.07)", zerolinecolor="rgba(255,255,255,0.15)"),
        hoverlabel=dict(bgcolor="#1E293B", bordercolor="#334155", font=dict(color="#F8FAFC")),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color="#CBD5E1")),
    )
)
pio.templates.default = "saas_dark"

st.markdown("""
<style>
    .stApp { background-color: #0B0F17; }
    section[data-testid="stSidebar"] {
        background-color: #101622;
        border-right: 1px solid rgba(255,255,255,0.07);
    }
    div[data-testid="stMetric"] {
        background: linear-gradient(145deg, #131B2B, #0F1522);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 12px;
        padding: 16px 18px;
        box-shadow: 0 4px 16px rgba(0,0,0,0.25);
        transition: border-color 0.2s ease, transform 0.2s ease;
    }
    div[data-testid="stMetric"]:hover {
        border-color: rgba(0, 229, 255, 0.45);
        transform: translateY(-2px);
    }
    div[data-testid="stMetricLabel"] { color: #94A3B8 !important; font-size: 0.85rem !important; }
    div[data-testid="stMetricValue"] { color: #F8FAFC !important; font-weight: 700 !important; }
    button[data-baseweb="tab"] {
        background-color: transparent !important;
        border-radius: 8px 8px 0 0;
        padding: 8px 16px !important;
        font-weight: 600 !important;
    }
    .stButton > button {
        border-radius: 8px !important;
        font-weight: 600 !important;
        border: 1px solid rgba(255,255,255,0.12) !important;
    }
    hr { border-color: rgba(255,255,255,0.08) !important; }

    [data-testid="stDeployButton"], .stDeployButton, #MainMenu, footer {
        display: none !important;
        visibility: hidden !important;
    }
    .block-container { padding-top: 2rem !important; }
    .saas-hero {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 14px;
        background: linear-gradient(135deg, #131B2E 0%, #0F1624 100%);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 14px;
        padding: 20px 24px;
        margin-bottom: 20px;
        box-shadow: 0 8px 24px rgba(0,0,0,0.28);
    }
    .saas-hero h1 {
        margin: 0;
        font-size: 1.55rem;
        font-weight: 700;
        color: #F8FAFC;
        letter-spacing: -0.02em;
    }
    .saas-hero p {
        margin: 4px 0 0 0;
        font-size: 0.9rem;
        color: #94A3B8;
    }
    .saas-badges {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        align-items: center;
    }
    .saas-pill {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.1);
        color: #CBD5E1;
        padding: 6px 12px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
    }
    .saas-pill-live {
        background: rgba(0, 230, 118, 0.12);
        border: 1px solid rgba(0, 230, 118, 0.35);
        color: #00E676;
    }
    .sidebar-brand {
        font-size: 1.15rem;
        font-weight: 700;
        color: #F8FAFC;
        letter-spacing: -0.01em;
        padding: 4px 0 10px 0;
    }
    .sidebar-brand span { color: #00E5FF; }

    .exec-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 14px;
        margin: 8px 0 20px 0;
    }
    @media (max-width: 900px) {
        .exec-grid { grid-template-columns: 1fr; }
    }
    .exec-card {
        background: linear-gradient(145deg, #131B2B, #0F1522);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 12px;
        padding: 16px 18px;
        box-shadow: 0 4px 16px rgba(0,0,0,0.22);
    }
    .exec-card.opp { border-left: 4px solid #00E676; }
    .exec-card.risk { border-left: 4px solid #FF5252; }
    .exec-card.pos { border-left: 4px solid #00E5FF; }
    .exec-tag {
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: #94A3B8;
        margin-bottom: 6px;
    }
    .exec-title {
        font-size: 1.02rem;
        font-weight: 700;
        color: #F8FAFC;
        margin-bottom: 4px;
    }
    .exec-desc {
        font-size: 0.84rem;
        color: #CBD5E1;
        line-height: 1.45;
    }

    .stAppDeployButton, [data-testid="stAppDeployButton"], [data-testid="stToolbarActions"] {
        display: none !important;
        visibility: hidden !important;
    }
</style>
""", unsafe_allow_html=True)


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


def set_my_product(product_id):
    with pyodbc.connect(CONN_STR) as conn:
        cur = conn.cursor()
        cur.execute("UPDATE Products SET is_my_product = 0")
        if product_id is not None:
            cur.execute("UPDATE Products SET is_my_product = 1 WHERE product_id = ?", (int(product_id),))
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
    _firma_raw = str(meta.get("firma_adi", "")).strip()
    _pdf_title = f"{clean_for_pdf(_firma_raw)} | Rakip & Yorum Analiz Raporu" if _firma_raw else "E-Ticaret Rakip & Yorum Analiz Raporu"
    _pdf_sub = f"Hazirlayan: {clean_for_pdf(_firma_raw)}  |  Tarih: {meta['tarih']}" if _firma_raw else f"Olusturulma Tarihi: {meta['tarih']}"
    pdf.cell(0, 8, _pdf_title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(12)
    pdf.set_font(font_name, "", 9)
    pdf.set_text_color(203, 213, 225)
    pdf.cell(0, 6, _pdf_sub, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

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
    st.markdown('<div class="sidebar-brand">Rakip<span>IQ</span> Analiz</div>', unsafe_allow_html=True)
    with st.expander("\u2699\ufe0f Sistem & AI Ayarlar\u0131", expanded=False):
        if env_gemini_key:
            st.caption("\U0001f7e2 Yapay Zeka Ba\u011flant\u0131s\u0131 Aktif")
            override_key = st.text_input(
                "\u00d6zel API Anahtar\u0131 (Opsiyonel)",
                type="password",
                placeholder="Varsay\u0131lan anahtar kullan\u0131l\u0131yor",
            )
            gemini_api_key = override_key.strip() or env_gemini_key
        else:
            gemini_api_key = st.text_input(
                "Gemini API Anahtar\u0131",
                type="password",
                placeholder="AIzaSy...",
            )
    st.divider()
    st.header("\u2795 Yeni \u00dcr\u00fcn Ekle")
    _PLAT_LIST = ["Trendyol", "Hepsiburada", "Amazon TR", "N11"]
    _add_tab1, _add_tab2 = st.tabs(["Tekli (Auto-Fill)", "Toplu Link"])

    with _add_tab1:
        _af_url = st.text_input(
            "\u00dcr\u00fcn Linki",
            placeholder="Trendyol, Hepsiburada, Amazon TR veya N11 linki...",
            key="af_url_input",
        )
        if st.button("\u2728 Bilgileri Otomatik \u00c7ek", use_container_width=True, key="btn_autofill"):
            if _af_url.strip():
                with st.spinner("Link taran\u0131yor (platform, isim, sat\u0131c\u0131)..."):
                    try:
                        _meta = fetch_product_meta(_af_url.strip())
                        st.session_state["af_plat"] = _meta["platform"] if _meta["platform"] in _PLAT_LIST else "Trendyol"
                        if _meta["name"]:
                            st.session_state["af_name"] = _meta["name"]
                        if _meta["seller"]:
                            st.session_state["af_seller"] = _meta["seller"]
                        if _meta.get("price"):
                            st.success(f"\u00c7ekildi: {_meta['platform']} | {_meta['price']:.2f} TL")
                        else:
                            st.info(f"Platform alg\u0131land\u0131 ({_meta['platform']}). \u0130smi elle tamamlayabilirsin.")
                    except Exception as _ae:
                        st.error(f"Auto-Fill hatas\u0131: {_ae}")
            else:
                st.warning("\u00d6nce bir \u00fcr\u00fcn linki yap\u0131\u015ft\u0131r.")

        _def_plat = st.session_state.get("af_plat", detect_platform(_af_url) if _af_url else "Trendyol")
        _plat_idx = _PLAT_LIST.index(_def_plat) if _def_plat in _PLAT_LIST else 0

        with st.form("add_product_form", clear_on_submit=False):
            platform = st.selectbox("Platform", _PLAT_LIST, index=_plat_idx)
            p_name = st.text_input("\u00dcr\u00fcn Ad\u0131", value=st.session_state.get("af_name", ""), placeholder="\u00d6rn: C Vitamini Serum")
            seller = st.text_input("Sat\u0131c\u0131 Ad\u0131", value=st.session_state.get("af_seller", ""), placeholder="\u00d6rn: Rakip Ma\u011faza")
            is_mine = st.checkbox("Bu benim kendi \u00fcr\u00fcn\u00fcm")
            submitted = st.form_submit_button("Veritaban\u0131na Kaydet", type="primary", use_container_width=True)

            if submitted:
                _final_url = _af_url.strip()
                if p_name.strip() and _final_url:
                    try:
                        add_product(platform, p_name.strip(), seller.strip(), _final_url, is_mine)
                        for _k in ["af_plat", "af_name", "af_seller"]:
                            st.session_state.pop(_k, None)
                        st.success("\u00dcr\u00fcn eklendi!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Hata (Link zaten ekli olabilir): {e}")
                else:
                    st.warning("\u00dcr\u00fcn ad\u0131 ve linki zorunludur.")

    with _add_tab2:
        st.caption("Her sat\u0131ra 1 \u00fcr\u00fcn linki yap\u0131\u015ft\u0131r (Trendyol, Hepsiburada, Amazon TR, N11).")
        _bulk_urls = st.text_area("Toplu Link Listesi", height=120, placeholder="https://www.trendyol.com/...\nhttps://www.amazon.com.tr/...\nhttps://www.n11.com/...", key="bulk_urls_txt")
        _bulk_fetch = st.checkbox("\u0130simleri otomatik \u00e7ek (yava\u015f ama tam)", value=False, key="bulk_fetch_chk")
        if st.button("\U0001f4e5 Toplu Ekle", use_container_width=True, key="btn_bulk_add"):
            _lines = [ln.strip() for ln in (_bulk_urls or "").splitlines() if ln.strip().startswith("http")]
            if not _lines:
                st.warning("En az 1 ge\u00e7erli http/https linki gir.")
            else:
                _eklenen, _hata = 0, 0
                _prog = st.progress(0.0)
                for _i, _u in enumerate(_lines):
                    _p = detect_platform(_u)
                    _nm, _sl = "", ""
                    if _bulk_fetch:
                        try:
                            _m = fetch_product_meta(_u)
                            _p = _m.get("platform") or _p
                            _nm = _m.get("name") or ""
                            _sl = _m.get("seller") or ""
                        except Exception:
                            pass
                    if not _nm:
                        _slug = _u.split("?")[0].rstrip("/").split("/")[-1].replace("-", " ").strip()
                        _nm = (_slug[:60].title()) if len(_slug) > 3 else f"{_p} \u00dcr\u00fcn\u00fc #{_i+1}"
                    try:
                        add_product(_p, _nm, _sl, _u, False)
                        _eklenen += 1
                    except Exception:
                        _hata += 1
                    _prog.progress((_i + 1) / len(_lines))
                st.success(f"+{_eklenen} \u00fcr\u00fcn eklendi" + (f" ({_hata} atland\u0131/mevcut)" if _hata else ""))
                if _eklenen > 0:
                    st.rerun()

    st.divider()
    st.header("🚀 Botu Çalıştır")
    if st.button("Fiyat, Yorum & Soruları Şimdi Tara", type="primary", width="stretch"):
        with st.spinner("Trendyol, Hepsiburada, Amazon TR & N11 taranıyor (fiyat, stok, yorum ve soru-cevap)..."):
            run_tracker()
        st.success("Tarama tamamlandı!")
        st.rerun()


# --- ANA EKRAN ---

products_df = query_df(
    "SELECT product_id, platform, product_name, seller_name, product_url, is_my_product FROM Products"
)
reviews_df = query_df("SELECT * FROM Reviews")
questions_df = query_df("SELECT * FROM Questions")
all_prices_df = query_df("SELECT product_id, price, in_stock, scraped_at FROM PriceHistory ORDER BY scraped_at ASC")
_plat_cnt = products_df["platform"].nunique() if not products_df.empty else 0
_last_ts = pd.to_datetime(all_prices_df["scraped_at"]).max().strftime("%d.%m.%Y %H:%M") if not all_prices_df.empty else "Hen\u00fcz yok"
from alerts import load_alert_history as _load_ah_hero, load_collections, save_collection
_alarm_cnt = len(_load_ah_hero())
st.markdown(
    f"""
    <div class="saas-hero">
        <div>
            <h1>Rakip &amp; Yorum Analiz Paneli</h1>
            <p>Trendyol, Hepsiburada, Amazon TR &amp; N11 Ger\u00e7ek Zamanl\u0131 Fiyat, Stok ve M\u00fc\u015fteri \u0130stihbarat\u0131</p>
        </div>
        <div class="saas-badges">
            <span class="saas-pill saas-pill-live">&#9679; Canl\u0131 \u0130zleme</span>
            <span class="saas-pill">{len(products_df)} \u00dcr\u00fcn &bull; {_plat_cnt} Platform</span>
            <span class="saas-pill">Son Tarama: {_last_ts}</span>
            <span class="saas-pill">&#128276; {_alarm_cnt} Alarm</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)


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
    # === TERMINATOR_V3_OPS_BAR ===
    _all_products_df = products_df.copy()
    _coll_map = load_collections()
    _existing_colls = sorted({v for v in _coll_map.values() if v})

    _op_c1, _op_c2 = st.columns([2, 3])
    with _op_c1:
        _sel_coll = st.selectbox(
            "\U0001f5c2\ufe0f Koleksiyon / Kategori Filtresi",
            ["T\u00fcm\u00fc"] + _existing_colls + (["Etiketsiz"] if _existing_colls else []),
            key="v3_coll_filter",
        )
    with _op_c2:
        with st.expander("\U0001f3f7\ufe0f \u00dcr\u00fcn\u00fc Koleksiyona Ata / D\u00fczenle", expanded=False):
            _ac1, _ac2, _ac3 = st.columns([2, 2, 1])
            with _ac1:
                _tag_prod = st.selectbox("\u00dcr\u00fcn", _all_products_df["product_name"].tolist(), key="v3_tag_prod")
            with _ac2:
                _tag_pid = int(_all_products_df[_all_products_df["product_name"] == _tag_prod]["product_id"].iloc[0])
                _tag_val = st.text_input(
                    "Koleksiyon Ad\u0131",
                    value=_coll_map.get(str(_tag_pid), ""),
                    placeholder="\u00d6rn: Kozmetik, M\u00fc\u015fteri A",
                    key="v3_tag_val",
                )
            with _ac3:
                st.write("")
                st.write("")
                if st.button("Kaydet", key="v3_tag_save", use_container_width=True):
                    save_collection(_tag_pid, _tag_val)
                    st.rerun()

    if _sel_coll != "T\u00fcm\u00fc":
        if _sel_coll == "Etiketsiz":
            _keep_ids = [int(pid) for pid in products_df["product_id"] if str(int(pid)) not in _coll_map]
        else:
            _keep_ids = [int(pid) for pid in products_df["product_id"] if _coll_map.get(str(int(pid))) == _sel_coll]
        if _keep_ids:
            products_df = products_df[products_df["product_id"].isin(_keep_ids)].copy()
            reviews_df = reviews_df[reviews_df["product_id"].isin(_keep_ids)].copy() if not reviews_df.empty else reviews_df
            questions_df = questions_df[questions_df["product_id"].isin(_keep_ids)].copy() if not questions_df.empty else questions_df
            all_prices_df = all_prices_df[all_prices_df["product_id"].isin(_keep_ids)].copy() if not all_prices_df.empty else all_prices_df
        else:
            st.warning(f"'{_sel_coll}' koleksiyonunda hen\u00fcz \u00fcr\u00fcn yok, t\u00fcm \u00fcr\u00fcnler g\u00f6steriliyor.")

    summary_df = build_summary_table(products_df, all_prices_df, reviews_df, questions_df)

    # === BUGUN NE DEGISTI (SON 24 SAAT) ===
    _cutoff_24h = pd.Timestamp.now() - pd.Timedelta(hours=24)
    _changes_24h = []
    if not all_prices_df.empty:
        _p24 = all_prices_df.copy()
        _p24["scraped_at"] = pd.to_datetime(_p24["scraped_at"], errors="coerce")
        _p24 = _p24.dropna(subset=["scraped_at"]).sort_values("scraped_at")
        _name_lookup = dict(zip(products_df["product_id"], products_df["product_name"]))
        for _pid, _grp in _p24.groupby("product_id"):
            if len(_grp) >= 2 and _grp["scraped_at"].iloc[-1] >= _cutoff_24h:
                _p_old = float(_grp["price"].iloc[-2])
                _p_new = float(_grp["price"].iloc[-1])
                _nm = str(_name_lookup.get(_pid, f"#{_pid}"))[:34]
                if _p_old > 0 and abs(_p_new - _p_old) >= 0.01:
                    _pct = ((_p_new - _p_old) / _p_old) * 100
                    _ico = "\U0001f4c9" if _p_new < _p_old else "\U0001f4c8"
                    _changes_24h.append(f"{_ico} **{_nm}**: {_p_old:.2f} TL \u2192 {_p_new:.2f} TL ({_pct:+.1f}%)")
                _s_old = 1 if (pd.isna(_grp["in_stock"].iloc[-2]) or bool(_grp["in_stock"].iloc[-2])) else 0
                _s_new = 1 if (pd.isna(_grp["in_stock"].iloc[-1]) or bool(_grp["in_stock"].iloc[-1])) else 0
                if _s_old == 1 and _s_new == 0:
                    _changes_24h.append(f"\U0001f6a8 **{_nm}**: Stok t\u00fckendi!")
                elif _s_old == 0 and _s_new == 1:
                    _changes_24h.append(f"\u2705 **{_nm}**: Tekrar sto\u011fa girdi!")

    if not reviews_df.empty and "scraped_at" in reviews_df.columns:
        _r24 = reviews_df.copy()
        _r24["scraped_at"] = pd.to_datetime(_r24["scraped_at"], errors="coerce")
        _r24_neg = _r24[(_r24["scraped_at"] >= _cutoff_24h) & (_r24["rating"] <= 2)]
        if len(_r24_neg) > 0:
            _changes_24h.append(f"\U0001f525 Son 24 saatte **{len(_r24_neg)} adet yeni 1-2\u2b50 olumsuz yorum** tespit edildi.")

    with st.expander(f"\u26a1 Bug\u00fcn Ne De\u011fi\u015fti? (Son 24 Saat \u2022 {len(_changes_24h)} hareket)", expanded=bool(_changes_24h)):
        if _changes_24h:
            for _chg in _changes_24h[:12]:
                st.markdown(f"- {_chg}")
        else:
            st.caption("Son 24 saatte fiyat, stok veya kritik olumsuz yorum de\u011fi\u015fikli\u011fi tespit edilmedi.")


    # === YONETICI OZETI BANDI ===
    import html as _html
    _fiyat_s = summary_df.dropna(subset=["G\u00fcncel Fiyat (TL)"])
    _stok_disi = summary_df[summary_df["Stok"].astype(str).str.contains("T\u00fckendi|Yok|D\u0131\u015f\u0131", case=False, na=False)]
    if not _stok_disi.empty:
        _firsat_baslik = f"{len(_stok_disi)} Rakipte Stok Sorunu"
        _firsat_metin = f"{short_label(str(_stok_disi.iloc[0]['\u00dcr\u00fcn Ad\u0131']), 26)} stok d\u0131\u015f\u0131. Fiyat veya reklam avantaj\u0131 i\u00e7in f\u0131rsat penceresi a\u00e7\u0131k."
    elif not _fiyat_s.empty:
        _en_pahali = _fiyat_s.loc[_fiyat_s["G\u00fcncel Fiyat (TL)"].idxmax()]
        _en_ucuz_p = _fiyat_s.loc[_fiyat_s["G\u00fcncel Fiyat (TL)"].idxmin()]
        _fark_tl = float(_en_pahali["G\u00fcncel Fiyat (TL)"]) - float(_en_ucuz_p["G\u00fcncel Fiyat (TL)"])
        _firsat_baslik = "T\u00fcm Rakipler Stokta"
        _firsat_metin = f"Pazarda en ucuz ve en pahal\u0131 \u00fcr\u00fcn aras\u0131nda {_fark_tl:.0f} TL makas var (En uygun: {short_label(str(_en_ucuz_p['\u00dcr\u00fcn Ad\u0131']), 20)})."
    else:
        _firsat_baslik = "Veri Bekleniyor"
        _firsat_metin = "F\u0131rsat analizi i\u00e7in ilk fiyat taramas\u0131n\u0131 ba\u015flatabilirsin."
    _neg_ozet = reviews_df[reviews_df["rating"] <= 3] if not reviews_df.empty else pd.DataFrame()
    if not _neg_ozet.empty and "complaint_category" in _neg_ozet.columns:
        _top_kat = _neg_ozet["complaint_category"].value_counts()
        _risk_kat = str(_top_kat.index[0])
        _risk_adet = int(_top_kat.iloc[0])
        _risk_oran = (_risk_adet / len(_neg_ozet)) * 100
        _risk_baslik = f"\u00d6ne \u00c7\u0131kan Risk: {_risk_kat}"
        _risk_metin = f"Olumsuz yorumlar\u0131n %{_risk_oran:.0f}'i ({_risk_adet} adet) bu ba\u015fl\u0131kta toplan\u0131yor. \u00dcr\u00fcn ve paketleme taraf\u0131nda \u00f6ncelik verilmeli."
    else:
        _risk_baslik = "D\u00fc\u015f\u00fck \u015eikayet Riski"
        _risk_metin = "Takip edilen \u00fcr\u00fcnlerde \u015fu an kritik seviyede olumsuz yorum k\u00fcmesi tespit edilmedi."
    if not _fiyat_s.empty:
        _ort_fiyat = float(_fiyat_s["G\u00fcncel Fiyat (TL)"].mean())
        _med_fiyat = float(_fiyat_s["G\u00fcncel Fiyat (TL)"].median())
        _my_rows = products_df[products_df["is_my_product"] == 1] if "is_my_product" in products_df.columns else pd.DataFrame()
        if not _my_rows.empty:
            _my_name = str(_my_rows.iloc[0]["product_name"])
            _my_sum = _fiyat_s[_fiyat_s["\u00dcr\u00fcn Ad\u0131"] == _my_name]
            if not _my_sum.empty:
                _my_p = float(_my_sum.iloc[0]["G\u00fcncel Fiyat (TL)"])
                _pct = ((_my_p - _ort_fiyat) / _ort_fiyat) * 100 if _ort_fiyat > 0 else 0.0
                _konum_baslik = f"Pazar Ortalamas\u0131na G\u00f6re %{_pct:+.1f}"
                _konum_metin = f"\u00dcr\u00fcn\u00fcn {_my_p:.2f} TL | Pazar Ort.: {_ort_fiyat:.2f} TL (Medyan: {_med_fiyat:.2f} TL)."
            else:
                _konum_baslik = f"Pazar Ortalamas\u0131: {_ort_fiyat:.2f} TL"
                _konum_metin = f"Medyan fiyat {_med_fiyat:.2f} TL ({len(_fiyat_s)} aktif \u00fcr\u00fcn baz al\u0131nd\u0131)."
        else:
            _konum_baslik = f"Pazar Ortalamas\u0131: {_ort_fiyat:.2f} TL"
            _konum_metin = f"Medyan fiyat {_med_fiyat:.2f} TL ({len(_fiyat_s)} aktif \u00fcr\u00fcn baz al\u0131nd\u0131)."
    else:
        _konum_baslik = "Pazar Fiyat\u0131 Hesaplanmad\u0131"
        _konum_metin = "Fiyat konumunu g\u00f6rmek i\u00e7in \u00fcr\u00fcn taramas\u0131 yapmal\u0131s\u0131n."
    st.markdown(
        f"""
        <div class="exec-grid">
            <div class="exec-card opp"><div class="exec-tag">F\u0131rsat &amp; Stok</div><div class="exec-title">{_html.escape(str(_firsat_baslik))}</div><div class="exec-desc">{_html.escape(str(_firsat_metin))}</div></div>
            <div class="exec-card risk"><div class="exec-tag">\u015eikayet Riski</div><div class="exec-title">{_html.escape(str(_risk_baslik))}</div><div class="exec-desc">{_html.escape(str(_risk_metin))}</div></div>
            <div class="exec-card pos"><div class="exec-tag">Pazar Konumu</div><div class="exec-title">{_html.escape(str(_konum_baslik))}</div><div class="exec-desc">{_html.escape(str(_konum_metin))}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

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
            l2.metric("🏅 Wilson Lideri", f"%{en_guvenilir['Wilson Skoru (%)']:.1f}", delta=short_label(en_guvenilir["Ürün Adı"], 22), delta_color="off", help="Yorum say\u0131s\u0131n\u0131 da hesaba katan g\u00fcvenilirlik puan\u0131d\u0131r. Az yorumlu 5 y\u0131ld\u0131zl\u0131 \u00fcr\u00fcnlerin yan\u0131ltmas\u0131n\u0131 \u00f6nler.")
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

        # === TERMINATOR_V3_QUICK_FILTER ===
        _qf1, _qf2 = st.columns([2, 2])
        with _qf1:
            _q_search = st.text_input(
                "\U0001f50e H\u0131zl\u0131 \u00dcr\u00fcn / Sat\u0131c\u0131 Ara",
                placeholder="\u00dcr\u00fcn ad\u0131 veya sat\u0131c\u0131 yaz...",
                key="v3_lead_search",
            )
        with _qf2:
            _avail_plats = sorted(lead_view["Platform"].dropna().astype(str).unique().tolist())
            _plat_sel = st.multiselect(
                "Platform Filtresi",
                options=_avail_plats,
                default=_avail_plats,
                key="v3_lead_plats",
            )

        _chip = st.radio(
            "H\u0131zl\u0131 Durum Filtresi",
            [
                "T\u00fcm\u00fc",
                "\U0001f534 Sto\u011fu Bitenler",
                "\U0001f4c9 F\u0131rsat / Fiyat\u0131 D\u00fc\u015fenler",
                "\u26a0\ufe0f Y\u00fcksek \u015eikayet (%20+)",
                "\u2b50 Sadece Benim \u00dcr\u00fcn\u00fcm",
            ],
            horizontal=True,
            key="v3_lead_chip",
        )

        if _q_search.strip():
            _q_low = _q_search.strip().lower()
            _mask_q = (
                lead_view["\u00dcr\u00fcn Ad\u0131"].astype(str).str.lower().str.contains(_q_low, regex=False, na=False)
                | lead_view["Sat\u0131c\u0131"].astype(str).str.lower().str.contains(_q_low, regex=False, na=False)
            )
            lead_view = lead_view[_mask_q]

        if _plat_sel:
            lead_view = lead_view[lead_view["Platform"].astype(str).isin(_plat_sel)]

        if _chip == "\U0001f534 Sto\u011fu Bitenler":
            lead_view = lead_view[lead_view["Stok"].astype(str).str.contains("T\u00fckendi|Yok|D\u0131\u015f\u0131", case=False, na=False)]
        elif _chip == "\U0001f4c9 F\u0131rsat / Fiyat\u0131 D\u00fc\u015fenler":
            _z_num = pd.to_numeric(lead_view["Z-Skoru"], errors="coerce")
            lead_view = lead_view[
                lead_view["Fiyat Durumu"].astype(str).str.contains("D\u00fc\u015f\u00fc\u015f|F\u0131rsat|\u0130ndirim|Dip|Ucuz", case=False, na=False)
                | (_z_num <= -1.0)
            ]
        elif _chip == "\u26a0\ufe0f Y\u00fcksek \u015eikayet (%20+)":
            lead_view = lead_view[pd.to_numeric(lead_view["\u015eikayet (%)"], errors="coerce") >= 20.0]
        elif _chip == "\u2b50 Sadece Benim \u00dcr\u00fcn\u00fcm":
            lead_view = lead_view[lead_view["T\u00fcr"].astype(str).str.contains("Benim", case=False, na=False)]

        st.caption(f"G\u00f6sterilen: **{len(lead_view)}** / {len(summary_df)} \u00fcr\u00fcn")

        st.dataframe(lead_view, width="stretch", hide_index=True)

        from io import BytesIO
        _xlsx_buf = BytesIO()
        with pd.ExcelWriter(_xlsx_buf, engine="openpyxl") as _writer:
            lead_view.to_excel(_writer, index=False, sheet_name="Liderlik_Tablosu")
            if not reviews_df.empty:
                _neg_exp = reviews_df[reviews_df["rating"] <= 3].merge(
                    products_df[["product_id", "platform", "product_name"]], on="product_id", how="left"
                )
                _exp_cols = [c for c in ["platform", "product_name", "rating", "complaint_category", "review_text", "review_date"] if c in _neg_exp.columns]
                if not _neg_exp.empty and _exp_cols:
                    _neg_exp[_exp_cols].to_excel(_writer, index=False, sheet_name="Sikayetler")
        _xlsx_bytes = _xlsx_buf.getvalue()
        csv_bytes = lead_view.to_csv(index=False).encode("utf-8-sig")

        dl_c1, dl_c2 = st.columns(2)
        with dl_c1:
            st.download_button(
                "\U0001f4ca Excel Raporu \u0130ndir (.xlsx)",
                data=_xlsx_bytes,
                file_name=f"Pazar_Analiz_Raporu_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )
        with dl_c2:
            st.download_button(
                "\U0001f4e5 Liderlik Tablosu \u0130ndir (.csv)",
                data=csv_bytes,
                file_name=f"Pazar_Liderlik_Tablosu_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                width="stretch",
            )


        st.divider()
        # === BENIM URUNUM & CANLI FIYAT SIMULATORU (WHAT-IF) ===
        st.markdown("### \U0001f39b\ufe0f Benim \u00dcr\u00fcn\u00fcm & Canl\u0131 Fiyat Sim\u00fclat\u00f6r\u00fc (What-If)")
        st.caption("Kendi \u00fcr\u00fcn\u00fcn\u00fc se\u00e7 ve fiyat de\u011fi\u015fikli\u011finin pazar s\u0131ralamas\u0131na etkisini anl\u0131k test et.")

        _my_opts = ["Se\u00e7ilmedi (Sadece Pazar Takibi)"] + products_df["product_name"].tolist()
        _curr_my = products_df[products_df["is_my_product"] == 1]
        _curr_idx = _my_opts.index(_curr_my.iloc[0]["product_name"]) if not _curr_my.empty and _curr_my.iloc[0]["product_name"] in _my_opts else 0

        my_col1, my_col2 = st.columns([3, 1])
        with my_col1:
            _secilen_benim = st.selectbox("\u2b50 Benim \u00dcr\u00fcn\u00fcm", _my_opts, index=_curr_idx, key="benim_urun_sec")
        with my_col2:
            st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
            if st.button("\U0001f4be Benim \u00dcr\u00fcn\u00fcm Olarak Kaydet", use_container_width=True, key="btn_save_my_prod"):
                if _secilen_benim == _my_opts[0]:
                    set_my_product(None)
                else:
                    _sel_pid = int(products_df[products_df["product_name"] == _secilen_benim]["product_id"].iloc[0])
                    set_my_product(_sel_pid)
                st.toast("Benim \u00dcr\u00fcn\u00fcm g\u00fcncellendi!", icon="\u2b50")
                st.rerun()

        if not fiyatli.empty and len(fiyatli) >= 2:
            _sim_names = fiyatli["\u00dcr\u00fcn Ad\u0131"].tolist()
            _sim_def = _sim_names.index(_curr_my.iloc[0]["product_name"]) if not _curr_my.empty and _curr_my.iloc[0]["product_name"] in _sim_names else 0
            _sim_prod = st.selectbox("Sim\u00fcle Edilecek \u00dcr\u00fcn", _sim_names, index=_sim_def, key="sim_target_prod")
            _curr_p = float(fiyatli[fiyatli["\u00dcr\u00fcn Ad\u0131"] == _sim_prod]["G\u00fcncel Fiyat (TL)"].iloc[0])
            _min_p = max(10.0, round(float(fiyatli["G\u00fcncel Fiyat (TL)"].min()) * 0.5, 0))
            _max_p = round(float(fiyatli["G\u00fcncel Fiyat (TL)"].max()) * 1.35, 0)
            if _max_p <= _min_p:
                _max_p = _min_p + 100.0

            _sim_price = st.slider(
                "Hedef Fiyat Senaryosu (TL)",
                min_value=float(_min_p),
                max_value=float(_max_p),
                value=float(_curr_p),
                step=5.0,
                key="sim_price_slider",
            )

            _sim_df = fiyatli[["\u00dcr\u00fcn Ad\u0131", "G\u00fcncel Fiyat (TL)"]].copy()
            _sim_df["Grup"] = "Rakip"
            _sim_df.loc[_sim_df["\u00dcr\u00fcn Ad\u0131"] == _sim_prod, "Grup"] = "Sim\u00fclasyon (Sen)"
            _orig_rank = int((_sim_df["G\u00fcncel Fiyat (TL)"] < _curr_p).sum()) + 1
            _sim_df.loc[_sim_df["\u00dcr\u00fcn Ad\u0131"] == _sim_prod, "G\u00fcncel Fiyat (TL)"] = _sim_price
            _sim_df = _sim_df.sort_values("G\u00fcncel Fiyat (TL)", ascending=True).reset_index(drop=True)
            _new_rank = int(_sim_df.index[_sim_df["\u00dcr\u00fcn Ad\u0131"] == _sim_prod][0]) + 1
            _rank_diff = _orig_rank - _new_rank

            _rakipler = _sim_df[_sim_df["\u00dcr\u00fcn Ad\u0131"] != _sim_prod].copy()
            _rakip_ort = float(_rakipler["G\u00fcncel Fiyat (TL)"].mean())
            _ort_fark_pct = ((_sim_price - _rakip_ort) / _rakip_ort) * 100 if _rakip_ort > 0 else 0.0
            _rakipler["abs_diff"] = (_rakipler["G\u00fcncel Fiyat (TL)"] - _sim_price).abs()
            _en_yakin = _rakipler.loc[_rakipler["abs_diff"].idxmin()]
            _yakin_fark = _sim_price - float(_en_yakin["G\u00fcncel Fiyat (TL)"])

            if _ort_fark_pct <= -15:
                _konum = "Agresif / F\u0131rsat"
            elif _ort_fark_pct <= 10:
                _konum = "Rekabet\u00e7i Bant"
            else:
                _konum = "Premium Konum"

            s1, s2, s3, s4 = st.columns(4)
            s1.metric("Yeni Fiyat S\u0131ras\u0131", f"{_new_rank}. / {len(_sim_df)}", delta=f"{_rank_diff:+d} s\u0131ra" if _rank_diff != 0 else "De\u011fi\u015fmedi")
            s2.metric("Rakip Ortalamas\u0131na Fark", f"%{_ort_fark_pct:+.1f}", delta=f"Ort: {_rakip_ort:.0f} TL", delta_color="off")
            s3.metric("En Yak\u0131n Rakip Fark\u0131", f"{_yakin_fark:+.0f} TL", delta=short_label(str(_en_yakin["\u00dcr\u00fcn Ad\u0131"]), 20), delta_color="off")
            s4.metric("Fiyat Konumland\u0131rmas\u0131", _konum, delta=f"{_sim_price - _curr_p:+.0f} TL de\u011fi\u015fim", delta_color="off")

            _sim_df["K\u0131sa Ad"] = _sim_df["\u00dcr\u00fcn Ad\u0131"].apply(lambda x: short_label(str(x), 24))
            with st.expander("\U0001f4b0 Net K\u00e2r, Komisyon & Ba\u015faba\u015f Hesaplay\u0131c\u0131", expanded=True):
                pc1, pc2, pc3, pc4 = st.columns(4)
                with pc1:
                    _maliyet = st.number_input("\u00dcr\u00fcn Maliyeti (TL, KDV Dahil)", min_value=0.0, value=round(_curr_p * 0.40, 2), step=5.0, key="sim_cost")
                with pc2:
                    _kom_pct = st.number_input("Pazaryeri Komisyonu (%)", min_value=0.0, max_value=60.0, value=20.0, step=0.5, key="sim_comm")
                with pc3:
                    _kargo = st.number_input("Kargo + Paketleme (TL)", min_value=0.0, value=55.0, step=2.5, key="sim_ship")
                with pc4:
                    _kdv_pct = st.number_input("KDV Oran\u0131 (%)", min_value=0.0, max_value=40.0, value=20.0, step=1.0, key="sim_vat")

                def _calc_profit(fiyat_val):
                    kom_t = fiyat_val * (_kom_pct / 100.0)
                    sat_kdv = fiyat_val * (_kdv_pct / (100.0 + _kdv_pct)) if _kdv_pct > 0 else 0.0
                    alis_kdv = _maliyet * (_kdv_pct / (100.0 + _kdv_pct)) if _kdv_pct > 0 else 0.0
                    gider_kdv = (kom_t + _kargo) * (20.0 / 120.0)
                    odenecek_kdv = max(0.0, sat_kdv - alis_kdv - gider_kdv)
                    net_k = fiyat_val - _maliyet - kom_t - _kargo - odenecek_kdv
                    return net_k, kom_t, odenecek_kdv

                _net_kar, _kom_tl, _od_kdv = _calc_profit(_sim_price)
                _curr_net_kar, _, _ = _calc_profit(_curr_p)
                _kar_fark = _net_kar - _curr_net_kar
                _marj_pct = (_net_kar / _sim_price * 100.0) if _sim_price > 0 else 0.0
                _roi_pct = (_net_kar / _maliyet * 100.0) if _maliyet > 0 else 0.0
                _top_kesinti = _kom_tl + _kargo + _od_kdv

                _lo, _hi = 0.0, max(5000.0, _maliyet * 5.0 + _kargo * 5.0)
                for _ in range(35):
                    _mid = (_lo + _hi) / 2.0
                    if _calc_profit(_mid)[0] < 0:
                        _lo = _mid
                    else:
                        _hi = _mid
                _basabas = _hi

                k1, k2, k3, k4 = st.columns(4)
                k1.metric("\u00dcr\u00fcn Ba\u015f\u0131 Net K\u00e2r", f"{_net_kar:.2f} TL", delta=f"{_kar_fark:+.2f} TL (mevcuta g\u00f6re)")
                k2.metric("Net K\u00e2r Marj\u0131", f"%{_marj_pct:.1f}", delta=f"ROI: %{_roi_pct:.0f}", delta_color="off")
                k3.metric("Toplam Kesinti", f"{_top_kesinti:.2f} TL", delta=f"Kom: {_kom_tl:.0f} | KDV: {_od_kdv:.0f} TL", delta_color="off")
                k4.metric("Ba\u015faba\u015f Fiyat\u0131", f"{_basabas:.2f} TL", delta="Zarar etmeme s\u0131n\u0131r\u0131", delta_color="off")

                if _net_kar < 0:
                    st.error(f"\U0001f6a8 Dikkat: {_sim_price:.2f} TL fiyatta \u00fcr\u00fcn ba\u015f\u0131 {abs(_net_kar):.2f} TL zarar ediyorsun! En az {_basabas:.2f} TL olmal\u0131.")

            fig_sim = px.bar(
                _sim_df,
                x="G\u00fcncel Fiyat (TL)",
                y="K\u0131sa Ad",
                color="Grup",
                orientation="h",
                text=_sim_df["G\u00fcncel Fiyat (TL)"].apply(lambda v: f"{v:.0f} TL"),
                color_discrete_map={"Sim\u00fclasyon (Sen)": "#00E5FF", "Rakip": "#334155"},
            )
            fig_sim.add_vline(x=_rakip_ort, line_dash="dash", line_color="#FFB300", annotation_text=f"Rakip Ort: {_rakip_ort:.0f} TL", annotation_position="top right")
            fig_sim.update_traces(textangle=0, textposition="outside", cliponaxis=False)
            fig_sim.update_layout(height=320, margin=dict(t=25, b=10, l=10, r=65), yaxis=dict(categoryorder="total ascending", automargin=True), xaxis_title="Fiyat (TL)", yaxis_title="")
            st.plotly_chart(fig_sim, width="stretch", theme=None)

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
            st.plotly_chart(fig_map, width="stretch", theme=None)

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
                    _palette = [
                        ("#00E5FF", "rgba(0, 229, 255, 0.12)"),
                        ("#FFB300", "rgba(255, 179, 0, 0.12)"),
                        ("#00E676", "rgba(0, 230, 118, 0.12)"),
                        ("#E040FB", "rgba(224, 64, 251, 0.12)"),
                    ]
                    _line_c, _fill_c = _palette[len(fig_radar.data) % len(_palette)]
                    fig_radar.add_trace(
                        go.Scatterpolar(
                            r=vals + [vals[0]],
                            theta=eksenler + [eksenler[0]],
                            fill="toself",
                            fillcolor=_fill_c,
                            line=dict(color=_line_c, width=2.5),
                            marker=dict(size=6, color=_line_c),
                            name=short_label(row["Ürün Adı"], 22),
                        )
                    )
                fig_radar.update_layout(
                    polar=dict(bgcolor="rgba(0,0,0,0)", radialaxis=dict(gridcolor="rgba(255,255,255,0.15)", tickfont=dict(color="#CCCCCC"), visible=True, range=[0, 100])),
                    height=400,
                    margin=dict(t=30, b=30, l=30, r=30),
                )
                st.plotly_chart(fig_radar, width="stretch", theme=None)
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
                    color_continuous_scale=[[0.0, "#161B22"], [0.35, "#991B1B"], [1.0, "#FF5252"]],
                    aspect="auto",
                    labels=dict(x="Şikayet Kategorisi", y="Ürün", color="Adet"),
                )
                fig_heat.update_layout(height=400, margin=dict(t=30, b=30, l=20, r=20), coloraxis_colorbar=dict(dtick=1))
                st.plotly_chart(fig_heat, width="stretch", theme=None)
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
                st.plotly_chart(fig_box, width="stretch", theme=None)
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
                st.plotly_chart(fig_violin, width="stretch", theme=None)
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
                st.plotly_chart(fig_lo, width="stretch", theme=None)
            else:
                st.info("Log-Odds analizi için iki üründe de yeterli tekrarlanan kelime bulunamadı.")


        st.divider()
        # === TERMINATOR_V3_ANALYTICS ===
        import plotly.express as _px_v3
        from analytics import extract_ngrams, build_campaign_heatmap, build_sentiment_trend

        st.subheader("\U0001f3af Pazar Konumland\u0131rma Matrisi (Fiyat vs. Puan D\u00f6rtgeni)")
        st.caption("Medyan fiyat ve medyan puan \u00e7izgilerine g\u00f6re t\u00fcm \u00fcr\u00fcnlerin pazardaki stratejik konumu.")
        _mat_df = summary_df.dropna(subset=["G\u00fcncel Fiyat (TL)", "Ort. Puan"]).copy()
        if len(_mat_df) >= 2:
            _med_p = float(_mat_df["G\u00fcncel Fiyat (TL)"].median())
            _med_r = float(_mat_df["Ort. Puan"].median())
            _mat_df["_boyut"] = _mat_df["Yorum"].fillna(0).astype(float) + 8.0

            def _quad_label(row):
                if row["G\u00fcncel Fiyat (TL)"] <= _med_p and row["Ort. Puan"] >= _med_r:
                    return "\U0001f31f Y\u0131ld\u0131zlar (Uygun + Y\u00fcksek Puan)"
                if row["G\u00fcncel Fiyat (TL)"] > _med_p and row["Ort. Puan"] >= _med_r:
                    return "\U0001f451 Premium Liderler"
                if row["G\u00fcncel Fiyat (TL)"] > _med_p and row["Ort. Puan"] < _med_r:
                    return "\U0001f3af F\u0131rsat Hedefleri (Pahal\u0131 + Zay\u0131f)"
                return "\u26a0\ufe0f Riskli B\u00f6lge (Ucuz + D\u00fc\u015f\u00fck Puan)"

            _mat_df["Stratejik B\u00f6lge"] = _mat_df.apply(_quad_label, axis=1)
            _fig_mat = _px_v3.scatter(
                _mat_df,
                x="G\u00fcncel Fiyat (TL)",
                y="Ort. Puan",
                size="_boyut",
                color="T\u00fcr",
                hover_name="\u00dcr\u00fcn Ad\u0131",
                hover_data=["Platform", "Yorum", "\u015eikayet (%)", "Stratejik B\u00f6lge"],
                size_max=34,
                height=420,
            )
            _fig_mat.add_vline(x=_med_p, line_dash="dash", line_color="#94a3b8", annotation_text=f"Medyan: {_med_p:.0f} TL")
            _fig_mat.add_hline(y=_med_r, line_dash="dash", line_color="#94a3b8", annotation_text=f"Medyan: {_med_r:.2f}\u2b50")
            _fig_mat.update_layout(margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(_fig_mat, use_container_width=True)

            _q_counts = _mat_df["Stratejik B\u00f6lge"].value_counts()
            _qc1, _qc2, _qc3, _qc4 = st.columns(4)
            _qc1.metric("\U0001f31f Y\u0131ld\u0131zlar", int(_q_counts.get("\U0001f31f Y\u0131ld\u0131zlar (Uygun + Y\u00fcksek Puan)", 0)))
            _qc2.metric("\U0001f451 Premium Liderler", int(_q_counts.get("\U0001f451 Premium Liderler", 0)))
            _qc3.metric("\U0001f3af F\u0131rsat Hedefleri", int(_q_counts.get("\U0001f3af F\u0131rsat Hedefleri (Pahal\u0131 + Zay\u0131f)", 0)))
            _qc4.metric("\u26a0\ufe0f Riskli B\u00f6lge", int(_q_counts.get("\u26a0\ufe0f Riskli B\u00f6lge (Ucuz + D\u00fc\u015f\u00fck Puan)", 0)))
        else:
            st.info("Pazar konumland\u0131rma matrisi i\u00e7in en az 2 \u00fcr\u00fcn\u00fcn hem fiyat hem puan verisi olmal\u0131d\u0131r.")

        st.divider()
        st.subheader("\U0001f50d \u015eikayet K\u00f6k Neden Madencili\u011fi (Bigram / Trigram)")
        if not reviews_df.empty:
            _ng_c1, _ng_c2 = st.columns([2, 1])
            with _ng_c1:
                _ng_scope = st.selectbox(
                    "Analiz Kapsam\u0131",
                    ["T\u00fcm \u00dcr\u00fcnler (Pazar Geneli)"] + products_df["product_name"].tolist(),
                    key="v3_ngram_scope",
                )
            with _ng_c2:
                _ng_n = st.radio("Kelime Kal\u0131b\u0131", [2, 3], horizontal=True, format_func=lambda x: f"{x}'li Kal\u0131p", key="v3_ngram_n")

            _neg_pool = reviews_df[reviews_df["rating"] <= 3].copy()
            if _ng_scope != "T\u00fcm \u00dcr\u00fcnler (Pazar Geneli)":
                _sel_pid = int(products_df[products_df["product_name"] == _ng_scope]["product_id"].iloc[0])
                _neg_pool = _neg_pool[_neg_pool["product_id"] == _sel_pid]

            _neg_texts = _neg_pool["review_text"].dropna().astype(str).tolist()
            if len(_neg_texts) >= 2:
                _ng_df = extract_ngrams(_neg_texts, n=_ng_n, top_k=12)
                if not _ng_df.empty:
                    _col_x = _ng_df.columns[1]
                    _col_y = _ng_df.columns[0]
                    _fig_ng = _px_v3.bar(
                        _ng_df.sort_values(_col_x, ascending=True),
                        x=_col_x,
                        y=_col_y,
                        orientation="h",
                        color=_col_x,
                        color_continuous_scale="Reds",
                        height=380,
                    )
                    _fig_ng.update_layout(showlegend=False, coloraxis_showscale=False, margin=dict(l=10, r=10, t=20, b=10))
                    st.plotly_chart(_fig_ng, use_container_width=True)
                else:
                    st.info("Tekrarlayan belirgin bir \u015fikayet kal\u0131b\u0131 bulunamad\u0131.")
            else:
                st.info("K\u00f6k neden madencili\u011fi i\u00e7in bu kapsamda en az 2 olumsuz yorum (1-3\u2b50) gerekir.")
        else:
            st.info("Hen\u00fcz yorum verisi yok.")

        st.divider()
        st.subheader("\U0001f4c5 Kampanya Is\u0131 Haritas\u0131 & Duygu Trendi")
        _tr_c1, _tr_c2 = st.columns(2)
        with _tr_c1:
            st.markdown("**Haftan\u0131n G\u00fcnlerine G\u00f6re Fiyat Sapmas\u0131 (%)**")
            st.caption("Negatif (ye\u015fil) h\u00fccreler rakiplerin ortalama alt\u0131nda indirim yapt\u0131\u011f\u0131 g\u00fcnleri g\u00f6sterir.")
            _hm_df = build_campaign_heatmap(all_prices_df, products_df)
            if not _hm_df.empty and _hm_df.shape[1] >= 1:
                _fig_hm = _px_v3.imshow(
                    _hm_df,
                    text_auto=True,
                    color_continuous_scale="RdYlGn_r",
                    color_continuous_midpoint=0,
                    aspect="auto",
                    height=340,
                )
                _fig_hm.update_layout(margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(_fig_hm, use_container_width=True)
            else:
                st.info("Kampanya \u0131s\u0131 haritas\u0131 i\u00e7in farkl\u0131 g\u00fcnlerde fiyat taramas\u0131 birikmelidir.")

        with _tr_c2:
            st.markdown("**Zaman \u0130\u00e7inde \u015eikayet Oran\u0131 Trendi (%)**")
            st.caption("Tarama tarihlerine g\u00f6re 1-3\u2b50 olumsuz yorum oran\u0131ndaki de\u011fi\u015fim.")
            _st_df = build_sentiment_trend(reviews_df)
            if not _st_df.empty:
                _fig_st = _px_v3.line(
                    _st_df,
                    x="tarih",
                    y="sikayet_orani",
                    markers=True,
                    hover_data=["toplam_yorum", "ort_puan"],
                    height=340,
                )
                _fig_st.update_traces(line_color="#ef4444", line_width=2.5)
                _fig_st.update_layout(yaxis_title="\u015eikayet (%)", xaxis_title="Tarih", margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(_fig_st, use_container_width=True)
            else:
                st.info("Duygu trendi i\u00e7in yorum verisi gerekir.")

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
        s4.metric("Volatilite (CV%)", f"%{anomali['cv_pct']:.1f}" if anomali["count"] >= 2 else "-", help="Fiyat\u0131n ge\u00e7mi\u015fe g\u00f6re ne kadar s\u0131k dalgaland\u0131\u011f\u0131n\u0131 g\u00f6sterir. D\u00fc\u015f\u00fck oran daha stabil fiyat demektir.")
        s5.metric("Z-Skoru", f"{anomali['z_score']:+.2f}" if anomali["count"] >= 3 else "-", delta=f"Ort: {anomali['mean']:.2f} TL" if anomali["mean"] else None, delta_color="off", help="G\u00fcncel fiyat\u0131n ge\u00e7mi\u015f ortalamadan ka\u00e7 standart sapma uzakla\u015ft\u0131\u011f\u0131n\u0131 g\u00f6sterir (\u00b12 d\u0131\u015f\u0131 anomali say\u0131l\u0131r).")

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
                st.plotly_chart(fig_bb, width="stretch", theme=None)
            else:
                st.info("Bu ürün için henüz fiyat verisi yok.")

        with col_right:
            st.subheader("🔍 Şikayet Kategorileri (1-3 ⭐)")
            if not neg_reviews.empty:
                kat_df = neg_reviews["complaint_category"].value_counts().reset_index()
                kat_df.columns = ["Kategori", "Adet"]
                fig_kat = px.bar(kat_df, x="Kategori", y="Adet", color="Kategori", text="Adet")
                fig_kat.update_traces(textposition="outside", cliponaxis=False)
                fig_kat.update_layout(showlegend=False, height=360, margin=dict(t=30, b=20, l=20, r=20), yaxis=dict(dtick=1))
                st.plotly_chart(fig_kat, width="stretch", theme=None)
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
                fig_ng.update_traces(textangle=0, textposition="outside", marker_color="#00E5FF", cliponaxis=False)
                fig_ng.update_layout(height=340, margin=dict(t=10, b=10, l=10, r=30), xaxis=dict(dtick=1))
                st.plotly_chart(fig_ng, width="stretch", theme=None)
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
                    st.plotly_chart(fig_qng, width="stretch", theme=None)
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


        st.divider()
        # === AI_OPS_ASISTAN: YORUM CEVAPLAYICI & SEO ===
        st.subheader("\U0001f916 \u0130\u015f Yapan AI Asistan\u0131 (Cevaplay\u0131c\u0131 & SEO)")
        ai_t1, ai_t2 = st.tabs(["\U0001f4ac Yorum & Soru Cevaplay\u0131c\u0131", "\U0001f680 \u0130lan & SEO \u0130yile\u015ftirme"])

        with ai_t1:
            _reply_src = st.radio(
                "Cevaplanacak Kaynak",
                ["Olumsuz Yorumlar (1-3 \u2b50)", "M\u00fc\u015fteri Sorular\u0131 (S&C)"],
                horizontal=True,
                key=f"ai_rsrc_{secilen_id}",
            )
            _items = []
            if _reply_src.startswith("Olumsuz"):
                if not neg_reviews.empty:
                    for _idx, _r in neg_reviews.head(25).iterrows():
                        _txt = str(_r.get("review_text", "")).strip()
                        if _txt:
                            _lbl = f"[{int(_r['rating'])}\u2b50 | {_r.get('complaint_category', 'Genel')}] {short_label(_txt, 85)}"
                            _items.append((_lbl, _txt, f"Olumsuz M\u00fc\u015fteri Yorumu ({int(_r['rating'])}/5 y\u0131ld\u0131z)"))
            else:
                if not prod_questions.empty and "question_text" in prod_questions.columns:
                    for _idx, _q in prod_questions.head(25).iterrows():
                        _txt = str(_q.get("question_text", "")).strip()
                        if _txt:
                            _items.append((short_label(_txt, 95), _txt, "M\u00fc\u015fteri Sorusu"))

            if not _items:
                st.info("Bu kategoride cevaplanacak kay\u0131t bulunamad\u0131.")
            else:
                rc1, rc2 = st.columns([3, 1])
                with rc1:
                    _sel_lbl = st.selectbox("Metin Se\u00e7:", [x[0] for x in _items], key=f"ai_rsel_{secilen_id}")
                with rc2:
                    _ton = st.selectbox(
                        "Marka Tonu",
                        ["Kurumsal & Profesyonel", "Samimi & S\u0131cak", "Telafi & \u00c7\u00f6z\u00fcm Odakl\u0131"],
                        key=f"ai_rton_{secilen_id}",
                    )
                _sel_item = next(x for x in _items if x[0] == _sel_lbl)
                st.caption(f"Se\u00e7ilen Metin: {_sel_item[1]}")

                if st.button("\u2728 Haz\u0131r Cevap Tasla\u011f\u0131 \u00dcret", key=f"btn_ai_reply_{secilen_id}"):
                    if not gemini_api_key:
                        st.warning("Sol men\u00fcdeki Sistem & AI Ayarlar\u0131 b\u00f6l\u00fcm\u00fcnden Gemini API anahtar\u0131n\u0131 girmelisin.")
                    else:
                        _r_prompt = (
                            f"Sen deneyimli bir e-ticaret m\u00fc\u015fteri ili\u015fkileri uzman\u0131s\u0131n. "
                            f"\u00dcr\u00fcn: {secilen_ad}. Kaynak t\u00fcr\u00fc: {_sel_item[2]}. "
                            f"\u0130stenen marka tonu: {_ton}.\n"
                            f"M\u00fc\u015fteri mesaj\u0131: \"{_sel_item[1]}\"\n\n"
                            "G\u00f6rev: Trendyol/Hepsiburada sat\u0131c\u0131 panelinden do\u011frudan kopyalan\u0131p yap\u0131\u015ft\u0131r\u0131labilecek, "
                            "k\u0131sa (en fazla 3-4 c\u00fcmle), empatik, markaya g\u00fcven veren ve di\u011fer potansiyel al\u0131c\u0131lar\u0131 da ikna eden "
                            "tek bir T\u00fcrk\u00e7e cevap yaz. Sadece cevab\u0131 ver, ba\u015f\u0131na veya sonuna a\u00e7\u0131klama ekleme."
                        )
                        with st.spinner("AI cevap tasla\u011f\u0131 haz\u0131rlan\u0131yor..."):
                            try:
                                st.session_state[f"ai_reply_out_{secilen_id}"] = generate_ai_report(gemini_api_key, _r_prompt)
                            except Exception as _e:
                                st.error(f"AI Hatas\u0131: {_e}")

                if f"ai_reply_out_{secilen_id}" in st.session_state:
                    st.text_area(
                        "Kopyalanabilir Cevap Tasla\u011f\u0131 (D\u00fczenleyip kullanabilirsin)",
                        value=st.session_state[f"ai_reply_out_{secilen_id}"],
                        height=130,
                        key=f"ai_reply_box_{secilen_id}",
                    )

        with ai_t2:
            st.caption("M\u00fc\u015fteri \u015fikayetlerini ve sorular\u0131n\u0131 analiz ederek sat\u0131\u015f d\u00f6n\u00fc\u015f\u00fcm\u00fcn\u00fc art\u0131racak ba\u015fl\u0131k, a\u00e7\u0131klama ve operasyon \u00f6nerileri \u00fcretir.")
            if prod_reviews.empty and prod_questions.empty:
                st.info("SEO ve ilan analizi i\u00e7in \u00f6nce bu \u00fcr\u00fcn\u00fcn yorum veya sorular\u0131 \u00e7ekilmelidir.")
            else:
                if st.button("\U0001f680 \u0130lan Ba\u015fl\u0131\u011f\u0131, SEO & Paketleme \u00d6nerisi \u00dcret", key=f"btn_ai_seo_{secilen_id}"):
                    if not gemini_api_key:
                        st.warning("Sol men\u00fcdeki Sistem & AI Ayarlar\u0131 b\u00f6l\u00fcm\u00fcnden Gemini API anahtar\u0131n\u0131 girmelisin.")
                    else:
                        _neg_list = neg_reviews["review_text"].dropna().astype(str).head(15).tolist() if not neg_reviews.empty else []
                        _pos_list = prod_reviews[prod_reviews["rating"] >= 4]["review_text"].dropna().astype(str).head(10).tolist() if not prod_reviews.empty else []
                        _q_list = prod_questions["question_text"].dropna().astype(str).head(15).tolist() if (not prod_questions.empty and "question_text" in prod_questions.columns) else []
                        _seo_prompt = (
                            f"Sen Trendyol ve Hepsiburada SEO & d\u00f6n\u00fc\u015f\u00fcm optimizasyonu uzman\u0131s\u0131n. \u00dcr\u00fcn: {secilen_ad}.\n\n"
                            f"Olumsuz Yorumlar:\n" + ("\n- ".join(_neg_list) if _neg_list else "Yok") + "\n\n"
                            f"Olumlu Yorumlar (\u00d6ne \u00c7\u0131kan G\u00fc\u00e7l\u00fc Y\u00f6nler):\n" + ("\n- ".join(_pos_list) if _pos_list else "Yok") + "\n\n"
                            f"M\u00fc\u015fteri Sorular\u0131:\n" + ("\n- ".join(_q_list) if _q_list else "Yok") + "\n\n"
                            "\u015eu 3 ba\u015fl\u0131kta somut, maddeli ve uygulanabilir \u00f6neriler ver:\n"
                            "1. **Y\u00fcksek D\u00f6n\u00fc\u015f\u00fcml\u00fc 3 \u0130lan Ba\u015fl\u0131\u011f\u0131 Alternatifi** (arama hacmi y\u00fcksek anahtar kelimelerle)\n"
                            "2. **\u00dcr\u00fcn A\u00e7\u0131klamas\u0131na Mutlaka Eklenmesi Gereken 5 Madde** (m\u00fc\u015fteri teredd\u00fctlerini ve sorular\u0131n\u0131 gideren)\n"
                            "3. **\u015eikayetleri Azaltacak Operasyon & Paketleme Aksiyonlar\u0131**"
                        )
                        with st.spinner("AI ilan ve SEO stratejisi haz\u0131rlan\u0131yor..."):
                            try:
                                st.session_state[f"ai_seo_out_{secilen_id}"] = generate_ai_report(gemini_api_key, _seo_prompt)
                            except Exception as _e:
                                st.error(f"AI Hatas\u0131: {_e}")

                if f"ai_seo_out_{secilen_id}" in st.session_state:
                    with st.container(border=True):
                        st.markdown(st.session_state[f"ai_seo_out_{secilen_id}"])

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
                st.plotly_chart(fig_comp, width="stretch", theme=None)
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

                _brand_name = st.text_input(
                    "\U0001f3e2 Rapor Marka / Firma Ad\u0131 (White-Label - Opsiyonel)",
                    placeholder="\u00d6rn: ABC Kozmetik veya XYZ Dijital Ajans (Bo\u015f b\u0131rak\u0131rsan varsay\u0131lan ba\u015fl\u0131k kullan\u0131l\u0131r)",
                    key="pdf_brand_name",
                )
                _meta_pdf = {**meta, "firma_adi": _brand_name}
                pdf_bytes = create_pdf_report(_meta_pdf, rapor_metni, s_rev_a, s_rev_b)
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
            plat_list = ["Trendyol", "Hepsiburada", "Amazon TR", "N11"]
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

        st.divider()
        # === NOBETCI_ALARM_MERKEZI ===
        from alerts import load_alert_config, save_alert_config, load_alert_history
        st.subheader("\U0001f514 7/24 N\u00f6bet\u00e7i & Ak\u0131ll\u0131 Alarm Merkezi")
        st.caption("Arka planda \u00e7al\u0131\u015fan n\u00f6bet\u00e7i botunun Telegram'a hangi durumlarda alarm g\u00f6nderece\u011fini buradan y\u00f6net.")

        _acfg = load_alert_config()
        with st.form("alarm_config_form"):
            ac1, ac2, ac3 = st.columns(3)
            with ac1:
                _drop_pct = st.number_input("Fiyat D\u00fc\u015f\u00fc\u015f Alarm E\u015fi\u011fi (%)", min_value=1.0, max_value=80.0, value=float(_acfg["price_drop_pct"]), step=1.0)
            with ac2:
                _rise_pct = st.number_input("Fiyat Art\u0131\u015f Alarm E\u015fi\u011fi (%)", min_value=1.0, max_value=100.0, value=float(_acfg["price_rise_pct"]), step=1.0)
            with ac3:
                _crisis_n = st.number_input("Kriz Alarm\u0131 (Yeni 1-2\u2b50 Yorum)", min_value=1, max_value=20, value=int(_acfg["crisis_min_neg"]), step=1)

            ck1, ck2, ck3, ck4 = st.columns(4)
            with ck1:
                _n_stock = st.checkbox("Stok T\u00fckendi / Girdi", value=bool(_acfg["notify_stock"]))
            with ck2:
                _n_price = st.checkbox("Y\u00fczdesel Fiyat Sava\u015f\u0131", value=bool(_acfg["notify_price"]))
            with ck3:
                _n_z = st.checkbox("Z-Skoru Anomalisi", value=bool(_acfg["notify_zscore"]))
            with ck4:
                _n_crisis = st.checkbox("Olumsuz Yorum Krizi", value=bool(_acfg["notify_crisis"]))

            if st.form_submit_button("\U0001f4be Alarm Kurallar\u0131n\u0131 Kaydet", type="primary"):
                save_alert_config({
                    "price_drop_pct": _drop_pct,
                    "price_rise_pct": _rise_pct,
                    "crisis_min_neg": int(_crisis_n),
                    "notify_stock": _n_stock,
                    "notify_price": _n_price,
                    "notify_zscore": _n_z,
                    "notify_crisis": _n_crisis,
                })
                st.success("Alarm kurallar\u0131 kaydedildi! N\u00f6bet\u00e7i bir sonraki taramada bu e\u015fikleri kullanacak.")

        tb1, tb2 = st.columns([1, 2])
        with tb1:
            if st.button("\U0001f4e8 Telegram Test Alarm\u0131 G\u00f6nder", use_container_width=True, key="btn_test_tg"):
                ok_tg = send_telegram_message("\U0001f916 RakipIQ 7/24 N\u00f6bet\u00e7i testi ba\u015far\u0131l\u0131! Ak\u0131ll\u0131 alarm ba\u011flant\u0131n aktif.")
                if ok_tg:
                    st.success("Test mesaj\u0131 Telegram'a ula\u015ft\u0131!")
                else:
                    st.error("Telegram g\u00f6nderilemedi. .env dosyas\u0131ndaki token/chat_id ayarlar\u0131n\u0131 kontrol et.")

        _ahist = load_alert_history()
        with st.expander(f"\U0001f4cb Son Tetiklenen Alarmlar ({len(_ahist)} kay\u0131t)", expanded=bool(_ahist)):
            if _ahist:
                st.dataframe(pd.DataFrame(_ahist), width="stretch", hide_index=True)
            else:
                st.info("Hen\u00fcz tetiklenen alarm kayd\u0131 yok. N\u00f6bet\u00e7i \u00e7al\u0131\u015ft\u0131k\u00e7a kritik olaylar burada listelenir.")

        with st.expander("\U0001f5a5\ufe0f Canl\u0131 N\u00f6bet\u00e7i G\u00fcnl\u00fc\u011f\u00fc (tarama.log)", expanded=False):
            if os.path.exists("tarama.log"):
                with open("tarama.log", "r", encoding="utf-8", errors="ignore") as _lf:
                    _log_lines = _lf.readlines()[-35:]
                st.code("".join(_log_lines) or "Log bo\u015f.", language="text")
            else:
                st.info("tarama.log hen\u00fcz olu\u015fturulmam\u0131\u015f.")
