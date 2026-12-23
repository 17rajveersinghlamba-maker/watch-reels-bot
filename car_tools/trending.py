"""Asks Instagram's official Audio API which sounds are trending, works out each one's beat, and saves a small list
(ids, names, beat times). No music is stored: clips are read in memory to find the beat, then dropped."""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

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


def beats(url, seconds=22.0):
    sr, hop, n = 22050, 256, 1024
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
    pcm = subprocess.run([FF, "-v", "error", "-i", "pipe:0", "-t", str(seconds + 2), "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], input=raw, capture_output=True).stdout
    x = np.frombuffer(pcm, np.float32)
    if len(x) < sr * 5:
        return None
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
    return {"bpm": round(float(bpm), 1), "punch": round(float(sc), 2), "loud": round(float(e[:24].mean()), 3),
            "beats": [round(float(b), 3) for b in bt if 0.1 < b < seconds]}


tracks, seen = [], set()
if QUERY:
    plan = [("music", QUERY), ("original_sound", QUERY)]
else:
    plan = [("music", ""), ("original_sound", ""), ("music", "phonk"), ("music", "car edit"), ("music", "drift phonk")]
raw_sample = None
for typ, q in plan:
    d = get("ig_audio", audio_type=typ, user_id=UID, **({"search_query": q} if q else {}))
    rows = d.get("audio") or d.get("data") or []
    if isinstance(rows, dict):
        rows = rows.get("audio") or rows.get("data") or []
    if rows and raw_sample is None:
        raw_sample = {k: (v if not str(v).startswith("http") else "<url>") for k, v in rows[0].items()}
    notes.append(f"{typ} '{q}': {len(rows)} sounds, keys {list(d)[:5]}")
    for rank, a in enumerate(rows[:25]):
        aid = str(a.get("audio_id") or a.get("id") or "")
        if not aid or aid in seen:
            continue
        seen.add(aid)
        t = {"id": aid, "title": a.get("title") or "", "artist": a.get("display_artist") or a.get("ig_username") or "",
             "type": typ, "from": q or "trending", "rank": rank, "ms": a.get("duration_in_ms")}
        u = a.get("download_url")
        if u:
            try:
                b = beats(u)
                if b:
                    t.update(b)
            except Exception as e:
                t["beat_error"] = type(e).__name__
        tracks.append(t)
out = {"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "query": QUERY, "notes": notes,
       "sample": raw_sample, "tracks": tracks}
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
