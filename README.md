# 📊 E-Ticaret Rakip & Müşteri Yorumu İstihbarat Platformu

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![SQL Server](https://img.shields.io/badge/SQL%20Server-Database-CC2927?style=for-the-badge&logo=microsoftsqlserver&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Scraping-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)
![SciPy](https://img.shields.io/badge/SciPy-Statistics-8CAAE6?style=for-the-badge&logo=scipy&logoColor=white)
![Gemini AI](https://img.shields.io/badge/Google%20Gemini-AI%20Reporting-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)

Trendyol ve Hepsiburada üzerindeki ürünlerin **fiyat, stok, müşteri yorumları ve satıcı soru-cevap (S&C)** verilerini otomatik toplayan; **istatistiksel hipotez testleri, anomali tespiti, interaktif Plotly görselleştirmeleri ve Gemini AI strateji raporlaması** sunan uçtan uca bir veri bilimi ve rekabet analizi uygulamasıdır.

## 🚀 Öne Çıkan Özellikler

### 1. Çoklu Platform Veri Toplama & Alarm Sistemi
* **Trendyol & Hepsiburada Desteği:** Playwright ve platform API'leri üzerinden fiyat, stok durumu (`Stokta / Tükendi`), müşteri yorumları ve soru-cevap kayıtlarını toplar.
* **İlişkisel Veritabanı (Microsoft SQL Server):** `Products`, `PriceHistory`, `Reviews` ve `Questions` tablolarında tekrar kayıtları engelleyerek tarihsel veri biriktirir.
* **Anlık Telegram Bildirimleri:** Fiyat düşüşlerinde (sahte indirim / gerçek fırsat etiketiyle), rakip stoğu tükendiğinde veya tekrar stoğa girdiğinde anında bildirim gönderir.

### 2. İstatistiksel Analiz & Doğal Dil İşleme (NLP)
* **Fiyat Anomalisi & Sahte İndirim Tespiti:** Z-skoru, Değişim Katsayısı ($CV\%$) ve hareketli ortalama ±2$\sigma$ Bollinger bantlarıyla gerçek indirimleri ve zam-sonrası-indirim taktiklerini ayrıştırır.
* **Wilson Alt Sınır Skoru (%95 Güven Aralığı):** Az yorumlu 5 yıldızlı ürünlerin çok yorumlu güçlü rakipleri yanıltıcı biçimde geçmesini engelleyen güvenilir sıralama skoru.
* **İkili Hipotez Testleri:** Ürünler arası puan farkı için **Mann-Whitney U testi**, şikayet kategorisi dağılımları için **Ki-Kare ($\chi^2$) testi** ve kategori geneli fiyat–kalite ilişkisi için **Spearman korelasyonu**.
* **Türkçe Metin Madenciliği:** Stopword temizliğiyle 2'li/3'lü **N-Gram** kalıp çıkarımı ve iki rakibin ayırt edici şikayet kelimelerini kıyaslayan **Log-Odds Ratio** analizi.

### 3. İnteraktif Panel & Yapay Zeka Raporlama
* **Plotly Görselleştirmeleri:** 4 kadranlı Pazar Konumlandırma Haritası (Bubble Chart), 5 eksenli Rakip Radar Grafiği, Şikayet Isı Haritası (Heatmap), Kutu (Box) ve Keman (Violin) grafikleri.
* **Gemini AI Strateji & S&C Raporu:** İki rakibin yorumlarından aksiyon alınabilir satış stratejisi, müşteri sorularından ise dönüşüm artırıcı (CRO) ürün açıklaması/görsel önerileri üretir.
* **Kurumsal Grafikli PDF & Telegram Belge Gönderimi:** 1. sayfasında sayısal özet ve Matplotlib grafikleri, 2. sayfasında AI strateji raporu bulunan PDF çıktısını tek tıkla indirir veya doğrudan Telegram'a belge olarak gönderir.

---

## 🛠️ Teknoloji Yığını

| Katman | Teknolojiler |
| :--- | :--- |
| **Programlama & Veri** | Python 3.11+, Pandas, NumPy, SciPy |
| **Veri Kazıma (Scraping)** | Playwright, Requests |
| **Veritabanı** | Microsoft SQL Server, `pyodbc` |
| **Arayüz & Görselleştirme** | Streamlit, Plotly, Matplotlib |
| **Yapay Zeka & Raporlama** | Google Gemini API (`google-genai`), FPDF2, Telegram Bot API |

---

## ⚙️ Kurulum ve Çalıştırma

### 1. Repoyu klonlayın ve bağımlılıkları kurun
```bash
git clone [https://github.com/KULLANICI_ADIN/rakip-analiz-botu.git](https://github.com/KULLANICI_ADIN/rakip-analiz-botu.git)
cd rakip-analiz-botu
pip install -r requirements.txt
playwright install chromium