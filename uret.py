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

# Hafif ve hızlı ülke sınırları GeoJSON (~250 KB)
GEOJSON_URLS = [
    "https://raw.githubusercontent.com/johan/world.geo.json/master/countries.geo.json",
    "https://raw.githubusercontent.com/datasets/geo-countries/main/data/countries.geojson",
]
GEOJSON_PATH = os.path.join(CACHE_DIR, "countries.geojson")

# Sabit dünya haritası tuvali (sahne başına 1 kez çizilir, çok hızlıdır)
MAP_W, MAP_H = 3600, 2200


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


def latlon_to_map_px(lat, lon):
    lat_c = max(-75.0, min(80.0, lat))
    x = (lon + 180.0) / 360.0 * MAP_W
    rad = math.radians(lat_c)
    merc = math.log(math.tan(math.pi / 4.0 + rad / 2.0))
    y_norm = (1.0 - merc / math.pi) / 2.0
    y = y_norm * MAP_H
    return x, y


def sahne_harita_tuvali(geo_data, ulke_kodlari, vurgu_rgb):
    """Tüm dünyayı sahne başına 1 kez, parlayan sınır efektiyle çizer."""
    img = Image.new("RGB", (MAP_W, MAP_H), (7, 11, 20))
    draw = ImageDraw.Draw(img, "RGBA")

    # Taktik ızgara
    for x in range(0, MAP_W, 120):
        draw.line([(x, 0), (x, MAP_H)], fill=(110, 150, 210, 16), width=1)
    for y in range(0, MAP_H, 120):
        draw.line([(0, y), (MAP_W, y)], fill=(110, 150, 210, 16), width=1)

    if not geo_data:
        return img

    kod_set = {k.upper() for k in (ulke_kodlari or [])}
    kara_renk = (22, 32, 49, 255)
    sinir_renk = (68, 94, 134, 185)
    vurgu_ic = (*vurgu_rgb, 120)
    vurgu_glow = (*vurgu_rgb, 85)
    vurgu_dis = (*vurgu_rgb, 255)

    def ciz_ring(ring, fill_c, out_c, width_px, glow_c=None):
        if len(ring) < 3:
            return
        pts = [latlon_to_map_px(pt[1], pt[0]) for pt in ring]
        draw.polygon(pts, fill=fill_c, outline=out_c)
        if glow_c is not None:
            draw.line(pts + [pts[0]], fill=glow_c, width=width_px + 8)
        if width_px > 1:
            draw.line(pts + [pts[0]], fill=out_c, width=width_px)

    vurgular = []
    for feat in geo_data.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if ulke_kodu_bul(feat) in kod_set:
            vurgular.append((gtype, coords))
            continue
        if gtype == "Polygon" and coords:
            ciz_ring(coords[0], kara_renk, sinir_renk, 1)
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    ciz_ring(poly[0], kara_renk, sinir_renk, 1)

    for gtype, coords in vurgular:
        if gtype == "Polygon" and coords:
            ciz_ring(coords[0], vurgu_ic, vurgu_dis, 3, glow_c=vurgu_glow)
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    ciz_ring(poly[0], vurgu_ic, vurgu_dis, 3, glow_c=vurgu_glow)

    return img


def map_to_screen(lat, lon, left, top, crop_w, crop_h):
    mx, my = latlon_to_map_px(lat, lon)
    sx = (mx - left) / crop_w * WIDTH
    sy = (my - top) / crop_h * HEIGHT
    return sx, sy


def ciz_fuze_yayi(draw, p1, p2, renk_rgb, t):
    """Parlayan kuyruklu eğri füze yolu çizer."""
    if t <= 0.0:
        return
    t = min(1.0, t)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    dist = math.hypot(dx, dy)
    # Kontrol noktası (yukarı doğru kavis)
    cx = (p1[0] + p2[0]) / 2.0
    cy = (p1[1] + p2[1]) / 2.0 - max(90.0, dist * 0.28)

    adimlar = 36
    max_i = max(2, int(adimlar * t))
    pts = []
    for i in range(max_i + 1):
        u = i / adimlar
        x = (1 - u) ** 2 * p1[0] + 2 * (1 - u) * u * cx + u ** 2 * p2[0]
        y = (1 - u) ** 2 * p1[1] + 2 * (1 - u) * u * cy + u ** 2 * p2[1]
        pts.append((x, y))

    # Glow + ana çizgi
    draw.line(pts, fill=(*renk_rgb, 95), width=10)
    draw.line(pts, fill=(*renk_rgb, 240), width=4)

    # Füze başı (henüz hedefte değilse)
    if t < 0.99:
        hx, hy = pts[-1]
        draw.ellipse([hx - 11, hy - 11, hx + 11, hy + 11], fill=(*renk_rgb, 140))
        draw.ellipse([hx - 6, hy - 6, hx + 6, hy + 6], fill=(255, 255, 255, 255))


def ciz_ucak_ikonu(draw, x, y, angle_rad, renk_rgb, boyut=20):
    """Basit, keskin F-35 / İHA üçgen silueti."""
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)

    def rot(px, py):
        return (x + px * cos_a - py * sin_a, y + px * sin_a + py * cos_a)

    burun = rot(boyut, 0)
    sol_kanat = rot(-boyut * 0.85, -boyut * 0.72)
    kuyruk = rot(-boyut * 0.35, 0)
    sag_kanat = rot(-boyut * 0.85, boyut * 0.72)

    draw.polygon([burun, sol_kanat, kuyruk, sag_kanat], fill=(*renk_rgb, 245), outline=(255, 255, 255, 220))


def ciz_patlama(draw, x, y, renk_rgb, p):
    """Genişleyen şok dalgası ve çekirdek parlaması."""
    if p <= 0.0 or p >= 1.0:
        return
    r1 = int(14 + p * 140)
    a1 = int((1.0 - p) * 230)
    draw.ellipse([x - r1, y - r1, x + r1, y + r1], outline=(*renk_rgb, a1), width=6)

    if p < 0.55:
        r2 = int(10 + (p / 0.55) * 65)
        a2 = int((1.0 - p / 0.55) * 200)
        draw.ellipse([x - r2, y - r2, x + r2, y + r2], fill=(255, 220, 120, a2))


def statik_overlay_hazirla(renk_rgb, zaman_damgasi, etiket, ust_baslik, altyazi_metni, vurgu_kelime, kanal_adi, kapanis_mi=False, alt_yazi=None):
    ov = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov, "RGBA")

    font_tag = load_font(34, True)
    font_time = load_font(32, True)
    font_head = load_font(52, True)
    font_sub = load_font(48, True)
    font_alt = load_font(44, True)
    font_wm = load_font(32, True)

    # Üst ve alt karartma gradyanı
    for y in range(0, 350, 4):
        alpha = int(205 * (1.0 - y / 350.0))
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 9, 16, alpha))
    for y in range(HEIGHT - 540, HEIGHT, 4):
        t = (y - (HEIGHT - 540)) / 540.0
        alpha = int(220 * t)
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 9, 16, alpha))

    # Köşe HUD parantezleri
    m, blen = 52, 62
    c = (255, 255, 255, 130)
    for (x, y, dx, dy) in [
        (m, m, 1, 1), (WIDTH - m, m, -1, 1),
        (m, HEIGHT - m, 1, -1), (WIDTH - m, HEIGHT - m, -1, -1)
    ]:
        draw.line([(x, y), (x + dx * blen, y)], fill=c, width=4)
        draw.line([(x, y), (x, y + dy * blen)], fill=c, width=4)

    # Üst orta kısa rozet (BEKLEMEDİ / GÖKYÜZÜ KARARIR vb.)
    tw = draw.textlength(etiket, font=font_tag)
    pad = 34
    rx1 = int(WIDTH // 2 - tw / 2 - pad)
    rx2 = int(WIDTH // 2 + tw / 2 + pad)
    draw.rounded_rectangle([rx1, 102, rx2, 166], radius=16, fill=(*renk_rgb, 235))
    draw.text(((WIDTH - tw) / 2, 115), etiket, font=font_tag, fill=(255, 255, 255))

    # Sağ üst zaman damgası (02:00 / SABAH)
    if zaman_damgasi:
        zw = draw.textlength(zaman_damgasi, font=font_time)
        zx1 = int(WIDTH - 86 - zw - 32)
        zx2 = int(WIDTH - 86)
        draw.rounded_rectangle([zx1, 106, zx2, 162], radius=12, fill=(10, 14, 22, 210), outline=(255, 255, 255, 140), width=2)
        draw.text((zx1 + 16, 117), zaman_damgasi, font=font_time, fill=(255, 214, 10))

    # Üst başlık
    uw = draw.textlength(ust_baslik, font=font_head)
    draw.text(((WIDTH - uw) / 2, 206), ust_baslik, font=font_head, fill=(255, 255, 255))

    if kapanis_mi and alt_yazi:
        aw = draw.textlength(alt_yazi, font=font_alt)
        draw.rounded_rectangle(
            [WIDTH // 2 - aw / 2 - 42, HEIGHT // 2 - 46, WIDTH // 2 + aw / 2 + 42, HEIGHT // 2 + 46],
            radius=22, fill=(0, 0, 0, 195), outline=(*renk_rgb, 235), width=3
        )
        draw.text(((WIDTH - aw) / 2, HEIGHT // 2 - 24), alt_yazi, font=font_alt, fill=(255, 214, 10))

    # Alt altyazı kutusu
    lines = metin_satirla(draw, altyazi_metni, font_sub, WIDTH - 180)
    box_h = len(lines) * 70 + 54
    box_top = HEIGHT - 326 - box_h
    draw.rounded_rectangle([70, box_top, WIDTH - 70, box_top + box_h], radius=24, fill=(0, 0, 0, 185))

    vurgu = (vurgu_kelime or "").lower()
    y = box_top + 27
    for line in lines:
        line_w = draw.textlength(line, font=font_sub)
        x = (WIDTH - line_w) / 2
        for w in line.split():
            temiz = w.strip(".,!?:;").lower()
            renk = (255, 214, 10) if (vurgu and vurgu in temiz) else (255, 255, 255)
            draw.text((x, y), w + " ", font=font_sub, fill=renk)
            x += draw.textlength(w + " ", font=font_sub)
        y += 70

    wm_w = draw.textlength(kanal_adi, font=font_wm)
    draw.text(((WIDTH - wm_w) / 2, HEIGHT - 146), kanal_adi, font=font_wm, fill=(210, 215, 225, 200))
    return ov


async def ses_uret(metin, ses, pitch, rate, ham_yol):
    communicate = edge_tts.Communicate(metin, ses, pitch=pitch, rate=rate)
    await communicate.save(ham_yol)


def ses_toklastir(ham_yol, islenmis_yol, sure_drone=False):
    """Seslendirme için belgesel EQ/kompresyon ve isteğe bağlı çok kısık gerilim uğultusu."""
    if sure_drone:
        sure = ses_suresi(ham_yol) + 0.5
        filtre = (
            "[0:a]equalizer=f=110:width_type=o:width=1.5:g=5,"
            "equalizer=f=3200:width_type=o:width=2.0:g=2,"
            "acompressor=threshold=-18dB:ratio=3.5:attack=10:release=120,"
            "loudnorm=I=-16:TP=-1.5:LRA=11[v];"
            "[1:a]lowpass=f=180,volume=0.06[d];"
            "[v][d]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
        subprocess.run([
            "ffmpeg", "-y",
            "-i", ham_yol,
            "-f", "lavfi", "-t", f"{sure:.3f}", "-i", "sine=frequency=58:sample_rate=44100",
            "-filter_complex", filtre,
            "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k",
            islenmis_yol
        ], check=True)
    else:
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
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        dosya_yolu
    ]).decode().strip()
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


def sahne_video_uret(ad, sahne, geo_data, kanal_adi, bolum_etiketi, ses_adi, pitch, rate, arkaplan_sesi, kapanis_mi=False):
    ham_ses = os.path.join(OUT_DIR, f"{ad}_ham.mp3")
    islenmis_ses = os.path.join(OUT_DIR, f"{ad}.m4a")
    asyncio.run(ses_uret(sahne["metin"], ses_adi, pitch, rate, ham_ses))
    ses_toklastir(ham_ses, islenmis_ses, sure_drone=arkaplan_sesi)

    ek_sure = 0.7 if kapanis_mi else 0.35
    ham_sure = ses_suresi(islenmis_ses) + ek_sure
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    renk_rgb = hex_to_rgb(sahne.get("renk", "#ff3b30"))
    odak = sahne.get("odak", [39.0, 31.0])
    z0 = float(sahne.get("zoom_baslangic", 2.8))
    z1 = float(sahne.get("zoom_bitis", 3.6))
    etiket = sahne.get("etiket") or ("SON" if kapanis_mi else bolum_etiketi)
    zaman = sahne.get("zaman", "")

    harita_tuval = sahne_harita_tuvali(geo_data, sahne.get("ulke_kodlari", []), renk_rgb)
    overlay = statik_overlay_hazirla(
        renk_rgb, zaman, etiket, sahne["ust_baslik"], sahne["metin"],
        sahne.get("vurgu_kelime", ""), kanal_adi, kapanis_mi, sahne.get("alt_yazi")
    )
    ox, oy = latlon_to_map_px(odak[0], odak[1])

    fuzeler = sahne.get("fuzeler", [])
    ucaklar = sahne.get("ucaklar", [])
    patlamalar = sahne.get("patlamalar", [])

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
        ease = 0.5 - 0.5 * math.cos(math.pi * progress)
        zoom = z0 + (z1 - z0) * ease

        crop_w = max(240, min(MAP_W, WIDTH / (zoom * 0.85)))
        crop_h = crop_w * (HEIGHT / WIDTH)
        if crop_h > MAP_H:
            crop_h = MAP_H
            crop_w = crop_h * (WIDTH / HEIGHT)

        left = max(0, min(MAP_W - crop_w, ox - crop_w / 2))
        top = max(0, min(MAP_H - crop_h, oy - crop_h / 2))
        cropped = harita_tuval.crop((int(left), int(top), int(left + crop_w), int(top + crop_h)))
        frame = cropped.resize((WIDTH, HEIGHT), Image.BILINEAR)

        draw = ImageDraw.Draw(frame, "RGBA")

        # Merkez radar halkaları
        cx, cy = WIDTH // 2, HEIGHT // 2
        for i in range(2):
            phase = (progress * 1.4 + i * 0.5) % 1.0
            radius = int(28 + phase * 190)
            alpha = int((1.0 - phase) * 140)
            draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=(*renk_rgb, alpha), width=3)

        # Füze yayları
        for fz in fuzeler:
            b0 = float(fz.get("baslangic", 0.0))
            b1 = float(fz.get("bitis", 0.8))
            if progress >= b0:
                t = (progress - b0) / max(0.01, b1 - b0)
                p1 = map_to_screen(fz["kaynak"][0], fz["kaynak"][1], left, top, crop_w, crop_h)
                p2 = map_to_screen(fz["hedef"][0], fz["hedef"][1], left, top, crop_w, crop_h)
                ciz_fuze_yayi(draw, p1, p2, hex_to_rgb(fz.get("renk", "#ff3b30")), t)

        # Hareketli uçak / İHA sürüleri
        for uc in ucaklar:
            b0 = float(uc.get("baslangic", 0.0))
            b1 = float(uc.get("bitis", 1.0))
            if b0 <= progress <= b1:
                t = (progress - b0) / max(0.01, b1 - b0)
                p1 = map_to_screen(uc["kaynak"][0], uc["kaynak"][1], left, top, crop_w, crop_h)
                p2 = map_to_screen(uc["hedef"][0], uc["hedef"][1], left, top, crop_w, crop_h)
                angle = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
                adet = int(uc.get("adet", 1))
                ur = hex_to_rgb(uc.get("renk", "#0a84ff"))
                for j in range(adet):
                    tj = t - j * 0.06
                    if tj < 0.0 or tj > 1.0:
                        continue
                    off_y = (j - (adet - 1) / 2.0) * 34
                    ux = p1[0] + (p2[0] - p1[0]) * tj
                    uy = p1[1] + (p2[1] - p1[1]) * tj + off_y
                    ciz_ucak_ikonu(draw, ux, uy, angle, ur, boyut=22)

        # Patlama halkaları
        for pt in patlamalar:
            b0 = float(pt.get("baslangic", 0.5))
            if progress >= b0:
                p = (progress - b0) / 0.28
                px, py = map_to_screen(pt["konum"][0], pt["konum"][1], left, top, crop_w, crop_h)
                ciz_patlama(draw, px, py, hex_to_rgb(pt.get("renk", "#ff9500")), p)

        frame.paste(overlay, (0, 0), overlay)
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
    arkaplan_sesi = bool(data.get("arkaplan_sesi", True))

    parcalar = []
    for idx, sahne in enumerate(data["sahneler"], start=1):
        parcalar.append(sahne_video_uret(f"sahne_{idx}", sahne, geo_data, kanal, bolum, ses, pitch, rate, arkaplan_sesi, kapanis_mi=False))

    if "kapanis" in data:
        parcalar.append(sahne_video_uret("kapanis", data["kapanis"], geo_data, kanal, bolum, ses, pitch, rate, arkaplan_sesi, kapanis_mi=True))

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
