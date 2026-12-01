"""viral.py - add-on for bot.py (THE CHRONO ARCHIVE). Only adds, never removes.

Install: keep this file next to bot.py with ONE line directly above
`if __name__ == "__main__":` at the bottom of bot.py:

    import viral; viral.install(globals())

VOICE_STYLE options: shuffle (random each reel), viral, convo (two friends
talking), meme (+ MEME_FLAVOR: shuffle/confused/hype/roast/unhinged),
parable (relatable comic/parable watch storytelling),
ai (self-aware AI comedian: the narrator admits it is a robot and jokes about it),
standard / human (original bot behaviour, untouched).

Also: plain-language hooks for normal people, big on-screen hook text,
episode number in the brand line, caption with question + share line +
hashtags, clean studio cutouts for white-background shots, punch-in on
repeated photos, viral-leaning story picking, fewer vision-judge calls.
"""

import logging
import os
import random
import re
import time
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

W, H = 1080, 1920

S = {"hook": "", "ass_n": 0, "tts_n": 0, "seen": {}, "speakers": [],
     "style": "viral", "ep": 0, "pool": [], "bk": 0, "flavor": "", "article": None}

BRAND_TAGS = {
    "Rolex": "#rolex", "Omega": "#omega", "Patek Philippe": "#patekphilippe",
    "Audemars Piguet": "#audemarspiguet", "Tudor": "#tudor",
    "Seiko": "#seiko", "Grand Seiko": "#grandseiko", "Cartier": "#cartier",
    "Breitling": "#breitling", "IWC": "#iwc", "Jaeger-LeCoultre": "#jlc",
    "Vacheron Constantin": "#vacheronconstantin", "Longines": "#longines",
    "TAG Heuer": "#tagheuer", "Heuer": "#heuer", "Zenith": "#zenith",
    "Panerai": "#panerai", "Hamilton": "#hamilton", "Casio": "#gshock",
    "Richard Mille": "#richardmille", "Hublot": "#hublot",
    "Blancpain": "#blancpain", "Breguet": "#breguet",
    "Baume & Mercier": "#baumeetmercier", "Baume et Mercier": "#baumeetmercier",
    "Oris": "#oris", "Nomos": "#nomos", "Citizen": "#citizenwatch",
    "Orient": "#orientwatch", "Rado": "#rado", "Tissot": "#tissot",
    "Montblanc": "#montblanc", "Baltic": "#balticwatches",
    "Christopher Ward": "#christopherward", "Farer": "#farerwatches",
    "Frederique Constant": "#frederiqueconstant", "Bell & Ross": "#bellross",
    "Lange": "#alange", "Glashutte": "#glashutte", "Sinn": "#sinnuhren",
    "Alba": "#albawatch", "Atelier Wen": "#atelierwen", "Swatch": "#swatch",
    "Piaget": "#piaget", "Chopard": "#chopard", "Girard-Perregaux": "#girardperregaux",
    "Universal Geneve": "#universalgeneve", "Ulysse Nardin": "#ulyssenardin",
}

CORE_TAGS = [
    "#watches", "#watchesofinstagram", "#watchcollector", "#horology",
    "#watchnerd", "#wruw", "#watchfam", "#watchreels", "#chronoarchive",
]

VIRAL_TERMS = {
    "rolex": 3, "patek": 3, "audemars": 3, "royal oak": 2, "nautilus": 2,
    "omega": 2, "speedmaster": 2, "moonwatch": 2, "submariner": 2,
    "daytona": 2, "tudor": 1, "seiko": 1, "casio": 1, "swatch": 2,
    "million": 3, "record": 3, "auction": 2, "sold": 2, "price": 2,
    "$": 2, "discontinued": 3, "rare": 2, "vintage": 1, "first": 1,
    "launch": 1, "new": 1, "vs": 2, "worth": 2, "secret": 2, "never": 1,
    "limited": 2, "steal": 2, "iconic": 1,
}


# ------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------

def _hashtags(research, article=None):
    """Brand tags come from what the article actually talks about (title
    counts 5x), so a story about one brand never gets another brand's tag."""
    tags = []
    if article:
        title = str(article.get("title", "")).lower()
        text = str(article.get("text", ""))[:6000].lower()
        scored = []
        for name, tag in BRAND_TAGS.items():
            pat = r"(?<![a-z])" + re.escape(name.lower()) + r"(?![a-z])"
            score = 5 * len(re.findall(pat, title)) + len(re.findall(pat, text))
            if score >= 3 and tag not in [t for _, t in scored]:
                scored.append((score, tag))
        scored.sort(key=lambda x: -x[0])
        tags = [t for _, t in scored[:2]]
    else:
        brands = [research.get("brand", "")]
        for b in brands:
            t = BRAND_TAGS.get(str(b).strip())
            if t and t not in tags:
                tags.append(t)
    return (tags[:2] + CORE_TAGS)[:11]


def _kw(article):
    """Keyword line for Instagram search: the real story headline."""
    t = re.sub(r"\s+", " ", str(article.get("title", ""))).strip()
    return f"Story: {t[:120]}\n" if len(t) > 8 else ""


def _viral_bonus(candidate):
    blob = (
        f"{candidate.get('title', '')} {candidate.get('summary', '')}"
    ).lower()
    return sum(w for term, w in VIRAL_TERMS.items() if term in blob)


def _fp(img):
    return bytes(p // 32 for p in img.convert("L").resize((8, 8)).tobytes())


_REGIONS = [
    (0.5, 0.5, 1.7), (0.5, 0.35, 2.0), (0.62, 0.6, 1.9), (0.4, 0.45, 2.3),
]


def _punch(img, n):
    cx, cy, z = _REGIONS[n % len(_REGIONS)]
    w, h = img.size
    cw, ch = int(w / z), int(h / z)
    if cw < 640:
        cw = min(w, 640)
        ch = int(cw * h / w)
    x = int(min(max(cx * w - cw / 2, 0), w - cw))
    y = int(min(max(cy * h - ch / 2, 0), h - ch))
    return img.crop((x, y, x + cw, y + ch))


def _bg_mask(img):
    """255 = subject, 0 = white studio background (flood-filled from edges,
    so white sub-dials inside the watch are preserved)."""
    w, h = img.size
    bw = img.convert("L").point(lambda p: 255 if p > 238 else 0)
    seeds = [
        (0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
        (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2),
    ]
    for s in seeds:
        if bw.getpixel(s) == 255:
            ImageDraw.floodfill(bw, s, 128)
    bg = bw.point(lambda p: 255 if p == 128 else 0)
    return ImageOps.invert(bg).filter(ImageFilter.GaussianBlur(1.2))


def _studio_backdrop():
    top, bot = (34, 27, 22), (9, 10, 13)
    g = Image.linear_gradient("L").resize((W, H))
    canvas = Image.composite(
        Image.new("RGB", (W, H), bot), Image.new("RGB", (W, H), top), g
    )
    glow = ImageOps.invert(Image.radial_gradient("L")).resize((W, H))
    glow = glow.point(lambda p: int(p * 0.55))
    return Image.composite(Image.new("RGB", (W, H), (120, 88, 50)), canvas, glow)


def _finish(canvas, output):
    g = Image.linear_gradient("L").resize((W, 780)).point(
        lambda p: int(185 * (p / 255) ** 1.65)
    )
    canvas.paste(Image.new("RGB", (W, 780), (6, 8, 12)), (0, H - 780), g)
    canvas.save(output, "JPEG", quality=95)


def _compose_cutout(src, mask):
    bbox = mask.point(lambda p: 255 if p > 40 else 0).getbbox()
    if bbox:
        src, mask = src.crop(bbox), mask.crop(bbox)
    canvas = _studio_backdrop()
    scale = min(W * 0.86 / src.width, 1100 / src.height)
    size = (max(1, int(src.width * scale)), max(1, int(src.height * scale)))
    subj = src.resize(size, Image.Resampling.LANCZOS)
    m = mask.resize(size, Image.Resampling.LANCZOS)
    x = (W - size[0]) // 2
    y = max(230, int(H * 0.40 - size[1] / 2))
    shadow = Image.new("L", (W, H), 0)
    shadow.paste(m.point(lambda p: int(p * 0.55)), (x, y + 30))
    shadow = shadow.filter(ImageFilter.GaussianBlur(40))
    canvas.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), shadow)
    canvas.paste(subj, (x, y), m)
    return canvas


# ------------------------------------------------------------------
# scripts: viral / convo / meme (with flavors)
# ------------------------------------------------------------------

VOICE_A = "en-US-AndrewNeural"
VOICE_B = "en-US-AriaNeural"
VOICE_MEME = "en-US-GuyNeural"

PLAIN = """
WRITE FOR NORMAL PEOPLE who know NOTHING about watches. Zero jargon: if you
must use a watch term (complication, caliber, reference, bezel, chronograph),
explain it in plain words or skip it. Never open with a model name or
reference number. Talk like you are texting a friend.
Good hooks: "Why does this watch have so many dials?"
"Wait, this tiny thing costs more than a car?" "Have you ever seen a watch like this?"
Bad hooks: "Jaeger-LeCoultre launches the Ultra Thin Reverso."
"""

FUN = """
MAKE IT FUNNY AND ALIVE (the most important rule):
- Every scene needs a laugh, a gasp or a "wait, what?". Never just a fact read aloud.
- Short punchy sentences, contractions, talk how real people talk.
- ONE vivid comparison per scene that anyone instantly gets (money, food, school,
  phones, cars, family). Setup first, twist second, end on the funniest word.
- Banned boring openers: "Have you ever", "Check out", "This watch", "Introducing", "Today we".
- Make the last line something people want to argue about in the comments.
"""


CRAFT = """
WRITE LIKE A SHARP COMEDY WRITER, NOT A BROCHURE:
1. Silently pick the ONE most absurd, surprising or relatable fact in the article.
   The whole reel serves that single idea.
2. Silently draft 5 hooks and keep the one a stranger could not scroll past.
   The hook is a COMPLETE sentence that makes sense alone, never a fragment.
3. Specifics beat adjectives: a real number, material, price or name from the
   article is funnier than "amazing" or "crazy".
4. Use real comedy tools: misdirection (say it straight, then twist), rule of
   three, a comparison to an everyday thing, understatement, and a callback to
   the hook in the last line.
5. EVERY line is a complete sentence that makes sense when heard alone.
6. Sound like one confident, witty person with taste. Never a salesperson,
   never a textbook, never a robot reading specs (unless the style says so).
7. Cut every word that does not earn a laugh or a fact.
8. Vary the closing question. Do not always end with "valid or cooked".
"""


def _share(style):
    if style == "ai":
        return random.choice([
            "Yes, an AI made this. Yes, it knows. Tell the robot it's wrong in the comments, it can take it.",
            "An AI wrote this about a watch it can never wear. Send it to a human who can.",
            "The robot has spoken. Humans, overrule it in the comments.",
        ])
    return random.choice([
        "Send this to the friend who would wear it (or the one who would roast it).",
        "Send this to a friend who is into watches (or isn't, yet).",
        "Save this for later, then send it to your watch friend.",
        "Wear it or skip it? Settle it in the comments, then send this to a friend.",
    ])


FLAVORS = {
    "confused": "A baffled friend trying to understand it: 'bro what even is this', "
                "'I don't get it... wait, actually?'. Funny, honest confusion.",
    "hype": "Over-the-top hype commentator: 'NO WAY', 'that is insane', "
            "everything is the best thing ever, big energy.",
    "roast": "Playful roast of the watch, its price or its design (never of "
             "people), ending with grudging respect.",
    "unhinged": "Chaotic internet brain: absurd comparisons, fast jokes, "
                "random reactions, still built on real article facts.",
}


def _resolve_style():
    raw = os.getenv("VOICE_STYLE", "").strip().lower()
    if raw == "shuffle":
        return random.choice(["meme", "meme", "meme", "ai", "ai", "ai",
                              "viral", "viral", "convo", "convo"])
    if raw in ("", "viral"):
        return "viral"
    if raw in ("convo", "meme", "parable", "ai"):
        return raw
    if raw in ("robot", "aiwink"):
        return "ai"
    if raw in ("comic", "comic_parable"):
        return "parable"
    return None  # standard / human: leave the original bot behaviour


def _pick_flavor():
    raw = os.getenv("MEME_FLAVOR", "").strip().lower()
    return raw if raw in FLAVORS else random.choice(list(FLAVORS))


def _style_block(style, flavor):
    if style == "parable":
        return """
FORMAT: RELATABLE HOROLOGY PARABLE / COMIC STORY, 5 scenes.
Tell a crisp, human story or contrast (like two collectors with opposite priorities,
chasing hype vs. peace of mind, or a classic Aesop-style lesson anchored in the article's watch).
1 HOOK (max 11 words): set up an immediate contrast or relatable collector dilemma.
2 SETUP (12-18 words): introduce the first mindset or status trap, grounded in a real detail from the article.
3 TURN (12-18 words): introduce the second mindset or surprising truth from the article.
4 REALIZATION (12-18 words): show the ironic twist or quiet payoff that makes people pause.
5 MORAL + DEBATE (max 18 words): deliver a punchy one-line takeaway that echoes scene 1,
  then ask viewers a split-opinion question ("Which one are you, or would you still buy it?").
Keep language conversational, vivid, and grounded strictly in the article's real watch details.
"""
    if style == "convo":
        return """
FORMAT: A TEXT-CONVERSATION BETWEEN TWO FRIENDS, 5 lines alternating A, B, A, B, A.
A = curious normal person who knows nothing about watches.
B = the watch-obsessed friend who explains in plain words.
1 (A, max 14 words): a genuine reaction or question about what they are
  looking at, e.g. "Wait, what even is this? Why does it have so many dials?"
2 (B, max 20 words): the plain-language answer with the most surprising real
  fact from the article.
3 (A, max 20 words): a funny, skeptical or amazed reaction,
  e.g. "Okay but who actually needs that?"
4 (B, max 20 words): the twist or best detail most people miss.
5 (A, max 20 words): a verdict that echoes line 1 and ends with a
  split-opinion question to viewers, e.g. "Fine, I'd wear it. Would you?"
"""
    if style == "ai":
        return """
FORMAT: SELF-AWARE AI COMEDIAN, 5 scenes. The narrator openly admits it is an AI
and leans into it. Dry, deadpan, a little dramatic about being a robot.
1 (max 12 words): confess you are an AI AND hook the topic in one line,
  e.g. "I'm an AI and this watch just broke my brain."
2-4 (10-18 words each): each ties ONE real article fact to a DIFFERENT AI joke
  (no wrist to wear it on, never touched anything, my training data, panic
  calculating, GPU sweating, a toaster could replace me, pretending to be chill).
  Never repeat the same joke.
5 (max 20 words): punchline that echoes scene 1, then hand the verdict to humans
  with a split-opinion question ("valid or cooked? Ask a human, I'll wait.").
Jokes are about being a machine. Never claim real experiences as fact. Real
article facts only, never invent specs or prices. Keep it PG.
"""
    if style == "meme":
        return f"""
FORMAT: SINGLE NARRATOR, MEME ENERGY, 5 scenes.
DELIVERY ATTITUDE (this is HOW the narrator sounds; never write it as a line): {FLAVORS[flavor]}
1 (max 11 words): the funniest possible hook, a reaction a normal person would have.
2-4 (10-18 words each): jokes and reactions, each tied to ONE real fact from the article.
5 (18 words): punchline that echoes the hook, then ask viewers a
  split-opinion question ("valid or cooked?").
Keep language PG: no slurs, no heavy cursing. Do not invent specs or prices.
"""
    return """
FORMAT: SINGLE NARRATOR, 5 scenes.
1 HOOK (max 9 words): a surprising claim, tension or question that opens a curiosity gap.
2 STORY (12-17 words): the most surprising concrete fact in the article.
3 TWIST (12-17 words): the detail most people miss. Start with "But" or "Here's the part".
4 PROOF (12-17 words): one more specific detail that makes people want it or argue about it.
5 PAYOFF + DEBATE (max 18 words): echo the hook to close the loop, then ask
  a split-opinion question such as "Would you wear it, or pass?"
"""


def _default_sanitize(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _script(ns, article, research, topic_query, style, flavor):
    import json
    clean_text = ns["clean_text"]
    limit_scene = ns["limit_scene"]
    sanitize = ns.get("sanitize_human_words") or _default_sanitize
    is_bad = ns["is_boilerplate_or_ad_text"]
    build_q = ns["build_scene_query"]

    focus = f"Extra focus requested: {topic_query}\n" if topic_query else ""
    prompt = f"""
You write viral Instagram Reels scripts for a watch page called THE CHRONO ARCHIVE.
Goal: maximum watch-time, shares, saves and comments. {focus}
{PLAIN}
{FUN}
{CRAFT}
Use ONLY facts found in the article. Never invent numbers, references or history.
No ads, no marketing copy. Pick the most interesting angle (weird design, price,
history, how it works) and stay on it.
FLOW RULE: Make consecutive scenes flow into each other like one continuous thought
or conversation—not 5 disconnected facts. Each line should pick up naturally from
the previous line's idea or reaction without sounding choppy.
BANNED words: timepiece, horological, masterpiece, delve, testament, elevate,
stunning, boasts, unveils, craftsmanship, iconic, legendary.
{_style_block(style, flavor)}
Also return:
- hook_text: max 6 words, plain language, shown big on screen in the first 2 seconds.
- caption_body: two short lines, the last line is a question.
- per scene: speaker ("A" or "B"; always "A" unless this is a conversation),
  view (front, back, detail, wrist, people, workshop, historical, environment),
  photo_hint (a literal photo of what is said), image_search (exact brand/model/reference).

ARTICLE RESEARCH:
{json.dumps(research, ensure_ascii=False)}

ARTICLE TITLE: {article['title']}
ARTICLE TEXT:
{article['text']}

Return ONLY JSON:
{{"title":"","hook_text":"","caption_body":"",
"scenes":[{{"speaker":"A","voice":"<the full sentence spoken out loud, at least 6 words>","view":"detail","photo_hint":"","image_search":""}}]}}
"""
    data = ns["gemini_json"](
        prompt, temperature=0.9 if style in ("meme", "ai") else 0.8,
        timeout=30)
    if not data or not isinstance(data.get("scenes"), list) \
            or len(data["scenes"]) != 5:
        return None

    valid = {"front", "back", "detail", "wrist", "people",
             "workshop", "historical", "environment"}
    first_max = 20  # never chop the hook mid-sentence
    seen_voices = set()
    for i, sc in enumerate(data["scenes"]):
        voice = limit_scene(sanitize(sc.get("voice", "")),
                            max_words=first_max if i == 0 else 30)
        if not voice or is_bad(voice):
            return None
        key = re.sub(r"[^a-z ]", "", voice.lower()).strip()
        if len(voice.split()) < 3 or any(
                key and key in re.sub(r"[^a-z ]", "", f.lower())
                for f in FLAVORS.values()) or key in seen_voices:
            ns["log"].warning("Rejected bad scene line %r, retrying", voice)
            return None
        seen_voices.add(key)
        sc["voice"] = voice
        sc["photo_hint"] = clean_text(sc.get("photo_hint", ""))
        sc["image_search"] = clean_text(sc.get("image_search", ""))
        view = clean_text(sc.get("view", "detail")).lower()
        sc["view"] = view if view in valid else "detail"
        if not sc["image_search"]:
            sc["image_search"] = build_q(article, research, sc)
        spk = str(sc.get("speaker", "")).strip().upper()
        if style != "convo":
            spk = "A"
        elif spk not in ("A", "B"):
            spk = "A" if i % 2 == 0 else "B"
        sc["speaker"] = spk

    hook_voice = data["scenes"][0]["voice"]
    hook_text = clean_text(data.get("hook_text", "")).upper()
    if not hook_text or len(hook_text.split()) > 7:
        hook_text = " ".join(hook_voice.upper().split()[:6]).rstrip(".,!?")
    data["hook_text"] = hook_text
    data["title"] = clean_text(data.get("title")) or article["title"]
    data["style"] = style

    body = clean_text(data.get("caption_body", ""))
    src = article.get("source", "")
    data["caption"] = (
        f"{hook_voice}\n\n{body}\n\n"
        f"{_share(style)}\n"
        "Follow @chrono_archivist for a new watch story every day.\n\n"
        f"{_kw(article)}Source: {src}\n\n{' '.join(_hashtags(research, article))}"
    )[:2200]
    return data


def _local_script(ns, article, research, style):
    """No-AI backup that still makes sense: a plain hook, the 3 most
    concrete real sentences from the article, then a debate question."""
    clean_text = ns["clean_text"]
    limit_scene = ns["limit_scene"]
    is_bad = ns["is_boilerplate_or_ad_text"]
    text = ns["clean_article_text"](article.get("text", ""))
    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    subject = " ".join(x for x in (brand, model) if x)
    if len(subject) > 40 or not subject:
        subject = ""
    hot = ("first", "only", "never", "rare", "limited", "sold", "record",
           "price", "million", "launch", "new", "cheap", "lightweight")
    scored = []
    for i, sent in enumerate(re.split(r"(?<=[.!?])\s+", text)):
        sent = clean_text(re.sub(r"\s+([.,!?])", r"\1",
                                 re.sub(r"\([^)]*\)", "", sent)))
        if not 40 <= len(sent) <= 220 or is_bad(sent):
            continue
        low = " " + sent.lower() + " "
        if any(w in low for w in (" i ", " we ", " our ", " my ")):
            continue
        pts = 2 * bool(re.search(r"\d", sent)) + sum(w in low for w in hot)
        scored.append((-pts, i, sent))
    picks = [x[2] for x in sorted(sorted(scored)[:3], key=lambda t: t[1])]
    while len(picks) < 3:
        picks.append("The details come straight from the published review.")
    picks = [limit_scene(x, max_words=20) for x in picks]
    what = f"the {subject}" if subject else "this watch"
    if style == "convo":
        lines = [f"Wait, what even is {what}?", picks[0],
                 "Okay, that's actually kind of interesting.", picks[1],
                 "Fine, I'd wear it. Would you?"]
        spk = ["A", "B", "A", "B", "A"]
    elif style == "ai":
        lines = [f"I'm an AI and even I have feelings about {what}.",
                 picks[0], picks[1], picks[2],
                 "Humans, valid or cooked? I'll wait."]
        spk = ["A"] * 5
    elif style == "meme":
        lines = [f"Bro, what even is {what}?", picks[0], picks[1], picks[2],
                 "So, valid or cooked?"]
        spk = ["A"] * 5
    elif style == "parable":
        lines = [
            f"Two collectors look at {what}—and see two totally different worlds.",
            picks[0],
            picks[1],
            picks[2],
            "Most chase hype to impress strangers; the smart ones buy what stays. Which side are you on?",
        ]
        spk = ["A"] * 5
    else:
        lines = [f"Have you ever seen {what}?", picks[0], picks[1], picks[2],
                 "So would you wear it, or pass?"]
        spk = ["A"] * 5
    base = ns["fallback_script"](article, research)
    for i, sc in enumerate(base["scenes"][:5]):
        sc["voice"] = lines[i]
        sc["speaker"] = spk[i]
    hook_text = " ".join(lines[0].upper().split()[:6]).rstrip(".,!?")
    base["hook_text"] = hook_text
    base["style"] = style
    base["caption"] = (
        f"{lines[0]}\n\n{lines[4]}\n\n"
        f"{_share(style)}\n"
        "Follow @chrono_archivist for a new watch story every day.\n\n"
        f"{_kw(article)}Source: {article.get('source', '')}\n\n"
        f"{' '.join(_hashtags(research, article))}"
    )[:2200]
    return base


# ------------------------------------------------------------------
# voice: expressive plan per scene + clean tail so sentences never get cut
# ------------------------------------------------------------------

ML_A = "en-US-AndrewMultilingualNeural"   # warm, natural, deep
ML_B = "en-US-AvaMultilingualNeural"      # second speaker in convo
TAIL_SEC = 0.20                           # brief natural breath after every line
LEAD_SEC = 0.06                           # minimal lead-in so lines flow smoothly

_BASE = {"viral": (4, -1), "parable": (0, -2), "convo": (4, 0),
         "meme": (2, 0), "ai": (0, -3)}
_FLAV = {"hype": (3, 3), "roast": (-3, -3), "confused": (-1, 2),
         "unhinged": (5, 4)}


def _voice_plan(style, i, spk, text, flavor=""):
    """(voices, rate, pitch): hook punchy and bright, middle lines alternate,
    last line slower and lower so the punchline lands, questions lift."""
    voices = [ML_B, VOICE_B] if (style == "convo" and spk == "B") else [ML_A]
    r, p = _BASE.get(style, (3, -1))
    fr, fp = _FLAV.get(flavor, (0, 0)) if style == "meme" else (0, 0)
    r, p = r + fr, p + fp
    if i == 0:
        r, p = r + 4, p + 2
    elif i == 4:
        r, p = r - 4, p - 3
    else:
        r, p = (r + 2, p) if i % 2 else (r - 1, p - 1)
    if str(text).strip().endswith("?"):
        r, p = r - 2, p + 3
    r = max(-12, min(18, r))
    p = max(-8, min(8, p))
    return voices, f"{r:+d}%", f"{p:+d}Hz"


def _polish(ns, path):
    """Warm up the voice a little (compress + presence) and add a short
    breathing tail with a gentle tail fade so lines flow smoothly."""
    path = Path(path)
    if not path.exists():
        return False
    tmp = path.with_name("pol_" + path.name)
    cmd = ["ffmpeg", "-y", "-i", str(path), "-af",
           "highpass=f=70,acompressor=threshold=0.125:ratio=3:attack=5:"
           "release=90:makeup=1.6,equalizer=f=3200:t=q:w=1.2:g=2,"
           f"afade=t=in:d=0.025,adelay={int(LEAD_SEC * 1000)}:all=1,"
           f"apad=pad_dur={TAIL_SEC},areverse,afade=t=in:d=0.07,areverse",
           "-c:a", "libmp3lame", "-b:a", "160k", "-ar", "44100", str(tmp)]
    try:
        run = ns.get("run")
        if run:
            run(cmd, timeout=60)
        else:
            import subprocess
            subprocess.run(cmd, check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if tmp.exists() and tmp.stat().st_size > 1000:
            tmp.replace(path)
            return True
    except Exception as exc:
        try:
            ns["log"].warning("Voice polish skipped: %s", exc)
        except Exception:
            pass
    finally:
        tmp.unlink(missing_ok=True)
    return False


# ------------------------------------------------------------------
# music: original synthesized bed (royalty-free, nothing to upload)
# ------------------------------------------------------------------

_PRESETS = [
    [(57, (0, 3, 7, 10)), (53, (0, 4, 7, 11)), (60, (0, 4, 7, 11)), (55, (0, 4, 7, 10))],
    [(48, (0, 4, 7, 11)), (57, (0, 3, 7, 10)), (53, (0, 4, 7, 11)), (55, (0, 4, 7, 10))],
    [(50, (0, 3, 7, 10)), (58, (0, 4, 7, 11)), (53, (0, 4, 7)), (48, (0, 4, 7, 11))],
]
_ARP = [0, 2, 1, 3, 2, 1, 3, 2]
_BED_CACHE = {}


def _synth_bed(path, preset, bpm):
    """Soft pad + warm bass + gentle plucks. Seamless loop (tails wrap)."""
    import math
    import struct
    import wave
    sr = 22050
    beat = 60.0 / bpm
    chord_len = int(8 * beat * sr)
    n = chord_len * len(preset)
    buf = [0.0] * n
    tau = 2 * math.pi

    def hz(m):
        return 440.0 * 2 ** ((m - 69) / 12.0)

    att, rel = int(1.1 * sr), int(1.0 * sr)
    for ci, (root, ivs) in enumerate(preset):
        start = ci * chord_len
        total = chord_len + rel
        for iv in ivs:
            f = hz(root + iv + 12)
            w1, w2, w3 = tau * f / sr, tau * f * 1.004 / sr, tau * f * 2 / sr
            for k in range(total):
                e = min(k / att, 1.0)
                if k > chord_len:
                    e *= max(0.0, 1.0 - (k - chord_len) / rel)
                buf[(start + k) % n] += 0.05 * e * (
                    math.sin(w1 * k) + 0.5 * math.sin(w2 * k)
                    + 0.2 * math.sin(w3 * k))
        fb = tau * hz(root - 12) / sr
        for b in range(4):
            s0 = start + int(b * 2 * beat * sr)
            for k in range(int(1.6 * beat * sr)):
                buf[(s0 + k) % n] += 0.20 * math.exp(-k / sr * 2.2) * math.sin(fb * k)
        step = int(beat * 0.5 * sr)
        notes = [root + iv + 24 for iv in ivs] + [root + ivs[0] + 36]
        for j in range(16):
            m = notes[_ARP[j % len(_ARP)] % len(notes)]
            fp = tau * hz(m) / sr
            s0 = start + j * step
            for k in range(int(0.5 * sr)):
                buf[(s0 + k) % n] += 0.07 * math.exp(-k / sr * 7.0) * math.sin(fp * k)
    # Smoothly crossblend the last 120ms into the start so looping at any point never clicks
    xf = min(int(0.12 * sr), n // 8)
    for k in range(xf):
        t = k / float(xf)
        tail_idx = n - xf + k
        blended = buf[k] * t + buf[tail_idx] * (1.0 - t)
        buf[k] = blended
        buf[tail_idx] = blended
    peak = max(abs(x) for x in buf) or 1.0
    g = 0.9 / peak
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"".join(
            struct.pack("<h", int(max(-1.0, min(1.0, x * g)) * 32767))
            for x in buf))


def _music_bed(ns, style):
    fast = style in ("meme", "ai", "convo")
    pi = random.randrange(len(_PRESETS))
    key = (pi, fast)
    work = Path(ns.get("WORK") or "work")
    work.mkdir(parents=True, exist_ok=True)
    path = work / f"bed_{pi}_{'f' if fast else 's'}.wav"
    if key in _BED_CACHE and _BED_CACHE[key].exists():
        return _BED_CACHE[key]
    _synth_bed(path, _PRESETS[pi], 104 if fast else 80)
    _BED_CACHE[key] = path
    return path


# ------------------------------------------------------------------
# install
# ------------------------------------------------------------------

def install(ns):
    orig_gen = ns["generate_script"]
    orig_compose = ns["compose_photo"]
    orig_choose = ns["choose_article"]
    orig_ass = ns["write_ass"]
    orig_tts = ns["tts_mp3"]
    orig_backdrop = ns["make_backdrop"]

    def generate_script(article, research, topic_query="", voice_style=None):
        style = _resolve_style()
        if style is None:
            return orig_gen(article, research, topic_query,
                            voice_style or ns.get("VOICE_STYLE", "standard"))
        S.update(seen={}, ass_n=0, tts_n=0, hook="", speakers=[],
                 style=style, ep=0, pool=[], bk=0, flavor="",
                 article=article)
        try:
            S["ep"] = len(ns["load_used"]())
        except Exception:
            pass
        flavor = _pick_flavor() if style == "meme" else ""
        S["flavor"] = flavor
        data = None
        for attempt in range(4):
            ns["GEMINI_COOLDOWN_UNTIL"] = 0.0
            data = _script(ns, article, research, topic_query, style, flavor)
            if data:
                break
            if attempt < 3:
                ns["log"].warning("Script attempt %d failed, retrying in 20s",
                                  attempt + 1)
                time.sleep(20)
        if data:
            ns["log"].info("SCRIPT SOURCE: AI (%s)", style)
        else:
            ns["log"].warning("SCRIPT SOURCE: LOCAL BACKUP (AI unavailable)")
            data = _local_script(ns, article, research, style)
        ns["VOICE_STYLE"] = style
        S["hook"] = data.get("hook_text", "")
        S["speakers"] = [sc["speaker"] for sc in data["scenes"]]
        ns["log"].info("STYLE=%s %s", style, flavor)
        return data

    def tts_mp3(text, output, timings_out=None, voice_style="standard"):
        st = (voice_style or "").lower()
        if st not in ("meme", "convo", "viral", "ai", "parable"):
            return orig_tts(text, output, timings_out=timings_out,
                            voice_style=voice_style)
        i = S["tts_n"]
        S["tts_n"] += 1
        spk = S["speakers"][i] if i < len(S["speakers"]) else "A"
        voices, rate, pitch = _voice_plan(st, i, spk, text, S["flavor"])
        old_v, old_r, old_p = ns["EDGE_VOICES"], ns["TTS_RATE"], ns["TTS_PITCH"]
        ns["EDGE_VOICES"] = voices + [v for v in old_v if v not in voices]
        ns["TTS_RATE"], ns["TTS_PITCH"] = rate, pitch
        try:
            orig_tts(text, output, timings_out=timings_out,
                     voice_style="human")
        finally:
            ns["EDGE_VOICES"], ns["TTS_RATE"], ns["TTS_PITCH"] = \
                old_v, old_r, old_p
        if _polish(ns, output) and timings_out:
            shifted = [(s + LEAD_SEC, e + LEAD_SEC, t)
                       for s, e, t in timings_out]
            timings_out.clear()
            timings_out.extend(shifted)

    def _do_compose(src, output, variant=0):
        fp = _fp(src)
        n = S["seen"].get(fp, 0)
        S["seen"][fp] = n + 1
        shown = _punch(src, n) if n else src
        small = shown.copy()
        small.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
        mask = _bg_mask(small)
        bg_frac = mask.histogram()[0] / float(small.width * small.height)
        bbox = mask.point(lambda p: 255 if p > 40 else 0).getbbox()
        subj_area_frac = 0.0
        if bbox:
            subj_area_frac = ((bbox[2] - bbox[0]) * (bbox[3] - bbox[1])) / float(max(1, small.width * small.height))
        if 0.22 < bg_frac <= 0.78 and subj_area_frac >= 0.08:
            _finish(_compose_cutout(small, mask), output)
        else:
            orig_compose(shown, output, variant)

    def compose_photo(source, output, variant=0):
        src = ImageOps.exif_transpose(source).convert("RGB")
        keep = src.copy()
        keep.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        S["pool"] = (S["pool"] + [keep])[-6:]
        _do_compose(src, output, variant)

    def make_backdrop(path, seed=0):
        # no photo found for a scene: reuse an earlier real photo of this
        # reel (punched in on a new detail) instead of an empty dark card
        if S["pool"]:
            S["bk"] += 1
            _do_compose(S["pool"][S["bk"] % len(S["pool"])], path, 0)
            return
        art = S.get("article") or {}
        tried = 0
        for im in (art.get("images") or []):
            url = im.get("url", "") if isinstance(im, dict) else ""
            if not url or tried >= 6:
                continue
            tried += 1
            try:
                if ns["is_watch_tool_text"](f"{im.get('meta', '')} {url}"):
                    continue
                r = ns["SESSION"].get(url, timeout=15)
                if not r.ok or len(r.content) < 12000:
                    continue
                pic = ns["load_image_bytes"](r.content)
                if not ns["is_usable_photo"](pic):
                    continue
                ns["compose_photo"](pic, path, 0)
                ns["log"].warning("Backdrop rescued with article photo: %s",
                                  url[:120])
                return
            except Exception:
                continue
        orig_backdrop(path, seed)

    def choose_article(candidates, picked_urls, topic_query=""):
        if not topic_query and len(candidates) > 6:
            ranked = sorted(candidates, key=_viral_bonus, reverse=True)
            pool = ranked[:max(12, len(ranked) // 2)]
            try:
                return orig_choose(pool, picked_urls, topic_query)
            except RuntimeError:
                pass
        return orig_choose(candidates, picked_urls, topic_query)

    def write_ass(text, duration, output, cues=None):
        orig_ass(text, duration, output, cues=cues)
        S["ass_n"] += 1
        idx = S["ass_n"] - 1
        path = Path(output)
        s = path.read_text(encoding="utf-8")
        orig_s = s
        # conversation: speaker B captions in gold
        if S["style"] == "convo" and idx < len(S["speakers"]) \
                and S["speakers"][idx] == "B":
            s = s.replace("Style: Caption,DejaVu Sans,64,&H00FFFFFF",
                          "Style: Caption,DejaVu Sans,64,&H0050C8FF", 1)
        # episode number in the brand line
        if S["ep"]:
            s = s.replace(",0,0,0,,THE CHRONO ARCHIVE",
                          f",0,0,0,,THE CHRONO ARCHIVE  \u2022  EP {S['ep']}", 1)
        # big hook text on the first scene
        if idx == 0 and S["hook"]:
            style = (
                "Style: Hook,DejaVu Sans,88,&H0050C8FF,&H0000FFFF,&H000B0D12,"
                "&H96000000,1,0,0,0,100,100,0,0,1,6,3,8,70,70,260,1"
            )
            s = s.replace("\n[Events]", style + "\n\n[Events]", 1)
            lines = textwrap.wrap(S["hook"], 14)[:3]
            end = ns["ass_time"](min(2.6, float(duration)))
            s += (
                f"Dialogue: 1,{ns['ass_time'](0)},{end},Hook,,0,0,0,,"
                "{\\fad(120,220)\\fscx80\\fscy80\\t(0,220,\\fscx100\\fscy100)}"
                + "\\N".join(lines) + "\n"
            )
        if s != orig_s:
            path.write_text(s, encoding="utf-8")

    class _Demote(logging.Handler):
        """A model that just hit its quota goes to the back of the line, so
        later calls stop wasting a second on it."""
        def emit(self, record):
            try:
                m = re.search(r"quota/rate limit on (\S+?):", record.getMessage())
                models = ns.get("MODELS")
                if m and isinstance(models, list) and m.group(1) in models:
                    models.remove(m.group(1))
                    models.append(m.group(1))
            except Exception:
                pass

    try:
        ns["log"].addHandler(_Demote())
    except Exception:
        pass

    orig_parser = ns.get("ArticleParser")
    if orig_parser:
        class SafeArticleParser(orig_parser):
            def feed(self, data):
                super().feed(data)
                try:
                    self.paragraphs = [x for x in self.paragraphs
                                       if isinstance(x, str)]
                    self.images = [x for x in self.images
                                   if isinstance(x, dict)]
                    self.links = [x for x in self.links
                                  if isinstance(x, str)]
                except Exception:
                    pass
        ns["ArticleParser"] = SafeArticleParser

    orig_ddg = ns["ddg_image_search"]
    ddg_cache = {}

    def ddg_image_search(query, limit=8):
        key = (query, limit)
        if key in ddg_cache:
            return list(ddg_cache[key])
        res = orig_ddg(query, limit=limit)
        if not res:
            time.sleep(1.0)
            res = orig_ddg(query, limit=limit)
        if res:
            ddg_cache[key] = res
        return list(res or [])

    orig_music = ns.get("pick_local_music_track")

    def pick_local_music_track():
        track = orig_music() if orig_music else None
        if track:  # your own files in music/ always win
            return track
        try:
            t = _music_bed(ns, S["style"])
            ns["log"].info("MUSIC: original synthesized bed %s", t.name)
            return t
        except Exception as exc:
            ns["log"].warning("Music bed skipped: %s", exc)
            return None

    if orig_music:
        ns["pick_local_music_track"] = pick_local_music_track

    orig_concat = ns.get("concat_clips_with_xfade")
    if orig_concat:
        def concat_clips_with_xfade(clips, durations, output):
            orig_concat(clips, durations, output)
            # Ensure final reel has a smooth music/audio tail fade-out instead of cutting off abruptly
            try:
                out_p = Path(output)
                if not out_p.exists():
                    return
                total_d = sum(float(d) for d in (durations or []))
                if total_d > 1.5:
                    tmp_out = out_p.with_name("flow_" + out_p.name)
                    fade_st = max(0.0, total_d - 0.85)
                    cmd = [
                        "ffmpeg", "-y", "-i", str(out_p),
                        "-c:v", "copy",
                        "-af", f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_st:.3f}:d=0.85",
                        "-movflags", "+faststart", str(tmp_out),
                    ]
                    run_fn = ns.get("run")
                    if run_fn:
                        run_fn(cmd, timeout=180)
                    else:
                        import subprocess
                        subprocess.run(cmd, check=True, timeout=180,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if tmp_out.exists() and tmp_out.stat().st_size > 1000:
                        tmp_out.replace(out_p)
            except Exception as exc:
                try:
                    ns["log"].warning("Final audio flow polish skipped: %s", exc)
                except Exception:
                    pass
        ns["concat_clips_with_xfade"] = concat_clips_with_xfade
    ns["ddg_image_search"] = ddg_image_search
    ns["generate_script"] = generate_script
    ns["tts_mp3"] = tts_mp3
    ns["compose_photo"] = compose_photo
    ns["make_backdrop"] = make_backdrop
    ns["choose_article"] = choose_article
    ns["write_ass"] = write_ass
    ns["TTS_RATE"] = "+5%"
    ns["MAX_JUDGED_PER_SCENE"] = 5  # fewer vision calls = fewer free-tier 429s
