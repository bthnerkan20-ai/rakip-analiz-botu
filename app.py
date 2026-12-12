import base64
import gzip
import hashlib
import hmac
import io
import json
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
try:
    import pyodbc
except ImportError:
    pyodbc = None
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
    estimate_monthly_sales,
)
from main import (
    CONN_STR,
    SQLITE_DB_PATH,
    adapt_sql_for_sqlite,
    ensure_tables,
    get_active_db_backend,
    get_db_connection,
    is_sqlite_conn,
    run_tracker,
)
from scraper import detect_platform, fetch_product_meta
from notifier import send_telegram_document, send_telegram_message

load_dotenv()

st.set_page_config(page_title="MarjMetrik | Pazaryeri Rekabet ve K\u00e2r Marj\u0131 \u0130stihbarat\u0131", page_icon="📊", layout="wide")

# === MODERN SAAS TEMA & PLOTLY PALETI (UI v6 - DERIN GECE & ZUMRUT) ===
import plotly.io as pio
pio.templates["saas_dark"] = go.layout.Template(
    layout=go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Plus Jakarta Sans, Inter, -apple-system, sans-serif", color="#E5E7EB", size=12),
        colorway=["#10B981", "#38BDF8", "#F59E0B", "#F43F5E", "#A78BFA", "#94A3B8"],
        xaxis=dict(
            gridcolor="rgba(255,255,255,0.045)",
            zerolinecolor="rgba(255,255,255,0.12)",
            tickfont=dict(color="#717D7A"),
        ),
        yaxis=dict(
            gridcolor="rgba(255,255,255,0.045)",
            zerolinecolor="rgba(255,255,255,0.12)",
            tickfont=dict(color="#717D7A"),
        ),
        hoverlabel=dict(
            bgcolor="#0B1110",
            bordercolor="rgba(16,185,129,0.40)",
            font=dict(color="#F9FAFB", family="Plus Jakarta Sans, sans-serif"),
        ),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color="#9CA8A4")),
    )
)
pio.templates.default = "saas_dark"

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    :root {
        --bg-void: #060A09;
        --bg-card: #0B1110;
        --bg-card-hover: #101917;
        --border-hair: rgba(255, 255, 255, 0.075);
        --border-strong: rgba(255, 255, 255, 0.16);
        --emerald: #10B981;
        --emerald-hover: #059669;
        --emerald-soft: rgba(16, 185, 129, 0.12);
        --emerald-border: rgba(16, 185, 129, 0.35);
        --teal: #14B8A6;
        --rose: #F43F5E;
        --text-primary: #F9FAFB;
        --text-secondary: #8E9C97;
        --text-muted: #5C6B66;
    }

    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
        -webkit-font-smoothing: antialiased;
    }

    /* Izgarasiz, temiz Derin Gece & Zumrut zemin */
    .stApp {
        background-color: var(--bg-void);
        background-image:
            radial-gradient(ellipse 65% 38% at 50% -10%, rgba(16, 185, 129, 0.11), transparent 72%),
            radial-gradient(ellipse 40% 30% at 92% 6%, rgba(20, 184, 166, 0.06), transparent 70%);
        background-attachment: fixed;
    }

    /* Sidebar - sakin, mat koyu yuzey */
    section[data-testid="stSidebar"] {
        background-color: #080D0C !important;
        border-right: 1px solid var(--border-hair) !important;
    }
    section[data-testid="stSidebar"] .block-container {
        padding-top: 1.25rem !important;
    }

    .block-container {
        padding-top: 2.85rem !important;
        padding-bottom: 3rem !important;
        max-width: 1400px;
    }

    /* Ust Kurumsal Navbar (MarjMetrik Ozgun Kimlik) */
    .pro-navbar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 14px;
        padding: 13px 20px;
        margin-bottom: 22px;
        background: rgba(11, 17, 16, 0.85);
        backdrop-filter: blur(14px);
        border: 1px solid var(--border-hair);
        border-top: 1px solid rgba(255, 255, 255, 0.11);
        border-radius: 12px;
    }
    .pro-page-title {
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 1.06rem;
        font-weight: 700;
        letter-spacing: -0.02em;
        color: var(--text-primary);
    }
    .pro-logo {
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 1.18rem;
        font-weight: 800;
        letter-spacing: -0.03em;
        color: #FFFFFF;
    }
    .pro-logo-mark {
        width: 10px;
        height: 10px;
        border-radius: 3px;
        transform: rotate(45deg);
        background: var(--emerald);
        box-shadow: 0 0 12px rgba(16, 185, 129, 0.65);
    }
    .pro-logo span { color: var(--emerald); }
    .pro-nav-center {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 5px 12px;
        background: rgba(255, 255, 255, 0.025);
        border: 1px solid var(--border-hair);
        border-radius: 999px;
        font-size: 0.77rem;
        font-weight: 500;
        color: var(--text-secondary);
    }
    .pro-nav-center b { color: #E5E7EB; font-weight: 600; }
    .pro-nav-right {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
    }
    .pro-chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 5px 11px;
        border-radius: 8px;
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid var(--border-hair);
        color: #D1D5DB;
        font-size: 0.75rem;
        font-weight: 500;
        font-family: 'JetBrains Mono', monospace;
    }
    .pro-chip-live {
        background: var(--emerald-soft);
        border-color: var(--emerald-border);
        color: #34D399;
    }
    .pro-chip-accent {
        background: rgba(16, 185, 129, 0.16);
        border-color: var(--emerald-border);
        color: #ECFDF5;
        font-family: 'Plus Jakarta Sans', sans-serif;
        font-weight: 600;
    }

    /* Sidebar marka */
    .sidebar-brand {
        font-size: 1.22rem;
        font-weight: 800;
        color: #FFFFFF;
        letter-spacing: -0.03em;
        padding: 2px 0 12px 0;
    }
    .sidebar-brand span { color: var(--emerald); }

    /* Basliklar */
    h1, h2, h3 {
        color: var(--text-primary) !important;
        letter-spacing: -0.025em !important;
        font-weight: 700 !important;
    }

    /* KPI Kartlari */
    div[data-testid="stMetric"] {
        background: var(--bg-card);
        border: 1px solid var(--border-hair);
        border-top: 1px solid rgba(255, 255, 255, 0.09);
        border-radius: 12px;
        padding: 16px 18px;
        box-shadow: none;
        transition: border-color 0.16s ease, background-color 0.16s ease;
    }
    div[data-testid="stMetric"]:hover {
        background: var(--bg-card-hover);
        border-color: var(--emerald-border);
    }
    div[data-testid="stMetricLabel"] {
        color: var(--text-secondary) !important;
        font-size: 0.74rem !important;
        font-weight: 600 !important;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    div[data-testid="stMetricValue"] {
        color: var(--text-primary) !important;
        font-family: 'JetBrains Mono', monospace !important;
        font-size: 1.38rem !important;
        font-weight: 700 !important;
        font-variant-numeric: tabular-nums !important;
    }

    /* Yonetici Ozeti Kartlari */
    .exec-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 12px;
        margin: 6px 0 22px 0;
    }
    @media (max-width: 900px) {
        .exec-grid { grid-template-columns: 1fr; }
    }
    .exec-card {
        background: var(--bg-card);
        border: 1px solid var(--border-hair);
        border-top: 1px solid rgba(255, 255, 255, 0.09);
        border-radius: 12px;
        padding: 18px 20px;
        transition: border-color 0.16s ease, background-color 0.16s ease;
    }
    .exec-card:hover {
        background: var(--bg-card-hover);
        border-color: var(--border-strong);
    }
    .exec-card.opp { border-left: 2px solid var(--emerald); }
    .exec-card.risk { border-left: 2px solid var(--rose); }
    .exec-card.pos { border-left: 2px solid var(--teal); }
    .exec-card.opp .exec-tag { color: #34D399; }
    .exec-card.risk .exec-tag { color: #FB7185; }
    .exec-card.pos .exec-tag { color: #2DD4BF; }
    .exec-tag {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.69rem;
        font-weight: 600;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        margin-bottom: 8px;
    }
    .exec-title {
        font-size: 0.98rem;
        font-weight: 700;
        color: var(--text-primary);
        margin-bottom: 5px;
        letter-spacing: -0.015em;
    }
    .exec-desc {
        font-size: 0.83rem;
        color: var(--text-secondary);
        line-height: 1.5;
    }

    /* Sekme Cubugu */
    div[data-baseweb="tab-list"] {
        background: var(--bg-card) !important;
        border: 1px solid var(--border-hair) !important;
        border-radius: 10px !important;
        padding: 4px !important;
        gap: 4px !important;
        margin-bottom: 16px !important;
        flex-wrap: wrap !important;
    }
    div[data-baseweb="tab-highlight"] {
        display: none !important;
    }
    button[data-baseweb="tab"] {
        background-color: transparent !important;
        border-radius: 7px !important;
        padding: 8px 15px !important;
        font-weight: 500 !important;
        font-size: 0.84rem !important;
        color: var(--text-secondary) !important;
        border: 1px solid transparent !important;
        transition: all 0.15s ease !important;
    }
    button[data-baseweb="tab"]:hover {
        color: #FFFFFF !important;
    }

    /* Auth Gate Giris Karti (Derin Gece & Zumrut) */
    .auth-hero {
        text-align: center;
        padding: 10px 4px 18px 4px;
    }
    .auth-brand {
        font-size: 1.85rem;
        font-weight: 800;
        letter-spacing: -0.035em;
        color: #FFFFFF;
        margin-bottom: 6px;
    }
    .auth-brand span { color: var(--emerald); }
    .auth-sub {
        font-size: 0.86rem;
        color: var(--text-secondary);
        line-height: 1.45;
    }
    .auth-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 4px 11px;
        border-radius: 999px;
        background: var(--emerald-soft);
        border: 1px solid var(--emerald-border);
        color: #34D399;
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        font-weight: 600;
        margin-bottom: 12px;
    }
    div[data-testid="stDataFrame"],
    div[data-testid="stDataEditor"] {
        border-radius: 10px;
        overflow: hidden;
    }

    /* Multiselect etiketlerinin ("ol x") tasip kesilmesini onle */
    div[data-testid="stMultiSelect"] div[data-baseweb="select"] > div {
        flex-wrap: wrap !important;
        gap: 4px !important;
        min-height: 42px !important;
        height: auto !important;
    }
    div[data-testid="stMultiSelect"] span[data-baseweb="tag"] {
        max-width: none !important;
        flex-shrink: 0 !important;
        white-space: nowrap !important;
        overflow: visible !important;
    }
    div[data-testid="stMultiSelect"] span[data-baseweb="tag"] span {
        max-width: none !important;
        overflow: visible !important;
        text-overflow: clip !important;
    }
        background: rgba(255, 255, 255, 0.04) !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        background: var(--emerald-soft) !important;
        border: 1px solid var(--emerald-border) !important;
        color: #ECFDF5 !important;
        font-weight: 600 !important;
    }

    /* Butonlar - Tok Zumrut & Mat Arduvaz */
    .stButton > button, .stDownloadButton > button {
        border-radius: 8px !important;
        font-weight: 500 !important;
        font-size: 0.84rem !important;
        border: 1px solid var(--border-hair) !important;
        background: var(--bg-card) !important;
        color: #E5E7EB !important;
        transition: all 0.15s ease !important;
    }
    .stButton > button:hover, .stDownloadButton > button:hover {
        border-color: var(--border-strong) !important;
        background: var(--bg-card-hover) !important;
        color: #FFFFFF !important;
    }
    .stButton > button[kind="primary"], button[data-testid="baseButton-primary"] {
        background: var(--emerald) !important;
        border: 1px solid var(--emerald) !important;
        color: #04130D !important;
        font-weight: 700 !important;
    }
    .stButton > button[kind="primary"]:hover, button[data-testid="baseButton-primary"]:hover {
        background: var(--emerald-hover) !important;
        border-color: var(--emerald-hover) !important;
        color: #FFFFFF !important;
    }

    /* Expander, Form ve Tablolar */
    div[data-testid="stExpander"] {
        background: var(--bg-card) !important;
        border: 1px solid var(--border-hair) !important;
        border-radius: 10px !important;
    }
    div[data-testid="stForm"] {
        background: var(--bg-card) !important;
        border: 1px solid var(--border-hair) !important;
        border-radius: 10px !important;
        padding: 14px !important;
    }
    div[data-testid="stDataFrame"] {
        border: 1px solid var(--border-hair) !important;
        border-radius: 10px !important;
        overflow: hidden;
    }
    input, textarea, div[data-baseweb="select"] > div {
        background-color: #070C0B !important;
        border-radius: 8px !important;
    }
    hr {
        border-color: var(--border-hair) !important;
        margin: 1.35rem 0 !important;
    }

    ::-webkit-scrollbar { width: 6px; height: 6px; }
    ::-webkit-scrollbar-track { background: var(--bg-void); }
    ::-webkit-scrollbar-thumb { background: #1F2E2A; border-radius: 999px; }
    ::-webkit-scrollbar-thumb:hover { background: #2D423C; }

    [data-testid="stDeployButton"], .stDeployButton, .stAppDeployButton,
    [data-testid="stAppDeployButton"], [data-testid="stToolbarActions"], #MainMenu, footer {
        display: none !important;
        visibility: hidden !important;
    }

    /* Ust Streamlit header'ini seffaf yap (navbar kesilmesin) */
    header[data-testid="stHeader"] {
        background: transparent !important;
        backdrop-filter: none !important;
    }

    /* Form gonder butonunu da zumrut yap */
    div[data-testid="stFormSubmitButton"] > button {
        background: var(--emerald) !important;
        border: 1px solid var(--emerald) !important;
        color: #04130D !important;
        font-weight: 700 !important;
        border-radius: 8px !important;
    }
    div[data-testid="stFormSubmitButton"] > button:hover {
        background: var(--emerald-hover) !important;
        border-color: var(--emerald-hover) !important;
        color: #FFFFFF !important;
    }

    /* Sekme icindeki yazilari da zorunlu renklendir */
    button[data-baseweb="tab"] p {
        color: inherit !important;
        font-weight: inherit !important;
    }
    .pro-logo-text { display: inline-flex; align-items: baseline; }
    .pro-logo-text span { color: var(--emerald); }


    /* border=True SaaS Panelleri ve Popover */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background: var(--bg-card) !important;
        border: 1px solid var(--border-hair) !important;
        border-radius: 12px !important;
        padding: 4px 6px !important;
    }
    div[data-testid="stPopover"] > button {
        border-radius: 8px !important;
        border: 1px solid var(--border-hair) !important;
        background: var(--bg-card) !important;
        color: #E5E7EB !important;
        font-weight: 500 !important;
        font-size: 0.84rem !important;
    }
    div[data-testid="stPopover"] > button:hover {
        border-color: var(--emerald-border) !important;
        background: var(--bg-card-hover) !important;
        color: #FFFFFF !important;
    }


    /* Sol Menu Dikey SaaS Navigasyonu */
    section[data-testid="stSidebar"] div[role="radiogroup"] {
        gap: 4px !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label {
        background: transparent !important;
        border: 1px solid transparent !important;
        border-radius: 8px !important;
        padding: 8px 12px !important;
        margin: 0 !important;
        width: 100% !important;
        transition: all 0.15s ease !important;
        cursor: pointer !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
        background: rgba(255, 255, 255, 0.04) !important;
        border-color: var(--border-hair) !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
        background: var(--emerald-soft) !important;
        border: 1px solid var(--emerald-border) !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {
        display: none !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label p {
        font-size: 0.86rem !important;
        font-weight: 500 !important;
        color: var(--text-secondary) !important;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {
        color: #ECFDF5 !important;
        font-weight: 600 !important;
    }
    .pro-page-title {
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 1.05rem;
        font-weight: 700;
        letter-spacing: -0.02em;
        color: #FFFFFF;
    }

</style>
""", unsafe_allow_html=True)


def init_db():
    with get_db_connection() as conn:
        cur = conn.cursor()
        ensure_tables(cur)
        conn.commit()


def query_df(sql: str, params=None) -> pd.DataFrame:
    with get_db_connection() as conn:
        cur = conn.cursor()
        exec_sql = adapt_sql_for_sqlite(sql) if is_sqlite_conn(conn) else sql
        cur.execute(exec_sql, params or ())
        columns = [col[0] for col in cur.description] if cur.description else []
        rows = cur.fetchall()
    return pd.DataFrame.from_records(rows, columns=columns)


def add_product(platform, name, seller, url, is_mine):
    params = (str(platform)[:50], str(name)[:250], str(seller or "")[:250], str(url)[:500], 1 if is_mine else 0)
    with get_db_connection() as conn:
        cur = conn.cursor()
        if is_sqlite_conn(conn):
            cur.execute("""
                INSERT INTO Products (platform, product_name, seller_name, product_url, is_my_product)
                VALUES (?, ?, ?, ?, ?)
            """, params)
            new_id = cur.lastrowid
            conn.commit()
            return int(new_id) if new_id is not None else None
        cur.execute("""
            INSERT INTO Products (platform, product_name, seller_name, product_url, is_my_product)
            OUTPUT INSERTED.product_id
            VALUES (?, ?, ?, ?, ?)
        """, params)
        row = cur.fetchone()
        conn.commit()
        return int(row[0]) if row else None


def insert_price_snapshot(product_id: int, price: float, in_stock: bool = True):
    if price is None or float(price) <= 0:
        return
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO PriceHistory (product_id, price, in_stock) VALUES (?, ?, ?)",
            (int(product_id), float(price), 1 if in_stock else 0),
        )
        conn.commit()


def update_product(product_id: int, platform: str, name: str, seller: str, url: str, is_mine: bool):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE Products
            SET platform = ?, product_name = ?, seller_name = ?, product_url = ?, is_my_product = ?
            WHERE product_id = ?
        """, (platform, name, seller, url, 1 if is_mine else 0, product_id))
        conn.commit()


def set_my_product(product_id):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE Products SET is_my_product = 0")
        if product_id is not None:
            cur.execute("UPDATE Products SET is_my_product = 1 WHERE product_id = ?", (int(product_id),))
        conn.commit()


def delete_product(product_id: int):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM Questions WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM Reviews WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM PriceHistory WHERE product_id = ?", (product_id,))
        cur.execute("DELETE FROM Products WHERE product_id = ?", (product_id,))
        conn.commit()


def get_latest_price(product_id: int) -> float | None:
    with get_db_connection() as conn:
        cur = conn.cursor()
        if is_sqlite_conn(conn):
            cur.execute(
                "SELECT price FROM PriceHistory WHERE product_id = ? ORDER BY scraped_at DESC, rowid DESC LIMIT 1",
                (int(product_id),),
            )
        else:
            cur.execute(
                "SELECT TOP 1 price FROM PriceHistory WHERE product_id = ? ORDER BY scraped_at DESC",
                (int(product_id),),
            )
        row = cur.fetchone()
    return float(row[0]) if row else None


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
    _pdf_title = f"{clean_for_pdf(_firma_raw)} | MarjMetrik Analiz Raporu" if _firma_raw else "MarjMetrik | Pazaryeri Rekabet ve Kar Marji Raporu"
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

        _est = estimate_monthly_sales(p_revs, son_fiyat)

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
            "Tahm. Ayl\u0131k Sat\u0131\u015f": _est["monthly_sales"],
            "Tahm. Ayl\u0131k Ciro (TL)": _est["monthly_revenue"],
            "Sat\u0131\u015f Band\u0131": _est["band_str"],
            "Tahmin G\u00fcveni": _est["confidence"],
        })
    return pd.DataFrame(rows)


# === V4_AUTH_GATE (SIFRELI GIRIS & ERISIM KONTROLU) ===
def _get_secret_or_env(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            val = st.secrets[key]
            if val is not None and str(val).strip():
                return str(val).strip()
    except Exception:
        pass
    return str(os.getenv(key, default) or default).strip()


def _enforce_auth_gate() -> tuple[bool, str]:
    """
    `st.secrets` veya `.env` icinde APP_PASSWORD (veya APP_ACCESS_KEY) tanimliysa
    oturum acma ekrani gosterir ve dogrulanmamis erisimi durdurur.
    Gelistirme ortaminda sifre tanimli degilse opsiyonel bypass ile devam eder.
    """
    expected_pw = _get_secret_or_env("APP_PASSWORD") or _get_secret_or_env("APP_ACCESS_KEY")
    expected_user = _get_secret_or_env("APP_USERNAME")

    if not expected_pw:
        return False, "Geli\u015ftirme Modu"

    if st.session_state.get("auth_authenticated", False):
        return True, str(st.session_state.get("auth_user") or expected_user or "Y\u00f6netici")

    # Giris ekraninda sol menuyu gizle
    st.markdown(
        "<style>section[data-testid='stSidebar'], div[data-testid='collapsedControl'] { display: none !important; }</style>",
        unsafe_allow_html=True,
    )

    _, _col_mid, _ = st.columns([1.1, 1.45, 1.1])
    with _col_mid:
        st.markdown("<div style='height: 6vh;'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown(
                """
                <div class="auth-hero">
                    <div class="auth-badge">&#9679; G&uuml;venli Oturum</div>
                    <div class="auth-brand">Marj<span>Metrik</span></div>
                    <div class="auth-sub">\u00c7oklu Pazaryeri Fiyat, K\u00e2r Marj\u0131 ve Rekabet \u0130stihbarat\u0131<br/>Devam etmek i\u00e7in kimlik bilgilerinizi do\u011frulay\u0131n.</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.form("marjmetrik_login_form", clear_on_submit=False):
                if expected_user:
                    _in_user = st.text_input(
                        "Kullan\u0131c\u0131 Ad\u0131",
                        placeholder="Kullan\u0131c\u0131 ad\u0131n\u0131z\u0131 girin",
                        key="auth_user_input",
                    )
                else:
                    _in_user = ""
                _in_pw = st.text_input(
                    "Eri\u015fim \u015eifresi",
                    type="password",
                    placeholder="\u015eifrenizi girin",
                    key="auth_pass_input",
                )
                _do_login = st.form_submit_button("Giri\u015f Yap", type="primary", width="stretch")

            if _do_login:
                _pw_ok = bool(_in_pw) and hmac.compare_digest(_in_pw, expected_pw)
                _user_ok = (not expected_user) or (bool(_in_user.strip()) and hmac.compare_digest(_in_user.strip(), expected_user))
                if _pw_ok and _user_ok:
                    st.session_state["auth_authenticated"] = True
                    st.session_state["auth_user"] = _in_user.strip() or expected_user or "Y\u00f6netici"
                    st.rerun()
                else:
                    st.error("Kullan\u0131c\u0131 ad\u0131 veya eri\u015fim \u015fifresi hatal\u0131.")

            st.caption("MarjMetrik \u00b7 Kimlik bilgileri `st.secrets` veya `.env` (`APP_USERNAME` / `APP_PASSWORD`) \u00fczerinden do\u011frulan\u0131r.")

    st.stop()


_auth_enabled, _auth_user_label = _enforce_auth_gate()

# Veritabanı tablolarını hazırla
init_db()

EXTENSION_VERSION = "1.0.0"
_EXT_DIR = Path(__file__).resolve().parent / "chrome-extension"


def _is_cloud_environment() -> bool:
    req_gate = _get_secret_or_env("REQUIRE_EXTENSION_GATE").lower()
    if req_gate in ("1", "true", "yes", "on"):
        return True
    if req_gate in ("0", "false", "no", "off"):
        return False
    if os.path.exists("/mount/src"):
        return True
    if os.getenv("STREAMLIT_SHARING_MODE") or os.getenv("STREAMLIT_RUNTIME_ENV"):
        return True
    if os.getenv("HOME", "").startswith("/home/appuser"):
        return True
    return sys.platform != "win32" and get_active_db_backend() == "sqlite"


def _build_extension_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if _EXT_DIR.is_dir():
            for fp in sorted(_EXT_DIR.rglob("*")):
                if fp.is_file() and not fp.name.startswith(".") and "__pycache__" not in fp.parts:
                    arc_name = f"marjmetrik-extension/{fp.relative_to(_EXT_DIR).as_posix()}"
                    zf.write(fp, arcname=arc_name)
    return buf.getvalue()


def _decode_extension_payload(raw_text: str, fmt: str = "") -> dict | None:
    s = (raw_text or "").strip()
    if not s:
        return None
    data = None
    if s.startswith("{") or s.startswith("["):
        try:
            data = json.loads(s)
        except Exception:
            return None
    else:
        try:
            padded = s + "=" * ((4 - len(s) % 4) % 4)
            raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
            if fmt == "gz" or raw_bytes[:2] == b"\x1f\x8b":
                raw_bytes = gzip.decompress(raw_bytes)
            data = json.loads(raw_bytes.decode("utf-8"))
        except Exception:
            return None

    if isinstance(data, list):
        return {"version": EXTENSION_VERSION, "platform": "", "keyword": "", "scraped_at": "", "items": data}
    if isinstance(data, dict):
        items = data.get("items")
        if isinstance(items, list):
            return {
                "version": str(data.get("version") or EXTENSION_VERSION),
                "platform": str(data.get("platform") or ""),
                "keyword": str(data.get("keyword") or ""),
                "scraped_at": str(data.get("scraped_at") or ""),
                "items": items,
            }
    return None


def _normalize_ext_platform(raw_plat: str, url: str = "") -> str:
    p = (raw_plat or "").strip().lower()
    u = (url or "").strip().lower()
    if "trendyol" in p or "trendyol" in u:
        return "Trendyol"
    if "hepsiburada" in p or "hepsiburada" in u:
        return "Hepsiburada"
    if "n11" in p or "n11.com" in u:
        return "N11"
    if "amazon" in p or "amazon." in u or "amzn." in u:
        return "Amazon TR"
    return raw_plat.strip() or "Trendyol"


def _ingest_extension_items(payload: dict, save_to_db: bool = True) -> dict:
    from market_discovery import RESULT_COLUMNS as _DISC_COLS, canonicalize_url, extract_url_key
    from trendyol_integration import parse_rating_value, parse_review_count, parse_tr_price

    raw_items = payload.get("items") or []
    default_plat = payload.get("platform") or ""
    keyword = str(payload.get("keyword") or "").strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    clean_items = []
    seen_keys = set()
    plat_ranks: dict[str, int] = {}

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        raw_url = str(raw.get("url") or "").strip()
        name = str(raw.get("name") or "").strip()
        if not raw_url or not name:
            continue
        plat = _normalize_ext_platform(str(raw.get("platform") or default_plat), raw_url)
        canon_url = canonicalize_url(raw_url, plat) or raw_url[:500]
        ukey = extract_url_key(canon_url) or canon_url
        if ukey in seen_keys:
            continue
        seen_keys.add(ukey)

        price = parse_tr_price(raw.get("price"))
        orig_price = parse_tr_price(raw.get("original_price"))
        if orig_price and price and orig_price <= price:
            orig_price = None

        plat_ranks[plat] = plat_ranks.get(plat, 0) + 1
        clean_items.append({
            "platform": plat,
            "rank": plat_ranks[plat],
            "name": name[:250],
            "brand": str(raw.get("brand") or "").strip(),
            "seller": str(raw.get("seller") or "").strip()[:250],
            "price": price,
            "original_price": orig_price,
            "rating": parse_rating_value(raw.get("rating")),
            "review_count": parse_review_count(raw.get("review_count")),
            "url": canon_url,
            "image_url": str(raw.get("image_url") or "").strip(),
            "is_sponsored": bool(raw.get("is_sponsored", False)),
            "source_label": f"{plat} (eklenti)",
            "imported_at": now_str,
        })

    if not clean_items:
        return {"imported": 0, "db_added": 0, "db_updated": 0, "platforms": [], "keyword": keyword}

    cur_pay = st.session_state.get("v4_discovery_res") or {
        "keyword": keyword or st.session_state.get("v4_disc_last_kw") or "Eklenti Aktarımı",
        "results_df": pd.DataFrame(columns=_DISC_COLS),
        "status": [],
        "platforms": {},
    }
    cur_df = cur_pay.get("results_df")
    if cur_df is None or cur_df.empty:
        cur_df = pd.DataFrame(columns=_DISC_COLS)
    else:
        for col in _DISC_COLS:
            if col not in cur_df.columns:
                cur_df[col] = None

    existing_disc_keys = {extract_url_key(u) or str(u) for u in cur_df["url"].dropna().tolist()}
    to_add = [it for it in clean_items if (extract_url_key(it["url"]) or it["url"]) not in existing_disc_keys]
    add_df = pd.DataFrame(to_add, columns=_DISC_COLS) if to_add else pd.DataFrame(columns=_DISC_COLS)
    merged_df = pd.concat([cur_df[_DISC_COLS], add_df], ignore_index=True)

    affected_plats = sorted({it["platform"] for it in clean_items})
    new_status = [s for s in cur_pay.get("status", []) if s.get("platform") not in affected_plats]
    plats_map = dict(cur_pay.get("platforms") or {})

    for plat in affected_plats:
        pmask = merged_df["platform"] == plat
        merged_df.loc[pmask, "rank"] = list(range(1, int(pmask.sum()) + 1))
        pitems = merged_df[pmask].to_dict(orient="records")
        entry = {
            "platform": plat,
            "status": "ok",
            "ok": True,
            "count": len(pitems),
            "found_raw": len(pitems),
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "duration_sec": 0.0,
            "cached": False,
            "message": f"bulundu: {len(pitems)} / gösterilen: {len(pitems)} (Chrome eklentisi)",
            "items": pitems,
        }
        new_status.append(entry)
        plats_map[plat] = entry

    if keyword:
        st.session_state["v4_disc_last_kw"] = keyword

    st.session_state["v4_discovery_res"] = {
        "keyword": keyword or cur_pay.get("keyword") or "Eklenti Aktarımı",
        "results_df": merged_df,
        "status": new_status,
        "platforms": plats_map,
    }

    db_added = 0
    db_updated = 0
    if save_to_db:
        existing_prods = query_df("SELECT product_id, product_url FROM Products")
        url_to_pid = {}
        if not existing_prods.empty:
            for _, prow in existing_prods.iterrows():
                pkey = extract_url_key(str(prow["product_url"] or "")) or str(prow["product_url"] or "").strip()
                if pkey:
                    url_to_pid[pkey] = int(prow["product_id"])

        for it in clean_items:
            ukey = extract_url_key(it["url"]) or it["url"]
            price_val = it["price"]
            if ukey in url_to_pid:
                if price_val and float(price_val) > 0:
                    insert_price_snapshot(url_to_pid[ukey], float(price_val), in_stock=True)
                    db_updated += 1
            else:
                new_pid = add_product(it["platform"], it["name"], it["seller"], it["url"], is_mine=False)
                if new_pid:
                    url_to_pid[ukey] = new_pid
                    db_added += 1
                    if price_val and float(price_val) > 0:
                        insert_price_snapshot(new_pid, float(price_val), in_stock=True)

    return {
        "imported": len(clean_items),
        "db_added": db_added,
        "db_updated": db_updated,
        "platforms": affected_plats,
        "keyword": keyword,
    }


def _process_extension_query_params():
    qp = st.query_params
    if "ext_v" in qp:
        st.session_state["ext_verified"] = True
        st.session_state["ext_version"] = str(qp.get("ext_v") or EXTENSION_VERSION)

    if "ext_import" in qp:
        st.session_state["ext_verified"] = True
        st.session_state["nav_active_page"] = "Pazar Ke\u015ffi"
        raw_payload = str(qp.get("ext_payload") or "").strip()
        fmt = str(qp.get("ext_fmt") or "").strip()
        if raw_payload:
            phash = hashlib.sha1(raw_payload.encode("utf-8")).hexdigest()
            if st.session_state.get("ext_last_payload_hash") != phash:
                decoded = _decode_extension_payload(raw_payload, fmt=fmt)
                if decoded and decoded.get("items"):
                    res = _ingest_extension_items(decoded, save_to_db=True)
                    st.session_state["ext_last_payload_hash"] = phash
                    plats_txt = ", ".join(res["platforms"]) or "Pazaryeri"
                    st.session_state["ext_import_notice"] = (
                        f"Chrome eklentisinden **{res['imported']} ürün** ({plats_txt}) aktarıldı; "
                        f"veritabanına **{res['db_added']} yeni ürün** eklendi, **{res['db_updated']} fiyat** güncellendi."
                    )
                else:
                    st.session_state["ext_import_error"] = "Eklentiden gelen veri çözümlenemedi; panoya kopyalanan JSON verisini aşağıdan yapıştırabilirsiniz."
                    st.session_state["ext_clipboard_open"] = True
            for k in ("ext_payload", "ext_fmt", "ext_import"):
                try:
                    del qp[k]
                except Exception:
                    pass
        else:
            st.session_state["ext_clipboard_open"] = True
            try:
                del qp["ext_import"]
            except Exception:
                pass


def _render_extension_onboarding_gate(page_key: str) -> bool:
    if not _is_cloud_environment() or st.session_state.get("ext_verified", False):
        return False

    st.markdown("<div style='height: 12px;'></div>", unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("### Zorunlu Kurulum: MarjMetrik Tarayıcı Eklentisi")
        st.warning(
            "Bulut sunucu IP adresleri Trendyol, Hepsiburada, N11 ve Amazon TR güvenlik duvarları (WAF / HTTP 403) tarafından kısıtlanmaktadır. "
            "Canlı pazar verilerini doğrudan kendi tarayıcınız üzerinden sorunsuz aktarmak için **MarjMetrik Chrome Eklentisi** kurulumunu tamamlayın."
        )

        _sc1, _sc2, _sc3 = st.columns(3)
        with _sc1:
            with st.container(border=True):
                st.markdown("**1. Paketi İndir & Çıkar**")
                st.caption("Aşağıdaki butondan `marjmetrik-extension.zip` dosyasını indirin ve bilgisayarınızda bir klasöre çıkarın.")
        with _sc2:
            with st.container(border=True):
                st.markdown("**2. Geliştirici Modunu Aç**")
                st.caption("Chrome adres çubuğuna `chrome://extensions` yazın ve sağ üst köşedeki **Geliştirici Modu** anahtarını açın.")
        with _sc3:
            with st.container(border=True):
                st.markdown("**3. Paketsiz Öğe Yükle**")
                st.caption("**Paketsiz öğe yükle** butonuna tıklayıp çıkardığınız klasörü seçin, ardından doğrulama butonuna basın.")

        _ac1, _ac2 = st.columns(2)
        with _ac1:
            st.download_button(
                "Eklentiyi İndir (marjmetrik-extension.zip)",
                data=_build_extension_zip_bytes(),
                file_name="marjmetrik-extension.zip",
                mime="application/zip",
                type="primary",
                width="stretch",
                key=f"ext_dl_{page_key}",
            )
        with _ac2:
            if st.button(
                "Kurulumu Tamamladım / Eklentiyi Doğrula",
                width="stretch",
                key=f"ext_verify_{page_key}",
            ):
                st.session_state["ext_verified"] = True
                st.session_state["ext_import_notice"] = (
                    "Eklenti kurulumu doğrulandı. Trendyol, Hepsiburada, N11 veya Amazon TR sayfasını açıp "
                    "eklenti üzerinden **Pazarı MarjMetrik'e Aktar** butonunu kullanabilirsiniz."
                )
                st.rerun()

        st.caption(
            "Kurulu eklenti `marjmetrik.streamlit.app` ve `localhost` sayfalarında otomatik algılanır (`data-marjmetrik-ext`)."
        )
    return True


def _render_extension_clipboard_bridge():
    _notice = st.session_state.pop("ext_import_notice", None)
    if _notice:
        st.success(_notice)
    _err_notice = st.session_state.pop("ext_import_error", None)
    if _err_notice:
        st.warning(_err_notice)

    _open_clip = bool(st.session_state.get("ext_clipboard_open", False))
    with st.expander("Chrome Eklentisi Veri Köprüsü (Tek Tıkla Aktarım & .zip İndir)", expanded=_open_clip):
        _eb_l, _eb_r = st.columns([3.0, 1.3])
        with _eb_l:
            _clip_raw = st.text_area(
                "Eklenti JSON Verisi (Panodan Yapıştır)",
                height=115,
                placeholder='Eklentideki "Panoya Kopyala" veya "Pazarı MarjMetrik\'e Aktar" sonrası Ctrl+V ile yapıştırın...',
                key="ext_clipboard_json",
            )
            _save_db_chk = st.checkbox(
                "Aktarılan ürünleri takip veritabanına da kaydet",
                value=True,
                key="ext_save_to_db_chk",
            )
            if st.button("Eklenti Verisini İçe Aktar", type="primary", key="ext_clipboard_import_btn"):
                _decoded = _decode_extension_payload(_clip_raw)
                if not _decoded or not _decoded.get("items"):
                    st.error("Geçerli bir MarjMetrik eklenti JSON verisi bulunamadı.")
                else:
                    _res = _ingest_extension_items(_decoded, save_to_db=_save_db_chk)
                    st.session_state["ext_clipboard_open"] = False
                    _plats_txt = ", ".join(_res["platforms"]) or "Pazaryeri"
                    st.session_state["ext_import_notice"] = (
                        f"Panodan **{_res['imported']} ürün** ({_plats_txt}) içe aktarıldı "
                        f"({_res['db_added']} yeni ürün, {_res['db_updated']} fiyat güncellemesi)."
                    )
                    st.rerun()
        with _eb_r:
            st.download_button(
                "Eklentiyi İndir (.zip)",
                data=_build_extension_zip_bytes(),
                file_name="marjmetrik-extension.zip",
                mime="application/zip",
                width="stretch",
                key="ext_bridge_dl_btn",
            )
            _ext_st = "Doğrulandı" if st.session_state.get("ext_verified") else "Hazır"
            st.caption(f"Durum: **{_ext_st}** (v{st.session_state.get('ext_version', EXTENSION_VERSION)})")
            st.caption("Desteklenenler: Trendyol, Hepsiburada, N11, Amazon TR.")


_process_extension_query_params()

# --- SOL MENÜ ---
env_gemini_key = _get_secret_or_env("GEMINI_API_KEY")

with st.sidebar:
    st.markdown('<div class="sidebar-brand">Marj<span>Metrik</span></div>', unsafe_allow_html=True)
    st.caption("\u00c7oklu Pazaryeri Fiyat, K\u00e2r Marj\u0131 ve Rekabet \u0130stihbarat\u0131")

    _NAV_PAGES = [
        "Liderlik Tablosu",
        "\u0130statistik & Pazar Haritas\u0131",
        "Pazar Ke\u015ffi",
        "Tekil \u00dcr\u00fcn & S&C",
        "Rakip Kar\u015f\u0131la\u015ft\u0131rma & AI",
        "\u00dcr\u00fcn Y\u00f6netimi",
        "Fiyatland\u0131rma Motoru",
    ]
    _active_page = st.radio(
        "Sayfalar",
        _NAV_PAGES,
        key="nav_active_page",
        label_visibility="collapsed",
    )
    st.divider()

    if st.button("Taramay\u0131 \u015eimdi Ba\u015flat", type="primary", width="stretch", key="btn_run_scan"):
        with st.spinner("Trendyol, Hepsiburada, Amazon TR & N11 taran\u0131yor..."):
            run_tracker()
        st.success("Tarama tamamland\u0131.")
        st.rerun()

    st.divider()

    _PLAT_LIST = ["Trendyol", "Hepsiburada", "Amazon TR", "N11"]
    _add_open = bool(st.session_state.get("af_name") or st.session_state.get("af_seller"))
    with st.expander("+ Yeni \u00dcr\u00fcn Ekle", expanded=_add_open):
        _add_tab1, _add_tab2 = st.tabs(["Tekli", "Toplu Link"])

        with _add_tab1:
            _af_url = st.text_input(
                "\u00dcr\u00fcn Linki",
                placeholder="Trendyol, Hepsiburada, Amazon TR veya N11...",
                key="af_url_input",
            )
            if st.button("Bilgileri Otomatik \u00c7ek", width="stretch", key="btn_autofill"):
                if _af_url.strip():
                    with st.spinner("Link taran\u0131yor..."):
                        try:
                            _meta = fetch_product_meta(_af_url.strip())
                            st.session_state["af_plat"] = _meta["platform"] if _meta["platform"] in _PLAT_LIST else "Trendyol"
                            if _meta["name"]:
                                st.session_state["af_name"] = _meta["name"]
                            if _meta["seller"]:
                                st.session_state["af_seller"] = _meta["seller"]
                            if _meta.get("price"):
                                st.success(f"{_meta['platform']} | {_meta['price']:.2f} TL")
                            elif _meta.get("warning"):
                                st.warning(f"Platform: {_meta['platform']} — {_meta['warning']}")
                            else:
                                st.info(f"Platform: {_meta['platform']}. \u0130smi tamamlayabilirsin.")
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
                submitted = st.form_submit_button("Veritaban\u0131na Kaydet", type="primary", width="stretch")

                if submitted:
                    _final_url = _af_url.strip()
                    if p_name.strip() and _final_url:
                        try:
                            add_product(platform, p_name.strip(), seller.strip(), _final_url, is_mine)
                            for _k in ["af_plat", "af_name", "af_seller"]:
                                st.session_state.pop(_k, None)
                            st.success("\u00dcr\u00fcn eklendi.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Hata (Link zaten ekli olabilir): {e}")
                    else:
                        st.warning("\u00dcr\u00fcn ad\u0131 ve linki zorunludur.")

        with _add_tab2:
            st.caption("Her sat\u0131ra 1 \u00fcr\u00fcn linki yap\u0131\u015ft\u0131r.")
            _bulk_urls = st.text_area("Toplu Link Listesi", height=110, placeholder="https://www.trendyol.com/...\nhttps://www.amazon.com.tr/...", key="bulk_urls_txt")
            _bulk_fetch = st.checkbox("\u0130simleri otomatik \u00e7ek", value=False, key="bulk_fetch_chk")
            if st.button("Toplu Ekle", width="stretch", key="btn_bulk_add"):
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
                    st.success(f"+{_eklenen} \u00fcr\u00fcn eklendi" + (f" ({_hata} atland\u0131)" if _hata else ""))
                    if _eklenen > 0:
                        st.rerun()

    with st.expander("Sistem & AI Ayarlar\u0131", expanded=False):
        if env_gemini_key:
            st.caption("Yapay Zeka Ba\u011flant\u0131s\u0131: Aktif")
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
        if not _auth_enabled:
            st.caption("Eri\u015fim Kontrol\u00fc: Geli\u015ftirme modu (`APP_PASSWORD` tan\u0131ml\u0131 de\u011fil).")

    if _auth_enabled:
        st.divider()
        st.caption(f"Oturum: **{_auth_user_label}**")
        if st.button("\u00c7\u0131k\u0131\u015f Yap", width="stretch", key="btn_logout"):
            st.session_state.pop("auth_authenticated", None)
            st.session_state.pop("auth_user", None)
            st.rerun()
    st.caption("MarjMetrik \u00b7 \u00c7oklu Pazaryeri \u0130stihbarat Platformu")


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

# Ust bant sayac tutarliligi: Pazar Kesfi sayfasinda aktif kesif verisinden hesapla
_nav_disc_pay = st.session_state.get("v4_discovery_res") if _active_page == "Pazar Ke\u015ffi" else None
if _nav_disc_pay and isinstance(_nav_disc_pay.get("results_df"), pd.DataFrame):
    _nd_df = _nav_disc_pay["results_df"]
    _nd_statuses = _nav_disc_pay.get("status") or []
    _nav_prod_cnt = int(len(_nd_df))
    _nav_ok_plats = len({
        s.get("platform")
        for s in _nd_statuses
        if (s.get("status") == "ok" or (s.get("status") is None and s.get("ok"))) and int(s.get("count", 0)) > 0
    })
    if _nav_ok_plats == 0 and not _nd_df.empty:
        _nav_ok_plats = int(_nd_df["platform"].nunique())
    _nav_rev_series = pd.to_numeric(_nd_df["review_count"], errors="coerce").dropna() if (not _nd_df.empty and "review_count" in _nd_df.columns) else pd.Series(dtype=float)
    _nav_rev_cnt = int(_nav_rev_series.sum()) if not _nav_rev_series.empty else 0
    _nav_chip_prod = f"Ke\u015fif: {_nav_prod_cnt} \u00dcr\u00fcn / {_nav_ok_plats} Aktif Platform"
    _nav_chip_rev = f"{_nav_rev_cnt:,} Yorum".replace(",", ".")
else:
    _nav_chip_prod = f"{len(products_df)} \u00dcr\u00fcn / {_plat_cnt} Platform"
    _nav_chip_rev = f"{len(reviews_df)} Yorum"

st.markdown(
    f"""
    <div class="pro-navbar">
        <div class="pro-page-title">
            <span class="pro-logo-mark"></span>
            <span>{_active_page}</span>
        </div>
        <div class="pro-nav-center">
            <span>MarjMetrik</span>
            <span>&middot;</span>
            <b>Trendyol &middot; Hepsiburada &middot; Amazon TR &middot; N11</b>
        </div>
        <div class="pro-nav-right">
            <span class="pro-chip pro-chip-live">&#9679; Canl\u0131</span>
            <span class="pro-chip">{_nav_chip_prod}</span>
            <span class="pro-chip">{_nav_chip_rev}</span>
            <span class="pro-chip">Son: {_last_ts}</span>
            <span class="pro-chip pro-chip-accent">{_alarm_cnt} Alarm</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if _active_page == "Pazar Ke\u015ffi":
    # === V4_MARKET_DISCOVERY_PAGE ===
    if _render_extension_onboarding_gate("discovery"):
        st.stop()

    from market_discovery import (
        RESULT_COLUMNS as _DISC_COLS,
        SORT_OPTIONS,
        SUPPORTED_PLATFORMS,
        build_autosync_search_url,
        build_platform_comparison,
        compute_opportunity_score,
        extract_url_key as _disc_url_key,
        mark_tracked_products,
        search_market,
        summarize_market,
    )
    from trendyol_integration import (
        TrendyolPartnerAPIAdapter,
        build_manual_trendyol_item,
        fetch_trendyol_product_urls,
        get_trendyol_csv_template,
        parse_trendyol_csv,
        parse_trendyol_saved_page,
    )

    def _merge_trendyol_items_into_discovery(_new_items: list[dict], _kw_default: str = "Trendyol Manuel", _source_msg: str = "manuel link / form / CSV"):
        if not _new_items:
            return 0
        _cur_pay = st.session_state.get("v4_discovery_res") or {
            "keyword": st.session_state.get("v4_disc_last_kw") or _kw_default,
            "results_df": pd.DataFrame(columns=_DISC_COLS),
            "status": [],
            "platforms": {},
        }
        _cur_df = _cur_pay.get("results_df")
        if _cur_df is None or _cur_df.empty:
            _cur_df = pd.DataFrame(columns=_DISC_COLS)
        else:
            for _col in _DISC_COLS:
                if _col not in _cur_df.columns:
                    _cur_df[_col] = None
        _existing_keys = {_disc_url_key(u) for u in _cur_df["url"].dropna().tolist()}
        _to_add = []
        for _it in _new_items:
            _k = _disc_url_key(_it.get("url", "")) or _it.get("url", "")
            if _k and _k not in _existing_keys:
                _existing_keys.add(_k)
                _to_add.append(_it)
        if not _to_add:
            return 0
        _add_df = pd.DataFrame(_to_add, columns=_DISC_COLS)
        _merged = pd.concat([_cur_df[_DISC_COLS], _add_df], ignore_index=True)
        _ty_mask = _merged["platform"] == "Trendyol"
        _merged.loc[_ty_mask, "rank"] = list(range(1, int(_ty_mask.sum()) + 1))

        _ty_items = _merged[_ty_mask].to_dict(orient="records")
        _new_status = [s for s in _cur_pay.get("status", []) if s.get("platform") != "Trendyol"]
        _ty_entry = {
            "platform": "Trendyol",
            "status": "ok",
            "ok": True,
            "count": len(_ty_items),
            "found_raw": len(_ty_items),
            "deduped": 0,
            "dropped": 0,
            "dropped_reasons": {},
            "duration_sec": 0.0,
            "cached": False,
            "message": f"bulundu: {len(_ty_items)} / g\u00f6sterilen: {len(_ty_items)} ({_source_msg})",
            "items": _ty_items,
        }
        _new_status.append(_ty_entry)
        _plats_map = dict(_cur_pay.get("platforms") or {})
        _plats_map["Trendyol"] = _ty_entry

        st.session_state["v4_discovery_res"] = {
            "keyword": _cur_pay.get("keyword") or _kw_default,
            "results_df": _merged,
            "status": _new_status,
            "platforms": _plats_map,
        }
        return len(_to_add)

    st.subheader("Anahtar Kelime ile Pazar Ke\u015ffi")
    st.caption(
        "Hedef kategori veya anahtar kelimeyi pazaryerlerinde paralel taray\u0131n; fiyat band\u0131, talep hacmi ve f\u0131rsat skorunu g\u00f6r\u00fcp tek t\u0131kla takibe al\u0131n."
    )
    _render_extension_clipboard_bridge()

    with st.container(border=True):
        _r1c1, _r1c2, _r1c3 = st.columns([3.0, 1.2, 0.9])
        with _r1c1:
            _disc_kw = st.text_input(
                "Anahtar Kelime / Kategori",
                value=st.session_state.get("v4_disc_last_kw", ""),
                placeholder="\u00d6rn: C vitamini serum, nem kremi, bluetooth kulakl\u0131k",
                key="v4_disc_kw_input",
            )
        with _r1c2:
            _disc_sort_lbl = st.selectbox(
                "S\u0131ralama",
                list(SORT_OPTIONS.keys()),
                key="v4_disc_sort_input",
            )
        with _r1c3:
            _disc_limit = st.selectbox(
                "Limit / Site",
                [10, 15, 20, 30],
                index=1,
                key="v4_disc_limit_input",
            )

        _r2c1, _r2c2 = st.columns([3.7, 1.4])
        with _r2c1:
            _disc_plats = st.multiselect(
                "Pazaryerleri",
                SUPPORTED_PLATFORMS,
                default=st.session_state.get("v4_disc_last_plats", ["Amazon TR", "N11", "Hepsiburada", "Trendyol"]),
                key="v4_disc_plats_input",
            )
        with _r2c2:
            st.markdown("<div style='height: 27px;'></div>", unsafe_allow_html=True)
            _run_disc = st.button(
                "Pazar\u0131 Tara",
                type="primary",
                width="stretch",
                disabled=bool(st.session_state.get("v4_disc_busy", False)),
                key="v4_disc_run_btn",
            )

        _r3c1, _r3c2 = st.columns([3.7, 1.4])
        with _r3c1:
            st.caption(
                "Se\u00e7ili platformlar paralel taran\u0131r (5 dk \u00f6nbellek). Trendyol eri\u015fime k\u0131s\u0131tl\u0131ysa a\u015fa\u011f\u0131daki Arama Sayfas\u0131n\u0131 Aktar / Manuel Link / CSV ak\u0131\u015f\u0131n\u0131 kullanabilirsiniz."
            )
        with _r3c2:
            _force_refresh = st.checkbox("\u00d6nbelle\u011fi atla (taze tarama)", value=False, key="v4_disc_force_refresh")

    if _run_disc and not st.session_state.get("v4_disc_busy", False):
        if not (_disc_kw or "").strip():
            st.warning("L\u00fctfen aranacak bir anahtar kelime girin (\u00f6rn. 'c vitamini serum').")
        elif not _disc_plats:
            st.warning("En az 1 pazaryeri se\u00e7in.")
        else:
            st.session_state["v4_disc_busy"] = True
            try:
                st.session_state["v4_disc_last_kw"] = _disc_kw.strip()
                st.session_state["v4_disc_last_plats"] = list(_disc_plats)
                _disc_prog = st.progress(0.0, text=f"{len(_disc_plats)} pazaryeri paralel taran\u0131yor...")

                def _on_disc_prog(_plat, _idx, _tot):
                    _pct = min(1.0, float(_idx) / max(1, int(_tot)))
                    _disc_prog.progress(_pct, text=f"Tamamlanan: {_plat} ({_idx}/{_tot})")

                _res = search_market(
                    keyword=_disc_kw.strip(),
                    platforms=_disc_plats,
                    max_per_platform=int(_disc_limit),
                    sort_by=SORT_OPTIONS[_disc_sort_lbl],
                    on_progress=_on_disc_prog,
                    use_cache=not _force_refresh,
                )
                _disc_prog.empty()
                st.session_state["v4_discovery_res"] = _res
            finally:
                st.session_state["v4_disc_busy"] = False
            st.rerun()

    _disc_payload = st.session_state.get("v4_discovery_res")
    _ty_blocked_banner = False
    _all_blocked = False
    _all_empty = False
    if _disc_payload:
        _disc_status = _disc_payload.get("status", [])
        if _disc_status:
            _status_icons = {
                "ok": "\u2705",
                "empty": "\u2b55",
                "blocked": "\U0001f512",
                "parse_error": "\U0001f9e9",
                "not_configured": "\u2699\ufe0f",
                "error": "\u26a0\ufe0f",
            }
            _st_lines = []
            _scodes = []
            for _s in _disc_status:
                _scode = _s.get("status") or ("ok" if _s.get("ok") else "error")
                _scodes.append(_scode)
                _icon = _status_icons.get(_scode, "\u26a0\ufe0f")
                _dur = _s.get("duration_sec")
                _dur_txt = f" ({_dur:.1f}s)" if isinstance(_dur, (int, float)) and _dur > 0 else ""
                _st_lines.append(f"{_icon} **{_s['platform']}** `{_scode}`{_dur_txt}: {_s['message']}")
                if _s.get("platform") == "Trendyol" and _scode in ("blocked", "not_configured"):
                    _ty_blocked_banner = True
            _all_blocked = bool(_scodes) and all(c == "blocked" for c in _scodes)
            _all_empty = bool(_scodes) and all(c == "empty" for c in _scodes)
            with st.container(border=True):
                st.markdown("  \n".join(_st_lines))

            _autosync_plats = [
                _s["platform"]
                for _s in _disc_status
                if (_s.get("status") or ("ok" if _s.get("ok") else "error")) in ("blocked", "parse_error")
            ]
            _sync_kw = (_disc_payload.get("keyword") or st.session_state.get("v4_disc_last_kw") or "").strip()
            _sync_sort = SORT_OPTIONS.get(st.session_state.get("v4_disc_sort_input", "\u00d6nerilen"), "relevance")
            if _autosync_plats and _sync_kw:
                with st.container(border=True):
                    st.markdown("**Eklenti ile Tek T\u0131kla Otomatik Tarama (`mm_autosync=1`)**")
                    st.caption(
                        "T\u0131klad\u0131\u011f\u0131n\u0131z pazaryeri yeni sekmede a\u00e7\u0131l\u0131r; MarjMetrik Chrome eklentisi sayfa y\u00fcklendikten 1.5 sn sonra \u00fcr\u00fcn kartlar\u0131n\u0131 otomatik kaz\u0131y\u0131p panele g\u00f6nderir ve sekmeyi kapat\u0131r."
                    )
                    _as_cols = st.columns(len(_autosync_plats))
                    for _as_idx, _ap in enumerate(_autosync_plats):
                        with _as_cols[_as_idx]:
                            st.link_button(
                                f"{_ap} \u2014 Eklentiyle \u00c7ek",
                                url=build_autosync_search_url(_ap, _sync_kw, sort_by=_sync_sort),
                                type="primary",
                                width="stretch",
                            )

        if _ty_blocked_banner:
            with st.container(border=True):
                _tb_l, _tb_r = st.columns([3.2, 1.4])
                with _tb_l:
                    st.warning(
                        "**Trendyol aramas\u0131 eri\u015fime k\u0131s\u0131tl\u0131 (`blocked`):** "
                        "Kendi taray\u0131c\u0131n\u0131zdan **Arama Sayfas\u0131n\u0131 Aktar** (.html/.har), manuel \u00fcr\u00fcn linki, CSV veya resmi API kullanabilirsiniz. "
                        "Di\u011fer pazaryeri sonu\u00e7lar\u0131 etkilenmez."
                    )
                with _tb_r:
                    if st.button(
                        "Trendyol Aktar\u0131m / CSV A\u00e7",
                        width="stretch",
                        key="v4_open_ty_panel_btn",
                    ):
                        st.session_state["v4_ty_panel_open"] = True

    _ty_panel_expanded = bool(
        st.session_state.get("v4_ty_panel_open", False)
        or _ty_blocked_banner
        or st.session_state.get("v4_ty_manual_queue")
    )
    with st.expander(
        "Trendyol Me\u015fru Veri Giri\u015fi: Arama Sayfas\u0131n\u0131 Aktar, Manuel Link, Elle Form, CSV & Resmi API",
        expanded=_ty_panel_expanded,
    ):
        _ty_t0, _ty_t1, _ty_t2, _ty_t3, _ty_t4 = st.tabs([
            "Arama Sayfas\u0131n\u0131 Aktar",
            "Manuel \u00dcr\u00fcn Linki (JSON-LD)",
            "Elle \u00dcr\u00fcn Ekle",
            "CSV \u0130\u00e7e Aktar",
            "Resmi Sat\u0131c\u0131 API",
        ])

        with _ty_t0:
            st.markdown(
                "**3 Ad\u0131mda Trendyol Arama Sayfas\u0131n\u0131 Aktar (Kendi Taray\u0131c\u0131n\u0131zdan):**\n"
                "1. Kendi Chrome taray\u0131c\u0131n\u0131zda [trendyol.com](https://www.trendyol.com) \u00fczerinde aramak istedi\u011finiz \u00fcr\u00fcn\u00fc a\u00e7\u0131n ve \u00fcr\u00fcnlerin listelendi\u011fini g\u00f6r\u00fcn.\n"
                "2. Sayfay\u0131 kaydedin (`Ctrl+S` \u2192 *Web Sayfas\u0131, Yaln\u0131zca HTML*) **veya** sayfa kayna\u011f\u0131n\u0131 (`Ctrl+U` \u2192 `Ctrl+A` \u2192 `Ctrl+C`) / Chrome DevTools `.har` dosyas\u0131n\u0131 al\u0131n.\n"
                "3. A\u015fa\u011f\u0131dan dosyan\u0131z\u0131 y\u00fckleyin ya da metin kutusuna yap\u0131\u015ft\u0131r\u0131p **Sayfay\u0131 Ayr\u0131\u015ft\u0131r ve Aktar** butonuna t\u0131klay\u0131n."
            )
            _imp_c1, _imp_c2 = st.columns([1.4, 1.6])
            with _imp_c1:
                _ty_page_file = st.file_uploader(
                    "Kaydedilen Trendyol Sayfas\u0131 (.html, .htm, .har)",
                    type=["html", "htm", "har"],
                    key="v4_ty_page_uploader",
                )
            with _imp_c2:
                _ty_page_paste = st.text_area(
                    "Veya Sayfa Kayna\u011f\u0131n\u0131 / HAR JSON'u Yap\u0131\u015ft\u0131r",
                    height=105,
                    placeholder="<!DOCTYPE html>... veya HAR JSON...",
                    key="v4_ty_page_paste",
                )
            if st.button("Sayfay\u0131 Ayr\u0131\u015ft\u0131r ve Aktar", type="primary", key="v4_ty_page_parse_btn"):
                _src_payload = _ty_page_file.getvalue() if _ty_page_file is not None else (_ty_page_paste or "")
                _src_name = _ty_page_file.name if _ty_page_file is not None else "pasted.html"
                _pres = parse_trendyol_saved_page(_src_payload, filename=_src_name)
                if _pres["status"] == "ok":
                    _added_imp = _merge_trendyol_items_into_discovery(
                        _pres["items"],
                        _kw_default="Trendyol Aktar\u0131m",
                        _source_msg=f"Trendyol (aktar\u0131m) \u00b7 {_pres['imported_at']}",
                    )
                    st.success(
                        f"Trendyol (aktar\u0131m) ba\u015far\u0131l\u0131: {_pres['message']} | "
                        f"Havuza yeni eklenen: +{_added_imp} | Zaman: {_pres['imported_at']}"
                    )
                    st.rerun()
                elif _pres["status"] == "blocked":
                    st.error(f"Engel Sayfas\u0131 Tespit Edildi: {_pres['message']}")
                elif _pres["status"] in ("empty", "parse_error"):
                    st.warning(_pres["message"])
                else:
                    st.error(_pres["message"])

        with _ty_t1:
            st.caption(
                "Bir veya birden fazla Trendyol \u00fcr\u00fcn linki yap\u0131\u015ft\u0131r\u0131n (her sat\u0131ra 1 link). "
                "Sayfa izin veriyorsa JSON-LD'den fiyat/puan/yorum d\u00fc\u015f\u00fck h\u0131zda \u00e7ekilir; 403 al\u0131n\u0131rsa elle tamamlama formu a\u00e7\u0131l\u0131r."
            )
            _ty_links_raw = st.text_area(
                "Trendyol \u00dcr\u00fcn Linkleri",
                height=90,
                placeholder="https://www.trendyol.com/marka/urun-adi-p-123456789",
                key="v4_ty_manual_links_txt",
            )
            if st.button("Linkleri Kontrol Et (JSON-LD)", type="primary", key="v4_ty_check_links_btn"):
                _u_list = [ln.strip() for ln in (_ty_links_raw or "").splitlines() if ln.strip()]
                if not _u_list:
                    st.warning("En az 1 Trendyol \u00fcr\u00fcn linki girin.")
                else:
                    with st.spinner("Trendyol \u00fcr\u00fcn linkleri d\u00fc\u015f\u00fck h\u0131zda kontrol ediliyor..."):
                        _lres = fetch_trendyol_product_urls(_u_list)
                    _added_pool = _merge_trendyol_items_into_discovery(_lres["items"])
                    _fallback_items = _lres["manual_needed"] + _lres["errors"]
                    if _fallback_items:
                        st.session_state["v4_ty_manual_queue"] = _fallback_items
                    else:
                        st.session_state.pop("v4_ty_manual_queue", None)
                    if _added_pool > 0:
                        st.success(f"+{_added_pool} Trendyol \u00fcr\u00fcn\u00fc ke\u015fif havuzuna eklendi.")
                    if _fallback_items:
                        st.warning(
                            f"{len(_fallback_items)} \u00fcr\u00fcn otomatik \u00e7ekilemedi ({_lres['message']}). "
                            "Bilgilerini a\u015fa\u011f\u0131daki formdan elle girebilirsiniz."
                        )
                    if _added_pool > 0 and not _fallback_items:
                        st.rerun()

            _mq = st.session_state.get("v4_ty_manual_queue") or []
            if _mq:
                st.divider()
                st.markdown("**Otomatik \u00c7ekilemeyen Linkler \u2014 Bilgileri Elle Tamamla**")
                _mq_first = _mq[0]
                st.caption(f"Kalan: {len(_mq)} link | Neden: {_mq_first.get('reason', '')}")
                with st.form("v4_ty_fallback_manual_form"):
                    _fb_name = st.text_input("\u00dcr\u00fcn Ad\u0131", value=_mq_first.get("suggested_name", ""))
                    _fb_url = st.text_input("\u00dcr\u00fcn Linki", value=_mq_first.get("url", ""))
                    _fbc1, _fbc2, _fbc3, _fbc4 = st.columns(4)
                    with _fbc1:
                        _fb_price = st.number_input("Fiyat (TL)", min_value=0.0, value=0.0, step=10.0)
                    with _fbc2:
                        _fb_rating = st.number_input("Puan (0-5)", min_value=0.0, max_value=5.0, value=0.0, step=0.1)
                    with _fbc3:
                        _fb_revs = st.number_input("Yorum Say\u0131s\u0131", min_value=0, value=0, step=10)
                    with _fbc4:
                        _fb_seller = st.text_input("Sat\u0131c\u0131", value="")
                    _fb_sub1, _fb_sub2 = st.columns([2, 1])
                    with _fb_sub1:
                        _fb_save = st.form_submit_button("Bilgileri Kaydet ve Havuza Ekle", type="primary", width="stretch")
                    with _fb_sub2:
                        _fb_skip = st.form_submit_button("Bu Linki Atla", width="stretch")

                    if _fb_save:
                        if _fb_name.strip() and _fb_url.strip():
                            _it = build_manual_trendyol_item(
                                name=_fb_name.strip(),
                                url=_fb_url.strip(),
                                price=_fb_price if _fb_price > 0 else None,
                                rating=_fb_rating if _fb_rating > 0 else None,
                                review_count=int(_fb_revs),
                                seller=_fb_seller.strip(),
                            )
                            _merge_trendyol_items_into_discovery([_it])
                            st.session_state["v4_ty_manual_queue"] = _mq[1:]
                            st.success("Trendyol \u00fcr\u00fcn\u00fc elle eklendi.")
                            st.rerun()
                        else:
                            st.warning("\u00dcr\u00fcn ad\u0131 ve linki zorunludur.")
                    elif _fb_skip:
                        st.session_state["v4_ty_manual_queue"] = _mq[1:]
                        st.rerun()

        with _ty_t2:
            with st.form("v4_ty_direct_manual_form", clear_on_submit=True):
                _mc1, _mc2 = st.columns(2)
                with _mc1:
                    _m_name = st.text_input("\u00dcr\u00fcn Ad\u0131", placeholder="\u00d6rn: C Vitamini Serum 30 ml")
                with _mc2:
                    _m_url = st.text_input("Trendyol \u00dcr\u00fcn Linki", placeholder="https://www.trendyol.com/...")
                _mc3, _mc4, _mc5, _mc6 = st.columns(4)
                with _mc3:
                    _m_price = st.number_input("Fiyat (TL)", min_value=0.0, value=0.0, step=10.0)
                with _mc4:
                    _m_rating = st.number_input("Puan (0-5)", min_value=0.0, max_value=5.0, value=0.0, step=0.1)
                with _mc5:
                    _m_revs = st.number_input("Yorum Say\u0131s\u0131", min_value=0, value=0, step=10)
                with _mc6:
                    _m_seller = st.text_input("Sat\u0131c\u0131 / Ma\u011faza", placeholder="\u00d6rn: Resmi Ma\u011faza")
                _m_also_db = st.checkbox("Veritaban\u0131na da takibe ekle", value=False)
                if st.form_submit_button("Trendyol \u00dcr\u00fcn\u00fcn\u00fc Ekle", type="primary", width="stretch"):
                    if _m_name.strip() and _m_url.strip():
                        _m_item = build_manual_trendyol_item(
                            name=_m_name.strip(),
                            url=_m_url.strip(),
                            price=_m_price if _m_price > 0 else None,
                            rating=_m_rating if _m_rating > 0 else None,
                            review_count=int(_m_revs),
                            seller=_m_seller.strip(),
                        )
                        _merge_trendyol_items_into_discovery([_m_item])
                        if _m_also_db:
                            try:
                                _npid = add_product("Trendyol", _m_item["name"], _m_item["seller"], _m_item["url"], False)
                                if _npid and _m_item["price"]:
                                    insert_price_snapshot(_npid, float(_m_item["price"]), True)
                            except Exception:
                                pass
                        st.success("Trendyol \u00fcr\u00fcn\u00fc ke\u015fif havuzuna eklendi.")
                        st.rerun()
                    else:
                        st.warning("\u00dcr\u00fcn ad\u0131 ve linki zorunludur.")

        with _ty_t3:
            _csv_c1, _csv_c2 = st.columns([2.2, 1.2])
            with _csv_c1:
                _csv_file = st.file_uploader(
                    "Trendyol CSV Dosyas\u0131 Y\u00fckle",
                    type=["csv"],
                    help="S\u00fctunlar: urun_adi, url, fiyat, puan, yorum_sayisi, satici (virg\u00fcl veya noktal\u0131 virg\u00fcl ayr\u0131ml\u0131).",
                    key="v4_ty_csv_uploader",
                )
            with _csv_c2:
                st.download_button(
                    "\u00d6rnek CSV \u015eablonu \u0130ndir",
                    data=get_trendyol_csv_template().encode("utf-8-sig"),
                    file_name="marjmetrik_trendyol_sablon.csv",
                    mime="text/csv",
                    width="stretch",
                    key="v4_ty_csv_tpl_btn",
                )
            if _csv_file is not None:
                _csv_df, _csv_warns = parse_trendyol_csv(_csv_file.getvalue())
                for _cw in _csv_warns[:5]:
                    st.warning(_cw)
                if not _csv_df.empty:
                    st.dataframe(_csv_df[["name", "seller", "price", "rating", "review_count", "url"]], width="stretch", hide_index=True)
                    _cb1, _cb2 = st.columns(2)
                    with _cb1:
                        if st.button(
                            f"CSV'deki {len(_csv_df)} \u00dcr\u00fcn\u00fc Ke\u015fif Havuzuna Ekle",
                            type="primary",
                            width="stretch",
                            key="v4_ty_csv_merge_btn",
                        ):
                            _n_add = _merge_trendyol_items_into_discovery(_csv_df.to_dict(orient="records"), _kw_default="Trendyol CSV")
                            st.success(f"+{_n_add} Trendyol \u00fcr\u00fcn\u00fc ke\u015fif havuzuna eklendi.")
                            st.rerun()
                    with _cb2:
                        if st.button(
                            f"CSV'deki {len(_csv_df)} \u00dcr\u00fcn\u00fc Veritaban\u0131na Kaydet",
                            width="stretch",
                            key="v4_ty_csv_db_btn",
                        ):
                            _db_ok, _db_skip = 0, 0
                            for _, _cr in _csv_df.iterrows():
                                try:
                                    _cpid = add_product("Trendyol", _cr["name"], _cr["seller"], _cr["url"], False)
                                    if _cpid and pd.notna(_cr["price"]):
                                        insert_price_snapshot(_cpid, float(_cr["price"]), True)
                                    _db_ok += 1
                                except Exception:
                                    _db_skip += 1
                            st.success(f"+{_db_ok} \u00fcr\u00fcn kaydedildi" + (f" ({_db_skip} atland\u0131)." if _db_skip else "."))
                            if _db_ok > 0:
                                st.rerun()

        with _ty_t4:
            _ty_api = TrendyolPartnerAPIAdapter.from_env()
            _ty_api_st = _ty_api.get_status()
            if _ty_api_st["status"] == "not_configured":
                st.info(
                    f"**Durum: `not_configured`** \u2014 {_ty_api_st['message']}\n\n"
                    "Resmi entegrasyonu etkinle\u015ftirmek i\u00e7in `.env` dosyas\u0131na `TRENDYOL_SUPPLIER_ID`, "
                    "`TRENDYOL_API_KEY` ve `TRENDYOL_API_SECRET` de\u011ferlerini ekleyip uygulamay\u0131 yeniden ba\u015flat\u0131n."
                )
            else:
                st.success(f"**Durum: `ok`** \u2014 {_ty_api_st['message']}")

    if not _disc_payload:
        st.info(
            "Ba\u015flamak i\u00e7in yukar\u0131ya bir anahtar kelime yaz\u0131p **Pazar\u0131 Tara** butonuna t\u0131klay\u0131n veya "
            "**Trendyol Me\u015fru Veri Giri\u015fi** panelinden manuel link / CSV y\u00fckleyin."
        )
    else:
        _raw_disc_df = _disc_payload.get("results_df", pd.DataFrame())
        if _raw_disc_df is None or _raw_disc_df.empty:
            if _all_blocked:
                st.warning(
                    "Se\u00e7ili t\u00fcm platformlar eri\u015fime k\u0131s\u0131tl\u0131 (`blocked`). "
                    "Bulut sunucu IP'si WAF taraf\u0131ndan k\u0131s\u0131tland\u0131; taray\u0131c\u0131n\u0131zdan kaydetti\u011finiz `.html`/`.har` dosyas\u0131n\u0131 "
                    "yukar\u0131daki **Arama Sayfas\u0131n\u0131 Aktar** veya **CSV \u0130\u00e7e Aktar** sekmesinden y\u00fckleyebilir ya da yerelde \u00e7al\u0131\u015ft\u0131rabilirsiniz."
                )
            elif _all_empty:
                st.info(
                    "Se\u00e7ili pazaryerlerinde bu anahtar kelime i\u00e7in e\u015fle\u015fen \u00fcr\u00fcn bulunamad\u0131 (`empty`). Daha genel bir arama terimi deneyin."
                )
            else:
                st.info(
                    "Otomatik taramadan \u00fcr\u00fcn d\u00f6nmedi. Yukar\u0131daki **Trendyol Me\u015fru Veri Giri\u015fi** panelinden "
                    "arama sayfas\u0131 aktar\u0131m\u0131, manuel link veya CSV ekleyebilir ya da Amazon TR / N11 / Hepsiburada se\u00e7eneklerini deneyebilirsiniz."
                )
        else:
            _existing_urls = products_df["product_url"].dropna().tolist() if not products_df.empty else []
            _disc_df = mark_tracked_products(_raw_disc_df, _existing_urls)
            _mkt_sum = summarize_market(_disc_df)
            _mkt_opp = compute_opportunity_score(_disc_df)

            _dt1, _dt2, _dt3 = st.tabs([
                "Pazar \u00d6zeti & Grafikler",
                "\u00dcr\u00fcn Listesi & Takibe Al",
                "Platform Kar\u015f\u0131la\u015ft\u0131rmas\u0131",
            ])

            with _dt1:
                _dk1, _dk2, _dk3, _dk4 = st.columns(4)
                _dk1.metric(
                    "Pazar F\u0131rsat Skoru",
                    f"{_mkt_opp['score']} / 100",
                    delta=_mkt_opp["label"],
                    delta_color="off",
                )
                _med_p_txt = f"\u20ba{_mkt_sum['median_price']:,.2f}" if _mkt_sum["median_price"] is not None else "-"
                _iqr_txt = (
                    f"Bant: \u20ba{_mkt_sum['q1_price']:,.0f} - \u20ba{_mkt_sum['q3_price']:,.0f}"
                    if (_mkt_sum["q1_price"] is not None and _mkt_sum["q3_price"] is not None)
                    else "Fiyat verisi s\u0131n\u0131rl\u0131"
                )
                _dk2.metric("Medyan Fiyat", _med_p_txt, delta=_iqr_txt, delta_color="off")
                _avg_r_txt = f"{_mkt_sum['avg_rating']:.2f} / 5" if _mkt_sum["avg_rating"] is not None else "-"
                _dk3.metric(
                    "Ort. Puan",
                    _avg_r_txt,
                    delta=f"{_mkt_sum['total_products']} \u00fcr\u00fcn ({_mkt_sum['sponsored_count']} sponsorlu)",
                    delta_color="off",
                )
                _med_rev_txt = f"Medyan: {_mkt_sum['median_reviews']} yorum" if _mkt_sum["median_reviews"] is not None else "Medyan: -"
                _dk4.metric(
                    "Toplam Yorum Hacmi",
                    f"{_mkt_sum['total_reviews']:,}".replace(",", "."),
                    delta=_med_rev_txt,
                    delta_color="off",
                )

                with st.container(border=True):
                    st.markdown("**F\u0131rsat Skoru Bile\u015fenleri**")
                    _ob1, _ob2, _ob3 = st.columns(3)
                    _ob1.progress(min(1.0, _mkt_opp["demand_score"] / 40.0), text=f"Talep G\u00fcc\u00fc: {_mkt_opp['demand_score']:.1f} / 40")
                    _ob2.progress(min(1.0, _mkt_opp["entry_score"] / 35.0), text=f"Giri\u015f Kolayl\u0131\u011f\u0131: {_mkt_opp['entry_score']:.1f} / 35")
                    _ob3.progress(min(1.0, _mkt_opp["quality_gap_score"] / 25.0), text=f"Kalite & Fiyat A\u00e7\u0131\u011f\u0131: {_mkt_opp['quality_gap_score']:.1f} / 25")
                    for _rsn in _mkt_opp["reasons"]:
                        st.markdown(f"- {_rsn}")

                _dg1, _dg2 = st.columns(2)
                with _dg1:
                    with st.container(border=True):
                        st.markdown("**Fiyat \u2013 Puan & Yorum Haritas\u0131**")
                        _sc_df = _disc_df.dropna(subset=["price", "rating"]).copy()
                        if len(_sc_df) >= 2:
                            _sc_df["balon"] = pd.to_numeric(_sc_df["review_count"], errors="coerce").fillna(10).clip(lower=5, upper=3000)
                            _color_col = "source_label" if ("source_label" in _sc_df.columns and _sc_df["source_label"].notna().any()) else "platform"
                            _fig_sc = px.scatter(
                                _sc_df,
                                x="price",
                                y="rating",
                                size="balon",
                                color=_color_col,
                                hover_name="name",
                                hover_data={"price": ":.2f", "rating": ":.2f", "review_count": True, "seller": True, "balon": False},
                                labels={"price": "Fiyat (TL)", "rating": "Puan", _color_col: "Kaynak"},
                                height=360,
                            )
                            _fig_sc.update_layout(margin=dict(l=10, r=10, t=15, b=10))
                            st.plotly_chart(_fig_sc, width="stretch")
                        else:
                            st.info("Da\u011f\u0131l\u0131m grafi\u011fi i\u00e7in hem fiyat hem puan i\u00e7eren en az 2 \u00fcr\u00fcn gerekir.")

                with _dg2:
                    with st.container(border=True):
                        st.markdown("**Fiyat Band\u0131 Da\u011f\u0131l\u0131m\u0131**")
                        _pr_df = _disc_df.dropna(subset=["price"]).copy()
                        if len(_pr_df) >= 2:
                            _h_color = "source_label" if ("source_label" in _pr_df.columns and _pr_df["source_label"].notna().any()) else "platform"
                            _fig_hist = px.histogram(
                                _pr_df,
                                x="price",
                                color=_h_color,
                                nbins=min(15, max(5, len(_pr_df) // 2)),
                                labels={"price": "Fiyat (TL)", "count": "\u00dcr\u00fcn Say\u0131s\u0131", _h_color: "Kaynak"},
                                height=360,
                            )
                            if _mkt_sum["median_price"] is not None:
                                _fig_hist.add_vline(
                                    x=_mkt_sum["median_price"],
                                    line_dash="dash",
                                    line_color="#10B981",
                                    annotation_text=f"Medyan: \u20ba{_mkt_sum['median_price']:,.0f}",
                                )
                            _fig_hist.update_layout(margin=dict(l=10, r=10, t=15, b=10), yaxis_title="\u00dcr\u00fcn Say\u0131s\u0131")
                            st.plotly_chart(_fig_hist, width="stretch")
                        else:
                            st.info("Fiyat histogram\u0131 i\u00e7in en az 2 fiyatl\u0131 \u00fcr\u00fcn gerekir.")

            with _dt2:
                _kw_tag = str(_disc_payload.get("keyword", "")).strip()
                _df1, _df2, _df3 = st.columns([1.4, 1.8, 1.1])
                _avail_plats = sorted(_disc_df["platform"].dropna().unique().tolist())
                with _df1:
                    _flt_plats = st.multiselect(
                        "Platform Filtresi",
                        _avail_plats,
                        default=_avail_plats,
                        key=f"v4_disc_flt_plats_{_kw_tag}",
                    )
                _valid_prices = _disc_df["price"].dropna()
                with _df2:
                    if len(_valid_prices) >= 2 and float(_valid_prices.min()) < float(_valid_prices.max()):
                        _p_min, _p_max = float(_valid_prices.min()), float(_valid_prices.max())
                        _flt_price = st.slider(
                            "Fiyat Aral\u0131\u011f\u0131 (TL)",
                            min_value=float(int(_p_min)),
                            max_value=float(int(_p_max) + 1),
                            value=(float(int(_p_min)), float(int(_p_max) + 1)),
                            key=f"v4_disc_flt_price_{_kw_tag}",
                        )
                    else:
                        _flt_price = None
                with _df3:
                    _hide_spon = st.checkbox("Sponsorlu gizle", value=False, key=f"v4_disc_hide_spon_{_kw_tag}")

                _view_df = _disc_df[_disc_df["platform"].isin(_flt_plats)].copy() if _flt_plats else _disc_df.copy()
                if _flt_price is not None:
                    _view_df = _view_df[
                        _view_df["price"].isna()
                        | ((_view_df["price"] >= _flt_price[0]) & (_view_df["price"] <= _flt_price[1]))
                    ]
                if _hide_spon:
                    _view_df = _view_df[~_view_df["is_sponsored"].fillna(False).astype(bool)]

                _src_labels = (
                    _view_df["source_label"].fillna(_view_df["platform"]).values
                    if "source_label" in _view_df.columns
                    else _view_df["platform"].values
                )
                _edit_src = pd.DataFrame({
                    "Se\u00e7": [False] * len(_view_df),
                    "Kaynak": _src_labels,
                    "Platform": _view_df["platform"].values,
                    "S\u0131ra": _view_df["rank"].values,
                    "\u00dcr\u00fcn Ad\u0131": _view_df["name"].values,
                    "Sat\u0131c\u0131": _view_df["seller"].fillna("").values,
                    "Fiyat (TL)": _view_df["price"].values,
                    "\u0130ndirimsiz (TL)": _view_df["original_price"].values if "original_price" in _view_df.columns else [None] * len(_view_df),
                    "Puan": _view_df["rating"].values,
                    "Yorum": _view_df["review_count"].values,
                    "Sponsorlu": _view_df["is_sponsored"].values,
                    "Durum": ["Takipte" if _t else "Yeni" for _t in _view_df["tracked"].values],
                    "Link": _view_df["url"].values,
                })
                st.caption(f"G\u00f6sterilen: **{len(_view_df)}** / {len(_disc_df)} tekille\u015ftirilmi\u015f \u00fcr\u00fcn")

                _edited_df = st.data_editor(
                    _edit_src,
                    width="stretch",
                    hide_index=True,
                    disabled=[c for c in _edit_src.columns if c != "Se\u00e7"],
                    column_config={
                        "Se\u00e7": st.column_config.CheckboxColumn("Se\u00e7", default=False, width="small"),
                        "Platform": None,
                        "S\u0131ra": st.column_config.NumberColumn("#", format="%d", width="small"),
                        "Fiyat (TL)": st.column_config.NumberColumn("Fiyat", format="\u20ba%.2f"),
                        "\u0130ndirimsiz (TL)": st.column_config.NumberColumn("\u0130ndirimsiz", format="\u20ba%.2f"),
                        "Puan": st.column_config.NumberColumn("Puan", format="%.2f"),
                        "Yorum": st.column_config.NumberColumn("Yorum", format="%d"),
                        "Sponsorlu": st.column_config.CheckboxColumn("Reklam", width="small"),
                        "Link": st.column_config.LinkColumn("\u00dcr\u00fcn Linki", display_text="A\u00e7"),
                    },
                    key=f"v4_disc_editor_{_kw_tag}",
                )

                _sel_rows = _edited_df[_edited_df["Se\u00e7"] == True]
                with st.container(border=True):
                    _ac1, _ac2, _ac3, _ac4 = st.columns([1.6, 1.2, 1.4, 1.1])
                    with _ac1:
                        _auto_coll = st.text_input(
                            "Koleksiyon Etiketi",
                            value=_kw_tag.title(),
                            placeholder="Bo\u015f b\u0131rak\u0131l\u0131rsa etiketsiz eklenir",
                            key=f"v4_disc_coll_input_{_kw_tag}",
                        )
                    with _ac2:
                        _save_init_price = st.checkbox(
                            "\u0130lk fiyat\u0131 ge\u00e7mi\u015fe yaz",
                            value=True,
                            key="v4_disc_save_price",
                        )
                    with _ac3:
                        _add_btn_lbl = (
                            f"Se\u00e7ili {len(_sel_rows)} \u00dcr\u00fcn\u00fc Takibe Al"
                            if len(_sel_rows) > 0
                            else "Se\u00e7ili \u00dcr\u00fcnleri Takibe Al"
                        )
                        if st.button(
                            _add_btn_lbl,
                            type="primary",
                            width="stretch",
                            disabled=len(_sel_rows) == 0,
                            key="v4_disc_add_selected",
                        ):
                            _added_cnt, _skip_cnt = 0, 0
                            for _, _sr in _sel_rows.iterrows():
                                if _sr["Durum"] == "Takipte":
                                    _skip_cnt += 1
                                    continue
                                try:
                                    _new_pid = add_product(
                                        _sr["Platform"],
                                        _sr["\u00dcr\u00fcn Ad\u0131"],
                                        _sr["Sat\u0131c\u0131"],
                                        _sr["Link"],
                                        False,
                                    )
                                    if _new_pid:
                                        if (_auto_coll or "").strip():
                                            save_collection(_new_pid, _auto_coll.strip())
                                        if _save_init_price and pd.notna(_sr["Fiyat (TL)"]):
                                            insert_price_snapshot(_new_pid, float(_sr["Fiyat (TL)"]), True)
                                    _added_cnt += 1
                                except Exception:
                                    _skip_cnt += 1
                            if _added_cnt > 0:
                                st.success(
                                    f"+{_added_cnt} \u00fcr\u00fcn takibe al\u0131nd\u0131"
                                    + (f" ({_skip_cnt} zaten kay\u0131tl\u0131/atland\u0131)." if _skip_cnt else ".")
                                )
                                st.rerun()
                            else:
                                st.info("Se\u00e7ilen \u00fcr\u00fcnler zaten veritaban\u0131nda kay\u0131tl\u0131.")
                    with _ac4:
                        _dbuf = io.BytesIO()
                        with pd.ExcelWriter(_dbuf, engine="openpyxl") as _dw:
                            _edit_src.drop(columns=["Se\u00e7"]).to_excel(_dw, index=False, sheet_name="Pazar_Kesfi")
                        st.download_button(
                            "Excel \u0130ndir (.xlsx)",
                            data=_dbuf.getvalue(),
                            file_name=f"marjmetrik_kesif_{_disc_payload.get('keyword', 'pazar').replace(' ', '_')[:25]}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            width="stretch",
                            key="v4_disc_xlsx",
                        )

            with _dt3:
                _comp_df = build_platform_comparison(_disc_df)
                if not _comp_df.empty:
                    with st.container(border=True):
                        st.dataframe(
                            _comp_df,
                            width="stretch",
                            hide_index=True,
                            column_config={
                                "Medyan Fiyat (TL)": st.column_config.NumberColumn("Medyan Fiyat", format="\u20ba%.2f"),
                                "En D\u00fc\u015f\u00fck (TL)": st.column_config.NumberColumn("En D\u00fc\u015f\u00fck", format="\u20ba%.2f"),
                                "En Y\u00fcksek (TL)": st.column_config.NumberColumn("En Y\u00fcksek", format="\u20ba%.2f"),
                                "Ort. Puan": st.column_config.NumberColumn("Ort. Puan", format="%.2f"),
                            },
                        )
                    if len(_comp_df) >= 2 and _comp_df["Medyan Fiyat (TL)"].notna().any():
                        _pc_l, _pc_r = st.columns(2)
                        with _pc_l:
                            _fig_mp = px.bar(
                                _comp_df.dropna(subset=["Medyan Fiyat (TL)"]),
                                x="Platform",
                                y="Medyan Fiyat (TL)",
                                color="Platform",
                                title="Platform Bazl\u0131 Medyan Fiyat (TL)",
                                height=320,
                            )
                            _fig_mp.update_layout(showlegend=False, margin=dict(l=10, r=10, t=40, b=10))
                            st.plotly_chart(_fig_mp, width="stretch")
                        with _pc_r:
                            _fig_mr = px.bar(
                                _comp_df,
                                x="Platform",
                                y="Toplam Yorum",
                                color="Platform",
                                title="Platform Bazl\u0131 Yorum Hacmi",
                                height=320,
                            )
                            _fig_mr.update_layout(showlegend=False, margin=dict(l=10, r=10, t=40, b=10))
                            st.plotly_chart(_fig_mr, width="stretch")
                else:
                    st.info("Platform kar\u015f\u0131la\u015ft\u0131rmas\u0131 i\u00e7in yeterli veri yok.")

elif _active_page == "Liderlik Tablosu" and _render_extension_onboarding_gate("leaderboard"):
    pass

elif products_df.empty:
    st.info("Hen\u00fcz \u00fcr\u00fcn yok. Sol men\u00fcdeki '+ Yeni \u00dcr\u00fcn Ekle' b\u00f6l\u00fcm\u00fcnden veya 'Pazar Ke\u015ffi' sayfas\u0131ndan ilk \u00fcr\u00fcnlerini ekleyebilirsin.")
else:
    # === TERMINATOR_V3_OPS_BAR (KOMPAKT TEK SATIR) ===
    _all_products_df = products_df.copy()
    _coll_map = load_collections()
    _existing_colls = sorted({v for v in _coll_map.values() if v})
    _coll_opts = ["T\u00fcm Koleksiyonlar"] + _existing_colls + (["Etiketsiz"] if _existing_colls else [])

    _active_coll = st.session_state.get("v3_coll_filter", "T\u00fcm Koleksiyonlar")
    if _active_coll not in _coll_opts:
        _active_coll = "T\u00fcm Koleksiyonlar"

    if _active_coll != "T\u00fcm Koleksiyonlar":
        if _active_coll == "Etiketsiz":
            _keep_ids = [int(pid) for pid in products_df["product_id"] if str(int(pid)) not in _coll_map]
        else:
            _keep_ids = [int(pid) for pid in products_df["product_id"] if _coll_map.get(str(int(pid))) == _active_coll]
        if _keep_ids:
            products_df = products_df[products_df["product_id"].isin(_keep_ids)].copy()
            reviews_df = reviews_df[reviews_df["product_id"].isin(_keep_ids)].copy() if not reviews_df.empty else reviews_df
            questions_df = questions_df[questions_df["product_id"].isin(_keep_ids)].copy() if not questions_df.empty else questions_df
            all_prices_df = all_prices_df[all_prices_df["product_id"].isin(_keep_ids)].copy() if not all_prices_df.empty else all_prices_df

    summary_df = build_summary_table(products_df, all_prices_df, reviews_df, questions_df)

    # Son 24 saat hareketlerini hesapla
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
                    _changes_24h.append(f"**{_nm}**: {_p_old:.2f} TL \u2192 {_p_new:.2f} TL ({_pct:+.1f}%)")
                _s_old = 1 if (pd.isna(_grp["in_stock"].iloc[-2]) or bool(_grp["in_stock"].iloc[-2])) else 0
                _s_new = 1 if (pd.isna(_grp["in_stock"].iloc[-1]) or bool(_grp["in_stock"].iloc[-1])) else 0
                if _s_old == 1 and _s_new == 0:
                    _changes_24h.append(f"**{_nm}**: Stok t\u00fckendi")
                elif _s_old == 0 and _s_new == 1:
                    _changes_24h.append(f"**{_nm}**: Tekrar sto\u011fa girdi")

    if not reviews_df.empty and "scraped_at" in reviews_df.columns:
        _r24 = reviews_df.copy()
        _r24["scraped_at"] = pd.to_datetime(_r24["scraped_at"], errors="coerce")
        _r24_neg = _r24[(_r24["scraped_at"] >= _cutoff_24h) & (_r24["rating"] <= 2)]
        if len(_r24_neg) > 0:
            _changes_24h.append(f"Son 24 saatte **{len(_r24_neg)} yeni olumsuz yorum (1-2 puan)** tespit edildi.")

    # Kompakt Tek Satir Kontrol Bari
    _bar1, _bar2, _bar3 = st.columns([2.4, 1.1, 1.3])
    with _bar1:
        st.selectbox(
            "Koleksiyon",
            _coll_opts,
            index=_coll_opts.index(_active_coll),
            key="v3_coll_filter",
            label_visibility="collapsed",
        )
    with _bar2:
        with st.popover("Koleksiyon Ata", width="stretch"):
            _tag_prod = st.selectbox("\u00dcr\u00fcn", _all_products_df["product_name"].tolist(), key="v3_tag_prod")
            _tag_pid = int(_all_products_df[_all_products_df["product_name"] == _tag_prod]["product_id"].iloc[0])
            _tag_val = st.text_input(
                "Koleksiyon Ad\u0131",
                value=_coll_map.get(str(_tag_pid), ""),
                placeholder="\u00d6rn: Kulakl\u0131k, Kozmetik",
                key="v3_tag_val",
            )
            if st.button("Kaydet", type="primary", key="v3_tag_save", width="stretch"):
                save_collection(_tag_pid, _tag_val)
                st.rerun()
    with _bar3:
        _chg_label = f"Son 24 Saat ({len(_changes_24h)} Hareket)" if _changes_24h else "Son 24 Saat (Sakin)"
        with st.popover(_chg_label, width="stretch"):
            if _changes_24h:
                for _chg in _changes_24h[:12]:
                    st.markdown(f"- {_chg}")
            else:
                st.caption("Son 24 saatte fiyat, stok veya kritik yorum de\u011fi\u015fikli\u011fi yok.")

    if _active_page == "Liderlik Tablosu":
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
            _risk_metin = f"Olumsuz yorumlar\u0131n %{_risk_oran:.0f}'i ({_risk_adet} adet) bu ba\u015fl\u0131kta toplan\u0131yor."
        else:
            _risk_baslik = "D\u00fc\u015f\u00fck \u015eikayet Riski"
            _risk_metin = "Takip edilen \u00fcr\u00fcnlerde \u015fu an kritik seviyede olumsuz yorum k\u00fcmesi yok."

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
                    _konum_metin = f"Medyan fiyat {_med_fiyat:.2f} TL ({len(_fiyat_s)} aktif \u00fcr\u00fcn)."
            else:
                _konum_baslik = f"Pazar Ortalamas\u0131: {_ort_fiyat:.2f} TL"
                _konum_metin = f"Medyan fiyat {_med_fiyat:.2f} TL ({len(_fiyat_s)} aktif \u00fcr\u00fcn)."
        else:
            _konum_baslik = "Pazar Fiyat\u0131 Hesaplanmad\u0131"
            _konum_metin = "Fiyat konumunu g\u00f6rmek i\u00e7in \u00fcr\u00fcn taramas\u0131 yapmal\u0131s\u0131n."

        st.markdown(
            f"""
            <div class="exec-grid">
                <div class="exec-card opp"><div class="exec-tag">01 &middot; F\u0131rsat &amp; Stok</div><div class="exec-title">{_html.escape(str(_firsat_baslik))}</div><div class="exec-desc">{_html.escape(str(_firsat_metin))}</div></div>
                <div class="exec-card risk"><div class="exec-tag">02 &middot; \u015eikayet Riski</div><div class="exec-title">{_html.escape(str(_risk_baslik))}</div><div class="exec-desc">{_html.escape(str(_risk_metin))}</div></div>
                <div class="exec-card pos"><div class="exec-tag">03 &middot; Pazar Konumu</div><div class="exec-title">{_html.escape(str(_konum_baslik))}</div><div class="exec-desc">{_html.escape(str(_konum_metin))}</div></div>
            </div>
            """,
            unsafe_allow_html=True,
        )


    # ==================== SEKME 1: LIDERLIK TABLOSU ====================
    if _active_page == "Liderlik Tablosu":
        l1, l2, l3, l4 = st.columns(4)
        fiyatli = summary_df.dropna(subset=["G\u00fcncel Fiyat (TL)"])
        puanli = summary_df.dropna(subset=["Ort. Puan"])
        wilsonli = summary_df.dropna(subset=["Wilson Skoru (%)"])
        yorumlu = summary_df[summary_df["Yorum"] > 0]

        if not fiyatli.empty:
            en_ucuz = fiyatli.loc[fiyatli["G\u00fcncel Fiyat (TL)"].idxmin()]
            l1.metric("En Uygun Fiyat", f"\u20ba{en_ucuz['G\u00fcncel Fiyat (TL)']:,.2f}", delta=short_label(en_ucuz["\u00dcr\u00fcn Ad\u0131"], 22), delta_color="off")
        if not wilsonli.empty:
            en_guvenilir = wilsonli.loc[wilsonli["Wilson Skoru (%)"].idxmax()]
            l2.metric("Wilson Lideri", f"%{en_guvenilir['Wilson Skoru (%)']:.1f}", delta=short_label(en_guvenilir["\u00dcr\u00fcn Ad\u0131"], 22), delta_color="off", help="Yorum say\u0131s\u0131n\u0131 da hesaba katan g\u00fcvenilirlik puan\u0131d\u0131r.")
        if not puanli.empty:
            en_yuksek = puanli.loc[puanli["Ort. Puan"].idxmax()]
            l3.metric("En Y\u00fcksek Puan", f"{en_yuksek['Ort. Puan']:.2f} / 5", delta=short_label(en_yuksek["\u00dcr\u00fcn Ad\u0131"], 22), delta_color="off")
        if not yorumlu.empty:
            en_temiz = yorumlu.loc[yorumlu["\u015eikayet (%)"].idxmin()]
            l4.metric("En D\u00fc\u015f\u00fck \u015eikayet", f"%{en_temiz['\u015eikayet (%)']:.1f}", delta=short_label(en_temiz["\u00dcr\u00fcn Ad\u0131"], 22), delta_color="off")

        with st.container(border=True):
            # === TERMINATOR_V3_QUICK_FILTER (TEK SATIR ARAC CUBUGU) ===
            _tb1, _tb2, _tb3, _tb4 = st.columns([2.0, 1.5, 1.3, 1.5])
            with _tb1:
                _q_search = st.text_input(
                    "Ara",
                    placeholder="\u00dcr\u00fcn veya sat\u0131c\u0131 ara...",
                    key="v3_lead_search",
                    label_visibility="collapsed",
                )
            with _tb2:
                _avail_plats = sorted(summary_df["Platform"].dropna().astype(str).unique().tolist())
                _plat_sel = st.selectbox(
                    "Platform",
                    options=["T\u00fcm Platformlar"] + _avail_plats,
                    key="v4_lead_plat_one",
                    label_visibility="collapsed",
                )
            with _tb3:
                _chip = st.selectbox(
                    "Durum",
                    [
                        "T\u00fcm Durumlar",
                        "Sto\u011fu Bitenler",
                        "Fiyat\u0131 D\u00fc\u015fenler",
                        "Y\u00fcksek \u015eikayet (%20+)",
                        "Benim \u00dcr\u00fcn\u00fcm",
                    ],
                    key="v3_lead_chip",
                    label_visibility="collapsed",
                )
            with _tb4:
                sirala = st.selectbox(
                    "S\u0131ralama",
                    [
                        "Wilson Skoru (Lider)",
                        "En Ucuzdan Pahal\u0131ya",
                        "En Y\u00fcksek Puan",
                        "En D\u00fc\u015f\u00fck \u015eikayet",
                        "En \u00c7ok Yorum",
                        "En Y\u00fcksek Tahmini Ciro",
                    ],
                    key="v3_lead_sort",
                    label_visibility="collapsed",
                )

            lead_view = summary_df.drop(columns=["product_id", "Stok S\u00fcreklili\u011fi (%)", "Kargo Skoru (%)"]).copy()
            if sirala == "Wilson Skoru (Lider)":
                lead_view = lead_view.sort_values("Wilson Skoru (%)", ascending=False, na_position="last")
            elif sirala == "En Ucuzdan Pahal\u0131ya":
                lead_view = lead_view.sort_values("G\u00fcncel Fiyat (TL)", ascending=True, na_position="last")
            elif sirala == "En Y\u00fcksek Puan":
                lead_view = lead_view.sort_values("Ort. Puan", ascending=False, na_position="last")
            elif sirala == "En D\u00fc\u015f\u00fck \u015eikayet":
                lead_view = lead_view.sort_values("\u015eikayet (%)", ascending=True)
            else:
                lead_view = lead_view.sort_values("Yorum", ascending=False)

            if _q_search.strip():
                _q_low = _q_search.strip().lower()
                _mask_q = (
                    lead_view["\u00dcr\u00fcn Ad\u0131"].astype(str).str.lower().str.contains(_q_low, regex=False, na=False)
                    | lead_view["Sat\u0131c\u0131"].astype(str).str.lower().str.contains(_q_low, regex=False, na=False)
                )
                lead_view = lead_view[_mask_q]

            if _plat_sel and _plat_sel != "T\u00fcm Platformlar":
                lead_view = lead_view[lead_view["Platform"].astype(str) == _plat_sel]

            if _chip == "Sto\u011fu Bitenler":
                lead_view = lead_view[lead_view["Stok"].astype(str).str.contains("T\u00fckendi|Yok|D\u0131\u015f\u0131", case=False, na=False)]
            elif _chip == "Fiyat\u0131 D\u00fc\u015fenler":
                _z_num = pd.to_numeric(lead_view["Z-Skoru"], errors="coerce")
                lead_view = lead_view[
                    lead_view["Fiyat Durumu"].astype(str).str.contains("D\u00fc\u015f\u00fc\u015f|F\u0131rsat|\u0130ndirim|Dip|Ucuz", case=False, na=False)
                    | (_z_num <= -1.0)
                ]
            elif _chip == "Y\u00fcksek \u015eikayet (%20+)":
                lead_view = lead_view[pd.to_numeric(lead_view["\u015eikayet (%)"], errors="coerce") >= 20.0]
            elif _chip == "Benim \u00dcr\u00fcn\u00fcm":
                lead_view = lead_view[lead_view["T\u00fcr"].astype(str).str.contains("Benim", case=False, na=False)]

            st.caption(f"G\u00f6sterilen: **{len(lead_view)}** / {len(summary_df)} \u00fcr\u00fcn")

            st.dataframe(
                lead_view,
                width="stretch",
                hide_index=True,
                column_config={
                    "G\u00fcncel Fiyat (TL)": st.column_config.NumberColumn("Fiyat", format="\u20ba%.2f"),
                    "Tahm. Ayl\u0131k Sat\u0131\u015f": st.column_config.NumberColumn("Tahm. Sat\u0131\u015f/Ay", format="%d adet"),
                    "Tahm. Ayl\u0131k Ciro (TL)": st.column_config.NumberColumn("Tahm. Ciro/Ay", format="\u20ba%.0f"),
                    "Volatilite (CV%)": st.column_config.NumberColumn("Volatilite", format="%.1f%%"),
                    "Ort. Puan": st.column_config.ProgressColumn("Ort. Puan", min_value=0.0, max_value=5.0, format="%.2f"),
                    "Wilson Skoru (%)": st.column_config.ProgressColumn("Wilson Skoru", min_value=0.0, max_value=100.0, format="%.1f%%"),
                    "\u015eikayet (%)": st.column_config.ProgressColumn("\u015eikayet", min_value=0.0, max_value=100.0, format="%.1f%%"),
                },
            )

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
                file_name=f"marjmetrik_pazar_analiz_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )
        with dl_c2:
            st.download_button(
                "\U0001f4e5 Liderlik Tablosu \u0130ndir (.csv)",
                data=csv_bytes,
                file_name=f"marjmetrik_liderlik_tablosu_{datetime.now().strftime('%Y%m%d')}.csv",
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
            if st.button("\U0001f4be Benim \u00dcr\u00fcn\u00fcm Olarak Kaydet", width="stretch", key="btn_save_my_prod"):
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
    elif _active_page == "\u0130statistik & Pazar Haritas\u0131":
        # v4_lab_subtabs
        import plotly.express as _px_v3
        from analytics import extract_ngrams, build_campaign_heatmap, build_sentiment_trend
        _lt1, _lt2, _lt3, _lt4, _lt5 = st.tabs([
            "Konumland\u0131rma Matrisi",
            "Sat\u0131\u015f & Ciro Tahmini",
            "\u015eikayet Madencili\u011fi",
            "Kampanya & Trend",
            "\u0130leri Hipotez Testleri",
        ])

        with _lt1:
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
                st.plotly_chart(_fig_mat, width="stretch")

                _q_counts = _mat_df["Stratejik B\u00f6lge"].value_counts()
                _qc1, _qc2, _qc3, _qc4 = st.columns(4)
                _qc1.metric("\U0001f31f Y\u0131ld\u0131zlar", int(_q_counts.get("\U0001f31f Y\u0131ld\u0131zlar (Uygun + Y\u00fcksek Puan)", 0)))
                _qc2.metric("\U0001f451 Premium Liderler", int(_q_counts.get("\U0001f451 Premium Liderler", 0)))
                _qc3.metric("\U0001f3af F\u0131rsat Hedefleri", int(_q_counts.get("\U0001f3af F\u0131rsat Hedefleri (Pahal\u0131 + Zay\u0131f)", 0)))
                _qc4.metric("\u26a0\ufe0f Riskli B\u00f6lge", int(_q_counts.get("\u26a0\ufe0f Riskli B\u00f6lge (Ucuz + D\u00fc\u015f\u00fck Puan)", 0)))
            else:
                st.info("Pazar konumland\u0131rma matrisi i\u00e7in en az 2 \u00fcr\u00fcn\u00fcn hem fiyat hem puan verisi olmal\u0131d\u0131r.")


        with _lt2:
            # === V4_SALES_ESTIMATOR_TAB ===
            st.subheader("Tahmini Ayl\u0131k Sat\u0131\u015f & Pazar Ciro Modeli")
            st.caption("Yorum ak\u0131\u015f h\u0131z\u0131 (review velocity) ve se\u00e7ili kategori yorum/sat\u0131\u015f d\u00f6n\u00fc\u015f\u00fcm oran\u0131na g\u00f6re g\u00fcven aral\u0131kl\u0131 pazar hacmi tahmini.")

            _sc1, _sc2 = st.columns([2, 3])
            with _sc1:
                _rev_rate_pct = st.slider(
                    "Kategori Yorum / Sat\u0131\u015f Oran\u0131 (%)",
                    min_value=1.5,
                    max_value=8.0,
                    value=3.5,
                    step=0.5,
                    help="T\u00fcrkiye e-ticaret ortalamas\u0131: Kozmetik/Tekstil %3-4, Elektronik %2-3. Oran d\u00fc\u015ft\u00fck\u00e7e tahmini sat\u0131\u015f hacmi artar.",
                    key="v4_rev_rate_slider",
                )
            with _sc2:
                st.info(f"Model varsay\u0131m\u0131: Her **1 yorum \u2248 {100.0 / _rev_rate_pct:.0f} sat\u0131\u015f** (Alt/\u00dcst g\u00fcven band\u0131 otomatik hesaplan\u0131r).")

            _s_rows = []
            for _, _pr in products_df.iterrows():
                _pid = int(_pr["product_id"])
                _pr_revs = reviews_df[reviews_df["product_id"] == _pid] if not reviews_df.empty else pd.DataFrame()
                _pr_sum = summary_df[summary_df["product_id"] == _pid]
                _cur_p = float(_pr_sum["G\u00fcncel Fiyat (TL)"].iloc[0]) if (not _pr_sum.empty and pd.notna(_pr_sum["G\u00fcncel Fiyat (TL)"].iloc[0])) else None
                _e = estimate_monthly_sales(_pr_revs, _cur_p, review_rate=_rev_rate_pct / 100.0)
                if _e["monthly_sales"] is not None:
                    _s_rows.append({
                        "\u00dcr\u00fcn": short_label(str(_pr["product_name"]), 34),
                        "Platform": _pr["platform"],
                        "Fiyat (TL)": _cur_p,
                        "Ayl\u0131k Yorum H\u0131z\u0131": _e["monthly_reviews"],
                        "Tahm. Sat\u0131\u015f (Adet)": _e["monthly_sales"],
                        "Sat\u0131\u015f Band\u0131 (Alt-\u00dcst)": _e["band_str"],
                        "Tahm. Ciro (TL)": _e["monthly_revenue"] or 0.0,
                        "Ciro Alt": _e["rev_low"] or 0.0,
                        "Ciro \u00dcst": _e["rev_high"] or 0.0,
                        "G\u00fcven": _e["confidence"],
                    })

            if _s_rows:
                _est_df = pd.DataFrame(_s_rows).sort_values("Tahm. Ciro (TL)", ascending=False)
                _tot_sales = int(_est_df["Tahm. Sat\u0131\u015f (Adet)"].sum())
                _tot_rev = float(_est_df["Tahm. Ciro (TL)"].sum())
                _top_prod = _est_df.iloc[0]

                _ek1, _ek2, _ek3 = st.columns(3)
                _ek1.metric("Toplam Pazar Hacmi (Ay)", f"{_tot_sales:,} adet".replace(",", "."))
                _ek2.metric("Toplam Pazar Cirosu (Ay)", f"\u20ba{_tot_rev:,.0f}".replace(",", "."))
                _ek3.metric("Ciro Lideri", f"\u20ba{_top_prod['Tahm. Ciro (TL)']:,.0f}".replace(",", "."), delta=str(_top_prod["\u00dcr\u00fcn"])[:24], delta_color="off")

                _est_plot = _est_df.head(12).sort_values("Tahm. Ciro (TL)", ascending=True).copy()
                _est_plot["err_plus"] = (_est_plot["Ciro \u00dcst"] - _est_plot["Tahm. Ciro (TL)"]).clip(lower=0)
                _est_plot["err_minus"] = (_est_plot["Tahm. Ciro (TL)"] - _est_plot["Ciro Alt"]).clip(lower=0)

                _fig_rev = _px_v3.bar(
                    _est_plot,
                    x="Tahm. Ciro (TL)",
                    y="\u00dcr\u00fcn",
                    color="Platform",
                    orientation="h",
                    error_x="err_plus",
                    error_x_minus="err_minus",
                    hover_data=["Tahm. Sat\u0131\u015f (Adet)", "Sat\u0131\u015f Band\u0131 (Alt-\u00dcst)", "G\u00fcven"],
                    height=400,
                )
                _fig_rev.update_layout(xaxis_title="Tahmini Ayl\u0131k Ciro (TL)", yaxis_title="", margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(_fig_rev, width="stretch")

                st.dataframe(
                    _est_df.drop(columns=["Ciro Alt", "Ciro \u00dcst"]),
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "Fiyat (TL)": st.column_config.NumberColumn("Fiyat", format="\u20ba%.2f"),
                        "Tahm. Sat\u0131\u015f (Adet)": st.column_config.NumberColumn("Tahm. Sat\u0131\u015f/Ay", format="%d adet"),
                        "Tahm. Ciro (TL)": st.column_config.NumberColumn("Tahm. Ciro/Ay", format="\u20ba%.0f"),
                    },
                )
            else:
                st.info("Sat\u0131\u015f ve ciro tahmini i\u00e7in en az bir \u00fcr\u00fcn\u00fcn yorum verisi bulunmal\u0131d\u0131r.")

        with _lt3:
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
                        st.plotly_chart(_fig_ng, width="stretch")
                    else:
                        st.info("Tekrarlayan belirgin bir \u015fikayet kal\u0131b\u0131 bulunamad\u0131.")
                else:
                    st.info("K\u00f6k neden madencili\u011fi i\u00e7in bu kapsamda en az 2 olumsuz yorum (1-3\u2b50) gerekir.")
            else:
                st.info("Hen\u00fcz yorum verisi yok.")


        with _lt4:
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
                    st.plotly_chart(_fig_hm, width="stretch")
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
                    st.plotly_chart(_fig_st, width="stretch")
                else:
                    st.info("Duygu trendi i\u00e7in yorum verisi gerekir.")

        # ==================== SEKME 3: TEKİL ÜRÜN, BOLLİNGER & S&C ====================

        with _lt5:
            st.subheader("İstatistiksel Laboratuvar & Görsel Pazar Haritası")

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



    elif _active_page == "Tekil \u00dcr\u00fcn & S&C":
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
            st.subheader("Fiyat Trendi & Bollinger Bantları (±2σ)")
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
            st.subheader("Şikayet Kategorileri (1-3 ⭐)")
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
        st.subheader("En Sık Geçen Yorum İfadeleri (N-Gram Analizi)")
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
        st.subheader(f"Müşteri Soruları & S&C Madenciliği ({len(prod_questions)} soru)")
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
        st.subheader("Kayıtlı Yorumlar")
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
    elif _active_page == "Rakip Kar\u015f\u0131la\u015ft\u0131rma & AI":
        _cmp_disc_pay = st.session_state.get("v4_discovery_res")
        _cmp_disc_df = _cmp_disc_pay.get("results_df") if isinstance(_cmp_disc_pay, dict) else None
        if isinstance(_cmp_disc_df, pd.DataFrame) and len(_cmp_disc_df) >= 2:
            with st.expander(
                f"Pazar Ke\u015ffi & Aktar\u0131m Havuzu H\u0131zl\u0131 K\u0131yaslama ({len(_cmp_disc_df)} \u00fcr\u00fcn \u2014 Trendyol aktar\u0131m/CSV dahil)",
                expanded=False,
            ):
                _pool_labels = [
                    f"[{r.get('source_label') or r['platform']}] {str(r['name'])[:58]} (\u20ba{r['price']:.2f})"
                    if pd.notna(r.get("price"))
                    else f"[{r.get('source_label') or r['platform']}] {str(r['name'])[:58]}"
                    for _, r in _cmp_disc_df.iterrows()
                ]
                _ps1, _ps2 = st.columns(2)
                with _ps1:
                    _pa_idx = st.selectbox("Havuzdan 1. \u00dcr\u00fcn", range(len(_pool_labels)), format_func=lambda i: _pool_labels[i], index=0, key="v4_pool_cmp_a")
                with _ps2:
                    _pb_idx = st.selectbox("Havuzdan 2. \u00dcr\u00fcn", range(len(_pool_labels)), format_func=lambda i: _pool_labels[i], index=min(1, len(_pool_labels) - 1), key="v4_pool_cmp_b")
                _ra = _cmp_disc_df.iloc[_pa_idx]
                _rb = _cmp_disc_df.iloc[_pb_idx]
                _pk1, _pk2 = st.columns(2)
                for _col_w, _row_x, _other_x in [(_pk1, _ra, _rb), (_pk2, _rb, _ra)]:
                    with _col_w:
                        with st.container(border=True):
                            st.markdown(f"**{_row_x.get('source_label') or _row_x['platform']}** \u00b7 {_row_x['name']}")
                            _pm1, _pm2, _pm3 = st.columns(3)
                            _p_delta = None
                            if pd.notna(_row_x.get("price")) and pd.notna(_other_x.get("price")) and float(_other_x["price"]) > 0 and _col_w is _pk2:
                                _p_delta = f"{((float(_row_x['price']) - float(_other_x['price'])) / float(_other_x['price'])) * 100:+.1f}%"
                            _pm1.metric("Fiyat", f"\u20ba{float(_row_x['price']):,.2f}" if pd.notna(_row_x.get("price")) else "-", delta=_p_delta)
                            _pm2.metric("Puan", f"{float(_row_x['rating']):.2f} \u2b50" if pd.notna(_row_x.get("rating")) else "-")
                            _pm3.metric("Yorum", f"{int(_row_x['review_count']):,}".replace(",", ".") if pd.notna(_row_x.get("review_count")) else "-")
                            if _row_x.get("imported_at"):
                                st.caption(f"Aktar\u0131m: {_row_x['imported_at']} | Sat\u0131c\u0131: {_row_x.get('seller') or '-'}")
                            st.markdown(f"[\u00dcr\u00fcn sayfas\u0131na git]({_row_x['url']})")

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

            st.subheader("Sayısal Kıyaslama")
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

            st.subheader("Şikayet Kategorileri Karşılaştırması")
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
            st.subheader("Yapay Zeka Rakip & Strateji Raporu")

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
                dosya_adi = f"marjmetrik_rakip_analiz_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"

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
                        aciklama = f"📊 MarjMetrik Analiz Raporu ({meta['tarih']})\n🟦 {meta['ad_a']} vs 🟧 {meta['ad_b']}"
                        ok = send_telegram_document(pdf_bytes, dosya_adi, aciklama)
                        if ok:
                            st.success("Grafikli PDF Telegram'a gönderildi!")
                        else:
                            st.error("PDF gönderilemedi, terminaldeki hatayı kontrol et.")

                with btn_col3:
                    if st.button("📲 Metni Telegram'a Gönder", width="stretch"):
                        baslik = (
                            f"🤖 MARJMETRİK AI RAKİP ANALİZ RAPORU ({meta['tarih']})\n"
                            f"🟦 {meta['ad_a']} vs 🟧 {meta['ad_b']}\n\n"
                        )
                        send_long_telegram_message(baslik + rapor_metni)
                        st.success("Rapor metni Telegram'a gönderildi!")

    # ==================== SEKME 5: ÜRÜN YÖNETİMİ ====================
    elif _active_page == "Fiyatland\u0131rma Motoru":
        # === V4_PRICING_ENGINE_PAGE ===
        from pricing_engine import (
            load_pricing_rules,
            save_pricing_rule,
            delete_pricing_rule,
            evaluate_pricing_rule,
        )

        st.subheader("Dinamik Fiyatland\u0131rma Kural Motoru")
        st.caption("Maliyet, komisyon ve minimum k\u00e2r marj\u0131 s\u0131n\u0131rlar\u0131n\u0131za g\u00f6re rakip fiyatlar\u0131na kar\u015f\u0131 otomatik fiyat \u00f6nerileri \u00fcretir.")

        _rules_map = load_pricing_rules()
        _pt1, _pt2 = st.tabs(["Aksiyon & \u00d6nerilen Fiyatlar", "Kural Tan\u0131mla / D\u00fczenle"])

        with _pt1:
            if _rules_map:
                _eval_rows = []
                _valid_pids = set(products_df["product_id"].astype(int).tolist())
                for _rpid_str, _rdict in _rules_map.items():
                    if int(_rpid_str) in _valid_pids:
                        _eval_rows.append(evaluate_pricing_rule(int(_rpid_str), _rdict, summary_df))

                if _eval_rows:
                    _eval_df = pd.DataFrame(_eval_rows)
                    _pk1, _pk2, _pk3, _pk4 = st.columns(4)
                    _pk1.metric("Aktif Kural", len(_eval_df))
                    _pk2.metric(
                        "Fiyat F\u0131rsat\u0131 / Art\u0131\u015f",
                        int(_eval_df["Aksiyon"].astype(str).str.contains("Art\u0131r", case=False, na=False).sum()),
                    )
                    _pk3.metric(
                        "Fiyat D\u00fc\u015f\u00fc\u015f \u00d6nerisi",
                        int(_eval_df["Aksiyon"].astype(str).str.contains("D\u00fc\u015f\u00fcr", case=False, na=False).sum()),
                    )
                    _pk4.metric(
                        "Ort. Tahmini Marj",
                        f"%{_eval_df['Net Marj (%)'].mean():.1f}",
                    )

                    with st.container(border=True):
                        st.dataframe(
                            _eval_df.drop(columns=["product_id"]),
                            width="stretch",
                            hide_index=True,
                            column_config={
                                "Mevcut Fiyat": st.column_config.NumberColumn("Mevcut", format="\u20ba%.2f"),
                                "En Ucuz Rakip": st.column_config.NumberColumn("En Ucuz Rakip", format="\u20ba%.2f"),
                                "Pazar Medyan\u0131": st.column_config.NumberColumn("Medyan", format="\u20ba%.2f"),
                                "Taban Fiyat": st.column_config.NumberColumn("Taban (Min.)", format="\u20ba%.2f"),
                                "\u00d6nerilen Fiyat": st.column_config.NumberColumn("\u00d6nerilen Fiyat", format="\u20ba%.2f"),
                                "Net K\u00e2r (TL)": st.column_config.NumberColumn("Net K\u00e2r", format="\u20ba%.2f"),
                                "Net Marj (%)": st.column_config.ProgressColumn("Net Marj", min_value=0.0, max_value=60.0, format="%.1f%%"),
                            },
                        )

                    from io import BytesIO as _BytesIO_P
                    _pbuf = _BytesIO_P()
                    with pd.ExcelWriter(_pbuf, engine="openpyxl") as _pw:
                        _eval_df.drop(columns=["product_id"]).to_excel(_pw, index=False, sheet_name="Onerilen_Fiyatlar")
                    st.download_button(
                        "\u00d6nerilen Fiyat Listesini \u0130ndir (.xlsx)",
                        data=_pbuf.getvalue(),
                        file_name="marjmetrik_onerilen_fiyatlar.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        width="stretch",
                    )
                else:
                    st.info("Se\u00e7ili koleksiyondaki \u00fcr\u00fcnler i\u00e7in hen\u00fcz kural tan\u0131mlanmad\u0131.")
            else:
                st.info("Hen\u00fcz fiyatland\u0131rma kural\u0131 yok. 'Kural Tan\u0131mla / D\u00fczenle' sekmesinden ilk kural\u0131n\u0131 ekle.")

        with _pt2:
            with st.container(border=True):
                _p_names = products_df["product_name"].tolist()
                _sel_pname = st.selectbox("Kural Uygulanacak \u00dcr\u00fcn", _p_names, key="v4_pr_prod")
                _sel_pid = int(products_df[products_df["product_name"] == _sel_pname]["product_id"].iloc[0])
                _existing = _rules_map.get(str(_sel_pid), {})

                _pc1, _pc2, _pc3, _pc4 = st.columns(4)
                with _pc1:
                    _r_cost = st.number_input("\u00dcr\u00fcn Maliyeti (TL)", min_value=0.0, value=float(_existing.get("cost", 200.0)), step=10.0, key=f"v4_pr_cost_{_sel_pid}")
                with _pc2:
                    _r_ship = st.number_input("Kargo & Paketleme (TL)", min_value=0.0, value=float(_existing.get("shipping", 55.0)), step=5.0, key=f"v4_pr_ship_{_sel_pid}")
                with _pc3:
                    _r_comm = st.number_input("Pazaryeri Komisyonu (%)", min_value=0.0, max_value=50.0, value=float(_existing.get("commission_pct", 18.0)), step=1.0, key=f"v4_pr_comm_{_sel_pid}")
                with _pc4:
                    _r_margin = st.number_input("Min. Net K\u00e2r Marj\u0131 (%)", min_value=1.0, max_value=55.0, value=float(_existing.get("min_margin_pct", 15.0)), step=1.0, key=f"v4_pr_margin_{_sel_pid}")

                _strat_opts = [
                    "En Ucuz Rakibin Alt\u0131nda Kal",
                    "En Ucuz Rakibi E\u015fitle",
                    "Pazar Medyan\u0131n\u0131 Hedefle",
                    "Premium Konum (Medyan \u00dcst\u00fc)",
                ]
                _cur_strat = _existing.get("strategy", _strat_opts[0])
                _strat_idx = _strat_opts.index(_cur_strat) if _cur_strat in _strat_opts else 0

                _ps1, _ps2, _ps3 = st.columns([2, 1, 1.5])
                with _ps1:
                    _r_strat = st.selectbox("Fiyatland\u0131rma Stratejisi", _strat_opts, index=_strat_idx, key=f"v4_pr_strat_{_sel_pid}")
                with _ps2:
                    if _r_strat == "En Ucuz Rakibin Alt\u0131nda Kal":
                        _r_delta = st.number_input("Rakip Alt\u0131 Fark (TL)", min_value=0.5, value=float(_existing.get("delta_tl", 1.0)), step=1.0, key=f"v4_pr_delta_{_sel_pid}")
                        _r_prem = float(_existing.get("premium_pct", 5.0))
                    elif _r_strat == "Premium Konum (Medyan \u00dcst\u00fc)":
                        _r_prem = st.number_input("Medyan \u00dcst\u00fc (%)", min_value=1.0, max_value=50.0, value=float(_existing.get("premium_pct", 5.0)), step=1.0, key=f"v4_pr_prem_{_sel_pid}")
                        _r_delta = float(_existing.get("delta_tl", 1.0))
                    else:
                        _r_delta = float(_existing.get("delta_tl", 1.0))
                        _r_prem = float(_existing.get("premium_pct", 5.0))
                with _ps3:
                    _r_oos_on = st.checkbox("Rakip T\u00fckenirse Zam Yap", value=bool(_existing.get("oos_boost_on", True)), key=f"v4_pr_oos_on_{_sel_pid}")
                    _r_oos_pct = st.number_input("Stok F\u0131rsat\u0131 Zamm\u0131 (%)", min_value=1.0, max_value=30.0, value=float(_existing.get("oos_boost_pct", 6.0)), step=1.0, disabled=not _r_oos_on, key=f"v4_pr_oos_pct_{_sel_pid}")

                _preview_rule = {
                    "cost": _r_cost,
                    "shipping": _r_ship,
                    "commission_pct": _r_comm,
                    "min_margin_pct": _r_margin,
                    "strategy": _r_strat,
                    "delta_tl": _r_delta,
                    "premium_pct": _r_prem,
                    "oos_boost_on": _r_oos_on,
                    "oos_boost_pct": _r_oos_pct,
                }
                _prev = evaluate_pricing_rule(_sel_pid, _preview_rule, summary_df)
                st.divider()
                _pr1, _pr2, _pr3, _pr4 = st.columns(4)
                _pr1.metric("Taban Fiyat (Min.)", f"\u20ba{_prev['Taban Fiyat']:,.2f}")
                _pr2.metric("\u00d6nerilen Fiyat", f"\u20ba{_prev['\u00d6nerilen Fiyat']:,.2f}")
                _pr3.metric("Tahmini Net K\u00e2r", f"\u20ba{_prev['Net K\u00e2r (TL)']:,.2f}", delta=f"%{_prev['Net Marj (%)']:.1f} marj", delta_color="off")
                _pr4.metric("Aksiyon", str(_prev["Aksiyon"]))
                st.caption(f"Gerek\u00e7e: {_prev['Gerek\u00e7e']}")

                _pb1, _pb2 = st.columns([2, 1])
                with _pb1:
                    if st.button("Kural\u0131 Kaydet", type="primary", width="stretch", key="v4_pr_save"):
                        save_pricing_rule(_sel_pid, _preview_rule)
                        st.success("Fiyatland\u0131rma kural\u0131 kaydedildi.")
                        st.rerun()
                with _pb2:
                    if str(_sel_pid) in _rules_map:
                        if st.button("Kural\u0131 Sil", width="stretch", key="v4_pr_del"):
                            delete_pricing_rule(_sel_pid)
                            st.rerun()

    elif _active_page == "\u00dcr\u00fcn Y\u00f6netimi":
        st.subheader("Kayıtlı Ürünleri Düzenle veya Sil")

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
            if st.button("\U0001f4e8 Telegram Test Alarm\u0131 G\u00f6nder", width="stretch", key="btn_test_tg"):
                ok_tg = send_telegram_message("\U0001f916 MarjMetrik 7/24 N\u00f6bet\u00e7i testi ba\u015far\u0131l\u0131! Ak\u0131ll\u0131 alarm ba\u011flant\u0131n aktif.")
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
