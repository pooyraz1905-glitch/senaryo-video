# Otomatik Senaryo Reels Üretici v4 (Net Bölgesel Harita + Çift Ses Motoru)

## Yenilikler
- **Cam gibi net bölgesel harita:** Tüm dünyadan küçük kare kırpıp büyütmek yerine, her sahnenin odak bölgesi doğrudan **1620x2880** çözünürlükte ve yüksek detaylı GeoJSON (`datasets/geo-countries`) ile tek sefer çizilir.
- **Akıcı seslendirme (Çift motor):**
  - GitHub Secrets içine `GEMINI_API_KEY` eklersen otomatik olarak **Gemini 3.8 Flash TTS** (`Charon`, ücretsiz katman) kullanır.
  - Anahtar eklemezsen veya kota dolarsa otomatik olarak daha temiz/akıcı ayarlanmış **Edge TTS** (`pitch=-2Hz`, `rate=+0%`) ile devam eder.

## GitHub Secret Ekleme (İsteğe bağlı ama önerilir)
1. Google AI Studio'dan ücretsiz `GEMINI_API_KEY` al.
2. GitHub repo -> **Settings -> Secrets and variables -> Actions -> New repository secret**.
3. Name: `GEMINI_API_KEY`, Value: anahtarın.
