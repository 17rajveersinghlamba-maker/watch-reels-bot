
#!/usr/bin/env python3
"""
THE CHRONO ARCHIVE
Free-tier research / clipping / rendering pipeline.

No YouTube Data API key.
No Cloudinary.
No paid clipping API.
No automatic Instagram publishing.

Use only videos you own or have permission to download, edit, and publish.

Pipeline:
  YouTube RSS -> authorized source discovery -> yt-dlp
  -> faster-whisper -> Gemini moment selection
  -> FFmpeg vertical Reel -> GitHub Actions artifact
"""

import os
import re
import json
import time
import logging
import subprocess
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

# ---------------------------- CONFIG ----------------------------

ROOT = Path(".")
WORK = ROOT / "work"
OUTPUT = ROOT / "reels"
HISTORY_FILE = ROOT / "history.json"

WORK.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

# Use YouTube CHANNEL IDs, separated with semicolons.
# Only add sources you have permission to use.
CHANNEL_IDS = [
    x.strip()
    for x in os.getenv("CREATOR_CHANNEL_IDS", "").split(";")
    if x.strip()
]

MAX_VIDEOS_PER_CHANNEL = int(
    os.getenv("MAX_VIDEOS_PER_CHANNEL", "2")
)
MAX_CLIPS_PER_VIDEO = int(
    os.getenv("MAX_CLIPS_PER_VIDEO", "2")
)

MIN_CLIP_SECONDS = int(os.getenv("MIN_CLIP_SECONDS", "22"))
MAX_CLIP_SECONDS = int(os.getenv("MAX_CLIP_SECONDS", "45"))

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")
MAX_TRANSCRIPT_CHARS = int(
    os.getenv("MAX_TRANSCRIPT_CHARS", "24000")
)

# Never auto-publish from this script.
AUTO_PUBLISH = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)

HTTP = requests.Session()
HTTP.headers.update({
    "User-Agent": "ChronoArchive/1.0 (RSS reader)"
})


# ---------------------------- UTILITIES ----------------------------

def run_command(command, timeout=900):
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed ({result.returncode}):\n"
            f"{result.stderr[-2500:]}"
        )

    return result.stdout


def load_history():
    if not HISTORY_FILE.exists():
        return {"videos": {}, "clips": []}

    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        data.setdefault("videos", {})
        data.setdefault("clips", [])
        return data
    except Exception:
        logging.warning("History unreadable; starting fresh.")
        return {"videos": {}, "clips": []}


def save_history(history):
    temp = HISTORY_FILE.with_suffix(".tmp")
    temp.write_text(
        json.dumps(history, indent=2),
        encoding="utf-8"
    )
    temp.replace(HISTORY_FILE)


def safe_name(value):
    value = re.sub(r"[^\w.-]+", "_", value)
    return value[:100]


def check_dependencies():
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_KEY is missing.")

    for executable in ("ffmpeg", "ffprobe", "yt-dlp"):
        try:
            run_command([executable, "--version"], timeout=30)
        except Exception as e:
            raise RuntimeError(
                f"Required program missing: {executable}"
            ) from e


def video_duration(path):
    result = run_command([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ], timeout=30)

    return float(result.strip())


# ---------------------------- RSS DISCOVERY ----------------------------

def get_channel_videos(channel_id):
    """
    Uses the public YouTube RSS feed.
    Does not require YouTube Data API credentials.
    """
    url = (
        "https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={channel_id}"
    )

    try:
        response = HTTP.get(url, timeout=30)
        response.raise_for_status()

        root = ET.fromstring(response.content)
        ns = {
            "yt": "http://www.youtube.com/xml/schemas/2015",
            "atom": "http://www.w3.org/2005/Atom"
        }

        videos = []

        for entry in root.findall("atom:entry", ns):
            video_id_node = entry.find("yt:videoId", ns)
            title_node = entry.find("atom:title", ns)
            author_node = entry.find("atom:author/atom:name", ns)
            published_node = entry.find("atom:published", ns)

            if video_id_node is None:
                continue

            video_id = video_id_node.text.strip()

            videos.append({
                "id": video_id,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "title": (
                    title_node.text.strip()
                    if title_node is not None and title_node.text
                    else "Untitled"
                ),
                "channel": (
                    author_node.text.strip()
                    if author_node is not None and author_node.text
                    else channel_id
                ),
                "published": (
                    published_node.text
                    if published_node is not None
                    else ""
                )
            })

        return videos

    except Exception as e:
        logging.error("RSS failed for %s: %s", channel_id, e)
        return []


def discover_videos(history):
    discovered = []

    for channel_id in CHANNEL_IDS:
        logging.info("Checking channel RSS: %s", channel_id)

        videos = get_channel_videos(channel_id)

        for video in videos[:MAX_VIDEOS_PER_CHANNEL]:
            if video["id"] in history["videos"]:
                continue

            discovered.append(video)

    # Avoid duplicate IDs if feeds overlap.
    unique = {}
    for video in discovered:
        unique[video["id"]] = video

    return list(unique.values())


# ---------------------------- DOWNLOAD ----------------------------

def download_video(video):
    video_id = video["id"]
    target = WORK / f"{video_id}.mp4"

    if target.exists() and target.stat().st_size > 500_000:
        return target

    logging.info("Downloading: %s", video["title"])

    run_command([
        "yt-dlp",
        "--no-warnings",
        "--no-playlist",
        "--retries", "3",
        "--fragment-retries", "3",
        "-f",
        "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
        "--merge-output-format", "mp4",
        "-o", str(target),
        video["url"]
    ], timeout=1200)

    if target.exists():
        return target

    candidates = list(WORK.glob(f"{video_id}.*"))

    if not candidates:
        raise RuntimeError("Download completed but file not found.")

    return candidates[0]


# ---------------------------- TRANSCRIPTION ----------------------------

_WHISPER = None


def transcribe(video_path):
    global _WHISPER

    from faster_whisper import WhisperModel

    if _WHISPER is None:
        logging.info("Loading Whisper model: %s", WHISPER_MODEL)

        _WHISPER = WhisperModel(
            WHISPER_MODEL,
            device="cpu",
            compute_type="int8"
        )

    segments, _ = _WHISPER.transcribe(
        str(video_path),
        beam_size=3,
        vad_filter=True
    )

    result = []

    for segment in segments:
        text = segment.text.strip()

        if not text:
            continue

        result.append({
            "start": round(float(segment.start), 2),
            "end": round(float(segment.end), 2),
            "text": text
        })

    return result


def format_transcript(segments):
    return "\n".join(
        f"[{s['start']:.2f} - {s['end']:.2f}] {s['text']}"
        for s in segments
    )


# ---------------------------- GEMINI ----------------------------

def gemini_json(prompt):
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/"
        f"models/{GEMINI_MODEL}:generateContent"
    )

    response = HTTP.post(
        endpoint,
        params={"key": GEMINI_KEY},
        json={
            "contents": [
                {"parts": [{"text": prompt}]}
            ],
            "generationConfig": {
                "temperature": 0.7,
                "responseMimeType": "application/json"
            }
        },
        timeout=120
    )

    if not response.ok:
        raise RuntimeError(
            f"Gemini HTTP {response.status_code}: "
            f"{response.text[:1000]}"
        )

    data = response.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


# ---------------------------- CLIP SELECTION ----------------------------

def choose_clips(video, transcript, duration):
    if not transcript:
        return []

    full_transcript = format_transcript(transcript)
    full_transcript = full_transcript[:MAX_TRANSCRIPT_CHARS]

    prompt = f"""
You are a professional short-form video editor specializing in
funny, entertaining watch-related clips.

SOURCE VIDEO:
{video['title']}

CHANNEL:
{video['channel']}

TOTAL VIDEO LENGTH:
{duration:.1f} seconds

TIMESTAMPED TRANSCRIPT:
{full_transcript}

Select up to {MAX_CLIPS_PER_VIDEO} clips.

Look for:
- funny roasts
- unexpected opinions
- brutally honest reactions
- absurd watch prices
- watch snobbery
- heated discussions
- hilarious stories
- surprising facts with a payoff
- ridiculous design choices
- entertaining arguments
- natural punchlines
- moments that would make a viewer stop scrolling

Each clip must:
- Be between {MIN_CLIP_SECONDS} and {MAX_CLIP_SECONDS} seconds.
- Have a strong opening.
- Be understandable without the full video.
- Include the payoff.
- Avoid cutting sentences off.
- Use timestamps that exist in the supplied transcript.
- Be genuinely entertaining, not just educational.
- Avoid intros, outros, ads, and sponsor reads.
- Not overlap another selected clip.

Do not invent dialogue, moments, quotes, or timestamps.

Return valid JSON:
{{
  "clips": [
    {{
      "start": 100.2,
      "end": 132.5,
      "hook": "A short hook",
      "reason": "Why this moment is worth clipping",
      "score": 8
    }}
  ]
}}

Score from 1 to 10. Return only clips scoring 7 or higher.
"""

    try:
        result = gemini_json(prompt)
        clips = result.get("clips", [])
    except Exception as e:
        logging.error("Clip selection failed: %s", e)
        return []

    valid = []

    for clip in clips:
        try:
            start = float(clip["start"])
            end = float(clip["end"])
            score = int(clip.get("score", 0))

            if start < 0 or end <= start:
                continue

            if end > duration:
                continue

            length = end - start

            if not MIN_CLIP_SECONDS <= length <= MAX_CLIP_SECONDS:
                continue

            if score < 7:
                continue

            clip["start"] = start
            clip["end"] = end
            clip["score"] = score

            valid.append(clip)

        except (TypeError, ValueError, KeyError):
            continue

    # Highest-rated moments first.
    valid.sort(key=lambda x: x["score"], reverse=True)

    # Remove overlapping segments.
    non_overlapping = []

    for clip in valid:
        overlaps = any(
            clip["start"] < existing["end"]
            and clip["end"] > existing["start"]
            for existing in non_overlapping
        )

        if not overlaps:
            non_overlapping.append(clip)

    return non_overlapping[:MAX_CLIPS_PER_VIDEO]


# ---------------------------- CAPTIONS ----------------------------

def srt_time(seconds):
    ms = max(0, int(seconds * 1000))

    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    secs = ms // 1000
    ms %= 1000

    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def make_srt(segments, start, end, destination):
    selected = []

    for segment in segments:
        seg_start = max(segment["start"], start)
        seg_end = min(segment["end"], end)

        if seg_end <= seg_start:
            continue

        text = segment["text"].strip().replace("-->", "→")

        selected.append({
            "start": seg_start - start,
            "end": seg_end - start,
            "text": text
        })

    with open(destination, "w", encoding="utf-8") as f:
        for i, seg in enumerate(selected, 1):
            f.write(f"{i}\n")
            f.write(
                f"{srt_time(seg['start'])} --> "
                f"{srt_time(seg['end'])}\n"
            )
            f.write(seg["text"] + "\n\n")


# ---------------------------- RENDER ----------------------------

def render_vertical(video_path, clip, transcript, video):
    clip_hash = hashlib.sha1(
        f"{video['id']}:{clip['start']}:{clip['end']}".encode()
    ).hexdigest()[:10]

    output_path = OUTPUT / f"{safe_name(video['id'])}_{clip_hash}.mp4"

    if output_path.exists():
        return output_path

    subtitle_file = WORK / f"{clip_hash}.srt"

    make_srt(
        transcript,
        clip["start"],
        clip["end"],
        subtitle_file
    )

    subtitle_path = str(subtitle_file.resolve())
    subtitle_path = subtitle_path.replace("\\", "/")
    subtitle_path = subtitle_path.replace(":", "\\:")
    subtitle_path = subtitle_path.replace("'", "\\'")

    # Background is blurred and enlarged. Foreground is centered/cropped
    # to fill vertical frame. Subtitle styling is burned into video.
    filter_graph = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:8[blurred];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920[sharp];"
        "[blurred][sharp]overlay=0:0,"
        f"subtitles='{subtitle_path}':"
        "force_style='FontName=DejaVu Sans,FontSize=16,"
        "Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,"
        "Outline=3,Shadow=1,Alignment=2,MarginV=240'"
    )

    logging.info("Rendering: %s", output_path.name)

    run_command([
        "ffmpeg",
        "-y",
        "-ss", str(clip["start"]),
        "-i", str(video_path),
        "-t", str(clip["end"] - clip["start"]),
        "-filter_complex", filter_graph,
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-r", "30",
        str(output_path)
    ], timeout=900)

    return output_path


# ---------------------------- CAPTION TEXT ----------------------------

def write_social_caption(video, clip):
    prompt = f"""
Write a short, natural Instagram caption for an entertaining
watch video clip.

Video title: {video['title']}
Moment: {clip.get('reason', '')}
Hook: {clip.get('hook', '')}

Make it:
- Short
- Funny or intriguing
- Human-sounding
- Not corporate
- No fake quotes
- No invented facts
- 3 to 5 relevant hashtags

Return JSON only:
{{"caption":"caption text"}}
"""

    try:
        result = gemini_json(prompt)
        return str(result.get("caption", "")).strip()
    except Exception as e:
        logging.warning("Caption generation failed: %s", e)
        return (
            f"{clip.get('hook', 'Watch people argue about watches.')}\n\n"
            "#watches #horology #watchcommunity #watchtok"
        )


# ---------------------------- PROCESS VIDEO ----------------------------

def process_video(video, history):
    video_id = video["id"]

    logging.info("-" * 60)
    logging.info("Processing: %s", video["title"])
    logging.info("Channel: %s", video["channel"])
    logging.info("-" * 60)

    try:
        source = download_video(video)
        duration = video_duration(source)

        logging.info("Duration: %.1f seconds", duration)

        transcript = transcribe(source)

        if not transcript:
            raise RuntimeError("No transcript/audio detected.")

        clips = choose_clips(video, transcript, duration)

        if not clips:
            logging.info("No qualifying clips found.")

            history["videos"][video_id] = {
                "status": "no_good_clips",
                "title": video["title"],
                "processed_at": int(time.time())
            }

            save_history(history)
            return []

        rendered = []

        for clip in clips:
            clip_key = (
                f"{video_id}:{int(clip['start'])}:{int(clip['end'])}"
            )

            if clip_key in history["clips"]:
                logging.info("Already rendered clip: %s", clip_key)
                continue

            try:
                file_path = render_vertical(
                    source, clip, transcript, video
                )

                caption = write_social_caption(video, clip)

                rendered.append({
                    "file": str(file_path),
                    "clip_key": clip_key,
                    "clip": clip,
                    "caption": caption,
                    "video": video
                })

                # Save successful clip immediately so reruns
                # don't repeat already completed work.
                history["clips"].append(clip_key)
                save_history(history)

            except Exception:
                logging.exception("Failed to render selected clip.")

        history["videos"][video_id] = {
            "status": "processed",
            "title": video["title"],
            "channel": video["channel"],
            "processed_at": int(time.time())
        }

        save_history(history)

        return rendered

    except Exception as e:
        logging.exception("Video processing failed.")

        history["videos"][video_id] = {
            "status": "error",
            "title": video["title"],
            "error": str(e)[:500],
            "processed_at": int(time.time())
        }

        save_history(history)
        return []


# ---------------------------- MAIN ----------------------------

def main():
    check_dependencies()

    history = load_history()

    if not CHANNEL_IDS:
        logging.warning(
            "No creator channel IDs configured. "
            "Set CREATOR_CHANNEL_IDS in GitHub Variables."
        )
        return

    logging.info("THE CHRONO ARCHIVE STARTING")
    logging.info("Channels monitored: %s", len(CHANNEL_IDS))

    videos = discover_videos(history)

    logging.info("New videos found: %s", len(videos))

    all_rendered = []

    for video in videos:
        results = process_video(video, history)
        all_rendered.extend(results)

    logging.info("=" * 60)
    logging.info("RUN COMPLETE")
    logging.info("Rendered clips: %s", len(all_rendered))
    logging.info("Reels directory: %s", OUTPUT.resolve())
    logging.info("=" * 60)

    for item in all_rendered:
        logging.info("")
        logging.info("REEL: %s", item["file"])
        logging.info("HOOK: %s", item["clip"].get("hook", ""))
        logging.info("WHY: %s", item["clip"].get("reason", ""))
        logging.info("SCORE: %s", item["clip"].get("score", 0))
        logging.info("CAPTION: %s", item["caption"])

    # Instagram publishing is intentionally disabled.
    # Videos are collected as GitHub Actions artifacts.


if __name__ == "__main__":
    main()
