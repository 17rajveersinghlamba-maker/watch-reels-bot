#!/usr/bin/env python3
# bot.py — THE CHRONO ARCHIVE
import os, json, re, time, random, subprocess, requests
from pathlib import Path
from xml.etree import ElementTree as ET

OUT = Path("reels")
OUT.mkdir(exist_ok=True)

GEMINI_KEY = os.getenv("GEMINI_KEY", "")
IG_TOKEN = os.getenv("IG_TOKEN", "")
IG_USER_ID = os.getenv("IG_USER_ID", "")
PUBLISH = os.getenv("PUBLISH", "false").lower() == "true"
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

def run(cmd):
    subprocess.run(cmd, check=True)

def clean(text):
    return re.sub(r"\s+", " ", str(text)).strip()

def gemini(prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    r = requests.post(
        url,
        params={"key": GEMINI_KEY},
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"temperature": 0.7}},
        timeout=120
    )
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]

def fetch_story():
    feeds = [
        "https://www.hodinkee.com/feed",
        "https://www.fratellowatches.com/feed/",
        "https://monochrome-watches.com/feed/",
    ]
    stories = []
    for feed in feeds:
        try:
            root = ET.fromstring(requests.get(feed, timeout=20).content)
            for item in root.findall(".//item"):
                title = clean(item.findtext("title", ""))
                link = clean(item.findtext("link", ""))
                desc = clean(item.findtext("description", ""))
                if title and link:
                    stories.append({"title": title, "url": link, "description": desc})
        except Exception as e:
            print("Feed failed:", feed, e)

    if not stories:
        raise RuntimeError("No RSS stories found.")

    # Randomize to avoid always picking the first feed story
    random.shuffle(stories)

    for story in stories:
        if story["url"] not in read_history():
            return story
    return stories[0]

def read_history():
    p = OUT / "history.json"
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()))
    except Exception:
        return set()

def save_history(url):
    history = read_history()
    history.add(url)
    (OUT / "history.json").write_text(json.dumps(sorted(history), indent=2))

def make_script(story):
    prompt = f"""
You are the writer for THE CHRONO ARCHIVE, a premium watch documentary Instagram account.

ARTICLE:
Title: {story['title']}
URL: {story['url']}
Description: {story['description']}

Write a short, fact-conscious, visually compelling watch documentary Reel.
Return ONLY valid JSON in this schema:
{{
 "headline": "short cover headline",
 "caption": "Instagram caption, 2-4 sentences, include article link",
 "scenes": [
  {{"narration":"spoken narration for scene 1","visual_query":"specific image search query"}},
  {{"narration":"spoken narration for scene 2","visual_query":"specific image search query"}},
  {{"narration":"spoken narration for scene 3","visual_query":"specific image search query"}},
  {{"narration":"spoken narration for scene 4","visual_query":"specific image search query"}},
  {{"narration":"spoken narration for scene 5","visual_query":"specific image search query"}}
 ]
}}
Rules:
- Total narration 90-120 words maximum.
- Each scene narration should be 15-25 words.
- Do not invent dates, specs, quotes, prices, or historical claims.
- If a detail is not established by the supplied article, avoid stating it as fact.
- Make the opening hook strong, without clickbait.
- Image queries must be concrete and visually descriptive.
- No markdown fences.
"""
    raw = gemini(prompt)
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    raw = raw.strip("`")
    data = json.loads(raw)
    if len(data.get("scenes", [])) != 5:
        raise ValueError("Script must contain exactly five scenes.")
    return data

def commons_image(query):
    api = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query", "format": "json",
        "generator": "search", "gsrsearch": query,
        "gsrnamespace": 6, "gsrlimit": 12,
        "prop": "imageinfo", "iiprop": "url",
        "iiurlwidth": 1600
    }
    r = requests.get(api, params=params, timeout=30)
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", {})
    candidates = []
    for page in pages.values():
        info = page.get("imageinfo", [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if url and not url.lower().endswith((".svg", ".gif")):
            candidates.append(url)
    return candidates

def download_image(url, path):
    r = requests.get(url, timeout=45, headers={"User-Agent": "ChronoArchiveBot/1.0"})
    r.raise_for_status()
    path.write_bytes(r.content)

def source_scene_image(scene, index):
    query = scene["visual_query"]
    candidates = commons_image(query)
    if not candidates:
        candidates = commons_image(query + " wristwatch")
    if not candidates:
        raise RuntimeError(f"No Wikimedia images for: {query}")
    random.shuffle(candidates)
    target = OUT / f"scene_{index}.jpg"
    for url in candidates[:5]:
        try:
            download_image(url, target)
            return target
        except Exception as e:
            print("Image download failed:", e)
    raise RuntimeError(f"Could not download an image for scene {index}")

def tts(text, path):
    run(["edge-tts", "--voice", "en-US-GuyNeural", "--text", text, "--write-media", str(path)])

def render_scene(image, audio, output, narration):
    # 1080x1920 vertical, slow editorial movement, captions
    escaped = narration.replace("'", r"\'").replace(":", r"\:")
    vf = (
        "scale=1200:2134:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "zoompan=z='min(zoom+0.0005,1.08)':d=125:"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920,"
        "setsar=1,"
        "drawbox=x=0:y=1450:w=1080:h=470:color=black@0.48:t=fill,"
        f"drawtext=text='{escaped}':fontcolor=white:fontsize=52:"
        "line_spacing=12:x=(w-text_w)/2:y=1530:"
        "borderw=2:bordercolor=black@0.65"
    )
    run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(image),
        "-i", str(audio), "-vf", vf,
        "-t", "25", "-r", "25",
        "-c:v", "libx264", "-preset", "medium",
        "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(output)
    ])

def assemble(clips, output):
    inputs = []
    for clip in clips:
        inputs += ["-i", str(clip)]
    filter_parts = []
    for i in range(len(clips)):
        filter_parts.append(f"[{i}:v][{i}:a]")
    joined = "".join(filter_parts)
    filt = f"{joined}concat=n={len(clips)}:v=1:a=1[v][a]"
    run([
        "ffmpeg", "-y", *inputs, "-filter_complex", filt,
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium",
        "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(output)
    ])

def instagram_publish(video, caption):
    if not IG_TOKEN or not IG_USER_ID:
        raise RuntimeError("Instagram publishing requires IG_TOKEN and IG_USER_ID.")

    base = os.getenv("PUBLIC_REEL_BASE_URL", "").rstrip("/")
    if not base:
        raise RuntimeError("Set PUBLIC_REEL_BASE_URL to a public MP4 URL.")

    video_url = f"{base}/{video.name}"
    api = f"https://graph.facebook.com/v23.0/{IG_USER_ID}"

    # Create Reel container
    r = requests.post(
        f"{api}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN
        },
        timeout=60
    )
    r.raise_for_status()
    container_id = r.json()["id"]

    # Wait for processing
    for _ in range(30):
        status = requests.get(
            f"https://graph.facebook.com/v23.0/{container_id}",
            params={"fields": "status_code", "access_token": IG_TOKEN},
            timeout=30
        )
        status.raise_for_status()
        code = status.json().get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError("Instagram video processing failed.")
        time.sleep(10)

    # Publish
    pub = requests.post(
        f"{api}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=60
    )
    pub.raise_for_status()
    print("Instagram published:", pub.json())

def main():
    if not GEMINI_KEY:
        raise RuntimeError("Missing GEMINI_KEY.")

    story = fetch_story()
    print("Selected story:", story["title"], story["url"])

    script = make_script(story)
    print("Script:", json.dumps(script, indent=2))

    clips = []
    for i, scene in enumerate(script["scenes"], 1):
        image = source_scene_image(scene, i)
        audio = OUT / f"voice_{i}.mp3"
        clip = OUT / f"clip_{i}.mp4"
        tts(scene["narration"], audio)
        render_scene(image, audio, clip, scene["narration"])
        clips.append(clip)

    final = OUT / "chrono_archive_reel.mp4"
    assemble(clips, final)

    metadata = {
        "title": script["headline"],
        "caption": script["caption"],
        "source": story["url"],
        "video": str(final),
        "scenes": script["scenes"]
    }
    (OUT / "latest.json").write_text(json.dumps(metadata, indent=2))
    save_history(story["url"])

    print("REEL CREATED:", final)
    if PUBLISH:
        instagram_publish(final, script["caption"])

if __name__ == "__main__":
    main()
