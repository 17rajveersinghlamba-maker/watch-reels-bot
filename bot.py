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
    # Edge TTS's public endpoint is free to use but may change; this is not an official SLA.
    run(['edge-tts','--voice','en-US-AndrewNeural','--text',text,'--write-media',str(outfile)],timeout=100)

def duration(path):
    return float(run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)],60).stdout.strip())

def ass_time(s):
    s=max(0,float(s)); h=int(s//3600); m=int((s%3600)//60); sec=int(s%60); cs=int((s-int(s))*100)
    return f'{h}:{m:02}:{sec:02}.{cs:02}'

def write_ass(text,secs,path):
    # Captions are centered near lower-middle, large and readable for phone viewing.
    header='''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,Arial,66,&H00FFFFFF,&H0000FFFF,&H00101010,&H88000000,1,0,0,0,100,100,0,0,1,5,2,2,70,70,320,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
'''
    safe=text.replace('\\','\\\\').replace('{','\\{').replace('}','\\}').replace('\n','\\N')
    path.write_text(header+f'Dialogue: 0,{ass_time(0)},{ass_time(secs)},Caption,,0,0,0,,{safe}\n',encoding='utf-8')

def render_scene(image,audio,subtitle,outfile,secs):
    # Crop image to portrait, with slow zoom to add motion; keep narration/caption timing aligned.
    vf=f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.00035,1.06)':d=1:s=1080x1920:fps=30,subtitles={subtitle.as_posix()}"
    run(['ffmpeg','-y','-loop','1','-i',str(image),'-i',str(audio),'-t',f'{secs:.3f}','-vf',vf,'-c:v','libx264','-preset','veryfast','-crf','22','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-shortest',str(outfile)],timeout=180)

def process_story(item,history):
    log.info('Selected fresh story lead: %s',item['title'])
    script=create_script([item])
    if script.get('skip') or len(script.get('scenes',[]))<4: raise RuntimeError('AI skipped story or returned too few scenes: '+str(script.get('reason',''))) 
    scenes=script['scenes'][:7]; storydir=WORK/item['key']; storydir.mkdir(parents=True,exist_ok=True)
    segments=[]; credits=[]; total=0
    for idx,scene in enumerate(scenes,1):
        voice=str(scene.get('voice','')).strip(); query=str(scene.get('visual_query','watchmaking')).strip()
        if not voice: continue
        im=storydir/f'image_{idx}.jpg'; mp3=storydir/f'voice_{idx}.mp3'; ass=storydir/f'caption_{idx}.ass'; mp4=storydir/f'scene_{idx}.mp4'
        credit=commons_image(query,im); credits.append({'query':query,**credit}); tts(voice,mp3); secs=duration(mp3)+0.25; write_ass(voice,secs,ass); render_scene(im,mp3,ass,mp4,secs); segments.append(mp4); total+=secs
    if len(segments)<4: raise RuntimeError('Could not produce enough scene segments')
    listfile=storydir/'concat.txt'; listfile.write_text(''.join("file '"+p.as_posix().replace("'","'\\''")+"'\n" for p in segments),encoding='utf-8')
    slug=re.sub(r'[^a-zA-Z0-9-]+','-',script.get('title','watch-story')).strip('-').lower()[:55]
    out=REELS/f'{datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")}-{slug}.mp4'
    run(['ffmpeg','-y','-f','concat','-safe','0','-i',str(listfile),'-c','copy','-movflags','+faststart',str(out)],timeout=240)
    caption=script.get('caption','')
    # Save accompanying metadata for attribution and the research trail.
    meta={'story_title':script.get('title'),'caption':caption,'article_lead':item,'sources':script.get('sources',[]),'visual_credits':credits,'created_utc':datetime.now(timezone.utc).isoformat(),'video_file':out.name}
    out.with_suffix('.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding='utf-8')
    history['stories'][item['key']]={'title':item['title'],'status':'rendered','created_utc':meta['created_utc'],'output':out.name,'sources':meta['sources']}
    history['clips'].append({'story_key':item['key'],'title':script.get('title'),'file':out.name,'created_utc':meta['created_utc']})
    log.info('REEL CREATED: %s | %.1fs | scenes=%d',out,total,len(segments))
    log.info('SOCIAL CAPTION: %s',caption)
    return out

def main():
    WORK.mkdir(exist_ok=True); REELS.mkdir(exist_ok=True)
    if not KEY: raise SystemExit('Missing GEMINI_KEY GitHub secret.')
    for program,args in [('ffmpeg',['-version']),('ffprobe',['-version']),('edge-tts',['--help'])]:
        run([program,*args],timeout=30)
    hist=history_load(); candidates=collect_candidates(hist)
    if not candidates: log.warning('No new watch news leads found in the RSS feeds this run.'); atomic_save(HISTORY,hist); return
    count=0
    for item in candidates:
        if count>=MAX_STORIES: break
        try:
            process_story(item,hist); count+=1; atomic_save(HISTORY,hist)
        except Exception as e:
            log.exception('Story failed: %s | %s',item['title'],e)
            hist['stories'][item['key']]={'title':item['title'],'status':'failed','error':str(e)[:900],'checked_utc':datetime.now(timezone.utc).isoformat()}
            # Avoid permanently blacklisting failures: failed keys are removed from history on next run.
            atomic_save(HISTORY,hist)
    log.info('Finished run: %d new reels made.',count)

if __name__=='__main__': main()
