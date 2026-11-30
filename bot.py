import asyncio, json, os, random, subprocess, tempfile, time
from pathlib import Path
import edge_tts, requests
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()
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
Make the hook hit immediately, keep the pacing tight and human, and give each scene a simple 2-3 word watch/horology Pexels video search query (like "watch gears", "luxury watch", "clockwork", "wristwatch").
Return ONLY JSON:
{{
  "caption": "short IG caption + #horology #watches",
  "scenes": [
    {{"narration": "...", "query": "watch gears"}},
    {{"narration": "...", "query": "luxury watch"}},
    {{"narration": "...", "query": "clockwork"}},
    {{"narration": "...", "query": "wristwatch"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
        return data
    return {
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"narration": f"Most people miss why {topic.lower()} still matters today.", "query": "luxury watch"},
            {"narration": "Under the caseback, precision and trade-offs drive every single beat.", "query": "watch gears"},
            {"narration": "Small mechanical choices decide whether a watch becomes a legend or a footnote.", "query": "clockwork"},
            {"narration": "Real watchmaking always shows its teeth when put to the test.", "query": "wristwatch"},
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


def _render_card(title: str, out_png: Path) -> None:
    img = Image.new("RGB", (W, H), (15, 17, 22))
    draw = ImageDraw.Draw(img)
    draw.rectangle((120, 760, W - 120, 1160), fill=(24, 27, 34), outline=(200, 162, 82), width=3)
    font = _big_font(52)
    words = title.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textbbox((0, 0), test, font=font)[2] <= W - 300:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    y = 830
    for ln in lines[:4]:
        box = draw.textbbox((0, 0), ln, font=font)
        draw.text(((W - (box[2] - box[0])) // 2, y), ln, fill=(245, 240, 230), font=font)
        y += 70
    img.save(out_png)


def fetch_clip(query: str, out_mp4: Path, dur: float, fallback_title: str) -> None:
    if PEXELS_KEY:
        queries = [query, "watch gears", "luxury watch", "clockwork"]
        seen_q = set()
        for q in queries:
            q_clean = q.strip().lower()
            if not q_clean or q_clean in seen_q:
                continue
            seen_q.add(q_clean)
            try:
                r = requests.get(
                    "https://api.pexels.com/videos/search",
                    params={"query": q, "per_page": 8},
                    headers={"Authorization": PEXELS_KEY},
                    timeout=15,
                )
                for v in r.json().get("videos", []):
                    files = [f for f in v.get("video_files", []) if f.get("link")]
                    files.sort(key=lambda x: abs((x.get("width") or 1080) - 1080))
                    for vf in files[:2]:
                        try:
                            raw = out_mp4.with_suffix(".raw.mp4")
                            raw.write_bytes(requests.get(vf["link"], timeout=25).content)
                            subprocess.run(
                                ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(raw), "-t", f"{dur:.2f}",
                                 "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p",
                                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-an", str(out_mp4)],
                                check=True, timeout=90,
                            )
                            return
                        except Exception:
                            continue
            except Exception:
                continue

    png = out_mp4.with_suffix(".png")
    _render_card(fallback_title, png)
    subprocess.run(
        ["ffmpeg", "-y", "-loop", "1", "-i", str(png), "-t", f"{dur:.2f}",
         "-vf", f"scale={W}:{H},fps={FPS},format=yuv420p",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-an", str(out_mp4)],
        check=True, timeout=90,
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

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v_list, a_list = d / "v.txt", d / "a.txt"
        v_lines, a_lines = [], []
        for i, sc in enumerate(scenes):
            mp3 = d / f"a{i}.mp3"
            asyncio.run(tts_save(sc["narration"], mp3))
            sec = dur_of(mp3)
            vclip = d / f"v{i}.mp4"
            fetch_clip(sc.get("query", "luxury watch"), vclip, sec, topic)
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
