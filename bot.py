import asyncio
import json
import math
import os
import random
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()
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
    "mechanical watch movement gears macro",
    "watch balance wheel escapement",
    "chronograph wristwatch dial close up",
    "luxury mechanical watch calibre",
    "pocket watch gears movement",
    "watchmaker workbench watch movement",
]

HEADERS = {"User-Agent": "ChronoArchiveBot/2.0 (contact@example.com)"}


def ask_ai(prompt: str) -> dict | None:
    if GEMINI_KEY:
        for m in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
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
    prompt = f"""Write a punchy 4-scene Instagram Reel script (~90 words total) about: "{topic}".
Make scene 1 hook immediately. Keep each scene 1-2 short spoken sentences.
For each scene, give:
- "tag": 2-3 word uppercase label (e.g. "THE HOOK", "THE FLAW", "THE SHIFT", "THE LEGACY")
- "callout": short 2-5 word visual headline/stat/fact shown on screen (e.g. "28,800 VPH", "1969 QUARTZ SHIFT", "CO-AXIAL ESCAPEMENT")
- "narration": spoken voiceover line
- "query": concrete watch or watch-movement photo search query

Return ONLY JSON:
{{
  "hook_title": "short 3-5 word reel title",
  "caption": "punchy IG caption + #horology #watches #watchmaking",
  "scenes": [
    {{"tag": "THE HOOK", "callout": "...", "narration": "...", "query": "chronograph wristwatch dial"}},
    {{"tag": "THE MECHANISM", "callout": "...", "narration": "...", "query": "watch balance wheel escapement"}},
    {{"tag": "THE TURNING POINT", "callout": "...", "narration": "...", "query": "mechanical watch movement gears"}},
    {{"tag": "THE PAYOFF", "callout": "...", "narration": "...", "query": "luxury mechanical watch calibre"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 2:
        return data
    return {
        "hook_title": topic[:36],
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"tag": "THE HOOK", "callout": "WHY IT MATTERS", "narration": f"Most people miss why {topic.lower()} still shapes watchmaking today.", "query": "chronograph wristwatch dial"},
            {"tag": "UNDER THE hood", "callout": "PRECISION TRADE-OFFS", "narration": "Under the caseback, tolerances and friction decide everything.", "query": "watch balance wheel escapement"},
            {"tag": "THE SHIFT", "callout": "HIGH STAKES", "narration": "One engineering choice separates a legend from a footnote.", "query": "mechanical watch movement gears"},
            {"tag": "THE LEGACY", "callout": "BUILT TO ENDURE", "narration": "Great watchmaking always proves itself when pushed to the limit.", "query": "luxury mechanical watch calibre"},
        ],
    }


def _font(size: int, bold: bool = True):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                pass
    return ImageFont.load_default()


def _fetch_pexels(query: str, out_raw: Path, used_urls: set[str]) -> bool:
    if not PEXELS_KEY:
        return False
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": PEXELS_KEY},
            params={"query": query, "per_page": 8, "orientation": "portrait"},
            timeout=15,
        )
        if not r.ok:
            return False
        photos = r.json().get("photos") or []
        random.shuffle(photos)
        for p in photos:
            src = p.get("src") or {}
            url = src.get("large2x") or src.get("original") or ""
            if not url or url in used_urls:
                continue
            img_resp = requests.get(url, timeout=20)
            if not img_resp.ok or len(img_resp.content) < 25_000:
                continue
            tmp = out_raw.with_suffix(".dl")
            tmp.write_bytes(img_resp.content)
            with Image.open(tmp) as im:
                im.convert("RGB").save(out_raw, format="JPEG", quality=94)
            tmp.unlink(missing_ok=True)
            used_urls.add(url)
            return True
    except Exception:
        pass
    return False


def _fetch_commons(query: str, out_raw: Path, used_urls: set[str]) -> bool:
    for q in [query, *WATCH_QUERIES]:
        try:
            r = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": f"filetype:bitmap {q}",
                    "gsrnamespace": 6,
                    "gsrlimit": 10,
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
                if not url or url in used_urls or w < 800 or h < 600:
                    continue
                if mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue
                img_resp = requests.get(url, headers=HEADERS, timeout=20)
                if not img_resp.ok or len(img_resp.content) < 35_000:
                    continue
                tmp = out_raw.with_suffix(".dl")
                tmp.write_bytes(img_resp.content)
                with Image.open(tmp) as im:
                    im.convert("RGB").save(out_raw, format="JPEG", quality=94)
                tmp.unlink(missing_ok=True)
                used_urls.add(url)
                return True
        except Exception:
            continue
    return False


def _fetch_watch_photo(query: str, out_raw: Path, used_urls: set[str]) -> bool:
    return _fetch_pexels(query, out_raw, used_urls) or _fetch_commons(query, out_raw, used_urls)


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 3) -> list[str]:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textbbox((0, 0), test, font=font)[2] <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines


def _build_fullbleed_plate(raw_photo: Path | None, scene_idx: int, total_scenes: int, hook_title: str, scene: dict, out_png: Path) -> None:
    """Create a rich, high-overscan 1080x1920 editorial plate for smooth pan/zoom in ffmpeg."""
    # Overscan slightly (1240x2200) so camera motion never exposes edges
    cw, ch = 1240, 2200
    base = Image.new("RGB", (cw, ch), (15, 17, 22))

    if raw_photo and raw_photo.exists():
        with Image.open(raw_photo) as im:
            photo = im.convert("RGB")
            # Cover-fill canvas (no black bars!)
            scale = max(cw / photo.width, ch / photo.height)
            nw, nh = max(1, int(photo.width * scale)), max(1, int(photo.height * scale))
            resized = photo.resize((nw, nh), Image.Resampling.LANCZOS)
            px = (cw - nw) // 2
            py = (ch - nh) // 2
            base.paste(resized, (px, py))
    else:
        # Moody horological gradient fallback
        grad = Image.new("RGB", (cw, ch), (16, 18, 24))
        gdraw = ImageDraw.Draw(grad)
        for y in range(0, ch, 4):
            t = y / ch
            r = int(18 + 24 * math.sin(t * math.pi))
            g = int(20 + 18 * t)
            b = int(28 + 22 * (1 - t))
            gdraw.rectangle((0, y, cw, y + 4), fill=(r, g, b))
        base = grad

    # Top & bottom dark gradient scrims for crisp readability over any photo
    overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(0, 520, 4):
        alpha = int(195 * (1 - y / 520) ** 1.4)
        odraw.rectangle((0, y, cw, y + 4), fill=(8, 10, 14, alpha))
    for y in range(ch - 760, ch, 4):
        prog = (y - (ch - 760)) / 760
        alpha = int(225 * (prog ** 1.2))
        odraw.rectangle((0, y, cw, y + 4), fill=(8, 10, 14, alpha))

    composed = Image.alpha_composite(base.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(composed)

    gold = (214, 172, 86, 255)
    white = (248, 246, 240, 255)
    muted = (205, 208, 216, 255)

    # Top editorial header bar
    tag = (scene.get("tag") or f"PART {scene_idx + 1}").upper()
    callout = (scene.get("callout") or "").upper()
    f_tag = _font(28, bold=True)
    f_hook = _font(32, bold=True)
    f_callout = _font(54, bold=True)

    pad_x = 120
    top_y = 190
    draw.rounded_rectangle((pad_x, top_y, pad_x + 250, top_y + 48), radius=10, fill=(214, 172, 86, 45), outline=gold, width=2)
    t_bb = draw.textbbox((0, 0), tag, font=f_tag)
    draw.text((pad_x + 125 - (t_bb[2] - t_bb[0]) // 2, top_y + 8), tag, fill=gold, font=f_tag)

    hook_lines = _wrap_lines(draw, hook_title.upper(), f_hook, cw - pad_x * 2 - 270, max_lines=1)
    if hook_lines:
        h_bb = draw.textbbox((0, 0), hook_lines[0], font=f_hook)
        draw.text((cw - pad_x - (h_bb[2] - h_bb[0]), top_y + 6), hook_lines[0], fill=muted, font=f_hook)

    # Bold visual callout above caption zone
    if callout:
        c_lines = _wrap_lines(draw, callout, f_callout, cw - pad_x * 2, max_lines=2)
        cy = ch - 690
        for ln in c_lines:
            bb = draw.textbbox((0, 0), ln, font=f_callout)
            x = (cw - (bb[2] - bb[0])) // 2
            draw.text((x + 2, cy + 3), ln, fill=(0, 0, 0, 210), font=f_callout)
            draw.text((x, cy), ln, fill=gold, font=f_callout)
            cy += 64

    # Scene progress ticks near bottom
    bar_w = cw - pad_x * 2
    seg_gap = 14
    seg_w = (bar_w - seg_gap * (total_scenes - 1)) // total_scenes
    bar_y = ch - 210
    for idx in range(total_scenes):
        x0 = pad_x + idx * (seg_w + seg_gap)
        fill = gold if idx <= scene_idx else (255, 255, 255, 55)
        draw.rounded_rectangle((x0, bar_y, x0 + seg_w, bar_y + 8), radius=4, fill=fill)

    composed.convert("RGB").save(out_png, quality=94)


def _render_caption_png(text: str, out_png: Path) -> None:
    """Transparent 1080x420 caption overlay for crisp burned-in subtitles."""
    img = Image.new("RGBA", (W, 420), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _font(44, bold=True)
    lines = _wrap_lines(draw, text, font, W - 120, max_lines=3)
    line_h = 56
    start_y = max(20, (420 - len(lines) * line_h) // 2)
    for i, ln in enumerate(lines):
        bb = draw.textbbox((0, 0), ln, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        x = (W - tw) // 2
        y = start_y + i * line_h
        # Pill backing for high contrast
        draw.rounded_rectangle((x - 20, y - 6, x + tw + 20, y + th + 12), radius=14, fill=(10, 12, 16, 175))
        draw.text((x, y), ln, fill=(255, 255, 255, 255), font=font)
    img.save(out_png)


def make_scene_clip(
    scene: dict,
    scene_idx: int,
    total_scenes: int,
    hook_title: str,
    dur: float,
    out_mp4: Path,
    used_urls: set[str],
    work_dir: Path,
) -> None:
    raw = work_dir / f"raw_{scene_idx}.jpg"
    plate = work_dir / f"plate_{scene_idx}.png"
    got_photo = _fetch_watch_photo(scene.get("query", "mechanical watch movement gears"), raw, used_urls)
    _build_fullbleed_plate(raw if got_photo else None, scene_idx, total_scenes, hook_title, scene, plate)

    # Smooth pan & subtle zoom on the 1240x2200 overscanned plate, cropped to 1080x1920
    # Crop window is 1080x1920 inside 1240x2200 -> max dx = 160, max dy = 280
    pan_x = 120 if scene_idx % 2 == 0 else -120
    pan_y = -180 if scene_idx % 2 == 0 else 180
    cx0 = (1240 - W) // 2 - pan_x // 2
    cy0 = (2200 - H) // 2 - pan_y // 2

    # Split narration into short caption chunks timed across dur
    words = scene["narration"].split()
    chunk_size = max(5, min(9, len(words) // 2 or len(words)))
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [scene["narration"]]
    chunk_dur = dur / len(chunks)

    # Build filtergraph with smooth motion + timed caption overlays
    crop_expr = (
        f"crop={W}:{H}:"
        f"'{cx0}+({pan_x})*(t/{max(0.1, dur):.3f})':"
        f"'{cy0}+({pan_y})*(t/{max(0.1, dur):.3f})',"
        f"fps={FPS},format=yuv420p"
    )
    inputs = ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(plate)]
    filter_parts = [f"[0:v]{crop_expr}[v0]"]
    cur_label = "v0"

    for c_idx, ch_text in enumerate(chunks):
        c_png = work_dir / f"cap_{scene_idx}_{c_idx}.png"
        _render_caption_png(ch_text, c_png)
        t_start = c_idx * chunk_dur
        t_end = (c_idx + 1) * chunk_dur
        in_idx = c_idx + 1
        inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(c_png)])
        nxt_label = f"v{in_idx}"
        filter_parts.append(
            f"[{cur_label}][{in_idx}:v]overlay=0:1290:enable='between(t,{t_start:.3f},{t_end:.3f})'[{nxt_label}]"
        )
        cur_label = nxt_label

    filter_complex = ";".join(filter_parts)
    subprocess.run(
        [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", f"[{cur_label}]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        check=True,
        timeout=180,
    )


async def tts_save(text: str, mp3: Path) -> None:
    await edge_tts.Communicate(text, VOICE, rate="+4%", pitch="+0Hz").save(str(mp3))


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
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    ).json()
    cid, uri = c["id"], c["uri"]
    with open(mp4, "rb") as f:
        requests.post(
            uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(mp4.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=240,
        ).raise_for_status()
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
    hook_title = plan.get("hook_title") or topic
    used_urls: set[str] = set()

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v_clips, a_clips = [], []
        for i, sc in enumerate(scenes):
            mp3 = d / f"a{i}.mp3"
            asyncio.run(tts_save(sc["narration"], mp3))
            sec = dur_of(mp3)
            vclip = d / f"v{i}.mp4"
            make_scene_clip(sc, i, len(scenes), hook_title, sec, vclip, used_urls, d)
            v_clips.append(vclip)
            a_clips.append(mp3)

        # Re-encode concatenation cleanly so timestamps & codecs are uniform
        v_list = d / "v.txt"
        a_list = d / "a.txt"
        v_list.write_text("\n".join(f"file '{p.resolve()}'" for p in v_clips))
        a_list.write_text("\n".join(f"file '{p.resolve()}'" for p in a_clips))

        joined_v = d / "jv.mp4"
        joined_a = d / "ja.m4a"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(joined_v)],
            check=True,
            timeout=180,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-c:a", "aac", "-b:a", "192k", str(joined_a)],
            check=True,
            timeout=120,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(joined_v), "-i", str(joined_a), "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart", str(OUT_MP4)],
            check=True,
            timeout=120,
        )

    if not DRY_RUN:
        post_ig(OUT_MP4, plan.get("caption", topic))
        print("POSTED:", topic)


if __name__ == "__main__":
    main()
