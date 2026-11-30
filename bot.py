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
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
VOICE = os.getenv("VOICE_NAME", "en-US-AndrewNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
ENABLE_SFX = os.getenv("ENABLE_SFX", "true").lower() in ("1", "true", "yes")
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
    "watchmaker watch movement",
]

HEADERS = {"User-Agent": "ChronoArchiveBot/3.1 (contact@example.com)"}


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
- "tag": 2-3 word uppercase label (e.g. "THE HOOK", "THE FLAW", "THE SHIFT", "THE PAYOFF")
- "callout": short 2-5 word visual headline or number (e.g. "28,800 VPH", "1969 QUARTZ SHIFT", "CO-AXIAL ESCAPEMENT")
- "compare_left": optional short 2-3 word left comparison label (or "")
- "compare_right": optional short 2-3 word right comparison label (or "")
- "narration": spoken voiceover line
- "query": concrete watch or watch-movement search query

Return ONLY JSON:
{{
  "hook_title": "short 3-5 word reel title",
  "caption": "punchy IG caption + #horology #watches #watchmaking",
  "scenes": [
    {{"tag": "THE HOOK", "callout": "...", "compare_left": "", "compare_right": "", "narration": "...", "query": "chronograph wristwatch dial"}},
    {{"tag": "THE MECHANISM", "callout": "...", "compare_left": "SLIDING FRICTION", "compare_right": "CO-AXIAL IMPULSE", "narration": "...", "query": "watch balance wheel escapement"}},
    {{"tag": "THE SHIFT", "callout": "...", "compare_left": "", "compare_right": "", "narration": "...", "query": "mechanical watch movement gears"}},
    {{"tag": "THE LEGACY", "callout": "...", "compare_left": "", "compare_right": "", "narration": "...", "query": "luxury mechanical watch calibre"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 2:
        return data
    return {
        "hook_title": topic[:36],
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"tag": "THE HOOK", "callout": "WHY IT MATTERS", "compare_left": "", "compare_right": "", "narration": f"Most people miss why {topic.lower()} still shapes watchmaking today.", "query": "chronograph wristwatch dial"},
            {"tag": "UNDER THE HOOD", "callout": "PRECISION TRADE-OFFS", "compare_left": "HIGH FRICTION", "compare_right": "LOW WEAR", "narration": "Under the caseback, tolerances and friction decide everything.", "query": "watch balance wheel escapement"},
            {"tag": "THE SHIFT", "callout": "HIGH STAKES", "compare_left": "", "compare_right": "", "narration": "One engineering choice separates a legend from a footnote.", "query": "mechanical watch movement gears"},
            {"tag": "THE LEGACY", "callout": "BUILT TO ENDURE", "compare_left": "", "compare_right": "", "narration": "Great watchmaking always proves itself when pushed to the limit.", "query": "luxury mechanical watch calibre"},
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


def _fetch_pixabay_video(query: str, out_mp4: Path, dur: float, used_urls: set[str]) -> bool:
    if not PIXABAY_KEY:
        return False
    for q in [query, *WATCH_QUERIES]:
        try:
            r = requests.get(
                "https://pixabay.com/api/videos/",
                params={"key": PIXABAY_KEY, "q": q, "safesearch": "true", "per_page": 8},
                timeout=15,
            )
            if not r.ok:
                continue
            hits = r.json().get("hits") or []
            random.shuffle(hits)
            for h in hits:
                vids = h.get("videos") or {}
                for tier in ("large", "medium", "small"):
                    info = vids.get(tier) or {}
                    url = info.get("url") or ""
                    w = int(info.get("width") or 0)
                    if url and url not in used_urls and w >= 640:
                        dl = requests.get(url, timeout=30)
                        if not dl.ok or len(dl.content) < 100_000:
                            continue
                        raw_v = out_mp4.with_suffix(".src.mp4")
                        raw_v.write_bytes(dl.content)
                        subprocess.run(
                            [
                                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(raw_v),
                                "-t", f"{dur:.3f}",
                                "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an",
                                str(out_mp4),
                            ],
                            check=True,
                            timeout=120,
                        )
                        raw_v.unlink(missing_ok=True)
                        used_urls.add(url)
                        return True
        except Exception:
            continue
    return False


def _fetch_pixabay_photo(query: str, out_raw: Path, used_urls: set[str]) -> bool:
    if not PIXABAY_KEY:
        return False
    for q in [query, *WATCH_QUERIES]:
        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": PIXABAY_KEY,
                    "q": q,
                    "image_type": "photo",
                    "orientation": "vertical",
                    "safesearch": "true",
                    "per_page": 10,
                },
                timeout=15,
            )
            if not r.ok:
                continue
            hits = r.json().get("hits") or []
            random.shuffle(hits)
            for h in hits:
                url = h.get("largeImageURL") or h.get("webformatURL") or ""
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
            continue
    return False


def _fetch_commons_photo(query: str, out_raw: Path, used_urls: set[str]) -> bool:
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


def _draw_gear_mark(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, teeth: int, color: tuple) -> None:
    pts = []
    steps = teeth * 4
    for i in range(steps):
        ang = (2 * math.pi * i) / steps
        rad = r + (r * 0.14 if i % 4 in (1, 2) else 0)
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    draw.polygon(pts, outline=color, width=2)
    draw.ellipse((cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55), outline=color, width=2)
    draw.ellipse((cx - r * 0.16, cy - r * 0.16, cx + r * 0.16, cy + r * 0.16), fill=color)


def _render_hud_overlay(scene_idx: int, total_scenes: int, hook_title: str, scene: dict, out_png: Path) -> None:
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    for y in range(0, 460, 4):
        alpha = int(190 * (1 - y / 460) ** 1.4)
        odraw.rectangle((0, y, W, y + 4), fill=(8, 10, 14, alpha))
    for y in range(H - 720, H, 4):
        prog = (y - (H - 720)) / 720
        alpha = int(225 * (prog ** 1.2))
        odraw.rectangle((0, y, W, y + 4), fill=(8, 10, 14, alpha))

    gold = (214, 172, 86, 255)
    muted = (212, 215, 222, 255)
    pad_x = 72
    top_y = 140

    f_tag = _font(26, bold=True)
    f_hook = _font(28, bold=True)
    f_callout = _font(50, bold=True)
    f_cmp = _font(26, bold=True)

    tag = (scene.get("tag") or f"PART {scene_idx + 1}").upper()
    callout = (scene.get("callout") or "").upper()
    left_lbl = (scene.get("compare_left") or "").upper()
    right_lbl = (scene.get("compare_right") or "").upper()

    odraw.rounded_rectangle((pad_x, top_y, pad_x + 230, top_y + 44), radius=10, fill=(214, 172, 86, 45), outline=gold, width=2)
    t_bb = odraw.textbbox((0, 0), tag, font=f_tag)
    odraw.text((pad_x + 115 - (t_bb[2] - t_bb[0]) // 2, top_y + 8), tag, fill=gold, font=f_tag)

    hook_lines = _wrap_lines(odraw, hook_title.upper(), f_hook, W - pad_x * 2 - 250, max_lines=1)
    if hook_lines:
        h_bb = odraw.textbbox((0, 0), hook_lines[0], font=f_hook)
        odraw.text((W - pad_x - (h_bb[2] - h_bb[0]), top_y + 6), hook_lines[0], fill=muted, font=f_hook)

    _draw_gear_mark(odraw, W - 125, 310, 48, 12, (214, 172, 86, 120))
    _draw_gear_mark(odraw, W - 185, 355, 28, 8, (248, 246, 240, 90))

    if left_lbl and right_lbl:
        box_y = H - 730
        mid_x = W // 2
        odraw.rounded_rectangle((pad_x, box_y, mid_x - 14, box_y + 68), radius=12, fill=(18, 20, 26, 205), outline=(255, 255, 255, 70), width=2)
        odraw.rounded_rectangle((mid_x + 14, box_y, W - pad_x, box_y + 68), radius=12, fill=(214, 172, 86, 45), outline=gold, width=2)
        l_bb = odraw.textbbox((0, 0), left_lbl, font=f_cmp)
        r_bb = odraw.textbbox((0, 0), right_lbl, font=f_cmp)
        odraw.text(((pad_x + mid_x - 14) // 2 - (l_bb[2] - l_bb[0]) // 2, box_y + 18), left_lbl, fill=muted, font=f_cmp)
        odraw.text(((mid_x + 14 + W - pad_x) // 2 - (r_bb[2] - r_bb[0]) // 2, box_y + 18), right_lbl, fill=gold, font=f_cmp)

    if callout:
        c_lines = _wrap_lines(odraw, callout, f_callout, W - pad_x * 2, max_lines=2)
        cy = H - 635
        for ln in c_lines:
            bb = odraw.textbbox((0, 0), ln, font=f_callout)
            x = (W - (bb[2] - bb[0])) // 2
            odraw.text((x + 2, cy + 3), ln, fill=(0, 0, 0, 220), font=f_callout)
            odraw.text((x, cy), ln, fill=gold, font=f_callout)
            cy += 58

    bar_w = W - pad_x * 2
    seg_gap = 12
    seg_w = (bar_w - seg_gap * (total_scenes - 1)) // total_scenes
    bar_y = H - 150
    for idx in range(total_scenes):
        x0 = pad_x + idx * (seg_w + seg_gap)
        fill = gold if idx <= scene_idx else (255, 255, 255, 55)
        odraw.rounded_rectangle((x0, bar_y, x0 + seg_w, bar_y + 7), radius=4, fill=fill)

    overlay.save(out_png)


def _render_caption_png(text: str, out_png: Path) -> None:
    img = Image.new("RGBA", (W, 380), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _font(42, bold=True)
    lines = _wrap_lines(draw, text, font, W - 110, max_lines=3)
    line_h = 54
    start_y = max(16, (380 - len(lines) * line_h) // 2)
    for i, ln in enumerate(lines):
        bb = draw.textbbox((0, 0), ln, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        x = (W - tw) // 2
        y = start_y + i * line_h
        draw.rounded_rectangle((x - 18, y - 6, x + tw + 18, y + th + 10), radius=14, fill=(10, 12, 16, 185))
        draw.text((x, y), ln, fill=(255, 255, 255, 255), font=font)
    img.save(out_png)


def _photo_motion_clip(raw_photo: Path | None, scene_idx: int, dur: float, out_mp4: Path, work_dir: Path) -> None:
    cw, ch = 1240, 2200
    base = Image.new("RGB", (cw, ch), (16, 18, 24))
    if raw_photo and raw_photo.exists():
        with Image.open(raw_photo) as im:
            photo = im.convert("RGB")
            scale = max(cw / photo.width, ch / photo.height)
            nw, nh = max(1, int(photo.width * scale)), max(1, int(photo.height * scale))
            resized = photo.resize((nw, nh), Image.Resampling.LANCZOS)
            base.paste(resized, ((cw - nw) // 2, (ch - nh) // 2))
    else:
        gdraw = ImageDraw.Draw(base)
        for y in range(0, ch, 4):
            t = y / ch
            gdraw.rectangle((0, y, cw, y + 4), fill=(int(18 + 24 * math.sin(t * math.pi)), int(20 + 18 * t), int(28 + 22 * (1 - t))))

    plate = work_dir / f"plate_{scene_idx}.png"
    base.save(plate, quality=94)

    pan_x = 120 if scene_idx % 2 == 0 else -120
    pan_y = -180 if scene_idx % 2 == 0 else 180
    cx0 = (cw - W) // 2 - pan_x // 2
    cy0 = (ch - H) // 2 - pan_y // 2

    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-t", f"{dur:.3f}", "-i", str(plate),
            "-vf", f"crop={W}:{H}:'{cx0}+({pan_x})*(t/{max(0.1, dur):.3f})':'{cy0}+({pan_y})*(t/{max(0.1, dur):.3f})',fps={FPS},format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        check=True,
        timeout=120,
    )


def make_scene_clip(
    scene: dict,
    scene_idx: int,
    total_scenes: int,
    hook_title: str,
    dur: float,
    out_mp4: Path,
    used_urls: set[str],
    work_dir: Path,
) -> Path:
    bg_mp4 = work_dir / f"bg_{scene_idx}.mp4"
    query = scene.get("query", "mechanical watch movement gears")

    got_vid = _fetch_pixabay_video(query, bg_mp4, dur, used_urls)
    if not got_vid:
        raw_img = work_dir / f"raw_{scene_idx}.jpg"
        got_photo = _fetch_pixabay_photo(query, raw_img, used_urls) or _fetch_commons_photo(query, raw_img, used_urls)
        _photo_motion_clip(raw_img if got_photo else None, scene_idx, dur, bg_mp4, work_dir)

    hud_png = work_dir / f"hud_{scene_idx}.png"
    _render_hud_overlay(scene_idx, total_scenes, hook_title, scene, hud_png)

    words = scene["narration"].split()
    chunk_size = max(5, min(9, len(words) // 2 or len(words)))
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [scene["narration"]]
    chunk_dur = dur / len(chunks)

    inputs = ["-i", str(bg_mp4), "-loop", "1", "-t", f"{dur:.3f}", "-i", str(hud_png)]
    filter_parts = ["[0:v][1:v]overlay=0:0[v0]"]
    cur = "v0"

    for c_idx, ch_text in enumerate(chunks):
        c_png = work_dir / f"cap_{scene_idx}_{c_idx}.png"
        _render_caption_png(ch_text, c_png)
        t_start = c_idx * chunk_dur
        t_end = (c_idx + 1) * chunk_dur
        in_idx = c_idx + 2
        inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(c_png)])
        nxt = f"v{in_idx}"
        filter_parts.append(f"[{cur}][{in_idx}:v]overlay=0:1290:enable='between(t,{t_start:.3f},{t_end:.3f})'[{nxt}]")
        cur = nxt

    subprocess.run(
        [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", f"[{cur}]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        check=True,
        timeout=180,
    )
    return out_mp4


def _make_subtle_bed(dur: float, out_m4a: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"anoisesrc=d={dur:.3f}:c=brown:a=0.012",
            "-f", "lavfi", "-i", f"sine=frequency=480:duration={dur:.3f}:sample_rate=44100",
            "-filter_complex",
            f"[1:a]volume='0.015*gt(sin(2*PI*2*t),0.96)':eval=frame[tick];[0:a][tick]amix=inputs=2:duration=first[bed]",
            "-map", "[bed]",
            "-ar", "44100", "-ac", "2",
            "-c:a", "aac", "-b:a", "128k",
            str(out_m4a),
        ],
        check=True,
        timeout=90,
    )


def _save_storyboard_sheet(clips: list[Path], out_png: Path) -> None:
    thumbs = []
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        for i, clip in enumerate(clips):
            f_png = tdir / f"fr_{i}.png"
            subprocess.run(
                ["ffmpeg", "-y", "-ss", "0.5", "-i", str(clip), "-frames:v", "1", str(f_png)],
                check=True, timeout=30,
            )
            with Image.open(f_png) as im:
                thumbs.append(im.convert("RGB").resize((540, 960), Image.Resampling.LANCZOS))
    sheet = Image.new("RGB", (1080, 1920), (14, 15, 18))
    positions = [(0, 0), (540, 0), (0, 960), (540, 960)]
    for im, (px, py) in zip(thumbs[:4], positions):
        sheet.paste(im, (px, py))
    sheet.save(out_png, quality=92)


async def tts_save(text: str, mp3: Path) -> None:
    await edge_tts.Communicate(text, VOICE, rate="+4%", pitch="+0Hz").save(str(mp3))


def dur_of(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        timeout=20,
    )
    return max(1.0, float(out.decode().strip()))


def post_ig(mp4: Path, caption: str) -> None:
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError(f"Missing IG credentials (IG_USER_ID set={bool(IG_USER_ID)}, IG_TOKEN set={bool(IG_TOKEN)})")

    host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    base = f"{host}/v24.0"

    init_resp = requests.post(
        f"{base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )
    c = init_resp.json()
    if not init_resp.ok or "id" not in c or "uri" not in c:
        raise RuntimeError(f"IG container init failed ({init_resp.status_code}) on {host}: {c}")

    cid, uri = c["id"], c["uri"]
    with open(mp4, "rb") as f:
        up_resp = requests.post(
            uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(mp4.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=240,
        )
    if not up_resp.ok:
        raise RuntimeError(f"IG binary upload failed ({up_resp.status_code}): {up_resp.text}")

    for _ in range(30):
        st_resp = requests.get(
            f"{base}/{cid}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        )
        st = st_resp.json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing error: {st}")
        time.sleep(8)
    else:
        raise RuntimeError(f"IG processing timed out for container {cid}")

    pub_resp = requests.post(
        f"{base}/{IG_USER_ID}/media_publish",
        data={"creation_id": cid, "access_token": IG_TOKEN},
        timeout=90,
    )
    pub_json = pub_resp.json()
    if not pub_resp.ok or "id" not in pub_json:
        raise RuntimeError(f"IG publish failed ({pub_resp.status_code}): {pub_json}")
    print("PUBLISHED MEDIA ID:", pub_json["id"])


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

        if DRY_RUN:
            Path("storyboard.json").write_text(json.dumps({"topic": topic, "plan": plan}, indent=2))
            _save_storyboard_sheet(v_clips, Path("storyboard_sheet.png"))

        v_list = d / "v.txt"
        a_list = d / "a.txt"
        v_list.write_text("\n".join(f"file '{p.resolve()}'" for p in v_clips))
        a_list.write_text("\n".join(f"file '{p.resolve()}'" for p in a_clips))

        joined_v = d / "jv.mp4"
        joined_vo = d / "vo.m4a"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(joined_v)],
            check=True, timeout=180,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(a_list), "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(joined_vo)],
            check=True, timeout=120,
        )

        total_dur = dur_of(joined_vo)
        if ENABLE_SFX:
            bed_m4a = d / "bed.m4a"
            _make_subtle_bed(total_dur, bed_m4a)
            mixed_a = d / "final_a.m4a"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(joined_vo), "-i", str(bed_m4a),
                    "-filter_complex", "[0:a]volume=1.0[vo];[1:a]volume=0.85[bd];[vo][bd]amix=inputs=2:duration=first[aout]",
                    "-map", "[aout]", "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(mixed_a),
                ],
                check=True, timeout=120,
            )
        else:
            mixed_a = joined_vo

        subprocess.run(
            ["ffmpeg", "-y", "-i", str(joined_v), "-i", str(mixed_a), "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart", str(OUT_MP4)],
            check=True, timeout=120,
        )

    if not DRY_RUN:
        post_ig(OUT_MP4, plan.get("caption", topic))
        print("POSTED:", topic)


if __name__ == "__main__":
    main()
