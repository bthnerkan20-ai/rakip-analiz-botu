import json
import os
from datetime import datetime

CONFIG_PATH = "alert_config.json"
HISTORY_PATH = "alarm_gecmisi.json"

DEFAULT_CONFIG = {
    "price_drop_pct": 5.0,
    "price_rise_pct": 10.0,
    "crisis_min_neg": 2,
    "notify_stock": True,
    "notify_price": True,
    "notify_zscore": True,
    "notify_crisis": True,
}


def load_alert_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_alert_config(cfg: dict):
    merged = DEFAULT_CONFIG.copy()
    merged.update(cfg)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)


def load_alert_history() -> list:
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def log_alert(alert_type: str, product_name: str, platform: str, message: str):
    hist = load_alert_history()
    hist.insert(0, {
        "tarih": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "tip": alert_type,
        "platform": platform,
        "urun": product_name,
        "mesaj": message,
    })
    hist = hist[:100]
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False, indent=2)
