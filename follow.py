"""follow.py - add-on for bot.py. Only adds, never removes.

Install: ONE line under the other install lines near the bottom of bot.py:

    import follow; follow.install(globals())

What it adds:
  1. a short spoken call to action at the end of every reel's voiceover
     ("Send this to a watch guy and follow for more."). It is part of the last
     scene's voice text, so the subtitles show it too and stay in sync.
  2. a follow line at the end of the Instagram caption.
Turn off with env FOLLOW_CTA=off. Never breaks a post: any error -> original behaviour.
"""

import os
import random

SPOKEN = [
    "Follow for a new watch every day.",
    "Send this to a watch guy, and follow for more.",
    "Follow, a new watch drops every day.",
    "Send this to someone who needs a new watch. Follow for more.",
    "Follow so you don't miss tomorrow's watch.",
]
CAPTION = [
    "Follow for a new watch every day ⌚",
    "Follow for daily watch drops ⌚ Send this to a watch guy.",
    "Follow for more watches like this ⌚",
]


def _on():
    return os.getenv("FOLLOW_CTA", "on").strip().lower() not in ("off", "0", "false", "no")


def _add_spoken(script):
    scenes = script.get("scenes") if isinstance(script, dict) else None
    if not scenes or not isinstance(scenes, list):
        return script
    last = min(len(scenes), 5) - 1          # bot.py renders at most 5 scenes
    sc = scenes[last]
    if not isinstance(sc, dict):
        return script
    voice = str(sc.get("voice") or "").strip()
    if not voice or "follow" in voice.lower():
        return script
    if voice[-1] not in ".!?":
        voice += "."
    sc["voice"] = f"{voice} {random.choice(SPOKEN)}"
    return script


def install(ns):
    if "generate_script" in ns:
        orig_gen = ns["generate_script"]

        def generate_script(*args, **kwargs):
            data = orig_gen(*args, **kwargs)
            if not _on():
                return data
            try:
                return _add_spoken(data)
            except Exception as e:                      # never break a post
                ns.get("log") and ns["log"].warning("follow: spoken CTA skipped (%s)", e)
                return data

        ns["generate_script"] = generate_script

    if "publish_reel_to_instagram" in ns:
        orig_pub = ns["publish_reel_to_instagram"]

        def publish_reel_to_instagram(video_url, caption, *args, **kwargs):
            try:
                if _on() and caption is not None and "follow" not in str(caption).lower():
                    extra = random.choice(CAPTION)
                    caption = (str(caption).rstrip() + "\n\n" + extra)[:2200]
            except Exception:
                pass
            return orig_pub(video_url, caption, *args, **kwargs)

        ns["publish_reel_to_instagram"] = publish_reel_to_instagram
