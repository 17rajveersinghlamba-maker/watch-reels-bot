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
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v26.0").strip()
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
        candidates = resp.json().get("candidates") or []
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
    width, height = 1080, 1920
    img = Image.new("RGB", (width, height), (14, 17, 22))
    draw = ImageDraw.Draw(img)
    cx, cy = width // 2, height // 2 - 80
    draw.ellipse((cx - 380, cy - 380, cx + 380, cy + 380), outline=(212, 175, 55), width=10)
    draw.ellipse((cx - 345, cy - 345, cx + 345, cy + 345), fill=(22, 27, 34), outline=(180, 185, 195), width=4)
    for i in range(60):
        angle = math.radians(i * 6 - 90)
        r_out = 330
        r_in = 295 if i % 5 == 0 else 315
        marker_width = 7 if i % 5 == 0 else 2
        color = (212, 175, 55) if i % 5 == 0 else (140, 145, 155)
        draw.line((cx + r_in * math.cos(angle), cy + r_in * math.sin(angle), cx + r_out * math.cos(angle), cy + r_out * math.sin(angle)), fill=color, width=marker_width)
    # Classic 10:10 showcase position
    draw.line((cx, cy, cx - 150, cy - 95), fill=(240, 240, 240), width=14)
    draw.line((cx, cy, cx + 210, cy - 130), fill=(240, 240, 240), width=9)
    draw.line((cx, cy, cx + 60, cy + 240), fill=(212, 175, 55), width=4)
    draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=(212, 175, 55))
    img.save(path, "JPEG", quality=95)
    with Image.open(path) as check:
        check.verify()
    print(f"Generated and validated {path}")


def render_video(script):
    make_dial_image()
    subprocess.run(("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"), check=True)
    subprocess.run((
        "ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", "watch.jpg", "-i", "voice.mp3",
        "-vf", "scale=1150:2044,zoompan=z='min(zoom+0.0008,1.08)':d=360:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24",
        "-c:v", "libx264", "-preset", "ultrafast", "-t", "15", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-af", "apad", "-shortest", "reel.mp4"
    ), check=True)
    if not os.path.isfile("reel.mp4") or os.path.getsize("reel.mp4") < 10000:
        raise RuntimeError("FFmpeg did not produce a valid reel.mp4")
    print("Video render complete")


def upload_catbox(video_path="reel.mp4"):
    with open(video_path, "rb") as file_obj:
        response = requests.post(
            "https://catbox.moe/user/api.php",
            data={"reqtype": "fileupload"},
            files={"fileToUpload": (os.path.basename(video_path), file_obj, "video/mp4")},
            timeout=120,
        )
    response.raise_for_status()
    video_url = response.text.strip()
    if not video_url.startswith("https://"):
        raise RuntimeError(f"Catbox upload did not return a URL: {video_url[:300]}")
    print("Catbox video URL:", video_url)
    return video_url


def graph_post(path, data):
    resp = requests.post(f"{GRAPH_BASE}/{path.lstrip('/')}", data=data, timeout=60)
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw_response": resp.text}
    if not resp.ok or "error" in payload:
        raise RuntimeError(f"Meta API error HTTP {resp.status_code}: {payload}")
    return payload



def publish_reel(video_url, script):
    caption = f"{script}\n\n#watches #horology #mechanicalwatch"
    container = graph_post(f"{IG_USER_ID}/media", {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "access_token": IG_TOKEN,
    })
    creation_id = container.get("id")
    if not creation_id:
        raise RuntimeError(f"Meta did not return a container ID: {container}")
    print("Reel container created:", creation_id)

    status_url = f"{GRAPH_BASE}/{creation_id}"
    deadline = time.time() + 300
    while time.time() < deadline:
        status_resp = requests.get(status_url, params={"fields": "status_code,status", "access_token": IG_TOKEN}, timeout=30)
        try:
            status = status_resp.json()
        except ValueError:
            raise RuntimeError(f"Invalid container status response: {status_resp.text[:300]}")
        if not status_resp.ok or "error" in status:
            raise RuntimeError(f"Meta status error: {status}")
        code = status.get("status_code")
        print("Container processing status:", code, status.get("status"))
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram video processing failed: {status}")
        time.sleep(10)
    else:
        raise TimeoutError("Instagram container did not finish processing within 5 minutes")

    published = graph_post(f"{IG_USER_ID}/media_publish", {"creation_id": creation_id, "access_token": IG_TOKEN})
    print("Publish response:", published)
    return published



def main():
    require_secrets()
    script = get_script()
    print("Spoken fact:", script)
    render_video(script)
    video_url = upload_catbox()
    publish_reel(video_url, script)
    print("Done — Instagram Reel publishing request completed.")


if __name__ == "__main__":
    main()
