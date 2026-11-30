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
Make the hook hit immediately, keep the pacing tight and human, and give each scene a concrete watch/horology visual search query (no gramophones, horns, cars, or random junk).
Return ONLY JSON:
{{
  "caption": "short IG caption + #horology #watches",
  "scenes": [
    {{"narration": "...", "query": "mechanical watch gears macro"}},
    {{"narration": "...", "query": "watchmaker bench movement"}},
    {{"narration": "...", "query": "luxury wristwatch dial close up"}},
    {{"narration": "...", "query": "chronograph watch bezel"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
        return data
    return {
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"narration": f"Most people miss why {topic.lower()} still matters today.", "query": "luxury wristwatch dial close up"},
            {"narration": "Under the caseback, precision and trade-offs drive every single beat.", "query": "mechanical watch gears macro"},
            {"narration": "Small mechanical choices decide whether a watch becomes a legend or a footnote.", "query": "watchmaker bench movement"},
            {"narration": "Real watchmaking always shows its teeth when put to the test.", "query": "chronograph watch bezel"},
        ],
    }


def fetch_clip(query: str, out_mp4: Path, dur: float, fallback_title: str) -> None:
    if PEXELS_KEY:
        try:
            r = requests.get(
                "https://api.pexels.com/videos/search",
                params={"query": query, "per_page": 6},
                headers={"Authorization": PEXELS_KEY},
                timeout=15,
            )
            for v in r.json().get("videos", []):
                files = [f for f in v.get("video_files", []) if f.get("link")]
                files.sort(key=lambda x: abs((x.get("width") or 1080) - 1080))
                if files:
                    raw = out_mp4.with_suffix(".raw.mp4")
                    raw.write_bytes(requests.get(files[0]["link"], timeout=25).content)
                    subprocess.run(
                        ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(raw), "-t", f"{dur:.2f}",
                         "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p",
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-an", str(out_mp4)],
                        check=True, timeout=90,
                    )
                    return
        except Exception:
            pass

    img = Image.new("RGB", (W, H), (14, 15, 18))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    draw.text((120, H // 2), fallback_title[:60], fill=(240, 235, 225), font=font)
    png = out_mp4.with_suffix(".png")
    img.save(png)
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
            fetch_clip(sc.get("query", "luxury wristwatch dial"), vclip, sec, topic)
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
