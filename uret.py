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
            draw.text((gx + 6, 36), lbl, font=font_grid, fill=(140, 180, 230,
