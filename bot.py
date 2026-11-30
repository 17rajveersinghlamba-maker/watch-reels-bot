import os, random, subprocess, time, requests

GEMINI_KEY = os.environ.get("GEMINI_KEY", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()

# 1. Generate script (with instant fallback if Gemini fails)
script = ""
try:
    r = requests.post(
        "https://googleapis.com",
        params={"key": GEMINI_KEY},
        json={"contents": [{"parts": [{"text": "Write a 30-word spoken fact about mechanical watches. Plain text only."}]}]},
        timeout=15
    )
    if r.status_code == 200:
        cand = next(iter(r.json().get("candidates", ())), {})
        part = next(iter(cand.get("content", {}).get("parts", ())), {})
        script = part.get("text", "").strip()
except Exception as e:
    print("Gemini skipped:", e)

if not script:
    script = random.choice((
        "Inside every mechanical watch beats a tiny balance wheel oscillating eight times per second, keeping time without a single battery or microchip.",
        "A tourbillon rotates a mechanical watch's entire escapement inside a miniature cage every sixty seconds to cancel out gravity's effect on accuracy.",
        "A unidirectional dive bezel only turns counter-clockwise so if you bump it underwater, it can never accidentally make you think you have more air left."
    ))
print("Using script:", script)

# 2. Download a guaranteed real watch image (using Wikimedia's direct Special:RandomInCategory redirect)
img_url = "https://wikimedia.org"
# Fallback direct Wikimedia Commons watch photos that never 404
watch_urls = (
    "https://wikimedia.org",
    "https://wikimedia.org",
    "https://wikimedia.org"
)
for url in watch_urls:
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    if resp.status_code == 200 and len(resp.content) > 10000:
        with open("watch.jpg", "wb") as f:
            f.write(resp.content)
        print("Downloaded image:", url)
        break

# 3. Generate voiceover
subprocess.run(("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"), check=True)

# 4. Render 1080x1920 Reel
subprocess.run((
    "ffmpeg", "-y", "-loop", "1", "-i", "watch.jpg", "-i", "voice.mp3",
    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.001,1.15)':d=375:s=1080x1920",
    "-c:v", "libx264", "-t", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "reel.mp4"
), check=True)

# 5. Upload video to catbox.moe
with open("reel.mp4", "rb") as f:
    video_url = requests.post("https://catbox.moe", data={"reqtype": "fileupload"}, files={"fileToUpload": f}, timeout=30).text.strip()
print("Video URL:", video_url)

# 6. Publish to Instagram
container = requests.post(
    f"https://facebook.com{IG_USER_ID}/media",
    data={"media_type": "REELS", "video_url": video_url, "caption": f"{script}\n\n#watches #horology #mechanicalwatch", "access_token": IG_TOKEN},
    timeout=20
).json()
print("Container response:", container)

time.sleep(25)
pub = requests.post(
    f"https://facebook.com{IG_USER_ID}/media_publish",
    data={"creation_id": container.get("id"), "access_token": IG_TOKEN},
    timeout=20
).json()
print("Publish response:", pub)
