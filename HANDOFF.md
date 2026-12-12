# MarjMetrik — Proje Devir ve Bağlam Dosyası (Handoff)

## 1. Ürün ve Teknik Mimari
- **Ürün Adı:** MarjMetrik
- **Slogan:** Çoklu Pazaryeri Fiyat, Kâr Marjı ve Rekabet İstihbaratı
- **Platform:** Python + Streamlit (`>=1.50.0`) tabanlı çoklu pazaryeri rekabet, kâr marjı ve müşteri istihbaratı platformu.
- **Desteklenen Pazaryerleri:** Trendyol (meşru akışlar: Arama Sayfası Aktarımı .html/.har, Manuel Link JSON-LD, Elle Form, CSV, Resmi Satıcı API iskeleti), Hepsiburada (yerel Chrome + bulut headless Chromium / HTTP JSON-LD fallback), Amazon TR, N11.
- **Ana Modüller:** `app.py`, `analytics.py`, `pricing_engine.py`, `market_discovery.py`, `trendyol_integration.py`, `alerts.py`, `scraper.py`, `main.py`, `notifier.py`.
- **GitHub Deposu:** `https://github.com/bthnerkan20-ai/rakip-analiz-botu.git`

## 2. Görsel Kimlik ve Arayüz Kararları
- **Tema Kimliği:** "Derin Gece & Zümrüt" (UI v6 Final) — koyu arduvaz-siyah yüzeyler (`#060A09` / `#0B1110`), zümrüt yeşili (`#10B981`) vurgular, `Plus Jakarta Sans` + `JetBrains Mono` tipografi, sade kurumsal başlıklar.
- **Yerleşim & Modernizasyon:** Sol menüde dikey sayfa navigasyonu, üstte sayfaya göre tutarlı sayaçlı kontrol barı, tüm widget'larda güncel Streamlit `width="stretch"` standardı (sıfır `use_container_width` uyarısı), taşmasız multiselect, sarılabilir sekme çubukları ve `marjmetrik_` ön ekli dışa aktarım dosyaları.

## 3. Tamamlanan V4 Sürüm Özellikleri (Yayına Hazır)
- **İstatistik & Yorum Motoru:** Fiyat anomalileri, Bollinger bantları, Wilson alt sınır skoru, N-Gram şikayet madenciliği, kampanya ısı haritası ve hipotez testleri.
- **Operasyonel Kolaylıklar:** Otomatik bilgi çekme (Auto-Fill), toplu link ekleme, koleksiyon/kategori filtreleme ve atama, son 24 saat değişim özeti, hızlı arama ve durum filtreleri.
- **V4 Adım 1 (Satış & Ciro Tahmini):** Yorum hızı ve kategori yorum/satış dönüşüm oranına dayalı güven aralıklı (alt–üst bant) aylık satış adedi ve ciro tahmini.
- **V4 Adım 2 (Dinamik Fiyatlandırma Kural Motoru):** Maliyet, kargo, komisyon ve minimum kâr marjına göre taban fiyat koruyan ve rakip fiyat/stok durumuna göre önerilen fiyat + aksiyon üreten `pricing_engine.py` ve ilgili sayfa.
- **V4 Adım 3 (Üretim Kalitesinde Pazar Keşfi & Meşru Trendyol Akışları):**
  - Paralel çoklu pazaryeri araması (`Amazon TR`, `Hepsiburada`, `N11`, `Trendyol`), 5xx/timeout backoff retry, 403/429 circuit breaker (retry yok), kısa süreli arama önbelleği ve N11 standart HTTP + JSON-LD `ItemList` + `lxml` DOM ayrıştırıcısı.
  - Trendyol meşru veri girişi (`trendyol_integration.py`): **Arama Sayfasını Aktar** (`.html/.htm/.har` + kaynak yapıştırma, `Trendyol (aktarım)` etiketi + aktarım zamanı), Manuel Ürün Linki (JSON-LD + 403 elle tamamlama), Elle Form, CSV İçe Aktarım & Şablon, Resmi Satıcı/Partner API iskeleti (`TrendyolPartnerAPIAdapter`).
- **V4 Adım 4 (UI v6 Son Cilası, Şifreli Giriş & Bulut Yayını Hazırlığı):**
  - Tüm `use_container_width=True` kullanımları `width="stretch"` standardına geçirildi; UI v6 sekme/başlık/tablo cilası tamamlandı.
  - **Şifreli Giriş (Auth Gate):** `st.secrets` veya `.env` (`APP_USERNAME` / `APP_PASSWORD` / `APP_ACCESS_KEY`) üzerinden `hmac.compare_digest` ile sabit zamanlı doğrulama, yetkisiz erişimde sol menü ve veritabanı akışını durdurma, geliştirme modunda opsiyonel bypass ve sol menüde güvenli **Çıkış Yap** butonu.
  - **Bulut Dağıtım Uyumluluğu:** `market_discovery.py` içinde Hepsiburada için 3 katmanlı bulut uyarlaması (yerel masaüstü Chrome → headless Chromium → standart HTTP + JSON-LD/DOM fallback), `requirements.txt`, `.env.example` ve `.streamlit/config.toml` güncellendi.
- **V4 Adım 5 & Marka Dönüşümü (MarjMetrik):**
  - `.gitignore` hassas dosyalar (`.env`, `.streamlit/secrets.toml`, `*.har`, `*.html`, `*.log`, `*.xlsx`, yerel DB dosyaları) için sertleştirildi; `git ls-files` temiz doğrulandı.
  - `README.md`, `app.py`, `main.py`, `notifier.py`, `docs/screenshots/README.md` ve logger/export çıktıları **MarjMetrik** markasına uyarlandı.

## 4. Yayın Öncesi Son Kontrol Listesi
1. Uygulamayı başlatıp (`streamlit run app.py`) `docs/screenshots/README.md` içindeki 5 ekran görüntüsünü `docs/screenshots/` klasörüne ekleyin.
2. `git add .` sonrası `git status` ile yalnızca proje dosyalarının eklendiğini teyit edip commit & push yapın.
3. Streamlit Community Cloud'da **Secrets** bölümüne `APP_USERNAME`, `APP_PASSWORD` ve API anahtarlarını tanımlayın.

## 5. GitHub Vitrini (About & Topics) Önerileri
- **About (TR):** MarjMetrik — Trendyol, Hepsiburada, Amazon TR ve N11 için çoklu pazaryeri fiyat, kâr marjı ve rekabet istihbaratı, pazar keşfi, dinamik fiyatlandırma motoru ve Gemini AI raporlaması platformu.
- **About (EN):** MarjMetrik — Multi-marketplace e-commerce pricing, profit margin & competitor intelligence platform (Trendyol, Hepsiburada, Amazon TR, N11) with market discovery, dynamic pricing rules, and Gemini AI insights.
- **Topics:** `marjmetrik`, `ecommerce-analytics`, `competitor-analysis`, `streamlit`, `python`, `trendyol`, `hepsiburada`, `amazon-tr`, `n11`, `dynamic-pricing`, `market-intelligence`, `nlp`, `gemini-ai`, `plotly`, `data-science`
