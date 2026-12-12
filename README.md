# MarjMetrik — Çoklu Pazaryeri Fiyat, Kâr Marjı ve Rekabet İstihbaratı

> **"Derin Gece & Zümrüt" (UI v6)** arayüzüyle **Trendyol, Hepsiburada, Amazon TR ve N11** için uçtan uca rakip takibi, anahtar kelimeyle pazar keşfi, istatistiksel fiyat/yorum madenciliği, aylık satış & ciro tahmini, dinamik fiyatlandırma motoru ve yapay zekâ strateji raporlaması platformu.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.50+-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![SQL Server](https://img.shields.io/badge/SQL%20Server-Database-CC2927?style=for-the-badge&logo=microsoftsqlserver&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Automation-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)
![SciPy](https://img.shields.io/badge/SciPy-Statistics-8CAAE6?style=for-the-badge&logo=scipy&logoColor=white)
![Plotly](https://img.shields.io/badge/Plotly-Interactive%20Charts-3F4F75?style=for-the-badge&logo=plotly&logoColor=white)
![Gemini AI](https://img.shields.io/badge/Google%20Gemini-AI%20Strategy-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)

---

## 🎯 Proje Özeti

**MarjMetrik**, e-ticaret satıcıları ve kategori yöneticileri için geliştirilmiş bir **çoklu pazaryeri fiyat, kâr marjı ve rekabet istihbaratı** platformudur. Tekil rakip URL'lerini düzenli aralıklarla takip etmenin ötesinde; anahtar kelime bazlı pazar röntgeni çıkarır, yorum hızından satış/ciro hacmi tahminler, kâr marjı korumalı fiyat önerileri üretir ve bulut dağıtımına uygun şifreli erişim kontrolü sunar.

---

## 🚀 Öne Çıkan Özellikler

### 1. Çoklu Pazaryeri Pazar Keşfi (`market_discovery.py`)
- **Paralel Arama Orkestrasyonu:** `Amazon TR`, `Hepsiburada`, `N11` ve `Trendyol` üzerinde platform bazlı 30 sn / toplam 45 sn zaman aşımı korumasıyla eşzamanlı arama.
- **Net Durum Yönetimi & Dayanıklılık:** Her platform sonucu standart `{status: ok | empty | blocked | parse_error | not_configured | error, message, items}` şemasında döner; `5xx`/timeout için üstel backoff retry, `403`/`429` için **retry olmadan devre kesici (Circuit Breaker)** ve 5 dakikalık arama önbelleği uygular.
- **0–100 Pazar Fırsat Skoru:** Talep gücü (yorum hacmi), giriş kolaylığı (baskın lider oranı & satıcı çeşitliliği) ve kalite açığına (`<4.4⭐` ürün payı) göre yorumlanabilir giriş skoru.
- **Hepsiburada Bulut Uyumluluğu:** 3 katmanlı çalışma modeli — yerelde masaüstü Chrome, bulutta konteyner güvenli headless Chromium, tarayıcı yoksa standart HTTP + JSON-LD/`lxml` DOM yedeği.
- **N11 Hızlı Ayrıştırıcı:** Standart HTTP + `application/ld+json` `ItemList` + `lxml` DOM yedekli ayrıştırma.

### 2. Meşru Trendyol Veri Akışları (`trendyol_integration.py`)
Erişim korumalarını aşmaya çalışmadan tamamen meşru veri girişi seçenekleri sunar:
- **Arama Sayfasını Aktar:** Kullanıcının kendi tarayıcısından kaydettiği `.html/.htm`, sayfa kaynağı metni veya `.har` dosyasını gömülü JSON / JSON-LD / DOM seçicileriyle ayrıştırır; engel sayfası tespiti, URL tekilleştirme, `Trendyol (aktarım)` etiketi ve aktarım zamanı kaydı yapar.
- **Manuel Ürün Linki (JSON-LD):** Düşük hız sınırı (`RateLimiter`) ve TTL önbellekle tekil ürün sayfalarından JSON-LD ayrıştırır; `403` yanıtında kullanıcıyı sessizce düşürmeden **elle tamamlama formuna** yönlendirir.
- **Elle Ürün Formu & CSV İçe Aktarım:** Örnek CSV şablonu indirme, Türkçe karakter/ondalık virgül desteği ve satır bazlı hata raporu.
- **Resmi Satıcı / Partner API İskeleti:** `.env` / `st.secrets` (`TRENDYOL_SUPPLIER_ID`, `TRENDYOL_API_KEY`, `TRENDYOL_API_SECRET`) üzerinden okunan `TrendyolPartnerAPIAdapter`; anahtar yoksa devre dışı kalarak `not_configured` döner.

### 3. Satış & Ciro Tahmini (V4 Adım 1 — `analytics.py`)
- Yorum akış hızı (*review velocity*) ve ayarlanabilir kategori yorum/satış dönüşüm oranına (`%1.5 – %8.0`) göre güven aralıklı (**alt–üst bant**) aylık satış adedi ve ciro tahmini üretir.

### 4. Dinamik Fiyatlandırma Kural Motoru (V4 Adım 2 — `pricing_engine.py`)
- Ürün maliyeti, kargo, pazaryeri komisyonu ve minimum net kâr marjına göre **taban fiyat koruması** (`compute_floor_price`) uygular.
- 4 strateji (*En Ucuz Rakibin Altında Kal*, *En Ucuz Rakibi Eşitle*, *Pazar Medyanını Hedefle*, *Premium Konum*) ve **stok dışı rakip fırsat zammı** ile önerilen fiyat, net kâr ve aksiyon rozeti üretir; `marjmetrik_onerilen_fiyatlar.xlsx` olarak dışa aktarır.

### 5. İstatistiksel Analiz, NLP, Gemini AI & 7/24 Alarmlar
- **İstatistik & Fiyat Anomalisi:** Z-skoru, Değişim Katsayısı ($CV\%$), sahte indirim tespiti, ±2σ Bollinger bantları, %95 Wilson alt sınır skoru, Mann-Whitney U, Ki-Kare ($\chi^2$) ve Spearman korelasyonu.
- **Türkçe NLP:** Stopword temizliğiyle 2'li/3'lü **N-Gram** şikayet madenciliği ve **Log-Odds Ratio** ayırt edici kelime analizi.
- **AI & Raporlama:** Google Gemini destekli karşılaştırmalı strateji + CRO önerileri, Matplotlib grafikli White-Label PDF (`marjmetrik_rakip_analiz_*.pdf`) ve 7/24 Telegram fiyat/stok/yorum krizi alarmları.

### 6. Şifreli Giriş, Bulut Eklenti Köprüsü & UI v6 Son Cilası (`app.py`, `chrome-extension/`)
- **Auth Gate:** `st.secrets` veya `.env` (`APP_USERNAME`, `APP_PASSWORD` / `APP_ACCESS_KEY`) üzerinden `hmac.compare_digest` ile sabit zamanlı doğrulama; yetkisiz erişimde sol menü ve veritabanı sorgularını durdurma, sol menüde güvenli **Çıkış Yap** butonu ve şifre tanımlı değilken geliştirme modu geçişi.
- **Chrome Eklentisi (Manifest V3) & Zorunlu Bulut Kurulum Kapısı:** Bulut veri merkezi IP engellerini (HTTP 403) aşmak için Trendyol, Hepsiburada, N11 ve Amazon TR sayfalarından gerçek tarayıcı DOM/JSON-LD verilerini toplayıp `marjmetrik.streamlit.app/?ext_import=1` üzerinden tek tıkla aktaran `chrome-extension/` paketi, anlık `.zip` indirme ve bulut ortamında otomatik algılamalı (`data-marjmetrik-ext`) kurulum kapısı.
- **UI v6 ("Derin Gece & Zümrüt"):** Güncel Streamlit `width="stretch"` standardı (sıfır deprecation uyarısı), taşmasız multiselect ve sarılabilir sekme çubukları.

---

## 🧩 Modüler Mimari

| Dosya | Sorumluluk |
| :--- | :--- |
| `app.py` | Auth Gate, bulut eklenti kurulum kapısı, UI v6 tema sistemi, 7 sayfalık Streamlit arayüzü, grafikler, Excel/PDF dışa aktarım |
| `chrome-extension/` | Manifest V3 tarayıcı eklentisi (`manifest.json`, `content.js`, `popup.html`, `popup.js`) — 4 pazaryerinden DOM veri çekimi ve tek tıkla aktarım |
| `market_discovery.py` | Paralel çoklu pazaryeri araması, N11/Amazon/Hepsiburada/Trendyol adaptörleri, Fırsat Skoru |
| `trendyol_integration.py` | Arama sayfası HTML/HAR aktarımı, manuel link JSON-LD, CSV import, Circuit Breaker, Partner API iskeleti |
| `pricing_engine.py` | Taban fiyat formülü, net kâr/marj hesabı, 4 fiyatlandırma stratejisi ve stok dışı fırsat motoru |
| `analytics.py` | Z-skoru, Bollinger bantları, Wilson skoru, hipotez testleri, N-Gram, Log-Odds, aylık satış tahmini |
| `scraper.py` | Takip listesindeki ürünler için fiyat, stok, yorum ve S&C çekme adaptörleri |
| `main.py` | 7/24 zamanlanmış takip döngüsü, veritabanı senkronizasyonu ve Telegram alarm tetikleyici |
| `alerts.py` | Alarm eşikleri, alarm geçmişi (`alarm_gecmisi.json`) ve koleksiyon yönetimi |
| `notifier.py` | Telegram metin ve PDF belge gönderim istemcisi |
| `schema.sql` | Microsoft SQL Server veritabanı şeması (`Products`, `PriceHistory`, `Reviews`, `Questions`) |
| `test_trendyol_integration.py` | Fiyat/puan normalizasyonu, 403 circuit breaker, HTML/HAR aktarım, CSV ve bulut fallback birim testleri |

---

## 📸 Ekran Görüntüleri

> Ekran görüntülerini [`docs/screenshots/`](docs/screenshots/README.md) rehberindeki isimlerle eklediğinizde aşağıdaki vitrin otomatik olarak görünecektir.

| Şifreli Giriş (Auth Gate) | Anahtar Kelime ile Pazar Keşfi |
| :---: | :---: |
| ![Giriş Ekranı](docs/screenshots/01-giris-ekrani.png) | ![Pazar Keşfi](docs/screenshots/02-pazar-kesfi.png) |

| Dinamik Fiyatlandırma Motoru | Rakip Karşılaştırma & AI |
| :---: | :---: |
| ![Dinamik Fiyatlandırma](docs/screenshots/03-dinamik-fiyatlandirma.png) | ![Rakip Karşılaştırma](docs/screenshots/04-rakip-karsilastirma.png) |

<p align="center">
  <img src="docs/screenshots/05-istatistik-pazar-haritasi.png" alt="İstatistik ve Pazar Haritası" width="82%" />
</p>

---

## ⚙️ Yerel Kurulum ve Çalıştırma

### 1. Repoyu klonlayın ve bağımlılıkları kurun
```bash
git clone https://github.com/bthnerkan20-ai/rakip-analiz-botu.git
cd rakip-analiz-botu
pip install -r requirements.txt
playwright install chromium
```

### 2. Veritabanı ve ortam değişkenlerini hazırlayın
1. Microsoft SQL Server üzerinde [`schema.sql`](schema.sql) betiğini çalıştırarak `RakipAnalizDb` veritabanını oluşturun.
2. `.env.example` dosyasını `.env` olarak kopyalayıp kendi anahtarlarınızı girin:
   ```bash
   cp .env.example .env
   ```
   *(Yerel geliştirme için `APP_PASSWORD` boş bırakılabilir; canlı ortamda mutlaka güçlü bir şifre tanımlayın.)*

### 3. Uygulamayı başlatın ve testleri çalıştırın
```bash
streamlit run app.py
```
Birim testlerini çalıştırmak için:
```bash
python test_trendyol_integration.py
```

---

## ☁️ Streamlit Community Cloud Yayını & Secrets Rehberi

1. Repoyu GitHub'a gönderin (`.gitignore` sayesinde `.env`, `*.har`, `*.log`, `secrets.toml` ve yerel durum dosyaları hariç tutulur).
2. [share.streamlit.io](https://share.streamlit.io) üzerinden yeni uygulama oluşturun ve ana dosya olarak **`app.py`** seçin.
3. **Advanced settings → Secrets** alanına aşağıdaki TOML şablonunu kendi değerlerinizle yapıştırın:
   ```toml
   APP_USERNAME = "admin"
   APP_PASSWORD = "GucluBirSifreBelirleyin!"
   GEMINI_API_KEY = "AIzaSy..."
   TELEGRAM_BOT_TOKEN = "..."
   TELEGRAM_CHAT_ID = "..."

   # Opsiyonel: Resmi Trendyol Satıcı API
   TRENDYOL_SUPPLIER_ID = ""
   TRENDYOL_API_KEY = ""
   TRENDYOL_API_SECRET = ""
   ```
4. **Bulut Notları:**
   - Uygulama `app.py` içinde yerel `localhost` SQL Server bağlantı dizesini kullanır; bulut ortamında uzak bir SQL Server erişimi veya bulut DB bağlantı dizesi gerekir.
   - Bulut konteynerinde masaüstü Chrome yoksa `market_discovery.py` içindeki Hepsiburada akışı otomatik olarak headless Chromium veya HTTP/JSON-LD yedeğine geçer; Trendyol verileri ise **Arama Sayfasını Aktar**, **CSV** veya **Resmi Satıcı API** üzerinden sorunsuz işlenir.
