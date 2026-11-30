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
        )
    response.raise_for_status()
    url = response.text.strip()
    if not url.startswith("https://"):
        raise RuntimeError(f"Catbox returned an unexpected response: {url[:300]}")
    print("Video hosted successfully")
    return url


def graph_post(path, data):
    response = requests.post(f"{GRAPH_BASE}/{path.lstrip('/')}", data=data, timeout=40)
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw_response": response.text[:1000]}
    if not response.ok or "error" in payload:
        raise RuntimeError(f"Meta API request failed (HTTP {response.status_code}): {payload}")
    return payload


def wait_for_container(container_id, max_wait=300):
    url = f"{GRAPH_BASE}/{container_id}"
    start = time.monotonic()
    while time.monotonic() - start < max_wait:
        response = requests.get(url, params={"fields": "status_code,status", "access_token": IG_TOKEN}, timeout=30)
        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError(f"Meta status check returned non-JSON: {response.text[:500]}")
        if not response.ok or "error" in payload:
            raise RuntimeError(f"Meta status check failed: {payload}")
        status = payload.get("status_code") or payload.get("status")
        print("Reel container status:", status)
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise RuntimeError(f"Meta reported container processing ERROR: {payload}")
        time.sleep(10)
    raise TimeoutError(f"Reel container did not finish processing within {max_wait} seconds")


def publish_reel(script, video_url):
    caption = f"{script}\n\n#watches #horology #mechanicalwatch #watchfacts"
    container = graph_post(f"{IG_USER_ID}/media", {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "access_token": IG_TOKEN,
    })
    container_id = container.get("id")
    if not container_id:
        raise RuntimeError(f"Meta container response missing id: {container}")
    print("Created media container:", container_id)
    wait_for_container(container_id)
    published = graph_post(f"{IG_USER_ID}/media_publish", {
        "creation_id": container_id,
        "access_token": IG_TOKEN,
    })
    print("Publish response:", published)


def main():
    require_secrets()
    script = get_script()
    print("Generated script:", script)
    render_video(script)
    video_url = upload_catbox()
    print("Public video URL obtained")
    publish_reel(script, video_url)
    print("Finished: Reel publishing flow completed.")


if __name__ == "__main__":
    main()
