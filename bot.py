import os
import re
import json
import random
import asyncio
import subprocess
import tempfile
from pathlib import Path

import requests
import edge_tts
from PIL import Image

# ============================================================
# THE CHRONO ARCHIVE — INTERNET RESEARCH + REAL WATCH IMAGES
#
# Automatically:
# 1. Discovers recent watch-creator videos
# 2. Reads available transcripts
# 3. Finds a story worth telling
# 4. Writes an original documentary script
# 5. Searches the internet for images of the EXACT subjects
# 6. Downloads relevant images
# 7. Animates images into cinematic vertical clips
# 8. Creates AI voiceover
# 9. Creates captions
# 10. Produces final Reel MP4
#
# No manual footage library required.
# ============================================================

YT_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()

VOICE = os.getenv("VOICE_NAME", "en-US-AndrewNeural")
OUTPUT = Path(os.getenv("OUTPUT_PATH", "chrono_reel.mp4"))

W, H, FPS = 1080, 1920, 30

CREATORS = [
    "Teddy Baldassarre",
    "Nico Leonard",
    "Ben's Watches",
    "Goldammer",
]

HISTORY_FILE = Path("topic_history.json")
RESEARCH_FILE = Path("research.json")

HEADERS = {
    "User-Agent": "TheChronoArchive/1.0 (documentary image research)"
}

WATCH_TERMS = [
    "watch", "watches", "watchmaking", "horology", "rolex",
    "omega", "tudor", "cartier", "seiko", "patek", "chronograph",
    "movement", "calibre", "caliber", "tourbillon", "mechanical",
    "automatic", "quartz", "watch collector", "watch market",
    "vintage watch", "grand seiko", "escapement",
]

INTEREST_TERMS = [
    "controversial", "ridiculous", "overpriced", "underrated",
    "unbelievable", "actually", "honestly", "mistake", "problem",
    "worst", "best", "secret", "rare", "crazy", "wild", "truth",
    "love", "hate", "value", "money", "expensive", "cheap",
    "beautiful", "disaster", "because", "however", "but",
]

# ------------------------------------------------------------
# BASICS
# ------------------------------------------------------------

def run(cmd, timeout=180):
    subprocess.run(cmd, check=True, timeout=timeout)


def read_json(path, fallback):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return fallback


def save_json(path, data):
    Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def duration_of(path):
    r = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1",
        str(path),
    ])
    return float(r.decode().strip())


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


# ------------------------------------------------------------
# AI
# ------------------------------------------------------------

def ask_ai(prompt):
    if not GEMINI_KEY:
        return None

    models = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]

    for model in models:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [
                        {"parts": [{"text": prompt}]}
                    ],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.8,
                    },
                },
                timeout=60,
            )

            if not r.ok:
                print("Gemini error:", r.status_code, r.text[:300])
                continue

            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            start = text.find("{")
            end = text.rfind("}") + 1

            if start >= 0 and end > start:
                return json.loads(text[start:end])

        except Exception as e:
            print("AI request failed:", e)

    return None


# ------------------------------------------------------------
# RECENT YOUTUBE CREATOR DISCOVERY
# ------------------------------------------------------------

def youtube_search(query, limit=10):
    if not YT_KEY:
        raise RuntimeError("Missing YOUTUBE_API_KEY")

    r = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        params={
            "key": YT_KEY,
            "part": "snippet",
            "type": "video",
            "q": query,
            "order": "date",
            "maxResults": limit,
        },
        timeout=30,
    )
    r.raise_for_status()

    return r.json().get("items", [])


def discover_videos():
    videos = {}

    for creator in CREATORS:
        print("Searching creator:", creator)

        try:
            items = youtube_search(creator + " watch", 10)

            for item in items:
                video_id = item.get("id", {}).get("videoId")
                sn = item.get("snippet", {})

                if not video_id:
                    continue

                title = clean(sn.get("title"))
                description = clean(sn.get("description"))

                combined = (title + " " + description).lower()

                if not any(t in combined for t in WATCH_TERMS):
                    continue

                videos[video_id] = {
                    "id": video_id,
                    "title": title,
                    "channel": sn.get("channelTitle", creator),
                    "published": sn.get("publishedAt", ""),
                    "description": description[:1200],
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                }

        except Exception as e:
            print("Creator search failed:", creator, e)

    return list(videos.values())


# ------------------------------------------------------------
# TRANSCRIPTS
# ------------------------------------------------------------

def get_transcript(video_id):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        transcript = YouTubeTranscriptApi().fetch(video_id)

        return [
            {
                "start": float(s.start),
                "text": clean(s.text),
            }
            for s in transcript
            if clean(s.text)
        ]

    except Exception as e:
        print("No transcript:", video_id, str(e)[:200])
        return []


def transcript_candidates(video, transcript):
    candidates = []

    # Sliding transcript chunks to find interesting passages.
    for i in range(0, len(transcript), 5):
        chunk = transcript[i:i + 12]

        if len(chunk) < 3:
            continue

        text = clean(" ".join(x["text"] for x in chunk))
        low = text.lower()

        if len(text.split()) < 20:
            continue

        if not any(t in low for t in WATCH_TERMS):
            continue

        score = 0

        for term in WATCH_TERMS:
            if term in low:
                score += 2

        for term in INTEREST_TERMS:
            if term in low:
                score += 1.5

        score += min(len(text.split()) / 10, 5)

        if "?" in text:
            score += 2

        for filler in (
            "welcome back to the channel",
            "like and subscribe",
            "in today's video",
            "what's up guys",
        ):
            if filler in low:
                score -= 5

        candidates.append({
            "video": video,
            "start": chunk[0]["start"],
            "text": text,
            "score": score,
        })

    return candidates


def find_story_candidates():
    videos = discover_videos()
    candidates = []

    for video in videos:
        print("\nTranscript research:", video["title"])

        transcript = get_transcript(video["id"])

        if not transcript:
            continue

        candidates.extend(transcript_candidates(video, transcript))

    candidates.sort(key=lambda x: x["score"], reverse=True)

    return candidates


# ------------------------------------------------------------
# STORY + SCRIPT
# ------------------------------------------------------------

def generate_story(candidates):
    if not candidates:
        return None

    history = read_json(HISTORY_FILE, {"topics": []}).get("topics", [])

    research = candidates[:30]

    evidence = []

    for item in research:
        evidence.append({
            "creator": item["video"]["channel"],
            "video_title": item["video"]["title"],
            "published": item["video"]["published"],
            "transcript_excerpt": item["text"][:1000],
            "source_url": item["video"]["url"],
        })

    prompt = f"""
You are the lead writer for THE CHRONO ARCHIVE, a premium,
funny, fast-paced horology documentary channel.

Choose ONE genuinely compelling watch story from the source evidence.

Avoid recently covered subjects:
{json.dumps(history[-30:])}

SOURCE EVIDENCE:
{json.dumps(evidence, ensure_ascii=False)}

Requirements:
- Do not make up dates, prices, quotes, statistics, or events.
- Base the story on the source evidence.
- Clearly distinguish opinions from facts.
- Pick a specific story, not generic watch facts.
- Make it conversational, clever, funny, and genuinely human.
- No robotic narrator writing.
- No generic filler like "time is more than just time."
- Approximately 100-140 spoken words total.
- Four scenes.
- Each scene narration must be short and punchy.
- Each scene must have its own image_search query for the EXACT subject.
- Queries should name the actual watch/model/person/event when relevant.
- Never use vague queries such as "watch gears" if the story is about a
  specific Rolex, Omega, Seiko, person, event, or model.

Return JSON:
{{
  "topic": "specific story title",
  "hook_title": "short title, maximum 4 words",
  "caption": "Instagram caption and hashtags",
  "scenes": [
    {{
      "tag": "HOOK",
      "narration": "voiceover",
      "image_search": "specific image query for this exact scene"
    }},
    {{
      "tag": "CONTEXT",
      "narration": "voiceover",
      "image_search": "specific image query"
    }},
    {{
      "tag": "TWIST",
      "narration": "voiceover",
      "image_search": "specific image query"
    }},
    {{
      "tag": "PAYOFF",
      "narration": "voiceover",
      "image_search": "specific image query"
    }}
  ]
}}
"""

    plan = ask_ai(prompt)

    if not isinstance(plan, dict):
        print("AI script generation failed.")
        return None

    scenes = plan.get("scenes", [])

    if len(scenes) < 3:
        return None

    # Sanitize AI response.
    clean_scenes = []

    for scene in scenes[:4]:
        narration = clean(scene.get("narration"))
        query = clean(scene.get("image_search"))

        if not narration or not query:
            continue

        clean_scenes.append({
            "tag": clean(scene.get("tag", "STORY")).upper()[:20],
            "narration": narration,
            "image_search": query,
        })

    plan["scenes"] = clean_scenes

    if len(clean_scenes) < 3:
        return None

    plan["sources"] = [
        {
            "creator": c["video"]["channel"],
            "video": c["video"]["title"],
            "url": c["video"]["url"],
            "timestamp": c["start"],
        }
            for c in research
    ]

    return plan


# ------------------------------------------------------------
# ONLINE IMAGE SEARCH
# WIKIMEDIA COMMONS
# ------------------------------------------------------------

def query_tokens(text):
    words = re.findall(r"[a-z0-9]+", text.lower())

    stop = {
        "the", "a", "an", "and", "or", "of", "in", "on", "for",
        "with", "at", "to", "photo", "image", "picture", "watch",
        "watches", "wristwatch", "timepiece", "horology",
    }

    return {w for w in words if len(w) >= 3 and w not in stop}


def relevance_score(query, title):
    q = query_tokens(query)
    t = query_tokens(title)

    if not q or not t:
        return 0

    return len(q & t) / len(q)


def commons_search(query, limit=18):
    """
    Online image search.
    Search is based on the actual scene subject, not a generic watch query.
    """

    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": 6,
                "gsrlimit": limit,
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 1600,
                "format": "json",
            },
            headers=HEADERS,
            timeout=30,
        )

        r.raise_for_status()

        pages = list(
            (r.json().get("query", {}).get("pages") or {}).values()
        )

        results = []

        for page in pages:
            title = page.get("title", "")
            infos = page.get("imageinfo", [])

            if not infos:
                continue

            info = infos[0]
            url = info.get("thumburl") or info.get("url")
            mime = (info.get("mime") or "").lower()

            if not url:
                continue

            if mime not in ("image/jpeg", "image/png", "image/webp"):
                continue

            width = int(info.get("width", 0))
            height = int(info.get("height", 0))

            if width < 500 or height < 400:
                continue

            # Reject images whose titles don't reasonably match the scene.
            relevance = relevance_score(query, title)

            # A query containing a model/brand is expected to match.
            if relevance < 0.20:
                continue

            metadata = info.get("extmetadata", {})
            artist = metadata.get("Artist", {}).get("value", "")
            license_name = metadata.get("LicenseShortName", {}).get("value", "")
            credit = metadata.get("Credit", {}).get("value", "")
            description = metadata.get("ImageDescription", {}).get("value", "")

            results.append({
                "title": title,
                "url": url,
                "relevance": relevance,
                "width": width,
                "height": height,
                "license": license_name,
                "artist": artist,
                "credit": credit,
                "description": description,
            })

        results.sort(key=lambda x: x["relevance"], reverse=True)

        return results

    except Exception as e:
        print("Commons search failed:", e)
        return []


def pixabay_search(query, limit=12):
    """
    Optional second online source, activated if PIXABAY_API_KEY exists.
    """

    if not PIXABAY_KEY:
        return []

    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "image_type": "photo",
                "safesearch": "true",
                "per_page": limit,
                "orientation": "vertical",
            },
            timeout=30,
        )

        r.raise_for_status()

        results = []

        for hit in r.json().get("hits", []):
            title = hit.get("tags", "")
            url = hit.get("largeImageURL") or hit.get("webformatURL")

            if not url:
                continue

            relevance = relevance_score(query, title)

            # Don't use generic unrelated photos.
            if relevance < 0.20:
                continue

            results.append({
                "title": title,
                "url": url,
                "relevance": relevance,
                "license": "Pixabay content license - check usage terms",
                "artist": hit.get("user", ""),
                "credit": hit.get("user", ""),
            })

        results.sort(key=lambda x: x["relevance"], reverse=True)

        return results

    except Exception as e:
        print("Pixabay search failed:", e)
        return []


def download_image(url, output):
    try:
        r = requests.get(url, headers=HEADERS, timeout=40)
        r.raise_for_status()

        if len(r.content) < 15_000:
            return False

        temp = output.with_suffix(".download")

        temp.write_bytes(r.content)

        with Image.open(temp) as im:
            im.verify()

        with Image.open(temp) as im:
            im.convert("RGB").save(output, format="JPEG", quality=95)

        temp.unlink(missing_ok=True)
        return True

    except Exception as e:
        print("Image download failed:", str(e)[:200])
        output.with_suffix(".download").unlink(missing_ok=True)
        return False


def get_scene_image(query, out):
    """
    Search the web using the scene's exact subject.
    Try Commons first; optional Pixabay second.
    No random unrelated fallback.
    """

    print("IMAGE SEARCH:", query)

    commons = commons_search(query)

    for result in commons[:8]:
        if download_image(result["url"], out):
            return {
                "file": str(out),
                "source": "Wikimedia Commons",
                "title": result["title"],
                "url": result["url"],
                "license": result["license"],
                "artist": result["artist"],
                "credit": result["credit"],
                "query": query,
            }

    pixabay = pixabay_search(query)

    for result in pixabay[:8]:
        if download_image(result["url"], out):
            return {
                "file": str(out),
                "source": "Pixabay",
                "title": result["title"],
                "url": result["url"],
                "license": result["license"],
                "artist": result["artist"],
                "credit": result["credit"],
                "query": query,
            }

    print("NO RELEVANT IMAGE FOUND. Scene skipped:", query)
    return None


# ------------------------------------------------------------
# TEXT + VOICE
# ------------------------------------------------------------

async def make_voice(text, out):
    await edge_tts.Communicate(
        text,
        VOICE,
        rate="+5%",
        pitch="+0Hz",
    ).save(str(out))


def make_caption(text, output, seconds):
    """
    Generate a caption plate as a transparent PNG.
    """

    W, CH = 1080, 440
    img = Image.new("RGBA", (W, CH), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    f = font(52)

    words = clean(text).split()
    lines = []
    cur = ""

    for word in words:
        test = (cur + " " + word).strip()

        if draw.textbbox((0, 0), test, font=f)[2] < 900:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word

    if cur:
        lines.append(cur)

    lines = lines[:4]
    line_height = 68
    start_y = (CH - line_height * len(lines)) // 2

    for i, line in enumerate(lines):
        bb = draw.textbbox((0, 0), line, font=f)
        tw = bb[2] - bb[0]
        th = bb[3] - bb[1]
        x = (W - tw) // 2
        y = start_y + i * line_height

        draw.rounded_rectangle(
            (x - 22, y - 10, x + tw + 22, y + th + 16),
            radius=18,
            fill=(0, 0, 0, 200),
        )

        draw.text(
            (x, y),
            line,
            fill=(255, 255, 255, 255),
            font=f,
            stroke_width=2,
            stroke_fill=(0, 0, 0, 255),
        )

    img.save(output)


def make_hud(scene_idx, total, title, tag, out):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    gold = (218, 178, 91, 255)
    white = (245, 245, 245, 255)

    f = font(34)
    f2 = font(28)

    draw.rounded_rectangle(
        (70, 120, 380, 185),
        radius=15,
        fill=(8, 10, 15, 210),
        outline=gold,
        width=3,
    )

    draw.text((94, 133), tag[:18].upper(), font=f2, fill=gold)

    title = " ".join(title.upper().split()[:5])

    draw.text(
        (70, 230),
        title[:45],
        font=f2,
        fill=white,
        stroke_width=2,
        stroke_fill=(0, 0, 0, 255),
    )

    # Segmented progress bar
    margin = 70
    gap = 14
    seg = (W - margin * 2 - gap * (total - 1)) // total

    for i in range(total):
        x = margin + i * (seg + gap)
        col = gold if i <= scene_idx else (255, 255, 255, 80)

        draw.rounded_rectangle(
            (x, H - 125, x + seg, H - 115),
            radius=5,
            fill=col,
        )

    img.save(out)


# ------------------------------------------------------------
# CINEMATIC IMAGE MOTION
# ------------------------------------------------------------

def image_motion(image_path, voice_path, hud_path, caption_path, output):
    """
    Slow cinematic zoom/pan on a real subject image.
    """

    dur = duration_of(voice_path)

    # Gentle Ken Burns zoom. Slight variation to prevent repetitive movement.
    zoom_direction = random.choice(["in", "out"])

    if zoom_direction == "in":
        zoom = (
            "zoompan=z='min(zoom+0.0008,1.12)':"
            "x='iw/2-(iw/zoom/2)+sin(on/50)*12':"
            "y='ih/2-(ih/zoom/2)+cos(on/60)*8':"
            "d=1:s=1080x1920:fps=30"
        )
    else:
        zoom = (
            "zoompan=z='if(eq(on,1),1.12,max(zoom-0.0008,1.0))':"
            "x='iw/2-(iw/zoom/2)+sin(on/50)*12':"
            "y='ih/2-(ih/zoom/2)+cos(on/60)*8':"
            "d=1:s=1080x1920:fps=30"
        )

    filter_complex = (
        f"[0:v]scale=1200:2134:force_original_aspect_ratio=increase,"
        f"crop=1200:2134,{zoom},format=yuv420p[base];"
        "[base][1:v]overlay=0:0[v1];"
        "[v1][2:v]overlay=0:1450[v2];"
        "[v2][3:v]overlay=0:0[vout]"
    )

    run([
        "ffmpeg", "-y",
        "-loop", "1",
        "-t", f"{dur:.3f}",
        "-i", str(image_path),
        "-loop", "1",
        "-t", f"{dur:.3f}",
        "-i", str(hud_path),
        "-loop", "1",
        "-t", f"{dur:.3f}",
        "-i", str(caption_path),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-pix_fmt", "yuv420p",
        "-an",
        str(output),
    ])


# ------------------------------------------------------------
# AUDIO
# ------------------------------------------------------------

def concat_files(files, output, stream_type):
    listing = output.parent / f"{stream_type}_concat.txt"

    listing.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in files),
        encoding="utf-8",
    )

    if stream_type == "audio":
        run([
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(listing),
            "-ar", "44100",
            "-ac", "2",
            "-c:a", "aac",
            "-b:a", "192k",
            str(output),
        ])
    else:
        run([
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(listing),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "19",
            "-pix_fmt", "yuv420p",
            str(output),
        ])


# ------------------------------------------------------------
# BUILD REEL
# ------------------------------------------------------------

def build_reel(plan):
    with tempfile.TemporaryDirectory(prefix="chrono_archive_") as temp:
        work = Path(temp)

        video_clips = []
        audio_clips = []
        credits = []

        scenes = plan["scenes"]

        for idx, scene in enumerate(scenes):
            print("\nSCENE", idx + 1, scene["tag"])
            print("Narration:", scene["narration"])
            print("Searching image for:", scene["image_search"])

            image_path = work / f"scene_{idx}.jpg"

            image_data = get_scene_image(
                scene["image_search"],
                image_path,
            )

            if not image_data:
                print("SKIPPING scene — no matching image")
                continue

            credits.append(image_data)

            audio = work / f"voice_{idx}.mp3"
            asyncio.run(make_voice(scene["narration"], audio))

            dur = duration_of(audio)

            hud = work / f"hud_{idx}.png"
            caption = work / f"caption_{idx}.png"
            video = work / f"scene_{idx}.mp4"

            make_hud(
                idx,
                len(scenes),
                plan.get("hook_title", plan["topic"]),
                scene["tag"],
                hud,
            )

            make_caption(
                scene["narration"],
                caption,
                dur,
            )

            image_motion(
                image_path,
                audio,
                hud,
                caption,
                video,
            )

            video_clips.append(video)
            audio_clips.append(audio)

        if not video_clips:
            raise RuntimeError(
                "No scenes had relevant online images. Reel cancelled."
            )

        # Join video.
        joined_video = work / "joined_video.mp4"
        concat_files(video_clips, joined_video, "video")

        # Join voice.
        joined_audio = work / "joined_audio.m4a"
        concat_files(audio_clips, joined_audio, "audio")

        # Final mux.
        run([
            "ffmpeg", "-y",
            "-i", str(joined_video),
            "-i", str(joined_audio),
            "-map", "0:v",
            "-map", "1:a",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(OUTPUT),
        ])

    return credits


# ------------------------------------------------------------
# MAIN
# ------------------------------------------------------------

def main():
    print("=" * 60)
    print("THE CHRONO ARCHIVE")
    print("ONLINE STORY DISCOVERY + SUBJECT-SPECIFIC IMAGE RESEARCH")
    print("=" * 60)

    candidates = find_story_candidates()

    if not candidates:
        print("No usable watch transcripts found.")
        return

    # Save research candidates for transparency.
    save_json(
        RESEARCH_FILE,
        [
            {
                "creator": c["video"]["channel"],
                "title": c["video"]["title"],
                "source_url": c["video"]["url"],
                "timestamp": c["start"],
                "score": c["score"],
                "transcript_excerpt": c["text"],
            }
            for c in candidates[:30]
        ],
    )

    plan = generate_story(candidates)

    if not plan:
        print("Could not generate a reliable script. No Reel made.")
        return

    print("\nTOPIC:", plan.get("topic"))
    print("HOOK:", plan.get("hook_title"))

    for i, scene in enumerate(plan["scenes"], 1):
        print(f"\nScene {i}: {scene['tag']}")
        print(scene["narration"])
        print("Image query:", scene["image_search"])

    save_json("last_script.json", plan)

    credits = build_reel(plan)

    save_json(
        "image_credits.json",
        credits,
    )

    print("\n" + "=" * 60)
    print("REEL CREATED:", OUTPUT)
    print("IMAGE CREDITS: image_credits.json")
    print("RESEARCH: research.json")
    print("=" * 60)

    if not DRY_RUN:
        print("DRY_RUN is disabled.")
        print("Instagram publishing should be handled by your posting workflow.")
    else:
        print("DRY RUN — Reel rendered but not published.")


if __name__ == "__main__":
    main()
