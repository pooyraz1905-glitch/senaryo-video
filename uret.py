import asyncio
import json
import math
import os
import subprocess
import urllib.request
import edge_tts
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
FPS = 30
OUT_DIR = "cikti"
CACHE_DIR = "cache"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)

# Ücretsiz, anahtarsız Natural Earth ülke sınırları (yüksek doğruluklu GeoJSON)
GEOJSON_URLS = [
    "https://raw.githubusercontent.com/datasets/geo-countries/main/data/countries.geojson",
    "https://raw.githubusercontent.com/johan/world.geo.json/master/countries.geo.json",
]
GEOJSON_PATH = os.path.join(CACHE_DIR, "countries.geojson")


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def load_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def harita_verisi_yukle():
    """GeoJSON dosyasını önbellekten yükler, yoksa otomatik indirir."""
    if not os.path.exists(GEOJSON_PATH):
        for url in GEOJSON_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = resp.read()
                with open(GEOJSON_PATH, "wb") as f:
                    f.write(data)
                break
            except Exception as e:
                print(f"Harita indirilemedi ({url}): {e}")
    if not os.path.exists(GEOJSON_PATH):
        return None
    try:
        with open(GEOJSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"GeoJSON okunamadı: {e}")
        return None


def ulke_kodu_bul(feature):
    props = feature.get("properties") or {}
    for key in ("ISO_A3", "iso_a3", "ADM0_A3", "id"):
        val = props.get(key)
        if val and isinstance(val, str) and val != "-99":
            return val.upper()
    fid = feature.get("id")
    if isinstance(fid, str) and fid != "-99":
        return fid.upper()
    return ""


def latlon_to_px(lat, lon, center_lat, center_lon, zoom):
    """Basit Web-Mercator benzeri dikey ekran projeksiyonu."""
    lat_c = max(-80.0, min(80.0, lat))
    clat_c = max(-80.0, min(80.0, center_lat))
    # zoom=1 tüm dünyayı (~360 derece) genişliğe sığdırır
    scale = (WIDTH / 360.0) * zoom * 1.35

    def merc_y(la):
        rad = math.radians(la)
        return math.degrees(math.log(math.tan(math.pi / 4.0 + rad / 2.0)))

    x = (lon - center_lon) * scale + WIDTH / 2.0
    y = -(merc_y(lat_c) - merc_y(clat_c)) * scale + HEIGHT / 2.0 - 40.0
    return x, y


def harita_ciz(draw, geo_data, center_lat, center_lon, zoom, vurgu_kodlari, vurgu_rgb, progress):
    if not geo_data:
        return

    kod_set = {k.upper() for k in (vurgu_kodlari or [])}
    kara_renk = (24, 34, 52, 255)
    sinir_renk = (68, 92, 128, 175)
    # Vurgu ülkelerinde hafif nabız (pulse) efekti
    nabiz = 0.62 + 0.25 * math.sin(progress * math.pi * 4.0)
    vurgu_ic = (*vurgu_rgb, int(255 * nabiz * 0.55))
    vurgu_dis = (*vurgu_rgb, 240)

    def ciz_ring(ring, fill_c, out_c, width_px):
        if len(ring) < 3:
            return
        pts = [latlon_to_px(pt[1], pt[0], center_lat, center_lon, zoom) for pt in ring]
        # Ekran dışı poligonları atla (hız için)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) < -200 or min(xs) > WIDTH + 200 or max(ys) < -200 or min(ys) > HEIGHT + 200:
            return
        draw.polygon(pts, fill=fill_c, outline=out_c)
        if width_px > 1:
            draw.line(pts + [pts[0]], fill=out_c, width=width_px)

    vurgu_list = []
    for feat in geo_data.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        kod = ulke_kodu_bul(feat)
        if kod in kod_set:
            vurgu_list.append((gtype, coords))
            continue

        if gtype == "Polygon":
            if coords:
                ciz_ring(coords[0], kara_renk, sinir_renk, 1)
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    ciz_ring(poly[0], kara_renk, sinir_renk, 1)

    # Vurgulanan ülkeleri en üstte, parlak sınırla çiz
    for gtype, coords in vurgu_list:
        if gtype == "Polygon":
            if coords:
                ciz_ring(coords[0], vurgu_ic, vurgu_dis, 3)
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    ciz_ring(poly[0], vurgu_ic, vurgu_dis, 3)


def arka_plan_hazirla(geo_data, renk_rgb, odak_lat, odak_lon, zoom, ulke_kodlari, progress):
    # Okyanus koyu lacivert arka plan
    img = Image.new("RGB", (WIDTH, HEIGHT), (8, 13, 24))
    draw = ImageDraw.Draw(img, "RGBA")

    # Hafif taktik ızgara
    grid_step = 90
    for x in range(0, WIDTH, grid_step):
        draw.line([(x, 0), (x, HEIGHT)], fill=(120, 160, 220, 14), width=1)
    for y in range(0, HEIGHT, grid_step):
        draw.line([(0, y), (WIDTH, y)], fill=(120, 160, 220, 14), width=1)

    # Gerçek ülke sınırları + zoomlu harita
    harita_ciz(draw, geo_data, odak_lat, odak_lon, zoom, ulke_kodlari, renk_rgb, progress)

    # Odak noktasında radar halkaları
    cx, cy = latlon_to_px(odak_lat, odak_lon, odak_lat, odak_lon, zoom)
    cx, cy = int(cx), int(cy)
    for i in range(3):
        phase = (progress * 1.5 + i * 0.33) % 1.0
        radius = int(28 + phase * 240)
        alpha = int((1.0 - phase) * 210)
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            outline=(*renk_rgb, alpha),
            width=4
        )
    draw.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 255, 255, 240))
    draw.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], outline=(*renk_rgb, 220), width=3)

    # Üst ve alt karartma gradyanı (yazı okunurluğu için)
    for y in range(0, 340, 4):
        alpha = int(190 * (1.0 - y / 340.0))
        draw.rectangle([0, y, WIDTH, y + 4], fill=(6, 10, 18, alpha))
    for y in range(HEIGHT - 540, HEIGHT, 4):
        t = (y - (HEIGHT - 540)) / 540.0
        alpha = int(210 * t)
        draw.rectangle([0, y, WIDTH, y + 4], fill=(6, 10, 18, alpha))

    # Köşe HUD parantezleri
    m = 56
    blen = 64
    c = (255, 255, 255, 135)
    for (x, y, dx, dy) in [
        (m, m, 1, 1), (WIDTH - m, m, -1, 1),
        (m, HEIGHT - m, 1, -1), (WIDTH - m, HEIGHT - m, -1, -1)
    ]:
        draw.line([(x, y), (x + dx * blen, y)], fill=c, width=4)
        draw.line([(x, y), (x, y + dy * blen)], fill=c, width=4)

    return img


async def ses_uret(metin, ses, pitch, rate, ham_yol):
    communicate = edge_tts.Communicate(metin, ses, pitch=pitch, rate=rate)
    await communicate.save(ham_yol)


def ses_toklastir(ham_yol, islenmis_yol):
    """Belgesel/gerilim atmosferi için bas güçlendirme + hafif kompresyon + normalize."""
    filtre = (
        "equalizer=f=110:width_type=o:width=1.5:g=5,"
        "equalizer=f=3200:width_type=o:width=2.0:g=2,"
        "acompressor=threshold=-18dB:ratio=3.5:attack=10:release=120,"
        "loudnorm=I=-16:TP=-1.5:LRA=11"
    )
    subprocess.run([
        "ffmpeg", "-y", "-i", ham_yol,
        "-af", filtre,
        "-c:a", "aac", "-b:a", "192k",
        islenmis_yol
    ], check=True)


def ses_suresi(dosya_yolu):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        dosya_yolu
    ]
    out = subprocess.check_output(cmd).decode().strip()
    return float(out)


def metin_satirla(draw, text, font, max_width):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def sahne_video_uret(ad, sahne, geo_data, kanal_adi, bolum_etiketi, ses_adi, pitch, rate, kapanis_mi=False):
    ham_ses = os.path.join(OUT_DIR, f"{ad}_ham.mp3")
    islenmis_ses = os.path.join(OUT_DIR, f"{ad}.m4a")
    asyncio.run(ses_uret(sahne["metin"], ses_adi, pitch, rate, ham_ses))
    ses_toklastir(ham_ses, islenmis_ses)

    ek_sure = 0.7 if kapanis_mi else 0.35
    ham_sure = ses_suresi(islenmis_ses) + ek_sure
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    renk_rgb = hex_to_rgb(sahne.get("renk", "#ff3b30"))
    odak = sahne.get("odak", [41.0, 29.0])
    z0 = float(sahne.get("zoom_baslangic", 2.4))
    z1 = float(sahne.get("zoom_bitis", 3.4))
    ulke_kodlari = sahne.get("ulke_kodlari", [])
    vurgu = sahne.get("vurgu_kelime", "").lower()

    font_tag = load_font(34, True)
    font_head = load_font(54, True)
    font_sub = load_font(50, True)
    font_alt = load_font(44, True)
    font_wm = load_font(32, True)

    mp4_yolu = os.path.join(OUT_DIR, f"{ad}.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-i", islenmis_ses,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-af", "apad",
        "-c:a", "aac", "-b:a", "192k",
        "-t", f"{sure:.3f}",
        mp4_yolu
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for k in range(toplam_kare):
        progress = k / max(1, toplam_kare - 1)
        # Yumuşak ease-in-out zoom geçişi
        ease = 0.5 - 0.5 * math.cos(math.pi * progress)
        zoom = z0 + (z1 - z0) * ease

        frame = arka_plan_hazirla(geo_data, renk_rgb, odak[0], odak[1], zoom, ulke_kodlari, progress)
        draw = ImageDraw.Draw(frame, "RGBA")

        # Üst bölüm etiketi
        etiket_metni = "SON" if kapanis_mi else bolum_etiketi
        draw.rounded_rectangle([WIDTH // 2 - 140, 108, WIDTH // 2 + 140, 172], radius=16, fill=(*renk_rgb, 230))
        tw = draw.textlength(etiket_metni, font=font_tag)
        draw.text(((WIDTH - tw) / 2, 121), etiket_metni, font=font_tag, fill=(255, 255, 255))

        # Üst başlık
        ust = sahne["ust_baslik"]
        uw = draw.textlength(ust, font=font_head)
        draw.text(((WIDTH - uw) / 2, 214), ust, font=font_head, fill=(255, 255, 255))

        if kapanis_mi and sahne.get("alt_yazi"):
            ay_txt = sahne["alt_yazi"]
            aw = draw.textlength(ay_txt, font=font_alt)
            draw.rounded_rectangle([WIDTH // 2 - aw / 2 - 42, HEIGHT // 2 - 46, WIDTH // 2 + aw / 2 + 42, HEIGHT // 2 + 46], radius=22, fill=(0, 0, 0, 185), outline=(*renk_rgb, 230), width=3)
            draw.text(((WIDTH - aw) / 2, HEIGHT // 2 - 24), ay_txt, font=font_alt, fill=(255, 214, 10))

        # Alt dinamik altyazı kutusu
        lines = metin_satirla(draw, sahne["metin"], font_sub, WIDTH - 180)
        box_h = len(lines) * 72 + 56
        box_top = HEIGHT - 330 - box_h
        draw.rounded_rectangle([70, box_top, WIDTH - 70, box_top + box_h], radius=24, fill=(0, 0, 0, 180))

        y = box_top + 28
        for line in lines:
            words = line.split()
            line_w = draw.textlength(line, font=font_sub)
            x = (WIDTH - line_w) / 2
            for w in words:
                temiz = w.strip(".,!?:;").lower()
                renk = (255, 214, 10) if (vurgu and vurgu in temiz) else (255, 255, 255)
                draw.text((x, y), w + " ", font=font_sub, fill=renk)
                x += draw.textlength(w + " ", font=font_sub)
            y += 72

        # Alt kanal adı
        wm_w = draw.textlength(kanal_adi, font=font_wm)
        draw.text(((WIDTH - wm_w) / 2, HEIGHT - 148), kanal_adi, font=font_wm, fill=(210, 215, 225, 200))

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg {ad} hata verdi (kod: {proc.returncode})")
    return mp4_yolu


def main():
    with open("senaryo.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    geo_data = harita_verisi_yukle()
    kanal = data.get("kanal_adi", "@senaryo")
    bolum = data.get("bolum_etiketi", "BÖLÜM 1")
    ses = data.get("ses", "tr-TR-AhmetNeural")
    pitch = data.get("ses_pitch", "-8Hz")
    rate = data.get("ses_hiz", "-4%")

    parcalar = []
    for idx, sahne in enumerate(data["sahneler"], start=1):
        parcalar.append(sahne_video_uret(f"sahne_{idx}", sahne, geo_data, kanal, bolum, ses, pitch, rate, kapanis_mi=False))

    if "kapanis" in data:
        parcalar.append(sahne_video_uret("kapanis", data["kapanis"], geo_data, kanal, bolum, ses, pitch, rate, kapanis_mi=True))

    liste_yolu = os.path.join(OUT_DIR, "liste.txt")
    with open(liste_yolu, "w", encoding="utf-8") as f:
        for p in parcalar:
            f.write(f"file '{os.path.abspath(p)}'\n")

    final_cikti = os.path.join(OUT_DIR, "sonuc_reels.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", liste_yolu, "-c", "copy", final_cikti
    ], check=True)
    print(f"Hazır: {final_cikti}")


if __name__ == "__main__":
    main()
