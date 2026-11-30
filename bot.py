
import os
import re
import json
import time
import random
import logging
import subprocess
from pathlib import Path

import requests

# ============================================================
# THE CHRONO ARCHIVE — AUTOMATED WATCH CLIP FINDER
# No YouTube API key required.
#
# Pipeline:
# Creator channels -> recent videos -> download -> Whisper transcript
# -> Gemini moment selection -> vertical edit -> captions
# -> optional Instagram publishing
#
# Only publish content you have permission to use.
# ============================================================

ROOT = Path(".")
WORK = ROOT / "work"
OUTPUT = ROOT / "reels"
HISTORY_FILE = ROOT / "history.json"

WORK.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v26.0")
RIGHTS_CLEARED = os.getenv("RIGHTS_CLEARED", "0") == "1"

MAX_VIDEOS_PER_CHANNEL = int(os.getenv("MAX_VIDEOS_PER_CHANNEL", "3"))
MAX_CLIPS_PER_VIDEO = int(os.getenv("MAX_CLIPS_PER_VIDEO", "2"))
CLIP_MIN = int(os.getenv("CLIP_MIN", "22"))
CLIP_MAX = int(os.getenv("CLIP_MAX", "48"))
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "1"))

# Handles can be edited in GitHub repository variables.
DEFAULT_CHANNELS = [
    "https://www.youtube.com/@NicoLeonard/videos",
    "https://www.youtube.com/@TeddyBaldassarre/videos",
]

CHANNELS = [
    x.strip()
    for x in os.getenv("CREATOR_CHANNELS", "").split(";")
    if x.strip()
] or DEFAULT_CHANNELS

# Optional: publicly accessible final video URL template.
# This must point to files you have uploaded to public storage.
# Example: https://your-storage.example/reels/{filename}
PUBLIC_VIDEO_URL_TEMPLATE = os.getenv(
    "PUBLIC_VIDEO_URL_TEMPLATE", ""
).strip()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

session = requests.Session()
session.headers.update({"User-Agent": "ChronoArchive/1.0"})


# ============================================================
# UTILITIES
# ============================================================

def run_cmd(cmd, timeout=None):
    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-3000:])
    return result.stdout


def load_history():
    if not HISTORY_FILE.exists():
        return {"videos": {}, "clips": []}
    try:
        return json.loads(HISTORY_FILE.read_text())
    except Exception:
        return {"videos": {}, "clips": []}


def save_history(history):
    HISTORY_FILE.write_text(json.dumps(history, indent=2))


def clean_filename(text):
    text = re.sub(r"[^\w\-_. ]", "", text)
    return re.sub(r"\s+", "_", text)[:90]


def check_dependencies():
    for name in ["ffmpeg", "ffprobe"]:
        try:
            run_cmd([name, "-version"])
        except Exception:
            raise RuntimeError(f"{name} is missing.")

    if not GEMINI_KEY:
        raise RuntimeError("Missing GEMINI_KEY environment variable.")


# ============================================================
# DISCOVERY — yt-dlp CHANNEL EXTRACTION, NO YOUTUBE API
# ============================================================

def discover_channel(channel_url, history):
    logging.info("Checking channel: %s", channel_url)

    try:
        raw = run_cmd([
            "yt-dlp",
            "--flat-playlist",
            "--dump-json",
            "--playlist-end", str(MAX_VIDEOS_PER_CHANNEL),
            "--no-warnings",
            channel_url
        ], timeout=180)

    except Exception as e:
        logging.warning("Channel failed: %s | %s", channel_url, e)
        return []

    videos = []

    for line in raw.splitlines():
        try:
            data = json.loads(line)
        except Exception:
            continue

        video_id = data.get("id")
        if not video_id:
            continue

        if video_id in history["videos"]:
            continue

        videos.append({
            "id": video_id,
            "url": data.get("url") or
                   f"https://www.youtube.com/watch?v={video_id}",
            "title": data.get("title", "Untitled"),
            "channel": data.get("channel") or
                       data.get("uploader") or "Unknown",
            "channel_url": data.get("channel_url") or channel_url,
            "duration": data.get("duration"),
        })

    return videos


def discover_all(history):
    discovered = []

    for channel in CHANNELS:
        discovered.extend(discover_channel(channel, history))

    # Newest first when upload dates are available.
    return discovered


# ============================================================
# VIDEO DOWNLOAD
# ============================================================

def download_video(video):
    video_id = video["id"]
    destination = WORK / f"{video_id}.mp4"

    if destination.exists() and destination.stat().st_size > 500_000:
        return destination

    logging.info("Downloading: %s", video["title"])

    run_cmd([
        "yt-dlp",
        "--no-warnings",
        "--no-playlist",
        "-f", "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
        "--merge-output-format", "mp4",
        "--output", str(destination),
        video["url"]
    ], timeout=900)

    if not destination.exists():
        # yt-dlp sometimes chooses a different extension.
        matches = list(WORK.glob(f"{video_id}.*"))
        if not matches:
            raise RuntimeError("Downloaded video file not found.")
        destination = matches[0]

    return destination


# ============================================================
# TRANSCRIPTION — WHISPER
# ============================================================

def transcribe_video(video_path):
    from faster_whisper import WhisperModel

    model_name = os.getenv("WHISPER_MODEL", "base")

    logging.info("Transcribing using Whisper (%s)...", model_name)

    model = WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8"
    )

    segments, info = model.transcribe(
        str(video_path),
        beam_size=3,
        vad_filter=True
    )

    transcript = []

    for segment in segments:
        text = segment.text.strip()
        if not text:
            continue

        transcript.append({
            "start": round(float(segment.start), 2),
            "end": round(float(segment.end), 2),
            "text": text
        })

    return transcript


# ============================================================
# TRANSCRIPT PREPARATION
# ============================================================

def transcript_for_ai(segments):
    return "\n".join(
        f"[{s['start']:.2f}-{s['end']:.2f}] {s['text']}"
        for s in segments
    )


# ============================================================
# GEMINI — FIND ACTUAL GOOD MOMENTS
# ============================================================

def gemini_request(prompt):
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/"
        "models/gemini-2.5-flash:generateContent"
    )

    response = session.post(
        endpoint,
        params={"key": GEMINI_KEY},
        json={
            "contents": [{
                "parts": [{"text": prompt}]
            }],
            "generationConfig": {
                "temperature": 0.85,
                "responseMimeType": "application/json"
            }
        },
        timeout=120
    )

    response.raise_for_status()

    data = response.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]

    text = re.sub(r"^```(?:json)?", "", text.strip())
    text = re.sub(r"```$", "", text.strip())

    return json.loads(text)


def select_clips(video, transcript):
    if not transcript:
        return []

    text = transcript_for_ai(transcript)

    prompt = f"""
You are the clip editor for THE CHRONO ARCHIVE.

You edit watch YouTube videos into genuinely entertaining Instagram Reels.

SOURCE:
Creator: {video['channel']}
Video: {video['title']}
Video ID: {video['id']}

TRANSCRIPT WITH REAL TIMESTAMPS:
{text[:28000]}

Find up to {MAX_CLIPS_PER_VIDEO} excellent short clips.

Prioritize:
- Funny roasts
- Unexpected reactions
- Brutally honest opinions
- Watch price shock
- Controversial takes
- Watch snobbery
- Arguments or disagreements
- Weird watch stories
- Ridiculous design choices
- Strong opinions
- Naturally entertaining moments
- A complete mini-story
- Moments that make someone stop scrolling

DO NOT:
- Choose boring introductions
- Choose sponsor reads
- Choose moments requiring 2 minutes of context
- Invent speech
- Invent timestamps
- Choose clips that end mid-sentence
- Choose clips that have no entertaining payoff
- Choose generic watch facts just because they are informative

Each clip should:
- Be {CLIP_MIN} to {CLIP_MAX} seconds
- Start as close to the interesting moment as possible
- Have a hook in its first 2 seconds
- End on a satisfying line, reaction or punchline
- Make sense without watching the entire original video

Return valid JSON only, in this structure:

{{
  "clips": [
    {{
      "start": 123.4,
      "end": 157.2,
      "hook": "Short hook",
      "reason": "Why this moment is entertaining",
      "caption": "Short Instagram caption",
      "score": 9
    }}
  ]
}}

Timestamps MUST refer to the original video transcript.
"""

    try:
        result = gemini_request(prompt)
        clips = result.get("clips", [])

    except Exception as e:
        logging.error("Gemini clip selection failed: %s", e)
        return []

    valid = []

    for clip in clips:
        try:
            start = float(clip["start"])
            end = float(clip["end"])
            duration = end - start

            if duration < CLIP_MIN or duration > CLIP_MAX:
                continue

            if start < 0 or end <= start:
                continue

            clip["start"] = start
            clip["end"] = end
            clip["score"] = int(clip.get("score", 5))

            valid.append(clip)

        except Exception:
            continue

    valid.sort(key=lambda c: c.get("score", 0), reverse=True)
    return valid[:MAX_CLIPS_PER_VIDEO]


# ============================================================
# CAPTIONS — CREATE SRT
# ============================================================

def escape_srt(text):
    return text.replace("-->", "->").replace("\n", " ")


def timestamp_srt(seconds):
    milliseconds = int(round(seconds * 1000))
    hours = milliseconds // 3600000
    milliseconds %= 3600000
    minutes = milliseconds // 60000
    milliseconds %= 60000
    secs = milliseconds // 1000
    milliseconds %= 1000

    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def create_srt(transcript, clip_start, clip_end, srt_path):
    relevant = []

    for seg in transcript:
        start = max(seg["start"], clip_start)
        end = min(seg["end"], clip_end)

        if end <= start:
            continue

        text = escape_srt(seg["text"].strip())

        if not text:
            continue

        relevant.append({
            "start": start - clip_start,
            "end": end - clip_start,
            "text": text
        })

    with open(srt_path, "w", encoding="utf-8") as f:
        for i, seg in enumerate(relevant, 1):
            f.write(f"{i}\n")
            f.write(
                f"{timestamp_srt(seg['start'])} --> "
                f"{timestamp_srt(seg['end'])}\n"
            )
            f.write(seg["text"] + "\n\n")


# ============================================================
# VIDEO EDITING — 9:16, BLURRED BACKGROUND, CAPTIONS
# ============================================================

def render_clip(video_path, clip, transcript, video, clip_number):
    video_id = video["id"]

    clip_id = (
        f"{video_id}_{int(clip['start'])}_"
        f"{int(clip['end'])}"
    )

    output_path = OUTPUT / f"{clean_filename(clip_id)}.mp4"

    if output_path.exists():
        return output_path

    duration = clip["end"] - clip["start"]

    srt_path = WORK / f"{clip_id}.srt"
    create_srt(
        transcript,
        clip["start"],
        clip["end"],
        srt_path
    )

    # Escape paths for FFmpeg subtitles filter.
    srt_filter_path = str(srt_path.resolve())
    srt_filter_path = (
        srt_filter_path
        .replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )

    # Blurred background + foreground vertical crop.
    # Captions: bold white, black outline, centered near lower screen.
    filter_complex = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=25:10[background];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920[foreground];"
        "[background][foreground]overlay=(W-w)/2:(H-h)/2,"
        f"subtitles='{srt_filter_path}':"
        "force_style='FontName=Arial,FontSize=16,"
        "Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,"
        "Outline=3,Shadow=1,Alignment=2,MarginV=300'"
    )

    logging.info("Rendering clip: %s", clip_id)

    run_cmd([
        "ffmpeg",
        "-y",
        "-ss", str(clip["start"]),
        "-i", str(video_path),
        "-t", str(duration),
        "-filter_complex", filter_complex,
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-pix_fmt", "yuv420p",
        str(output_path)
    ], timeout=900)

    return output_path


# ============================================================
# INSTAGRAM GRAPH API
# Requires a public video URL for Instagram to fetch.
# ============================================================

def publish_reel(video_url, caption):
    if not IG_USER_ID or not IG_TOKEN:
        logging.warning("Instagram credentials missing. Skipping publish.")
        return False

    if not RIGHTS_CLEARED:
        logging.warning(
            "RIGHTS_CLEARED is not enabled. Skipping publishing."
        )
        return False

    base = (
        f"https://graph.facebook.com/{GRAPH_VERSION}/"
        f"{IG_USER_ID}"
    )

    # Create Reel container.
    response = session.post(
        f"{base}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN
        },
        timeout=120
    )

    response.raise_for_status()
    container_id = response.json()["id"]

    # Wait for Meta processing.
    for _ in range(30):
        status = session.get(
            f"https://graph.facebook.com/{GRAPH_VERSION}/"
            f"{container_id}",
            params={
                "fields": "status_code",
                "access_token": IG_TOKEN
            },
            timeout=60
        )

        status.raise_for_status()
        status_code = status.json().get("status_code")

        if status_code == "FINISHED":
            break

        if status_code == "ERROR":
            raise RuntimeError("Instagram video processing failed.")

        time.sleep(10)

    else:
        raise RuntimeError("Instagram processing timed out.")

    # Publish container.
    response = session.post(
        f"{base}/media_publish",
        data={
            "creation_id": container_id,
            "access_token": IG_TOKEN
        },
        timeout=120
    )

    response.raise_for_status()

    logging.info("Reel published: %s", response.json())
    return True


# ============================================================
# CAPTION WRITER
# ============================================================

def generate_caption(video, clip):
    prompt = f"""
Write an entertaining Instagram caption for this watch clip.

Creator: {video['channel']}
Original video: {video['title']}
Moment: {clip.get('reason', '')}
Hook: {clip.get('hook', '')}

Rules:
- Sound human, funny and natural.
- No corporate marketing language.
- Don't pretend to have watched something that isn't in the details.
- Keep it short.
- Add 3-6 relevant hashtags.
- No fake quotes.
- Don't mention AI.

Return caption text only.
"""

    try:
        response = gemini_request({
            "unused": ""
        })
    except Exception:
        pass

    try:
        result = gemini_request(prompt)
        if isinstance(result, dict):
            return str(result.get("caption", "")).strip()
        return str(result).strip()
    except Exception:
        return (
            f"{clip.get('hook', video['title'])}\n\n"
            "#watches #watchcommunity #horology #watchtok"
        )


# ============================================================
# PROCESS EACH VIDEO
# ============================================================

def process_video(video, history):
    video_id = video["id"]

    logging.info("=" * 65)
    logging.info("VIDEO: %s", video["title"])
    logging.info("CHANNEL: %s", video["channel"])
    logging.info("=" * 65)

    try:
        video_path = download_video(video)
        transcript = transcribe_video(video_path)

        if not transcript:
            logging.warning("No transcript detected.")
            history["videos"][video_id] = {
                "status": "no_transcript",
                "title": video["title"],
                "processed_at": time.time()
            }
            save_history(history)
            return []

        clips = select_clips(video, transcript)

        if not clips:
            logging.info("No good clips selected.")
            history["videos"][video_id] = {
                "status": "no_clips",
                "title": video["title"],
                "processed_at": time.time()
            }
            save_history(history)
            return []

        rendered = []

        for i, clip in enumerate(clips, 1):
            clip_key = (
                f"{video_id}:{int(clip['start'])}:"
                f"{int(clip['end'])}"
            )

            if clip_key in history["clips"]:
                continue

            output = render_clip(
                video_path,
                clip,
                transcript,
                video,
                i
            )

            caption = generate_caption(video, clip)

            rendered.append({
                "file": str(output),
                "clip_key": clip_key,
                "clip": clip,
                "caption": caption,
                "video": video
            })

        history["videos"][video_id] = {
            "status": "processed",
            "title": video["title"],
            "channel": video["channel"],
            "processed_at": time.time()
        }

        save_history(history)
        return rendered

    except Exception as e:
        logging.exception("Video processing failed: %s", e)
        history["videos"][video_id] = {
            "status": "error",
            "title": video["title"],
            "error": str(e)[:500],
            "processed_at": time.time()
        }
        save_history(history)
        return []


# ============================================================
# MAIN
# ============================================================

def main():
    check_dependencies()

    history = load_history()

    logging.info("THE CHRONO ARCHIVE — STARTING")
    logging.info("Channels monitored: %s", len(CHANNELS))

    videos = discover_all(history)

    logging.info("New videos discovered: %s", len(videos))

    all_clips = []

    for video in videos:
        clips = process_video(video, history)
        all_clips.extend(clips)

    logging.info("Rendered clips: %s", len(all_clips))

    # Highest scores first.
    all_clips.sort(
        key=lambda x: x["clip"].get("score", 0),
        reverse=True
    )

    published_count = 0

    for item in all_clips:
        clip = item["clip"]
        video = item["video"]
        file_path = Path(item["file"])

        caption = (
            item["caption"]
            + "\n\n"
            "#watches #horology #watchcommunity #watchtok"
        )

        logging.info("======================================")
        logging.info("CLIP: %s", clip.get("hook"))
        logging.info("SCORE: %s", clip.get("score"))
        logging.info("REASON: %s", clip.get("reason"))
        logging.info("FILE: %s", file_path)
        logging.info("CAPTION: %s", caption)
        logging.info("======================================")

        # Auto-publishing requires an external hosting system
        # that uploads this MP4 and returns a public URL.
        if PUBLIC_VIDEO_URL_TEMPLATE and published_count < MAX_POSTS_PER_RUN:
            public_url = PUBLIC_VIDEO_URL_TEMPLATE.format(
                filename=file_path.name
            )

            if RIGHTS_CLEARED:
                try:
                    publish_reel(public_url, caption)

                    history["clips"].append(item["clip_key"])
                    save_history(history)
                    published_count += 1

                except Exception as e:
                    logging.error("Instagram publish failed: %s", e)

        else:
            logging.info("Saved for review — not automatically published.")

    logging.info("Finished.")
    logging.info("Clips saved in: %s", OUTPUT.resolve())


if __name__ == "__main__":
    main()
