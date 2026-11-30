import os, io, json, time, random, base64, datetime as dt
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageEnhance

W, H = 1080, 1350
MIN_W, MIN_H, MIN_BYTES = 360, 260, 12000
UA = {"User-Agent": "ChronoArchiveBot/1.0 (watch-reels-bot)"}
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BG, GOLD, INK, WHITE = (27, 21, 17), (200, 161, 90), (27, 21, 17), (245, 238, 225)
OUT = "out"

THEMES = {
    "6 Dress Watches That Never Age": [
        ("Cartier", "Tank Must"), ("Jaeger-LeCoultre", "Reverso"),
        ("Patek Philippe", "Calatrava"), ("Vacheron Constantin", "Patrimony"),
        ("A. Lange & Sohne", "Saxonia"), ("Piaget", "Altiplano"),
        ("Omega", "De Ville"), ("Nomos", "Tangente")],
    "6 Icons of the Steel Sports Watch": [
        ("Rolex", "Submariner"), ("Audemars Piguet", "Royal Oak"),
        ("Patek Philippe", "Nautilus"), ("Omega", "Speedmaster"),
        ("Tudor", "Black Bay"), ("IWC", "Ingenieur"),
        ("Cartier", "Santos"), ("Grand Seiko", "Snowflake")],
    "6 Watches Collectors Quietly Chase": [
        ("Lange", "1"), ("F.P. Journe", "Chronometre Bleu"),
        ("Jaeger-LeCoultre", "Master Control"), ("Breguet", "Classique"),
        ("Zenith", "El Primero"), ("Heuer", "Carrera"),
        ("Universal Geneve", "Compax"), ("Longines", "Heritage")],
    "6 Affordable Watches With Real Soul": [
        ("Seiko", "5 Sports"), ("Casio", "F-91W"), ("Hamilton", "Khaki Field"),
        ("Timex", "Marlin"), ("Orient", "Bambino"), ("Citizen", "Promaster"),
        ("Swatch", "MoonSwatch"), ("Tissot", "PRX")],
}


def log(*a):
    print("[grid]", *a, flush=True)


def font(path, size):
    return ImageFont.truetype(path, size)


def fit_font(draw, text, path, maxw, start, minsize=18):
    s = start
    while s > minsize and draw.textlength(text, font=font(path, s)) > maxw:
        s -= 2
    return font(path, s)


def spaced(draw, xy, text, f, fill, spacing=6, center_w=None):
    widths = [draw.textlength(c, font=f) for c in text]
    total = sum(widths) + spacing * (len(text) - 1)
    x, y = xy
    if center_w:
        x = (center_w - total) / 2
    for c, w in zip(text, widths):
        draw.text((x, y), c, font=f, fill=fill)
        x += w + spacing


# ---------- images ----------
def candidates(brand, model):
    params = {
        "action": "query", "generator": "search", "format": "json",
        "gsrsearch": f"{brand} {model} watch", "gsrnamespace": 6, "gsrlimit": 12,
        "prop": "imageinfo", "iiprop": "url|size|mime", "iiurlwidth": 900,
    }
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php",
                         params=params, headers=UA, timeout=25)
        pages = r.json().get("query", {}).get("pages", {})
    except Exception as e:
        log("search failed", e)
        return []
    urls = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if ii.get("width", 0) < MIN_W or ii.get("height", 0) < MIN_H:
            continue
        urls.append(ii.get("thumburl") or ii.get("url"))
    random.shuffle(urls)
    return urls


def download(url):
    try:
        r = requests.get(url, headers=UA, timeout=30)
        if r.status_code != 200 or len(r.content) < MIN_BYTES:
            return None, None
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        if im.width < MIN_W or im.height < MIN_H:
            return None, None
        return im, r.content
    except Exception:
        return None, None


def verify(raw, brand, model):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return True
    try:
        body = {"contents": [{"parts": [
            {"text": f"Is the main subject of this photo a {brand} {model} wristwatch "
                     f"(or clearly a very similar model), shown clearly, not a diagram, "
                     f"logo, packaging or crowd of watches? Answer only YES or NO."},
            {"inline_data": {"mime_type": "image/jpeg",
                             "data": base64.b64encode(raw).decode()}}]}]}
        r = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.0-flash:generateContent?key={key}", json=body, timeout=40)
        txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return txt.strip().upper().startswith("YES")
    except Exception as e:
        log("verify error (accepting)", e)
        return True


def get_watch_image(brand, model):
    for url in candidates(brand, model)[:6]:
        im, raw = download(url)
        if im and verify(raw, brand, model):
            return im
    log("no image for", brand, model)
    return None


# ---------- render ----------
def grade(im):
    im = ImageOps.autocontrast(im, cutoff=1)
    im = ImageEnhance.Color(im).enhance(0.85)
    return Image.blend(im, Image.new("RGB", im.size, (120, 84, 44)), 0.12)


def render(title, watches):
    canvas = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(canvas)
    m, gap, header = 30, 20, 200
    cw = (W - 2 * m - 2 * gap) // 3
    ch = (H - header - m - gap) // 2

    spaced(d, (0, 34), "THE CHRONO ARCHIVE", font(SERIF, 34), GOLD, 7, center_w=W)
    tf = fit_font(d, title, SERIF, W - 2 * m - 20, 50, 28)
    d.text((W / 2, 112), title, font=tf, fill=WHITE, anchor="mm")
    d.line([(W / 2 - 60, 160), (W / 2 + 60, 160)], fill=GOLD, width=3)

    for i, w in enumerate(watches):
        col, row = i % 3, i // 3
        x, y = m + col * (cw + gap), header + row * (ch + gap)
        if w["img"] is not None:
            tile = ImageOps.fit(grade(w["img"]), (cw, ch), Image.LANCZOS)
        else:
            tile = Image.new("RGB", (cw, ch), (52, 40, 31))
        canvas.paste(tile, (x, y))

        # label gradient
        gh = 150
        grad = Image.new("L", (cw, gh))
        gd = ImageDraw.Draw(grad)
        for yy in range(gh):
            gd.line([(0, yy), (cw, yy)], fill=int(235 * (yy / gh) ** 1.4))
        canvas.paste(Image.new("RGB", (cw, gh), INK), (x, y + ch - gh), grad)

        d = ImageDraw.Draw(canvas)
        bf = fit_font(d, w["brand"].upper(), SANS, cw - 28, 20, 12)
        mf = fit_font(d, w["model"], SERIF, cw - 28, 28, 16)
        d.text((x + 14, y + ch - 62), w["brand"].upper(), font=bf, fill=GOLD)
        d.text((x + 14, y + ch - 34), w["model"], font=mf, fill=WHITE)

        # number badge
        d.ellipse([x + 14, y + 14, x + 70, y + 70], fill=GOLD)
        d.text((x + 42, y + 42), str(i + 1), font=font(SERIF, 34), fill=INK, anchor="mm")

    d.text((W / 2, H - 14), "@chrono_archivist  ·  Which one is #1 for you?",
           font=font(SANS, 20), fill=GOLD, anchor="mb")
    return canvas


def caption(title, watches):
    lines = [title, ""]
    lines += [f"{i + 1}. {w['brand']} {w['model']}" for i, w in enumerate(watches)]
    lines += ["", "Pick your #1 in the comments. Save this for your next watch hunt.", "",
              "#watches #watchcollector #horology #watchesofinstagram #vintagewatches "
              "#watchnerd #luxurywatches #chronoarchive"]
    return "\n".join(lines)


# ---------- publish ----------
def host_image(path, tag):
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    rel = requests.post(f"https://api.github.com/repos/{repo}/releases", headers=h,
                        json={"tag_name": tag, "name": tag, "prerelease": True}, timeout=30)
    rel.raise_for_status()
    up = rel.json()["upload_url"].split("{")[0]
    with open(path, "rb") as f:
        a = requests.post(f"{up}?name={os.path.basename(path)}",
                          headers={**h, "Content-Type": "image/jpeg"}, data=f, timeout=120)
    a.raise_for_status()
    return a.json()["browser_download_url"]


def publish_ig(url, cap):
    uid, tok = os.environ["IG_USER_ID"], os.environ["IG_TOKEN"]
    base = f"https://graph.facebook.com/v21.0/{uid}"
    c = requests.post(f"{base}/media", data={"image_url": url, "caption": cap,
                                             "access_token": tok}, timeout=60).json()
    if "id" not in c:
        raise RuntimeError(f"container failed: {c}")
    for _ in range(12):
        s = requests.get(f"https://graph.facebook.com/v21.0/{c['id']}",
                         params={"fields": "status_code", "access_token": tok},
                         timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        time.sleep(5)
    p = requests.post(f"{base}/media_publish", data={"creation_id": c["id"],
                                                     "access_token": tok}, timeout=60).json()
    if "id" not in p:
        raise RuntimeError(f"publish failed: {p}")
    return p["id"]


# ---------- main ----------
def main():
    os.makedirs(OUT, exist_ok=True)
    n = max(1, min(10, int(os.getenv("POST_COUNT") or os.getenv("REEL_COUNT") or 1)))
    do_pub = os.getenv("PUBLISH", "true").lower() == "true" and os.getenv("IG_TOKEN")
    stamp = dt.datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    titles = list(THEMES)
    random.shuffle(titles)

    for i in range(n):
        title = titles[i % len(titles)]
        picks = random.sample(THEMES[title], 6)
        watches = []
        for brand, model in picks:
            watches.append({"brand": brand, "model": model,
                            "img": get_watch_image(brand, model)})
        if sum(w["img"] is not None for w in watches) < 4:
            log("too few verified images, skipping post", i + 1)
            continue

        base = f"{OUT}/grid_{stamp}_{i + 1}"
        render(title, watches).save(base + ".jpg", quality=92)
        cap = caption(title, watches)
        meta = {"title": title, "caption": cap, "image": base + ".jpg",
                "watches": [{"n": k + 1, "brand": w["brand"], "model": w["model"]}
                            for k, w in enumerate(watches)], "published": None}
        if do_pub:
            try:
                url = host_image(base + ".jpg", f"grid-{stamp}-{i + 1}")
                meta["published"] = publish_ig(url, cap)
                meta["image_url"] = url
                log("published", meta["published"])
            except Exception as e:
                log("publish error", e)
                meta["error"] = str(e)
        with open(base + ".json", "w") as f:
            json.dump(meta, f, indent=2)
        log("done", base)


if __name__ == "__main__":
    main()
