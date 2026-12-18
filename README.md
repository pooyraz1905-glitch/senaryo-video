# Otomatik Senaryo Reels Üretici v2 (Ücretsiz & Anahtarsız)

## Yenilikler
- Gerçek koyu tema dünya haritası (ülke sınırları otomatik indirilir, ilgili ülkeler vurgulanıp zoom yapılır).
- Daha tok/derin belgesel sesi (Edge TTS `pitch=-8Hz`, `rate=-4%` + FFmpeg bas EQ/kompresör/loudnorm).
- A/B oylama ekranı kaldırıldı; doğrudan gerilimli kapanış sahnesiyle ("Devamı 2. Bölümde...") biter.

## Kullanım
1. Dosyaları GitHub reponun ana dizinine yükle (`.github/workflows/video_uret.yml` dahil).
2. `senaryo.json` içinden ülke kodlarını (`TUR`, `DEU`, `AUT`, `BGR` vb.), odak koordinatını (`[enlem, boylam]`), zoom ve metinleri düzenle.
3. GitHub **Actions -> Senaryo Video Uret -> Run workflow** ile çalıştır.
4. **Artifacts** kısmından `sonuc-reels-mp4` dosyasını indir.
