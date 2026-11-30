import asyncio
import json
import math
import os
import random
import subprocess
import textwrap
import time
from pathlib import Path

import edge_tts
import numpy as np
import requests
from faster_whisper import WhisperModel
from PIL import Image, ImageDraw, ImageFont

IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
TOPIC = os.getenv("TOPIC", "").strip()
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.getenv("VOICE_NAME", "en-US-ChristopherNeural").strip()
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL", "base").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

W, H = 1080, 1920
FPS = 30
WORK_DIR = Path("work")
MUSIC_DIR = Path("assets/music")
OUTPUT_VIDEO = Path("output_reel.mp4")

WATCH_TOPICS = [
    "Why mechanical watches use synthetic rubies instead of real gemstones",
    "How a chronograph measures split seconds without a battery",
    "Why the quartz crisis almost killed Swiss watchmaking",
    "How a GMT watch tracks two or three time zones at once",
    "Why a tourbillon spins inside a mechanical movement",
    "How a perpetual calendar tracks leap years automatically",
    "What a helium escape valve actually does on a dive watch",
    "Why high-beat movements tick faster and how it affects accuracy",
]


def log(msg: str) -> None:
    print(msg, flush=True)


def run_cmd(args: list[str]) -> None:
    subprocess.run(args, check=True)


def get_font(size: int, bold: bool = True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def build_explainer_script(topic: str) -> dict:
    clean_topic = " ".join((topic or random.choice(WATCH_TOPICS)).split()).strip()
    beats = [
        {
            "section": "HOOK",
            "narration": f"Here is the real engineering behind {clean_topic.lower()}.",
            "keyword": "ZERO BATTERY",
            "query": "luxury watch macro",
        },
        {
            "section": "POINT 1",
            "narration": "A coiled mainspring stores tension and feeds torque step-by-step through interlocking gears.",
            "keyword": "STORED TORQUE",
            "query": "watch gears movement",
        },
        {
            "section": "POINT 2",
            "narration": "The balance wheel and escapement chop that energy into thousands of tiny, regular beats every hour.",
            "keyword": "THE BEAT RATE",
            "query": "clockwork mechanism",
        },
        {
            "section": "POINT 3",
            "narration": "Smart dial layout, lug geometry, and crisp hand contrast make reading time effortless at a glance.",
            "keyword": "BUILT FOR LEGIBILITY",
            "query": "wrist watch dial",
        },
        {
            "section": "TAKEAWAY",
            "narration": "Pure mechanics with zero battery—still ticking decades later.",
            "keyword": "TIMELESS MECHANICS",
            "query": "mechanical watch dark",
        },
    ]
    caption = (
        f"{clean_topic} — broken down from hook to mechanical payoff. "
        f"Save this for your next watch rabbit hole.\n\n"
        f"#horology #watches #watchcollector #watchmaking #mechanicalwatch"
    )
    return {"title": clean_topic[:60], "caption": caption, "beats": beats}


async def _synth_tts(text: str, out_mp3: Path, voice: str) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+4%")
    await communicate.save(str(out_mp3))


def generate_voiceover(full_script: str, out_mp3: Path) -> None:
    log(f"Synthesizing voiceover with edge-tts ({VOICE_NAME})...")
    asyncio.run(_synth_tts(full_script, out_mp3, VOICE_NAME))


def get_media_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    return float(out.decode().strip())


def extract_word_timestamps(audio_path: Path, fallback_text: str) -> list[dict]:
    log(f"Extracting word timestamps with faster-whisper ({WHISPER_MODEL_SIZE})...")
    model = WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio_path), word_timestamps=True, vad_filter=True)

    words: list[dict] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            token = (w.word or "").strip()
            if token:
                words.append({
                    "word": token,
                    "start": float(w.start),
                    "end": float(max(w.end, w.start + 0.08)),
                })

    if not words:
        dur = get_media_duration(audio_path)
        tokens = [t for t in fallback_text.split() if t.strip()] or ["HOROLOGY", "EXPLAINER"]
        step = dur / len(tokens)
        for idx, tok in enumerate(tokens):
            words.append({"word": tok, "start": idx * step, "end": (idx + 1) * step})

    return words


def fetch_pexels_vertical_clip(query: str, dest_mp4: Path) -> bool:
    if not PEXELS_API_KEY:
        return False
    try:
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": PEXELS_API_KEY},
            params={"query": query, "orientation": "portrait", "per_page": 8},
            timeout=20,
        )
        resp.raise_for_status()
        videos = resp.json().get("videos", [])
        random.shuffle(videos)

        for vid in videos:
            for vf in vid.get("video_files", []):
                if (
                    vf.get("width", 0) >= 720
                    and vf.get("height", 0) > vf.get("width", 0)
                    and vf.get("link")
                ):
                    dl = requests.get(vf["link"], timeout=40)
                    dl.raise_for_status()
                    dest_mp4.write_bytes(dl.content)
                    return True
    except Exception as exc:
        log(f"Pexels fallback for '{query}': {exc}")
    return False


def render_motion_slide(beat: dict, clip_dur: float, out_mp4: Path, idx: int) -> None:
    frames = max(30, int(round(clip_dur * FPS)))
    title_font = get_font(34, bold=True)
    badge_font = get_font(64, bold=True)
    body_font = get_font(44, bold=False)

    palette = [
        ((12, 15, 24), (224, 178, 86), (248, 250, 252)),
        ((15, 14, 23), (56, 189, 248), (248, 250, 252)),
        ((11, 20, 22), (45, 212, 191), (248, 250, 252)),
        ((20, 15, 13), (251, 146, 60), (248, 250, 252)),
    ]
    bg_col, accent_col, text_col = palette[idx % len(palette)]
    keyword = (beat.get("keyword") or "HOROLOGY").upper()
    section = (beat.get("section") or "EXPLAINER").upper()
    narration = beat.get("narration") or ""

    cw, ch = 1240, 2204
    base = Image.new("RGB", (cw, ch), bg_col)
    draw = ImageDraw.Draw(base)

    draw.ellipse(
        (140, 320, 760, 940),
        fill=(accent_col[0] // 6, accent_col[1] // 6, accent_col[2] // 6),
    )
    draw.rounded_rectangle(
        (130, 520, cw - 130, 1280),
        radius=42,
        fill=(22, 27, 40),
        outline=accent_col,
        width=4,
    )
    draw.text((190, 575), section, font=title_font, fill=accent_col)

    bbox = draw.textbbox((0, 0), keyword, font=badge_font)
    kw = bbox[2] - bbox[0]
    kh = bbox[3] - bbox[1]
    px = (cw - kw) // 2
    py = 670
    draw.rounded_rectangle(
        (px - 36, py - 18, px + kw + 36, py + kh + 18),
        radius=24,
        fill=accent_col,
    )
    draw.text((px, py), keyword, font=badge_font, fill=(10, 12, 18))

    wrapped = textwrap.wrap(narration, width=32)[:4]
    ty = 860
    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=body_font)
        lw = lb[2] - lb[0]
        draw.text(((cw - lw) // 2, ty), line, font=body_font, fill=text_col)
        ty += 64

    slide_png = WORK_DIR / f"slide_{idx}.png"
    base.save(slide_png)

    dx = 0.0004 * (1 if idx % 2 == 0 else -1)
    run_cmd([
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(slide_png),
        "-vf", (
            f"scale=1240:2204,"
            f"zoompan=z='min(zoom+{abs(dx)},1.15)':"
            f"x='iw/2-(iw/zoom/2)+sin(on/{FPS})*35':"
            f"y='ih/2-(ih/zoom/2)+cos(on/{FPS})*35':"
            f"d={frames}:s={W}x{H}:fps={FPS},"
            f"format=yuv420p"
        ),
        "-r", str(FPS),
        "-t", f"{clip_dur:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-an",
        str(out_mp4),
    ])


def normalize_pexels_clip(raw_mp4: Path, clip_dur: float, out_mp4: Path) -> None:
    run_cmd([
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        "-i", str(raw_mp4),
        "-vf", (
            f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},fps={FPS},format=yuv420p"
        ),
        "-r", str(FPS),
        "-t", f"{clip_dur:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-an",
        str(out_mp4),
    ])


def build_visual_track(beats: list[dict], total_duration: float, out_mp4: Path) -> None:
    segments: list[Path] = []
    seg_dur = max(3.0, min(4.5, total_duration / max(1, len(beats) * 2)))
    elapsed = 0.0
    step_idx = 0

    while elapsed < total_duration - 0.15:
        this_dur = min(seg_dur, total_duration - elapsed)
        beat = beats[step_idx % len(beats)]
        seg_path = WORK_DIR / f"vis_seg_{step_idx}.mp4"
        raw_pexels = WORK_DIR / f"raw_pexels_{step_idx}.mp4"

        if step_idx % 2 == 1 and fetch_pexels_vertical_clip(beat.get("query", "watch"), raw_pexels):
            normalize_pexels_clip(raw_pexels, this_dur, seg_path)
        else:
            render_motion_slide(beat, this_dur, seg_path, step_idx)

        segments.append(seg_path)
        elapsed += this_dur
        step_idx += 1

    concat_list = WORK_DIR / "visual_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in segments) + "\n",
        encoding="utf-8",
    )

    run_cmd([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-t", f"{total_duration:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        str(out_mp4),
    ])


def get_or_create_music_track(duration: float, out_wav: Path) -> None:
    if MUSIC_DIR.exists():
        tracks = [
            p for p in MUSIC_DIR.iterdir()
            if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")
        ]
        if tracks:
            chosen = random.choice(tracks)
            log(f"Using background music track: {chosen.name}")
            run_cmd([
                "ffmpeg", "-y",
                "-stream_loop", "-1",
                "-i", str(chosen),
                "-t", f"{duration:.3f}",
                "-c:a", "pcm_s16le",
                "-ar", "44100",
                "-ac", "1",
                str(out_wav),
            ])
            return

    sr = 44100
    n = max(sr, int(duration * sr))
    t = np.arange(n, dtype=np.float64) / sr
    bed = (
        0.04 * np.sin(2 * math.pi * 65.41 * t)
        + 0.025 * np.sin(2 * math.pi * 98.00 * t)
        + 0.015 * np.sin(2 * math.pi * 130.81 * t)
    )
    pcm = (np.clip(bed, -0.5, 0.5) * 32767.0).astype(np.int16).tobytes()
    subprocess.run(
        ["ffmpeg", "-y", "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_s16le", str(out_wav)],
        input=pcm,
        check=True,
    )


def mix_audio(voice_mp3: Path, duration: float, out_wav: Path) -> None:
    music_wav = WORK_DIR / "bg_music.wav"
    get_or_create_music_track(duration, music_wav)

    run_cmd([
        "ffmpeg", "-y",
        "-i", str(voice_mp3),
        "-i", str(music_wav),
        "-filter_complex",
        "[0:a]volume=1.15,aresample=44100[voice];"
        "[1:a]volume=0.12,aresample=44100[music];"
        "[voice][music]amix=inputs=2:duration=first:dropout_transition=0.3[out]",
        "-map", "[out]",
        "-t", f"{duration:.3f}",
        "-c:a", "pcm_s16le",
        str(out_wav),
    ])


def _fmt_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def write_word_by_word_ass(words: list[dict], out_ass: Path) -> None:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Explainer,DejaVu Sans,84,&H00FFFFFF,&H0038BDF8,&H00090C12,&H96000000,-1,0,0,0,100,100,2,0,1,5,3,2,80,80,420,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.strip()]
    chunk_size = 3

    for i in range(0, len(words), chunk_size):
        chunk = words[i:i + chunk_size]
        if not chunk:
            continue
        start_t = chunk[0]["start"]
        end_t = max(chunk[-1]["end"], start_t + 0.35)
        if i + chunk_size < len(words):
            end_t = min(end_t, words[i + chunk_size]["start"])
            if end_t <= start_t:
                end_t = start_t + 0.25

        styled_words = []
        for idx_w, item in enumerate(chunk):
            clean_w = item["word"].upper().replace("{", "").replace("}", "")
            if idx_w == len(chunk) - 1 and len(clean_w) >= 4:
                styled_words.append(r"{\c&H0038BDF8&}" + clean_w + r"{\c&H00FFFFFF&}")
            else:
                styled_words.append(clean_w)

        lines.append(
            f"Dialogue: 0,{_fmt_ass_time(start_t)},{_fmt_ass_time(end_t)},Explainer,,0,0,0,,{' '.join(styled_words)}"
        )

    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")


def burn_captions_and_mux(visual_mp4: Path, audio_wav: Path, ass_path: Path, final_mp4: Path) -> None:
    escaped_ass = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
    run_cmd([
        "ffmpeg", "-y",
        "-i", str(visual_mp4),
        "-i", str(audio_wav),
        "-vf", f"ass='{escaped_ass}',format=yuv420p",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "21",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-shortest",
        str(final_mp4),
    ])


def build_reel(topic: str, output_file: Path = OUTPUT_VIDEO) -> dict:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    script_data = build_explainer_script(topic)
    beats = script_data["beats"]
    full_narration = " ".join(b["narration"] for b in beats if b.get("narration")).strip()

    voice_mp3 = WORK_DIR / "voiceover.mp3"
    visual_mp4 = WORK_DIR / "visual_track.mp4"
    mixed_wav = WORK_DIR / "mixed_audio.wav"
    captions_ass = WORK_DIR / "captions.ass"

    generate_voiceover(full_narration, voice_mp3)
    total_dur = get_media_duration(voice_mp3) + 0.3

    words = extract_word_timestamps(voice_mp3, full_narration)
    write_word_by_word_ass(words, captions_ass)

    build_visual_track(beats, total_dur, visual_mp4)
    mix_audio(voice_mp3, total_dur, mixed_wav)
    burn_captions_and_mux(visual_mp4, mixed_wav, captions_ass, output_file)

    log(f"Built Reel -> {output_file.resolve()} ({get_media_duration(output_file):.1f}s)")
    return {"video_path": str(output_file), "caption": script_data["caption"]}


def publish_reel(video_path: str, caption: str) -> dict:
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN.")

    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    base = f"{graph_host}/{GRAPH_VERSION}"
    file_size = os.path.getsize(video_path)

    r = requests.post(
        f"{base}/{IG_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=90,
    )
    log(f"Create container: {r.text}")
    r.raise_for_status()

    data = r.json()
    container_id = data.get("id")
    upload_uri = data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}"
    if not container_id:
        raise RuntimeError("Missing container ID: " + json.dumps(data))

    with open(video_path, "rb") as f:
        upload = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )
    log(f"Upload: {upload.status_code} {upload.text}")
    upload.raise_for_status()

    for attempt in range(36):
        status_resp = requests.get(
            f"{base}/{container_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=60,
        )
        status_resp.raise_for_status()
        status = status_resp.json()
        log(f"Processing attempt {attempt + 1}: {status}")
        if status.get("status_code") == "FINISHED":
            break
        if status.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError("Instagram processing error: " + str(status))
        time.sleep(10)
    else:
        raise TimeoutError("Instagram processing timed out")

    pub = requests.post(
        f"{base}/{IG_ID}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=120,
    )
    log(f"Publish: {pub.text}")
    pub.raise_for_status()
    return pub.json()


def main() -> None:
    topic = TOPIC or random.choice(WATCH_TOPICS)
    log(f"Topic: {topic} | DRY_RUN={DRY_RUN}")

    result = build_reel(topic=topic, output_file=OUTPUT_VIDEO)
    if DRY_RUN:
        log(f"DRY_RUN=True — rendered {result['video_path']} without publishing.")
        return

    published = publish_reel(result["video_path"], result["caption"])
    log(f"PUBLISHED REEL ID: {published.get('id')}")


if __name__ == "__main__":
    main()
