import hashlib
import math
import os
import random
import subprocess
import sys
import time
import urllib.parse
import requests
from PIL import Image, ImageDraw, ImageFont

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"

FACTS = (
    "Inside a mechanical watch, the balance wheel oscillates back and forth, dividing time into tiny, repeatable intervals without a battery.",
    "A tourbillon places the escapement inside a rotating cage, originally designed to help offset gravity's influence on pocket-watch accuracy.",
    "A dive watch bezel usually rotates only counter-clockwise, so an accidental bump cannot make elapsed underwater time appear shorter.",
    "The mainspring stores energy as it is wound, then releases it gradually through the gear train to power a mechanical watch.",
    "Many mechanical watches use jewels as low-friction bearings at key points in the movement, reducing wear where metal parts meet.",
    "Grand Feu enamel dials are fired in a kiln at extreme heat, turning crushed glass powder into a finish that will not fade over time.",
)


def require_secrets():
    missing = [name for name, val in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not val]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def get_script():
    fact = random.choice(FACTS)
    print(f"Selected watch fact: {fact}", flush=True)
    return fact


def load_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def make_dial_image(path="watch.jpg", fact_text=""):
    width, height = 1080, 1920
    img = Image.new("RGB", (width, height), (9, 10, 13))
    draw = ImageDraw.Draw(img)

    cx, cy = width // 2, 760
    gold = (214, 175, 75)
    silver = (225, 228, 235)
    dim_gold = (95, 78, 36)

    # Top brand header
    draw.text((width // 2, 140), BRAND_NAME, fill=gold, font=load_font(36, True), anchor="mm")
    draw.text((width // 2, 190), f"HOROLOGY ARCHIVE  •  {HANDLE}", fill=(165, 160, 145), font=load_font(22, False), anchor="mm")

    # Watch case & dial
    draw.ellipse((cx - 390, cy - 390, cx + 390, cy + 390), outline=gold, width=8)
    draw.ellipse((cx - 355, cy - 355, cx + 355, cy + 355), fill=(18, 21, 27), outline=dim_gold, width=3)

    for i in range(60):
        angle = math.radians(i * 6 - 90)
        r_out = 335
        r_in = 298 if i % 5 == 0 else 318
        mw = 7 if i % 5 == 0 else 2
        col = gold if i % 5 == 0 else (120, 125, 135)
        draw.line(
            (cx + r_in * math.cos(angle), cy + r_in * math.sin(angle),
             cx + r_out * math.cos(angle), cy + r_out * math.sin(angle)),
            fill=col,
            width=mw,
        )

    # 10:10 watch hands
    draw.line((cx, cy, cx - 155, cy - 95), fill=silver, width=14)
    draw.line((cx, cy, cx + 215, cy - 130), fill=silver, width=9)
    draw.line((cx, cy, cx + 65, cy + 245), fill=gold, width=4)
    draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=gold)

    # Wrapped caption preview & branding footer
    words = fact_text.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if len(test) <= 34:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    y_cursor = 1320
    cap_font = load_font(38, True)
    for line in lines[:5]:
        draw.text((width // 2, y_cursor), line, fill=silver, font=cap_font, anchor="mm")
        y_cursor += 52

    draw.text((width // 2, 1740), BRAND_NAME, fill=gold, font=load_font(28, True), anchor="mm")

    img.save(path, "JPEG", quality=95)
    with Image.open(path) as check:
        check.verify()
    print(f"Generated and validated {path}", flush=True)


def render_video(script):
    make_dial_image("watch.jpg", script)
    print("Generating voiceover with Edge TTS...", flush=True)
    subprocess.run(
        ("edge-tts", "--voice", "en-US-ChristopherNeural", "--text", script, "--write-media", "voice.mp3"),
        check=True,
    )
    print("Rendering 1080x1920 MP4 with FFmpeg...", flush=True)
    subprocess.run(
        (
            "ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", "watch.jpg", "-i", "voice.mp3",
            "-vf", "scale=1150:2044,zoompan=z='min(zoom+0.0007,1.07)':d=360:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=24",
            "-c:v", "libx264", "-preset", "ultrafast", "-t", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-af", "apad", "-shortest", "reel.mp4",
        ),
        check=True,
    )
    if not os.path.isfile("reel.mp4") or os.path.getsize("reel.mp4") < 10000:
        raise RuntimeError("FFmpeg did not produce a valid reel.mp4")
    size_mb = os.path.getsize("reel.mp4") / (1024 * 1024)
    print(f"Video render complete ({size_mb:.2f} MB)", flush=True)


def publish_reel_direct(video_path, caption):
    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    graph_base = f"{graph_host}/{GRAPH_VERSION}"

    print("Creating Instagram Reels upload container...", flush=True)
    create_resp = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=45,
    )
    try:
        create_data = create_resp.json()
    except ValueError:
        raise RuntimeError(f"Meta container response non-JSON HTTP {create_resp.status_code}: {create_resp.text[:400]}")
    if create_resp.status_code >= 400 or "error" in create_data:
        raise RuntimeError(f"Meta container creation failed: {create_data}")

    creation_id = create_data.get("id")
    upload_uri = create_data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{creation_id}"
    if not creation_id:
        raise RuntimeError(f"No container ID returned: {create_data}")
    print(f"Created container ID: {creation_id}", flush=True)

    file_size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        video_bytes = f.read()

    print("Uploading MP4 directly to Meta servers...", flush=True)
    upload_resp = requests.post(
        upload_uri,
        headers={
            "Authorization": f"OAuth {IG_TOKEN}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
        data=video_bytes,
        timeout=240,
    )
    try:
        upload_data = upload_resp.json()
    except ValueError:
        upload_data = {"raw": upload_resp.text[:300]}
    if upload_resp.status_code >= 400 or "error" in upload_data:
        raise RuntimeError(f"Direct video upload failed (HTTP {upload_resp.status_code}): {upload_data}")
    print(f"Upload response: {upload_data}", flush=True)

    # Poll until Instagram finishes processing
    status_url = f"{graph_base}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(IG_TOKEN)}"
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(8)
        st_resp = requests.get(status_url, timeout=30)
        try:
            st_data = st_resp.json()
        except ValueError:
            raise RuntimeError(f"Meta status non-JSON HTTP {st_resp.status_code}: {st_resp.text[:400]}")
        if st_resp.status_code >= 400 or "error" in st_data:
            raise RuntimeError(f"Meta status error: {st_data}")
        code = st_data.get("status_code")
        print(f"Processing status: {code} — {st_data.get('status', '')}", flush=True)
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st_data}")
    else:
        raise TimeoutError("Timed out waiting 5 minutes for Instagram video processing.")

    print("Publishing Reel to Instagram...", flush=True)
    pub_resp = requests.post(
        f"{graph_base}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=45,
    )
    try:
        pub_data = pub_resp.json()
    except ValueError:
        raise RuntimeError(f"Meta publish non-JSON HTTP {pub_resp.status_code}: {pub_resp.text[:400]}")
    if pub_resp.status_code >= 400 or "error" in pub_data or not pub_data.get("id"):
        raise RuntimeError(f"Meta publish failed: {pub_data}")

    print(f"SUCCESS! Published Reel ID: {pub_data['id']} to {HANDLE}", flush=True)
    return pub_data


def main():
    require_secrets()
    script = get_script()
    render_video(script)
    caption = f"{script}\n\n{BRAND_NAME}\n#watches #horology #mechanicalwatch #watchmaking"
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
