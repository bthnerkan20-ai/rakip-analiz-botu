import os
import requests
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def send_telegram_message(message: str) -> bool:
    """Telegram sohbetine metin mesajı gönderir."""
    if not BOT_TOKEN or not CHAT_ID:
        print("[MarjMetrik | TELEGRAM UYARI] .env içinde TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID eksik.")
        return False

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
    }
    try:
        resp = requests.post(url, data=payload, timeout=15)
        resp.raise_for_status()
        return True
    except Exception as e:
        print(f"[MarjMetrik | TELEGRAM MESAJ HATASI] {e}")
        return False


def send_telegram_document(file_bytes: bytes, filename: str, caption: str = "") -> bool:
    """Oluşturulan PDF dosyasını doğrudan Telegram sohbetine belge olarak gönderir."""
    if not BOT_TOKEN or not CHAT_ID:
        print("[MarjMetrik | TELEGRAM UYARI] .env içinde TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID eksik.")
        return False

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument"
    files = {"document": (filename, file_bytes, "application/pdf")}
    data = {"chat_id": CHAT_ID, "caption": caption[:1024]}
    try:
        resp = requests.post(url, data=data, files=files, timeout=30)
        resp.raise_for_status()
        return True
    except Exception as e:
        print(f"[MarjMetrik | TELEGRAM PDF HATASI] {e}")
        return False