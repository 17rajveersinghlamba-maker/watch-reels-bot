def ask_ai(prompt: str) -> dict | None:
    if GEMINI_KEY:
        for m in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}},
                    timeout=30,
                )
                if r.ok:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(txt[txt.find("{") : txt.rfind("}") + 1])
            except Exception:
                pass
    if GH_TOKEN:
        for m in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={"Authorization": f"Bearer {GH_TOKEN}", "Content-Type": "application/json"},
                    json={"model": m, "messages": [{"role": "user", "content": prompt}]},
                    timeout=30,
                )
                if r.ok:
                    txt = r.json()["choices"][0]["message"]["content"]
                    return json.loads(txt[txt.find("{") : txt.rfind("}") + 1])
            except Exception:
                pass
    return None


def get_script_and_plan(topic: str) -> dict:
    prompt = f"""Write a badass, punchy 4-scene Instagram Reel script (~95 words total) about: "{topic}".
Make the hook hit immediately, keep the pacing tight and human, and give each scene a concrete watch/horology visual search query (no gramophones, horns, cars, or random junk).
Return ONLY JSON:
{{
  "caption": "short IG caption + #horology #watches",
  "scenes": [
    {{"narration": "...", "query": "mechanical watch gears macro"}},
    {{"narration": "...", "query": "watchmaker bench movement"}},
    {{"narration": "...", "query": "luxury wristwatch dial close up"}},
    {{"narration": "...", "query": "chronograph watch bezel"}}
  ]
}}"""
    data = ask_ai(prompt)
    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
        return data
    return {
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {"narration": f"Most people miss why {topic.lower()} still matters today.", "query": "luxury wristwatch dial close up"},
            {"narration": "Under the caseback, precision and trade-offs drive every single beat.", "query": "mechanical watch gears macro"},
            {"narration": "Small mechanical choices decide whether a watch becomes a legend or a footnote.", "query": "watchmaker bench movement"},
            {"narration": "Real watchmaking always shows its teeth when put to the test.", "query": "chronograph watch bezel"},
        ],
    }
