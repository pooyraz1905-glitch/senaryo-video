import asyncio
import base64
import json
import math
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import wave
import edge_tts
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 1080, 1920
FPS = 30
OUT_DIR = "cikti"
os.makedirs(OUT_DIR, exist_ok=True)
SFX_CACHE = {}


def hex_to_rgb(h):
    h = (h or "#38bdf8").lstrip("#")
    if len(h) != 6:
        return (56, 189, 248)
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


def metin_satirla(draw, text, font, max_width):
    words = (text or "").split()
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


def cumlelere_bol(metin, max_karakter=78):
    metin = " ".join((metin or "").split())
    if not metin:
        return []
    ham = re.split(r"(?<=[.!?…])\s+", metin)
    sonuc = []
    for c in ham:
        c = c.strip()
        if not c:
            continue
        if len(c) <= max_karakter:
            sonuc.append(c)
        else:
            parcalar = re.split(r"(?<=[,;:])\s+", c)
            tampon = ""
            for p in parcalar:
                if tampon and len(tampon) + 1 + len(p) > max_karakter:
                    sonuc.append(tampon.strip())
                    tampon = p
                else:
                    tampon = (tampon + " " + p).strip()
            if tampon:
                sonuc.append(tampon.strip())
    return sonuc or [metin]


def ses_suresi(dosya_yolu):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        dosya_yolu
    ]).decode().strip()
    return float(out)


def sessizlikleri_bul(ses_yolu, noise_db="-30dB", min_dur=0.20):
    proc = subprocess.run([
        "ffmpeg", "-i", ses_yolu,
        "-af", f"silencedetect=noise={noise_db}:d={min_dur}",
        "-f", "null", "-"
    ], capture_output=True, text=True)
    log = proc.stderr or ""
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", log)]
    noktalar = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else s
        noktalar.append((s + e) / 2.0)
    return noktalar


def dosya_indir(url, hedef, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        with open(hedef, "wb") as f:
            f.write(resp.read())


def sfx_karistir(idx, sahne, ana_ses_yolu):
    sfx_url = str(sahne.get("sfx_url", "")).strip()
    if not sfx_url:
        return ana_ses_yolu

    try:
        seviye = float(sahne.get("sfx_seviye", 0.35))
        seviye = max(0.01, min(1.0, seviye))
    except (TypeError, ValueError):
        seviye = 0.35

    try:
        gecikme = float(sahne.get("sfx_gecikme", 0.0))
        gecikme = max(0.0, gecikme)
    except (TypeError, ValueError):
        gecikme = 0.0

    delay_ms = int(round(gecikme * 1000))
    sfx_mix = os.path.join(OUT_DIR, f"sahne_{idx}_sfx_mix.m4a")

    try:
        if sfx_url in SFX_CACHE and os.path.exists(SFX_CACHE[sfx_url]):
            sfx_ham = SFX_CACHE[sfx_url]
        else:
            parsed = urllib.parse.urlparse(sfx_url)
            ext = os.path.splitext(parsed.path)[1].lower()
            if ext not in (".mp3", ".wav", ".m4a", ".ogg"):
                ext = ".mp3"
            sfx_ham = os.path.join(OUT_DIR, f"sfx_cache_{len(SFX_CACHE) + 1}{ext}")
            dosya_indir(sfx_url, sfx_ham, timeout=15)
            SFX_CACHE[sfx_url] = sfx_ham

        if os.path.getsize(sfx_ham) < 200:
            print(f"[sahne_{idx}] UYARI: SFX dosyası çok küçük, atlandı: {sfx_url}", flush=True)
            return ana_ses_yolu

        filtre = (
            f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo[ana];"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={seviye:.3f},adelay={delay_ms}|{delay_ms}[sfx];"
            f"[ana][sfx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[out]"
        )
        subprocess.run([
            "ffmpeg", "-y",
            "-i", ana_ses_yolu,
            "-i", sfx_ham,
            "-filter_complex", filtre,
            "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            sfx_mix
        ], check=True)
        print(f"[sahne_{idx}] SFX eklendi: {sfx_url} (seviye={seviye}, gecikme={gecikme}s)", flush=True)
        return sfx_mix
    except Exception as e:
        print(f"[sahne_{idx}] UYARI: SFX eklenemedi ({e}), normal sesle devam ediliyor.", flush=True)
        return ana_ses_yolu


def gcloud_tts_uret(metin, cikti_mp3, api_key, voice_name="tr-TR-Chirp3-HD-Charon"):
    url = f"https://texttospeech.googleapis.com/v1/text:synthesize?key={api_key}"
    payload = {
        "input": {"text": metin.strip()},
        "voice": {
            "languageCode": "tr-TR",
            "name": voice_name
        },
        "audioConfig": {
            "audioEncoding": "MP3"
        }
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    audio_b64 = res["audioContent"]
    with open(cikti_mp3, "wb") as f:
        f.write(base64.b64decode(audio_b64))


def gemini_tts_uret(metin, cikti_wav, api_key, model="gemini-3.8-flash-tts", voice_name="Charon"):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": metin.strip()}]}],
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
    with urllib.request.urlopen(req, timeout=90) as resp:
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


def tek_seferde_ses_uret_ve_bol(sahneler, ayarlar):
    birlesik_metin = " ... \n\n".join(s["metin"].strip() for s in sahneler)
    motor = str(ayarlar.get("ses_motoru", "elevenlabs_php")).strip().lower()
    ham_dosya = None

    # 1) PHP sunucusunun ElevenLabs ile üretip gönderdiği veya panelden yüklenen hazır MP3
    hazir_ses_url = str(ayarlar.get("hazir_ses_url", "")).strip()
    if hazir_ses_url:
        try:
            mp3_yol = os.path.join(OUT_DIR, "hazir_elevenlabs.mp3")
            dosya_indir(hazir_ses_url, mp3_yol)
            if os.path.getsize(mp3_yol) > 1000:
                print(f"[TUM_SES] Sunucudan hazır ses indirildi: {hazir_ses_url}", flush=True)
                ham_dosya = mp3_yol
        except Exception as e:
            print(f"[TUM_SES] Hazır ses indirilemedi: {e}", flush=True)

    # 2) Seçili motor: Google Cloud TTS
    gc_key = os.environ.get("GOOGLE_TTS_API_KEY", "").strip()
    if ham_dosya is None and motor == "gcloud_tts" and gc_key:
        try:
            mp3_yol = os.path.join(OUT_DIR, "tum_gcloud.mp3")
            gcloud_ses = ayarlar.get("gcloud_ses", "tr-TR-Chirp3-HD-Charon")
            gcloud_tts_uret(birlesik_metin, mp3_yol, gc_key, gcloud_ses)
            print(f"[TUM_SES] Google Cloud TTS kullanıldı ({gcloud_ses})", flush=True)
            ham_dosya = mp3_yol
        except Exception as e:
            print(f"[TUM_SES] Google Cloud TTS hatası: {e}", flush=True)

    # 3) Seçili motor (veya yedek): Gemini TTS
    gm_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if ham_dosya is None and (motor == "gemini_tts" or motor == "elevenlabs_php") and gm_key:
        try:
            wav_yol = os.path.join(OUT_DIR, "tum_gemini.wav")
            gemini_tts_uret(
                metin=birlesik_metin,
                cikti_wav=wav_yol,
                api_key=gm_key,
                model=ayarlar.get("gemini_model", "gemini-3.8-flash-tts"),
                voice_name=ayarlar.get("gemini_ses", "Charon")
            )
            print(f"[TUM_SES] Gemini TTS kullanıldı ({ayarlar.get('gemini_ses', 'Charon')})", flush=True)
            ham_dosya = wav_yol
        except Exception as e:
            print(f"[TUM_SES] Gemini TTS hatası: {e}", flush=True)

    # 4) Seçili motor (veya son yedek): Edge TTS
    if ham_dosya is None:
        mp3_yol = os.path.join(OUT_DIR, "tum_edge.mp3")
        edge_ses = ayarlar.get("edge_ses", "tr-TR-AhmetNeural")
        asyncio.run(edge_tts_uret(
            birlesik_metin, edge_ses,
            ayarlar.get("edge_pitch", "+0Hz"),
            ayarlar.get("edge_hiz", "+4%"),
            mp3_yol
        ))
        print(f"[TUM_SES] Edge TTS kullanıldı ({edge_ses})", flush=True)
        ham_dosya = mp3_yol

    islenmis_tum = os.path.join(OUT_DIR, "tum_ses.m4a")
    toplam_sure = ses_suresi(ham_dosya)
    if bool(ayarlar.get("arkaplan_sesi", True)):
        filtre = (
            "[0:a]highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=10,aformat=sample_rates=44100:channel_layouts=stereo[v];"
            "[1:a]lowpass=f=135,volume=0.04,aformat=sample_rates=44100:channel_layouts=stereo[d];"
            "[v][d]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
        subprocess.run([
            "ffmpeg", "-y", "-i", ham_dosya,
            "-f", "lavfi", "-t", f"{toplam_sure + 0.5:.3f}", "-i", "sine=frequency=56:sample_rate=44100",
            "-filter_complex", filtre, "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", islenmis_tum
        ], check=True)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-i", ham_dosya,
            "-af", "highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=10",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", islenmis_tum
        ], check=True)

    agirliklar = [max(1, len(re.sub(r"\s+", "", s["metin"]))) for s in sahneler]
    toplam_agirlik = sum(agirliklar)
    sessizlikler = sessizlikleri_bul(ham_dosya, noise_db="-30dB", min_dur=0.20)

    sinirlar = [0.0]
    birikimli = 0
    for i in range(len(sahneler) - 1):
        birikimli += agirliklar[i]
        hedef = toplam_sure * (birikimli / toplam_agirlik)
        onceki = sinirlar[-1] + 0.8
        adaylar = [t for t in sessizlikler if onceki < t < toplam_sure - 0.8 and abs(t - hedef) <= 1.6]
        kesim = min(adaylar, key=lambda t: abs(t - hedef)) if adaylar else max(onceki, hedef)
        sinirlar.append(kesim)
    sinirlar.append(toplam_sure)

    parca_sesler = []
    for i in range(len(sahneler)):
        t0, t1 = sinirlar[i], sinirlar[i + 1]
        parca_yol = os.path.join(OUT_DIR, f"sahne_{i + 1}.m4a")
        subprocess.run([
            "ffmpeg", "-y",
            "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}",
            "-i", islenmis_tum,
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            parca_yol
        ], check=True)
        parca_sesler.append(parca_yol)
        print(f"[sahne_{i + 1}] Kesildi: {t0:.2f}s -> {t1:.2f}s ({t1 - t0:.2f}s)", flush=True)

    return parca_sesler


def statik_overlay_hazirla(renk_rgb, etiket, ust_baslik, kanal_adi):
    ov = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov, "RGBA")

    font_tag = load_font(34, True)
    font_head = load_font(52, True)
    font_wm = load_font(32, True)

    for y in range(0, 340, 4):
        alpha = int(205 * (1.0 - y / 340.0))
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 8, 15, alpha))
    for y in range(HEIGHT - 440, HEIGHT, 4):
        t = (y - (HEIGHT - 440)) / 440.0
        alpha = int(225 * t)
        draw.rectangle([0, y, WIDTH, y + 4], fill=(5, 8, 15, alpha))

    if etiket:
        tw = draw.textlength(etiket, font=font_tag)
        pad = 30
        rx1 = int(WIDTH // 2 - tw / 2 - pad)
        rx2 = int(WIDTH // 2 + tw / 2 + pad)
        draw.rounded_rectangle([rx1, 102, rx2, 166], radius=16, fill=(*renk_rgb, 238))
        draw.text(((WIDTH - tw) / 2, 115), etiket, font=font_tag, fill=(255, 255, 255))

    if ust_baslik:
        lines_h = metin_satirla(draw, ust_baslik, font_head, WIDTH - 140)
        yh = 204
        for lh in lines_h[:2]:
            uw = draw.textlength(lh, font=font_head)
            draw.text(((WIDTH - uw) / 2 + 2, yh + 2), lh, font=font_head, fill=(0, 0, 0, 185))
            draw.text(((WIDTH - uw) / 2, yh), lh, font=font_head, fill=(255, 255, 255))
            yh += 64

    wm_w = draw.textlength(kanal_adi, font=font_wm)
    draw.text(((WIDTH - wm_w) / 2, HEIGHT - 142), kanal_adi, font=font_wm, fill=(220, 226, 236, 205))
    return ov


def cumle_overlay_hazirla(cumle_metni, vurgu_kelime):
    ov = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov, "RGBA")
    font_sub = load_font(40, True)

    lines = metin_satirla(draw, cumle_metni, font_sub, WIDTH - 190)
    satir_yuk = 56
    box_h = len(lines) * satir_yuk + 34
    box_top = HEIGHT - 230 - box_h
    draw.rounded_rectangle(
        [75, box_top, WIDTH - 75, box_top + box_h],
        radius=18, fill=(6, 10, 18, 188),
        outline=(255, 255, 255, 42), width=2
    )

    vurgu = (vurgu_kelime or "").lower()
    y = box_top + 17
    for line in lines:
        line_w = draw.textlength(line, font=font_sub)
        x = (WIDTH - line_w) / 2
        for w in line.split():
            temiz = w.strip(".,!?:;…").lower()
            renk = (255, 214, 10) if (vurgu and vurgu in temiz) else (255, 255, 255)
            draw.text((x, y), w + " ", font=font_sub, fill=renk)
            x += draw.textlength(w + " ", font=font_sub)
        y += satir_yuk
    return ov


def sahne_uret(idx, toplam, sahne, islenmis_ses, ayarlar):
    ad = f"sahne_{idx}"
    islenmis_ses = sfx_karistir(idx, sahne, islenmis_ses)
    ham_sure = ses_suresi(islenmis_ses) + 0.15
    toplam_kare = max(1, int(ham_sure * FPS))
    sure = toplam_kare / FPS

    gorsel_yolu = os.path.join(OUT_DIR, f"{ad}_img")
    dosya_indir(sahne["gorsel_url"], gorsel_yolu)
    kaynak = Image.open(gorsel_yolu).convert("RGB")
    tuval = ImageOps.fit(kaynak, (int(WIDTH * 1.18), int(HEIGHT * 1.18)), method=Image.BICUBIC)
    tw, th = tuval.size

    renk_rgb = hex_to_rgb(sahne.get("renk", "#38bdf8"))
    overlay = statik_overlay_hazirla(
        renk_rgb,
        sahne.get("etiket", f"SAHNE {idx}"),
        sahne.get("ust_baslik", ""),
        ayarlar.get("kanal_adi", "@senaryo_adi")
    )

    cumleler = cumlelere_bol(sahne["metin"], max_karakter=78)
    cumle_ovlar = [cumle_overlay_hazirla(c, sahne.get("vurgu_kelime", "")) for c in cumleler]
    c_agirlik = [max(1, len(c)) for c in cumleler]
    c_toplam = sum(c_agirlik)
    c_sinirlar = []
    acc = 0.0
    for w in c_agirlik:
        acc += w / c_toplam
        c_sinirlar.append(acc)

    mp4_yolu = os.path.join(OUT_DIR, f"{ad}.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "-",
        "-i", islenmis_ses,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-af", "apad",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-t", f"{sure:.3f}",
        mp4_yolu
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    zoom_in = (idx % 2 == 1)

    for k in range(toplam_kare):
        progress = k / max(1, toplam_kare - 1)
        ease = 0.5 - 0.5 * math.cos(math.pi * progress)
        z = (1.0 + 0.14 * ease) if zoom_in else (1.14 - 0.14 * ease)
        cw = tw / z
        ch = th / z
        left = (tw - cw) / 2.0
        top = (th - ch) / 2.0
        cropped = tuval.crop((int(left), int(top), int(left + cw), int(top + ch)))
        frame = cropped.resize((WIDTH, HEIGHT), Image.BICUBIC)
        frame.paste(overlay, (0, 0), overlay)

        aktif_idx = len(cumle_ovlar) - 1
        for ci, sinir in enumerate(c_sinirlar):
            if progress <= sinir:
                aktif_idx = ci
                break
        frame.paste(cumle_ovlar[aktif_idx], (0, 0), cumle_ovlar[aktif_idx])

        genel = ((idx - 1) + progress) / max(1, toplam)
        bar_y = HEIGHT - 82
        dbar = ImageDraw.Draw(frame, "RGBA")
        dbar.rounded_rectangle([80, bar_y, WIDTH - 80, bar_y + 10], radius=5, fill=(255, 255, 255, 45))
        dolu_x = int(80 + (WIDTH - 160) * genel)
        dbar.rounded_rectangle([80, bar_y, max(86, dolu_x), bar_y + 10], radius=5, fill=(*renk_rgb, 240))

        fk = int(0.18 * FPS)
        if k < fk:
            a = int(170 * (1.0 - k / max(1, fk)))
            fade = Image.new("RGBA", (WIDTH, HEIGHT), (4, 6, 12, a))
            frame.paste(fade, (0, 0), fade)
        elif k > toplam_kare - fk:
            a = int(170 * ((k - (toplam_kare - fk)) / max(1, fk)))
            fade = Image.new("RGBA", (WIDTH, HEIGHT), (4, 6, 12, a))
            frame.paste(fade, (0, 0), fade)

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg {ad} hata verdi (kod: {proc.returncode})")
    return mp4_yolu


def main():
    senaryo_url = os.environ.get("SENARYO_URL", "").strip()
    if not senaryo_url:
        raise RuntimeError("SENARYO_URL boş!")

    senaryo_yol = os.path.join(OUT_DIR, "senaryo.json")
    dosya_indir(senaryo_url, senaryo_yol)
    with open(senaryo_yol, "r", encoding="utf-8") as f:
        data = json.load(f)

    sahneler = data.get("sahneler", [])
    if not sahneler:
        raise RuntimeError("Senaryoda sahne yok!")

    parca_sesler = tek_seferde_ses_uret_ve_bol(sahneler, data)

    parcalar = []
    for i, s in enumerate(sahneler, start=1):
        parcalar.append(sahne_uret(i, len(sahneler), s, parca_sesler[i - 1], data))

    liste_yolu = os.path.join(OUT_DIR, "liste.txt")
    with open(liste_yolu, "w", encoding="utf-8") as f:
        for p in parcalar:
            f.write(f"file '{os.path.abspath(p)}'\n")

    final_cikti = os.path.join(OUT_DIR, "sonuc_reels.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", liste_yolu,
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        final_cikti
    ], check=True)
    print(f"Hazır: {final_cikti}", flush=True)


if __name__ == "__main__":
    main()
