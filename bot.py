#!/usr/bin/env python3
# THE CHRONO ARCHIVE
# Automated horology short-form video research and editing pipeline.
#
# Requirements:
#   ffmpeg
#   ffprobe
#   yt-dlp
#   requests
#   faster-whisper
#
# GitHub Actions secrets:
#   GEMINI_KEY
#
# GitHub Actions repository variable:
#   CREATOR_CHANNEL_IDS = channel_id_1;channel_id_2;channel_id_3
#
# IMPORTANT:
# Only process and publish video footage you have permission to use.

import os
import re
import json
import time
import logging
import subprocess
import hashlib
import xml.etree.ElementTree as ET

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote

import requests


# ============================================================
# CONFIG
# ============================================================

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
HISTORY_PATH = ROOT / "history.json"

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-2.5-flash-lite",
)

CHANNEL_IDS = [
    item.strip()
    for item in os.getenv("CREATOR_CHANNEL_IDS", "").split(";")
    if item.strip()
]

MAX_VIDEOS_PER_CHANNEL = int(
    os.getenv("MAX_VIDEOS_PER_CHANNEL", "2")
)
MAX_CLIPS_PER_VIDEO = int(
    os.getenv("MAX_CLIPS_PER_VIDEO", "2")
)
MIN_CLIP_SECONDS = int(
    os.getenv("MIN_CLIP_SECONDS", "22")
)
MAX_CLIP_SECONDS = int(
    os.getenv("MAX_CLIP_SECONDS", "45")
)
WHISPER_MODEL_NAME = os.getenv(
    "WHISPER_MODEL", "base"
)
MAX_TRANSCRIPT_CHARS = int(
    os.getenv("MAX_TRANSCRIPT_CHARS", "24000")
)

WIDTH = 1080
HEIGHT = 1920

HTTP_TIMEOUT = 45
GEMINI_TIMEOUT = 120
DOWNLOAD_TIMEOUT = 900
RENDER_TIMEOUT = 900

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; ChronoArchive/1.0)"
})


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("chrono")


# ============================================================
# GENERAL HELPERS
# ============================================================

def now_utc():
    return datetime.now(timezone.utc).isoformat()


def slugify(value, max_length=65):
    value = re.sub(r"[^\w\s-]", "", str(value))
    value = re.sub(r"[\s_-]+", "-", value)
    value = value.strip("-").lower()
    return value[:max_length] or "watch-video"


def run_command(command, timeout=300):
    log.info("EXEC: %s", " ".join(map(str, command)))

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "Command failed with exit code "
            f"{result.returncode}:\n"
            f"{result.stderr[-6000:]}"
        )

    return result


def safe_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def atomic_json_write(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")

    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    temp.replace(path)


def prepare():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    if not HISTORY_PATH.exists():
        atomic_json_write(
            HISTORY_PATH,
            {"videos": {}, "clips": []},
        )


# ============================================================
# DEPENDENCY CHECKS -- CORRECT FLAGS PER PROGRAM
# ============================================================

def check_dependencies():
    checks = {
        "ffmpeg": ["-version"],
        "ffprobe": ["-version"],
        "yt-dlp": ["--version"],
    }

    for program, arguments in checks.items():
        try:
            result = subprocess.run(
                [program, *arguments],
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                raise RuntimeError(
                    result.stderr.strip()
                    or result.stdout.strip()
                    or f"Exit code {result.returncode}"
                )

            output = (
                result.stdout.strip()
                or result.stderr.strip()
                or "OK"
            )

            log.info(
                "DEPENDENCY OK: %s | %s",
                program,
                output.splitlines()[0],
            )

        except FileNotFoundError as exc:
            raise RuntimeError(
                f"Missing executable: {program}"
            ) from exc

        except Exception as exc:
            raise RuntimeError(
                f"Dependency check failed for {program}: {exc}"
            ) from exc

    if not GEMINI_KEY:
        raise RuntimeError(
            "GEMINI_KEY is missing from GitHub Secrets."
        )

    if not CHANNEL_IDS:
        raise RuntimeError(
            "CREATOR_CHANNEL_IDS is missing from GitHub Variables."
        )

    log.info("All startup checks passed.")


# ============================================================
# HISTORY
# ============================================================

def load_history():
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            history = json.load(f)

        history.setdefault("videos", {})
        history.setdefault("clips", [])

        return history

    except (OSError, json.JSONDecodeError):
        return {
            "videos": {},
            "clips": [],
        }


def save_history(history):
    atomic_json_write(HISTORY_PATH, history)


def has_processed(history, video_id):
    return video_id in history["videos"]


def mark_processed(history, video, status, clip_count=0, error=None):
    history["videos"][video["id"]] = {
        "title": video["title"],
        "channel": video["channel"],
        "url": video["url"],
        "status": status,
        "clips_created": clip_count,
        "processed_at": now_utc(),
        "error": error,
    }


def make_clip_id(video_id, start, end):
    raw = f"{video_id}|{start:.2f}|{end:.2f}"
    return hashlib.sha1(
        raw.encode("utf-8")
    ).hexdigest()[:12]


# ============================================================
# YOUTUBE RSS
# ============================================================

ATOM = "{http://www.w3.org/2005/Atom}"
YT = "{http://www.youtube.com/xml/schemas/2015}"


def fetch_feed(channel_id):
    url = (
        "https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={quote(channel_id)}"
    )

    response = SESSION.get(url, timeout=HTTP_TIMEOUT)
    response.raise_for_status()

    return response.text


def parse_feed(xml_text, channel_id):
    root = ET.fromstring(xml_text)
    entries = root.findall(f"{ATOM}entry")

    videos = []

    for entry in entries:
        video_id = entry.findtext(f"{YT}videoId")
        title = entry.findtext(f"{ATOM}title", "Untitled")
        channel = entry.findtext(
            f"{ATOM}author/{ATOM}name",
            channel_id,
        )
        published = entry.findtext(f"{ATOM}published", "")

        if not video_id:
            continue

        videos.append({
            "id": video_id,
            "title": title.strip(),
            "channel": channel.strip(),
            "published": published,
            "url": f"https://www.youtube.com/watch?v={video_id}",
        })

    # RSS feeds are normally newest-first.
    return videos


def discover_videos(history):
    discovered = []

    for channel_id in CHANNEL_IDS:
        log.info("Checking channel: %s", channel_id)

        try:
            xml = fetch_feed(channel_id)
            videos = parse_feed(xml, channel_id)

            fresh = [
                video for video in videos
                if not has_processed(history, video["id"])
            ]

            fresh = fresh[:MAX_VIDEOS_PER_CHANNEL]

            log.info(
                "Channel %s: %d feed items, %d new",
                channel_id,
                len(videos),
                len(fresh),
            )

            discovered.extend(fresh)

        except Exception as exc:
            log.exception(
                "Feed failed for channel %s: %s",
                channel_id,
                exc,
            )

    return discovered


# ============================================================
# DOWNLOAD
# ============================================================

def download_video(video):
    video_id = video["id"]
    output_template = str(
        WORK / f"{video_id}.%(ext)s"
    )

    # Use merged MP4 when available. yt-dlp will use FFmpeg
    # to merge separate streams if necessary.
    command = [
        "yt-dlp",
        "--no-playlist",
        "--no-warnings",
        "--retries", "3",
        "--fragment-retries", "3",
        "--socket-timeout", "30",
        "--merge-output-format", "mp4",
        "-f", "bestvideo+bestaudio/best",
        "-o", output_template,
        video["url"],
    ]

    run_command(command, timeout=DOWNLOAD_TIMEOUT)

    possible = [
        WORK / f"{video_id}.mp4",
        WORK / f"{video_id}.mkv",
        WORK / f"{video_id}.webm",
    ]

    for path in possible:
        if path.exists() and path.stat().st_size > 100_000:
            log.info("Downloaded: %s", path)
            return path

    raise RuntimeError("Download finished but video file was not found.")


# ============================================================
# VIDEO METADATA
# ============================================================

def get_video_duration(path):
    result = run_command([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ], timeout=60)

    return float(result.stdout.strip())


# ============================================================
# TRANSCRIPTION
# ============================================================

WHISPER_INSTANCE = None


def get_whisper():
    global WHISPER_INSTANCE

    if WHISPER_INSTANCE is None:
        from faster_whisper import WhisperModel

        log.info(
            "Loading Whisper model: %s",
            WHISPER_MODEL_NAME,
        )

        WHISPER_INSTANCE = WhisperModel(
            WHISPER_MODEL_NAME,
            device="cpu",
            compute_type="int8",
        )

    return WHISPER_INSTANCE


def transcribe_video(path):
    model = get_whisper()

    segments, info = model.transcribe(
        str(path),
        beam_size=3,
        vad_filter=True,
        word_timestamps=False,
    )

    result = []
    text_parts = []

    for segment in segments:
        text = segment.text.strip()

        if not text:
            continue

        item = {
            "start": float(segment.start),
            "end": float(segment.end),
            "text": text,
        }

        result.append(item)
        text_parts.append(text)

    transcript = " ".join(text_parts)

    log.info(
        "Transcribed %d segments | language=%s | duration=%.1f",
        len(result),
        getattr(info, "language", "unknown"),
        getattr(info, "duration", 0.0),
    )

    return result, transcript


def transcript_for_ai(segments):
    lines = []

    for segment in segments:
        lines.append(
            f"[{segment['start']:.2f} - {segment['end']:.2f}] "
            f"{segment['text']}"
        )

    text = "\n".join(lines)

    if len(text) > MAX_TRANSCRIPT_CHARS:
        text = text[:MAX_TRANSCRIPT_CHARS]

    return text


# ============================================================
# GEMINI
# ============================================================

def gemini_request(prompt, temperature=0.7):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )

    payload = {
        "contents": [{
            "parts": [{
                "text": prompt,
            }]
        }],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }

    response = SESSION.post(
        url,
        params={"key": GEMINI_KEY},
        json=payload,
        timeout=GEMINI_TIMEOUT,
    )

    if not response.ok:
        raise RuntimeError(
            f"Gemini HTTP {response.status_code}: "
            f"{response.text[:2500]}"
        )

    data = response.json()

    candidates = data.get("candidates", [])

    if not candidates:
        raise RuntimeError(
            "Gemini returned no candidates: "
            + json.dumps(data)[:2000]
        )

    parts = candidates[0].get("content", {}).get("parts", [])
    output = "".join(
        part.get("text", "")
        for part in parts
    ).strip()

    if not output:
        raise RuntimeError("Gemini returned empty text.")

    output = re.sub(
        r"^```(?:json)?\s*",
        "",
        output,
        flags=re.IGNORECASE,
    )
    output = re.sub(r"\s*```$", "", output)

    return json.loads(output)


# ============================================================
# AI CLIP SELECTION
# ============================================================

CLIP_SELECTION_PROMPT = """
You are the video editor and entertainment researcher for THE CHRONO ARCHIVE,
a watch culture short-form documentary account.

Analyze the transcript with timestamps.

Find genuinely entertaining, self-contained moments that would make a
viewer stop scrolling.

PRIORITIZE:
- Funny roasts and blunt opinions
- Unexpected watch opinions
- Price shock and ridiculous pricing
- Controversial watch takes
- Funny stories and personal anecdotes
- Collector mistakes
- Unexpected comparisons
- Strong reactions or emotional moments
- Surprising facts explained in an entertaining way
- Memorable punchlines
- Interesting disagreements
- Weird, absurd, or relatable watch culture moments

AVOID:
- Generic introductions
- Sponsor segments
- Long greetings
- Repetitive technical explanations
- Flat segments without a payoff
- Clips that need extensive context
- Moments where the speaker is mid-sentence at the beginning or end
- Fabricating dialogue
- Choosing a segment just because it mentions a luxury brand

Each clip must:
- Be self-contained and understandable.
- Start as close as possible to the beginning of the interesting thought.
- End after the payoff.
- Have duration between MINIMUM and MAXIMUM seconds.
- Include complete spoken sentences whenever possible.
- Not overlap another selected clip.
- Use timestamps from the transcript only.
- Never invent quotes.

Rank moments by actual entertainment and hook potential.

Return valid JSON only:

{
  "clips": [
    {
      "start": 123.4,
      "end": 158.2,
      "score": 9,
      "category": "funny_opinion",
      "hook": "Short explanation of what makes this moment compelling",
      "reason": "Why this is worth watching"
    }
  ]
}

Return fewer clips if there are not enough strong moments.
Do not force selections.
"""


def select_clips(segments, duration):
    transcript = transcript_for_ai(segments)

    prompt = (
        CLIP_SELECTION_PROMPT
        + "\n\nMINIMUM: "
        + str(MIN_CLIP_SECONDS)
        + " seconds\nMAXIMUM: "
        + str(MAX_CLIP_SECONDS)
        + " seconds\nVIDEO DURATION: "
        + f"{duration:.2f} seconds\n\nTRANSCRIPT:\n"
        + transcript
    )

    data = gemini_request(prompt, temperature=0.85)
    clips = data.get("clips", [])

    valid = []

    for clip in clips:
        start = safe_float(clip.get("start"))
        end = safe_float(clip.get("end"))

        if start is None or end is None:
            continue

        start = max(0, start)
        end = min(duration, end)

        clip_duration = end - start

        if not (
            MIN_CLIP_SECONDS <= clip_duration <= MAX_CLIP_SECONDS
        ):
            continue

        if start >= duration or end <= start:
            continue

        score = int(clip.get("score", 0))

        if score < 7:
            continue

        clip["start"] = start
        clip["end"] = end
        clip["score"] = score

        valid.append(clip)

    # Highest-scoring moments first.
    valid.sort(
        key=lambda x: x.get("score", 0),
        reverse=True,
    )

    selected = []

    for clip in valid:
        overlaps = False

        for chosen in selected:
            if (
                clip["start"] < chosen["end"]
                and clip["end"] > chosen["start"]
            ):
                overlaps = True
                break

        if overlaps:
            continue

        selected.append(clip)

        if len(selected) >= MAX_CLIPS_PER_VIDEO:
            break

    return selected


# ============================================================
# CAPTIONS / SUBTITLES
# ============================================================

def segment_clip_captions(segments, start, end):
    captions = []

    for segment in segments:
        seg_start = segment["start"]
        seg_end = segment["end"]

        if seg_end <= start or seg_start >= end:
            continue

        local_start = max(0.0, seg_start - start)
        local_end = max(local_start, seg_end - start)

        captions.append({
            "start": local_start,
            "end": local_end,
            "text": segment["text"].strip(),
        })

    return captions


def ass_timestamp(seconds):
    seconds = max(0.0, float(seconds))

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centiseconds = int((seconds - int(seconds)) * 100)

    return (
        f"{hours}:{minutes:02d}:{secs:02d}.{centiseconds:02d}"
    )


def escape_ass_text(text):
    text = str(text)
    text = text.replace("\\", r"\\")
    text = text.replace("{", r"\{")
    text = text.replace("}", r"\}")
    text = text.replace("\n", r"\N")
    return text


def write_ass(captions, path):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H0000FFFF,&H00000000,&H99000000,1,0,0,0,100,100,0,0,1,5,2,2,80,80,260,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines = [header]

    for caption in captions:
        text = escape_ass_text(caption["text"])

        # Shorten long lines into readable chunks.
        text = text.strip()

        if not text:
            continue

        lines.append(
            "Dialogue: 0,"
            + ass_timestamp(caption["start"])
            + ","
            + ass_timestamp(caption["end"])
            + ",Default,,0,0,0,,"
            + text
        )

    path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


# ============================================================
# AI SOCIAL CAPTION
# ============================================================

def generate_social_caption(clip, source_title, channel):
    prompt = f"""
Write an entertaining Instagram Reel caption for a watch culture video.

SOURCE VIDEO: {source_title}
CREATOR: {channel}

CLIP CONTEXT:
{clip.get("hook", "")}

WHY THIS MOMENT:
{clip.get("reason", "")}

RULES:
- Do not pretend you watched anything beyond the provided context.
- Do not fabricate facts or dialogue.
- Sound like a witty watch enthusiast, not a marketing department.
- Keep it concise and conversational.
- Include a natural question that invites comments.
- Use 3-6 relevant hashtags.
- No generic "follow for more" filler.
- Do not mention AI.

Return JSON:
{{
  "caption": "Caption text with hashtags"
}}
"""

    try:
        data = gemini_request(prompt, temperature=0.8)
        caption = str(data.get("caption", "")).strip()

        if caption:
            return caption

    except Exception as exc:
        log.warning("Caption generation failed: %s", exc)

    fallback = clip.get("hook", "A moment from watch culture.")

    return (
        f"{fallback}\n\n"
        "What do you think?\n\n"
        "#watches #watchcommunity #horology #watchcollector"
    )


# ============================================================
# VIDEO RENDERING
# ============================================================

def render_clip(
    source,
    clip,
    captions,
    output_path,
):
    start = float(clip["start"])
    end = float(clip["end"])
    duration = end - start

    if duration <= 0:
        raise RuntimeError("Invalid clip duration.")

    ass_path = output_path.with_suffix(".ass")
    write_ass(captions, ass_path)

    # Background: crop-fill, blur, darken.
    # Foreground: scale to fit 1080x1920 and center.
    #
    # The foreground uses "decrease" so the blurred background
    # remains visible around the video instead of being covered.

    filter_complex = (
        "[0:v]"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "boxblur=20:10,"
        "eq=brightness=-0.20[bg];"
        "[0:v]"
        "scale=1080:1920:force_original_aspect_ratio=decrease"
        "[fg];"
        "[bg][fg]"
        "overlay=(W-w)/2:(H-h)/2,"
        f"ass='{ass_path.as_posix()}'"
        "[v]"
    )

    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-ss", f"{start:.3f}",
        "-i", str(source),
        "-t", f"{duration:.3f}",
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(output_path),
    ]

    run_command(command, timeout=RENDER_TIMEOUT)

    if not output_path.exists() or output_path.stat().st_size < 100_000:
        raise RuntimeError("Rendered file missing or unexpectedly small.")

    log.info("RENDERED: %s", output_path)


# ============================================================
# PROCESS ONE VIDEO
# ============================================================

def process_video(video, history):
    log.info("=" * 65)
    log.info("VIDEO: %s", video["title"])
    log.info("URL: %s", video["url"])
    log.info("=" * 65)

    video_path = None
    clips_created = 0

    try:
        video_path = download_video(video)

        duration = get_video_duration(video_path)

        if duration < MIN_CLIP_SECONDS:
            raise RuntimeError(
                f"Source video too short: {duration:.1f}s"
            )

        segments, transcript = transcribe_video(video_path)

        if not segments or not transcript.strip():
            raise RuntimeError("No usable transcript generated.")

        candidates = select_clips(
            segments,
            duration,
        )

        log.info("AI selected %d clips.", len(candidates))

        if not candidates:
            mark_processed(
                history,
                video,
                status="no_good_clips",
                clip_count=0,
            )
            save_history(history)
            return 0

        for index, clip in enumerate(candidates, start=1):
            start = clip["start"]
            end = clip["end"]

            unique_id = make_clip_id(
                video["id"],
                start,
                end,
            )

            if unique_id in history.get("clips", []):
                log.info("Already created clip: %s", unique_id)
                continue

            name = (
                slugify(video["channel"])
                + "-"
                + slugify(video["title"])
                + f"-{index}-{unique_id}"
            )

            output_path = REELS / f"{name}.mp4"

            clip_captions = segment_clip_captions(
                segments,
                start,
                end,
            )

            render_clip(
                video_path,
                clip,
                clip_captions,
                output_path,
            )

            social_caption = generate_social_caption(
                clip,
                video["title"],
                video["channel"],
            )

            caption_path = output_path.with_suffix(".txt")

            caption_text = (
                social_caption
                + "\n\nSource video: "
                + video["url"]
                + "\nCreator: "
                + video["channel"]
                + "\nClip: "
                + f"{start:.2f}-{end:.2f}s"
                + "\nClip idea: "
                + clip.get("hook", "")
            )

            caption_path.write_text(
                caption_text,
                encoding="utf-8",
            )

            history.setdefault("clips", []).append(unique_id)
            clips_created += 1

            save_history(history)

        mark_processed(
            history,
            video,
            status="completed",
            clip_count=clips_created,
        )

        save_history(history)

        return clips_created

    except Exception as exc:
        log.exception(
            "VIDEO FAILED: %s | %s",
            video.get("title"),
            exc,
        )

        mark_processed(
            history,
            video,
            status="failed",
            clip_count=clips_created,
            error=str(exc)[:1000],
        )

        save_history(history)

        # Do not let one bad video stop the entire batch.
        return clips_created

    finally:
        # Clean downloaded source to save runner storage.
        if video_path and video_path.exists():
            try:
                video_path.unlink()
            except Exception:
                log.warning(
                    "Could not delete source file: %s",
                    video_path,
                )


# ============================================================
# MAIN
# ============================================================

def main():
    prepare()

    log.info("=" * 65)
    log.info("THE CHRONO ARCHIVE")
    log.info("Horology video research and editing pipeline")
    log.info("=" * 65)

    check_dependencies()

    history = load_history()

    videos = discover_videos(history)

    log.info("New videos discovered: %d", len(videos))

    if not videos:
        log.info("Nothing new to process.")
        save_history(history)
        return

    total_clips = 0
    successes = 0
    failures = 0

    for video in videos:
        try:
            count = process_video(video, history)
            total_clips += count
            successes += 1

        except Exception:
            failures += 1
            log.exception(
                "Unexpected processing failure: %s",
                video.get("title"),
            )

        # Small delay between videos.
        time.sleep(2)

    save_history(history)

    log.info("=" * 65)
    log.info("RUN COMPLETE")
    log.info("Videos attempted: %d", len(videos))
    log.info("Videos completed without fatal exception: %d", successes)
    log.info("Unexpected failures: %d", failures)
    log.info("Clips created: %d", total_clips)
    log.info("Reels directory: %s", REELS)
    log.info("=" * 65)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.warning("Interrupted.")
    except Exception as exc:
        log.exception("FATAL PIPELINE ERROR: %s", exc)
        raise
