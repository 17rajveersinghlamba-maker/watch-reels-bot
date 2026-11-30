import os
import random
import subprocess
import time
import math
import requests
from PIL import Image, ImageDraw

GEMINI_KEY = os.environ.get("GEMINI_KEY", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v27.0").strip()
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"

FACTS = (
    "Inside a mechanical watch, the balance wheel oscillates back and forth, dividing time into tiny, repeatable intervals without a battery.",
    "A tourbillon places the escapement inside a rotating cage, originally designed to help offset gravity's influence on pocket-watch accuracy.",
    "A dive watch bezel usually rotates only counter-clockwise, so an accidental bump cannot make elapsed underwater time appear shorter.",
    "The mainspring stores energy as it is wound, then releases it gradually through the gear train to power a mechanical watch.",
)


def require_secrets():
    missing = [name for name, value in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not value]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def get_script():
    if not GEMINI_KEY:
        print("GEMINI_KEY missing; using fallback fact.")
        return random.choice(FACTS)
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    prompt = "Write one accurate, interesting spoken fact about mechanical watches, 30 to 35 words. Plain text only, no quotation marks or hashtags."
    try:
        resp = requests.post(endpoint, params={"key": GEMINI_KEY}, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=25)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        if candidates:
            parts = (candidates[0].get("content") or {}).get("parts") or []
            if parts:
                text = (parts[0].get("text") or "").strip()
                if text:
                    return text
    except Exception as exc:
        print(f"Gemini failed; using fallback fact: {exc}")
    return random.choice(FACTS)



def make_dial_image(path="watch.jpg"):
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H), (14, 17, 22))
    draw = ImageDraw.Draw(img)
    cx, cy = W // 2, H // 2 - 80
    draw.ellipse((cx-380, cy-380, cx+380, cy+380), outline=(212, 175, 55), width=10)
    draw.ellipse((cx-345, cy-345, cx+345, cy+345), fill=(22, 27, 34), outline=(180, 185, 195), width=4)
    for i in range(60):
        angle = math.radians(i * 6 - 90)
        r_out = 330
        r_in = 295 if i % 5 == 0 else 315
        width = 7 if i % 5 == 0 else 2
        color = (212, 175, 55) if i % 5 == 0 else (140, 145, 155)
        draw.line((cx+r_in*math.cos(angle), cy+r_in*math.sin(angle), cx+r_out*math.cos(angle), cy+r_out*math.sin(angle)), fill=color, width=width)
    draw.line((cx, cy, cx-150, cy-95), fill=(240, 240, 240), width=14)
    draw.line((cx, cy, cx+210, cy-130), fill=(240, 240, 240), width=9)
    draw.line((cx, cy, cx+60, cy+240), fill=(212, 175, 55), width=4)
    draw.ellipse((cx-18, cy-18, cx+18, cy+18), fill=(212, 175, 55))
    img.save(path, "JPEG", quality=95)
    # Verify it can be decoded and re-opened as a JPEG.
    with Image.open(path) as check:
        check.verify()
    print(f"Generated and validated {path}")


def render_video(script):
    make_dial_image()
    subprocess.run(("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"), check=True)
    subprocess.run((
        "ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", "watch.jpg", "-i", "voice.mp3",
        "-vf", "scale=1150:2044,zoompan=z='min(zoom+0.0008,1.08)':d=360:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24",
        "-c:v", "libx264", "-preset", "ultrafast", "-t", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "reel.mp4"
    ), check=True)
    if not os.path.isfile("reel.mp4") or os.path.getsize("reel.mp4") < 10000:
        raise RuntimeError("FFmpeg did not produce a valid-sized reel.mp4")
    print("Video render complete")


def upload_catbox(video_path="reel.mp4"):
    with open(video_path, "rb") as file_obj:
        response = requests.post(
            "https://catbox.moe/user/api.php",
            data={"reqtype": "fileupload"},
            files={"fileToUpload": (os.path.basename(video_path), file_obj, "video/mp4")},
            timeout=120,
