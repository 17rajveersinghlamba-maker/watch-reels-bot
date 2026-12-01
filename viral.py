"""Viral watch Reel layer for THE CHRONO ARCHIVE."""

import os
import random
import re
import time


MEME_FLAVORS = ("confused", "hype", "roast", "unhinged")
STYLE_CHOICES = ("standard", "human", "meme", "convo", "viral")


def _clean_line(text):
    text = re.sub(r"<[^>]*>", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _limit_words(text, max_words=18):
    words = _clean_line(text).split()
    if len(words) <= max_words:
        return " ".join(words)
    cut = " ".join(words[:max_words])
    match = re.match(r"^(.*[.!?])\s", cut + " ")
    if match and len(match.group(1).split()) >= 6:
        return match.group(1)
    return cut.rstrip(",;:-") + "."


def _pick_meme_flavor(explicit=None):
    raw = (explicit or os.getenv("MEME_FLAVOR", "shuffle")).strip().lower()
    if raw == "shuffle" or raw not in MEME_FLAVORS:
        return random.choice(MEME_FLAVORS)
    return raw


def _pick_voice_style(explicit=None):
    raw = (explicit or os.getenv("VOICE_STYLE", "meme")).strip().lower()
    if raw == "shuffle":
        return random.choice(STYLE_CHOICES)
    if raw in STYLE_CHOICES:
        return raw
    return "meme"


def _local_meme_script(article, research, flavor="unhinged"):
    brand = _clean_line((research or {}).get("brand", ""))
    model = _clean_line((research or {}).get("model", ""))
    title = _clean_line((article or {}).get("title", "this watch"))
    subject = " ".join(x for x in (brand, model) if x) or title

    facts = [
        _clean_line(s)
        for s in ((research or {}).get("visual_facts") or [])
        if _clean_line(s)
    ]
    if not facts:
        summary = _clean_line((research or {}).get("article_summary", "")) or title
        facts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", summary) if p.strip()]

    f1 = _limit_words(facts[0] if len(facts) > 0 else title, 16)
    f2 = _limit_words(facts[1] if len(facts) > 1 else f1, 16)
    f3 = _limit_words(facts[2] if len(facts) > 2 else f2, 16)
    f4 = _limit_words(facts[3] if len(facts) > 3 else f3, 16)

    hooks = {
        "confused": f"Yo what kind of {subject} is this?!",
        "hype": f"Bro {subject} just went crazy on wrist!",
        "roast": f"Nah why does {subject} look like that?!",
        "unhinged": f"Ayo what kind of bomboclat move is {subject}?!",
    }
    closers = {
        "confused": f"Chat make it make sense with {subject}.",
        "hype": f"Tell me {subject} isn't pure heat.",
        "roast": f"Is {subject} cooked or actually valid?",
        "unhinged": f"Bro is {subject} cooked or valid right now?",
    }

    lines = [
        _limit_words(hooks.get(flavor, hooks["unhinged"]), 11),
        _limit_words(f"Bro why is nobody talking about {f1}", 18),
        _limit_words(f"Wait hold on, {f2}", 18),
        _limit_words(f"Nah look at this part: {f3}", 18),
        _limit_words(f"{closers.get(flavor, closers['unhinged'])} {f4}", 18),
    ]

    views = ["front", "detail", "historical", "back", "environment"]
    hints = [
        "front dial photograph",
        "dial and case close up",
        "editorial watch photograph",
        "caseback and movement detail",
        "watch collector scene",
    ]

    scenes = []
    for i in range(5):
        scenes.append({
            "voice": lines[i],
            "view": views[i],
            "photo_hint": f"{subject} {hints[i]}",
            "image_search": f"{subject} {hints[i]} photograph",
        })

    return {
        "title": title[:80],
        "caption": f"{title[:120]} — meme watch check ({(article or {}).get('source', 'The Chrono Archive')})"[:2200],
        "scenes": scenes,
    }


def _apply_meme_flavor_to_script(script, article, research, flavor):
    if not isinstance(script, dict):
        return _local_meme_script(article, research, flavor)
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or len(scenes) != 5:
        return _local_meme_script(article, research, flavor)

    brand = _clean_line((research or {}).get("brand", ""))
    model = _clean_line((research or {}).get("model", ""))
    title = _clean_line((article or {}).get("title", "this watch"))
    subject = " ".join(x for x in (brand, model) if x) or title

    prefix_map = {
        "confused": ("Yo what is ", "Hold on—"),
        "hype": ("Bro ", "Nah look—"),
        "roast": ("Wait why ", "Bro really went—"),
        "unhinged": ("Ayo what kind of bomboclat ", "Nah hold on—"),
    }
    p0, p_mid = prefix_map.get(flavor, prefix_map["unhinged"])

    for idx, sc in enumerate(scenes):
        voice = _clean_line(sc.get("voice", ""))
        if not voice:
            return _local_meme_script(article, research, flavor)
        if idx == 0 and not re.search(r"\b(yo|bro|ayo|what|nah)\b", voice, re.I):
            voice = _limit_words(f"{p0}{subject} doing?! {voice}", 11)
        elif idx in (1, 2, 3) and len(voice.split()) >= 5 and not re.match(r"^(bro|yo|ayo|nah|wait)\b", voice, re.I):
            voice = _limit_words(f"{p_mid}{voice}", 18)
        elif idx == 4 and "cooked" not in voice.lower() and "valid" not in voice.lower():
            voice = _limit_words(f"{voice} Cooked or valid?", 18)
        sc["voice"] = voice

    script["title"] = _clean_line(script.get("title") or title)[:80]
    script["caption"] = _clean_line(script.get("caption") or f"{title} ({(article or {}).get('source', 'The Chrono Archive')})")[:2200]
    return script


def install(ns):
    """Patch namespace hooks for meme/viral reels while keeping image & cooldown guards intact."""
    if not isinstance(ns, dict) or ns.get("_VIRAL_INSTALLED"):
        return ns
    ns["_VIRAL_INSTALLED"] = True

    # Keep vision checks lean so batches don't waste calls.
    ns["MAX_JUDGED_PER_SCENE"] = min(int(ns.get("MAX_JUDGED_PER_SCENE", 2)), 2)

    orig_generate_script = ns.get("generate_script")
    orig_tts_mp3 = ns.get("tts_mp3")

    def wrapped_generate_script(article, research, topic_query="", voice_style=None):
        chosen_style = _pick_voice_style(voice_style or ns.get("VOICE_STYLE"))
        chosen_flavor = _pick_meme_flavor()
        ns["VOICE_STYLE"] = chosen_style
        ns["MEME_FLAVOR"] = chosen_flavor

        if chosen_style == "meme":
            # Give Gemini a clean shot using its existing cooldown state (do not reset GEMINI_COOLDOWN_UNTIL).
            if callable(orig_generate_script):
                meme_focus = (
                    f"{topic_query}\n"
                    f"Meme flavor: {chosen_flavor}. Keep chaotic meme energy ('what kind of...', 'cooked or valid?') "
                    "while keeping facts grounded in the article."
                ).strip()
                res = orig_generate_script(article, research, meme_focus, voice_style="meme")
                if isinstance(res, dict) and len(res.get("scenes") or []) == 5:
                    return _apply_meme_flavor_to_script(res, article, research, chosen_flavor)
            return _local_meme_script(article, research, chosen_flavor)

        if callable(orig_generate_script):
            return orig_generate_script(article, research, topic_query=topic_query, voice_style=chosen_style)
        return _local_meme_script(article, research, chosen_flavor)

    def wrapped_tts_mp3(text, out_mp3, voice_style=None, **kwargs):
        effective_style = (voice_style or ns.get("VOICE_STYLE") or "meme").strip().lower()
        if effective_style == "meme":
            kwargs.setdefault("rate", os.getenv("MEME_TTS_RATE", "+12%"))
            kwargs.setdefault("pitch", os.getenv("MEME_TTS_PITCH", "+1Hz"))
        if callable(orig_tts_mp3):
            return orig_tts_mp3(text, out_mp3, voice_style=effective_style, **kwargs)
        return None

    ns["generate_script"] = wrapped_generate_script
    ns["tts_mp3"] = wrapped_tts_mp3
    return ns
