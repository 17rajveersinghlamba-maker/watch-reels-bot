import os
import random
import subprocess
import time
import math
import requests
from PIL import Image, ImageDraw

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v26.0").strip()
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"

FACTS = (
    "Inside a mechanical watch, the balance wheel oscillates back and forth, dividing time into tiny, repeatable intervals without a battery.",
    "A tourbillon places the escapement inside a rotating cage, originally designed to help offset gravity's influence on pocket-watch accuracy.",
    "A dive watch bezel usually rotates only counter-clockwise, so an accidental bump cannot make elapsed underwater time appear shorter.",
    "The mainspring stores energy as it is wound, then releases it gradually through the gear train to power a mechanical watch.",
    "Many mechanical watches use jewels as low-friction bearings at key points in the movement, reducing wear where metal parts meet.",
)


def require_secrets():
    missing = [name for name, value in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not value]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def get_script():
    # Gemini endpoint/model was returning 404 in the latest Actions run.
    # Use reliable built-in facts until the Gemini model/key is re-verified.
    fact = random.choice(FACTS)
    print("Using built-in watch fact (Gemini disabled while its endpoint is returning 404).")
    return fact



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
        draw.line(
            (cx + r_in * math.cos(angle), cy + r_in * math.sin(angle),
             cx + r_out * math.cos(angle), cy + r_out * math.sin(angle)),
            fill=color,
            width=marker_width,
        )
    # 10:10 showcase hand position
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
    subprocess.run(
        ("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"),
        check=True,
    )
    subprocess.run(
        (
            "ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", "watch.jpg", "-i", "voice.mp3",
            "-vf", "scale=1150:2044,zoompan=z='min(zoom+0.0008,1.08)':d=360:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24",
            "-c:v", "libx264", "-preset", "ultrafast", "-t", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-af", "apad", "-shortest", "reel.mp4",
        ),
        check=True,
    )
    if not os.path.isfile("reel.mp4") or os.path.getsize("reel.mp4") < 10000:
        raise RuntimeError("FFmpeg did not produce a valid reel.mp4")
    print("Video render complete")


def upload_video(video_path="reel.mp4"):
    # Try Catbox first. If it rejects the request, fall back to transfer.sh.
    with open(video_path, "rb") as f:
        try:
            response = requests.post(
                "https://catbox.moe/user/api.php",
                data={"reqtype": "fileupload"},
                files={"fileToUpload": (os.path.basename(video_path), f, "video/mp4")},
                timeout=120,
            )
            response.raise_for_status()
            url = response.text.strip()
            if url.startswith("https://"):
                print("Catbox upload succeeded")
                return url
            raise RuntimeError(f"Catbox returned unexpected response: {url[:200]}")
        except Exception as exc:
            print(f"Catbox upload failed; trying transfer.sh fallback: {exc}")
    with open(video_path, "rb") as f:
        response = requests.put(
            "https://transfer.sh/reel-watch-bot.mp4",
            data=f,
            headers={"Max-Days": "7"},
            timeout=180,
        )
    response.raise_for_status()
    url = response.text.strip()
    if not url.startswith("https://"):
        raise RuntimeError(f"transfer.sh returned unexpected response: {url[:200]}")
    print("Fallback upload succeeded")
    return url


def graph_post(path, payload):
    response = requests.post(f"{GRAPH_BASE}/{path.lstrip('/')}", data=payload, timeout=45)
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError(f"Meta returned non-JSON HTTP {response.status_code}: {response.text[:500]}")
    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Meta API error: {data}")
    return data



def publish_reel(video_url, caption):
    container = graph_post(
        f"{IG_USER_ID}/media",
        {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
    )
    creation_id = container.get("id")
    if not creation_id:
        raise RuntimeError(f"Meta did not return a container ID: {container}")
    print(f"Created Reel container: {creation_id}")

    # Poll until Meta finishes ingesting the video; stop on errors or timeout.
    deadline = time.time() + 300
    while time.time() < deadline:
        status_response = requests.get(
            f"{GRAPH_BASE}/{creation_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        )
        try:
            status_data = status_response.json()
        except ValueError:
            raise RuntimeError(f"Meta status response was not JSON: {status_response.text[:500]}")
        if status_response.status_code >= 400 or "error" in status_data:
            raise RuntimeError(f"Meta container status error: {status_data}")
        code = status_data.get("status_code")
        print(f"Container status: {code} — {status_data.get('status', '')}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Reel processing failed: {status_data}")
        time.sleep(10)
    else:
        raise TimeoutError("Meta Reel container did not finish processing within 5 minutes")

    published = graph_post(
        f"{IG_USER_ID}/media_publish",
        {"creation_id": creation_id, "access_token": IG_TOKEN},
    )
    print(f"Published Reel: {published}")
    return published



def main():
    require_secrets()
    script = get_script()
    print("Spoken fact:", script)
    render_video(script)
    video_url = upload_video()
    print("Public video URL:", video_url)
    caption = f"{script}\n\n#watches #horology #mechanicalwatch #watchmaking"
    publish_reel(video_url, caption)



if __name__ == "__main__":
    main()
