import json, os, time, urllib.error, urllib.parse, urllib.request
UID, TOK, G = os.environ["IG_USER_ID"].strip(), os.environ["IG_TOKEN"].strip().strip('"'), os.environ["GRAPH"]
def call(m, path, **p):
    p["access_token"] = TOK
    d = urllib.parse.urlencode(p).encode()
    try:
        r = urllib.request.Request(f"{G}/{path}" + ("" if m == "POST" else "?" + d.decode()), data=d if m == "POST" else None, method=m)
        return json.load(urllib.request.urlopen(r, timeout=90))
    except urllib.error.HTTPError as e:
        return {"ERR": e.read().decode()[:400].replace(TOK, "***")}
out = []
songs = ["Murder In My Mind Kordhell", "Close Eyes DVRST", "Metamorphosis INTERWORLD", "Rapture INTERWORLD", "Sahara Hensonn",
         "Montagem", "Brazilian phonk", "Funk do Bounce", "Next! NCTS", "Tokyo Drift Teriyaki Boyz", "Memory Reboot VOJ Narvent",
         "Gangsta's Paradise", "After Dark Mr.Kitty", "Back In Black", "Shadow Lady Portwave", "Fainted Narvent"]
first = None
for s in songs:
    a = call("GET", "ig_audio", audio_type="music", user_id=UID, search_query=s)
    if "ERR" in a: out.append([s, a["ERR"]]); continue
    rows = a.get("audio", [])
    out.append([s] + [f"{r.get('title')} | {r.get('display_artist')} | dl={'Y' if r.get('download_url') else 'n'} | {urllib.parse.urlparse(r.get('on_platform_audio_preview_link') or '').netloc}{urllib.parse.urlparse(r.get('on_platform_audio_preview_link') or '').path[:30]}" for r in rows[:4]])
    if s == "Back In Black" and rows: first = rows[0]["audio_id"]
v = os.environ["TEST_URL"]
if first:
    c = call("POST", f"{UID}/media", media_type="REELS", video_url=v, caption="test", audio_configuration=json.dumps({"audio_id": first, "audio_volume": 100, "video_volume": 1}))
    out.append(["container", str(c)])
    if "id" in c:
        for _ in range(20):
            st = call("GET", c["id"], fields="status_code,status")
            if st.get("status_code") != "IN_PROGRESS": break
            time.sleep(6)
        out.append(["container status (not published)", str(st)])
json.dump(out, open("probe.json", "w"), indent=1, ensure_ascii=False)
