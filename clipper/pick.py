"""Pick 3-5 complete-message moments. LLM (Gemini free tier -> Groq free tier) picks line ranges only;
all timestamps and quotes come from the real transcript, never from the model. Heuristic fallback if no LLM works."""
import json, os, re, sys, time
import requests

MAX_S, MIN_S = 58.0, 12.0
GEMINI_MODELS = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-2.5-flash-lite").split(",")
GROQ_MODELS = os.environ.get("GROQ_LLM_MODEL", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(",")

def log(*a): print(*a, file=sys.stderr, flush=True)
def mmss(t): t = int(t); return f"{t//3600}:{t%3600//60:02d}:{t%60:02d}" if t >= 3600 else f"{t//60}:{t%60:02d}"

PROMPT = """You are a short-form video editor picking clips from a podcast/stream transcript.
Each line is "[id] m:ss text". Pick up to {n} moments. Rules:
- A moment is a COMPLETE message: a hook in the first line and a clear payoff by the last line. Never start or end mid-thought.
- Length between {mn} and {mx} seconds of source time (use the timestamps). Never exceed {mx}.
- Categories: funny, educative, or controversial.
- Moments must not overlap.
- "hook": ONE sentence, news-style, naming the speaker ({speaker}), describing only what is actually said in the lines. Do not add any fact, number, or name that is not in the lines.
- "quote_lines": 2-3 line ids from inside the moment that are the strongest quotable lines (the code copies them verbatim, do not retype them).
Return ONLY JSON: {{"clips":[{{"start_line":int,"end_line":int,"category":"funny|educative|controversial","score":1-10,"hook":"...","quote_lines":[int,...]}}]}}

TRANSCRIPT:
{text}"""

def _json_from(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    a, b = text.find("{"), text.rfind("}")
    return json.loads(text[a:b + 1])

def call_gemini(prompt, key):
    last = None
    for m in GEMINI_MODELS:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m.strip()}:generateContent", params={"key": key},
                          json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}, timeout=180)
        if r.status_code == 200:
            try: return _json_from(r.json()["candidates"][0]["content"]["parts"][0]["text"]), f"gemini:{m.strip()}"
            except Exception as e: last = repr(e)
        else: last = f"{m}: HTTP {r.status_code}"
        log("gemini fail", last)
    raise RuntimeError(last)

def call_groq(prompt, key):
    last = None
    for m in GROQ_MODELS:
        r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
                          json={"model": m.strip(), "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "response_format": {"type": "json_object"}}, timeout=180)
        if r.status_code == 200:
            try: return _json_from(r.json()["choices"][0]["message"]["content"]), f"groq:{m.strip()}"
            except Exception as e: last = repr(e)
        else: last = f"{m}: HTTP {r.status_code}"
        log("groq fail", last)
    raise RuntimeError(last)

def _lines_text(lines):
    return "\n".join(f"[{l['id']}] {mmss(l['start'])} {l['text']}" for l in lines)

def llm_candidates(lines, n, speaker):
    gk, qk = os.environ.get("GEMINI_API_KEY"), os.environ.get("GROQ_API_KEY")
    full = _lines_text(lines)
    cands, used = [], None
    plans = []
    if gk: plans.append(("gemini", gk))
    if qk: plans.append(("groq", qk))
    for kind, key in plans:
        try:
            # Gemini: one request. Groq free tier is 8K tokens/min: ~2500-token chunks, 62 s apart.
            limit = 400000 if kind == "gemini" else 7000
            chunks, cur = [], []
            for l in lines:
                cur.append(l)
                if len(_lines_text(cur)) > limit: chunks.append(cur); cur = []
            if cur: chunks.append(cur)
            out = []
            for ci, ch in enumerate(chunks):
                if ci and kind == "groq": time.sleep(62)
                per = n if len(chunks) == 1 else max(2, n)
                j, used = (call_gemini if kind == "gemini" else call_groq)(PROMPT.format(n=per, mn=int(MIN_S), mx=int(MAX_S), speaker=speaker, text=_lines_text(ch)), key)
                out += j.get("clips", [])
            if out: return out, used
        except Exception as e:
            log(f"{kind} failed:", repr(e)[:200])
    return [], None

def _fit(lines, c):
    """Validate a model proposal against the real transcript; return dict with real timestamps or None."""
    try: a, b = int(c["start_line"]), int(c["end_line"])
    except Exception: return None
    if not (0 <= a <= b < len(lines)): return None
    while b > a and lines[b]["end"] - lines[a]["start"] > MAX_S - 0.4: b -= 1  # trim whole lines off the end
    dur = lines[b]["end"] - lines[a]["start"]
    if dur < MIN_S or dur > MAX_S - 0.4: return None
    return {"a": a, "b": b, "score": float(c.get("score", 5) or 5), "category": str(c.get("category", "highlight")).lower(),
            "hook": str(c.get("hook", "")).strip(), "quote_lines": [q for q in c.get("quote_lines", []) if isinstance(q, int) and a <= q <= b]}

STRONG = re.compile(r"\b(never|always|wrong|scam|secret|mistake|truth|rug|insane|crazy|million|billion|rich|broke|lost|won|stupid|best|worst|fuck|shit)\b", re.I)
FUNNY = re.compile(r"\b(lol|haha|joke|jokes|laugh|funny|kidding|bro)\b", re.I)
EDU = re.compile(r"\b(because|means|how to|you need|the reason|rule|strategy|works|example)\b", re.I)
CONTRO = re.compile(r"\b(wrong|scam|never|overrated|rug|stupid|lying|fake|trash|dead)\b", re.I)

def heuristic_candidates(lines, n):
    out = []
    for i in range(len(lines)):
        for j in range(i, len(lines)):
            d = lines[j]["end"] - lines[i]["start"]
            if d > MAX_S - 0.4: break
            if d < 20 or not re.search(r"[.?!]$", lines[j]["text"]): continue
            t = " ".join(l["text"] for l in lines[i:j + 1])
            words = len(t.split())
            s = 2 * len(re.findall(r"[\d$%]", t)) ** 0.5 + 1.5 * t.count("?") + len(STRONG.findall(t)) + 4 * (words / d) / 3
            cat = "funny" if len(FUNNY.findall(t)) >= 2 else "controversial" if len(CONTRO.findall(t)) >= 2 else "educative"
            out.append({"start_line": i, "end_line": j, "score": s, "category": cat, "hook": "", "quote_lines": []})
    out.sort(key=lambda c: -c["score"])
    return out[:200]

def _pick_quotes(lines, f):
    ids = f["quote_lines"][:3]
    if not ids:  # no AI quotes: complete sentences (end in . ? !) of 6-35 words, spread across the clip, longest first
        ok = [k for k in range(f["a"], f["b"] + 1) if re.search(r"[.?!]$", lines[k]["text"]) and 6 <= len(lines[k]["text"].split()) <= 35]
        ids = sorted(sorted(ok, key=lambda k: -len(lines[k]["text"]))[:3]) or [f["a"], f["b"]]
    return [lines[i]["text"] for i in sorted(set(ids))]

def _hook_ok(hook, clip_text):
    """Reject hooks that introduce numbers/$ amounts not present in the clip's own words."""
    if not hook or len(hook) > 300: return False
    nums = re.findall(r"\d[\d,\.]*", hook)
    ct = clip_text.lower().replace(",", "")
    return all(x.replace(",", "") in ct or x.strip(".") in ct for x in nums)

def pick(lines, n, speaker):
    n = max(1, min(int(n), 5))
    cands, used = llm_candidates(lines, n, speaker)
    method = used or "heuristic (no AI quota available)"
    fitted = [f for f in (_fit(lines, c) for c in cands) if f]
    if len(fitted) < min(n, 3):
        h = [f for f in (_fit(lines, c) for c in heuristic_candidates(lines, n)) if f]
        if used:
            for f in h: f["score"] = f["score"] / 1000.0  # AI picks always outrank heuristic top-ups
        fitted += h
        if not used: method = "heuristic (no AI quota available)"
        elif h: method += " + heuristic top-up"
    fitted.sort(key=lambda f: -f["score"])
    chosen = []
    for f in fitted:
        t0, t1 = lines[f["a"]]["start"], lines[f["b"]]["end"]
        if all(t1 < lines[c["a"]]["start"] - 1 or t0 > lines[c["b"]]["end"] + 1 for c in chosen): chosen.append(f)
        if len(chosen) >= n: break
    chosen.sort(key=lambda f: lines[f["a"]]["start"])
    res = []
    for f in chosen:
        quotes = _pick_quotes(lines, f)
        clip_text = " ".join(l["text"] for l in lines[f["a"]:f["b"] + 1])
        hook, ai_hook = f["hook"], True
        if not _hook_ok(hook, clip_text):
            hook, ai_hook = f'{speaker} on stream: "{quotes[0].rstrip(".,")}"', False
            if len(quotes) > 1: quotes = quotes[1:]
        res.append({"t0": lines[f["a"]]["start"], "t1": lines[f["b"]]["end"], "category": f["category"] if f["category"] in ("funny", "educative", "controversial") else "educative",
                    "hook": hook, "ai_hook": ai_hook, "quotes": quotes, "i0": lines[f["a"]]["i0"], "i1": lines[f["b"]]["i1"]})
    return res, method
