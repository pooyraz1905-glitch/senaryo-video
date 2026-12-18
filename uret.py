import asyncio
import base64
import json
import math
import os
import subprocess
import urllib.error
import urllib.request
import wave
import edge_tts
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

WIDTH, HEIGHT = 1080, 1920
CANVAS_W, CANVAS_H = 1800, 3200
FPS = 30
OUT_DIR = "cikti"
CACHE_DIR = "cache"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)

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
    if not os.path.exists(GEOJSON_PATH):
        for url in GEOJSON_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = resp.read()
                with open(GEOJSON_PATH, "wb") as f:
                    f.write(data)
                print(f"Harita indirildi: {url} ({len(data)//1024} KB)")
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
    for key in ("ISO_A3", "iso_a3", "ADM0_A3", "ISO3166-1-Alpha-3", "id"):
        val = props.get(key)
        if val and isinstance(val, str) and val != "-99":
            return val.upper()
    fid = feature.get("id")
    if isinstance(fid, str) and fid != "-99":
        return fid.upper()
    return ""


def merc_y(lat):
    lat_c = max(-78.0, min(82.0, lat))
    rad = math.radians(lat_c)
    return math.degrees(math.log(math.tan(math.pi / 4.0 + rad / 2.0)))


def radyal_okyanus_olustur(merkez_rgb, kenar_rgb):
    """Düz renk yerine derinlik hissi veren radyal deniz/okyanus gradyanı."""
    yy, xx = np.mgrid[0:CANVAS_H, 0:CANVAS_W]
    nx = (xx - CANVAS_W * 0.5) / (CANVAS_W * 0.55)
    ny = (yy - CANVAS_H * 0.48) / (CANVAS_H * 0.55)
    dist = np.clip(np.sqrt(nx * nx + ny * ny), 0.0, 1.0)
    dist = dist ** 1.35

    arr = np.zeros((CANVAS_H, CANVAS_W, 3), dtype=np.uint8)
    for c in range(3):
        arr[:, :, c] = np.clip(merkez_rgb[c] * (1.0 - dist) + kenar_rgb[c] * dist, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def bolge_harita_tuvali_olustur(geo_data, odak_lat, odak_lon, z_min, ulke_kodlari, vurgu_rgb, sahne_turu="normal"):
    # Sahneye göre derinlikli deniz + kara paletleri
    if sahne_turu == "sebep":
        merkez, kenar = (18, 22, 42), (6, 8, 16)
        kara = (26, 30, 52, 255)
        sinir = (98, 110, 162, 195)
    elif sahne_turu == "kriz":
        merkez, kenar = (24, 14, 20), (6, 6, 10)
        kara = (26, 22, 28, 255)
        sinir = (98, 76, 92, 190)
    elif sahne_turu == "kapanis":
        merkez, kenar = (16, 28, 44), (5, 9, 16)
        kara = (24, 34, 48, 255)
        sinir = (96, 124, 158, 200)
    elif sahne_turu == "turkiye":
        merkez, kenar = (20, 18, 30), (6, 7, 14)
        kara = (25, 28, 42, 255)
        sinir = (92, 104, 138, 195)
    else:
        merkez, kenar = (14, 28, 48), (5, 10, 20)
        kara = (23, 36, 56, 255)
        sinir = (82, 118, 164, 205)

    img = radyal_okyanus_olustur(merkez, kenar)
    draw = ImageDraw.Draw(img, "RGBA")

    scale = (CANVAS_W / 120.0) * max(0.8, z_min) * 0.92
    center_my = merc_y(odak_lat)

    def to_px(lat, lon):
        x = (lon - odak_lon) * scale + CANVAS_W / 2.0
        y = -(merc_y(lat) - center_my) * scale + CANVAS_H / 2.0
        return x, y

    # İnce taktik enlem/boylam ızgarası + derece etiketleri
    font_grid = load_font(18, False)
    step = 5 if z_min >= 2.2 else 10
    start_lon = int((odak_lon - 90) // step) * step
    for lon in range(start_lon, start_lon + 180, step):
        gx, _ = to_px(odak_lat, lon)
        if 0 <= gx <= CANVAS_W:
            draw.line([(gx, 0), (gx, CANVAS_H)], fill=(140, 180, 230, 22), width=1)
            lbl = f"{abs(lon)}°{'E' if lon >= 0 else 'W'}"
            draw.text((gx + 6, 36), lbl, font=font_grid, fill=(140, 180, 230, 68))
    start_lat = int((odak_lat - 60) // step) * step
    for lat in range(max(-70, start_lat), min(80, start_lat + 120), step):
        _, gy = to_px(lat, odak_lon)
        if 0 <= gy <= CANVAS_H:
            draw.line([(0, gy), (CANVAS_W, gy)], fill=(140, 180, 230, 22), width=1)
            lbl = f"{abs(lat)}°{'N' if lat >= 0 else 'S'}"
            draw.text((28, gy + 4), lbl, font=font_grid, fill=(140, 180, 230, 68))

    if not geo_data:
        return img, to_px

    half_lon = (CANVAS_W / 2.0) / scale + 10.0
    lon_lo, lon_hi = odak_lon - half_lon, odak_lon + half_lon
    lat_span = (CANVAS_H / 2.0) / scale + 12.0
    lat_lo, lat_hi = odak_lat - lat_span, odak_lat + lat_span

    kod_set = {k.upper() for k in (ulke_kodlari or [])}

    def ring_gorunur_mu(ring):
        xs = [pt[0] for pt in ring]
        ys = [pt[1] for pt in ring]
        return not (max(xs) < lon_lo or min(xs) > lon_hi or max(ys) < lat_lo or min(ys) > lat_hi)

    # Normal ülkeleri çiz + vurgulanacakları ayır
    vurgular = []
    for feat in geo_data.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if ulke_kodu_bul(feat) in kod_set:
            vurgular.append((gtype, coords))
            continue
        rings = [coords[0]] if (gtype == "Polygon" and coords) else ([p[0] for p in coords if p] if gtype == "MultiPolygon" else [])
        for ring in rings:
            if len(ring) >= 3 and ring_gorunur_mu(ring):
                pts = [to_px(pt[1], pt[0]) for pt in ring]
                draw.polygon(pts, fill=kara, outline=sinir)
                draw.line(pts + [pts[0]], fill=sinir, width=2)

    # Vurgulu ülkeler için yumuşak dış parlama katmanı (kalite artışı)
    glow_layer = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer, "RGBA")
    vurgu_ic = (*vurgu_rgb, 118)
    vurgu_dis = (*vurgu_rgb, 255)

    for gtype, coords in vurgular:
        rings = [coords[0]] if (gtype == "Polygon" and coords) else ([p[0] for p in coords if p] if gtype == "MultiPolygon" else [])
        for ring in rings:
            if len(ring) >= 3 and ring_gorunur_mu(ring):
                pts = [to_px(pt[1], pt[0]) for pt in ring]
                gdraw.line(pts + [pts[0]], fill=(*vurgu_rgb, 175), width=14)

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=10))
    img_rgba = img.convert("RGBA")
    img_rgba = Image.alpha_composite(img_rgba, glow_layer)
    draw2 = ImageDraw.Draw(img_rgba, "RGBA")

    for gtype, coords in vurgular:
        rings = [coords[0]] if (gtype == "Polygon" and coords) else ([p[0] for p in coords if p] if gtype == "MultiPolygon" else [])
        for ring in rings:
            if len(ring) >= 3 and ring_gorunur_mu(ring):
                pts = [to_px(pt[1], pt[0]) for pt in ring]
                draw2.polygon(pts, fill=vurgu_ic, outline=vurgu_dis)
                draw2.line(pts + [pts[0]], fill=vurgu_dis, width=4)

    return img_rgba.convert("RGB"), to_px


def canvas_to_screen(mx, my, left, top, crop_w, crop_h):
    return (mx - left) / crop_w * WIDTH, (my - top) / crop_h * HEIGHT


def ciz_fuze_yayi(draw, p1, p2, renk_rgb, t):
    if t <= 0.0:
        return
    t = min(1.0, t)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    dist = math.hypot(dx, dy)
    cx = (p1[0] + p2[0]) / 2.0
    cy = (p1[1] + p2[1]) / 2.0 - max(85.0, dist * 0.26)

    adimlar = 44
    max_i = max(2, int(adimlar * t))
    pts = []
    for i in range(max_i + 1):
        u = i / adimlar
        x = (1 - u) ** 2 * p1[0] + 2 * (1 - u) * u * cx + u ** 2 * p2[0]
        y = (1 - u) ** 2 * p1[1] + 2 * (1 - u) * u * cy + u ** 2 * p2[1]
        pts.append((x, y))

    draw.line(pts, fill=(*renk_rgb, 60), width=18)
    draw.line(pts, fill=(*renk_rgb, 125), width=10)
    draw.line(pts, fill=(*renk_rgb, 250), width=4)
    if t < 0.99:
        hx, hy = pts[-1]
        draw.ellipse([hx - 14, hy - 14, hx + 14, hy + 14], fill=(*renk_rgb, 130))
        draw.ellipse([hx - 7, hy - 7, hx + 7, hy + 7], fill=(255, 255, 255, 255))


def ciz_ucak_ikonu(draw, x, y, angle_rad, renk_rgb, boyut=24):
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)

    def rot(px, py):
        return (x + px * cos_a - py * sin_a, y + px * sin_a + py * cos_a)

    burun = rot(boyut, 0)
    sol_kanat = rot(-boyut * 0.85, -boyut * 0.72)
    kuyruk = rot(-boyut * 0.35, 0)
    sag_kanat = rot(-boyut * 0.85, boyut * 0.72)
    draw.ellipse([x - boyut, y - boyut, x + boyut, y + boyut], fill=(*renk_rgb, 45))
    draw.polygon([burun, sol_kanat, kuyruk, sag_kanat], fill=(*renk_rgb, 250), outline=(255, 255, 255, 235))


def ciz_patlama(draw, x, y, renk_rgb, p):
    if p <= 0.0 or p >= 1.0:
        return
    r1 = int(14 + p * 160)
    a1 = int((1.0 - p) * 235)
    draw.ellipse([x - r1, y - r1, x + r1, y + r1], outline=(*renk_rgb, a1), width=6)
    if p < 0.60:
        r2 = int(10 + (p / 0.60) * 72)
        a2 = int((1.0 - p / 0.60) * 200)
        draw.ellipse([x - r2, y - r2, x + r2, y + r2], fill=(255, 230, 145, a2))


def ciz_sehir_noktasi(draw, x, y, ad, renk_rgb, font_pin, progress, pulse=True):
    if x < -40 or x > WIDTH + 40 or y < 220 or y > HEIGHT - 420:
        return
    if pulse:
        faz = (progress * 3.0) % 1.0
        rp = int(10 + faz * 38)
        ap = int((1.0 - faz) * 185)
        draw.ellipse([x - rp, y - rp, x + rp, y + rp], outline=(*renk_rgb, ap), width=3)

    draw.ellipse([x - 10, y - 10, x + 10, y + 10], fill=(*renk_rgb, 255), outline=(255, 255, 255, 240), width=2)
    tw = draw.textlength(ad, font=font_pin)
    lx = x + 16
    ly = y - 18
    if lx + tw + 18 > WIDTH - 36:
        lx = x - tw - 30
    draw.rounded_rectangle([lx - 8, ly - 5, lx + tw + 10, ly + 29], radius=8, fill=(8, 12, 20, 205), outline=(*renk_rgb, 185), width=2)
    draw.text((lx + 1, ly), ad, font=font_pin, fill=(255, 255, 255, 245))


def statik_overlay_hazirla(renk_rgb, zaman_damgasi, etiket, ust_baslik, altyazi_metni, vurgu_kelime, kanal_adi, kapanis_mi=False, alt_yazi=None):
    ov = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov, "RGBA")

    font_tag = load_font(34, True)
    font_time = load_font(31, True)
    font_head = load_font(50, True)
    font_sub = load_font(45, True)
    font_alt = load_font(44, True)
    font_wm = load_font(32, True)

    for y in range(0, 360, 4):
        alpha = int(220 * (1.0 - y / 360.0))
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 8, 15, alpha))
    for y in range(HEIGHT - 580, HEIGHT, 4):
        t = (y - (HEIGHT - 580)) / 580.0
        alpha = int(232 * t)
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 8, 15, alpha))

    m, blen = 52, 62
    c = (255, 255, 255, 115)
    for (x, y, dx, dy) in [
        (m, m, 1, 1), (WIDTH - m, m, -1, 1),
        (m, HEIGHT - m, 1, -1), (WIDTH - m, HEIGHT - m, -1, -1)
    ]:
        draw.line([(x, y), (x + dx * blen, y)], fill=c, width=4)
        draw.line([(x, y), (x, y + dy * blen)], fill=c, width=4)

    tw = draw.textlength(etiket, font=font_tag)
    pad = 30
    rx1 = int(WIDTH // 2 - tw / 2 - pad)
    rx2 = int(WIDTH // 2 + tw / 2 + pad)
    draw.rounded_rectangle([rx1, 100, rx2, 166], radius=16, fill=(*renk_rgb, 238))
    draw.text(((WIDTH - tw) / 2, 114), etiket, font=font_tag, fill=(255, 255, 255))

    if zaman_damgasi:
        zw = draw.textlength(zaman_damgasi, font=font_time)
        zx1 = int(WIDTH - 76 - zw - 30)
        zx2 = int(WIDTH - 76)
        draw.rounded_rectangle([zx1, 104, zx2, 162], radius=12, fill=(10, 14, 22, 215), outline=(255, 255, 255, 150), width=2)
        draw.text((zx1 + 15, 116), zaman_damgasi, font=font_time, fill=(255, 214, 10))

    uw = draw.textlength(ust_baslik, font=font_head)
    draw.text(((WIDTH - uw) / 2 + 2, 208), ust_baslik, font=font_head, fill=(0, 0, 0, 180))
    draw.text(((WIDTH - uw) / 2, 206), ust_baslik, font=font_head, fill=(255, 255, 255))

    if kapanis_mi and alt_yazi:
        aw = draw.textlength(alt_yazi, font=font_alt)
        draw.rounded_rectangle(
            [WIDTH // 2 - aw / 2 - 42, HEIGHT // 2 - 46, WIDTH // 2 + aw / 2 + 42, HEIGHT // 2 + 46],
            radius=22, fill=(8, 12, 20, 210), outline=(*renk_rgb, 240), width=3
        )
        draw.text(((WIDTH - aw) / 2, HEIGHT // 2 - 24), alt_yazi, font=font_alt, fill=(255, 214, 10))

    lines = metin_satirla(draw, altyazi_metni, font_sub, WIDTH - 170)
    box_h = len(lines) * 66 + 52
    box_top = HEIGHT - 320 - box_h
    draw.rounded_rectangle([65, box_top, WIDTH - 65, box_top + box_h], radius=24, fill=(6, 10, 18, 195), outline=(255, 255, 255, 40), width=2)

    vurgu = (vurgu_kelime or "").lower()
    y = box_top + 26
    for line in lines:
        line_w = draw.textlength(line, font=font_sub)
        x = (WIDTH - line_w) / 2
        for w in line.split():
            temiz = w.strip(".,!?:;").lower()
            renk = (255, 214, 10) if (vurgu and vurgu in temiz) else (255, 255, 255)
            draw.text((x, y), w + " ", font=font_sub, fill=renk)
            x += draw.textlength(w + " ", font=font_sub)
        y += 66

    wm_w = draw.textlength(kanal_adi, font=font_wm)
    draw.text(((WIDTH - wm_w) / 2, HEIGHT - 150), kanal_adi, font=font_wm, fill=(215, 222, 232, 205))
    return ov


def elevenlabs_tts_uret(metin, cikti_mp3, api_key, voice_id, model_id="eleven_multilingual_v2"):
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    payload = {
        "text": metin,
        "model_id": model_id,
        "voice_settings": {
            "stability": 0.42,
            "similarity_boost": 0.80,
            "style": 0.38,
            "use_speaker_boost": True
        }
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "xi-api-key": api_key,
            "Accept": "audio/mpeg"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    with open(cikti_mp3, "wb") as f:
        f.write(data)


def gemini_tts_uret(metin, cikti_wav, api_key, model="gemini-3.8-flash-tts", voice_name="Charon", stil=""):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    prompt_text = f"{stil}\n\n{metin}".strip() if stil else metin
    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            }
        }
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    audio_b64 = res["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    pcm_bytes = base64.b64decode(audio_b64)
    with wave.open(cikti_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm_bytes)


async def edge_tts_uret(metin, ses, pitch, rate, ham_yol):
    communicate = edge_tts.Communicate(metin, ses, pitch=pitch, rate=rate)
    await communicate.save(ham_yol)


def ses_hazirla(ad, metin, ayarlar):
    motor = ayarlar.get("ses_motoru", "otomatik").lower()
    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    gm_key = os.environ.get("GEMINI_API_KEY", "").strip()
    ham_dosya = None

    if motor in ("otomatik", "elevenlabs") and el_key:
        try:
            mp3_yol = os.path.join(OUT_DIR, f"{ad}_el.mp3")
            elevenlabs_tts_uret(
                metin=metin,
                cikti_mp3=mp3_yol,
                api_key=el_key,
                voice_id=ayarlar.get("elevenlabs_voice_id", "JBFqnCBsd6RMkjVDRZzb"),
                model_id=ayarlar.get("elevenlabs_model", "eleven_multilingual_v2")
            )
            print(f"[{ad}] Ses motoru: ElevenLabs", flush=True)
            ham_dosya = mp3_yol
        except urllib.error.HTTPError as e:
            print(f"[{ad}] ElevenLabs HTTP {e.code}: {e.read().decode('utf-8', 'ignore')}", flush=True)
        except Exception as e:
            print(f"[{ad}] ElevenLabs hatası ({e}), yedek motora geçiliyor...", flush=True)

    if ham_dosya is None and motor in ("otomatik", "gemini") and gm_key:
        try:
            wav_yol = os.path.join(OUT_DIR, f"{ad}_gemini.wav")
            gemini_tts_uret(
                metin=metin,
                cikti_wav=wav_yol,
                api_key=gm_key,
                model=ayarlar.get("gemini_model", "gemini-3.8-flash-tts"),
                voice_name=ayarlar.get("gemini_ses", "Charon"),
                stil=ayarlar.get("gemini_stil", "")
            )
            print(f"[{ad}] Ses motoru: Gemini TTS ({ayarlar.get('gemini_ses', 'Charon')})", flush=True)
            ham_dosya = wav_yol
        except Exception as e:
            print(f"[{ad}] Gemini TTS hatası ({e}), Edge TTS'e geçiliyor...", flush=True)

    if ham_dosya is None:
        mp3_yol = os.path.join(OUT_DIR, f"{ad}_edge.mp3")
        edge_ses = ayarlar.get("edge_ses", "tr-TR-EmelNeural")
        asyncio.run(edge_tts_uret(
            metin,
            edge_ses,
            ayarlar.get("edge_pitch", "+0Hz"),
            ayarlar.get("edge_hiz", "+5%"),
            mp3_yol
        ))
        print(f"[{ad}] Ses motoru: Edge TTS ({edge_ses})", flush=True)
        ham_dosya = mp3_yol

    islenmis_yol = os.path.join(OUT_DIR, f"{ad}.m4a")
    sure_drone = bool(ayarlar.get("arkaplan_sesi", True))
    if sure_drone:
        sure = ses_suresi(ham_dosya) + 0.5
        filtre = (
            "[0:a]highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=10[v];"
            "[1:a]lowpass=f=135,volume=0.045[d];"
            "[v][d]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
        subprocess.run([
            "ffmpeg", "-y",
            "-i", ham_dosya,
            "-f", "lavfi", "-t", f"{sure:.3f}", "-i", "sine=frequency=56:sample_rate=44100",
            "-filter_complex", filtre,
            "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k",
            islenmis_yol
        ], check=True)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-i", ham_dosya,
            "-af", "highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=10",
            "-c:a", "aac", "-b:a", "192k",
            islenmis_yol
        ], check=True)

    return islenmis_yol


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


def sahne_video_uret(ad, sahne, geo_data, ayarlar, sahne_idx=1, toplam_sahne=6, kapanis_mi=False):
    islenmis_ses = ses_hazirla(ad, sahne["metin"], ayarlar)

    ek_sure = 0.70 if kapanis_mi else 0.30
    ham_sure = ses_suresi(islenmis_ses) + ek_sure
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    renk_rgb = hex_to_rgb(sahne.get("renk", "#38bdf8"))
    odak = sahne.get("odak", [42.0, 22.0])
    z0 = float(sahne.get("zoom_baslangic", 2.0))
    z1 = float(sahne.get("zoom_bitis", 2.8))
    z_min = min(z0, z1)

    kanal_adi = ayarlar.get("kanal_adi", "@senaryo")
    etiket = sahne.get("etiket", "BÖLÜM 1")
    zaman = sahne.get("zaman", "")
    tur = sahne.get("tur", "normal")

    harita_tuval, to_px = bolge_harita_tuvali_olustur(
        geo_data, odak[0], odak[1], z_min, sahne.get("ulke_kodlari", []), renk_rgb, sahne_turu=tur
    )
    overlay = statik_overlay_hazirla(
        renk_rgb, zaman, etiket, sahne["ust_baslik"], sahne["metin"],
        sahne.get("vurgu_kelime", ""), kanal_adi, kapanis_mi, sahne.get("alt_yazi")
    )
    font_pin = load_font(22, True)

    fuzeler = sahne.get("fuzeler", [])
    ucaklar = sahne.get("ucaklar", [])
    patlamalar = sahne.get("patlamalar", [])
    noktalar = sahne.get("noktalar", [])
    grid_efekt = bool(sahne.get("grid_efekt", False))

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

        oran = max(0.35, min(1.0, z_min / max(0.1, zoom)))
        crop_w = CANVAS_W * oran
        crop_h = CANVAS_H * oran
        left = (CANVAS_W - crop_w) / 2.0
        top = (CANVAS_H - crop_h) / 2.0

        cropped = harita_tuval.crop((int(left), int(top), int(left + crop_w), int(top + crop_h)))
        frame = cropped.resize((WIDTH, HEIGHT), Image.BICUBIC)
        draw = ImageDraw.Draw(frame, "RGBA")

        if grid_efekt:
            scan_y = int(progress * HEIGHT)
            draw.line([(0, scan_y), (WIDTH, scan_y)], fill=(*renk_rgb, 115), width=4)
            draw.rectangle([0, max(0, scan_y - 34), WIDTH, scan_y], fill=(*renk_rgb, 26))

        for fz in fuzeler:
            b0 = float(fz.get("baslangic", 0.0))
            b1 = float(fz.get("bitis", 0.8))
            if progress >= b0:
                t = (progress - b0) / max(0.01, b1 - b0)
                mx1, my1 = to_px(fz["kaynak"][0], fz["kaynak"][1])
                mx2, my2 = to_px(fz["hedef"][0], fz["hedef"][1])
                p1 = canvas_to_screen(mx1, my1, left, top, crop_w, crop_h)
                p2 = canvas_to_screen(mx2, my2, left, top, crop_w, crop_h)
                ciz_fuze_yayi(draw, p1, p2, hex_to_rgb(fz.get("renk", "#ff3b30")), t)

        for uc in ucaklar:
            b0 = float(uc.get("baslangic", 0.0))
            b1 = float(uc.get("bitis", 1.0))
            if b0 <= progress <= b1:
                t = (progress - b0) / max(0.01, b1 - b0)
                mx1, my1 = to_px(uc["kaynak"][0], uc["kaynak"][1])
                mx2, my2 = to_px(uc["hedef"][0], uc["hedef"][1])
                p1 = canvas_to_screen(mx1, my1, left, top, crop_w, crop_h)
                p2 = canvas_to_screen(mx2, my2, left, top, crop_w, crop_h)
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
                    ciz_ucak_ikonu(draw, ux, uy, angle, ur, boyut=24)

        for pt in patlamalar:
            b0 = float(pt.get("baslangic", 0.5))
            if progress >= b0:
                p = (progress - b0) / 0.28
                mx, my = to_px(pt["konum"][0], pt["konum"][1])
                px, py = canvas_to_screen(mx, my, left, top, crop_w, crop_h)
                ciz_patlama(draw, px, py, hex_to_rgb(pt.get("renk", "#ff9500")), p)

        for nk in noktalar:
            mx, my = to_px(nk["konum"][0], nk["konum"][1])
            px, py = canvas_to_screen(mx, my, left, top, crop_w, crop_h)
            ciz_sehir_noktasi(
                draw, px, py, nk["ad"], hex_to_rgb(nk.get("renk", "#38bdf8")),
                font_pin, progress, pulse=bool(nk.get("pulse", True))
            )

        # Üst/alt sabit arayüz
        frame.paste(overlay, (0, 0), overlay)

        # Alt ilerleme çubuğu (izlenme süresini artırır)
        genel_ilerleme = ((sahne_idx - 1) + progress) / max(1, toplam_sahne)
        bar_y = HEIGHT - 84
        draw_bar = ImageDraw.Draw(frame, "RGBA")
        draw_bar.rounded_rectangle([80, bar_y, WIDTH - 80, bar_y + 10], radius=5, fill=(255, 255, 255, 45))
        dolu_x = int(80 + (WIDTH - 160) * genel_ilerleme)
        draw_bar.rounded_rectangle([80, bar_y, max(86, dolu_x), bar_y + 10], radius=5, fill=(*renk_rgb, 240))

        # Yumuşak sahne giriş/çıkış kararması (0.18 sn)
        fade_kare = int(0.18 * FPS)
        if k < fade_kare:
            alpha = int(175 * (1.0 - k / max(1, fade_kare)))
            fade = Image.new("RGBA", (WIDTH, HEIGHT), (4, 6, 12, alpha))
            frame.paste(fade, (0, 0), fade)
        elif k > toplam_kare - fade_kare:
            alpha = int(175 * ((k - (toplam_kare - fade_kare)) / max(1, fade_kare)))
            fade = Image.new("RGBA", (WIDTH, HEIGHT), (4, 6, 12, alpha))
            frame.paste(fade, (0, 0), fade)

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
    parcalar = []
    toplam = len(data["sahneler"]) + (1 if "kapanis" in data else 0)
    for idx, sahne in enumerate(data["sahneler"], start=1):
        parcalar.append(sahne_video_uret(f"sahne_{idx}", sahne, geo_data, data, sahne_idx=idx, toplam_sahne=toplam, kapanis_mi=False))

    if "kapanis" in data:
        parcalar.append(sahne_video_uret("kapanis", data["kapanis"], geo_data, data, sahne_idx=toplam, toplam_sahne=toplam, kapanis_mi=True))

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
