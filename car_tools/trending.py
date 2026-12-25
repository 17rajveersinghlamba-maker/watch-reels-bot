"""Asks Instagram's official Audio API which sounds are trending, works out each one's beat, and saves a small list
(ids, names, beat times). No music is stored: clips are read in memory to find the beat, then dropped."""
import base64, json, os, re, subprocess, tempfile, time, urllib.error, urllib.parse, urllib.request

import numpy as np
import imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
UID, TOK = os.environ["IG_USER_ID"].strip(), os.environ["IG_TOKEN"].strip().strip('"')
GRAPH, REPO = os.environ["GRAPH"], os.environ["GITHUB_REPOSITORY"]
QUERY = os.environ.get("QUERY", "").strip()
notes = []


def get(path, **p):
    p["access_token"] = TOK
    try:
        with urllib.request.urlopen(f"{GRAPH}/{path}?" + urllib.parse.urlencode(p), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            m = json.loads(e.read().decode())["error"]
            msg = f"{m.get('code')}/{m.get('error_subcode')}: {m.get('message', '')[:200]}"
        except Exception:
            msg = str(e.code)
        notes.append(f"{path} {p.get('audio_type', '')} '{p.get('search_query', '')}' -> {msg}".replace(TOK, "***"))
        return {}


def steady(x, sr):
    """When the real song kicks in, and how long it plays from 0:00 without a gap.
    Talking, skits and soft intros have no bass, so the bass gives them away."""
    w = sr // 2
    n = len(x) // w
    if n < 6:
        return 99.0, 0.0
    rms, low = [], []
    for i in range(n):
        y = x[i * w:(i + 1) * w]
        sp = np.abs(np.fft.rfft(y * np.hanning(w))) ** 2
        rms.append(float(np.sqrt(np.mean(y ** 2))))
        low.append(float(np.sqrt(sp[int(35 * w / sr):int(170 * w / sr)].sum())))
    rms, low = np.array(rms), np.array(low)
    top_r, top_b = np.percentile(rms, 70) + 1e-9, np.percentile(low, 70) + 1e-9
    start = 99.0
    for i in range(n - 3):
        if rms[i:i + 4].mean() >= 0.55 * top_r and low[i:i + 4].mean() >= 0.38 * top_b and rms[i] >= 0.3 * top_r:
            start = i * 0.5
            break
    good, quiet = n, 0
    for i in range(n):
        quiet = quiet + 1 if rms[i] < 0.22 * top_r else 0
        if quiet >= 2:
            good = i - 1
            break
    return start, good * 0.5


def beats(url, seconds=22.0):
    sr, hop, n = 22050, 256, 1024
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
    with tempfile.NamedTemporaryFile(suffix=".m4a") as f:
        f.write(raw)
        f.flush()
        pcm = subprocess.run([FF, "-v", "error", "-i", f.name, "-t", "42", "-ac", "1", "-ar", str(sr),
                              "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(pcm, np.float32)
    if len(x) < sr * 5:
        return None
    start, good = steady(x, sr)
    info = {"starts": start, "good_for": good}
    if start > 0.5 or good < 13:                             # talking / slow intro first, or it cuts out: not usable
        return info
    x = x[:int(sr * (seconds + 2))]
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    mag = np.log1p(10 * np.abs(np.fft.rfft(fr, axis=1)))
    fl = np.maximum(0, np.diff(mag, axis=0)).sum(1)
    k = np.hanning(5) / np.hanning(5).sum()
    fl = np.convolve(fl, k, mode="same")
    fl = np.maximum(0, (fl - fl.mean()) / (fl.std() + 1e-9))
    fps, tt, best = sr / hop, np.arange(len(fl)), (-1, 0, 0)
    for bpm in np.arange(80, 181, 0.5):
        per = fps * 60 / bpm
        for ph in np.linspace(0, per, 32, endpoint=False):
            sc = np.interp(np.arange(ph, len(fl) - 1, per), tt, fl).mean()
            if sc > best[0]:
                best = (sc, bpm, ph)
    sc, bpm, ph = best
    per = fps * 60 / bpm
    bt = [(ph + i * per) / fps + hop / sr + 0.03 for i in range(int(len(fl) / per) + 1)]
    e = np.array([np.sqrt(np.mean(x[int(i * sr / 2):int((i + 1) * sr / 2)] ** 2) + 1e-9) for i in range(int(len(x) / sr * 2))])
    return {**info, "bpm": round(float(bpm), 1), "punch": round(float(sc), 2), "loud": round(float(e[:24].mean()), 3),
            "beats": [round(float(b), 3) for b in bt if 0.1 < b < seconds]}


def norm(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def itunes(title, artist):
    """Real hits come without a file, so read the tempo and energy off Apple's public 30 s preview."""
    core = re.sub(r"[(\[].*?[)\]]", "", title).split(" - ")[0].strip()
    q = urllib.parse.urlencode({"term": f"{core} {artist.split(',')[0]}", "entity": "song", "limit": 5})
    d = json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + q, timeout=30))
    a0 = norm(artist.split(",")[0])
    for x in d.get("results", []):
        if a0 and a0 in norm(x.get("artistName")) and norm(core)[:12] in norm(x.get("trackName")) and x.get("previewUrl"):
            return {"genre": x.get("primaryGenreName"), **(beats(x["previewUrl"]) or {})}
    return None


DESI = re.compile(r"punjab|hindi|bollywood|desi\b|bhangra|tamil|telugu|marathi|bhojpuri|haryanvi|gurdas|diljit|aujla|moose ?wala|sidhu|dhillon|shubh|badshah|"
                  r"arijit|honey singh|dosanjh|jatt|kaur|singh|maan\b|ikky|mxrci|challa|kangana|tera\b|teri\b|mera\b|meri\b|dil\b|ishq|pyaar|yaar|seet lehar|filmy|"
                  r"riyaazi|abeer|dulla|navin|jaha|nazar|mawali|vinchu|khushboo|b praak|jass|guru randhawa|imran khan|atif|rahat|nusrat|qawwali|kirtan|arabic|khan\b|"
                  r"[\u0600-\u06ff\u0900-\u0dff\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", re.I)
ARTISTS = ["Don Toliver", "Kendrick Lamar", "Travis Scott", "Drake", "The Weeknd", "Playboi Carti", "Future", "Metro Boomin"]


def artist_hits():
    """The artists Rajveer asked for, taking turns, their most played songs first."""
    rows = []
    for a in ARTISTS:
        try:
            d = json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + urllib.parse.urlencode(
                {"term": a, "entity": "song", "attribute": "artistTerm", "limit": 14}), timeout=30))
            rows.append([(x.get("trackName", ""), x.get("artistName", "")) for x in d.get("results", []) if a.lower() in x.get("artistName", "").lower()])
        except Exception as e:
            notes.append(f"artist {a}: {type(e).__name__}")
    out, seen_t = [], set()
    for i in range(14):
        for r in rows:
            if i < len(r):
                k = norm(re.sub(r"[(\[].*", "", r[i][0]))
                if k and k not in seen_t:
                    seen_t.add(k)
                    out.append(r[i])
    return out


def us_artists():
    """Everyone on Apple's US charts right now. A trending sound has to be by one of them."""
    names = set()
    for g in (18, 14, 17, 21, 20, 15, 7):
        try:
            d = json.load(urllib.request.urlopen(f"https://itunes.apple.com/us/rss/topsongs/limit=100/genre={g}/json", timeout=30))
            for e in d["feed"].get("entry", []):
                names |= {norm(x) for x in re.split(r",|&| feat\.? | x ", e["im:artist"]["label"])}
        except Exception as e:
            notes.append(f"chart {g}: {type(e).__name__}")
    return {n for n in names if len(n) > 2}


GENRES = {"rap": 18, "hip hop": 18, "hiphop": 18, "trap": 18, "drill": 18, "rock": 21, "pop": 14, "dance": 17, "edm": 17, "house": 17,
          "electronic": 7, "techno": 7, "rnb": 15, "r&b": 15, "country": 6, "latin": 12, "reggaeton": 12, "alternative": 20, "indie": 20,
          "metal": 1153}
TERMS = {"phonk": ["phonk", "brazilian phonk", "drift phonk"], "funk": ["brazilian phonk", "funk phonk", "montagem"],
         "synthwave": ["synthwave", "kavinsky", "the midnight"], "dubstep": ["dubstep", "skrillex"],
         "old school": ["2pac", "dr dre", "notorious big"], "jersey club": ["jersey club"]}


def genre_hits(q):
    """Songs people really listen to in that genre (Apple's charts / search), as (title, artist)."""
    n, out = norm(q), []
    g = next((v for k, v in GENRES.items() if norm(k) in n), None)
    t = next((v for k, v in TERMS.items() if k in n), None)
    if t is None and g is None:
        return []
    if t is None:
        d = json.load(urllib.request.urlopen(f"https://itunes.apple.com/us/rss/topsongs/limit=60/genre={g}/json", timeout=30))
        out = [(e["im:name"]["label"], e["im:artist"]["label"]) for e in d["feed"].get("entry", [])]
    for term in t or []:
        d = json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": term, "entity": "song", "limit": 40}), timeout=30))
        out.append([(x.get("trackName", ""), x.get("artistName", "")) for x in d.get("results", [])])
    if t:                                                    # take turns between the search terms
        out = [r[i] for i in range(60) for r in out if i < len(r)]
    seen_t, res = set(), []
    for a, b in out:
        k = norm(re.sub(r"[(\[].*", "", a))
        if k and k not in seen_t and not XMAS.search(a):
            seen_t.add(k)
            res.append((a, b))
    return res[:45]


tested = {"checked": 0, "late": 0, "short": 0}


def genre_tracks(hits, want=16):
    """For each hit, listen to the uploads Instagram has and keep the best one that starts right away and doesn't cut out."""
    bad = re.compile(r"\b(drops?|review|reaction|interview|podcast|news|ranking|tutorial|cover|karaoke|lyrics? meaning|playlist|guitar|piano|"
                     r"live|acoustic|concert|snippet|intro|story|explained|behind|version|indian|latin|bachata|salsa|arabic|punjabi|hindi|desi|takes?|"
                     r"mash|mashup|instrumental|but it s|but it.s|violin|orchestra|choir|sings?|singing|parody|type beat|bizno)\b", re.I)
    out = []
    for rank, (title, artist) in enumerate(hits):
        if len(out) >= want:
            break
        core = norm(re.sub(r"[(\[].*", "", title).split(" - ")[0])
        who = norm(re.split(r",|&| x | feat", artist)[0])
        if len(core) < 3 or len(who) < 2:
            continue
        best, tries = None, 0
        for a in (get("ig_audio", audio_type="original_sound", user_id=UID, search_query=f"{core} {who}").get("audio") or [])[:12]:
            nm, ms, u = norm(a.get("title")), a.get("duration_in_ms") or 0, a.get("download_url")
            by = (a.get("title") or "") + " " + (a.get("display_artist") or a.get("ig_username") or "")
            if not u or core not in nm or who not in nm or ms < 13000 or bad.search(a.get("title") or "") or DESI.search(by) or tries >= 6:
                continue
            tries += 1
            tested["checked"] += 1
            try:
                b = beats(u) or {}
            except Exception:
                continue
            if not b.get("bpm"):
                tested["late" if b.get("starts", 0) > 0.5 else "short"] += 1
                continue
            c = {"id": str(a["audio_id"]), "title": a.get("title") or title, "artist": artist, "type": "original_sound", "from": "genre",
                 "rank": rank, "ms": ms, "song": title, "key": core, **b}
            c["fit"] = min(b["good_for"], 26) / 26 + min(b["punch"], 3) / 6
            if best is None or c["fit"] > best["fit"]:
                best = c
            if best["fit"] > 1.35:
                break
        if best:
            out.append(best)
    return out


XMAS = re.compile(r"christmas|santa|xmas|jingle|snow|holiday|merry|sleigh|rudolph|mistletoe|winter", re.I)
hits = []
if QUERY:
    try:
        hits = genre_hits(QUERY)
    except Exception as e:
        notes.append("genre list failed: " + type(e).__name__)
tracks, seen = [], set()
if QUERY:
    plan = [("music", QUERY), ("original_sound", QUERY)]
    real = []                                                # Apple's search fixes typos and turns an album into its songs
    words = QUERY.split()
    for q in dict.fromkeys([QUERY, " ".join(words[1:]) if len(words) > 2 else QUERY]):
        try:
            d = json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + urllib.parse.urlencode(
                {"term": q, "entity": "song", "limit": 12}), timeout=30))
            real += [(x.get("trackName", ""), x.get("artistName", ""), x.get("collectionName", "")) for x in d.get("results", [])]
        except Exception as e:
            notes.append("itunes: " + type(e).__name__)
        if real:
            break
    for t, a, _ in real[:4]:
        plan += [("music", f"{t} {a}")]
    if real:
        plan += [("original_sound", f"{real[0][0]} {real[0][1]}"), ("music", real[0][1])]
    if len(words) > 2:
        plan += [("original_sound", " ".join(words[1:]))]
else:
    plan = [("music", ""), ("original_sound", ""), ("music", "phonk")]
    wish = []                                                # songs.txt: "search words | word the title must contain"
    for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "songs.txt"), encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            wish.append([x.strip() for x in line.split("|")])
raw_sample = None
if hits:
    plan, real = [], []
    tracks = genre_tracks(hits)
    notes.append(f"genre '{QUERY}': {len(hits)} hits, {len(tracks)} usable")
must = {}
if not QUERY:
    for w in wish:
        must[w[0]] = norm(w[-1])
        plan += [("music", w[0]), ("original_sound", w[0])]
for typ, q in plan:
    d = get("ig_audio", audio_type=typ, user_id=UID, **({"search_query": q} if q else {}))
    rows = d.get("audio") or d.get("data") or []
    if isinstance(rows, dict):
        rows = rows.get("audio") or rows.get("data") or []
    if rows and raw_sample is None:
        raw_sample = {k: (v if not str(v).startswith("http") else "<url>") for k, v in rows[0].items()}
    for _ in range(3 if not q else 0):                       # a few more pages of what's trending
        pg = d.get("paging") or {}
        cur = (pg.get("cursors") or {}).get("after") or pg.get("after")
        if not cur:
            break
        d = get("ig_audio", audio_type=typ, user_id=UID, after=cur)
        rows += d.get("audio") or []
    notes.append(f"{typ} '{q}': {len(rows)} sounds")
    for rank, a in enumerate(rows[:8 if QUERY else 100]):
        aid = str(a.get("audio_id") or a.get("id") or "")
        if not aid or (q in must and must[q] not in norm(a.get("title"))):
            continue
        if aid in seen:
            for t in tracks:                                 # already found as trending: just mark it as wanted
                if t["id"] == aid and q in must:
                    t["wish"] = q
            continue
        seen.add(aid)
        t = {"id": aid, "title": a.get("title") or "", "artist": a.get("display_artist") or a.get("ig_username") or "",
             "type": typ, "from": q or "trending", "rank": rank, **({"wish": q} if q in must else {}), "ms": a.get("duration_in_ms")}
        u = a.get("download_url")
        if u:
            try:
                b = beats(u)
                if b:
                    t.update(b)
            except Exception as e:
                t["beat_error"] = type(e).__name__
        elif typ == "music":
            try:
                b = itunes(t["title"], t["artist"])
                if b:
                    b.pop("beats", None)                     # the preview isn't the song's start: tempo only
                    t.update(b)
                time.sleep(0.3 if QUERY else 3)                                # Apple allows about 20 lookups a minute
            except Exception as e:
                t["beat_error"] = type(e).__name__
        tracks.append(t)
XMAS = re.compile(r"christmas|santa|xmas|jingle|noel|let it snow|polar express|nut ?cracker|december|winter|wonderful time|mistletoe|"
                  r"reindeer|snow|holiday|grinch|rudolph|sleigh|\bcarols?\b|frosty|merry|new year|\belf\b|chimney|gift", re.I)
CALM = re.compile(r"funny|shorts|lullaby|kids|nursery|prank|laugh|meditat|original audio|motivat|quote|speech|podcast|piano|ballad", re.I)
HYPE = re.compile(r"phonk|funk|montagem|tiki|drift|doomsday|remix|bass|slowed|sped up", re.I)

PHONK = re.compile(r"brodyaga funk|funk do brazil|montagem feira|slava phonk|goat ?\(brazilian|oma\b.*doomsday|doomsday.*\boma\b", re.I)      # known ones only, no random mashups
NOPE = re.compile(r"playlist|meme|humor|lula|mahadev|shiv|bhandara|allah|jesus|krishna|god\b|suffering|tribu|[\u4e00-\u9fff]", re.I)


def weight(t):
    """Top of Instagram's trending list first; hype (phonk/funk) gets a push; Christmas and calm songs are out."""
    name = f"{t['title']} {t['artist']}"
    if not t.get("good_for") or t["type"] == "music":                                # official songs have no file to listen to: use a checked upload instead
        return 0
    if t.get("good_for") and not t.get("bpm"):
        return 0
    if t.get("mine"):                                        # picked for this page: English hip hop / pop + Brazilian phonk
        return 1.2
    if DESI.search(name) or not any(a in norm(name) for a in CHART):
        return 0
    if XMAS.search(name) or "christmas" in (t.get("genre") or "").lower() or CALM.search(t["title"]) or t.get("genre") in ("Holiday", "Classical", "Children's Music", "Christian", "Easy Listening"):
        return 0
    if not t.get("bpm") and not HYPE.search(name):
        return 0
    if (t.get("ms") or 0) < 12500:
        return 0
    trend, stock = t["from"] == "trending", t["type"] == "music" and "beats" in t
    if stock:                                                # library music nobody knows
        return 0
    if not trend:                                            # searched phonk/funk: fine as variety when it's a real song
        ok = t["type"] == "original_sound" and PHONK.search(t["title"]) and not NOPE.search(t["title"]) and 20000 <= (t.get("ms") or 0) <= 180000
        return 0.9 if ok else 0
    w = 3.0 / (1 + t["rank"] / 15) * min(1.3, 0.4 + t.get("punch", 1.5) / 3)
    if t["type"] == "original_sound":
        w *= 0.6
    return round(w * (1.8 if HYPE.search(name) else 1.0), 3)


CHART = us_artists() if not QUERY else {"-"}
if not QUERY:
    have = {t["id"] for t in tracks}
    hot = [(t["title"], t["artist"]) for t in tracks if t["from"] == "trending" and t["type"] == "music" and any(a in norm(t["artist"]) for a in CHART)
           and not XMAS.search(t["title"] + " " + t["artist"] + " " + (t.get("genre") or "")) and not CALM.search(t["title"])][:20]
    for label, hs, want in (("trending", hot, 12), ("artists", artist_hits(), 30), ("phonk", genre_hits("phonk") + genre_hits("brazilian funk"), 16), ("rap", genre_hits("rap"), 10), ("pop", genre_hits("pop"), 8)):
        got = genre_tracks([h for h in hs if not DESI.search(" ".join(h))], want)
        notes.append(f"{label}: {len(got)}")
        for t in got:
            if t["id"] not in have:
                have.add(t["id"])
                tracks.append(dict(t, mine=label))
for t in tracks:
    t.setdefault("key", norm(re.sub(r"[(\[].*", "", t["title"])))
picks, keys = [], set()
for t in sorted(tracks, key=lambda t: -weight(t)):           # one version per song
    if weight(t) >= 0.5 and t["key"] not in keys:
        keys.add(t["key"])
        picks.append({"id": t["id"], "title": t["title"], "artist": t["artist"], "weight": min(1.5, weight(t)), "key": t["key"],
                      "good_for": t.get("good_for") or 60})
notes.append(f"listened to {tested['checked']}: {tested['late']} started late, {tested['short']} cut out")
out = {"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "query": QUERY, "notes": notes,
       "sample": raw_sample, "picks": picks, "genre": bool(hits), "real": [list(x) for x in (real if QUERY else [])], "tracks": tracks}
name = "search.json" if QUERY else "trending.json"


def gh(*a, inp=None):
    return subprocess.run(["gh", "api", *a], input=inp, capture_output=True, text=True)


cur = gh(f"repos/{REPO}/contents/{name}?ref=car-audio")
body = {"message": "sounds " + out["updated"], "branch": "car-audio",
        "content": base64.b64encode(json.dumps(out, indent=1, ensure_ascii=False).encode()).decode()}
if cur.returncode == 0:
    body["sha"] = json.loads(cur.stdout)["sha"]
r = gh("-X", "PUT", f"repos/{REPO}/contents/{name}", "--input", "-", inp=json.dumps(body))
print(len(tracks), "sounds,", sum("beats" in t for t in tracks), "with beats;", "saved" if r.returncode == 0 else r.stderr[:300])
print("\n".join(notes))
