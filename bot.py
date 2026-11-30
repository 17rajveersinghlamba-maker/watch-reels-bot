import asyncio, json, os, random, subprocess, tempfile, time
from pathlib import Path
import edge_tts, requests
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
VOICE = os.getenv("VOICE_NAME", "en-US-AndrewNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
OUT_MP4 = Path(os.getenv("OUTPUT_PATH", "output_reel.mp4"))

TOPICS = [
    "Why Rolex almost lost the Daytona name",
    "The 1969 Quartz crisis that broke Swiss watchmaking",
    "How George Daniels fixed mechanical watch friction",
    "Why Omega went to the moon and Bulova almost beat them",
    "The wildest watch auction records ever sold",
    "How a tourbillon actually fights gravity",
    "Why G-Shock started with a watch thrown out a window",
    "The secret battle behind the first automatic chronograph",
]

WATCH_QUERIES = [
    "mechanical watch movement gears",
    "watch balance wheel escapement",
    "chronograph wristwatch dial",
    "luxury wristwatch movement",
    "pocket watch movement gears",
    "watchmaker watch movement",
]

HEADERS = {"User-Agent": "ChronoArchiveBot/1.0 (contact@example.com)"}


def ask_ai(prompt: str) -> dict | None:
    if GEMINI_KEY:
        for m in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}},
                    timeout=30,
                )
                if r.ok:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(txt[txt.find("{") : txt.rfind("}") + 1])
            except Exception:
                pass
    if GH_TOKEN:
        for m in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={"Authorization": f"Bearer {GH_TOKEN}", "Content-Type": "application/json"},
                    json={"model": m, "messages": [{"role": "user", "content": prompt}]},
                    timeout=30,
                )
                if r.ok:
                    txt = r.json()["choices"][0]["message"]["content"]
                    return json.loads(txt[txt.find("{") : txt.rfind("}") + 1])
            except Exception:
                pass
    return None


def get_script_and_plan(topic: str) -> dict:
    prompt = f"""Write a badass, punchy 4-scene Instagram Reel script (~95 words total) about: "{topic}".
Make the hook hit immediately, keep the pacing tight and human, and give each scene a concrete watch or watch-movement photo search query (like "watch movement gears", "balance wheel escapement", "chronograph wristwatch dial", "mechanical watch calibre").
Return ONLY JSON:
{{
  "caption": "short IG caption + #horology #watches",
  "scenes": [
    {{"narration": "...", "query": "watch movement gears"}},
    {{"narration": "...", "query": "balance wheel escapement"}},
    {{"narration": "...", "query": "chronograph wristwatch dial"}},
    {{"narration": "...", "query": "mechanical watch movement"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
        return data
    return {
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"narration": f"Most people miss why {topic.lower()} still matters today.", "query": "chronograph wristwatch dial"},
            {"narration": "Under the caseback, precision and trade-offs drive every single beat.", "query": "watch movement gears"},
            {"narration": "Small mechanical choices decide whether a watch becomes a legend or a footnote.", "query": "balance wheel escapement"},
            {"narration": "Real watchmaking always shows its teeth when put to the test.", "query": "mechanical watch movement"},
        ],
    }


def _big_font(size: int):
    for fp in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ):
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                pass
    return ImageFont.load_default()


def _fetch_watch_photo(query: str, out_raw: Path, used_urls: set[str]) -> bool:
    for q in [query, *WATCH_QUERIES]:
        try:
            r = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": f"filetype:bitmap {q}",
                    "gsrnamespace": 6,
                    "gsrlimit": 8,
                    "prop": "imageinfo",
                    "iiprop": "url|size|mime",
                    "format": "json",
                },
                headers=HEADERS,
                timeout=15,
            )
            pages = list((r.json().get("query") or {}).get("pages", {}).values())
            random.shuffle(pages)
            for p in pages:
                infos = p.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                url = info.get("url") or ""
                mime = (info.get("mime") or "").lower()
                w, h = int(info.get("width") or 0), int(info.get("height") or 0)
                if not url or url in used_urls or w < 500 or h < 400:
                    continue
                if mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue
                img_resp = requests.get(url, headers=HEADERS, timeout=20)
                if not img_resp.ok or len(img_resp.content) < 15_000:
                    continue
                tmp = out_raw.with_suffix(".dl")
                tmp.write_bytes(img_resp.content)
                with Image.open(tmp) as im:
                    im.convert("RGB").save(out_raw, format="JPEG", quality=92)
                tmp.unlink(missing_ok=True)
                used_urls.add(url)
                return True
        except Exception:
            continue
    return False


def _make_centered_watch_frame(raw_photo: Path | None, fallback_title: str, out_png: Path) -> None:
    canvas = Image.new("RGB", (W, H), (14, 15, 18))
    draw = ImageDraw.Draw(canvas)

    # Subtle framing frame in the middle of the vertical canvas
    box_left, box_top = 80, 470
    box_right, box_bottom = W - 80, 1450
    box_w, box_h = box_right - box_left, box_bottom - box_top

    draw.rectangle(
        (box_left - 3, box_top - 3, box_right + 3, box_bottom + 3),
        fill=(24, 26, 32),
        outline=(198, 162, 82),
        width=3,
    )

    if raw_photo and raw_photo.exists():
        with Image.open(raw_photo) as im:
            photo = im.convert("RGB")
            scale = min(box_w / photo.width, box_h / photo.height)
            nw, nh = max(1, int(photo.width * scale)), max(1, int(photo.height * scale))
            resized = photo.resize((nw, nh), Image.Resampling.LANCZOS)
            px = box_left + (box_w - nw) // 2
            py = box_top + (box_h - nh) // 2
            canvas.paste(resized, (px, py))
    else:
        font = _big_font(44)
        words = fallback_title.split()
        lines, cur = [], ""
        for w in words:
            test = f"{cur} {w}".strip()
            if draw.textbbox((0, 0), test, font=font)[2] <= box_w - 60:
                cur = test
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        y = box_top + 120
        for ln in lines[:5]:
            bb = draw.textbbox((0, 0), ln, font=font)
            draw.text((box_left + (box_w - (bb[2] - bb[0])) // 2, y), ln, fill=(242, 237, 226), font=font)
            y += 62

    canvas.save(out_png, quality=94)


def make_watch_clip(query: str, out_mp4: Path, dur: float, fallback_title: str, used_urls: set[str], idx: int) -> None:
    raw = out_mp4.with_name(f"raw_{idx}.jpg")
    framed = out_mp4.with_name(f"framed_{idx}.png")
    got_photo = _fetch_watch_photo(query, raw, used_urls)
    _make_centered_watch_frame(raw if got_photo else None, fallback_title, framed)

    frames = max(30, int(round(dur * FPS)))
    denom = max(1, frames - 1)
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(framed),
            "-t", f"{dur:.2f}",
            "-vf",
            f"zoompan=z='1.0+0.05*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-an", str(out_mp4),
        ],
        check=True, timeout=120,
    )


async def tts_save(text: str, mp3: Path) -> None:
    await edge_tts.Communicate(text, VOICE, rate="+0%", pitch="+0Hz").save(str(mp3))


def dur_of(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        timeout=20,
    )
    return max(1.0, float(out.decode().strip()))


def post_ig(mp4: Path, caption: str) -> None:
    base = f"{'https://graph.instagram.com' if IG_TOKEN.startswith('IG') else 'https://graph.facebook.com'}/v24.0"
    c = requests.post(
        f"{base}/{IG_USER_ID}/media",
        data={"media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true", "access_token": IG_TOKEN},
        timeout=60,
    ).json()
    cid, uri = c["id"], c["uri"]
    with open(mp4, "rb") as f:
        requests.post(uri, headers={"Authorization": f"OAuth {IG_TOKEN}", "offset": "0", "file_size": str(mp4.stat().st_size), "Content-Type": "application/octet-stream"}, data=f, timeout=240).raise_for_status()
    for _ in range(30):
        st = requests.get(f"{base}/{cid}", params={"fields": "status_code", "access_token": IG_TOKEN}, timeout=30).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG error: {st}")
        time.sleep(8)
    requests.post(f"{base}/{IG_USER_ID}/media_publish", data={"creation_id": cid, "access_token": IG_TOKEN}, timeout=90).raise_for_status()


def main() -> None:
    topic = os.getenv("TOPIC", "").strip() or random.choice(TOPICS)
    plan = get_script_and_plan(topic)
    scenes = plan["scenes"][:4]
    used_urls: set[str] = set()

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v_list, a_list = d / "v.txt", d / "a.txt"
        v_lines, a_lines = [], []
        for i, sc in enumerate(scenes):
            mp3 = d / f"a{i}.mp3"
            asyncio.run(tts_save(sc["narration"], mp3))
            sec = dur_of(mp3)
            vclip = d / f"v{i}.mp4"
            make_watch_clip(sc.get("query", "mechanical watch movement gears"), vclip, sec, topic, used_urls, i)
            v_lines.append(f"file '{vclip.resolve()}'")
            a_lines.append(f"file '{mp3.resolve()}'")
        v_list.write_text("\n".join(v_lines))
        a_list.write_text("\n".join(a_lines))
        joined_v, joined_a = d / "jv.mp4", d / "ja.mp3"
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(joined_v)], check=True, timeout=90)
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-c", "copy", str(joined_a)], check=True, timeout=90)
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(joined_v), "-i", str(joined_a),
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(OUT_MP4)],
            check=True, timeout=120,
        )

    if not DRY_RUN:
        post_ig(OUT_MP4, plan.get("caption", topic))
        print("POSTED:", topic)


if __name__ == "__main__":
    main()
