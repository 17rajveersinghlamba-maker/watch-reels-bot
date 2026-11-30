import os, random, subprocess, time, requests

GEMINI_KEY = os.environ["GEMINI_KEY"].strip()
IG_USER_ID = os.environ["IG_USER_ID"].strip()
IG_TOKEN = os.environ["IG_TOKEN"].strip()

# 1. Generate 15-sec watch script via Gemini (with fallback)
prompt = "Write a punchy, 35-word voiceover script about a fascinating mechanical watch fact (like tourbillons, minute discs, or dive bezels). Output ONLY the spoken text, no stage directions."
r = requests.post(
    "https://googleapis.com",
    params={"key": GEMINI_KEY},
    json={"contents": [{"parts": [{"text": prompt}]}]}
)
print("Gemini status:", r.status_code)
if r.status_code == 200 and "candidates" in r.json():
    data = r.json()
    cand = data.get("candidates")[0]
    part = cand.get("content").get("parts")[0]
    script = part.get("text").strip()
else:
    script = random.choice([
        "Inside every mechanical watch beats a tiny balance wheel oscillating up to eight times per second, keeping time without a single battery or microchip.",
        "A tourbillon rotates a mechanical watch's entire escapement inside a miniature cage every sixty seconds to cancel out the effects of gravity on accuracy.",
        "A unidirectional dive bezel only turns counter-clockwise so if you bump it underwater, it can never accidentally make you think you have more oxygen left."
    ])
print("Script:", script)

# 2. Fetch a real high-res mechanical watch photo from Wikimedia Commons
wiki_res = requests.get(
    "https://wikimedia.org",
    params={
        "action": "query",
        "list": "categorymembers",
        "cmtitle": "Category:Mechanical_watches",
        "cmtype": "file",
        "cmlimit": 30,
        "format": "json"
    },
    headers={"User-Agent": "WatchReelsBot/1.0 (contact@example.com)"}
).json()

files = [m["title"] for m in wiki_res["query"]["categorymembers"] if m["title"].lower().endswith((".jpg", ".jpeg", ".png"))]
chosen_file = random.choice(files).replace("File:", "").replace(" ", "_")
img_url = f"https://wikimedia.org{chosen_file}?width=1080"
print("Downloading image:", img_url)

img_data = requests.get(img_url, headers={"User-Agent": "WatchReelsBot/1.0 (contact@example.com)"}).content
with open("watch.jpg", "wb") as f:
    f.write(img_data)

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
