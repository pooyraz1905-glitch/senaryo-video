# Otomatik Senaryo Reels Üretici v3 (Taktik Harita + Efektler)

## Yenilikler
- Hızlı tek-seferlik koyu dünya haritası (parlayan ülke sınırları, hafif `world.geo.json`).
- Hareketli **füze yayları** (`fuzeler`), **uçak/İHA sürüleri** (`ucaklar`) ve **patlama halkaları** (`patlamalar`).
- Sağ üst **zaman damgası** (`02:00`, `SABAH`) ve üst orta renkli **etiket** (`BEKLEMEDİ`, `GÖKYÜZÜ KARARIR`, `ÇOK GEÇ`).
- Tonu kalınlaştırılmış **Edge TTS** + FFmpeg bas EQ/kompresör + isteğe bağlı çok kısık gerilim uğultusu (`arkaplan_sesi: true`).
- A/B oylama ekranı yok; doğrudan kapanış sahnesiyle biter.

## Kullanım
1. ZIP içindeki dosyaları GitHub reponun ana dizinine yükle (`.github/workflows/video_uret.yml` dahil).
2. `senaryo.json` üzerinden ülke kodları, füze/uçak/patlama koordinatları ve metinleri düzenle.
3. GitHub **Actions -> Senaryo Video Uret -> Run workflow** ile çalıştır.
4. **Artifacts** kısmından `sonuc-reels-mp4` dosyasını indir.
