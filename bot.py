import os, random, subprocess, time, math, requests
from PIL import Image, ImageDraw, ImageFont

GEMINI_KEY = os.environ.get("GEMINI_KEY", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()

# 1. Generate watch script via Gemini (with instant fallback)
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
    print("Gemini fallback used:", e)

if not script:
    script = random.choice((
        "Inside every mechanical watch beats a tiny balance wheel oscillating eight times per second, keeping time without a single battery or microchip.",
        "A tourbillon rotates a mechanical watch's entire escapement inside a miniature cage every sixty seconds to cancel out gravity's effect on accuracy.",
        "A unidirectional dive bezel only turns counter-clockwise so if you bump it underwater, it can never accidentally make you think you have more air left."
    ))
print("Script:", script)

# 2. Generate a crisp 1080x1920 mechanical watch dial visual locally (never fails or 404s)
W, H = 1080, 1920
img = Image.new("RGB", (W, H), (14, 17, 22))
draw = ImageDraw.Draw(img)
cx, cy = W // 2, H // 2 - 80
# Outer steel bezel & dial rings
draw.ellipse((cx - 380, cy - 380, cx + 380, cy + 380), outline=(212, 175, 55), width=10)
draw.ellipse((cx - 345, cy - 345, cx + 345, cy + 345), fill=(22, 27, 34), outline=(180, 185, 195), width=4)
# Hour markers
for i in range(60):
    ang = math.radians(i * 6 - 90)
    r_out = 330
    r_in = 295 if i % 5 == 0 else 315
    w = 7 if i % 5 == 0 else 2
    col = (212, 175, 55) if i % 5 == 0 else (140, 145, 155)
    draw.line((cx + r_in * math.cos(ang), cy + r_in * math.sin(ang), cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)), fill=col, width=w)
# Watch hands (10:10 classic showcase position)
draw.line((cx, cy, cx - 150, cy - 95), fill=(240, 240, 240), width=14)
draw.line((cx, cy, cx + 210, cy - 130), fill=(240, 240, 240), width=9)
draw.line((cx, cy, cx + 60, cy + 240), fill=(212, 175, 55), width=4)
draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=(212, 175, 55))
img.save("watch.jpg", quality=95)
print("Generated watch.jpg successfully")

# 3. Generate free neural voiceover
subprocess.run(("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"), check=True)

# 4. Fast 1080x1920 Reel render (~5 seconds)
subprocess.run((
    "ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", "watch.jpg", "-i", "voice.mp3",
    "-vf", "scale=1150:2044,zoompan=z='min(zoom+0.0008,1.08)':d=360:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24",
    "-c:v", "libx264", "-preset", "ultrafast", "-t", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "reel.mp4"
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
