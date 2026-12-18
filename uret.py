import asyncio
import json
import os
import subprocess
import edge_tts
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
FPS = 30
OUT_DIR = "cikti"
os.makedirs(OUT_DIR, exist_ok=True)


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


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


async def ses_uret(metin, ses, dosya_yolu):
    communicate = edge_tts.Communicate(metin, ses, rate="+4%")
    await communicate.save(dosya_yolu)


def ses_suresi(dosya_yolu):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        dosya_yolu
    ]
    out = subprocess.check_output(cmd).decode().strip()
    return float(out)


def arka_plan_hazirla(renk_rgb, merkez, progress, harita_img=None):
    img = Image.new("RGB", (WIDTH, HEIGHT), (10, 14, 22))
    draw = ImageDraw.Draw(img, "RGBA")

    # Hafif ızgara (radar/harita estetiği)
    grid_step = 90
    for x in range(0, WIDTH, grid_step):
        draw.line([(x, 0), (x, HEIGHT)], fill=(255, 255, 255, 14), width=1)
    for y in range(0, HEIGHT, grid_step):
        draw.line([(0, y), (WIDTH, y)], fill=(255, 255, 255, 14), width=1)

    # İsteğe bağlı harita.png varsa zoom efektiyle yerleştir
    if harita_img is not None:
        zoom = 1.0 + 0.14 * progress
        nw = int(WIDTH * zoom)
        nh = int(WIDTH * harita_img.height / harita_img.width * zoom)
        resized = harita_img.resize((nw, nh), Image.LANCZOS)
        px = (WIDTH - nw) // 2
        py = (HEIGHT - nh) // 2 - 60
        img.paste(resized, (px, py), resized if resized.mode == "RGBA" else None)

    # Radar halkaları
    cx = int(merkez[0] * WIDTH)
    cy = int(merkez[1] * HEIGHT)
    for i in range(3):
        phase = (progress * 1.6 + i * 0.33) % 1.0
        radius = int(40 + phase * 360)
        alpha = int((1.0 - phase) * 180)
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            outline=(*renk_rgb, alpha),
            width=4
        )
    draw.ellipse([cx - 18, cy - 18, cx + 18, cy + 18], fill=(*renk_rgb, 230))
    draw.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], outline=(*renk_rgb, 160), width=3)

    # Köşe HUD parantezleri
    m = 56
    blen = 64
    c = (255, 255, 255, 130)
    for (x, y, dx, dy) in [
        (m, m, 1, 1), (WIDTH - m, m, -1, 1),
        (m, HEIGHT - m, 1, -1), (WIDTH - m, HEIGHT - m, -1, -1)
    ]:
        draw.line([(x, y), (x + dx * blen, y)], fill=c, width=4)
        draw.line([(x, y), (x, y + dy * blen)], fill=c, width=4)

    return img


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


def sahne_video_uret(index, sahne, kanal_adi, bolum_etiketi, ses_adi, harita_img):
    ses_yolu = os.path.join(OUT_DIR, f"sahne_{index}.mp3")
    asyncio.run(ses_uret(sahne["metin"], ses_adi, ses_yolu))
    ham_sure = ses_suresi(ses_yolu) + 0.35
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    renk_rgb = hex_to_rgb(sahne.get("renk", "#ff3b30"))
    merkez = sahne.get("merkez", [0.5, 0.45])
    vurgu = sahne.get("vurgu_kelime", "").lower()

    font_tag = load_font(34, True)
    font_head = load_font(56, True)
    font_sub = load_font(52, True)
    font_wm = load_font(32, True)

    mp4_yolu = os.path.join(OUT_DIR, f"sahne_{index}.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-i", ses_yolu,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-af", "apad",
        "-c:a", "aac",
        "-t", f"{sure:.3f}",
        mp4_yolu
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for k in range(toplam_kare):
        progress = k / max(1, toplam_kare - 1)
        frame = arka_plan_hazirla(renk_rgb, merkez, progress, harita_img)
        draw = ImageDraw.Draw(frame, "RGBA")

        # Üst bölüm etiketi
        draw.rounded_rectangle([WIDTH // 2 - 140, 110, WIDTH // 2 + 140, 174], radius=16, fill=(*renk_rgb, 230))
        tw = draw.textlength(bolum_etiketi, font=font_tag)
        draw.text(((WIDTH - tw) / 2, 123), bolum_etiketi, font=font_tag, fill=(255, 255, 255))

        # Üst başlık
        ust = sahne["ust_baslik"]
        uw = draw.textlength(ust, font=font_head)
        draw.text(((WIDTH - uw) / 2, 220), ust, font=font_head, fill=(255, 255, 255))

        # Alt dinamik altyazı kutusu
        lines = metin_satirla(draw, sahne["metin"], font_sub, WIDTH - 180)
        box_h = len(lines) * 74 + 60
        box_top = HEIGHT - 340 - box_h
        draw.rounded_rectangle([70, box_top, WIDTH - 70, box_top + box_h], radius=24, fill=(0, 0, 0, 175))

        y = box_top + 30
        for line in lines:
            words = line.split()
            line_w = draw.textlength(line, font=font_sub)
            x = (WIDTH - line_w) / 2
            for w in words:
                temiz = w.strip(".,!?:;").lower()
                renk = (255, 214, 10) if (vurgu and vurgu in temiz) else (255, 255, 255)
                draw.text((x, y), w + " ", font=font_sub, fill=renk)
                x += draw.textlength(w + " ", font=font_sub)
            y += 74

        # Alt kanal adı
        wm_w = draw.textlength(kanal_adi, font=font_wm)
        draw.text(((WIDTH - wm_w) / 2, HEIGHT - 150), kanal_adi, font=font_wm, fill=(200, 200, 210, 200))

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg sahne {index} hata verdi (kod: {proc.returncode})")
    return mp4_yolu


def final_video_uret(final_data, kanal_adi, ses_adi):
    ses_yolu = os.path.join(OUT_DIR, "final.mp3")
    asyncio.run(ses_uret(final_data["metin"], ses_adi, ses_yolu))
    ham_sure = ses_suresi(ses_yolu) + 0.8
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    font_title = load_font(68, True)
    font_opt = load_font(46, True)
    font_cta = load_font(40, False)
    font_wm = load_font(32, True)

    mp4_yolu = os.path.join(OUT_DIR, "final.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-i", ses_yolu,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-af", "apad",
        "-c:a", "aac",
        "-t", f"{sure:.3f}",
        mp4_yolu
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for k in range(toplam_kare):
        progress = k / max(1, toplam_kare - 1)
        frame = arka_plan_hazirla((255, 214, 10), [0.5, 0.5], progress, None)
        draw = ImageDraw.Draw(frame, "RGBA")

        t = final_data["baslik"]
        tw = draw.textlength(t, font=font_title)
        draw.text(((WIDTH - tw) / 2, 340), t, font=font_title, fill=(255, 214, 10))

        # Seçenek A
        draw.rounded_rectangle([90, 580, WIDTH - 90, 780], radius=28, fill=(255, 59, 48, 220))
        a_lines = metin_satirla(draw, final_data["secenek_a"], font_opt, WIDTH - 260)
        ay = 680 - (len(a_lines) * 56) // 2
        for l in a_lines:
            lw = draw.textlength(l, font=font_opt)
            draw.text(((WIDTH - lw) / 2, ay), l, font=font_opt, fill=(255, 255, 255))
            ay += 56

        # Seçenek B
        draw.rounded_rectangle([90, 860, WIDTH - 90, 1060], radius=28, fill=(10, 132, 255, 220))
        b_lines = metin_satirla(draw, final_data["secenek_b"], font_opt, WIDTH - 260)
        by = 960 - (len(b_lines) * 56) // 2
        for l in b_lines:
            lw = draw.textlength(l, font=font_opt)
            draw.text(((WIDTH - lw) / 2, by), l, font=font_opt, fill=(255, 255, 255))
            by += 56

        # Çağrı metni
        c_lines = metin_satirla(draw, final_data["cagri"], font_cta, WIDTH - 180)
        cy = 1200
        for l in c_lines:
            lw = draw.textlength(l, font=font_cta)
            draw.text(((WIDTH - lw) / 2, cy), l, font=font_cta, fill=(240, 240, 245))
            cy += 58

        wm_w = draw.textlength(kanal_adi, font=font_wm)
        draw.text(((WIDTH - wm_w) / 2, HEIGHT - 150), kanal_adi, font=font_wm, fill=(200, 200, 210, 200))

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg final hata verdi (kod: {proc.returncode})")
    return mp4_yolu


def main():
    with open("senaryo.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    harita_img = None
    if os.path.exists("harita.png"):
        harita_img = Image.open("harita.png").convert("RGBA")

    kanal = data.get("kanal_adi", "@senaryo")
    bolum = data.get("bolum_etiketi", "BÖLÜM 1")
    ses = data.get("ses", "tr-TR-AhmetNeural")

    parcalar = []
    for idx, sahne in enumerate(data["sahneler"], start=1):
        parcalar.append(sahne_video_uret(idx, sahne, kanal, bolum, ses, harita_img))

    if "final" in data:
        parcalar.append(final_video_uret(data["final"], kanal, ses))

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
