# THE CHRONO ARCHIVE — AUTONOMOUS DOCUMENTARY BOT
# Replace your entire bot.py with this file.
# Requires: requests, pillow, numpy, edge-tts, ffmpeg
# Uses existing GitHub secrets. No paid services required.

import os, re, json, random, time, math, asyncio, subprocess, io
import requests
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import edge_tts

# ---------------- CONFIG ----------------

IG_ID = os.getenv("IG_USER_ID", "")
IG_TOKEN = os.getenv("IG_TOKEN", "")
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "")
GEMINI_KEY = os.getenv("GEMINI_KEY", "")
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "")
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0")

BRAND = "THE CHRONO ARCHIVE"
WIDTH, HEIGHT, FPS = 1080, 1920, 30
VOICE = os.getenv("VOICE_NAME", "en-US-GuyNeural")
STATE_FILE = "episode_history.json"

TOPICS = [
    "How the tourbillon was invented and what problem it tried to solve",
    "How the chronograph actually works inside a watch",
    "Why Rolex watches became a cultural phenomenon",
    "The strange history of the quartz crisis",
    "How the first wristwatches came to exist",
    "Why the moonwatch went to the Moon",
    "How a minute repeater makes sound mechanically",
    "The story behind the perpetual calendar",
    "Why some watches have a jumping hour",
    "The weirdest watch inventions in history",
    "How a mechanical watch escapes winding down",
    "The story behind the first automatic wristwatch",
    "Why watchmakers use jewels inside movements",
    "How a watch can survive underwater pressure",
    "The history of the world's thinnest watches",
    "Why a mechanical watch ticks instead of sweeping",
    "The story of the famous Paul Newman Daytona",
    "How the balance wheel keeps time",
    "Why watch movements have so many tiny gears",
    "The most unusual watch complications ever made",
    "How the GMT complication was created for pilots",
    "Why the escapement is the heart of a mechanical watch",
    "The history of the Jaeger-LeCoultre Reverso",
    "How the first digital watches changed everything",
    "The strange reason some watches have left-handed crowns",
    "What actually happens when you wind a watch",
    "Why some luxury watches cost more than houses",
    "The history of Breguet and the tourbillon",
    "How the Swiss watch industry nearly disappeared",
    "The difference between hacking seconds and regular seconds",
]

# ---------------- UTILITIES ----------------

def log(s):
    print(s, flush=True)

def run(cmd):
    subprocess.run(cmd, check=True)

def ffprobe_duration(path):
    return float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ]).decode().strip())

def history():
    try:
        return json.load(open(STATE_FILE))
    except Exception:
        return {"topics": [], "episodes": 0}

def save_history(h):
    with open(STATE_FILE, "w") as f:
        json.dump(h, f, indent=2)

def clean_text(s):
    return re.sub(r"\s+", " ", str(s)).strip()

def get_font(size):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

# ---------------- AUTONOMOUS RESEARCH ----------------

def pick_topic():
    h = history()
    old = set(h.get("topics", []))
    choices = [t for t in TOPICS if t not in old]
    if not choices:
        h["topics"] = []
        choices = TOPICS[:]
    topic = random.choice(choices)
    return topic

def wikipedia_research(topic):
    """Search Wikipedia and retrieve summaries for background."""
    out = []
    try:
        search = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action":"query","list":"search","srsearch":topic,
                   "format":"json","srlimit":5},
            timeout=20
        ).json()
        for item in search["query"]["search"][:4]:
            title = item["title"]
            page = requests.get(
                "https://en.wikipedia.org/api.php",
                params={"action":"query","prop":"extracts",
                        "explaintext":1,"exintro":1,"titles":title,
                        "format":"json"},
                timeout=20
            ).json()
            pages = page.get("query",{}).get("pages",{})
            for p in pages.values():
                extract = p.get("extract","")
                if extract:
                    out.append({"title":title,"text":extract[:3500],
                               "url":"https://en.wikipedia.org/wiki/"+title.replace(" ","_")})
    except Exception as e:
        log("Research fallback: "+str(e))
    return out

def script_prompt(topic, research):
    facts = "\n\n".join(
        f"SOURCE: {r['title']}\nURL: {r['url']}\n{r['text']}"
        for r in research
    )
    return f"""
You are a witty, brilliant watch-documentary storyteller for THE CHRONO ARCHIVE.
Create a genuinely entertaining mini documentary about: {topic}

RESEARCH:
{facts[:14000]}

Requirements:
- Write 7 scenes, approximately 45-65 seconds total.
- Narration should sound like a real enthusiast telling a friend a fascinating story.
- Conversational, natural, confident, slightly cheeky, warm and smart.
- Include occasional genuinely funny observations, dry humor, unexpected comparisons,
  personality and memorable turns of phrase. Do NOT force jokes.
- Explain the story, the problem, how it works, why it matters, and a payoff.
- No random watch facts. Each scene continues the same story.
- Start with a compelling hook. No greetings, no channel intro.
- Explain technical terms in normal human language.
- Do not invent facts, quotations, dates or historical details.
- Use research as grounding. If a claim is uncertain, leave it out.
- Visuals should change meaningfully from scene to scene.
- Scenes should specify a visual image/footage search phrase.
- Scenes should include optional sound effect instructions.

Return JSON ONLY:
{{
 "title":"short intriguing title",
 "caption":"natural Instagram caption",
 "scenes":[
   {{
    "narration":"spoken dialogue, natural and funny where appropriate",
    "visual_query":"specific image or footage search phrase",
    "screen_text":"short readable phrase",
    "visual_type":"footage or illustration",
    "sound":"sound effect description"
   }}
 ]
}}
"""

def call_gemini(prompt):
    if not GEMINI_KEY:
        return None
    models = [
        "gemini-2.5-flash",
        "gemini-2.0-flash"
    ]
    for model in models:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={"contents":[{"parts":[{"text":prompt}]}],
                      "generationConfig":{"temperature":0.9,"responseMimeType":"application/json"}},
                timeout=90
            )
            if not r.ok:
                log(f"Gemini {model}: HTTP {r.status_code}")
                continue
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(txt)
        except Exception as e:
            log(f"Gemini retry: {e}")
    return None

def call_github_models(prompt):
    if not GH_TOKEN:
        return None
    try:
        r = requests.post(
            "https://models.github.ai/inference/chat/completions",
            headers={"Authorization":"Bearer "+GH_TOKEN},
            json={
                "model":"openai/gpt-4o-mini",
                "messages":[{"role":"user","content":prompt}],
                "temperature":0.9
            },
            timeout=90
        )
        if r.ok:
            text = r.json()["choices"][0]["message"]["content"]
            text = re.sub(r"```(?:json)?|```","",text).strip()
            return json.loads(text[text.find("{"):text.rfind("}")+1])
    except Exception as e:
        log("GitHub Models fallback: "+str(e))
    return None

def make_episode():
    topic = pick_topic()
    log("Today's documentary: "+topic)
    research = wikipedia_research(topic)
    log(f"Research sources found: {len(research)}")
    prompt = script_prompt(topic,research)
    ep = call_gemini(prompt)
    if not ep:
        ep = call_github_models(prompt)
    if not ep or len(ep.get("scenes",[])) < 4:
        ep = fallback_episode(topic)
    ep["topic"] = topic
    ep["research"] = research
    return ep

def fallback_episode(topic):
    # Non-empty fallback script when AI services are unavailable.
    return {
        "title":topic[:65],
        "caption":"A little watch history, a little engineering, and one very strange idea.",
        "scenes":[
            {"narration":f"Here's the weird thing about {topic.lower()}. The story is a lot more interesting than the watch nerds make it sound.",
             "visual_query":"watchmaking workshop macro","screen_text":"THE STORY BEHIND IT","sound":"cinematic hit"},
            {"narration":"Because this wasn't invented just to look impressive. Somebody had a problem, and the solution got wonderfully complicated.",
             "visual_query":"watchmaker tools working close up","screen_text":"A PROBLEM TO SOLVE","sound":"metallic clicks"},
            {"narration":"Imagine trying to solve that with gears smaller than your fingernail. And no, you can't just Google the answer in eighteen hundred and something.",
             "visual_query":"mechanical watch gears macro","screen_text":"NO GOOGLE. JUST GEARS.","sound":"gear clack"},
            {"narration":"The clever part is how all these tiny pieces work together. It's basically engineering with absolutely no room for a bad day.",
             "visual_query":"watch movement macro rotating","screen_text":"ENGINEERING, MINIATURIZED","sound":"clock tick"},
            {"narration":"And that's why the idea still matters. Not because it's practical every second, but because somebody looked at a problem and refused to make a boring solution.",
             "visual_query":"luxury mechanical watch macro","screen_text":"THAT'S WATCHMAKING","sound":"cinematic ending"}
        ]
    }

# ---------------- VISUAL SOURCES ----------------

def pixabay_video(query, index):
    if not PIXABAY_KEY:
        return None
    try:
        r=requests.get("https://pixabay.com/api/videos/",
            params={"key":PIXABAY_KEY,"q":query,"per_page":15,"safesearch":"true"},
            timeout=25)
        if not r.ok:
            log(f"Pixabay video HTTP {r.status_code}")
            return None
        hits=r.json().get("hits",[])
        random.shuffle(hits)
        for hit in hits:
            videos=hit.get("videos",{})
            for quality in ["medium","large","small"]:
                url=videos.get(quality,{}).get("url")
                if not url: continue
                try:
                    v=requests.get(url,timeout=60)
                    if v.ok and len(v.content)>80000:
                        path=f"clip_{index}.mp4"
                        open(path,"wb").write(v.content)
                        return path
                except Exception:
                    pass
    except Exception as e:
        log("Pixabay video error: "+str(e))
    return None

def pixabay_photo(query,index):
    if not PIXABAY_KEY:
        return None
    try:
        r=requests.get("https://pixabay.com/api/",
            params={"key":PIXABAY_KEY,"q":query,"image_type":"photo",
                   "per_page":20,"safesearch":"true"},
            timeout=25)
        if r.ok:
            hits=r.json().get("hits",[])
            random.shuffle(hits)
            for hit in hits:
                url=hit.get("largeImageURL") or hit.get("webformatURL")
                if url:
                    p=requests.get(url,timeout=40)
                    if p.ok and len(p.content)>20000:
                        return Image.open(io.BytesIO(p.content)).convert("RGB")
    except Exception as e:
        log("Pixabay image error: "+str(e))
    return None

def commons_photo(query,index):
    """Wikimedia Commons free-use search fallback."""
    try:
        r=requests.get("https://commons.wikimedia.org/w/api.php",
            params={"action":"query","generator":"search","gsrsearch":query,
                   "gsrnamespace":6,"gsrlimit":10,"prop":"imageinfo",
                   "iiprop":"url","iiurlwidth":1200,"format":"json"},
            headers={"User-Agent":"ChronoArchiveBot/1.0 (documentary project)"},
            timeout=30)
        pages=r.json().get("query",{}).get("pages",{})
        items=list(pages.values())
        random.shuffle(items)
        for item in items:
            info=item.get("imageinfo",[])
            if not info: continue
            url=info[0].get("thumburl") or info[0].get("url")
            if not url: continue
            p=requests.get(url,timeout=40)
            if p.ok and len(p.content)>15000:
                return Image.open(io.BytesIO(p.content)).convert("RGB")
    except Exception as e:
        log("Commons fallback: "+str(e))
    return None

def generated_image(query,index):
    """Try a free image endpoint when photo searches fail; not guaranteed."""
    try:
        prompt=requests.utils.quote(
            "cinematic realistic macro photograph, luxury watchmaking, "+query+
            ", black background, dramatic warm lighting, ultra detailed, vertical composition"
        )
        url=f"https://image.pollinations.ai/prompt/{prompt}?width=1080&height=1920&seed={random.randint(1,999999)}&nologo=true"
        r=requests.get(url,timeout=90)
        if r.ok and len(r.content)>30000:
            return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as e:
        log("Image generation fallback: "+str(e))
    return None

def get_visual(scene,index):
    query=scene.get("visual_query","watch mechanism macro")
    log(f"Visual {index+1}: {query}")
    clip=pixabay_video(query,index)
    if clip:
        return {"video":clip,"image":None}
    photo=pixabay_photo(query,index)
    if photo:
        return {"video":None,"image":photo}
    photo=commons_photo(query,index)
    if photo:
        return {"video":None,"image":photo}
    photo=generated_image(query,index)
    if photo:
        return {"video":None,"image":photo}
    # Final local generated background. Never leave an empty scene.
    return {"video":None,"image":fallback_art(scene,index)}

# ---------------- ORIGINAL GENERATED ART ----------------

def fallback_art(scene,index):
    im=Image.new("RGB",(WIDTH,HEIGHT),(10,10,14))
    d=ImageDraw.Draw(im)
    for y in range(HEIGHT):
        shade=int(14+y*0.012)
        d.line((0,y,WIDTH,y),fill=(shade,shade//2,shade//3))
    # Decorative mechanical circles/gear-like rings
    cx,cy=WIDTH//2,HEIGHT//2
    for radius in [130,200,280,360]:
        d.ellipse((cx-radius,cy-radius,cx+radius,cy+radius),
                 outline=(110,75,35),width=4)
    for a in range(0,360,15):
        rad=math.radians(a)
        x1=cx+int(300*math.cos(rad))
        y1=cy+int(300*math.sin(rad))
        x2=cx+int(350*math.cos(rad))
        y2=cy+int(350*math.sin(rad))
        d.line((x1,y1,x2,y2),fill=(150,105,48),width=8)
    d.ellipse((cx-65,cy-65,cx+65,cy+65),outline=(190,140,65),width=5)
    d.line((cx,cy,cx+120,cy-80),fill=(210,165,90),width=5)
    d.line((cx,cy,cx-80,cy+140),fill=(210,165,90),width=5)
    return im

# ---------------- NARRATION + AUDIO ----------------

async def tts_one(text,path):
    communicate=edge_tts.Communicate(text,VOICE,rate="+4%")
    await communicate.save(path)

def build_voice(ep):
    paths=[]
    for i,scene in enumerate(ep["scenes"]):
        p=f"speech_{i}.mp3"
        log(f"Writing narration {i+1}/{len(ep['scenes'])}")
        asyncio.run(tts_one(scene["narration"],p))
        paths.append(p)
    inputs=[]
    cmd=["ffmpeg","-y"]
    for p in paths:
        cmd += ["-i",p]
        inputs.append(f"[{len(inputs)}:a]")
    filt="".join(inputs)+f"concat=n={len(paths)}:v=0:a=1[aout]"
    cmd += ["-filter_complex",filt,"-map","[aout]","-c:a","libmp3lame",
            "-b:a","192k","narration.mp3"]
    run(cmd)
    return paths

def make_soundbed(seconds):
    """Original synthesized ambience, not a copyrighted track."""
    rate=44100
    n=int(seconds*rate)
    t=np.arange(n)/rate
    # Low soft drone + gentle pulsing clock-like texture
    low=0.055*np.sin(2*np.pi*55*t)+0.028*np.sin(2*np.pi*82*t)
    pulse=(np.sin(2*np.pi*0.22*t)**2)*0.025
    tick=np.zeros(n)
    for sec in np.arange(0,seconds,0.72):
        i=int(sec*rate)
        if i<n:
            length=min(int(rate*0.04),n-i)
            tick[i:i+length]+=0.09*np.exp(-np.arange(length)/400)*np.sin(2*np.pi*1200*np.arange(length)/rate)
    audio=np.clip(low+pulse+tick,-0.4,0.4)
    pcm=(audio*32767).astype(np.int16)
    with wave.open("ambience.wav","wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm.tobytes())

# ---------------- VIDEO CREATION ----------------

def prepare_image(image,scene,index):
    image=ImageOps.fit(image,(WIDTH,HEIGHT))
    image=image.filter(ImageFilter.GaussianBlur(0.3))
    overlay=Image.new("RGB",(WIDTH,HEIGHT),(0,0,0))
    image=Image.blend(image,overlay,0.22)
    d=ImageDraw.Draw(image)
    # Cinematic title overlay
    d.rectangle((65,130,1015,138),fill=(190,140,55))
    label=clean_text(scene.get("screen_text","")).upper()[:45]
    f=get_font(66)
    while f.getlength(label)>930 and f.size>38:
        f=get_font(f.size-4)
    d.text((WIDTH//2,1450),label,font=f,fill=(240,198,112),
           anchor="mm",stroke_width=4,stroke_fill=(0,0,0))
    d.text((70,175),BRAND,font=get_font(30),fill=(205,164,87))
    d.rectangle((65,1600,1015,1608),fill=(160,112,40))
    return image

def video_from_image(image_path,duration,out):
    # slow cinematic zoom, slight movement
    run(["ffmpeg","-y","-loop","1","-i",image_path,
         "-vf",f"scale=1200:2133,zoompan=z='min(zoom+0.0005,1.12)':d={int(duration*FPS)}:x='iw/2-(iw/zoom/2)+sin(on/35)*15':y='ih/2-(ih/zoom/2)':s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p",
         "-t",str(duration),"-r",str(FPS),"-an",
         "-c:v","libx264","-preset","veryfast","-crf","21",out])

def video_from_clip(clip,duration,out):
    run(["ffmpeg","-y","-stream_loop","-1","-i",clip,
         "-vf",f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p",
         "-t",str(duration),"-an","-c:v","libx264","-preset","veryfast","-crf","21",out])

def assemble(ep,visuals,voice_paths):
    durations=[ffprobe_duration(p) for p in voice_paths]
    parts=[]
    for i,scene in enumerate(ep["scenes"]):
        p=f"scene_{i}.mp4"
        visual=visuals[i]
        if visual["video"]:
            video_from_clip(visual["video"],durations[i],p)
        else:
            img=prepare_image(visual["image"],scene,i)
            img_path=f"scene_{i}.jpg"
            img.save(img_path,quality=94)
            video_from_image(img_path,durations[i],p)
        parts.append(p)
    with open("concat.txt","w") as f:
        for p in parts:
            f.write(f"file '{os.path.abspath(p)}'\n")
    run(["ffmpeg","-y","-f","concat","-safe","0","-i","concat.txt",
         "-c","copy","-an","video_only.mp4"])
    total=sum(durations)
    make_soundbed(total)
    # Narration plus original generated ambience. Keep ambience quiet.
    run(["ffmpeg","-y","-i","video_only.mp4","-i","narration.mp3","-i","ambience.wav",
         "-filter_complex","[1:a]volume=1.0[voice];[2:a]volume=0.15[bg];[voice][bg]amix=inputs=2:duration=first:dropout_transition=2[a]",
         "-map","0:v","-map","[a]","-c:v","copy","-c:a","aac","-b:a","192k",
         "-shortest","-movflags","+faststart","reel.mp4"])
    return total

```python
# ---------------- INSTAGRAM PUBLISHING ----------------

def publish_reel(path,caption):
    base=f"https://graph.facebook.com/{GRAPH_VERSION}"
    log("Creating Instagram publishing container...")
    r=requests.post(f"{base}/{IG_ID}/media",data={
        "media_type":"REELS",
        "upload_type":"resumable",
        "caption":caption,
        "share_to_feed":"true",
        "access_token":IG_TOKEN
    },timeout=60)
    try:
        data=r.json()
    except Exception:
        raise RuntimeError("Instagram container response invalid: "+r.text[:500])
    if not r.ok or not data.get("id"):
        raise RuntimeError(f"Instagram container error: {data}")
    cid=data["id"]
    uri=data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{cid}"
    size=os.path.getsize(path)
    log(f"Uploading {size/1024/1024:.2f} MB...")
    with open(path,"rb") as f:
        u=requests.post(uri,headers={
            "Authorization":"OAuth "+IG_TOKEN,
            "offset":"0",
            "file_size":str(size),
            "Content-Type":"application/octet-stream"
        },data=f,timeout=300)
    if not u.ok:
        raise RuntimeError(f"Instagram upload failed: {u.status_code} {u.text[:500]}")
    log("Waiting for Instagram video processing...")
    deadline=time.time()+300
    while time.time()<deadline:
        time.sleep(8)
        s=requests.get(f"{base}/{cid}",params={
            "fields":"status_code,status",
            "access_token":IG_TOKEN
        },timeout=30)
        status=s.json()
        if not s.ok or "error" in status:
            raise RuntimeError(f"Instagram status failed: {status}")
        code=status.get("status_code")
        log(f"Processing: {code}")
        if code=="FINISHED":
            break
        if code in ("ERROR","EXPIRED"):
            raise RuntimeError(f"Video processing error: {status}")
    else:
        raise TimeoutError("Instagram video processing timed out")
    p=requests.post(f"{base}/{IG_ID}/media_publish",
        data={"creation_id":cid,"access_token":IG_TOKEN},timeout=60)
    result=p.json()
    if not p.ok or not result.get("id"):
        raise RuntimeError(f"Instagram publish error: {result}")
    log("REEL POSTED! ID: "+str(result["id"]))

# ---------------- MAIN ----------------

def main():
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN secret.")

    log("="*55)
    log("THE CHRONO ARCHIVE — DOCUMENTARY FACTORY")
    log("="*55)

    ep=make_episode()
    log("TITLE: "+ep.get("title","Untitled"))
    log("SCENES: "+str(len(ep["scenes"])))

    # Research metadata saved locally for the episode
    with open("episode_research.json","w") as f:
        json.dump({
            "topic":ep["topic"],
            "title":ep.get("title"),
            "sources":[{"title":r["title"],"url":r["url"]} for r in ep.get("research",[])],
            "script":ep["scenes"]
        },f,indent=2)

    # Retrieve every visual before rendering.
    visuals=[]
    for i,scene in enumerate(ep["scenes"]):
        visuals.append(get_visual(scene,i))

    # Natural AI voice, individual scene timing
    voice_paths=build_voice(ep)

    log("Rendering scenes...")
    total=assemble(ep,visuals,voice_paths)

    log(f"Finished Reel: {total:.1f} seconds")

    h=history()
    h["topics"].append(ep["topic"])
    h["topics"]=h["topics"][-100:]
    h["episodes"]=h.get("episodes",0)+1
    save_history(h)

    sources=""
    if ep.get("research"):
        sources="\n\nSources used for research:\n"
        sources+="\n".join(r["url"] for r in ep["research"][:4])

    caption=(
        f"{ep.get('caption','')}\n\n"
        f"{BRAND}\n"
        "#watches #watchmaking #horology #watchhistory #mechanicalwatches"
        f"{sources}"
    )
    publish_reel("reel.mp4",caption)

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        log("FATAL: "+str(e))
        raise
