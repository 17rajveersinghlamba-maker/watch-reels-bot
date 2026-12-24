"""Find and download a real car model from Sketchfab (free account token needed).

Only licenses that allow reposting a video: CC BY, CC BY-SA, CC0.
Skips game rips (Forza, Gran Turismo, NFS, GTA, Assetto...), low-poly/toy/cartoon
models, and anything whose title doesn't name the car.

    python -m studio.fetch_models toyota_corolla      # one car
    python -m studio.fetch_models --all               # every car in the catalog
"""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
API = "https://api.sketchfab.com/v3"
OK_LICENSES = {"by", "by-sa", "cc0"}
BAD_WORDS = ["forza", "gran turismo", "granturismo", "gt7", "gt sport", "need for speed", "nfs", "gta",
             "assetto", "rip", "ripped", "extracted", "game ready", "lowpoly", "low poly", "low-poly",
             "toy", "lego", "cartoon", "stylized", "stylised", "chibi", "hot wheels", "diecast", "keychain",
             "wreck", "destroyed", "rusty", "interior only", "wheel only", "engine only", "rim", "tire", "tyre",
             "roblox", "minecraft", "voxel", "paper", "sketch", "concept art", "crashed", "burnt", "rc car",
             "police", "cop", "sheriff", "taxi", "ambulance", "pursuit",
             "scan", "scanned", "photogrammetry", "polycam", "lidar", "realitycapture", "kiri engine", "3dscan", "3d-scan", "3d scan", "scaniverse",
             "clay", "untextured", "base mesh", "basemesh", "wip"]
MIN_FACES, MAX_FACES = 25_000, 2_500_000


def _get(url, token=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "car-render-studio/1.0",
                                               **({"Authorization": f"Token {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", " ", s.lower())


def wrong_generation(car_name, title):
    """True when the 3D model is clearly another version of the car we're naming (Evo IX for an Evo X, R34 for an R35)."""
    n, t = f" {_norm(car_name)} ", f" {_norm(title)} "
    evo = r" (?:evo|evolution) ?(iii|ii|iv|ix|viii|vii|vi|v|x|10|[1-9]) "
    num = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
    a, b = re.search(evo, n), re.search(evo, t)
    if a and b and num.get(a[1], a[1]) != num.get(b[1], b[1]) and str(num.get(a[1], a[1])) != str(num.get(b[1], b[1])):
        return True
    code = r" (r3[2-5]|mk ?[1-9]|[efg]\d\d|a[789]0|st\d{3}|s1[345]) "
    a, b = re.search(code, n), re.search(code, t)
    if a and b and a[1][:1] == b[1][:1] and a[1].replace(" ", "") != b[1].replace(" ", ""):
        return True
    return "gt r" in n and "skyline" not in n and bool(re.search(r" r3[234] | skyline ", t))


def candidates(car, token, min_faces=MIN_FACES, max_faces=MAX_FACES):
    q = urllib.parse.urlencode({"type": "models", "q": car["search"], "downloadable": "true",
                                "count": 24, "sort_by": "-likeCount"})
    res = _get(f"{API}/search?{q}", token).get("results", [])
    match = [_norm(m).strip() for m in car.get("match", [])]
    must = [_norm(m).strip() for m in car.get("must", [])]
    excl = [_norm(m).strip() for m in car.get("exclude", [])]
    out = []
    for m in res:
        title = " " + " ".join(_norm(m.get("name", "")).split()) + " "
        tags = " " + " ".join(_norm(t.get("name", "")) for t in m.get("tags", [])[:15]) + " "
        # the MODEL TITLE itself must name the car: model words AND the brand (title or tags)
        if match and not any(f" {k} " in title or (len(k) > 3 and k in title) for k in match):
            continue
        if must and not any(f" {k} " in title or f" {k} " in tags for k in must):
            continue
        both = title + tags
        if any(f" {b} " in both for b in BAD_WORDS + excl):
            continue
        faces = m.get("faceCount") or 0
        if not min_faces <= faces <= max_faces:
            continue
        if wrong_generation(car["name"], m.get("name", "")):
            continue
        if m.get("isAgeRestricted"):
            continue
        out.append(m)
    tuned = ("widebody", "wide body", "rocket bunny", "pandem", "liberty walk", "lbwk", "tuned", "custom",
             "stance", "drift", "modified", "body kit", "bodykit", "jdm", "street", "time attack")
    def score(i_m):                              # tuned/modded models went viral on your page: rank them first
        i, m = i_m
        both = " " + _norm(m.get("name", "")) + " " + " ".join(_norm(t.get("name", "")) for t in m.get("tags", [])[:15]) + " "
        return sum(k in both for k in tuned) * 4 - i * 0.25
    return [m for i, m in sorted(enumerate(out), key=lambda t: -score(t))]


EDIT_BRANDS = ["Ferrari", "Lamborghini", "Porsche", "Nissan", "Toyota", "BMW", "Mercedes", "Audi", "McLaren", "Bugatti", "Koenigsegg",
               "Pagani", "Aston Martin", "Ford", "Chevrolet", "Dodge", "Honda", "Mazda", "Mitsubishi", "Subaru", "Lexus", "Bentley",
               "Rolls-Royce", "Maserati", "Jaguar", "Lancia", "Alfa Romeo", "Volkswagen", "Shelby", "Acura", "Cadillac", "Lotus"]
NOT_A_CAR = re.compile(r"\b(engine|interior|wheels?|motorcycle|motorbike|bike|truck trailer|bus|tractor|kart|parts?|seat|steering|rally stage|"
                       r"garage|diorama|scene|pack|collection|formula|f1 car|helmet|logo|key|dashboard|gearbox|chassis|set|sedan generic|generic)\b", re.I)
FILLER = {"free", "download", "3d", "model", "car", "new", "the", "by", "with", "and", "custom", "finished", "hd", "high", "poly", "highpoly",
          "realistic", "for", "blender", "version", "updated", "rigged", "animated", "full", "detailed", "stock", "vecarz", "com", "www", "asset", "of", "v1", "v2"}


def car_name(title):
    """'[FREE] 2021 Ferrari SF90 Stradale | www.x.com' -> 'Ferrari SF90 Stradale' (None when no car brand is in the title)."""
    t = re.sub(r"[\[(|].*?(?:[\])|]|$)", " ", title) if re.search(r"[\[(|]", title) else title
    for src in (t, title):
        low = src.lower().replace("-", " ")
        for b in EDIT_BRANDS:
            i = low.find(b.lower().replace("-", " "))
            if i >= 0:
                rest = [w for w in re.findall(r"[A-Za-z0-9]+(?:[.\-/][A-Za-z0-9]+)*", src[i + len(b):])]
                keep = []
                for w in rest:
                    if w.lower() in FILLER or re.fullmatch(r"(19|20)\d\d", w):
                        if keep:
                            break
                        continue
                    keep.append(w if any(c.isupper() or c.isdigit() for c in w) else w.capitalize())
                    if len(keep) == 3:
                        break
                return f"{b} {' '.join(keep)}" if keep else None
    return None


def discover(n, min_faces, query="", seed=None, token=None, log=print):
    """Browse all of Sketchfab for detailed, well-liked, free-to-use car models. Not limited to the catalog."""
    import random
    rng = random.Random(seed)
    token = token or os.getenv("SKETCHFAB_TOKEN", "")
    asks = [query] if query else [""] + rng.sample(EDIT_BRANDS, 9)
    found, seen = [], set()
    for q in asks:
        p = {"type": "models", "downloadable": "true", "categories": "cars-vehicles", "count": 24, "sort_by": "-likeCount",
             "min_face_count": min_faces, "max_face_count": 1_600_000}
        if q:
            p["q"] = q
        try:
            res = _get(f"{API}/search?{urllib.parse.urlencode(p)}", token).get("results", [])
        except Exception as e:
            log(f"  browsing for models failed: {str(e)[:80]}")
            continue
        for m in res:
            title = m.get("name", "")
            text = " " + _norm(title) + " " + " ".join(_norm(t.get("name", "")) for t in m.get("tags", [])[:15]) + " "
            if any(f" {b} " in text for b in BAD_WORDS) or NOT_A_CAR.search(title) or m.get("isAgeRestricted"):
                continue
            lic = (m.get("license") or {}).get("label", "")
            if lic and ("NonCommercial" in lic or "NoDeriv" in lic or "Standard" in lic or "Editorial" in lic):
                continue
            faces, likes = m.get("faceCount") or 0, m.get("likeCount") or 0
            name = car_name(title)
            if not name or not min_faces <= faces <= 1_600_000 or likes < 15:
                continue
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
            if slug in seen:
                continue
            seen.add(slug)
            found.append({"id": slug, "name": name, "year": "", "facts": [], "search": title, "match": [], "uid": m["uid"], "likes": likes,
                          "faces": faces, "source": "sketchfab"})
    rng.shuffle(found) if not query else None
    found.sort(key=lambda c: -min(c["likes"], 600) * (1 if query else rng.uniform(0.5, 1.0)))
    return found[:n]


def looks_good(info, name, log=print):
    """Optional: Gemini looks at the model's picture and says if it's good enough for an edit. No key = always yes."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return True
    try:
        import base64
        pics = sorted((info.get("thumbnails") or {}).get("images", []), key=lambda x: abs((x.get("width") or 0) - 720))
        raw = urllib.request.urlopen(urllib.request.Request(pics[0]["url"], headers={"User-Agent": "car-render-studio/1.0"}), timeout=30).read()
        ask = (f'This is a 3D model called "{name}". For a high-end car edit: is it a complete real car, realistic, detailed, clean and good looking? '
               'Reply only JSON: {"score": 0-10, "why": "max 8 words"}')
        body = {"contents": [{"parts": [{"text": ask}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(raw).decode()}}]}],
                "generationConfig": {"response_mime_type": "application/json"}}
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        out = json.loads(json.load(urllib.request.urlopen(req, timeout=45))["candidates"][0]["content"]["parts"][0]["text"])
        log(f"  Gemini looked at it: {out.get('score')}/10, {out.get('why', '')}")
        return float(out.get("score", 10)) >= 7
    except Exception as e:
        log(f"  Gemini check skipped: {type(e).__name__}")
        return True


def fetch_hd(car, min_tris, log=print):
    """A detailed model for edits (at least min_tris triangles), kept apart from the one the facts videos use."""
    from .model_quality import triangles
    hd = dict(car, id=car["id"] + "_hd")
    p = fetch(hd, log=log, min_faces=min_tris, max_faces=1_600_000)
    if p and triangles(p) < min_tris:                    # the page promised more than the file has
        (HERE / "models" / f"{hd['id']}.none").write_text("not detailed enough")
        if p.suffix == ".glb":
            p.rename(p.with_name(p.name + ".lowpoly"))
        else:
            (HERE / "models" / hd["id"]).rename(HERE / "models" / (hd["id"] + ".lowpoly"))
        return None
    return p


def fetch(car, token=None, log=print, min_faces=MIN_FACES, max_faces=MAX_FACES):
    token = token or os.getenv("SKETCHFAB_TOKEN", "")
    if not token:
        return None
    dest_dir = HERE / "models"
    dest_dir.mkdir(exist_ok=True)
    p = dest_dir / f"{car['id']}.glb"
    if p.exists():
        return p
    if (dest_dir / car["id"]).is_dir():
        g = next((dest_dir / car["id"]).rglob("*.gltf"), None)
        if g:
            return g
    bad_file = dest_dir / f"{car['id']}.none"
    if bad_file.exists() and time.time() - bad_file.stat().st_mtime < 7 * 86400:
        return None
    try:
        cands = [{"uid": car["uid"]}] if car.get("uid") else candidates(car, token, min_faces, max_faces)
    except Exception as e:
        log(f"  sketchfab search failed: {e}")
        return None
    for m in cands[:8]:
        try:
            info = _get(f"{API}/models/{m['uid']}", token)
            lic = (info.get("license") or {}).get("slug", "")
            if lic not in OK_LICENSES:
                continue
            if car["id"].endswith("_hd") and not looks_good(info, car["name"], log):
                continue
            if isinstance(info.get("materialCount"), int) and info["materialCount"] < 4:
                continue                             # everything one colour: glass and wheels can't look right
            dl = _get(f"{API}/models/{m['uid']}/download", token)
            pick = dl.get("glb") or dl.get("gltf")
            if not pick:
                continue
            if pick.get("size", 0) > 300 * 1024 * 1024:
                continue
            url = pick["url"]
            tmp = dest_dir / f"{car['id']}.download"
            urllib.request.urlretrieve(url, tmp)
            if dl.get("glb"):
                final = dest_dir / f"{car['id']}.glb"
                tmp.rename(final)
            else:
                folder = dest_dir / car["id"]
                with zipfile.ZipFile(tmp) as z:
                    z.extractall(folder)
                tmp.unlink()
                final = next(folder.rglob("*.gltf"))
            author = (info.get("user") or {}).get("displayName") or (info.get("user") or {}).get("username", "")
            label = (info.get("license") or {}).get("label", lic.upper())
            credit = (f'3D model: "{info.get("name")}" by {author} on Sketchfab, {label} '
                      f'({info.get("viewerUrl", "https://sketchfab.com/3d-models/" + m["uid"])})')
            (dest_dir / f"{car['id']}.credit.txt").write_text(credit)
            log(f"  model: {info.get('name')} by {author} [{lic}]")
            return final
        except Exception as e:
            log(f"  candidate failed: {str(e)[:120]}")
    bad_file.write_text("no usable model")
    log(f"  no usable Sketchfab model for {car['name']}")
    return None


if __name__ == "__main__":
    for line in (HERE / ".env").read_text().splitlines() if (HERE / ".env").exists() else []:
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))
    cars = json.loads((HERE / "catalog" / "cars.json").read_text())
    want = sys.argv[1:]
    for c in cars:
        if c.get("local_only"):
            continue
        if "--all" in want or c["id"] in want:
            print(c["name"], "->", fetch(c))
