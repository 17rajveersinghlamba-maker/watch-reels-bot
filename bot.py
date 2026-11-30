import os, json, random, time, textwrap, asyncio, subprocess, requests
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import edge_tts

# ================= CONFIG =================
IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()

VERSION = os.getenv("GRAPH_VERSION", "v26.0")
W, H = 1080, 1920
VOICE = "en-US-GuyNeural"
WORK = "work"
os.makedirs(WORK, exist_ok=True)

TOPICS = [
    "Why the tourbillon was invented",
    "The quartz crisis that nearly killed Swiss watchmaking",
    "Why Rolex watches have the reputation they have",
    "The weird history of the chronograph",
    "How a mechanical watch actually keeps time",
    "The story behind the GMT watch",
    "Why watchmakers put jewels inside movements",
    "The world's first wristwatch",
    "Why the moonwatch went to the Moon",
    "The mystery of the minute repeater",
    "How the perpetual calendar works",
    "Why watch movements have 28800 vibrations per hour",
    "The battle between automatic and manual watches",
    "The story of the dive watch",
    "Why some watches cost more than houses",
    "The history of the watch crown",
    "The tiny balance wheel doing all the work",
    "Why watches have 31 days when months don't",
    "The watch complication nobody needs but everybody loves",
    "How a watch can measure speed",
    "Why the ticking sound isn't actually one second",
    "The strange history of watchmaking patents",
    "The world's thinnest mechanical watches",
    "Why some watches run fast and some run slow",
    "The secret behind a watch's power reserve",
]

def run(cmd):
    subprocess.run(cmd, check=True)

def ask_gemini(prompt):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_KEY secret is missing")
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    r = requests.post(url, params={"key": GEMINI_KEY}, json={
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9}
    }, timeout=120)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]

def research(topic):
    # Gather background from Wikipedia search and extract a useful article.
    try:
        sr = requests.get("https://en.wikipedia.org/w/api.php", params={
            "action": "query", "list": "search", "srsearch": topic,
            "format": "json"
        }, timeout=30).json()
        results = sr["query"]["search"]
        if results:
            title = results[0]["title"]
            page = requests.get("https://en.wikipedia.org/w/api.php", params={
                "action": "query", "prop": "extracts", "explaintext": 1,
                "exchars": 6000, "titles": title, "format": "json"
            }, timeout=30).json()
            pages = page["query"]["pages"]
            return list(pages.values())[0].get("extract", "")
    except Exception as e:
        print("Research warning:", e)
    return ""

def make_episode(topic, research_text):
    prompt = f"""
You are a hilarious, knowledgeable watch enthusiast making an Instagram Reel for THE CHRONO ARCHIVE.

TOPIC: {topic}

BACKGROUND RESEARCH:
{research_text[:6000]}

Create an original 45-60 second mini-documentary.
Sound like a clever human talking to a friend, NOT a robot, advertiser, textbook, or AI.
Use genuinely funny jokes, surprising facts, analogies, story and personality.
Avoid fake facts. If unsure about a claim, leave it out.
No generic "welcome back". No forced follow/like CTA.

Return ONLY valid JSON:
{{
 "title":"short punchy title",
 "caption":"Instagram caption with hashtags",
 "scenes":[
  {{
   "narration":"spoken natural narration, about 8-15 seconds",
   "visual_query":"specific real-world photo search terms",
   "screen_text":"short readable phrase, max 6 words"
  }}
 ]
}}
Create 5 or 6 scenes. Give the story a strong hook, explain the problem, reveal the history, explain how it works, and end with a memorable payoff. Vary sentence length. Be funny but accurate.
"""
    raw = ask_gemini(prompt)
    raw = raw.strip().replace("```json", "").replace("```", "")
    data = json.loads(raw)
    if not data.get("scenes"):
        raise ValueError("Gemini returned no scenes")
    return data

def pixabay_photo(query):
    if PIXABAY_KEY:
        try:
            r = requests.get("https://pixabay.com/api/", params={
                "key": PIXABAY_KEY, "q": query, "image_type": "photo",
                "orientation": "vertical", "safesearch": "true",
                "per_page": 15
            }, timeout=30)
            r.raise_for_status()
            hits = r.json().get("hits", [])
            if hits:
                hit = random.choice(hits)
                url = hit.get("largeImageURL") or hit.get("webformatURL")
                img = requests.get(url, timeout=40)
                img.raise_for_status()
                return Image.open(BytesIO(img.content)).convert("RGB")
        except Exception as e:
            print("Pixabay warning:", e)

    # Wikimedia Commons fallback
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={
            "action": "query", "generator": "search", "gsrsearch": query,
            "gsrnamespace": 6, "gsrlimit": 8,
            "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 1200,
            "format": "json
        }, timeout=30).json()
        pages = list(r.get("query", {}).get("pages", {}).values())
        pages = [p for p in pages if p.get("imageinfo")]
        if pages:
            p = random.choice(pages)
            url = p["imageinfo"][0].get("thumburl") or p["imageinfo"][0]["url"]
            rr = requests.get(url, timeout=40)
            rr.raise_for_status()
            return Image.open(BytesIO(rr.content)).convert("RGB")
    except Exception as e:
        print("Commons fallback warning:", e)

    # Last resort: create a clean cinematic graphic
    img = Image.new("RGB", (W, H), (12, 16, 23))
    d = ImageDraw.Draw(img)
    for _ in range(80):
        x, y = random.randint(0, W), random.randint(0, H)
        rad = random.randint(2, 18)
        d.ellipse((x-rad, y-rad, x+rad, y+rad), fill=(35, 42, 52))
    d.ellipse((180, 520, 900, 1240), outline=(180, 145, 80), width=12)
    d.ellipse((240, 580, 840, 1180), outline=(120, 120, 120), width=5)
    return img

def get_font(size):
    for p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
    ]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def prepare_image(img, text, path):
    img = img.resize((W, H))
    # Dark gradient overlay for legible text
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(950, H):
        alpha = min(210, int((y-950)*0.25))
        od.line((0, y, W, y), fill=(0, 0, 0, alpha))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)
    d = ImageDraw.Draw(img)
    font = get_font(66)
    lines = textwrap.wrap((text or "").upper(), width=23)[:3]
    y = 1450
    for line in lines:
        box = d.textbbox((0, 0), line, font=font, stroke_width=2)
        x = (W-(box[2]-box[0]))//2
        d.text((x, y), line, font=font, fill=(255,255,255),
               stroke_width=2, stroke_fill=(0,0,0))
        y += 90
    # brand mark
    brandfont = get_font(38)
    d.text((55, 65), "THE CHRONO ARCHIVE", font=brandfont,
           fill=(220, 185, 110), stroke_width=1, stroke_fill=(0,0,0))
    img.convert("RGB").save(path, quality=94)

async def create_voice(text, output):
    communicate = edge_tts.Communicate(text, VOICE, rate="+3%", pitch="+0Hz")
    await communicate.save(output)

def make_scene(image_path, audio_path, out_path):
    # determine narration length from audio
    probe = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", audio_path
    ]).decode().strip()
    dur = max(4.0, float(probe) + 0.4)
    frames = int(dur * 30)
    run([
        "ffmpeg", "-y", "-loop", "1", "-i", image_path, "-i", audio_path,
        "-vf", f"scale=1200:2134,zoompan=z='min(zoom+0.00045,1.12)':d={frames}:s=1080x1920:fps=30,format=yuv420p",
        "-r", "30", "-t", str(dur), "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-shortest", out_path
    ])
    return dur

def render_episode(scenes):
    clips = []
    total = 0
    for i, scene in enumerate(scenes):
        print(f"Rendering scene {i+1}/{len(scenes)}")
        img = pixabay_photo(scene.get("visual_query", "luxury mechanical watch close up"))
        imgpath = f"{WORK}/img{i}.jpg"
        audiopath = f"{WORK}/voice{i}.mp3"
        clip = f"{WORK}/clip{i}.mp4"
        prepare_image(img, scene.get("screen_text", ""), imgpath)
        asyncio.run(create_voice(scene["narration"], audiopath))
        total += make_scene(imgpath, audiopath, clip)
        clips.append(clip)

    with open(f"{WORK}/concat.txt", "w") as f:
        for c in clips:
            f.write(f"file '{os.path.abspath(c)}'\n")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
         "-i", f"{WORK}/concat.txt", "-c", "copy", f"{WORK}/reel.mp4"])
    print(f"Finished video: {total:.1f}s")
    return f"{WORK}/reel.mp4"

def publish_reel(video, caption):
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("IG_USER_ID or IG_TOKEN missing")

    base = f"https://graph.facebook.com/{VERSION}"
    size = os.path.getsize(video)

    # Start resumable Reel upload session
    r = requests.post(f"{base}/{IG_ID}/media", data={
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": caption,
        "share_to_feed": "true",
        "access_token": IG_TOKEN
    }, timeout=60)
    print("Container response:", r.text)
    r.raise_for_status()
    container = r.json()["id"]

    # Upload file directly to Meta's upload endpoint
    upload_url = f"https://rupload.facebook.com/ig-api-upload/{VERSION}/{container}"
    with open(video, "rb") as f:
        upload = requests.post(upload_url, headers={
            "Authorization": f"OAuth {IG_TOKEN}",
            "offset": "0",
            "file_size": str(size),
            "Content-Type": "video/mp4"
        }, data=f, timeout=300)
    print("Upload response:", upload.text)
    upload.raise_for_status()

    # Wait for processing
    for attempt in range(30):
        status = requests.get(f"{base}/{container}", params={
            "fields": "status_code,status",
            "access_token": IG_TOKEN
        }, timeout=60)
        status.raise_for_status()
        info = status.json()
        print("Processing:", info)
        code = info.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {info}")
        time.sleep(10)
    else:
        raise TimeoutError("Instagram video processing timed out")

    # Publish
    r = requests.post(f"{base}/{IG_ID}/media_publish", data={
        "creation_id": container,
        "access_token": IG_TOKEN
    }, timeout=120)
    print("Publish response:", r.text)
    r.raise_for_status()
    return r.json().get("id")

def main():
    print("=== THE CHRONO ARCHIVE AUTOMATIC REEL BOT ===")
    topic = random.choice(TOPICS)
    print("Topic:", topic)

    facts = research(topic)
    print("Research length:", len(facts))
    episode = make_episode(topic, facts)

    scenes = episode["scenes"][:7]
    if len(scenes) < 4:
        raise RuntimeError("Episode needs at least 4 scenes")

    caption = episode.get("caption", f"{episode.get('title', topic)}\\n\\n#watchmaking #watches #horology #thechronoarchive")
    video = render_episode(scenes)

    print("Video ready. Publishing...")
    media_id = publish_reel(video, caption)
    print("SUCCESS! Instagram media ID:", media_id)

if __name__ == "__main__":
    main()
