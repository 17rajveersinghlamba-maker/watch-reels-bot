"""showcase.py - add-on for bot.py (THE CHRONO ARCHIVE). Only adds, never removes.

Install: ONE line directly under the viral line near the bottom of bot.py:

    import viral; viral.install(globals())
    import showcase; showcase.install(globals())

What it adds: the "6 watches, 1 winner" ranking reel (3x2 grid, brand name on
top, big number underneath, a title across the middle, music only, watches pop
in one by one). It runs when the workflow's content_mode is `grid` (or
`showcase`). `reel` still runs the original bot untouched.

Look: everything is on screen from frame 0 (no fades), like the accounts that
work. Set env SHOWCASE_POP=1 to get the one-by-one pop-in instead.

Music priority: custom_audio input > your music/ folder > a famous public-domain
classical piece (Clair de Lune, Gymnopedie, ... from archive.org) > synth bed.
Optional: drop white-on-transparent brand logos in logos/<brand-slug>.png
(e.g. logos/patek-philippe.png) and they replace the text wordmark.
Optional: topic_query with 6+ comma-separated watches ("Rolex Submariner,
Omega Speedmaster, ...") builds that exact ranking.
"""

import hashlib
import html
import json
import os
import random
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from PIL import (Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter,
                 ImageFont, ImageOps, ImageStat)

W, H = 1080, 1920
CW = W // 3
ROWS = [(0, 950), (950, 970)]            # (top y, height) of each row band
FPS = 30
TOTAL_SEC = 10.0
FIRST_POP, POP_STEP, POP_DUR = 0.6, 0.85, 0.38
WATCH_W = 330
WATCH_BOX = [(315, 805), (170, 660)]     # watch y-range inside its row band
LOGO_Y = [255, 105]
NUM_Y = [852, 722]
TITLE_Y = 950
COND = 0.80                              # condensed look for the title

# ------------------------------------------------------------------
# data
# ------------------------------------------------------------------

BRANDS = {
    "F.P.Journe": {"keys": ["journe"], "mark": "F.P.JOURNE", "tag": "#fpjourne"},
    "Patek Philippe": {"keys": ["patek"], "mark": "PATEK PHILIPPE", "tag": "#patekphilippe"},
    "Audemars Piguet": {"keys": ["audemars"], "mark": "AP", "tag": "#audemarspiguet"},
    "A. Lange & Söhne": {"keys": ["lange"], "mark": "A. LANGE & SÖHNE", "tag": "#alange"},
    "Jaeger-LeCoultre": {"keys": ["lecoultre"], "mark": "JAEGER-LECOULTRE", "tag": "#jlc"},
    "Vacheron Constantin": {"keys": ["vacheron"], "mark": "VACHERON CONSTANTIN", "tag": "#vacheronconstantin"},
    "Breguet": {"keys": ["breguet"], "mark": "BREGUET", "tag": "#breguet"},
    "Blancpain": {"keys": ["blancpain"], "mark": "BLANCPAIN", "tag": "#blancpain"},
    "Rolex": {"keys": ["rolex"], "mark": "ROLEX", "tag": "#rolex"},
    "Omega": {"keys": ["omega"], "mark": "OMEGA", "tag": "#omega"},
    "Cartier": {"keys": ["cartier"], "mark": "CARTIER", "tag": "#cartier"},
    "Tudor": {"keys": ["tudor"], "mark": "TUDOR", "tag": "#tudor"},
    "IWC": {"keys": ["iwc"], "mark": "IWC", "tag": "#iwc"},
    "Grand Seiko": {"keys": ["grand seiko"], "mark": "GRAND SEIKO", "tag": "#grandseiko"},
    "Panerai": {"keys": ["panerai"], "mark": "PANERAI", "tag": "#panerai"},
    "Breitling": {"keys": ["breitling"], "mark": "BREITLING", "tag": "#breitling"},
    "Zenith": {"keys": ["zenith"], "mark": "ZENITH", "tag": "#zenith"},
    "TAG Heuer": {"keys": ["heuer"], "mark": "TAG HEUER", "tag": "#tagheuer"},
    "Seiko": {"keys": ["seiko"], "mark": "SEIKO", "tag": "#seiko"},
    "Casio": {"keys": ["casio"], "mark": "CASIO", "tag": "#gshock"},
    "Hamilton": {"keys": ["hamilton"], "mark": "HAMILTON", "tag": "#hamilton"},
    "Citizen": {"keys": ["citizen"], "mark": "CITIZEN", "tag": "#citizenwatch"},
    "Orient": {"keys": ["orient"], "mark": "ORIENT", "tag": "#orientwatch"},
    "Tissot": {"keys": ["tissot"], "mark": "TISSOT", "tag": "#tissot"},
    "Timex": {"keys": ["timex"], "mark": "TIMEX", "tag": "#timex"},
    "Swatch": {"keys": ["swatch"], "mark": "SWATCH", "tag": "#swatch"},
    "Baltic": {"keys": ["baltic"], "mark": "BALTIC", "tag": "#balticwatches"},
    "Jacob & Co": {"keys": ["jacob"], "mark": "JACOB & CO", "tag": "#jacobandco"},
    "Hublot": {"keys": ["hublot"], "mark": "HUBLOT", "tag": "#hublot"},
    "Richard Mille": {"keys": ["richard mille"], "mark": "RICHARD MILLE", "tag": "#richardmille"},
    "Piaget": {"keys": ["piaget"], "mark": "PIAGET", "tag": "#piaget"},
    "Nomos": {"keys": ["nomos"], "mark": "NOMOS", "tag": "#nomos"},
    "Longines": {"keys": ["longines"], "mark": "LONGINES", "tag": "#longines"},
    "Universal Genève": {"keys": ["universal gen"], "mark": "UNIVERSAL GENÈVE", "tag": "#universalgeneve"},
}

CORE_TAGS = ["#watches", "#watchesofinstagram", "#watchcollector", "#horology",
             "#watchnerd", "#wruw", "#watchfam", "#watchreels", "#chronoarchive"]

GODFATHER_POOL = ["F.P.Journe", "Patek Philippe", "Audemars Piguet",
                  "A. Lange & Söhne", "Jaeger-LeCoultre",
                  "Vacheron Constantin", "Breguet", "Blancpain"]
GODFATHER_HINTS = {
    "F.P.Journe": ["Chronometre Bleu", "Octa Lune", "Tourbillon Souverain"],
    "Patek Philippe": ["Nautilus", "Calatrava", "Aquanaut"],
    "Audemars Piguet": ["Royal Oak", "Royal Oak Offshore", "Code 11.59"],
    "A. Lange & Söhne": ["Lange 1", "Datograph", "Saxonia"],
    "Jaeger-LeCoultre": ["Reverso", "Master Ultra Thin", "Polaris"],
    "Vacheron Constantin": ["Overseas", "Patrimony", "Traditionnelle"],
    "Breguet": ["Classique", "Tradition", "Marine"],
    "Blancpain": ["Fifty Fathoms", "Villeret", "Air Command"],
}
# (query colour word, background palette)
GODFATHER_COLORS = [("blue", "blue"), ("grey", "noir"), ("green", "green"),
                    ("salmon", "gold"), ("red", "burgundy")]

ICONS = [("Rolex", "Submariner"), ("Omega", "Speedmaster Professional"),
         ("Cartier", "Tank"), ("Audemars Piguet", "Royal Oak"),
         ("Patek Philippe", "Nautilus"), ("Tudor", "Black Bay"),
         ("IWC", "Portugieser"), ("Jaeger-LeCoultre", "Reverso"),
         ("Grand Seiko", "Snowflake"), ("Panerai", "Luminor"),
         ("Breitling", "Navitimer"), ("Zenith", "El Primero"),
         ("TAG Heuer", "Monaco")]
EVERYDAY = [("Casio", "G-Shock DW-5600"), ("Seiko", "5 Sports"),
            ("Hamilton", "Khaki Field Mechanical"), ("Citizen", "Eco-Drive"),
            ("Orient", "Bambino"), ("Tissot", "PRX"), ("Timex", "Marlin"),
            ("Swatch", "Sistem51"), ("Baltic", "Aquascaphe")]

PALETTES = {  # ((row1 top, row1 bottom), (row2 top, row2 bottom))
    "noir": (((52, 52, 56), (14, 14, 16)), ((150, 150, 156), (98, 98, 104))),
    "blue": (((132, 172, 214), (78, 112, 166)), ((40, 66, 118), (18, 34, 72))),
    "gold": (((196, 156, 60), (150, 112, 38)), ((128, 98, 82), (84, 62, 52))),
    "green": (((46, 52, 56), (18, 22, 24)), ((52, 128, 96), (20, 70, 52))),
    "burgundy": (((118, 30, 44), (62, 14, 24)), ((58, 22, 30), (26, 10, 14))),
    "brown": (((124, 86, 58), (72, 48, 32)), ((60, 42, 32), (28, 19, 15))),
    "rose": (((204, 144, 122), (152, 98, 84)), ((98, 60, 56), (52, 31, 31))),
}

# Themed rankings. "attr" = six different brands sharing a colour/material/vibe;
# "single" = six models of one brand (the model name replaces the brand mark).
# check = ask the vision judge to confirm the colour/material too.
ATTR_THEMES = [
    {"id": "blue", "noun": "Blue Watch", "plural": "Blue Watches", "q": "blue dial", "check": True,
     "palettes": ["blue"], "pool": [
        ("Rolex", "Submariner Date Blue"), ("Patek Philippe", "Nautilus 5711 Blue"),
        ("Audemars Piguet", "Royal Oak Selfwinding Blue"), ("Omega", "Seamaster Diver 300M Blue"),
        ("Tudor", "Black Bay Blue"), ("Cartier", "Santos de Cartier Blue"),
        ("Vacheron Constantin", "Overseas Blue"), ("Jaeger-LeCoultre", "Reverso Blue"),
        ("IWC", "Portugieser Chronograph Blue"), ("Breitling", "Navitimer Blue"),
        ("Zenith", "Defy Skyline Blue"), ("Grand Seiko", "Blue Dial Spring Drive"),
        ("Hublot", "Big Bang Blue"),
        ("Breguet", "Classique Blue"),
        ("Piaget", "Altiplano Blue"),
        ("Richard Mille", "RM Blue"),
        ("Jacob & Co", "Astronomia Blue")]},
    {"id": "red", "noun": "Red Watch", "plural": "Red Watches", "q": "red dial", "check": True,
     "palettes": ["burgundy"], "pool": [
        ("Rolex", "Oyster Perpetual Coral Red"), ("Audemars Piguet", "Royal Oak Burgundy"),
        ("Jacob & Co", "Astronomia Red"), ("Hublot", "Big Bang Red Magic"),
        ("Tudor", "Black Bay Burgundy"), ("Richard Mille", "RM Red"),
        ("Omega", "Speedmaster Red"), ("Cartier", "Santos Red"),
        ("Breitling", "Navitimer Red"), ("TAG Heuer", "Monaco Red")]},
    {"id": "brown", "noun": "Brown Watch", "plural": "Brown Watches", "q": "brown dial", "check": True,
     "palettes": ["brown"], "pool": [
        ("Rolex", "Datejust Chocolate"), ("Patek Philippe", "Calatrava Brown"),
        ("Omega", "Speedmaster Brown"), ("Cartier", "Tank Brown"),
        ("Tudor", "Black Bay Bronze"), ("IWC", "Pilot's Watch Brown"),
        ("Jaeger-LeCoultre", "Reverso Brown"), ("Vacheron Constantin", "Patrimony Brown"),
        ("Breitling", "Navitimer Brown"), ("Longines", "Heritage Brown"),
        ("A. Lange & Söhne", "Saxonia Brown"),
        ("Breguet", "Classique Brown"),
        ("Piaget", "Altiplano Brown"),
        ("Blancpain", "Villeret Brown"),
        ("Audemars Piguet", "Royal Oak Brown")]},
    {"id": "gold", "noun": "Gold Watch", "plural": "Gold Watches", "q": "yellow gold", "check": True,
     "palettes": ["gold", "noir"], "pool": [
        ("Rolex", "Day-Date Yellow Gold"), ("Patek Philippe", "Calatrava Yellow Gold"),
        ("Audemars Piguet", "Royal Oak Yellow Gold"), ("Cartier", "Tank Yellow Gold"),
        ("Omega", "Constellation Yellow Gold"), ("Vacheron Constantin", "Patrimony Yellow Gold"),
        ("Jaeger-LeCoultre", "Master Ultra Thin Yellow Gold"), ("Piaget", "Altiplano Yellow Gold"),
        ("Breguet", "Classique Yellow Gold"), ("Hublot", "Big Bang Gold"),
        ("A. Lange & Söhne", "Lange 1 Yellow Gold"),
        ("Blancpain", "Villeret Yellow Gold"),
        ("Panerai", "Luminor Goldtech"),
        ("Zenith", "Chronomaster Gold")]},
    {"id": "rosegold", "noun": "Rose Gold Watch", "plural": "Rose Gold Watches", "q": "rose gold",
     "check": True, "palettes": ["rose", "brown"], "pool": [
        ("Patek Philippe", "Calatrava Rose Gold"), ("A. Lange & Söhne", "Lange 1 Rose Gold"),
        ("Vacheron Constantin", "Patrimony Rose Gold"), ("Jaeger-LeCoultre", "Reverso Rose Gold"),
        ("Audemars Piguet", "Royal Oak Rose Gold"), ("Rolex", "Day-Date Everose Gold"),
        ("Omega", "Constellation Rose Gold"), ("Cartier", "Santos Rose Gold"),
        ("Breguet", "Tradition Rose Gold"), ("IWC", "Portugieser Red Gold"),
        ("Hublot", "Big Bang King Gold"), ("Piaget", "Altiplano Rose Gold"),
        ("Panerai", "Luminor Goldtech Rose")]},
    {"id": "titanium", "noun": "Titanium Watch", "plural": "Titanium Watches", "q": "titanium",
     "check": True, "palettes": ["noir", "blue"], "pool": [
        ("Rolex", "Yacht-Master RLX Titanium"), ("Omega", "Seamaster Titanium"),
        ("Tudor", "Pelagos Titanium"), ("IWC", "Pilot's Watch Titanium"),
        ("Panerai", "Luminor Titanium"), ("Grand Seiko", "Titanium Spring Drive"),
        ("Audemars Piguet", "Royal Oak Offshore Titanium"), ("Richard Mille", "RM Titanium"),
        ("Hublot", "Big Bang Titanium"), ("Breitling", "Avenger Titanium"),
        ("Zenith", "Defy Titanium"), ("Citizen", "Titanium Eco-Drive")]},
    {"id": "green", "noun": "Green Watch", "plural": "Green Watches", "q": "green dial", "check": True,
     "palettes": ["green"], "pool": [
        ("Rolex", "Submariner Green"), ("Patek Philippe", "Nautilus Green"),
        ("Audemars Piguet", "Royal Oak Green"), ("Omega", "Seamaster Green"),
        ("Tudor", "Black Bay Green"), ("Cartier", "Santos Green"),
        ("Vacheron Constantin", "Overseas Green"), ("IWC", "Pilot's Watch Green"),
        ("Grand Seiko", "Green Dial"), ("Zenith", "Defy Skyline Green"),
        ("A. Lange & Söhne", "Lange 1 Green"), ("Jaeger-LeCoultre", "Polaris Green"),
        ("Piaget", "Polo Green"),
        ("Blancpain", "Fifty Fathoms Green")]},
    {"id": "black", "noun": "Black Watch", "plural": "Black Watches", "q": "black dial", "check": True,
     "palettes": ["noir"], "pool": [
        ("Rolex", "Daytona Black"), ("Patek Philippe", "Aquanaut Black"),
        ("Audemars Piguet", "Royal Oak Offshore Black"), ("Omega", "Speedmaster Black"),
        ("Tudor", "Black Bay Black"), ("Cartier", "Tank Black"),
        ("IWC", "Big Pilot Black"), ("Panerai", "Luminor Black"),
        ("Hublot", "Big Bang All Black"), ("Richard Mille", "RM Black Ceramic"),
        ("Breitling", "Navitimer Black"), ("Jacob & Co", "Astronomia Black"),
        ("Vacheron Constantin", "Overseas Black"),
        ("Jaeger-LeCoultre", "Reverso Duoface Black"),
        ("A. Lange & Söhne", "Datograph Black"),
        ("Breguet", "Classique Black")]},
    {"id": "vintage", "noun": "Vintage Watch", "plural": "Vintage Watches", "q": "vintage", "check": False,
     "palettes": ["brown", "gold"], "pool": [
        ("Rolex", "Submariner 5513 Vintage", "H"), ("Omega", "Speedmaster 105.012 Vintage"),
        ("Patek Philippe", "Calatrava 96 Vintage"), ("TAG Heuer", "Heuer Carrera 2447 Vintage"),
        ("Universal Genève", "Compax Vintage"), ("Cartier", "Tank Louis Vintage", "M"),
        ("Longines", "Vintage Chronograph"), ("Jaeger-LeCoultre", "Memovox Vintage"),
        ("Audemars Piguet", "Royal Oak 5402 Vintage"), ("Vacheron Constantin", "Vintage Chronograph"),
        ("Breitling", "Navitimer Vintage"), ("Zenith", "El Primero Vintage")]},
    {"id": "elegant", "noun": "Elegant Watch", "plural": "Elegant Watches", "q": "dress watch",
     "check": False, "palettes": ["noir", "gold", "brown"], "pool": [
        ("Patek Philippe", "Calatrava"), ("Vacheron Constantin", "Patrimony"),
        ("Jaeger-LeCoultre", "Master Ultra Thin"), ("Breguet", "Classique"),
        ("A. Lange & Söhne", "1815"), ("Piaget", "Altiplano"), ("Cartier", "Tank"),
        ("Nomos", "Tangente"), ("Blancpain", "Villeret"), ("Audemars Piguet", "Jules Audemars")]},
]

SINGLE_THEMES = [
    {"id": "rolex", "brand": "Rolex", "palettes": ["green", "gold", "noir"], "models": [
        "Submariner", "Daytona", "GMT-Master II", "Datejust", "Day-Date", "Explorer",
        "Sky-Dweller", "Yacht-Master", "Sea-Dweller"]},
    {"id": "jlc", "brand": "Jaeger-LeCoultre", "palettes": ["blue", "noir", "brown"], "models": [
        "Reverso", "Master Ultra Thin", "Polaris", "Master Control", "Duometre",
        "Reverso Tribute Duoface", "Master Calendar", "Reverso Tribute"]},
    {"id": "iwc", "brand": "IWC", "palettes": ["blue", "noir", "green"], "models": [
        "Portugieser", "Big Pilot", "Pilot's Watch Mark XX", "Portofino", "Aquatimer",
        "Ingenieur", "Da Vinci", "Spitfire"]},
    {"id": "jacob", "brand": "Jacob & Co", "palettes": ["burgundy", "noir", "gold"], "models": [
        "Astronomia", "Epic X", "Opera", "Billionaire", "Twin Turbo", "Brilliant",
        "Palatial", "Bugatti Chiron Tourbillon"]},
    {"id": "omega", "brand": "Omega", "palettes": ["blue", "noir"], "models": [
        "Speedmaster", "Seamaster 300", "Aqua Terra", "Constellation",
        "Planet Ocean", "Railmaster", "Seamaster Diver 300M"]},
    {"id": "patek", "brand": "Patek Philippe", "palettes": ["blue", "noir", "gold"], "models": [
        "Nautilus", "Aquanaut", "Calatrava", "Perpetual Calendar Chronograph",
        "Grand Complications", "Twenty~4", "Golden Ellipse", "World Time"]},
    {"id": "ap", "brand": "Audemars Piguet", "palettes": ["blue", "noir", "green"], "models": [
        "Royal Oak", "Royal Oak Offshore", "Code 11.59", "Royal Oak Concept",
        "Royal Oak Perpetual Calendar", "Royal Oak Jumbo"]},
    {"id": "cartier", "brand": "Cartier", "palettes": ["burgundy", "gold", "noir"], "models": [
        "Tank", "Santos", "Ballon Bleu", "Pasha", "Panthère", "Crash", "Tank Française"]},
    {"id": "vacheron", "brand": "Vacheron Constantin", "palettes": ["noir", "blue", "gold"], "models": [
        "Overseas", "Patrimony", "Traditionnelle", "Fiftysix", "Historiques American 1921",
        "Métiers d'Art"]},
    {"id": "lange", "brand": "A. Lange & Söhne", "palettes": ["noir", "gold", "brown"], "models": [
        "Lange 1", "Saxonia", "Datograph", "Zeitwerk", "Odysseus", "1815", "Richard Lange"]},
]

HAUTE = {"Patek Philippe", "Audemars Piguet", "Vacheron Constantin", "A. Lange & Söhne",
         "F.P.Journe", "Breguet", "Blancpain", "Richard Mille", "Jacob & Co", "Piaget",
         "Jaeger-LeCoultre", "Universal Genève"}

NOT_PRODUCT = ("screenshot", "screen-shot", "screen_shot", "thumbnail", "thumb_",
               "logo", "banner", "cover", "hero", "og-image", "avatar", "collage",
               "sprite", "icon", "favicon", "/ads/", "advert", "infographic", "chart",
               "newsletter", "article", "review", "news")

TRUSTED = os.getenv("SHOWCASE_TRUSTED_SITE", "thewatchpages.com").strip().lower()

GOOD_HOSTS = ("patek.com", "audemarspiguet", "vacheron-constantin", "alange-soehne",
              "jaeger-lecoultre", "fpjourne", "breguet.com", "rolex.com", "omegawatches",
              "cartier.com", "tudorwatch", "chrono24", "hodinkee", "watchbase",
              "ablogtowatch", "monochrome-watches", "fratellowatches", "wornandwound",
              "swisswatchexpo", "watchesofswitzerland", "iwc.com", "grand-seiko",
              "seikowatches", "hamiltonwatch", "tissotwatches", "timex.com")
BAD_META = ("side view", "caseback", "case back", "case-back", "back view", "back-view", "rear view", "rear-view", "movement", "exhibition", "profile", "angled", "profile view", "three quarter", "3/4", "lifestyle", "logo", "wallpaper", "collection", "comparison", " vs ", "poster",
            "drawing", "sketch", "render", "clipart", "vector", "icon", "wrist",
            "on hand", "box set", "strap only", "lot of", "group", "replica", "fake",
            "clone", "aliexpress", "dhgate", "alibaba", "aaa quality", "1:1")

QUESTIONS = [
    "Which one are you taking home? Drop your number below.",
    "Pick one. Only one. Comment your number.",
    "Rank them 1 to 6 in the comments. No ties.",
    "Be honest, which number wins? Tell me why.",
]
SHARES = [
    "Send this to the friend who would argue about number one.",
    "Save this, then send it to your watch friend.",
    "Tag the person who would pick differently.",
]


# ------------------------------------------------------------------
# small helpers
# ------------------------------------------------------------------

def _font(size, serif=False):
    base = "/usr/share/fonts/truetype/dejavu/"
    names = ["DejaVuSerif-Bold.ttf"] if serif else ["DejaVuSansCondensed-Bold.ttf", "DejaVuSans-Bold.ttf"]
    cands = [base + n for n in names] + [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf" if serif
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for p in cands:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _lum(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _keys(brand):
    info = BRANDS.get(brand)
    if info:
        return info["keys"]
    toks = [t for t in re.findall(r"[a-z0-9]{4,}", brand.lower())]
    return toks or [brand.lower()]


_GENERIC = {"watch", "watches", "gold", "steel", "blue", "black", "green", "red", "brown",
            "dial", "rose", "yellow", "titanium", "vintage", "white", "and", "the", "date",
            "master", "chronograph", "automatic"}


def _model_toks(model):
    return [t for t in re.findall(r"[a-z0-9]{3,}", str(model).lower()) if t not in _GENERIC]


def _identity_ok(blob, slot):
    """Brand must appear; the model's name must appear; a SIBLING model's name
    (another slot of the same brand) must not appear without ours."""
    if not any(k in blob for k in _keys(slot["brand"])):
        return False
    own = slot.get("model", "")
    mt = _model_toks(own)
    if mt and not any(t in blob for t in mt):
        return False
    own_l = str(own).lower()
    for other in slot.get("others", []):
        ol = str(other).lower()
        if ol and ol != own_l and ol in blob and own_l not in blob:
            return False
    return True


def _wrong_brand(blob, brand):
    own = _keys(brand)
    if any(k in blob for k in own):
        return False
    for b, info in BRANDS.items():
        if b == brand:
            continue
        for k in info["keys"]:
            if any(k in o or o in k for o in own):
                continue
            if k in blob:
                return True
    return False


def _fp(img):
    return bytes(p // 24 for p in img.convert("L").resize((9, 9)).tobytes())


def _measure(text, font, tracking):
    return sum(font.getlength(ch) for ch in text) + tracking * max(0, len(text) - 1)


def _tracked(draw, center, text, font, fill, tracking=2):
    x = center[0] - _measure(text, font, tracking) / 2
    for ch in text:
        draw.text((x, center[1]), ch, font=font, fill=fill, anchor="lm")
        x += font.getlength(ch) + tracking


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ------------------------------------------------------------------
# finding + cutting out the watch photos
# ------------------------------------------------------------------

def _bing(ns, query, limit=30):
    out = []
    try:
        r = ns["SESSION"].get(
            "https://www.bing.com/images/async",
            params={"q": query, "first": "0", "count": str(limit),
                    "adlt": "off", "mmasync": "1"},
            headers={"Referer": "https://www.bing.com/images"}, timeout=20)
        if not r.ok:
            return out
        txt = html.unescape(r.text)
        for chunk in txt.split('class="iusc"')[1:]:
            m = re.search(r'"murl":"(https?://[^"]+)"', chunk)
            if not m:
                continue
            t = re.search(r'"t":"(.*?)"', chunk)
            title = t.group(1) if t else ""
            pu = re.search(r'"purl":"(https?://[^"]+)"', chunk)
            out.append({"url": m.group(1),
                        "meta": (title + " " + m.group(1) + " " + (pu.group(1) if pu else "")).lower(),
                        "search_query": query})
    except Exception as exc:
        ns["log"].warning("Bing image search failed (%s): %s", query, exc)
    return out


_DDG = {"slow": 0}


def _gather(ns, query):
    items, seen = [], set()
    sources = []
    if _DDG["slow"] < 2:
        t0 = time.time()
        try:
            res = ns["ddg_image_search"](query, limit=12) or []
            sources.append(res)
            if not res and time.time() - t0 > 12:
                _DDG["slow"] += 1
                if _DDG["slow"] >= 2:
                    ns["log"].warning("SHOWCASE DuckDuckGo timing out, using Bing only for this run")
        except Exception as exc:
            _DDG["slow"] += 1
            ns["log"].warning("DDG image search failed (%s): %s", query, exc)
    sources.append(_bing(ns, query))
    for src in sources:
        for it in src:
            u = it.get("url")
            if u and u not in seen:
                seen.add(u)
                items.append(it)
    return items


SITE_SEARCHES = ["https://www.{h}/?s={q}", "https://www.{h}/search?q={q}",
                 "https://www.{h}/search/?q={q}", "https://www.{h}/search?query={q}"]
_SITE = {"tpl": None, "dead": False}


def _site_images(ns, slot):
    """Search the trusted site itself, open the best matching watch pages and
    return their product photos. Fails fast; never raises."""
    if not TRUSTED or _SITE["dead"]:
        return []
    S, log = ns["SESSION"], ns["log"]
    base = f"{slot['brand']} {slot.get('model', '')}".strip()
    toks = [t for t in re.findall(r"[a-z0-9]{3,}", base.lower())
            if t not in {"watch", "gold", "blue", "black", "green", "dial"}]
    tpls = [_SITE["tpl"]] if _SITE["tpl"] else SITE_SEARCHES
    html_txt = ""
    for tpl in tpls:
        try:
            url = tpl.format(h=TRUSTED, q=quote(base))
            r = S.get(url, timeout=8)
            if r.ok and "/watches/" in r.text:
                _SITE["tpl"], html_txt = tpl, r.text
                break
        except Exception:
            continue
    if not html_txt:
        if not _SITE["tpl"]:
            _SITE["dead"] = True
            log.warning("SHOWCASE %s search pages not usable, using image search only", TRUSTED)
        return []
    links = []
    for m in re.finditer(r'href=["\']((?:https?://[^"\']*?)?/watches/[^"\'#?]+)', html_txt):
        u = m.group(1)
        u = u if u.startswith("http") else f"https://www.{TRUSTED}{u}"
        if u not in links:
            links.append(u)
    keys = _keys(slot["brand"])

    def rank(u):
        slug = u.lower()
        return (any(k.replace(" ", "-") in slug for k in keys),
                sum(t in slug for t in toks))
    links.sort(key=rank, reverse=True)
    out = []
    for u in links[:4]:
        if not rank(u)[0]:
            continue
        try:
            pg = S.get(u, timeout=10)
            if not pg.ok:
                continue
            imgs = re.findall(r'<meta[^>]+og:image[^>]+content=["\']([^"\']+)', pg.text)
            imgs += re.findall(r'(https://cdn\.' + re.escape(TRUSTED) + r'/app/uploads/[^"\'\s)]+\.(?:jpe?g|png|webp))', pg.text)
            for im in dict.fromkeys(imgs):
                out.append({"url": im, "meta": (u + " " + im).lower(), "search_query": "site"})
        except Exception:
            continue
    return out


def _score(item, slot):
    blob = (str(item.get("meta", "")) + " " + str(item.get("url", ""))).lower()
    s = 0
    if any(k in blob for k in _keys(slot["brand"])):
        s += 60
    toks = re.findall(r"[a-z0-9]{3,}", slot.get("model", "").lower())
    s += 12 * sum(t in blob for t in toks)
    if any(h in blob for h in GOOD_HOSTS):
        s += 10
    s += sum(4 for t in ("white background", "isolated", "cutout", "studio", "front") if t in blob)
    s -= sum(40 for t in BAD_META if t in blob)
    if _wrong_brand(blob, slot["brand"]):
        s -= 200
    return s


def _fetch_image(ns, url):
    try:
        if not ns["is_photo_url"](url):
            return None
        r = ns["SESSION"].get(url, timeout=14)
        if not r.ok or len(r.content) < 8000:
            return None
        im = ns["load_image_bytes"](r.content)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, (255, 255, 255))
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        else:
            im = im.convert("RGB")
        if min(im.size) < 380 or max(im.size) < 520:
            return None
        ratio = im.width / float(im.height)
        if not 0.6 <= ratio <= 1.6:          # screenshots / banners are wide
            return None
        im.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
        return im
    except Exception:
        return None


def _largest_blob(mask, max_labels=250):
    """Keep only the biggest connected foreground shape (pure PIL, flood fill).
    Drops stray paper scraps and light patches that are not part of the watch."""
    m = mask.point(lambda p: 255 if p > 128 else 0)
    w, h = m.size
    px = m.load()
    best_label, best_area, label = None, 0, 2
    for y in range(h):
        for x in range(w):
            if px[x, y] == 255:
                if label > max_labels:
                    break
                ImageDraw.floodfill(m, (x, y), label, thresh=0)
                area = m.histogram()[label]
                if area > best_area:
                    best_label, best_area = label, area
                label += 1
    if best_label is None:
        return m
    return m.point(lambda p: 255 if p == best_label else 0)


def _straighten(art):
    """Rotate so the strap axis is vertical (skip round, strapless shapes)."""
    import math
    try:
        m = art.getchannel("A").resize((100, max(1, int(100 * art.height / art.width))))
        w, h = m.size
        px = m.load()
        pts = [(x, y) for y in range(h) for x in range(w) if px[x, y] > 128]
        if len(pts) < 200:
            return art
        n = float(len(pts))
        cx = sum(x for x, _ in pts) / n
        cy = sum(y for _, y in pts) / n
        sxx = sum((x - cx) ** 2 for x, _ in pts) / n
        syy = sum((y - cy) ** 2 for _, y in pts) / n
        sxy = sum((x - cx) * (y - cy) for x, y in pts) / n
        tr, det = sxx + syy, sxx * syy - sxy * sxy
        disc = math.sqrt(max(0.0, tr * tr / 4 - det))
        l1, l2 = tr / 2 + disc, max(1e-6, tr / 2 - disc)
        if l1 / l2 < 1.3:
            return art
        ang = 0.5 * math.degrees(math.atan2(2 * sxy, sxx - syy))   # major axis angle from +x
        tilt = ang - 90 if ang > 0 else ang + 90                    # deviation from vertical
        if abs(tilt) < 2.0 or abs(tilt) > 25:
            return art
        out = art.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True)
        bb = out.getchannel("A").point(lambda p: 255 if p > 20 else 0).getbbox()
        return out.crop(bb) if bb else art
    except Exception:
        return art


def _cutout(img):
    """RGBA watch on transparent background, or None if the photo is not a
    clean light studio shot (flood fill from the edges, so white dials inside
    the watch survive)."""
    try:
        im = img.copy()
        im.thumbnail((800, 800), Image.Resampling.LANCZOS)
        w, h = im.size
        corners = [im.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
        if any(min(c) < 205 for c in corners):
            return None
        marker = (255, 0, 255)
        work = im.copy()
        seeds = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                 (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]
        for s in seeds:
            px = work.getpixel(s)
            if px != marker and min(px) >= 200:
                ImageDraw.floodfill(work, s, marker, thresh=60)
        diff = ImageChops.difference(work, Image.new("RGB", work.size, marker)).convert("L")
        bg = diff.point(lambda p: 255 if p < 10 else 0)
        frac_bg = bg.histogram()[255] / float(w * h)
        if frac_bg < 0.25 or frac_bg > 0.97:
            return None
        mask = ImageOps.invert(bg).filter(ImageFilter.MedianFilter(5))
        mask = _largest_blob(mask)
        mask = mask.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MinFilter(3))
        mask = mask.filter(ImageFilter.GaussianBlur(1.0))
        bbox = mask.point(lambda p: 255 if p > 60 else 0).getbbox()
        if not bbox:
            return None
        bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if bw < 0.12 * w or bh < 0.2 * h or not 0.42 < bw / float(bh) < 1.25:
            return None
        pad = 3
        box = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
               min(w, bbox[2] + pad), min(h, bbox[3] + pad))
        sub_im, sub_mask = im.crop(box), mask.crop(box)
        hard = sub_mask.point(lambda p: 255 if p > 128 else 0)
        area = hard.histogram()[255]
        if area < 0.5 * sub_im.width * sub_im.height:      # thin shapes / lettering
            return None
        gray = sub_im.convert("L")
        if ImageStat.Stat(gray, mask=hard).stddev[0] < 35:   # flat graphics, not a watch
            return None
        dark = gray.point(lambda p: 255 if p < 235 else 0)
        if ImageChops.multiply(dark, hard).histogram()[255] < 0.6 * area:   # mostly white = logo
            return None
        ring = ImageChops.subtract(hard, hard.filter(ImageFilter.MinFilter(9)))
        ring_n = ring.histogram()[255]
        if ring_n and ImageChops.multiply(gray.point(lambda p: 255 if p > 228 else 0),
                                          ring).histogram()[255] > 0.25 * ring_n:
            return None                                      # leftover white background on the edge
        art = sub_im.convert("RGBA")
        art.putalpha(sub_mask)
        if art.height < 240:
            return None
        return _straighten(art)
    except Exception:
        return None


def _card(img):
    """Last resort when a photo is not a studio shot: rounded photo card."""
    c = ImageOps.fit(img, (WATCH_W, 490), Image.Resampling.LANCZOS).convert("RGBA")
    m = Image.new("L", c.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, c.width - 1, c.height - 1), radius=26, fill=255)
    c.putalpha(m)
    return c


_JUDGE = {"used": 0, "fails": 0, "dead": False}
JUDGE_BUDGET = int(os.getenv("SHOWCASE_JUDGE_BUDGET", "12"))


def _judge(ns, img, slot):
    if _JUDGE["dead"] or _JUDGE["used"] >= JUDGE_BUDGET:
        return None
    _JUDGE["used"] += 1
    try:
        have_ai = ns["_gemini_available"]() or (ns.get("FALLBACK_API_KEY") and ns.get("FALLBACK_BASE_URL"))
        if not have_ai:
            return None
        small = img.copy()
        small.thumbnail((640, 640), Image.Resampling.LANCZOS)
        want = f"{slot['brand']} {slot.get('model', '')}".strip()
        prompt = (
            "You screen photos for a watch ranking graphic. Wanted: one "
            f"{want} wristwatch, product-photo style.\n"
            "Return JSON only: {\"is_watch\":true,\"single_watch\":true,"
            "\"clean_photo\":true,\"front_view\":true,\"brand_matches\":true,\"score\":0}\n"
            "is_watch=false for tools, logos, boxes, people, drawings. "
            "front_view=true only if the dial faces the camera straight on, not from the side, back, angled or strap-only. "
            "single_watch=false if several watches. clean_photo=false for "
            "watermarks, text overlays, collages. brand_matches=true only if "
            "you recognise it (or its dial text) as that brand, null if "
            "unsure, false if clearly another brand. score 0-100 for how good "
            "it is for this graphic.")
        if slot.get("check") and slot.get("color"):
            prompt += (f" Also add \"color_matches\": true if the watch clearly looks "
                       f"{slot['color']}, false if it clearly does not.")
        v = ns["gemini_json"](prompt, temperature=0.1, timeout=30, images=[small])
        empty = isinstance(v, dict) and v.get("is_watch") is False and not int(v.get("score") or 0)
        if not isinstance(v, dict) or "score" not in v or "is_watch" not in v or empty:
            _JUDGE["fails"] += 1
            if _JUDGE["fails"] >= 3:
                _JUDGE["dead"] = True
                ns["log"].warning("SHOWCASE vision check off for this run (quota/errors)")
            return None
        return v
    except Exception:
        _JUDGE["fails"] += 1
        return None


def _verdict_ok(v):
    try:
        score = int(v.get("score") or 0)
    except Exception:
        score = 0
    return (v.get("is_watch") is True and v.get("single_watch") is not False
            and v.get("front_view") is True and v.get("brand_matches") is True
            and v.get("clean_photo") is not False
            and v.get("brand_matches") is not False
            and v.get("color_matches") is not False and score >= 55)


def _w(text):
    text = re.sub(r"\s+", " ", text).strip()
    return text if text.lower().endswith("watch") else text + " watch"


def _queries(slot):
    b, m, c = slot["brand"], slot.get("model", ""), slot.get("color", "")
    base = f"{b} {m}".strip()
    qs = []
    if c:
        qs += [_w(f"{base} {c}"), _w(f"{b} {c}")]
    qs += [_w(f"{base} white background"), f"{base} official photo", base]
    seen, out = set(), []
    for q in qs:
        q = re.sub(r"\s+", " ", q).strip()
        if q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def _fill_slot(ns, slot, seen_urls, seen_fps, budget=100):
    log = ns["log"]
    end = time.time() + budget
    keys = _keys(slot["brand"])
    best_card = None
    judged = 0
    if TRUSTED:
        base = f"{slot['brand']} {slot.get('model', '')}".strip()
        for q in ("DIRECT", f"site:{TRUSTED} {base}", f"site:{TRUSTED} {slot['brand']} {slot.get('color', '')}"):
            if time.time() > end:
                break
            log.info("SHOWCASE %s | trusted search: %s", slot["brand"], q)
            if q == "DIRECT":
                cands = [c for c in _site_images(ns, slot) if c["url"] not in seen_urls]
            else:
                cands = [c for c in _gather(ns, q)
                         if c.get("url") and c["url"] not in seen_urls
                         and TRUSTED in (str(c.get("meta", "")) + " " + c["url"]).lower()]
            cands.sort(key=lambda c: _score(c, slot), reverse=True)
            for c in cands[:8]:
                blob = (str(c.get("meta", "")) + " " + c["url"]).lower()
                if (_wrong_brand(blob, slot["brand"]) or any(t in blob for t in NOT_PRODUCT)
                        or not _identity_ok(blob, slot)):
                    continue
                seen_urls.add(c["url"])
                img = _fetch_image(ns, c["url"])
                if img is None:
                    continue
                fp = _fp(img)
                art = _cutout(img)
                if fp in seen_fps or art is None:
                    continue
                verdict = _judge(ns, img, slot)
                if verdict is None or not _verdict_ok(verdict):
                    log.info("SHOWCASE %s | trusted photo not confirmed: %s", slot["brand"],
                             str(verdict)[:160])
                    continue
                seen_fps.add(fp)
                log.info("SHOWCASE %s | picked (trusted) %s", slot["brand"], c["url"][:120])
                return {"art": art, "card": None, "kind": "cutout"}
    for qi, q in enumerate(_queries(slot), 1):
        if time.time() > end:
            break
        log.info("SHOWCASE %s | search %d: %s", slot["brand"], qi, q)
        cands = [c for c in _gather(ns, q) if c.get("url") and c["url"] not in seen_urls]
        cands.sort(key=lambda c: _score(c, slot), reverse=True)
        tried = 0
        for c in cands:
            if tried >= 10 or time.time() > end:
                break
            blob = (str(c.get("meta", "")) + " " + c["url"]).lower()
            if _wrong_brand(blob, slot["brand"]):
                continue
            if any(t in blob for t in NOT_PRODUCT):
                continue
            seen_urls.add(c["url"])
            tried += 1
            img = _fetch_image(ns, c["url"])
            if img is None:
                continue
            fp = _fp(img)
            if fp in seen_fps:
                continue
            brand_hit = any(k in blob for k in keys)
            if not _identity_ok(blob, slot):
                continue
            art = _cutout(img)
            if art is None:
                if best_card is None and brand_hit:
                    best_card = (img, fp)
                continue
            verdict = _judge(ns, img, slot) if judged < 6 else None
            if verdict is not None:
                judged += 1
                if not _verdict_ok(verdict):
                    log.info("SHOWCASE %s | rejected by vision: %s", slot["brand"],
                             str(verdict)[:160])
                    continue
            else:
                continue                 # no vision verdict: never pick an unverified photo
            seen_fps.add(fp)
            log.info("SHOWCASE %s | picked %s", slot["brand"], c["url"][:120])
            return {"art": art, "card": None, "kind": "cutout"}
    return {"art": None, "card": None, "kind": "none"}


def _assemble(ns, plan):
    seen_urls, seen_fps = set(), set()
    spares = list(plan["spares"])
    items = []
    for slot in plan["slots"]:
        res = _fill_slot(ns, slot, seen_urls, seen_fps)
        while res["art"] is None and spares:
            sp = spares.pop(0)
            ns["log"].warning("SHOWCASE no clean photo for %s, swapping in %s",
                              slot["brand"], sp["brand"])
            r2 = _fill_slot(ns, sp, seen_urls, seen_fps)
            if r2["art"] is not None:
                slot, res = sp, r2
        if res["art"] is not None:
            art, kind = res["art"], "cutout"
        elif res["card"] is not None:
            seen_fps.add(res["card"][1])
            art, kind = _card(res["card"][0]), "card"
            ns["log"].warning("SHOWCASE using photo card for %s", slot["brand"])
        else:
            raise RuntimeError(f"No usable image found for {slot['brand']}")
        items.append({"slot": slot, "art": art, "kind": kind})
    return items


# ------------------------------------------------------------------
# drawing
# ------------------------------------------------------------------

def _background(pal):
    img = Image.new("RGB", (W, H))
    for r, (y0, rh) in enumerate(ROWS):
        top, bot = pal[r]
        g = Image.linear_gradient("L").resize((CW, rh))
        for c, k in enumerate((0.92, 1.06, 0.86)):
            tile = Image.composite(Image.new("RGB", (CW, rh), bot),
                                   Image.new("RGB", (CW, rh), top), g)
            img.paste(ImageEnhance.Brightness(tile).enhance(k), (c * CW, y0))
    return img


def _ink(pal, row):
    avg = [(a + b) / 2 for a, b in zip(*pal[row])]
    return (30, 36, 50, 255) if _lum(avg) > 118 else (238, 224, 192, 255)


def _draw_mark(layer, brand, row, ink, root, label=""):
    cx, cy = CW // 2, LOGO_Y[row]
    logo = Path(root) / "logos" / f"{_slug(brand)}.png"
    if logo.exists() and not label:
        try:
            lg = Image.open(logo).convert("RGBA")
            s = min(260 / lg.width, 110 / lg.height)
            lg = lg.resize((max(1, int(lg.width * s)), max(1, int(lg.height * s))),
                           Image.Resampling.LANCZOS)
            layer.alpha_composite(lg, (cx - lg.width // 2, cy - lg.height // 2))
            return
        except Exception:
            pass
    d = ImageDraw.Draw(layer)
    mark = label.upper() if label else (BRANDS.get(brand, {}).get("mark") or brand.upper())
    if len(mark) <= 3:
        _tracked(d, (cx, cy), mark, _font(76, True), ink, 4)
        return
    maxw = CW - 56
    lines, size = [mark], 34
    while size > 22 and _measure(mark, _font(size, True), 2) > maxw:
        size -= 2
    if _measure(mark, _font(size, True), 2) > maxw:
        words = mark.split()
        half = max(1, len(words) // 2)
        lines = [" ".join(words[:half]), " ".join(words[half:])]
        size = 30
        while size > 18 and max(_measure(l, _font(size, True), 2) for l in lines) > maxw:
            size -= 2
    f = _font(size, True)
    for i, line in enumerate(lines):
        _tracked(d, (cx, cy + (i - (len(lines) - 1) / 2) * (size + 8)), line, f, ink, 2)


def _italic(text, size, fill):
    f = _font(size)
    tmp = Image.new("RGBA", (size * 2, int(size * 1.7)), (0, 0, 0, 0))
    ImageDraw.Draw(tmp).text((tmp.width // 2, tmp.height // 2), text, font=f, fill=fill,
                             anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0, 110))
    s = 0.22
    return tmp.transform(tmp.size, Image.AFFINE, (1, s, -s * tmp.height / 2, 0, 1, 0),
                         resample=Image.Resampling.BICUBIC)


def _layer(item, n, row, ink, root):
    rh = ROWS[row][1]
    layer = Image.new("RGBA", (CW, rh), (0, 0, 0, 0))
    y0, y1 = WATCH_BOX[row]
    bh = y1 - y0
    art = item["art"]
    target = 0.55 * WATCH_W * bh
    s = min(((target / float(art.width * art.height)) ** 0.5),
            WATCH_W / art.width, bh / art.height)
    art = art.resize((max(1, int(art.width * s)), max(1, int(art.height * s))),
                     Image.Resampling.LANCZOS)
    px, py = (CW - art.width) // 2, y0 + (bh - art.height) // 2
    shadow = Image.new("RGBA", (CW, rh), (0, 0, 0, 0))
    blk = Image.new("RGBA", art.size, (0, 0, 0, 255))
    blk.putalpha(art.getchannel("A").point(lambda v: int(v * 0.55)))
    shadow.paste(blk, (px, py + 16), blk)
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    layer = Image.alpha_composite(layer, shadow)
    layer.alpha_composite(art, (px, py))
    _draw_mark(layer, item["slot"]["brand"], row, ink, root, item["slot"].get("label", ""))
    num = _italic(str(n), 88, ink)
    layer.alpha_composite(num, (CW // 2 - num.width // 2, NUM_Y[row] - num.height // 2))
    return layer


def _title_line(line, size):
    f = _font(size)
    w, h = int(f.getlength(line)) + 60, int(size * 1.5)
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((w // 2, h // 2), line, font=f, fill=(0, 0, 0, 235),
                            anchor="mm", stroke_width=7, stroke_fill=(0, 0, 0, 235))
    sh = sh.filter(ImageFilter.GaussianBlur(7))
    tx = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(tx).text((w // 2, h // 2), line, font=f, fill=(255, 255, 255, 255), anchor="mm")
    out = Image.alpha_composite(sh, tx)
    return out.resize((int(w * COND), h), Image.Resampling.LANCZOS)


def _draw_title(img, title):
    maxw = W - 110
    lines = [title]
    size = 100
    while size > 56 and _font(size).getlength(title) * COND > maxw:
        size -= 2
    split = re.search(r"[.?!] ", title)
    if _font(size).getlength(title) * COND > maxw and split:
        lines = [title[:split.start() + 1], title[split.end():]]
        size = 84
        while size > 48 and max(_font(size).getlength(l) for l in lines) * COND > maxw:
            size -= 2
    imgs = [_title_line(l, size) for l in lines]
    gap = int(size * 1.15)
    for i, t in enumerate(imgs):
        cy = TITLE_Y + (i - (len(imgs) - 1) / 2) * gap
        img.paste(t, (W // 2 - t.width // 2, int(cy - t.height // 2)), t)


def _draw_brand_line(img, pal):
    ov = Image.new("RGBA", (W, 80), (0, 0, 0, 0))
    ink = _ink(pal, 0)
    _tracked(ImageDraw.Draw(ov), (W // 2, 40), "THE CHRONO ARCHIVE", _font(30, True),
             ink[:3] + (205,), 8)
    img.paste(ov, (0, 150), ov)


def _paste(frame, layer, i, prog, dy):
    rgb, alpha = layer
    pos = ((i % 3) * CW, ROWS[i // 3][0] + dy)
    if prog < 1.0:
        alpha = alpha.point(lambda v: int(v * prog))
    frame.paste(rgb, pos, alpha)


def _render_static(ns, base, layers, out):
    """Everything on screen from frame 0, no fades (the look that works)."""
    frame = base.copy()
    for i, lay in enumerate(layers):
        _paste(frame, lay, i, 1.0, 0)
    png = Path(ns["WORK"]) / "showcase_frame.png"
    frame.save(png)
    ns["run"](["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS),
               "-i", str(png), "-t", f"{TOTAL_SEC}", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
               "-movflags", "+faststart", str(out)], timeout=240)
    if not Path(out).exists() or Path(out).stat().st_size < 5000:
        raise RuntimeError("ffmpeg failed rendering the static showcase video")


def _render_silent(ns, base, layers, out):
    if os.getenv("SHOWCASE_POP", "").strip() == "1":
        return _render_pop(ns, base, layers, out)
    return _render_static(ns, base, layers, out)


def _render_pop(ns, base, layers, out):
    n_total = int(TOTAL_SEC * FPS)
    logf = open(Path(ns["WORK"]) / "showcase_ffmpeg.log", "wb")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=logf, stderr=logf)
    acc = base.copy()
    done = [False] * 6
    cached = None
    try:
        for f in range(n_total):
            t = f / float(FPS)
            animating = []
            for i in range(6):
                t0 = FIRST_POP + i * POP_STEP
                if t >= t0 + POP_DUR:
                    if not done[i]:
                        _paste(acc, layers[i], i, 1.0, 0)
                        done[i] = True
                        cached = None
                elif t >= t0:
                    animating.append((i, (t - t0) / POP_DUR))
            if animating:
                frame = acc.copy()
                for i, p in animating:
                    e = 1 - (1 - p) ** 3
                    _paste(frame, layers[i], i, e, int((1 - e) * 36))
                data = frame.tobytes()
            else:
                if cached is None:
                    cached = acc.tobytes()
                data = cached
            proc.stdin.write(data)
        proc.stdin.close()
        proc.wait(timeout=300)
    except Exception:
        proc.kill()
        raise
    finally:
        logf.close()
    if proc.returncode != 0 or not Path(out).exists() or Path(out).stat().st_size < 10000:
        raise RuntimeError("ffmpeg failed rendering the showcase video "
                           f"(see {Path(ns['WORK']) / 'showcase_ffmpeg.log'})")


OPEN_SUBJECTS = ["classical piano", "piano", "string quartet", "orchestral",
                 "nocturne", "chamber music", "cello", "violin"]
# (archive.org title query, text that must appear in the track name) - famous
# pieces, filtered to public-domain / CC0 recordings only
FAMOUS = [("clair de lune", "clair"), ("gymnopedie", "gymnop"),
          ("moonlight sonata", "moonlight"), ("nocturne op. 9 no. 2", "nocturne"),
          ("canon in d", "canon"), ("air on the g string", "air on"),
          ("fur elise", "elise"), ("the four seasons", "season"),
          ("swan lake", "swan"), ("liebestraum", "liebestraum"),
          ("arabesque", "arabesque"), ("ave maria", "ave maria"),
          ("prelude in c", "prelude"), ("la campanella", "campanella")]
_LICENSE = "licenseurl:(*publicdomain* OR *zero*)"


def _archive_track(ns, query, stem=None):
    log, S = ns["log"], ns["SESSION"]
    r = S.get("https://archive.org/advancedsearch.php",
              params={"q": query, "fl[]": "identifier", "sort[]": "downloads desc",
                      "rows": "40", "page": "1", "output": "json"}, timeout=25)
    ids = [d["identifier"] for d in r.json()["response"]["docs"]]
    random.shuffle(ids)
    for ident in ids[:8]:
        try:
            meta = S.get(f"https://archive.org/metadata/{ident}", timeout=25).json()
            files = [f for f in meta.get("files", [])
                     if str(f.get("name", "")).lower().endswith(".mp3")
                     and 1_500_000 <= int(f.get("size") or 0) <= 20_000_000]
            if stem:
                files = [f for f in files if stem in
                         (str(f.get("name", "")) + " " + str(f.get("title", ""))).lower()]
            if not files:
                continue
            f = random.choice(files)
            rr = S.get(f"https://archive.org/download/{ident}/{quote(f['name'])}", timeout=90)
            if not rr.ok or len(rr.content) < 1_000_000:
                continue
            out = Path(ns["WORK"]) / "open_music.mp3"
            out.write_bytes(rr.content)
            if float(ns["audio_duration"](out)) >= 30:
                log.info("SHOWCASE music: archive.org %s | %s", ident, f.get("name"))
                return out
        except Exception as exc:
            log.warning("Open music item %s failed: %s", ident, exc)
    return None


def _download_open_music(ns):
    """(path, famous) - a recognisable public-domain/CC0 classical piece if
    possible, else any public-domain classical track, else (None, False)."""
    try:
        for title, stem in random.sample(FAMOUS, 5):
            t = _archive_track(ns, f'title:("{title}") AND mediatype:audio AND {_LICENSE}', stem)
            if t:
                return t, True
        subj = random.choice(OPEN_SUBJECTS)
        t = _archive_track(ns, f'mediatype:audio AND {_LICENSE} AND subject:("{subj}")')
        if t:
            return t, False
    except Exception as exc:
        ns["log"].warning("Open music search failed: %s", exc)
    return None, False


def _pick_music(ns):
    """(track, from_start). Songs start at 0:00 so the recognisable intro plays."""
    custom = (os.getenv("CUSTOM_AUDIO_PATH") or str(ns.get("CUSTOM_AUDIO_PATH") or "")).strip()
    if custom and Path(custom).exists():
        return Path(custom), True
    try:
        d = Path(ns.get("MUSIC_DIR") or "music")
        tracks = [x for x in d.iterdir() if x.is_file() and x.suffix.lower() in
                  {".mp3", ".wav", ".m4a", ".ogg", ".flac"}] if d.exists() else []
        if tracks:
            return random.choice(tracks), True
    except Exception:
        pass
    t, famous = _download_open_music(ns)
    if t:
        return t, famous
    try:
        t = ns["pick_local_music_track"]()
        if t:
            return Path(t), False
    except Exception as exc:
        ns["log"].warning("Music pick failed: %s", exc)
    return None, False


def _mux_music(ns, silent, out):
    track, from_start = _pick_music(ns)
    if not track:
        Path(silent).replace(out)
        ns["log"].warning("SHOWCASE: no music available, posting silent video")
        return
    T = TOTAL_SEC
    off = 0.0
    if not from_start:
        try:
            dur = float(ns["audio_duration"](track))
            if dur > T + 4:
                off = random.uniform(0, dur - T - 2)
        except Exception:
            off = 0.0
    fc = ("[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
          f"atrim=0:{T},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.8,"
          f"afade=t=out:st={T - 1.5:.2f}:d=1.5,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    cmd = ["ffmpeg", "-y", "-i", str(silent), "-stream_loop", "-1", "-ss", f"{off:.2f}",
           "-i", str(track), "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
           "-t", f"{T}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
           "-ac", "2", "-movflags", "+faststart", str(out)]
    try:
        ns["run"](cmd, timeout=240)
        if Path(out).exists() and Path(out).stat().st_size > 10000:
            ns["log"].info("SHOWCASE music: %s (offset %.1fs)", track.name, off)
            return
    except Exception as exc:
        ns["log"].warning("Music mux failed, posting silent video: %s", exc)
    Path(out).unlink(missing_ok=True)
    Path(silent).replace(out)


# ------------------------------------------------------------------
# planning, caption, orchestration
# ------------------------------------------------------------------

def _mk_key(theme, color, slots):
    sig = "|".join(sorted(f"{s['brand']}:{s.get('model', '')}" for s in slots))
    return f"showcase://{theme}/{color or 'mix'}/{hashlib.md5(sig.encode()).hexdigest()[:8]}"


def _tier_of(e):
    return e[2] if len(e) > 2 else ("H" if e[0] in HAUTE else "M")


def _pick_tiered(pool):
    """Six watches from the SAME tier so the ranking is a fair fight."""
    groups = {t: [e for e in pool if _tier_of(e) == t] for t in ("H", "M")}
    ok = [t for t, v in groups.items() if len({e[0] for e in v}) >= 6]
    if ok:
        t = ok[0] if len(ok) == 1 else ("H" if random.random() < 0.65 else "M")
        pool = groups[t]
    return _pick([(e[0], e[1]) for e in pool])


def _pick(pool, n=6):
    pool = list(pool)
    random.shuffle(pool)
    chosen, spares, brands = [], [], set()
    for b, m in pool:
        if b in brands:
            continue
        brands.add(b)
        (chosen if len(chosen) < n else spares).append({"brand": b, "model": m})
    return chosen, spares[:4]


def _parse_topic(topic):
    t = (topic or "").strip()
    if not t or t.lower().startswith(("http://", "https://")):
        return None
    parts = [p.strip() for p in re.split(r"[;,\n|]+", t) if p.strip()]
    if len(parts) < 6:
        return None
    slots = []
    for p in parts[:6]:
        low = p.lower()
        brand, model = None, p
        for b in sorted(BRANDS, key=len, reverse=True):
            if low.startswith(b.lower()):
                brand, model = b, p[len(b):].strip()
                break
        if brand is None:
            for b, info in BRANDS.items():
                if any(k in low for k in info["keys"]):
                    brand = b
                    break
        if brand is None:
            first, _, rest = p.partition(" ")
            brand, model = first, rest
        slots.append({"brand": brand, "model": model})
    return slots


def _plan(topic, used):
    custom = _parse_topic(topic)
    if custom:
        return {"theme": "custom", "title": "6 Watches. Only 1 Winner.", "slots": custom,
                "spares": [], "palette": random.choice(list(PALETTES)), "color": "",
                "key": _mk_key("custom", "", custom)}
    plan = None
    for _ in range(60):
        kind = random.choices(["godfathers", "attr", "single"], weights=[2, 6, 4])[0]
        color = ""
        if kind == "godfathers":
            word, palette = random.choice(GODFATHER_COLORS)
            color = f"{word} dial"
            slots, spares = _pick([(b, random.choice(GODFATHER_HINTS[b])) for b in GODFATHER_POOL])
            for sl in slots + spares:
                sl["color"], sl["check"] = color, False
            theme, title = "godfathers", "6 Godfathers. Only 1 Winner."
        elif kind == "attr":
            t = random.choice(ATTR_THEMES)
            slots, spares = _pick_tiered(t["pool"])
            color = t["q"]
            for sl in slots + spares:
                sl["color"], sl["check"] = color, t["check"]
            palette, theme = random.choice(t["palettes"]), t["id"]
            title = random.choice([f"6 {t['plural']}. Which Is Best?",
                                   f"6 {t['plural']}. Only 1 Winner.",
                                   f"Best of 6 {t['plural']}. Pick One."])
        else:
            t = random.choice(SINGLE_THEMES)
            models = random.sample(t["models"], len(t["models"]))
            slots = [{"brand": t["brand"], "model": m, "label": m, "others": t["models"]} for m in models[:6]]
            spares = [{"brand": t["brand"], "model": m, "label": m, "others": t["models"]} for m in models[6:10]]
            palette, theme = random.choice(t["palettes"]), t["id"]
            title = random.choice([f"6 {t['brand']} Watches. Which Is Best?",
                                   f"6 {t['brand']} Watches. Only 1 Winner.",
                                   f"Best of 6 {t['brand']}. Pick One."])
        plan = {"theme": theme, "title": title, "slots": slots, "spares": spares,
                "palette": palette, "color": color, "key": _mk_key(theme, color, slots)}
        if plan["key"] not in used:
            break
    return plan


def _caption(plan, items):
    brands = [it["slot"]["brand"] for it in items]
    names = [it["slot"].get("label") or it["slot"]["brand"] for it in items]
    listing = "\n".join(f"{i + 1}. {n}" for i, n in enumerate(names))
    tags = []
    for b in brands:
        t = BRANDS.get(b, {}).get("tag")
        if t and t not in tags:
            tags.append(t)
    tags = (tags[:6] + CORE_TAGS)[:15]
    return (f"{plan['title']}\n\n{listing}\n\n{random.choice(QUESTIONS)}\n\n"
            f"{random.choice(SHARES)}\n"
            "Follow @chrono_archivist for a new watch story every day.\n\n"
            f"{' '.join(tags)}")[:2200]


def _build(ns, plan, idx, total):
    WORK, REELS = Path(ns["WORK"]), Path(ns["REELS"])
    root = ns.get("ROOT") or Path(__file__).resolve().parent
    items = _assemble(ns, plan)
    pal = PALETTES[plan["palette"]]
    base = _background(pal)
    _draw_brand_line(base, pal)
    _draw_title(base, plan["title"])
    layers = []
    for i, it in enumerate(items):
        row = i // 3
        lay = _layer(it, i + 1, row, _ink(pal, row), root)
        layers.append((lay.convert("RGB"), lay.getchannel("A")))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-b{idx + 1}-chrono-grid.mp4"
    silent = WORK / f"showcase_silent_{idx}.mp4"
    final = REELS / name
    _render_silent(ns, base, layers, silent)
    _mux_music(ns, silent, final)
    Path(silent).unlink(missing_ok=True)
    caption = _caption(plan, items)
    meta = {"mode": "grid-showcase", "theme": plan["theme"], "title": plan["title"],
            "palette": plan["palette"], "color": plan["color"], "caption": caption,
            "watches": [{"n": i + 1, "brand": it["slot"]["brand"],
                         "model": it["slot"].get("model", ""), "image": it["kind"]}
                        for i, it in enumerate(items)]}
    (REELS / name.replace(".mp4", ".json")).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return final, caption


def run_showcase(ns):
    log = ns["log"]
    _JUDGE.update(used=0, fails=0, dead=False)
    _DDG["slow"] = 0
    _SITE.update(tpl=None, dead=False)
    Path(ns["WORK"]).mkdir(parents=True, exist_ok=True)
    Path(ns["REELS"]).mkdir(parents=True, exist_ok=True)
    ns["check_instagram_token"]()
    count = ns["REEL_COUNT"]
    used = ns["load_used"]()
    for idx in range(count):
        result = None
        for attempt in range(4):
            plan = _plan(ns["TOPIC_QUERY"] if attempt == 0 else "", used)
            log.info("SHOWCASE %d/%d attempt %d: %s | %s | %s", idx + 1, count, attempt + 1,
                     plan["title"], plan["color"] or plan["palette"],
                     ", ".join(s["brand"] for s in plan["slots"]))
            try:
                result = _build(ns, plan, idx, count)
                break
            except Exception as exc:
                log.warning("SHOWCASE attempt %d failed: %s", attempt + 1, exc)
        if result is None:
            raise RuntimeError("Showcase failed after 4 attempts (see warnings above).")
        final, caption = result
        used.add(plan["key"])
        ns["save_used"](plan["key"])
        if ns["PUBLISH"] and ns["IG_USER_ID"] and ns["IG_TOKEN"]:
            hosted = ns["upload_release_asset"](final)
            if not hosted and ns["PUBLIC_REEL_BASE_URL"]:
                hosted = f"{ns['PUBLIC_REEL_BASE_URL']}/{final.name}"
            ns["publish_reel_to_instagram"](hosted, caption)
        log.info("FINISHED SHOWCASE %d/%d: %s", idx + 1, count, final)
        if idx + 1 < count and ns["PUBLISH"] and ns["IG_USER_ID"] and ns["IG_TOKEN"]:
            time.sleep(8)


def install(ns):
    orig_main = ns["main"]

    def main():
        mode = os.getenv("CONTENT_MODE", str(ns.get("CONTENT_MODE", "reel"))).strip().lower()
        if mode in ("grid", "showcase", "ranking"):
            ns["log"].info("MODE: 6-watch ranking showcase")
            return run_showcase(ns)
        return orig_main()

    ns["main"] = main
