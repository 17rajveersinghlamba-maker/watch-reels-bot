import os
import re
import json
import random
import subprocess
from pathlib import Path

import requests

# Install:
# pip install requests youtube-transcript-api
# System dependency: ffmpeg + ffprobe

# --------------------------------------------------
# CONFIG
# --------------------------------------------------

YT_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
OUTPUT = Path("chrono_reel.mp4")
SOURCE_DIR = Path("source_videos")
SOURCE_DIR.mkdir(exist_ok=True)

W, H = 1080, 1920
CLIP_SECONDS = 18
MAX_CLIPS = 4

CREATORS = [
    "Teddy Baldassarre",
    "Nico Leonard",
    "Ben's Watches",
    "Goldammer",
]

WATCH_TERMS = [
    "rolex", "omega", "tudor", "cartier", "patek", "watch",
    "watches", "watchmaking", "horology", "chronograph", "movement",
    "mechanical", "automatic", "quartz", "vintage", "seiko",
    "grand seiko", "aud", "caliber", "calibre", "escapement",
    "tourbillon", "watch collector", "watch review", "watch market",
]

INTEREST_TERMS = [
    "insane", "crazy", "ridiculous", "unbelievable", "honestly",
    "controversial", "problem", "worst", "best", "overpriced",
    "mistake", "wrong", "right", "why", "secret", "never",
    "always", "truth", "actually", "disaster", "beautiful",
    "hate", "love", "stupid", "wild", "incredible", "money",
    "expensive", "cheap", "value", "rare", "unfortunately",
]

HEAD = {"User-Agent": "ChronoArchive/1.0"}

# --------------------------------------------------
# YOUTUBE SEARCH
# --------------------------------------------------

def yt_search(query, max_results=10):
    if not YT_KEY:
        raise RuntimeError("Missing YOUTUBE_API_KEY")

    r = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        params={
            "key": YT_KEY,
            "q": query,
            "part": "snippet",
            "type": "video",
            "order": "date",
            "maxResults": max_results,
            "videoDuration": "medium",
        },
        headers=HEAD,
        timeout=30,
    )
    r.raise_for_status()

    return r.json().get("items", [])


def find_recent_videos():
    found = {}

    for creator in CREATORS:
        print(f"Searching: {creator}")

        try:
            results = yt_search(
                f"{creator} watch",
                max_results=10,
            )

            for item in results:
                vid = item["id"]["videoId"]
                snippet = item["snippet"]

                found[vid] = {
                    "id": vid,
                    "title": snippet.get("title", ""),
                    "channel": snippet.get("channelTitle", ""),
                    "published": snippet.get("publishedAt", ""),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }

        except Exception as e:
            print("Search failed:", creator, e)

    return list(found.values())


# --------------------------------------------------
# TRANSCRIPTS
# --------------------------------------------------

def get_transcript(video_id):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id)

        segments = []

        for s in transcript:
            text = str(s.text).strip()

            if text:
                segments.append({
                    "start": float(s.start),
                    "duration": float(s.duration),
                    "text": text,
                })

        return segments

    except Exception as e:
        print(f"Transcript unavailable for {video_id}: {e}")
        return []


def score_text(text):
    low = text.lower()
    score = 0

    for word in WATCH_TERMS:
        if word in low:
            score += 2

    for word in INTEREST_TERMS:
        if word in low:
            score += 2

    # Statements with substance are more useful than filler.
    score += min(len(text.split()) / 8, 4)

    # Penalize weak filler phrases.
    fillers = [
        "what's up guys",
        "welcome back to the channel",
        "like and subscribe",
        "in today's video",
        "before we get started",
    ]

    for phrase in fillers:
        if phrase in low:
            score -= 8

    return score


def get_moments(video, transcript):
    """
    Build transcript windows and rank interesting clip starts.
    """

    moments = []
    step = 5

    for i in range(0, len(transcript), step):
        chunk = transcript[i:i + 12]

        if not chunk:
            continue

        text = " ".join(s["text"] for s in chunk)
        start = chunk[0]["start"]

        if len(text.split()) < 20:
            continue

        score = score_text(text)

        # Prefer strong standalone commentary.
        if "?" in text:
            score += 2
        if "but" in text.lower():
            score += 1
        if "because" in text.lower():
            score += 1
        if any(w in text.lower() for w in ["however", "actually", "honestly"]):
            score += 2

        moments.append({
            "video_id": video["id"],
            "title": video["title"],
            "channel": video["channel"],
            "url": video["url"],
            "start": max(0, start),
            "score": score,
            "text": text,
        })

    moments.sort(key=lambda x: x["score"], reverse=True)
    return moments[:12]


# --------------------------------------------------
# MOMENT SELECTION
# --------------------------------------------------

def discover_best_moments():
    videos = find_recent_videos()
    print(f"Found {len(videos)} recent videos")

    candidates = []

    for video in videos:
        print("Transcript:", video["title"])

        transcript = get_transcript(video["id"])

        if not transcript:
            continue

        moments = get_moments(video, transcript)
        candidates.extend(moments)

    candidates.sort(key=lambda x: x["score"], reverse=True)

    selected = []
    used_video = set()

    for m in candidates:
        # Avoid using several clips from the same source.
        if m["video_id"] in used_video:
            continue

        if m["score"] < 5:
            continue

        selected.append(m)
        used_video.add(m["video_id"])

        if len(selected) >= MAX_CLIPS:
            break

    return selected


# --------------------------------------------------
# FOOTAGE INPUT
# --------------------------------------------------

def local_video_for(moment):
    """
    Put authorized source footage here:
    source_videos/YOUTUBE_VIDEO_ID.mp4
    """

    p = SOURCE_DIR / f"{moment['video_id']}.mp4"

    if p.exists():
        return p

    return None


def video_duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    return float(out.decode().strip())


# --------------------------------------------------
# CAPTIONS
# --------------------------------------------------

def escape_drawtext(text):
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def caption_filter(text):
    text = escape_drawtext(text[:150])

    return (
        "drawtext="
        f"text='{text}':"
        "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "fontsize=54:"
        "fontcolor=white:"
        "borderw=5:"
        "bordercolor=black:"
        "box=1:"
        "boxcolor=black@0.70:"
        "boxborder=20:"
        "x=(w-text_w)/2:"
        "y=h*0.70"
    )


# --------------------------------------------------
# CLIP RENDERING
# --------------------------------------------------

def render_clip(moment, source, output, index):
    duration = video_duration(source)

    start = min(
        moment["start"],
        max(0, duration - CLIP_SECONDS),
    )

    # Clip cannot exceed source duration.
    clip_len = min(CLIP_SECONDS, duration - start)

    if clip_len < 5:
        raise RuntimeError("Source clip is too short")

    # Transcript excerpt is used as subtitles/title overlay.
    caption = moment["text"]
    cap = caption_filter(caption)

    vf = (
        f"scale={W}:{H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},"
        f"fps=30,"
        f"{cap},"
        "format=yuv420p"
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-ss", f"{start:.2f}",
            "-i", str(source),
            "-t", f"{clip_len:.2f}",
            "-vf", vf,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "19",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ar", "44100",
            "-movflags", "+faststart",
            str(output),
        ],
        check=True,
        timeout=180,
    )


# --------------------------------------------------
# COMPILATION
# --------------------------------------------------

def compile_reel(clips, output):
    listing = output.parent / "chrono_clips.txt"

    listing.write_text(
        "\n".join(
            f"file '{c.resolve()}'"
            for c in clips
        ),
        encoding="utf-8",
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(listing),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "19",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output),
        ],
        check=True,
        timeout=300,
    )


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():
    print("=" * 60)
    print("THE CHRONO ARCHIVE — CREATOR MOMENT FINDER")
    print("=" * 60)

    moments = discover_best_moments()

    if not moments:
        print("No strong transcript moments found.")
        return

    print("\nSelected moments:\n")

    for i, m in enumerate(moments, 1):
        print(f"{i}. {m['channel']} — {m['title']}")
        print(f"   Score: {m['score']}")
        print(f"   Start: {m['start']:.1f}s")
        print(f"   URL: {m['url']}")
        print()

    # Save the research results even if source footage is missing.
    Path("selected_moments.json").write_text(
        json.dumps(moments, indent=2),
        encoding="utf-8",
    )

    renderable = []

    for m in moments:
        source = local_video_for(m)

        if source:
            renderable.append((m, source))
        else:
            print(
                "SOURCE FILE MISSING:",
                SOURCE_DIR / f"{m['video_id']}.mp4"
            )

    if not renderable:
        print("\nResearch completed, but no authorized local source clips.")
        print("See selected_moments.json for the selected videos and timestamps.")
        return

    clips = []

    with tempfile.TemporaryDirectory(prefix="chrono_") as td:
        work = Path(td)

        for i, (moment, source) in enumerate(renderable):
            out = work / f"clip_{i}.mp4"

            print(f"Rendering clip {i+1}...")
            render_clip(moment, source, out, i)
            clips.append(out)

        compile_reel(clips, OUTPUT)

    # Save sources used in this Reel.
    sources = [
        {
            "creator": m["channel"],
            "video": m["title"],
            "url": m["url"],
            "start_seconds": m["start"],
        }
        for m, _ in renderable
    ]

    Path("reel_sources.json").write_text(
        json.dumps(sources, indent=2),
        encoding="utf-8",
    )

    print("\nREEL CREATED:", OUTPUT)
    print("SOURCES SAVED: reel_sources.json")
    print("RESEARCH SAVED: selected_moments.json")
    print("Review the edit before publishing.")


if __name__ == "__main__":
    main()
