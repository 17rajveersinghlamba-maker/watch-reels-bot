import asyncio
import json
import math
import os
import random
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

import edge_tts
from PIL import Image, ImageDraw, ImageFont

# ==============================================================================
# CONFIGURATION
# ==============================================================================
BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
VOICE = "en-US-ChristopherNeural"
WIDTH, HEIGHT = 1080, 1920
FPS = 30
GRAPH_API_VERSION = "v24.0"

FALLBACK_FACTS = [
    {
        "hook": "Why do luxury watches cost more than a sports car?",
        "fact": "Inside a mechanical Patek Philippe, over one thousand microscopic parts are hand-finished for months. A single tourbillon cage weighs less than a paperclip yet defies gravity every second.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Microscopic engineering that defies gravity. Which complication do you respect most? #watches #horology #luxurywatches #watchcollector #thechronoarchive",
    },
    {
        "hook": "The watch that saved the Apollo 13 astronauts.",
        "fact": "When an oxygen tank exploded in space, digital systems failed. Astronauts timed a critical fourteen-second engine burn using a mechanical Omega Speedmaster, bringing the crew safely home.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Fourteen seconds that saved three lives in deep space. Pure mechanical reliability. #omegaspeedmaster #moonwatch #horology #watchhistory #thechronoarchive",
    },
    {
        "hook": "Why every watch advertisement shows ten-ten.",
        "fact": "Look closely at almost any luxury watch display. The hands are set to ten past ten to frame the brand logo cleanly and create a subtle upward smile that feels welcoming.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Once you notice the 10:10 rule, you see it everywhere. #watchmaking #luxurywatches #horology #watchfacts #thechronoarchive",
    },
    {
        "hook": "Why Rolex melts its own gold inside a secret foundry.",
        "fact": "Instead of buying gold from outside suppliers, Rolex operates its own private foundry in Geneva. They cast custom eighteen-karat alloys like Everose so the color never fades over decades.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "In-house metallurgy at its finest. Would you pick Everose or classic yellow gold? #rolex #watchmaking #horology #luxurytimepiece #thechronoarchive",
    },
    {
        "hook": "The secret reason mechanical watches contain real rubies.",
        "fact": "Those crimson jewels inside an open caseback are synthetic corundum. Positioned at high-friction gear pivots, they reduce metal wear so a fine watch can run accurately for centuries.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Not for decoration—pure frictionless engineering. #mechanicalwatch #horology #watchmovement #watchnerd #thechronoarchive",
    },
    {
        "hook": "How a watch saved an entire Swiss industry in 1983.",
        "fact": "Cheap Japanese quartz watches nearly wiped out Swiss watchmaking in the seventies. Switzerland fought back by inventing the ultra-thin plastic Swatch, funding the revival of luxury mechanical icons.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "The comeback that saved Swiss horology forever. #swisswatches #watchhistory #horology #mechanicalwatch #thechronoarchive",
    },
    {
        "hook": "Why deep-sea dive watches have a tiny helium valve.",
        "fact": "During saturation dives, microscopic helium atoms seep inside a watch case. As divers decompress, trapped gas can blow the crystal right off unless a one-way valve releases the pressure.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Built for pressures no human could survive unprotected. #divewatch #horology #seadweller #watchtech #thechronoarchive",
    },
    {
        "hook": "Why high-end watch dials are baked in fire at eight hundred degrees.",
        "fact": "Grand Feu enamel dials are painted with crushed glass powder and fired repeatedly in a kiln. Most crack during cooling, making every surviving dial a glass masterpiece that never fades.",
        "outro": "Follow The Chrono Archive for daily horology.",
        "caption": "Crushed glass, extreme heat, and zero room for error. #grandfeu #enameldial #hautehorlogerie #watchcollector #thechronoarchive",
    },
]


# ==============================================================================
# STEP 1: GENERATE WATCH SCRIPT (GEMINI FREE TIER WITH CURATED FALLBACK)
# ==============================================================================
def get_watch_script():
    print("[1/6] Generating luxury watch script...", flush=True)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        prompt = (
            "Write a gripping 18-second luxury watch Reel script for 'THE CHRONO ARCHIVE'. "
            "Return ONLY valid JSON with keys: 'hook' (max 10 words, punchy opening question or statement), "
            "'fact' (32 to 42 words, fascinating true horology engineering or history fact), "
            "'outro' (exactly 'Follow The Chrono Archive for daily horology.'), "
            "'caption' (Instagram caption under 180 chars with 4 watch hashtags). No markdown."
        )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-3.5-flash-lite:generateContent?key={urllib.parse.quote(api_key)}"
        )
        payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                raw_text = raw_text.replace("```json", "").replace("```", "").strip()
                parsed = json.loads(raw_text)
                if all(k in parsed for k in ("hook", "fact", "outro", "caption")):
                    print("      -> Generated fresh script using Gemini API.", flush=True)
                    return parsed
        except Exception as exc:
            print(f"      -> Gemini API skipped ({exc}); using curated horology archive.", flush=True)

    choice = random.choice(FALLBACK_FACTS)
    print(f"      -> Selected archive topic: {choice['hook']}", flush=True)
    return choice


# ==============================================================================
# STEP 2: GENERATE VOICEOVER & WORD TIMINGS WITH EDGE-TTS
# ==============================================================================
async def synthesize_voice(full_text, audio_path):
    communicate = edge_tts.Communicate(full_text, VOICE, rate="-3%", pitch="-2Hz")
    word_timings = []
    with open(audio_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start_sec = chunk["offset"] / 10_000_000.0
                dur_sec = chunk["duration"] / 10_000_000.0
                word_timings.append(
                    {
                        "word": chunk["text"],
                        "start": start_sec,
                        "end": start_sec + max(dur_sec, 0.12),
                    }
                )
    return word_timings


def build_voiceover(script_data, mp3_path):
    print("[2/6] Generating ChristopherNeural voiceover & caption timings...", flush=True)
    full_text = f"{script_data['hook']} {script_data['fact']} {script_data['outro']}"
    timings = asyncio.run(synthesize_voice(full_text, mp3_path))
    if not os.path.exists(mp3_path) or os.path.getsize(mp3_path) < 1000:
        raise RuntimeError("Edge TTS failed to create a valid voiceover MP3.")

    # Fallback evenly-spaced timings if Edge TTS omits WordBoundary events
    if not timings:
        words = full_text.split()
        est_dur = max(14.0, len(words) * 0.36)
        step = est_dur / max(len(words), 1)
        timings = [
            {"word": w, "start": i * step, "end": (i + 1) * step}
            for i, w in enumerate(words)
        ]
    print(f"      -> Voiceover saved ({os.path.getsize(mp3_path) // 1024} KB, {len(timings)} words).", flush=True)
    return timings


# ==============================================================================
# STEP 3: GENERATE SUBTLE AMBIENT LUXURY MUSIC (ROYALTY-FREE SYNTH PAD)
# ==============================================================================
def generate_ambient_bed(wav_path, duration_sec):
    print("[3/6] Synthesizing subtle luxury background score...", flush=True)
    sample_rate = 44100
    total_samples = int(sample_rate * duration_sec)
    # Deep D-minor 9th ambient chord frequencies (Hz)
    freqs = [73.42, 110.00, 146.83, 174.61, 220.00, 261.63]
    with wave.open(wav_path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk_size = 4410
        for start in range(0, total_samples, chunk_size):
            end = min(start + chunk_size, total_samples)
            buf = bytearray()
            for n in range(start, end):
                t = n / sample_rate
                env = min(1.0, t / 1.5) * min(1.0, max(0.0, (duration_sec - t) / 1.5))
                lfo = 0.75 + 0.25 * math.sin(2.0 * math.pi * 0.18 * t)
                val = 0.0
                for idx, f in enumerate(freqs):
                    val += math.sin(2.0 * math.pi * f * t + idx * 0.7) / (idx + 1.4)
                sample = int(max(-32767, min(32767, val * env * lfo * 1800)))
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(buf)


# ==============================================================================
# STEP 4: RENDER 1080x1920 LUXURY HOROLOGY VIDEO FRAMES + FFMPEG ENCODE
# ==============================================================================
def load_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def build_static_backdrop(scene_seed):
    """Creates a rich 1080x1920 obsidian & brushed-gold watch dial base image."""
    img = Image.new("RGB", (WIDTH, HEIGHT), (7, 7, 9))
    draw = ImageDraw.Draw(img)

    # Subtle radial vignette glow behind dial
    cx, cy = WIDTH // 2, 740
    for r in range(520, 40, -8):
        ratio = 1.0 - (r / 520.0)
        c_r = int(10 + 34 * (ratio ** 1.8))
        c_g = int(9 + 26 * (ratio ** 1.8))
        c_b = int(11 + 12 * (ratio ** 1.8))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(c_r, c_g, c_b))

    # Outer bezel rings in champagne gold
    gold_bright = (218, 178, 96)
    gold_mid = (158, 124, 58)
    gold_dim = (84, 66, 32)
    draw.ellipse((cx - 410, cy - 410, cx + 410, cy + 410), outline=gold_mid, width=4)
    draw.ellipse((cx - 392, cy - 392, cx + 392, cy + 392), outline=gold_dim, width=2)
    draw.ellipse((cx - 340, cy - 340, cx + 340, cy + 340), outline=gold_bright, width=3)

    # 60 minute ticks & 12 baton hour markers
    for i in range(60):
        ang = math.radians(i * 6 - 90)
        is_hour = (i % 5 == 0)
        r_out = 330
        r_in = 294 if is_hour else 315
        w = 6 if is_hour else 2
        col = gold_bright if is_hour else gold_dim
        x1, y1 = cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)
        x2, y2 = cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)
        draw.line((x1, y1, x2, y2), fill=col, width=w)

    # Sub-dials (chronograph aesthetic)
    sub_offsets = [(-145, 30), (145, 30), (0, 155)] if scene_seed % 2 == 0 else [(-140, 0), (140, 0)]
    for ox, oy in sub_offsets:
        sx, sy = cx + ox, cy + oy
        draw.ellipse((sx - 78, sy - 78, sx + 78, sy + 78), outline=gold_mid, width=2)
        draw.ellipse((sx - 70, sy - 70, sx + 70, sy + 70), outline=gold_dim, width=1)

    # Top brand header
    font_brand = load_font(34, bold=True)
    font_sub = load_font(20, bold=False)
    draw.text((WIDTH // 2, 130), BRAND_NAME, fill=gold_bright, font=font_brand, anchor="mm")
    draw.line((WIDTH // 2 - 170, 162, WIDTH // 2 + 170, 162), fill=gold_mid, width=2)
    draw.text((WIDTH // 2, 190), "GENEVE  •  HOROLOGICAL ARCHIVES", fill=(165, 155, 135), font=font_sub, anchor="mm")

    # Dial signature
    font_dial = load_font(22, bold=True)
    draw.text((cx, cy - 125), "CHRONOGRAPH", fill=gold_bright, font=font_dial, anchor="mm")
    draw.text((cx, cy - 96), "AUTOMATIC  •  SWISS", fill=(150, 140, 120), font=font_sub, anchor="mm")

    return img


def get_audio_duration(path):
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ]
    out = subprocess.check_output(cmd).decode("utf-8").strip()
    return float(out)


def render_reel_mp4(script_data, word_timings, voice_mp3, output_mp4):
    print("[4/6] Rendering 1080x1920 animated MP4 Reel with synced captions...", flush=True)
    voice_dur = get_audio_duration(voice_mp3)
    total_dur = max(15.0, min(26.0, voice_dur + 1.8))
    total_frames = int(total_dur * FPS)

    bed_wav = "ambient_bed.wav"
    generate_ambient_bed(bed_wav, total_dur)

    backdrop = build_static_backdrop(random.randint(1, 100))
    font_caption = load_font(54, bold=True)
    font_outro_title = load_font(46, bold=True)
    font_outro_sub = load_font(28, bold=False)

    gold_bright = (232, 194, 110)
    white = (245, 245, 245)
    cx, cy = WIDTH // 2, 740

    # Group words into 3-word caption chunks for punchy mobile readability
    chunks = []
    for i in range(0, len(word_timings), 3):
        group = word_timings[i : i + 3]
        chunks.append(
            {
                "words": group,
                "start": group[0]["start"],
                "end": group[-1]["end"] + 0.15,
            }
        )

    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
        "-i", "-",
        "-i", voice_mp3,
        "-i", bed_wav,
        "-filter_complex",
        "[1:a]volume=1.35[v];[2:a]volume=0.22[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "21",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-t", f"{total_dur:.2f}",
        output_mp4,
    ]

    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    for frame_idx in range(total_frames):
        t = frame_idx / FPS
        frame = backdrop.copy()
        draw = ImageDraw.Draw(frame)

        # Animated tourbillon balance wheel at 6 o'clock
        tb_x, tb_y = cx, cy + 155
        gear_angle = t * 180.0
        for spoke in range(6):
            a = math.radians(gear_angle + spoke * 60)
            draw.line(
                (tb_x - 45 * math.cos(a), tb_y - 45 * math.sin(a),
                 tb_x + 45 * math.cos(a), tb_y + 45 * math.sin(a)),
                fill=(185, 148, 74), width=2
            )
        draw.ellipse((tb_x - 10, tb_y - 10, tb_x + 10, tb_y + 10), fill=(215, 65, 65))

        # Sweeping mechanical watch hands (10:10 base + smooth continuous sweep)
        sec_ang = math.radians((t * 24.0) - 90)
        min_ang = math.radians(60.0 + (t * 0.8) - 90)
        hr_ang = math.radians(300.0 + (t * 0.08) - 90)

        # Hour & Minute hands
        draw.line(
            (cx - 35 * math.cos(hr_ang), cy - 35 * math.sin(hr_ang),
             cx + 185 * math.cos(hr_ang), cy + 185 * math.sin(hr_ang)),
            fill=gold_bright, width=11
        )
        draw.line(
            (cx - 45 * math.cos(min_ang), cy - 45 * math.sin(min_ang),
             cx + 275 * math.cos(min_ang), cy + 275 * math.sin(min_ang)),
            fill=white, width=7
        )
        # Sweeping gold second hand
        draw.line(
            (cx - 65 * math.cos(sec_ang), cy - 65 * math.sin(sec_ang),
             cx + 310 * math.cos(sec_ang), cy + 310 * math.sin(sec_ang)),
            fill=(235, 185, 80), width=3
        )
        draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=gold_bright)

        # Gold progress bar along top
        prog_w = int((t / total_dur) * WIDTH)
        draw.rectangle((0, 0, prog_w, 8), fill=gold_bright)

        # Synced animated captions in lower safe zone
        active_chunk = None
        for ch in chunks:
            if ch["start"] <= t <= ch["end"]:
                active_chunk = ch
                break

        if active_chunk:
            words_list = active_chunk["words"]
            total_w = 0
            word_widths = []
            for w_obj in words_list:
                txt = w_obj["word"].upper() + " "
                bbox = draw.textbbox((0, 0), txt, font=font_caption)
                w_px = bbox[2] - bbox[0]
                word_widths.append((txt, w_px, w_obj["start"] <= t <= w_obj["end"] + 0.1))
                total_w += w_px

            cur_x = (WIDTH - total_w) // 2
            cap_y = 1360
            # Dark translucent backing pill
            draw.rounded_rectangle(
                (max(60, cur_x - 36), cap_y - 44, min(WIDTH - 60, cur_x + total_w + 36), cap_y + 48),
                radius=18, fill=(16, 16, 20), outline=(110, 88, 42), width=2
            )
            for txt, w_px, is_spoken in word_widths:
                color = gold_bright if is_spoken else white
                draw.text((cur_x, cap_y), txt, fill=color, font=font_caption, anchor="lm")
                cur_x += w_px

        # End branding card in final 1.8 seconds
        if t >= total_dur - 1.8:
            draw.rectangle((110, 1510, WIDTH - 110, 1690), fill=(12, 12, 15), outline=gold_bright, width=3)
            draw.text((WIDTH // 2, 1575), BRAND_NAME, fill=gold_bright, font=font_outro_title, anchor="mm")
            draw.text((WIDTH // 2, 1635), f"FOLLOW {HANDLE} FOR DAILY HOROLOGY", fill=white, font=font_outro_sub, anchor="mm")

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
    ret = proc.wait()
    if ret != 0 or not os.path.exists(output_mp4):
        raise RuntimeError(f"FFmpeg failed (code {ret}): {stderr_out[-600:]}")

    size_mb = os.path.getsize(output_mp4) / (1024 * 1024)
    print(f"      -> MP4 rendered successfully: {output_mp4} ({size_mb:.2f} MB, {total_dur:.1f}s)", flush=True)


# ==============================================================================
# STEP 5 & 6: PUBLISH REEL DIRECTLY TO META VIA RESUMABLE BINARY UPLOAD
# ==============================================================================
def meta_request(url, method="GET", data_bytes=None, headers=None):
    req = urllib.request.Request(url, data=data_bytes, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Meta API HTTP {e.code} on {url}: {err_body}")


def publish_reel_to_instagram(mp4_path, caption):
    print("[5/6] Initializing Instagram Reels Resumable Upload (zero external hosting)...", flush=True)
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    ig_token = os.environ.get("IG_TOKEN", "").strip()

    if not ig_user_id or not ig_token:
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN environment secrets in GitHub Actions.")

    # Auto-detect whether token is an Instagram Login token (IGAA...) or Facebook Graph token (EAA...)
    is_ig_login = ig_token.startswith("IG")
    graph_host = "https://graph.instagram.com" if is_ig_login else "https://graph.facebook.com"
    rupload_host = "https://rupload.facebook.com/ig-api-upload"

    # 1. Create resumable Reels container
    create_url = f"{graph_host}/{GRAPH_API_VERSION}/{ig_user_id}/media"
    params = urllib.parse.urlencode(
        {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": ig_token,
        }
    ).encode("utf-8")

    _, container_res = meta_request(
        create_url,
        method="POST",
        data_bytes=params,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    container_id = container_res.get("id")
    upload_uri = container_res.get("uri") or f"{rupload_host}/{GRAPH_API_VERSION}/{container_id}"
    if not container_id:
        raise RuntimeError(f"Failed to obtain container ID from Meta: {container_res}")

    print(f"      -> Container created (ID: {container_id}). Uploading raw MP4 bytes...", flush=True)

    # 2. Stream raw MP4 binary directly from GitHub runner to Meta servers
    file_size = os.path.getsize(mp4_path)
    with open(mp4_path, "rb") as f:
        video_bytes = f.read()

    upload_headers = {
        "Authorization": f"OAuth {ig_token}",
        "offset": "0",
        "file_size": str(file_size),
        "Content-Type": "application/octet-stream",
    }
    _, upload_res = meta_request(upload_uri, method="POST", data_bytes=video_bytes, headers=upload_headers)
    print(f"      -> Upload response: {upload_res}", flush=True)

    # 3. Poll until Instagram finishes processing the video
    print("[6/6] Waiting for Instagram video processing to reach FINISHED...", flush=True)
    status_url = (
        f"{graph_host}/{GRAPH_API_VERSION}/{container_id}"
        f"?fields=status_code,status&access_token={urllib.parse.quote(ig_token)}"
    )
    finished = False
    for attempt in range(1, 25):
        time.sleep(5)
        _, status_res = meta_request(status_url, method="GET")
        code = status_res.get("status_code", "UNKNOWN")
        print(f"      -> Poll {attempt}/24: status_code = {code}", flush=True)
        if code == "FINISHED":
            finished = True
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram video processing failed: {status_res}")

    if not finished:
        raise RuntimeError("Timed out after 120 seconds waiting for Instagram to process the Reel.")

    # 4. Publish the finished container
    publish_url = f"{graph_host}/{GRAPH_API_VERSION}/{ig_user_id}/media_publish"
    pub_params = urllib.parse.urlencode(
        {"creation_id": container_id, "access_token": ig_token}
    ).encode("utf-8")
    _, pub_res = meta_request(
        publish_url,
        method="POST",
        data_bytes=pub_params,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    media_id = pub_res.get("id")
    if not media_id:
        raise RuntimeError(f"Publish endpoint returned no media ID: {pub_res}")

    print("\n========================================================", flush=True)
    print(f"SUCCESS! Reel published to {HANDLE}", flush=True)
    print(f"Instagram Media ID: {media_id}", flush=True)
    print("========================================================\n", flush=True)


# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================
def main():
    print("=== THE CHRONO ARCHIVE: AUTOMATED REELS BOT STARTING ===", flush=True)
    script_data = get_watch_script()
    voice_mp3 = "voiceover.mp3"
    output_mp4 = "chrono_reel.mp4"

    timings = build_voiceover(script_data, voice_mp3)
    render_reel_mp4(script_data, timings, voice_mp3, output_mp4)
    publish_reel_to_instagram(output_mp4, script_data["caption"])


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\n[FATAL ERROR] Bot failed: {error}", file=sys.stderr, flush=True)
        sys.exit(1)
