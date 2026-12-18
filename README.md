# Senaryo Reels Üretici v5 (Tam Paket)

## İçerik
- **senaryo.json:** "İstanbul Boğazı 30 Gün Kapanırsa?" (6 sahnelik, baştan sona bağlantılı senaryo)
- **uret.py:** Sahneye göre farklı harita/renk/efekt ve üçlü ses motoru (ElevenLabs -> Gemini TTS -> Edge TTS `tr-TR-EmelNeural`)
- **.github/workflows/video_uret.yml:** GitHub Actions otomatik video üretim akışı
- **requirements.txt:** Gerekli Python paketleri

## Kullanım
1. ZIP içindeki dosyaları (`.github/workflows/video_uret.yml` dahil) GitHub reponun ana dizinine yükleyip eskisinin üzerine yaz.
2. (İsteğe bağlı) `Settings -> Secrets and variables -> Actions` kısmına `ELEVENLABS_API_KEY` ekle.
3. **Actions -> Senaryo Video Uret -> Run workflow** ile çalıştır.
