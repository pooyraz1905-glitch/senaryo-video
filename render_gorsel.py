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
    toplam_agirlik = sum(agirlik
