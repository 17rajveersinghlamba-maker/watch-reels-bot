# ============================================================
# THE CHRONO ARCHIVE — REAL FOOTAGE REEL ENGINE
# ============================================================
# Python 3.11+
# pip install requests pillow edge-tts
# System: ffmpeg + ffprobe
#
# Environment:
# GEMINI_KEY
# PIXABAY_API_KEY
# IG_USER_ID
# IG_TOKEN
# TOPIC (optional)
# DRY_RUN=true (recommended for first run)
# ============================================================

import asyncio
import json
import os
import random
import re
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont


# ---------------- CONFIG ----------------

W, H, FPS = 1080, 1920, 30

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()

VOICE = os.getenv("VOICE_NAME", "en-US-AndrewNeural")
VOICE_RATE = os.getenv("VOICE_RATE", "+3%")

DRY_RUN = os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes")
ENABLE_MUSIC = os.getenv("ENABLE_MUSIC", "true").lower() in ("1", "true", "yes")

TOPIC_OVERRIDE = os.getenv("TOPIC", "").strip()
OUTPUT = Path(os.getenv("OUTPUT_PATH", "chrono_reel.mp4"))

VIDEO_DIR = Path("source_videos")
VIDEO_DIR.mkdir(exist_ok=True)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "ChronoArchive/6.0"
})

FALLBACK_TOPICS = [
    "The Rolex Daytona's unlikely rise to fame",
    "The quartz crisis that nearly killed Swiss mechanical watches",
    "George Daniels and his co-axial escapement invention",
    "The Omega Speedmaster and the Apollo missions",
    "The story behind Casio G-Shock's creation",
    "The race to invent the first automatic chronograph",
    "How the Rolex Submariner became a dive watch icon",
    "Why watchmakers invented the tourbillon",
    "The hidden engineering of a mechanical watch",
    "How the first wristwatches became popular",
]

VIDEO_SEARCHES = [
    "luxury wristwatch",
    "watchmaker repairing watch",
    "mechanical watch movement",
    "vintage watch",
    "watch close up",
    "chronograph watch",
    "watch factory",
]

# ---------------- UTIL ----------------

def log(msg):
    print(f"[CHRONO] {msg}", flush=True)


def run(cmd, timeout=180):
    subprocess.run(
        cmd,
        check=True,
        timeout=timeout,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def parse_json(text):
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text)
    text = re.sub(r"```$", "", text).strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except Exception:
        return None


# ---------------- AI ----------------

def ask_ai(prompt):
    if not GEMINI_KEY:
        return None

    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.85,
                    },
                },
                timeout=45,
            )

            if r.ok:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                result = parse_json(txt)
                if result:
                    return result
            else:
                log(f"Gemini HTTP {r.status_code}")

        except Exception as e:
            log(f"AI error: {e}")

    return None


def choose_topic():
    if TOPIC_OVERRIDE:
        return TOPIC_OVERRIDE

    data = ask_ai("""
Choose a fascinating watchmaking documentary topic for a Reel.

It must be a specific story:
a watch, inventor, historical event, brand rivalry, invention,
engineering problem, surprising failure, cultural moment or scandal.

Avoid generic listicles.
Avoid repeating obvious topics if possible.
Choose something with footage potential.

Return JSON:
{"topic":"specific topic","search_terms":["specific footage search","second search","third search"]}
""")

    if data and data.get("topic"):
        return clean(data["topic"])

    return random.choice(FALLBACK_TOPICS)


def make_script(topic):
    data = ask_ai(f"""
Create an entertaining documentary Reel about:

TOPIC: {topic}

Write 4 scenes with approximately 90-125 words TOTAL.
Make it conversational, energetic, clever and genuinely interesting.
Don't sound like an AI encyclopedia.
Do not fabricate quotes, dates or facts.
Use an opening hook, escalating story, surprising detail, and payoff.

Each scene needs:
tag: short label
narration: spoken dialogue
search_terms: THREE very specific footage search queries
caption: short on-screen caption phrase

Search queries must find real footage of the topic.
Avoid generic search phrases if a specific object/person/event is known.
Don't repeat search queries between scenes.

Return JSON:
{{
 "title":"short reel title",
 "caption":"Instagram caption with hashtags",
 "scenes":[
  {{"tag":"HOOK","narration":"...","caption":"...","search_terms":["...","...","..."]}},
  {{"tag":"STORY","narration":"...","caption":"...","search_terms":["...","...","..."]}},
  {{"tag":"DETAIL","narration":"...","caption":"...","search_terms":["...","...","..."]}},
  {{"tag":"PAYOFF","narration":"...","caption":"...","search_terms":["...","...","..."]}}
 ]
}}
""")

    if data and isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 3:
        data["scenes"] = data["scenes"][:4]
        return data

    return {
        "title": "WATCH HISTORY",
        "caption": f"{topic} #watches #horology #watchmaking",
        "scenes": [
            {
                "tag": "HOOK",
                "narration": f"The story behind {topic} is stranger than most people realize.",
                "caption": topic,
                "search_terms": [topic, "watch close up", "watchmaker"],
            },
            {
                "tag": "STORY",
                "narration": "And the reason it happened had a lot less to do with telling time than you might expect.",
                "caption": "THE TURNING POINT",
                "search_terms": [topic, "vintage watch", "watch factory"],
            },
            {
                "tag": "DETAIL",
                "narration": "Look closer and the tiny details reveal why this became such an important moment in watchmaking.",
                "caption": "THE DETAILS MATTER",
                "search_terms": [topic, "mechanical watch movement", "watch repair"],
            },
            {
                "tag": "PAYOFF",
                "narration": "And that is exactly why the story still matters today.",
                "caption": "THE LEGACY",
                "search_terms": [topic, "luxury wristwatch", "chronograph watch"],
            },
        ],
    }


# ---------------- FOOTAGE SEARCH ----------------

def query_words(s):
    stop = {
        "the", "and", "for", "with", "from", "that", "this",
        "how", "why", "was", "are", "its", "into", "behind",
        "story", "history", "about", "what", "who",
    }
    return [
        w for w in re.findall(r"[a-z0-9]+", (s or "").lower())
        if len(w) > 2 and w not in stop
    ]


def relevance(tags, query):
    tags = (tags or "").lower()
    words = query_words(query)
    score = sum(3 for w in words if w in tags)
    if "watch" in tags or "wristwatch" in tags:
        score += 4
    if any(x in tags for x in ("car wheel", "bicycle", "ferris wheel", "tire")):
        score -= 100
    return score


def pixabay_video_candidates(query):
    if not PIXABAY_KEY:
        return []

    try:
        r = requests.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "safesearch": "true",
                "per_page": 30,
                "order": "popular",
            },
            timeout=25,
        )

        if not r.ok:
            log(f"Pixabay HTTP {r.status_code}")
            return []

        hits = r.json().get("hits", [])
        hits.sort(key=lambda h: relevance(h.get("tags", ""), query), reverse=True)
        return hits

    except Exception as e:
        log(f"Pixabay error: {e}")
        return []


def download_video_candidate(hit, query, out_file):
    videos = hit.get("videos", {})

    for quality in ("large", "medium", "small"):
        v = videos.get(quality) or {}
        url = v.get("url")
        width = int(v.get("width") or 0)

        if not url or width < 480:
            continue

        try:
            r = requests.get(url, timeout=60)
            if not r.ok or len(r.content) < 100_000:
                continue

            out_file.write_bytes(r.content)
            log(f"Footage downloaded | query={query} | tags={hit.get('tags')}")
            return True

        except Exception as e:
            log(f"Video download error: {e}")

    return False


def get_scene_footage(scene, topic, used_ids, workdir):
    queries = list(dict.fromkeys(
        clean(q) for q in
        (scene.get("search_terms", []) + [topic] + VIDEO_SEARCHES)
        if clean(q)
    ))

    # First search exact topic-specific footage.
    for query in queries:
        log(f"Searching footage: {query}")

        hits = pixabay_video_candidates(query)
        random.shuffle(hits)

        # Re-sort after randomizing, retaining a little variety.
        hits.sort(key=lambda h: relevance(h.get("tags", ""), query), reverse=True)

        for hit in hits:
            video_id = str(hit.get("id", ""))

            if video_id in used_ids:
                continue

            score = relevance(hit.get("tags", ""), query)

            # Avoid unrelated footage.
            if score < 1:
                continue

            raw = workdir / f"source_{len(used_ids)}.mp4"

            if download_video_candidate(hit, query, raw):
                used_ids.add(video_id)
                return raw

    # Local source clips are the final fallback.
    local = list(VIDEO_DIR.glob("*.mp4"))
    random.shuffle(local)

    if local:
        log("Using local licensed/owned footage.")
        return random.choice(local)

    return None


# ---------------- VIDEO EDITING ----------------

def probe_duration(path):
    result = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            str(path),
        ],
        timeout=20,
    )
    return max(0.1, float(result.decode().strip()))


def prepare_footage(source, out, duration, scene_index):
    source_duration = probe_duration(source)

    # Random start for variety, while ensuring the clip fits.
    max_start = max(0.0, source_duration - duration)
    start = random.uniform(0, max_start) if max_start > 0 else 0

    # Vertical crop. Slight zoom and motion are added after crop.
    vf = (
        f"scale={W}:{H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},"
        f"zoompan=z='min(zoom+0.0004,1.08)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={W}x{H},"
        f"fps={FPS},format=yuv420p"
    )

    run([
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-stream_loop", "-1",
        "-i", str(source),
        "-t", f"{duration:.3f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-pix_fmt", "yuv420p",
        str(out),
    ], timeout=150)


# ---------------- TEXT / CAPTIONS ----------------

def get_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]

    for f in candidates:
        if Path(f).exists():
            return ImageFont.truetype(f, size)

    return ImageFont.load_default()


def make_caption_image(text, out):
    im = Image.new("RGBA", (W, 330), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    font = get_font(48)

    words = clean(text).split()
    lines, current = [], ""

    for word in words:
        test = (current + " " + word).strip()
        if draw.textbbox((0, 0), test, font=font)[2] < W - 130:
            current = test
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    lines = lines[:3]
    line_height = 66
    y = (330 - len(lines) * line_height) // 2

    for line in lines:
        bb = draw.textbbox((0, 0), line, font=font)
        tw = bb[2] - bb[0]
        th = bb[3] - bb[1]
        x = (W - tw) // 2

        draw.rounded_rectangle(
            (x - 22, y - 8, x + tw + 22, y + th + 18),
            radius=12,
            fill=(0, 0, 0, 185),
        )
        draw.text((x, y), line, fill="white", font=font)
        y += line_height

    im.save(out)


def make_scene_overlay(scene, out, scene_index, total):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    gold = (212, 175, 95, 255)
    font = get_font(28)

    tag = clean(scene.get("tag", f"PART {scene_index+1}")).upper()[:22]

    d.rounded_rectangle(
        (58, 95, 290, 150),
        radius=10,
        fill=(8, 10, 14, 175),
        outline=gold,
        width=2,
    )

    d.text((78, 108), tag, font=font, fill=gold)

    # Bottom progress bar.
    pad = 65
    gap = 12
    sw = (W - pad * 2 - gap * (total - 1)) // total
    y = H - 120

    for i in range(total):
        x = pad + i * (sw + gap)
        color = gold if i <= scene_index else (255, 255, 255, 80)
        d.rounded_rectangle((x, y, x + sw, y + 7), radius=3, fill=color)

    im.save(out)


def overlay_text_on_video(video, scene, scene_index, total, duration, out, workdir):
    overlay = workdir / f"hud_{scene_index}.png"
    make_scene_overlay(scene, overlay, scene_index, total)

    cap = clean(scene.get("caption") or scene.get("narration", ""))
    cap_png = workdir / f"caption_{scene_index}.png"
    make_caption_image(cap, cap_png)

    run([
        "ffmpeg", "-y",
        "-i", str(video),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(cap_png),
        "-filter_complex",
        "[0:v][1:v]overlay=0:0[v1];[v1][2:v]overlay=0:1380[v2]",
        "-map", "[v2]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-pix_fmt", "yuv420p",
        "-an",
        str(out),
    ], timeout=150)


# ---------------- AUDIO ----------------

async def make_voice(text, out):
    await edge_tts.Communicate(
        text,
        VOICE,
        rate=VOICE_RATE,
        pitch="+0Hz",
    ).save(str(out))


def concat_files(files, out, codec_args):
    listing = out.parent / (out.stem + "_list.txt")
    listing.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in files),
        encoding="utf-8",
    )

    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(listing),
        *codec_args,
        str(out),
    ], timeout=240)


def make_music_bed(duration, out):
    # Simple low-level ambient bed; optional.
    run([
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", f"anoisesrc=d={duration}:c=brown:a=0.015",
        "-af", "volume=0.30",
        "-t", f"{duration:.3f}",
        "-ar", "44100",
        "-ac", "2",
        "-c:a", "aac",
        str(out),
    ], timeout=90)


# ---------------- INSTAGRAM ----------------

def post_instagram(video, caption):
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError("Instagram credentials missing.")

    host = (
        "https://graph.instagram.com"
        if IG_TOKEN.startswith("IG")
        else "https://graph.facebook.com"
    )
    base = f"{host}/v24.0"

    init = requests.post(
        f"{base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )

    data = init.json()
    if not init.ok or not data.get("id") or not data.get("uri"):
        raise RuntimeError(f"IG init error: {data}")

    cid, uri = data["id"], data["uri"]

    with open(video, "rb") as f:
        up = requests.post(
            uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(video.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )

    if not up.ok:
        raise RuntimeError(f"Upload failed: {up.text}")

    for _ in range(36):
        status = requests.get(
            f"{base}/{cid}",
            params={
                "fields": "status_code,status",
                "access_token": IG_TOKEN,
            },
            timeout=30,
        ).json()

        if status.get("status_code") == "FINISHED":
            break
        if status.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Processing failed: {status}")
        time.sleep(8)
    else:
        raise RuntimeError("Instagram processing timeout")

    published = requests.post(
        f"{base}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": cid,
            "access_token": IG_TOKEN,
        },
        timeout=90,
    ).json()

    if not published.get("id"):
        raise RuntimeError(f"Publish failed: {published}")

    log(f"POSTED: {published['id']}")


# ---------------- MAIN ----------------

def main():
    log("Starting Chrono Archive real-footage pipeline.")

    topic = choose_topic()
    log(f"TOPIC: {topic}")

    plan = make_script(topic)
    scenes = plan.get("scenes", [])[:4]

    if len(scenes) < 3:
        raise RuntimeError("AI failed to create enough scenes.")

    log(f"TITLE: {plan.get('title', topic)}")

    used_ids = set()
    video_scenes = []
    audio_scenes = []

    with tempfile.TemporaryDirectory(prefix="chrono_") as td:
        work = Path(td)

        for i, scene in enumerate(scenes):
            log(f"Scene {i+1}: {scene.get('tag')}")

            footage = get_scene_footage(
                scene,
                topic,
                used_ids,
                work,
            )

            if footage is None:
                raise RuntimeError(
                    f"No suitable video footage found for scene {i+1}: "
                    f"{scene.get('search_terms')}. "
                    "Stopping instead of creating fake visuals."
                )

            narration = clean(scene.get("narration"))
            audio = work / f"voice_{i}.mp3"
            asyncio.run(make_voice(narration, audio))

            duration = probe_duration(audio)

            base_video = work / f"base_{i}.mp4"
            prepare_footage(
                footage,
                base_video,
                duration,
                i,
            )

            final_scene = work / f"scene_{i}.mp4"
            overlay_text_on_video(
                base_video,
                scene,
                i,
                len(scenes),
                duration,
                final_scene,
                work,
            )

            video_scenes.append(final_scene)
            audio_scenes.append(audio)

        # Concatenate all visual scenes.
        joined_video = work / "joined_video.mp4"
        concat_files(
            video_scenes,
            joined_video,
            [
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "19",
                "-pix_fmt", "yuv420p",
            ],
        )

        # Concatenate voiceover.
        joined_voice = work / "voice.m4a"
        concat_files(
            audio_scenes,
            joined_voice,
            [
                "-ar", "44100",
                "-ac", "2",
                "-c:a", "aac",
                "-b:a", "192k",
            ],
        )

        final_audio = joined_voice

        if ENABLE_MUSIC:
            duration = probe_duration(joined_voice)
            music = work / "music.m4a"
            make_music_bed(duration, music)

            mixed = work / "mixed.m4a"
            run([
                "ffmpeg", "-y",
                "-i", str(joined_voice),
                "-i", str(music),
                "-filter_complex",
                "[0:a]volume=1.0[vo];[1:a]volume=0.12[mu];[vo][mu]amix=inputs=2:duration=first[a]",
                "-map", "[a]",
                "-ar", "44100",
                "-ac", "2",
                "-c:a", "aac",
                str(mixed),
            ], timeout=180)
            final_audio = mixed

        # Final mux.
        run([
            "ffmpeg", "-y",
            "-i", str(joined_video),
            "-i", str(final_audio),
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(OUTPUT),
        ], timeout=180)

    log(f"VIDEO CREATED: {OUTPUT}")
    log(f"SIZE: {OUTPUT.stat().st_size:,} bytes")

    if DRY_RUN:
        log("DRY RUN — NOT POSTING")
        return

    post_instagram(
        OUTPUT,
        plan.get("caption", topic),
    )


if __name__ == "__main__":
    main()
