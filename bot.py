import asyncio
import html
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import time
import urllib.parse
import wave
import xml.etree.ElementTree as ET

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-US-AndrewNeural").strip()

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
WIDTH, HEIGHT = 1080, 1920
FPS = 24

RSS_FEEDS = [
    "https://www.hodinkee.com/articles/rss.xml",
    "https://wornandwound.com/feed/",
    "https://www.fratellowatches.com/feed/",
    "https://www.watchtime.com/feed/",
]

STORY_TEMPLATES = [
    {
        "topic": "Tourbillon Cage & Gravity",
        "hook": "I'm a watchmaker, and people think a tourbillon makes a watch keep better time.",
        "body": "Truth is, on your wrist it mostly shows off craftsmanship. Inside that tiny spinning cage, the balance wheel and escapement rotate continuously to average out positional errors. When I regulate one on the bench, every fraction of a milligram matters.",
        "outro": "That's why real watchmaking never goes out of style. Follow The Chrono Archive.",
    },
    {
        "topic": "Dive Bezel One-Way Ratchet",
        "hook": "I'm a watchmaker, and the smartest safety feature on a diver isn't the water rating.",
        "body": "It's the one-way rotating bezel. If a diver bumps their wrist underwater, the bezel can only click forward to show less remaining air time, never trick them into staying down too long. Clean springs and crisp clicks keep it honest.",
        "outro": "Small mechanical details save lives. Follow The Chrono Archive.",
    },
    {
        "topic": "Synthetic Ruby Bearings",
        "hook": "I'm a watchmaker, and yes, those glowing red jewels inside a movement are real corundum.",
        "body": "Steel grinding on steel wears down fast under constant tension. By seating gear pivots inside ultra-hard synthetic rubies with a drop of special oil, friction drops dramatically and the movement can run for decades without chewing itself apart.",
        "outro": "Lubrication and geometry do the heavy lifting. Follow The Chrono Archive.",
    },
    {
        "topic": "Grand Feu Enamel Dials",
        "hook": "I'm a watchmaker, and making a true enamel dial is basically playing with fire.",
        "body": "We brush finely ground glass powder onto metal and fire it in a kiln at around eight hundred degrees Celsius. One uneven spot or cooling draft and the dial cracks right in half. The survivors have a depth no paint can copy.",
        "outro": "Patience in the kiln, calm on the bench. Follow The Chrono Archive.",
    },
    {
        "topic": "Mainspring Torque & Power Reserve",
        "hook": "I'm a watchmaker, and a fully wound watch doesn't always run evenly from start to finish.",
        "body": "A tight mainspring pulls hard at first and loses steam as it unwinds. Good watchmakers tune the barrel, gear train, and escapement so amplitude stays steady across hours of wear—because consistent power means consistent time.",
        "outro": "Every tick starts in the barrel. Follow The Chrono Archive.",
    },
    {
        "topic": "Ultra-Thin Case Engineering",
        "hook": "I'm a watchmaker, and shaving even one millimeter off a mechanical watch is a headache.",
        "body": "Every bridge, gear, and gasket already lives in tight quarters. When you thin a case down, parts get more delicate to service and tolerances get razor-thin. True thinness takes serious engineering, not just a slim bezel.",
        "outro": "Less thickness, more discipline. Follow The Chrono Archive.",
    },
]


def require_secrets():
    missing = [name for name, val in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not val]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def clean_html(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_web_watch_story():
    """Pulls a fresh horology headline/story from live RSS feeds and shapes a watchmaker narrative."""
    candidates = []
    random.shuffle(RSS_FEEDS)
    for feed_url in RSS_FEEDS:
        try:
            resp = requests.get(
                feed_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/1.0)"},
                timeout=10,
            )
            if resp.status_code != 200 or not resp.text:
                continue
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:8]:
                title = clean_html(item.findtext("title"))
                desc = clean_html(item.findtext("description"))
                if title and len(title) > 12:
                    candidates.append((title, desc))
        except Exception:
            continue

    if not candidates:
        chosen = random.choice(STORY_TEMPLATES)
        print(f"[1/5] Story (archive): {chosen['topic']}", flush=True)
        return chosen

    title, desc = random.choice(candidates)
    short_title = title[:95].rstrip(" .")
    snippet = desc[:180].rstrip(" .") if desc else ""

    hook = f"I'm a watchmaker, and this caught my eye in watchmaking: {short_title}."
    if snippet:
        body = (
            f"Here's what stands out on the bench: {snippet}. "
            "Whenever a watch pushes design or mechanics forward, the real test is how cleanly the movement holds up over years of daily wear."
        )
    else:
        body = (
            "Whenever a watch pushes design or mechanics forward, the real test is what happens under the caseback. "
            "Proportions, balance, and clean servicing decide whether a piece becomes a classic or just a trend."
        )
    outro = "Stay sharp, respect the craft. Follow The Chrono Archive."

    print(f"[1/5] Story (live web): {short_title}", flush=True)
    return {"topic": short_title, "hook": hook, "body": body, "outro": outro}


async def _synth_edge_tts(text, out_mp3, voice):
    communicate = edge_tts.Communicate(text, voice, rate="-2%", pitch="-3Hz", volume="+5%")
    timings = []
    with open(out_mp3, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 10_000_000.0
                dur = chunk["duration"] / 10_000_000.0
                timings.append({"word": chunk["text"], "start": start, "end": start + max(dur, 0.12)})
    return timings


def generate_voiceover(story, out_mp3="voice.mp3"):
    print(f"[2/5] Generating voiceover ({VOICE_NAME})...", flush=True)
    full_script = f"{story['hook']}  {story['body']}  {story['outro']}"
    try:
        timings = asyncio.run(_synth_edge_tts(full_script, out_mp3, VOICE_NAME))
    except Exception as exc:
        print(f"      -> Primary voice failed ({exc}), trying en-US-BrianNeural...", flush=True)
        timings = asyncio.run(_synth_edge_tts(full_script, out_mp3, "en-US-BrianNeural"))

    if not os.path.isfile(out_mp3) or os.path.getsize(out_mp3) < 2000:
        raise RuntimeError("Voiceover generation failed to produce valid audio.")

    if not timings:
        words = full_script.split()
        est = max(16.0, len(words) * 0.34)
        step = est / max(len(words), 1)
        timings = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]

    return full_script, timings


def generate_music_bed(out_wav="music_bed.wav", duration_sec=24.0):
    """Creates a warm, smooth lo-fi/cinematic chord bed with zero copyright risk."""
    sr = 44100
    total = int(sr * duration_sec)
    # Warm progressions: Dmaj7 -> Bm7 -> Gmaj7 -> A6
    chords = [
        (146.83, 220.00, 277.18, 369.99),
        (123.47, 185.00, 220.00, 293.66),
        (98.00, 146.83, 196.00, 246.94),
        (110.00, 164.81, 220.00, 277.18),
    ]
    with wave.open(out_wav, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        chunk = 4410
        for s in range(0, total, chunk):
            e = min(s + chunk, total)
            buf = bytearray()
            for n in range(s, e):
                t = n / sr
                fade_in = min(1.0, t / 1.8)
                fade_out = min(1.0, max(0.0, (duration_sec - t) / 2.0))
                env = fade_in * fade_out
                chord = chords[int(t / 4.5) % len(chords)]
                warmth = 0.8 + 0.2 * math.sin(2.0 * math.pi * 0.25 * t)
                val = 0.0
                for idx, f in enumerate(chord):
                    val += math.sin(2.0 * math.pi * f * t + idx * 0.5) / (idx + 1.2)
                sample = int(max(-32767, min(32767, val * env * warmth * 1450)))
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(buf)


def get_audio_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode("utf-8").strip()
    return float(out)


def load_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def draw_gear(draw, cx, cy, radius, teeth, angle_deg, fill_col, outline_col):
    pts = []
    step = (2.0 * math.pi) / (teeth * 2)
    base_ang = math.radians(angle_deg)
    for i in range(teeth * 2):
        r = radius if i % 2 == 0 else radius * 0.78
        a = base_ang + i * step
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    draw.polygon(pts, fill=fill_col, outline=outline_col)
    draw.ellipse((cx - radius * 0.42, cy - radius * 0.42, cx + radius * 0.42, cy + radius * 0.42), fill=(18, 20, 26), outline=outline_col, width=2)


def draw_watchmaker_scene(frame, t, beat_idx, story):
    """Draws a multi-beat 2D illustrated watchmaker animation in dark & gold editorial style."""
    draw = ImageDraw.Draw(frame)

    # Background & warm bench glow
    draw.rectangle((0, 0, WIDTH, HEIGHT), fill=(10, 11, 15))
    gold = (218, 178, 82)
    gold_soft = (145, 115, 52)
    cream = (242, 238, 228)
    slate = (34, 38, 48)
    skin = (214, 166, 132)
    coat = (24, 28, 36)

    # Top header & beat indicator
    draw.text((WIDTH // 2, 110), BRAND_NAME, fill=gold, font=load_font(34, True), anchor="mm")
    draw.text((WIDTH // 2, 155), f"WATCHMAKER BENCH  •  {HANDLE}", fill=(170, 165, 155), font=load_font(20, False), anchor="mm")

    # Animated gears on upper-right / upper-left depending on scene beat
    gear_x = 840 if beat_idx != 1 else 240
    gear_y = 390
    draw_gear(draw, gear_x, gear_y, 82, 12, t * 38.0, (26, 29, 38), gold_soft)
    draw_gear(draw, gear_x - 85, gear_y + 68, 52, 9, -t * 58.0, (22, 25, 33), gold)

    # Workbench desk surface
    desk_y = 1040
    draw.rectangle((0, desk_y, WIDTH, HEIGHT), fill=(18, 16, 14))
    draw.rectangle((0, desk_y - 10, WIDTH, desk_y + 10), fill=gold_soft)

    # Watchmaker character (2D illustrated style with gentle breathing & tool motion)
    bob = int(math.sin(t * 2.6) * 5)
    wx = 390 if beat_idx == 0 else (330 if beat_idx == 1 else 450)
    wy = 760 + bob

    # Shoulders / watchmaker coat
    draw.rounded_rectangle((wx - 120, wy + 75, wx + 120, desk_y + 10), radius=48, fill=coat, outline=gold_soft, width=3)
    # Lapel / collar detail
    draw.polygon([(wx - 35, wy + 78), (wx + 35, wy + 78), (wx, wy + 195)], fill=slate, outline=gold)

    # Head & hair
    draw.ellipse((wx - 68, wy - 85, wx + 68, wy + 65), fill=skin, outline=(40, 32, 28), width=3)
    draw.pieslice((wx - 70, wy - 92, wx + 70, wy + 12), 180, 360, fill=(28, 25, 24))

    # Watchmaker loupe on right eye
    eye_x = wx + 24
    eye_y = wy - 12
    draw.ellipse((wx - 34, eye_y - 8, wx - 12, eye_y + 8), fill=(25, 25, 28))
    draw.rectangle((eye_x - 16, eye_y - 18, eye_x + 16, eye_y + 18), outline=gold, width=3, fill=(32, 34, 40))

    # Subtle expression arc
    mouth_w = 18 if beat_idx != 1 else 12
    draw.arc((wx - mouth_w, wy + 18, wx + mouth_w, wy + 36), 10, 170, fill=(95, 58, 48), width=3)

    # Animated precision tool / movement on workbench
    tool_swing = math.sin(t * 5.0) * 14
    bench_watch_x = wx + 220
    bench_watch_y = desk_y - 35
    draw.ellipse((bench_watch_x - 75, bench_watch_y - 75, bench_watch_x + 75, bench_watch_y + 75), fill=(24, 27, 34), outline=gold, width=5)
    hand_ang = math.radians(t * 90.0 - 90)
    draw.line(
        (bench_watch_x, bench_watch_y, bench_watch_x + 52 * math.cos(hand_ang), bench_watch_y + 52 * math.sin(hand_ang)),
        fill=gold, width=4,
    )

    # Forearm & tweezers moving smoothly
    hand_x = bench_watch_x - 10 + tool_swing
    hand_y = bench_watch_y - 45 + (tool_swing * 0.25)
    draw.line((wx + 85, wy + 130, hand_x, hand_y), fill=coat, width=26)
    draw.ellipse((hand_x - 14, hand_y - 12, hand_x + 14, hand_y + 12), fill=skin)
    draw.line((hand_x, hand_y, hand_x + 28, hand_y + 34), fill=gold, width=4)

    # Beat title badge
    beat_labels = ["01 / THE HOOK", "02 / INSIDE THE CRAFT", "03 / THE TAKEAWAY"]
    badge_txt = beat_labels[min(beat_idx, 2)]
    draw.rounded_rectangle((70, 1110, 410, 1158), radius=12, fill=(28, 25, 20), outline=gold, width=2)
    draw.text((240, 1134), badge_txt, fill=gold, font=load_font(22, True), anchor="mm")

    # End card banner in final 2 seconds
    if beat_idx == 2:
        draw.text((WIDTH // 2, 1785), f"{BRAND_NAME}  •  {HANDLE}", fill=gold, font=load_font(26, True), anchor="mm")


def render_reel(story, timings, voice_mp3="voice.mp3", out_mp4="reel.mp4"):
    print("[3/5] Rendering multi-beat 2D watchmaker animation & audio bed...", flush=True)
    voice_dur = get_audio_duration(voice_mp3)
    total_dur = max(16.0, min(28.0, voice_dur + 1.5))
    total_frames = int(total_dur * FPS)

    music_wav = "music_bed.wav"
    generate_music_bed(music_wav, total_dur)

    # Build 3-word caption chunks synced to narration
    chunks = []
    for i in range(0, len(timings), 3):
        grp = timings[i : i + 3]
        chunks.append({"words": grp, "start": grp[0]["start"], "end": grp[-1]["end"] + 0.14})

    cap_font = load_font(48, True)
    gold = (235, 192, 92)
    white = (248, 248, 250)

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
        "-i", "-",
        "-i", voice_mp3,
        "-i", music_wav,
        "-filter_complex",
        "[1:a]volume=1.35[v];[2:a]volume=0.28[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total_dur:.2f}",
        out_mp4,
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    for idx in range(total_frames):
        t = idx / FPS
        progress = t / total_dur
        beat_idx = 0 if progress < 0.25 else (1 if progress < 0.82 else 2)

        frame = Image.new("RGB", (WIDTH, HEIGHT), (10, 11, 15))
        draw_watchmaker_scene(frame, t, beat_idx, story)

        # Progress bar along top edge
        draw = ImageDraw.Draw(frame)
        draw.rectangle((0, 0, int(progress * WIDTH), 8), fill=gold)

        # Synced word-highlighted captions
        active = next((c for c in chunks if c["start"] <= t <= c["end"]), None)
        if active:
            w_items = []
            total_w = 0
            for w in active["words"]:
                txt = w["word"].upper() + " "
                bb = draw.textbbox((0, 0), txt, font=cap_font)
                ww = bb[2] - bb[0]
                lit = (w["start"] - 0.05) <= t <= (w["end"] + 0.12)
                w_items.append((txt, ww, lit))
                total_w += ww

            cur_x = (WIDTH - total_w) // 2
            cap_y = 1420
            draw.rounded_rectangle(
                (max(50, cur_x - 32), cap_y - 42, min(WIDTH - 50, cur_x + total_w + 32), cap_y + 46),
                radius=16, fill=(14, 15, 20), outline=gold, width=2,
            )
            for txt, ww, lit in w_items:
                draw.text((cur_x, cap_y), txt, fill=gold if lit else white, font=cap_font, anchor="lm")
                cur_x += ww

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="ignore")
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(out_mp4) or os.path.getsize(out_mp4) < 10000:
        raise RuntimeError(f"FFmpeg render failed (rc={rc}): {err[-500:]}")

    print(f"      -> Rendered {out_mp4} ({os.path.getsize(out_mp4) / (1024 * 1024):.2f} MB, {total_dur:.1f}s)", flush=True)


def publish_reel_direct(video_path, caption):
    print("[4/5] Uploading directly to Meta via Resumable Upload...", flush=True)
    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    graph_base = f"{graph_host}/{GRAPH_VERSION}"

    create_resp = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=45,
    )
    create_data = create_resp.json()
    if create_resp.status_code >= 400 or "error" in create_data or not create_data.get("id"):
        raise RuntimeError(f"Meta container failed: {create_data}")

    creation_id = create_data["id"]
    upload_uri = create_data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{creation_id}"
    file_size = os.path.getsize(video_path)

    with open(video_path, "rb") as f:
        video_bytes = f.read()

    up_resp = requests.post(
        upload_uri,
        headers={
            "Authorization": f"OAuth {IG_TOKEN}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
        data=video_bytes,
        timeout=240,
    )
    if up_resp.status_code >= 400:
        raise RuntimeError(f"Meta binary upload failed (HTTP {up_resp.status_code}): {up_resp.text[:400]}")

    print("[5/5] Waiting for Instagram processing & publishing...", flush=True)
    status_url = f"{graph_base}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(IG_TOKEN)}"
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(8)
        st_data = requests.get(status_url, timeout=30).json()
        if "error" in st_data:
            raise RuntimeError(f"Meta status error: {st_data}")
        code = st_data.get("status_code")
        print(f"      -> Status: {code}", flush=True)
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st_data}")
    else:
        raise TimeoutError("Timed out waiting for Instagram video processing.")

    pub_data = requests.post(
        f"{graph_base}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=45,
    ).json()
    if "error" in pub_data or not pub_data.get("id"):
        raise RuntimeError(f"Meta publish failed: {pub_data}")

    print(f"SUCCESS! Published Reel ID: {pub_data['id']} to {HANDLE}", flush=True)


def main():
    require_secrets()
    story = fetch_web_watch_story()
    full_script, timings = generate_voiceover(story, "voice.mp3")
    render_reel(story, timings, "voice.mp3", "reel.mp4")
    caption = (
        f"{story['hook']}\n\n{story['body']}\n\n"
        f"{BRAND_NAME} ({HANDLE})\n#watches #horology #watchmaker #mechanicalwatch #watchcollector"
    )
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
