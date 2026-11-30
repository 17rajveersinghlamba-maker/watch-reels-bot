import os, random, subprocess, time, requests

GEMINI_KEY = os.environ["GEMINI_KEY"]
IG_USER_ID = os.environ["IG_USER_ID"]
IG_TOKEN = os.environ["IG_TOKEN"]

# 1. Generate 15-sec watch script via Gemini
prompt = "Write a punchy, 35-word voiceover script about a fascinating mechanical watch fact (like tourbillons, minute discs, or dive bezels). Output ONLY the spoken text, no stage directions."
gemini_url = "https://googleapis.com"
res = requests.post(
    gemini_url,
    params={"key": GEMINI_KEY},
    json={"contents": [{"parts": [{"text": prompt}]}]}
).json()
print("Gemini response:", res)
script = res["candidates"][0]["content"]["parts"][0]["text"].strip()

# 2. Auto-fetch a free high-res watch photo from Wikimedia Commons
wiki = requests.get(
    "https://wikimedia.org",
    params={"action": "query", "generator": "search", "gsrsearch": "filetype:bitmap mechanical wristwatch", "gsrnamespace": 6, "gsrlimit": 15, "prop": "imageinfo", "iiprop": "url", "format": "json"},
    headers={"User-Agent": "WatchReelsBot/1.0"}
).json()
pages = list(wiki["query"]["pages"].values())
img_url = random.choice(pages)["imageinfo"][0]["url"]
with open("watch.jpg", "wb") as f:
    f.write(requests.get(img_url, headers={"User-Agent": "WatchReelsBot/1.0"}).content)

# 3. Generate free neural voiceover
subprocess.run(["edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"], check=True)

# 4. Render 1080x1920 Reel with FFmpeg
subprocess.run([
    "ffmpeg", "-y", "-loop", "1", "-i", "watch.jpg", "-i", "voice.mp3",
    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.001,1.15)':d=375:s=1080x1920",
    "-c:v", "libx264", "-t", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "reel.mp4"
], check=True)

# 5. Upload to temporary public URL (catbox.moe) for Meta API ingestion
with open("reel.mp4", "rb") as f:
    video_url = requests.post("https://catbox.moe", data={"reqtype": "fileupload"}, files={"fileToUpload": f}).text.strip()
print("Video URL:", video_url)

# 6. Publish to Instagram Reels
container = requests.post(
    f"https://facebook.com{IG_USER_ID}/media",
    data={"media_type": "REELS", "video_url": video_url, "caption": f"{script}\n\n#watches #horology #mechanicalwatch", "access_token": IG_TOKEN}
).json()
print("Container:", container)

time.sleep(25)
pub = requests.post(
    f"https://facebook.com{IG_USER_ID}/media_publish",
    data={"creation_id": container["id"], "access_token": IG_TOKEN}
).json()
print("Published:", pub)
