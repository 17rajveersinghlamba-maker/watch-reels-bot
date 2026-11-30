#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — research-first watch culture Reel generator.
Uses Google News RSS for story leads, Gemini for sourced scripting, Wikimedia Commons
for topic-specific freely licensed stills, Edge TTS for narration, and FFmpeg for
vertical rendering. Verify rights/attribution for each Commons asset before reuse.
"""
import os, re, json, time, random, logging, subprocess, hashlib, textwrap, xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote
import requests

ROOT=Path(__file__).resolve().parent
WORK=ROOT/'work'; REELS=ROOT/'reels'; HISTORY=ROOT/'history.json'
KEY=os.getenv('GEMINI_KEY','').strip(); MODEL=os.getenv('GEMINI_MODEL','gemini-2.5-flash-lite')
NEWS_QUERIES=[
 'luxury watches watch industry news', 'watches controversy collector watch market',
 'Rolex watch news', 'watchmaking new release story', 'vintage watch auction record'
]
MAX_STORIES=int(os.getenv('MAX_STORIES_PER_RUN','1'))
WIDTH,HEIGHT=1080,1920
S=requests.Session(); S.headers.update({'User-Agent':'ChronoArchiveBot/1.0 (story research; contact via repository)'})
logging.basicConfig(level=logging.INFO,format='%(asctime)s [%(levelname)s] %(message)s'); log=logging.getLogger('chrono')

def run(cmd,timeout=300):
    log.info('RUN: %s',' '.join(str(x) for x in cmd))
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    if p.returncode: raise RuntimeError(p.stderr[-3500:] or p.stdout[-3500:])
    return p

def atomic_save(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8'); tmp.replace(path)

def history_load():
    try: data=json.loads(HISTORY.read_text(encoding='utf-8'))
    except Exception: data={}
    data.setdefault('videos',{}); data.setdefault('clips',[]); data.setdefault('stories',{})
    return data

def get_rss_items(query):
    url='https://news.google.com/rss/search?q='+quote(query+' when:14d')+'&hl=en-CA&gl=CA&ceid=CA:en'
    r=S.get(url,timeout=35); r.raise_for_status()
    root=ET.fromstring(r.content); items=[]
    for e in root.findall('.//item'):
        title=(e.findtext('title') or '').strip(); link=(e.findtext('link') or '').strip(); desc=re.sub('<[^>]+>',' ',e.findtext('description') or '').strip()
        pub=(e.findtext('pubDate') or '').strip()
        if title and link: items.append({'title':title,'url':link,'summary':desc[:900],'published':pub})
    return items

def collect_candidates(history):
    gathered=[]
    for q in NEWS_QUERIES:
        try:
            rows=get_rss_items(q); log.info('News search %r: %d results',q,len(rows)); gathered.extend(rows)
        except Exception as e: log.warning('RSS query failed: %s',e)
    seen=set(); unique=[]
    for item in gathered:
        key=hashlib.sha256(item['url'].encode()).hexdigest()[:18]
        if key in seen or history.get('stories',{}).get(key,{}).get('status') == 'rendered': continue
        seen.add(key); item['key']=key; unique.append(item)
    unique.sort(key=lambda x:x.get('published',''),reverse=True)
    return unique[:18]

def gemini(prompt,temperature=0.8):
    url=f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent'
    payload={'contents':[{'parts':[{'text':prompt}]}], 'generationConfig':{'temperature':temperature,'responseMimeType':'application/json'}}
    r=S.post(url,params={'key':KEY},json=payload,timeout=100)
    if not r.ok: raise RuntimeError(f'Gemini {r.status_code}: {r.text[:1000]}')
    data=r.json(); text=''.join(p.get('text','') for p in data.get('candidates',[{}])[0].get('content',{}).get('parts',[])).strip()
    text=re.sub(r'^```(?:json)?\s*','',text,flags=re.I); text=re.sub(r'\s*```$','',text)
    return json.loads(text)

STORY_PROMPT='''You are a clever, well-researched watch culture documentary writer for THE CHRONO ARCHIVE. Using ONLY the supplied article titles, descriptions, and URLs, choose one story that is specific, interesting, and recent. Don't invent facts, dates, prices, quotes, motives, or context. If the supplied evidence is too thin to support a story, return {"skip":true,"reason":"..."}. Make a vertical reel script around 45-65 seconds, lively and conversational with dry humor, sharp analogies, an occasional joke, but not fake quotes or mean personal attacks. Avoid generic openings like "In the world of watches". Start with a strong hook. Include 5-7 scenes, each with 1-2 short spoken sentences and an image search query that concretely represents that scene (named model/brand/person/event/object where possible). End with a real viewer question, not a follow request. Provide title and a compact social caption. Return JSON only:
{"skip":false,"title":"...","caption":"...","scenes":[{"voice":"...","visual_query":"..."}],"sources":[{"title":"...","url":"..."}]}
Each scene voice should be brief enough to fit on screen captions. The total script should target 45-65 seconds. The sources must be selected from the supplied list, and URLs must match exactly.
'''

def create_script(candidates):
    prompt=STORY_PROMPT+'\nARTICLE LEADS (treat descriptions as unverified snippets; cite only what they support):\n'+json.dumps(candidates,ensure_ascii=False,indent=2)
    return gemini(prompt,0.85)

def commons_image(query,outpath):
    api='https://commons.wikimedia.org/w/api.php'
    params={'action':'query','format':'json','generator':'search','gsrsearch':'filetype:bitmap '+query,'gsrnamespace':6,'gsrlimit':12,'prop':'imageinfo','iiprop':'url|extmetadata','iiurlwidth':1200}
    r=S.get(api,params=params,timeout=35); r.raise_for_status(); pages=r.json().get('query',{}).get('pages',{})
    choices=[]
    for p in pages.values():
        info=(p.get('imageinfo') or [{}])[0]; thumb=info.get('thumburl') or info.get('url'); meta=info.get('extmetadata') or {}
        lic=(meta.get('LicenseShortName',{}).get('value') or '').strip(); artist=(meta.get('Artist',{}).get('value') or '').strip(); title=p.get('title','')
        if thumb and lic: choices.append({'url':thumb,'title':title,'license':lic,'artist':re.sub('<[^>]+>',' ',artist)[:250]})
    if not choices: raise RuntimeError('No Wikimedia Commons image results with license metadata for query: '+query)
    choice=random.choice(choices[:min(7,len(choices))]); img=S.get(choice['url'],timeout=40); img.raise_for_status()
    if len(img.content)<15000: raise RuntimeError('Image file too small')
    outpath.write_bytes(img.content); return choice

def tts(text,outfile):
