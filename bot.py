BLOCKED_VISUAL_TERMS = {
    "phonograph", "gramophone", "horn", "speaker", "record player", "vinyl",
    "radio", "television", "car", "automobile", "truck", "airplane", "train",
    "portrait", "person standing", "man standing", "woman standing", "selfie",
}


def _call_json_llm(prompt: str, temperature: float = 0.82) -> dict[str, Any] | None:
    """Calls Gemini or GitHub Models if configured and returns parsed JSON."""
    if GEMINI_KEY:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "temperature": temperature,
                            "responseMimeType": "application/json",
                        },
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        return json.loads(raw[s : e + 1])
            except Exception as exc:
                log(f"Gemini [{model}] skipped: {exc}")

    if GH_MODELS_TOKEN:
        for model in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GH_MODELS_TOKEN}",
                        "Accept": "application/vnd.github+json",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "temperature": temperature,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    raw = r.json()["choices"][0]["message"]["content"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        return json.loads(raw[s : e + 1])
            except Exception as exc:
                log(f"GitHub Models [{model}] skipped: {exc}")

    return None


def _llm_badass_script(story: CandidateStory, fallback_beats: list[tuple[str, str]]) -> list[tuple[str, str]] | None:
    facts_str = "\n".join(f"- {f}" for f in story.verified_facts[:4])
    beats_str = "\n".join(f"- {role}: {txt}" for role, txt in fallback_beats)
    prompt = (
        "You are the lead writer for THE CHRONO ARCHIVE, a sharp, punchy horology Instagram Reel.\n"
        "Write a 4-scene narration (85-110 spoken words total, ~38-48 seconds) that hooks viewers "
        "immediately, builds real tension or intrigue, and lands a crisp closing line.\n"
        "Tone: confident, sharp, slightly witty watch enthusiast—never cheesy, never robotic, never "
        "using listicle filler or canned AI phrases. Stick strictly to real facts from the story.\n\n"
        f"Story Title: {story.title}\n"
        f"Source: {story.source_name}\n"
        f"Verified Facts:\n{facts_str}\n"
        f"Reference Notes:\n{beats_str}\n\n"
        'Return ONLY valid JSON: {"scenes": [{"role": "hook", "narration": "..."}, ...]}'
    )
    data = _call_json_llm(prompt, temperature=0.85)
    if not isinstance(data, dict):
        return None
    sc_list = data.get("scenes")
    if not isinstance(sc_list, list) or len(sc_list) < 3:
        return None
    out: list[tuple[str, str]] = []
    for item in sc_list[:4]:
        if isinstance(item, dict):
            role = str(item.get("role") or "scene").strip()
            line = _clean_line(str(item.get("narration") or ""))
            if line:
                out.append((role, line))
    wc = sum(len(n.split()) for _, n in out)
    if 75 <= wc <= 125 and len(out) >= 3:
        log(f"AI Scriptwriter produced {len(out)} scenes ({wc} words).")
        return out
    return None


def build_story_script(story: CandidateStory) -> list[StoryScene]:
    facts = story.verified_facts or [story.snippet or story.title]
    f0 = re.sub(r"\s+", " ", facts[0]).strip()
    f1 = re.sub(r"\s+", " ", facts[1] if len(facts) > 1 else story.snippet or f0).strip()
    f2 = re.sub(r"\s+", " ", facts[2] if len(facts) > 2 else f0).strip()

    def _cap_clause(s: str, limit: int = 130) -> str:
        if len(s) <= limit:
            return s
        return s[:limit].rsplit(" ", 1)[0].rstrip(",;:- ") + "."

    c0, c1, c2 = _cap_clause(f0), _cap_clause(f1), _cap_clause(f2, 120)
    short_title = story.title[:68].rsplit(" ", 1)[0].strip() if len(story.title) > 68 else story.title

    fallback_beats: list[tuple[str, str]] = [
        ("hook", f"{short_title} hits harder once you look past the headline."),
        ("build", c0),
        ("twist", c1 if c1 != c0 else c2),
        ("payoff", f"{c2 if c2 not in (c0, c1) else 'Real watchmaking always shows its hand when tolerances get tested.'}"),
    ]

    chosen_lines = _llm_badass_script(story, fallback_beats) or fallback_beats
    fitted = _fit_word_budget(chosen_lines, target_max=112)

    scenes: list[StoryScene] = []
    for idx, (role, narration) in enumerate(fitted[:4]):
        clean = _clean_line(narration)
        if not clean:
            continue
        scenes.append(
            StoryScene(
                scene_num=idx + 1,
                role=role,
                narration=clean,
                subtle_push_in=(idx == 0 or idx == len(fitted[:4]) - 1),
            )
        )

    final_wc = sum(len(s.narration.split()) for s in scenes)
    log(f"Script ready: scenes={len(scenes)}, words={final_wc}")
    return scenes


def _llm_scene_editor(scenes: list[StoryScene]) -> dict[int, list[str]] | None:
    """Asks AI editor for distinct, horology-grounded visual search queries per scene."""
    scene_payload = [
        {"scene_num": s.scene_num, "role": s.role, "narration": s.narration}
        for s in scenes
    ]
    prompt = (
        "You are a video editor picking stock footage/photo queries for a horology Reel.\n"
        "For EACH scene below, provide 3 short search queries (2-5 words each) that match "
        "what that scene is actually talking about. Keep queries focused on watches, movements, "
        "dials, watchmakers, chronographs, GMTs, divers, or timekeeping—never phonographs, "
        "gramophones, cars, or random unrelated objects.\n\n"
        f"Scenes:\n{json.dumps(scene_payload)}\n\n"
        'Return ONLY valid JSON: {"edits": [{"scene_num": 1, "queries": ["...", "...", "..."]}]}'
    )
    data = _call_json_llm(prompt, temperature=0.5)
    if not isinstance(data, dict):
        return None
    edits = data.get("edits")
    if not isinstance(edits, list):
        return None

    result: dict[int, list[str]] = {}
    for ed in edits:
        if not isinstance(ed, dict):
            continue
        try:
            snum = int(ed.get("scene_num"))
        except (TypeError, ValueError):
            continue
        raw_qs = ed.get("queries")
        if not isinstance(raw_qs, list):
            continue
        cleaned_qs: list[str] = []
        for q in raw_qs:
            qs = re.sub(r"\s+", " ", str(q or "")).strip()
            if qs and not any(bad in qs.lower() for bad in BLOCKED_VISUAL_TERMS):
                cleaned_qs.append(qs[:60])
        if cleaned_qs:
            result[snum] = cleaned_qs[:4]
    return result or None


def queries_for_scene(scene: StoryScene) -> list[str]:
    low = scene.narration.lower()
    queries: list[str] = []

    concept_rules: list[tuple[list[str], str]] = [
        (["escapement", "pallet", "balance wheel", "hairspring", "oscillat", "co-axial"], "watch balance wheel escapement"),
        (["gear", "gears", "mainspring", "torque", "spring", "barrel", "calibre", "caliber", "rotor"], "watch movement gears close up"),
        (["watchmaker", "bench", "workshop", "assembled", "finishing", "loupe", "tweezers"], "watchmaker working watch movement"),
        (["chronograph", "pusher", "stopwatch", "tachymeter"], "chronograph wristwatch dial close up"),
        (["gmt", "time zone", "travel", "dual time", "24-hour"], "gmt wristwatch dial close up"),
        (["dive", "diver", "water", "depth", "ocean", "pressure", "bezel"], "dive wristwatch bezel close up"),
        (["quartz", "battery", "crystal", "electronic"], "quartz wristwatch movement"),
        (["auction", "collector", "vintage", "dial", "patina", "antique"], "vintage wristwatch dial close up"),
    ]

    for triggers, q in concept_rules:
        if any(tr in low for tr in triggers) and q not in queries:
            queries.append(q)
        if len(queries) >= 3:
            break

    nouns = [
        re.sub(r"[^a-z0-9-]", "", w.lower())
        for w in scene.narration.split()
    ]
    nouns = [
        n for n in nouns
        if len(n) >= 4 and n not in STOPWORDS and n not in BLOCKED_VISUAL_TERMS
    ]
    if nouns:
        anchored = f"watch {' '.join(nouns[:2])}".strip()
        if anchored not in queries:
            queries.append(anchored)

    scene_fallbacks = [
        ["mechanical wristwatch dial close up", "wristwatch movement gears"],
        ["watchmaker bench tools", "analog wristwatch bezel"],
        ["mechanical watch movement macro", "classic wristwatch dial"],
        ["wristwatch close up dark", "watch movement gears"],
    ]
    for fb in scene_fallbacks[(scene.scene_num - 1) % len(scene_fallbacks)]:
        if len(queries) >= 4:
            break
        if fb not in queries:
            queries.append(fb)

    return queries[:4]


def assign_scene_visual_queries(scenes: list[StoryScene]) -> None:
    ai_edits = _llm_scene_editor(scenes) or {}
    for sc in scenes:
        sc.visual_queries = ai_edits.get(sc.scene_num) or queries_for_scene(sc)
        log(f"Scene {sc.scene_num} ({sc.role}) queries: {sc.visual_queries}")
