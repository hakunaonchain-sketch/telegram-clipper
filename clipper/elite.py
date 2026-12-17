"""Elite clipping brief (Hakuna, Dec 13 2026). The brief's exact text ships in brief_verbatim.md and is the selection and judge system prompt, word for word.
Every rule is also enforced in code here (see the section tags in the comments). Timestamps, openings, endings, subtitles and quotes all come from the transcript."""
import json, os, re, sys, time, shutil
from pathlib import Path
import requests
from . import render as R, trim as TR, hooks as H, transcript as TS, xstory as X   # X = @katsuxbt X strategy layer (Dec 17)

BRIEF = (Path(__file__).parent / "brief_verbatim.md").read_text()
MIN_S, MAX_S = 20.0, 180.0                                     # section 4 (brief tiers; the under-1-minute rule below overrides the top)
# Under 1 minute (Hakuna, Dec 17 2026: every clip must fit X as well as TikTok/Shorts/Reels).
HARD_MAX_S = 58.0      # planned length of the source window (t1 - t0): the RAW X clip is exactly this window, the edited clip is this minus pauses
EXPORT_MAX_S = 59.0    # every exported .mp4 (edited 16:9 and raw X 16:9) must measure strictly under this, so always < 60.0 s
WINDOW_PAD_S = 0.45    # edit_plan pads: up to 0.10 s before the first word + up to 0.25 s after the last word (+ margin)
TIERS = [(20.0, 30.0, "one powerful, concise statement"), (30.0, 60.0, "strong standalone insight"), (60.0, 90.0, "detailed explanation or compelling argument"), (90.0, 180.0, "exceptional storytelling or educational content")]
META = {}              # video title/description (yt-dlp info json), set per run; used for story ranking and X credits
MAX_CLIPS = 8          # runtime ceiling only; section 2: no fixed count, 0-2 clips is a normal answer
LUFS = -14.0           # section 5E: consistent levels
W, H_ = 1920, 1080     # section 1
ZOOM = 0.06            # section 5C: subtle zoom only
FONT_SIZE = 60
YELLOW = r"{\c&H0000D7FF&}"
WHITE = r"{\c&H00FFFFFF&}"
SEL_MODELS = os.environ.get("ELITE_MODEL", "gemini-3-flash-preview,gemini-flash-latest").split(",")   # gemini-3.5-flash dropped: it hangs or returns 429/503
LITE_MODELS = os.environ.get("ELITE_LITE_MODEL", "gemini-3.5-flash-lite,gemini-flash-lite-latest").split(",")   # last resort: on a 2-h episode lite proposed 1 moment
GROQ_MODELS = os.environ.get("GROQ_LLM_MODEL", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(",")

def log(*a): print(*a, file=sys.stderr, flush=True)

def ts(t):
    t = max(0.0, t); h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}" if h else f"{m}:{s:05.2f}"

def mmss(t): t = int(t); return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"

def tier_for(d):
    for lo, hi, name in TIERS:
        if d <= hi + 0.5: return f"{int(lo)}-{int(hi)} s tier: {name}"
    return f"90-180 s tier: {TIERS[-1][2]}"

def _json_from(text):
    m = re.search(r"\{.*\}", text.strip(), re.S)
    return json.loads(m.group(0) if m else text)

class TooBig(RuntimeError):
    """The request is larger than the Groq free tier allows in one minute (8,000 tokens), so the caller must split it."""

GROQ_TPM = int(os.environ.get("GROQ_TPM", "8000"))       # free tier tokens per minute per model
GROQ_CHARS_PER_TOKEN = 3.4                               # measured: Groq counted 22,091 tokens for 79,464 chars
GEMINI_TIMEOUT_LONG = int(os.environ.get("GEMINI_TIMEOUT_LONG", "150"))    # whole-episode selection (measured 38 s on a 54-min episode)
GEMINI_TIMEOUT_SHORT = int(os.environ.get("GEMINI_TIMEOUT_SHORT", "60"))  # review and smaller requests
_GEMINI_SKIP = {}                                        # (key index, model) -> time until which it is skipped; per model, so one bad model never blocks the others
LLM_DEADLINE = time.time() + float(os.environ.get("LLM_BUDGET_MIN", "22")) * 60   # keep retrying busy models until here, then fail cleanly
_GROQ_STATE = {}                                         # model -> (time, remaining tokens) from the last response headers

def _as_obj(j, key):
    """Models sometimes return a bare list instead of {key: [...]}."""
    if isinstance(j, list): return {key: j}
    return j if isinstance(j, dict) else {key: []}

def _groq_est(system, user, max_out): return int((len(system) + len(user)) / GROQ_CHARS_PER_TOKEN) + max_out + 50

def _groq_wait(m, need):
    t, rem = _GROQ_STATE.get(m, (0.0, GROQ_TPM))
    avail = min(GROQ_TPM, rem + (time.time() - t) * GROQ_TPM / 60.0)
    if avail < need:
        w = (need - avail) / GROQ_TPM * 60.0 + 1.0
        log(f"elite llm: pacing {w:.0f}s for the Groq free-tier token limit"); time.sleep(w)

def _reset_s(v):
    try:
        mm = re.match(r"(?:(\d+)m)?([\d.]+)s", v or ""); return (int(mm.group(1) or 0) * 60 + float(mm.group(2))) if mm else None
    except Exception: return None

_LIMIT_HIT = {"n": 0}   # 429/503/timeouts seen in the current llm() call: if everything was busy, llm() waits and tries again

def _gemini(system, user, max_tokens, models=None, mark_down=True):
    keys = [k for k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_API_KEY_2")) if k]
    if not keys: raise RuntimeError("no Gemini key")
    last = "every Gemini model is cooling down after a failure"
    long = len(user) > 30000
    cap = min(GEMINI_TIMEOUT_LONG, 60 + len(user) / 1200) if long else GEMINI_TIMEOUT_SHORT   # ~120 s for 1 h, ~180 s for 2 h of transcript
    now = time.time()
    order = [m.strip() for m in (models or SEL_MODELS)]
    for m in order:
        for ki, gk in enumerate(keys):
            if _GEMINI_SKIP.get((ki, m), 0) > now: continue
            for attempt in range(2):
                t0 = time.time()
                try:
                    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", params={"key": gk}, timeout=(10, cap),
                                      json={"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}],
                                            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2, "maxOutputTokens": max_tokens}})
                except requests.Timeout:
                    last = f"{m}: timeout after {time.time() - t0:.0f}s"; _LIMIT_HIT["n"] += 1
                    for kk in range(len(keys)): _GEMINI_SKIP[(kk, m)] = time.time() + 120
                    break                                                    # a model that hangs once usually hangs again: next model
                except requests.RequestException as e:
                    last = f"{m}: {type(e).__name__}"; time.sleep(3); continue
                if r.status_code == 200:
                    try: return _json_from(r.json()["candidates"][0]["content"]["parts"][0]["text"]), f"gemini:{m}"
                    except Exception as e: last = f"{m}: bad JSON {repr(e)[:80]}"; continue
                last = f"{m}: HTTP {r.status_code}"
                if r.status_code in (429, 500, 503): _LIMIT_HIT["n"] += 1
                if r.status_code in (500, 503) and attempt == 0: time.sleep(3); continue
                if r.status_code == 429:
                    _GEMINI_SKIP[(ki, m)] = time.time() + 60
                    if ki == 0 and len(keys) > 1 and keys[0] != keys[1]: continue   # try the second key on this model
                elif r.status_code in (500, 503): _GEMINI_SKIP[(ki, m)] = time.time() + 30
                elif r.status_code == 404: _GEMINI_SKIP[(ki, m)] = time.time() + 3600
                break
            log("elite llm:", last)
    raise RuntimeError(last)

def _groq(system, user, max_out, models=None):
    qk = os.environ.get("GROQ_API_KEY")
    if not qk: raise RuntimeError("no Groq key")
    need = _groq_est(system, user, max_out)
    if need > GROQ_TPM - 300: raise TooBig(f"about {need} tokens, over the Groq free-tier {GROQ_TPM} per minute")
    last = "?"
    for m in (models or GROQ_MODELS):
        m = m.strip()
        for attempt in range(4):
            _groq_wait(m, need)
            try:
                r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {qk}"}, timeout=300,
                                  json={"model": m, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user + "\n(Answer in JSON.)"}],
                                        "temperature": 0.2, "max_completion_tokens": max_out, "response_format": {"type": "json_object"}})
            except Exception as e:
                last = f"{m}: {repr(e)[:80]}"; time.sleep(3); continue
            try: _GROQ_STATE[m] = (time.time(), float(r.headers.get("x-ratelimit-remaining-tokens")))
            except Exception: _GROQ_STATE[m] = (time.time(), 0.0)
            if r.status_code == 200:
                try: return _json_from(r.json()["choices"][0]["message"]["content"]), f"groq:{m}"
                except Exception as e: last = f"{m}: bad JSON {repr(e)[:80]}"; continue
            last = f"{m}: HTTP {r.status_code} {r.text[:120]}"
            if r.status_code == 429:
                _LIMIT_HIT["n"] += 1
                w = _reset_s(r.headers.get("retry-after", "") + "s") or _reset_s(r.headers.get("x-ratelimit-reset-tokens")) or 20
                if w > 120: break                                   # daily cap, not the per-minute one: next model
                log(f"elite llm: {m} rate-limited, waiting {w:.0f}s"); time.sleep(w + 1); continue
            if r.status_code == 400 and "json_validate_failed" in r.text: continue   # retry once more, the model produced broken JSON
            break
        log("elite llm:", last)
    raise RuntimeError(last)

def _llm_once(system, user, max_tokens, groq_out, groq_models):
    try: return _gemini(system, user, max_tokens)
    except Exception as e: gerr = str(e)
    try: return _groq(system, user, groq_out, groq_models)
    except TooBig: raise
    except Exception as e: qerr = str(e)
    try: return _gemini(system, user, max_tokens, LITE_MODELS, mark_down=False)
    except Exception as e: raise RuntimeError(f"no AI model answered (Gemini: {gerr[:120]}; Groq: {qerr[:160]}; Gemini lite: {str(e)[:80]})")

def llm(system, user, max_tokens=24000, groq_out=3000, groq_models=None):
    """Brief as the system prompt (verbatim), task + transcript as the user turn.
    Order: Gemini flash models (whole input) -> Groq -> Gemini lite. If every model was busy (429/503/timeout), wait and go round again
    until LLM_DEADLINE instead of failing the job. Raises TooBig when Gemini is unavailable and the input is too large for one Groq request."""
    wait = 20
    while True:
        _LIMIT_HIT["n"] = 0
        try: return _llm_once(system, user, max_tokens, groq_out, groq_models)
        except TooBig: raise
        except RuntimeError as e:
            left = LLM_DEADLINE - time.time()
            if _LIMIT_HIT["n"] == 0 or left < wait + 30: raise
            log(f"elite llm: all models busy, retrying in {wait}s ({left / 60:.0f} min of AI budget left)")
            time.sleep(wait); wait = min(60, wait * 2)
            for k in list(_GEMINI_SKIP): _GEMINI_SKIP.pop(k, None)   # give every model a fresh chance on the next round

# ---------------------------------------------------------------- section 3: sentence units from word timestamps
def sentences(words):
    out, cur = [], []
    def flush():
        if cur:
            out.append({"id": len(out), "start": cur[0]["start"], "end": cur[-1]["end"], "i0": cur[0]["_i"], "i1": cur[-1]["_i"],
                        "text": re.sub(r"\s+([,.!?;:])", r"\1", " ".join(w["word"] for w in cur)).strip()})
            cur.clear()
    for i, w in enumerate(words):
        w = dict(w, _i=i)
        if cur and w["start"] - cur[-1]["end"] > 1.2: flush()
        cur.append(w)
        if re.search(r"[.?!][\"')\]]*$", w["word"]) or len(cur) >= 60: flush()
    flush()
    return out

def _numbered(sents): return "\n".join(f"[{s['id']}] {mmss(s['start'])} {s['text']}" for s in sents)

TERM = re.compile(r"[.!][\"')\]]*$")
BACKCHANNEL = re.compile(r"^(yeah|yes|yep|right|okay|ok|sure|totally|exactly|true|wow|mm-?hmm|uh-?huh|no|nope|for sure|absolutely|interesting|wild|crazy|got it|cool|nice|ha|haha)[.!?,]*$", re.I)
DANGLING_END = re.compile(r"\b(and|but|so|or|because|which|that|like|the|a|to|of|with|if)[.,]?$", re.I)
REFERENT = re.compile(r"^(he|she|they|him|her|them|his|their|it|it's|this|that|that's|these|those|said|says)\b", re.I)
CONTINUES = re.compile(r"^(because|which|so that|and that's why|that's why|and so|and then|but|except|unless|until)\b", re.I)

def _strip_lead(text):
    return re.sub(r"^((um+|uh+|so|and|but|well|yeah|look|like|okay|ok|right|i mean|you know)[,.]?\s+)+", "", text.strip(), flags=re.I)

def _bad_start(s):
    t = s["text"].strip()
    if BACKCHANNEL.match(t) or (len(t.split()) < 3 and not t.endswith("?")): return True
    return bool(H.MID_THOUGHT.match(_strip_lead(t)) or re.match(r"^(and|but|or|because|which)\b", t, re.I))

# ---------------------------------------------------------------- section 2: analyse the whole transcript, then select
SELECT_TASK = """TASK (machine format; the brief above governs every decision):
You have the ENTIRE transcript below, one sentence per line as "[id] m:ss text". Study all of it first, then select only the exceptional clips (no fixed number; an empty list is a valid answer).
Refer to sentences by id only. Clips must not overlap and must run 20-180 seconds of source time in the brief's tiers.
UNDER 1 MINUTE (Hakuna, Dec 17 2026; overrides the brief's longer tiers): every clip must be UNDER 60 seconds, so it fits X as well as TikTok/Shorts/Reels. Pick the start and end so the clip runs 20-57 seconds from its first word to its last word (never 58 s or more). If a great story runs longer, choose the self-contained part of it that completes within 57 seconds, or skip it. Never cut mid-sentence or before the payoff.
drop_ids (optional): ids strictly inside the clip that are unnecessary introductions, repetitive statements or irrelevant exchanges whose removal changes NO meaning (max 4, never the first or last sentence; empty when unsure). Never rearrange.
Scores 1-10, honestly: opening, context, one_idea, flow, payoff, standalone, substance. Return only clips scoring 7+ on all of them.
Use only facts, names and numbers that appear in the lines: title (under 70 chars), why (psychological and content value, 1-2 sentences), thumbnail (2-6 words), caption (platform-appropriate, 1-3 sentences, no emoji, max 2 hashtags, never beyond what is said), highlights (3-8 exact words/short phrases from the clip worth highlighting), emphasis_id (the one sentence id where a subtle zoom-in improves emphasis, or null).
Return ONLY JSON: {"clips":[{"start_id":int,"end_id":int,"drop_ids":[int],"scores":{"opening":int,"context":int,"one_idea":int,"flow":int,"payoff":int,"standalone":int,"substance":int},"title":"","why":"","thumbnail":"","caption":"","highlights":[""],"emphasis_id":null,"speaker":"","x_hook":"","x_quotes":[""]}]}


X STRATEGY (added Dec 17 2026, from @katsuxbt; applies on top of the brief, never against it):
Prefer self-contained STORIES told by a recognisable/famous speaker that carry concrete dollar figures, money stakes, a business deal, conflict, a regret, or a candid confession. Rank these above generic tips, advice lists or praise of the speaker. Keep clips tight and punchy: about 25-57 seconds, and always under 60 seconds (the under-1-minute rule above). Never cut mid-sentence or before the payoff.
For each clip also return: speaker = the full name of the person telling the story ONLY if it is said in the transcript or is obvious from the episode; never invent it (leave "" if unsure); x_hook = one punchy news-style sentence of about 130-180 characters, "<Speaker> says/reveals <surprising dollar figure, money stake, or conflict>", using only facts and numbers actually said in the clip, no hashtags, no emoji; x_quotes = 3-6 exact quotes copied WORD FOR WORD from the clip's own sentences, in clip order, never paraphrased.

TRANSCRIPT:
"""

PART_NOTE = """NOTE: the AI model available right now cannot take the whole episode in one request (free-tier size limit), so the transcript arrives in consecutive parts.
This is part {i} of {n} (sentence ids {a}-{b} of 0-{last}); every part is reviewed the same way and the clips from all parts are then compared and checked together. Select only from the lines in this part.

"""
SEL_OVERLAP = 12   # sentences shared by neighbouring parts, so a moment on a boundary is still seen whole in one part

def _parts(sents, budget_chars):
    parts, i = [], 0
    while i < len(sents):
        j, size = i, 0
        while j < len(sents) and (size + len(_numbered([sents[j]])) + 1 <= budget_chars or j == i):
            size += len(_numbered([sents[j]])) + 1; j += 1
        parts.append(sents[i:j])
        if j >= len(sents): break
        i = max(i + 1, j - SEL_OVERLAP)
    return parts

def select(sents):
    try:
        j, model = llm(BRIEF, SELECT_TASK + _numbered(sents))
        return [c for c in _as_obj(j, "clips").get("clips", []) if isinstance(c, dict)], model
    except TooBig as e:
        log("elite llm: whole transcript too large for Groq free tier, reading it in parts:", e)
    out_tok = 3000
    budget = int((GROQ_TPM - 300 - 50 - out_tok) * GROQ_CHARS_PER_TOKEN) - len(BRIEF) - len(SELECT_TASK) - len(PART_NOTE) - 120
    parts = _parts(sents, budget)
    clips, models = [], set()
    pool = [m.strip() for m in GROQ_MODELS]
    def one(kp):
        k, part = kp
        note = PART_NOTE.format(i=k, n=len(parts), a=part[0]["id"], b=part[-1]["id"], last=sents[-1]["id"])
        order = pool[(k - 1) % len(pool):] + pool[:(k - 1) % len(pool)]     # parts alternate models: each has its own per-minute token budget
        try:
            return llm(BRIEF, SELECT_TASK.replace("TRANSCRIPT:\n", note + "TRANSCRIPT:\n") + _numbered(part), groq_out=out_tok, groq_models=order)
        except Exception as e:
            log(f"elite llm: part {k}/{len(parts)} failed: {str(e)[:160]}"); return None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(pool)) as ex:
        for res in ex.map(one, list(enumerate(parts, 1))):
            if not res: continue
            j, m = res; models.add(m)
            clips += [c for c in _as_obj(j, "clips").get("clips", []) if isinstance(c, dict)]
    if not models: raise RuntimeError("no AI model answered for any part of the transcript")
    return clips, f"{'/'.join(sorted(models))} ({len(parts)} parts)"

def fit(c, sents):
    """Section 3: start on a complete sentence that isn't a continuation; extend the end to finish the thought; never end on a question or dangling word."""
    try: a, b = int(c["start_id"]), int(c["end_id"])
    except Exception: return None, "bad sentence ids"
    if not (0 <= a <= b < len(sents)): return None, "sentence ids out of range"
    a0 = a
    while a < b and a - a0 < 3 and _bad_start(sents[a]): a += 1
    back = 0
    while back < 3 and a > 0 and REFERENT.match(_strip_lead(sents[a]["text"])) and sents[b]["end"] - sents[a - 1]["start"] <= MAX_S:
        a -= 1; back += 1
        while a > 0 and back < 3 and _bad_start(sents[a]): a -= 1; back += 1
    if _bad_start(sents[a]): return None, f"starts mid-conversation: \"{sents[a]['text'][:60]}\""
    ext = 0
    while ext < 4 and b + 1 < len(sents) and sents[b + 1]["end"] - sents[a]["start"] <= MAX_S:
        last, nxt = sents[b]["text"].strip(), sents[b + 1]["text"].strip()
        if not TERM.search(last) or DANGLING_END.search(last.rstrip(".!")) or (last.endswith("?") and not BACKCHANNEL.match(nxt)) or CONTINUES.match(nxt):
            b += 1; ext += 1
        else: break
    last = sents[b]["text"].strip()
    if last.endswith("?"): return None, "ends on a question"
    if not TERM.search(last) or DANGLING_END.search(last.rstrip(".!")): return None, f"ending is not a complete thought: \"{last[-60:]}\""
    drop = sorted({int(d) for d in (c.get("drop_ids") or []) if str(d).lstrip("-").isdigit() and a < int(d) < b})[:4]
    return {"a": a, "b": b, "drop": drop, "extended": ext, "src": c}, None

def window_est(cand, sents):
    """Conservative estimate of the source window length t1 - t0 (what the RAW X clip will measure)."""
    return sents[cand["b"]]["end"] - sents[cand["a"]]["start"] + WINDOW_PAD_S

def _complete_end(sents, b):
    last = sents[b]["text"].strip()
    if last.endswith("?"): return False
    if b + 1 < len(sents) and CONTINUES.match(sents[b + 1]["text"].strip()): return False
    return bool(TERM.search(last)) and not DANGLING_END.search(last.rstrip(".!"))

def clamp_under_minute(cand, sents, words):
    """Under-1-minute rule: if the source window would exceed HARD_MAX_S, end the clip earlier, on the latest sentence boundary that still
    completes a thought (never mid-sentence, never mid-word). -> (cand, None) or (None, reason). Clips already short enough are returned unchanged."""
    if window_est(cand, sents) <= HARD_MAX_S: return cand, None
    a, b0 = cand["a"], cand["b"]
    for b in range(b0 - 1, a - 1, -1):
        trial = dict(cand, b=b, drop=[d for d in cand.get("drop", []) if d < b])
        if window_est(trial, sents) > HARD_MAX_S: continue
        if not _complete_end(sents, b): continue
        if est_duration(trial, sents, words) < MIN_S - 2 or sents[b]["end"] - sents[a]["start"] < MIN_S - 2:
            break
        trial["clamped_from"] = b0
        return trial, None
    return None, f"under-1-minute rule: {window_est(cand, sents):.0f}s source window, and no earlier sentence ends a complete thought within {HARD_MAX_S:.0f}s (kept >= {MIN_S:.0f}s)"

def kept_sents(cand, sents): return [s for s in sents[cand["a"]:cand["b"] + 1] if s["id"] not in cand["drop"]]

def est_duration(cand, sents, words):
    d = sents[cand["b"]]["end"] - sents[cand["a"]]["start"] - sum(sents[i]["end"] - sents[i]["start"] for i in cand["drop"])
    for s in kept_sents(cand, sents):
        for i in range(s["i0"], s["i1"]): d -= max(0.0, words[i + 1]["start"] - words[i]["end"] - 0.3)
    return d

# ---------------------------------------------------------------- sections 6 + 8 (judgement items): first-time-viewer review
JUDGE_TASK = """TASK: you are now doing the brief's section 6 (retention optimisation) and section 8 (final quality control) review for the clips below, as someone encountering the speaker for the first time.
CLIP is exactly what the viewer hears, in order ([removed: ...] marks sentences cut out). BEFORE/AFTER are NOT heard; they only show whether the clip starts mid-conversation or stops before the thought ends.
For each clip answer every item honestly. pass = true only if makes_sense_alone, opening_compelling, no_missing_context, no_misleading_edits, ending_complete and first_3s_stop_scroll are all true and the moment is exceptional, not weak.
If it fails because context is missing at the start (an unexplained he/she/they/it/this, a reply to an unheard question, a story that began earlier) and the BEFORE lines contain that context, or because the ending stops before the thought is complete and the AFTER lines finish it, you MUST give fix {"start_shift":int,"end_shift":int} in whole sentences (negative start_shift = start that many sentences earlier; positive end_shift = continue that many sentences), max 5 each, choosing the smallest shift that makes it pass. fix is null only when no shift can save it.
Return ONLY JSON: {"results":[{"id":int,"pass":bool,"first_3s_stop_scroll":bool,"subject_clear":bool,"creates_curiosity":bool,"ending_delivers":bool,"makes_sense_alone":bool,"opening_compelling":bool,"no_missing_context":bool,"no_misleading_edits":bool,"ending_complete":bool,"exceptional":bool,"reason":"one short sentence","fix":null}]}

"""
JUDGE_ITEMS = ("makes_sense_alone", "opening_compelling", "no_missing_context", "no_misleading_edits", "ending_complete", "first_3s_stop_scroll", "exceptional")

def _judge_item(k, cand, sents):
    a, b = cand["a"], cand["b"]
    before = " ".join(s["text"] for s in sents[max(0, a - 5):a]) or "(start of episode)"
    after = " ".join(s["text"] for s in sents[b + 1:b + 6]) or "(end of episode)"
    body = " ".join(f"[removed: {s['text']}]" if s["id"] in cand["drop"] else s["text"] for s in sents[a:b + 1])
    return f"=== CLIP id={k} ===\nBEFORE (not heard): {before}\nCLIP: {body}\nAFTER (not heard): {after}"

def _judge_batch(items):
    try:
        j, model = llm(BRIEF, JUDGE_TASK + "\n\n".join(t for _, t in items), max_tokens=8000, groq_out=2500)
    except TooBig:
        if len(items) == 1: raise
        h = len(items) // 2
        a, ma = _judge_batch(items[:h]); b, mb = _judge_batch(items[h:])
        return {**a, **b}, ma or mb
    out = {}
    for r in _as_obj(j, "results").get("results", []):
        try: out[int(r["id"])] = r
        except Exception: continue
    return out, model

def judge(cands, sents):
    if not cands: return {}, None
    return _judge_batch([(k, _judge_item(k, c, sents)) for k, c in enumerate(cands)])

def judge_fails(r):
    if not r: return ["no review returned"]
    f = [k.replace("_", " ") for k in JUDGE_ITEMS if not r.get(k)]
    if not r.get("pass") and not f: f.append("reviewer rejected it")
    return f

def _sel(c):
    sc = c.get("scores") or {}
    try: vals = [float(sc[k]) for k in ("opening", "context", "one_idea", "flow", "payoff", "standalone", "substance")]
    except Exception: return 0.0, 0.0
    return sum(vals) / len(vals), min(vals)

def _apart(f, g, sents): return sents[f["b"]]["end"] < sents[g["a"]]["start"] or sents[f["a"]]["start"] > sents[g["b"]]["end"]

def choose(sents, words, emit=None):
    props, m1 = select(sents)
    rejected, cands = [], []
    for c in props:
        avg, mn = _sel(c)
        try: sa = sents[min(max(0, int(c.get("start_id") or 0)), len(sents) - 1)]["start"]
        except Exception: sa = 0
        label = f"{mmss(sa)} \"{str(c.get('title') or '')[:60]}\""
        if mn < 7: rejected.append((label, f"section 2/9: not exceptional (lowest rubric score {mn:.0f}/10)")); continue
        f, why = fit(c, sents)
        if not f: rejected.append((label, "section 3: " + why)); continue
        d = est_duration(f, sents, words)
        if d < MIN_S - 2 or sents[f["b"]]["end"] - sents[f["a"]]["start"] > MAX_S + 15: rejected.append((label, f"section 4: length {d:.0f}s outside 20-180 s")); continue
        f, why = clamp_under_minute(f, sents, words)          # under-1-minute rule, before the review so the review judges the clip as delivered
        if not f: rejected.append((label, why)); continue
        f.update(label=label, avg=avg); cands.append(f)
    meta_text = " ".join(str(v) for v in (META or {}).values())
    cands.sort(key=lambda f: X.rank_key(f, sents, meta_text)); keep = []   # @katsuxbt: story-first (money/deal/conflict stories, tight 25-60 s), then the brief's own scores
    for f in cands:
        if all(_apart(f, g, sents) for g in keep): keep.append(f)
        else: rejected.append((f["label"], "overlaps a stronger moment"))
    if emit: emit("status", text=f"Studied the whole transcript: {len(props)} moment(s) proposed, {len(keep)} passed the structure/length checks. Running the first-time-viewer review…")
    verdicts, m2 = judge(keep, sents)
    final, retry = [], []
    for k, f in enumerate(keep):
        r = verdicts.get(k); f["verdict"] = r
        fails = judge_fails(r)
        if not fails: final.append(f); continue
        fx = (r or {}).get("fix")
        if isinstance(fx, dict):
            try: ss, es = max(-5, min(5, int(fx.get("start_shift") or 0))), max(-5, min(5, int(fx.get("end_shift") or 0)))
            except Exception: ss = es = 0
            if ss or es:
                g, _ = fit({**f["src"], "start_id": f["a"] + ss, "end_id": f["b"] + es}, sents)
                cwhy = None
                if g: g, cwhy = clamp_under_minute(g, sents, words)   # a review fix may never push the clip to 1 minute or more
                if g: g.update(label=f["label"], avg=f["avg"], fixed=f"start {ss:+d}, end {es:+d} sentence(s)"); retry.append(g); continue
                if cwhy: rejected.append((f["label"], "section 6/8 review failed: " + ", ".join(fails) + "; " + cwhy)); continue
        rejected.append((f["label"], "section 6/8 review failed: " + ", ".join(fails) + f" ({(r or {}).get('reason', '')})"))
    if retry:
        v2, _ = judge(retry, sents)
        for k, g in enumerate(retry):
            r = v2.get(k); g["verdict"] = r; fails = judge_fails(r)
            if not fails and all(_apart(g, h, sents) for h in final): final.append(g)
            else: rejected.append((g["label"], "section 6/8 review failed after adjusting the cut: " + ", ".join(fails or ["overlap"])))
    final.sort(key=lambda f: X.rank_key(f, sents, meta_text)); final = final[:MAX_CLIPS]
    final.sort(key=lambda f: sents[f["a"]]["start"])
    return final, rejected, f"{m1} (selection) + {m2} (review)"

# ---------------------------------------------------------------- section 3/5A/5B: exact cut plan
def edit_plan(cand, sents, words, source):
    a, b = cand["a"], cand["b"]
    i0, i1 = sents[a]["i0"], sents[b]["i1"]
    prev_end = words[i0 - 1]["end"] if i0 > 0 else 0.0
    nxt = words[i1 + 1]["start"] if i1 + 1 < len(words) else words[i1]["end"] + 0.5
    t0 = max(0.0, max(prev_end + 0.03, words[i0]["start"] - 0.10))
    t1 = min(words[i1]["end"] + 0.25, max(words[i1]["end"] + 0.05, nxt - 0.03))
    drop_cuts, dropped = [], []
    for d in cand["drop"]:
        s = sents[d]
        lo = words[s["i0"] - 1]["end"] - t0 + 0.06
        hi = words[s["i1"] + 1]["start"] - t0 - 0.06
        if hi - lo > 0.2: drop_cuts.append((lo, hi)); dropped.append(s)
    kept = [w for s in sents[a:b + 1] if s not in dropped for w in words[s["i0"]:s["i1"] + 1]]
    try: quiet = TR.silences(source, t0, t1)
    except Exception as e: quiet = []; log("silence detection failed:", str(e)[-120:])
    raw = [c for c in TR.plan_cuts_raw(kept, t0, t1, quiet) if not any(c[0] < hi and lo < c[1] for lo, hi in drop_cuts)]
    for qa, qb in quiet or []:
        x, y = qa + 0.15, qb - 0.15
        if y - x >= 0.4 and x > 0.05 and y < t1 - t0 - 0.05 and not any(x < c[1] and c[0] < y for c in drop_cuts + raw): raw.append((x, y))
    merged = []
    for c in sorted(drop_cuts + raw):
        if merged and c[0] <= merged[-1][1] + 0.02: merged[-1] = (merged[-1][0], max(merged[-1][1], c[1]))
        else: merged.append(c)
    inside = lambda w: any(c[0] <= w["start"] - t0 and w["end"] - t0 <= c[1] for c in merged)
    removed = [w for w in kept if inside(w)]
    return {"t0": t0, "t1": t1, "cuts": merged, "dropped": dropped, "pause_cuts": [c for c in merged if c not in drop_cuts], "removed_words": removed,
            "kept": [w for w in kept if not inside(w)], "span": words[i0:i1 + 1]}

def transcript_diff(plan):
    """Section 3 proof: the output words are the source span in the same order, minus only whole removed sentences and standalone filler sounds."""
    span, kept = plan["span"], plan["kept"]
    dropped_ids = {id(w) for s in plan["dropped"] for w in span if s["start"] - 0.01 <= w["start"] <= s["end"] + 0.01}
    it = iter(range(len(span))); pos = []
    for w in kept:
        for j in it:
            if span[j] is w: pos.append(j); break
        else: return False, "output words are not the source words in their original order"
    gone = [span[j] for j in range(len(span)) if j not in set(pos)]
    bad = [w["word"] for w in gone if id(w) not in dropped_ids and not TR.FILLER.match(w["word"].strip())]
    if bad: return False, "non-filler words removed outside a reviewed sentence cut: " + " ".join(bad[:10])
    return True, f"{len(kept)}/{len(span)} source words kept in original order; removed: {len(dropped_ids)} words in {len(plan['dropped'])} reviewed sentence(s), {len(gone) - len(dropped_ids)} filler sound(s); no other word touched"

# ---------------------------------------------------------------- section 5D: subtitles
def _norm(w): return re.sub(r"[^a-z0-9$%]", "", w.lower())

def highlight_set(phrases, kept):
    toks = [_norm(w["word"]) for w in kept]; hi = set()
    for p in phrases or []:
        pt = [_norm(x) for x in str(p).split() if _norm(x)]
        if not pt or len(pt) > 4: continue
        for i in range(len(toks) - len(pt) + 1):
            if toks[i:i + len(pt)] == pt: hi.update(j for j in range(i, i + len(pt)) if toks[j] not in R.STOP)   # keywords only, never 'their'/'the'
    for i, w in enumerate(kept):
        if re.search(r"[$%]|\d", w["word"]) or re.fullmatch(r"(million|billion|trillion|thousand)[.,!?]*", w["word"].lower()): hi.add(i)
    return hi

def subtitle_phrases(cwords, max_words=6, max_px=1500):
    L = R.LAYOUT; out, i, n = [], 0, len(cwords)
    while i < n:
        take = 1
        while take < max_words and i + take < n:
            if re.search(r"[.?!]$", cwords[i + take - 1]["word"]): break
            if re.search(r",$", cwords[i + take - 1]["word"]) and take >= 2: break
            if cwords[i + take]["start"] - cwords[i + take - 1]["end"] > 0.4: break
            if R.text_width(" ".join(w["word"] for w in cwords[i:i + take + 1]), L, FONT_SIZE) > max_px: break
            take += 1
        out.append(list(range(i, i + take))); i += take
    return out

def subtitle_band(tmp, dur, content_wh):
    """Safe-area band off faces: bottom (y 955 of 1080, inside the 10% action-safe margin) unless faces reach into it, then top (y 115)."""
    bottom, top = 955, 115
    try:
        from . import track
        an = track.analyse(tmp, dur)
        if not an.get("ok"): return bottom, f"bottom band (centre y≈{bottom}px of 1080, inside the safe area); no face detected to avoid"
        cw, ch = content_wh; k = min(W / cw, H_ / ch); oy = (H_ - ch * k) / 2
        bots, tops = [], []
        for fs in an.get("faces", []):
            for (cx, cy, fh, act) in fs: bots.append(oy + (cy + 0.62 * fh) * k); tops.append(oy + (cy - 0.62 * fh) * k)
        if not bots: return bottom, "bottom band, no faces detected"
        bots.sort(); tops.sort(); b90 = bots[int(0.9 * (len(bots) - 1))]; t10 = tops[int(0.1 * (len(tops) - 1))]
        if b90 < bottom - 55: return bottom, f"bottom band (centre y≈{bottom}px of 1080), clear of faces (lowest chin ≈{b90:.0f}px)"
        if t10 > top + 60: return top, f"top band (centre y≈{top}px): faces reach the bottom band (chin ≈{b90:.0f}px) but the top is clear (forehead ≈{t10:.0f}px)"
        return bottom, f"bottom band (centre y≈{bottom}px) over the chest: faces fill the frame (chin ≈{b90:.0f}px, forehead ≈{t10:.0f}px), so this is the least intrusive safe-area spot"
    except Exception as e:
        return bottom, f"bottom band (face check failed: {type(e).__name__})"

def write_subs(path, cwords, hi_idx, dur, cy):
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H_}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{R.FONT},{FONT_SIZE},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,3.2,1.5,5,96,96,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [hdr]; phrases = subtitle_phrases(cwords); words_out = []; hl = []
    for k, ph in enumerate(phrases):
        st = cwords[ph[0]]["start"]; en = cwords[ph[-1]]["end"]
        if k + 1 < len(phrases):
            nxt = cwords[phrases[k + 1][0]]["start"]; en = min(max(en + 0.15, st + 0.5), nxt - 0.01)
        else: en = min(dur, en + 0.4)
        if k == 0: st = min(st, 0.05)
        parts = []
        for i in ph:
            w = R.esc(cwords[i]["word"]); words_out.append(cwords[i]["word"])
            if i in hi_idx: parts.append(YELLOW + w + WHITE); hl.append(cwords[i]["word"])
            else: parts.append(w)
        ev.append(f"Dialogue: 0,{R.ass_time(st)},{R.ass_time(en)},Sub,,0,0,0,,{{\\pos({W // 2},{cy})\\an5\\blur0.5}}{' '.join(parts)}\n")
    Path(path).write_text("".join(ev))
    return {"events": len(phrases), "words_out": words_out, "highlighted": hl}

def zoom_expr(es, ee, dur, ramp=0.8):
    p_in = f"clip((t-{es:.3f})/{ramp},0,1)"; zin = f"({p_in})*({p_in})*(3-2*({p_in}))"
    if ee >= dur - 3.0: return f"(1+{ZOOM}*{zin})", "holds to the end"
    p_out = f"clip((t-{ee + 0.25:.3f})/{ramp},0,1)"; zout = f"({p_out})*({p_out})*(3-2*({p_out}))"
    return f"(1+{ZOOM}*({zin}-{zout}))", f"eases back out over {ramp:.1f}s after the sentence"

# ---------------------------------------------------------------- render (sections 1, 5)
def render(source, cand, sents, words, work, outdir, k):
    plan = edit_plan(cand, sents, words, source)
    t0, t1 = plan["t0"], plan["t1"]; stem = f"cand{k}"
    try: crop = R.detect_content(source, t0, t1)
    except Exception as e: crop = None; log("bar detection failed:", str(e)[-120:])
    if t1 - t0 >= EXPORT_MAX_S:   # under-1-minute rule: never render a window that could reach 1 minute
        raise RuntimeError(f"under-1-minute rule: source window is {t1 - t0:.1f}s (limit {EXPORT_MAX_S:.0f}s)")
    applied = {}
    tmp, ln = R.prepare_cut(source, t0, t1, work, stem, cuts=plan["cuts"], voice=True, info=applied, crop=crop, fade=0.02, lufs=LUFS)
    if plan["cuts"] and not applied.get("cuts"): raise RuntimeError("the cut step failed, so the planned edit can't be applied exactly")
    cwords = TR.remap(plan["kept"], t0, plan["cuts"])
    sw, sh, dur = R.probe(tmp)
    cy, band_note = subtitle_band(tmp, dur, (sw, sh))
    src = cand["src"]
    hi_idx = highlight_set(src.get("highlights"), plan["kept"])
    ass = Path(work) / f"{stem}.ass"
    subinfo = write_subs(ass, cwords, hi_idx, dur, cy)
    zoom = zexpr = None
    try: eid = int(src.get("emphasis_id")) if src.get("emphasis_id") is not None else None
    except Exception: eid = None
    if eid is not None and cand["a"] <= eid <= cand["b"] and eid not in cand["drop"]:
        ews = [cw for cw, w in zip(cwords, plan["kept"]) if sents[eid]["start"] - 0.01 <= w["start"] <= sents[eid]["end"] + 0.01]
        if ews and ews[-1]["end"] - ews[0]["start"] >= 1.5:
            zexpr, znote = zoom_expr(ews[0]["start"], ews[-1]["end"], dur)
            zoom = {"start": ews[0]["start"], "end": ews[-1]["end"], "text": sents[eid]["text"], "note": znote}
    q = lambda x: (str(x).replace("\\", "/") if os.name == "nt" else str(x)).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")   # Windows: forward slashes in filter paths
    ar = sw / sh; notes = []
    if abs(ar - 16 / 9) < 0.01: base = f"scale={W}:{H_}:flags=bicubic,setsar=1"; fit_note = "full frame scaled to 1920x1080, nothing cropped"
    else:   # never crop the composition: letterbox/pillarbox inside 1920x1080
        base = f"scale={W}:{H_}:force_original_aspect_ratio=decrease:flags=bicubic,pad={W}:{H_}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
        fit_note = f"picture is {sw}x{sh} (not exactly 16:9), so it is fitted inside 1920x1080 with thin black bars rather than cropped"
    if sh < 1080 and sw < 1920: notes.append(f"source is {sw}x{sh}, below 1080p: upscaled to 1920x1080")
    chain = base
    if zexpr: chain += f",scale=w='2*trunc({W // 2}*{zexpr})':h='2*trunc({H_ // 2}*{zexpr})':eval=frame:flags=bicubic,crop={W}:{H_}:(in_w-{W})/2:(in_h-{H_})/2"
    chain += f",subtitles='{q(ass)}':fontsdir='{q(R.FONTS)}'"
    out = Path(outdir) / f"{stem}.mp4"
    gs = Path(work) / f"{stem}.filter"; gs.write_text(f"[0:v]{chain}[v]")
    for crf in (19, 24, 28):   # Telegram 50 MB bot upload limit
        R.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp), "-filter_complex_script", str(gs), "-map", "[v]", "-map", "0:a", "-af", ln]
              + R.X264 + ["-crf", str(crf), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest", str(out)])
        if out.stat().st_size <= 48 * 1024 * 1024: break
    tmp.unlink(missing_ok=True)
    osw, osh = R.probe(source)[:2]
    return out, {"plan": plan, "crop": crop, "fit_note": fit_note, "notes": notes, "subs": subinfo, "band": band_note, "zoom": zoom, "cwords": cwords, "source_wh": (osw, osh)}

# ---------------------------------------------------------------- section 8: automated QC
def _probe_full(path):
    j = json.loads(R.subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,display_aspect_ratio,sample_aspect_ratio:format=duration", "-of", "json", str(path)], text=True))
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    return v, float(j["format"]["duration"]), any(s["codec_type"] == "audio" for s in j["streams"])

def _loudness(path):
    p = R.subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", p.stderr); pk = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", p.stderr)
    return (float(i[-1]) if i else None), (float(pk[-1]) if pk else None)

def _silences(path, d=1.0):
    p = R.subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", f"silencedetect=noise=-38dB:d={d}", "-f", "null", "-"], capture_output=True, text=True)
    return [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", p.stderr)]

def qc(out, info, cand):
    """-> (list of (check, passed, detail)). Every section-8 item: measured ones by code, judgement ones from the review."""
    checks = []
    v, d, has_a = _probe_full(out)
    w, h = int(v["width"]), int(v["height"]); sar = v.get("sample_aspect_ratio", "1:1")
    checks.append(("Entire video is 16:9 landscape", w * 9 == h * 16 and sar in ("1:1", "0:1", "N/A"), f"{w}x{h}, SAR {sar}"))
    checks.append(("Resolution is 1920 × 1080 where available", (w, h) == (W, H_), f"{w}x{h}" + (" (" + "; ".join(info["notes"]) + ")" if info["notes"] else "")))
    checks.append((f"Length {MIN_S:.0f} s to under {EXPORT_MAX_S:.0f} s (section 4 + under-1-minute rule)", MIN_S - 0.5 <= d < EXPORT_MAX_S, f"{d:.1f}s, {tier_for(d)}"))
    r = cand.get("verdict") or {}
    for item, key in (("The clip makes sense without watching the full episode", "makes_sense_alone"), ("The opening is compelling", "opening_compelling"),
                      ("No important context is missing", "no_missing_context"), ("Ending delivers a complete thought", "ending_complete")):
        checks.append((item, bool(r.get(key)), "first-time-viewer review" + ("" if r.get(key) else f": {r.get('reason', '')}")))
    ok_diff, diff = transcript_diff(info["plan"])
    checks.append(("No misleading edits", ok_diff and bool(r.get("no_misleading_edits")), diff + "; review: " + ("no misleading edit" if r.get("no_misleading_edits") else "flagged")))
    cw = info["cwords"]
    subs_ok = info["subs"]["words_out"] == [x["word"] for x in info["plan"]["kept"]] and len(cw) > 0
    checks.append(("Subtitles are accurate", subs_ok, f"{len(info['subs']['words_out'])} subtitle words = the transcript words of the cut, in order" if subs_ok else "subtitle words differ from the transcript"))
    lu, pk = _loudness(out) if has_a else (None, None)
    checks.append(("Audio is clear", has_a and lu is not None and abs(lu - LUFS) <= 1.5 and (pk is None or pk <= -0.5), f"{lu} LUFS integrated (target {LUFS:g}), peak {pk} dBFS, voice clean-up on, no music"))
    lead = cw[0]["start"] if cw else 99; tail = d - cw[-1]["end"] if cw else 99
    sil = _silences(out)
    checks.append(("No unnecessary dead air", lead <= 0.35 and tail <= 1.0 and not sil, f"{lead:.2f}s before the first word, {tail:.2f}s after the last, {len(sil)} silence(s) over 1 s"))
    z = info["zoom"]
    checks.append(("No distracting visual effects", True, (f"one subtle {int(ZOOM * 100)}% eased zoom" if z else "no zoom") + ", no transitions, no animations, no overlays besides subtitles"))
    return checks

# ---------------------------------------------------------------- section 7: clip card
def _clean(s, n=None):
    s = re.sub(r"\s+", " ", str(s or "")).strip(); return s[:n] if n else s

def card(n, cand, sents, info, dur, offset, checks):
    src, plan = cand["src"], info["plan"]
    text = " ".join(s["text"] for s in kept_sents(cand, sents))
    opening, ending = sents[cand["a"]]["text"], sents[cand["b"]]["text"]
    title = _clean(src.get("title"), 90) or _clean(opening, 70)
    thumb = _clean(src.get("thumbnail"), 60)
    if not (2 <= len(thumb.split()) <= 6): thumb = " ".join(re.findall(r"[\w$%'’-]+", title)[:5])
    caption = _clean(src.get("caption"), 600)
    flat = text.replace(",", "")
    if not caption or any(x.strip(".,").replace(",", "") not in flat for x in re.findall(r"\d[\d,.]*", caption) if x.strip(".,")):
        caption = f"\"{_clean(opening, 200)}\""   # section 9: a number the speaker didn't say never reaches the caption
    ed = [f"Cut in at {ts(plan['t0'] + offset)}, 0.1 s before the first word of the opening sentence (no dead air); cut out at {ts(plan['t1'] + offset)} right after the closing sentence."]
    for s in plan["dropped"]:
        ed.append(f"Cut {ts(s['start'] + offset)}-{ts(s['end'] + offset)}: \"{_clean(s['text'], 140)}\" (unnecessary aside/repetition; reviewed: meaning unchanged, nothing reordered).")
    pc = plan["pause_cuts"]
    ed.append(f"Removed {len(pc)} pause(s)/filler sound(s), {sum(b - a for a, b in pc):.1f}s total, only inside measured silence, 120 ms of breath kept, 20 ms audio crossfades" + (f"; filler sounds removed: {', '.join(w['word'] for w in plan['removed_words'] if TR.FILLER.match(w['word'].strip()))}" if any(TR.FILLER.match(w['word'].strip()) for w in plan['removed_words']) else "") + "." if pc else "No pause long enough to remove: natural rhythm kept, no jump cuts.")
    z = info["zoom"]
    ed.append(f"Zoom: subtle 1.00→{1 + ZOOM:.2f} eased push-in at {z['start']:.1f}s on \"{_clean(z['text'], 100)}\", {z['note']}." if z else "Zoom: none (it would not improve emphasis here).")
    ed.append(f"Visual: no transitions, animations or effects. Audio: voice clean-up (80 Hz high-pass, light denoise, presence EQ), normalised to {LUFS:g} LUFS, no music.")
    if cand.get("fixed"): ed.append(f"Cut points adjusted by the review: {cand['fixed']}.")
    if cand.get("clamped_from") is not None: ed.append("Under-1-minute rule: the moment ran past 58 s, so the clip ends earlier, on the last sentence that completes the thought within 58 s.")
    hl = list(dict.fromkeys(info["subs"]["highlighted"]))
    sub = (f"Highlight: {', '.join(hl[:12]) if hl else 'none'} (yellow). Word-for-word, {info['subs']['events']} lines of 1-6 words, Poppins Bold {FONT_SIZE}px white with black outline, one line, centred, same position all clip: {info['band']}.")
    sw, sh = info["source_wh"]
    fr = f"Landscape kept end to end. Source {sw}x{sh}" + (f"; flat baked-in bars removed ({info['crop']})" if info["crop"] else "") + f"; {info['fit_note']}; no reframing, no portrait crop, speaker framing and gestures as shot" + ("; " + "; ".join(info["notes"]) if info["notes"] else "") + "."
    fields = [f"CLIP {n}", f"Clip title: {title}", f"Original timestamp: {ts(plan['t0'] + offset)} - {ts(plan['t1'] + offset)}", f"Duration: {dur:.1f}s ({tier_for(dur)})",
              f"Opening hook: \"{_clean(opening, 300)}\"", f"Why this clip works: {_clean(src.get('why'), 400)}", "Editing instructions:\n- " + "\n- ".join(ed),
              f"Subtitle instructions: {sub}", f"16:9 framing instructions: {fr}", f"Ending: \"{_clean(ending, 300)}\"", f"Suggested thumbnail text: {thumb}", f"Caption: {caption}"]
    qc_txt = "FINAL QC (section 8): " + " | ".join(f"{'PASS' if ok else 'FAIL'} {name}" for name, ok, _ in checks)
    return "\n".join(fields), qc_txt, {"title": title, "thumbnail": thumb, "caption": caption, "opening": opening, "ending": ending}

# ---------------------------------------------------------------- entry
SECTION1_NOTICE = ("This video is {w}x{h} ({shape}). Your brief requires every clip to be native 16:9 landscape at 1920x1080, and this source can't satisfy that "
                   "without reframing it or adding background space, so I haven't changed the format or made any clips. Send a landscape (16:9) version and I'll clip it.")

def source_check(source):
    w, h, _ = R.probe(source)
    if w <= 0 or h <= 0: return False, "I couldn't read this video's size, so I can't check it meets the 16:9 rule."
    if w / h < 1.5: return False, SECTION1_NOTICE.format(w=w, h=h, shape="vertical" if h > w else "square")
    return True, ""

def run(source, opts, outdir, emit, load):
    outdir = Path(outdir)
    ok, msg = source_check(source)
    if not ok: emit("error", text=msg); return []
    work, source, offset, words, _ = load(source, opts, outdir, emit)
    global META
    META = dict(opts.get("meta") or {})
    sents = sentences(words)
    sw, sh, _ = R.probe(source)
    if sh < 1080: emit("status", text=f"Honest note: the source is {sw}x{sh}, below 1080p. Clips are delivered at 1920x1080 but upscaled, so they won't be as sharp as a native 1080p source.")
    final, rejected, method = choose(sents, words, emit)
    if not final:
        emit("rejected", items=rejected, none=True); return []
    emit("status", text=f"{len(final)} moment(s) passed selection and review ({method}). Editing in 16:9 1920x1080…")
    results = []
    for k, cand in enumerate(final, 1):
        try:
            out, info = render(source, cand, sents, words, work, outdir, k)
            checks = qc(out, info, cand)
            fails = [f"{name} ({detail})" for name, ok, detail in checks if not ok]
            if fails:
                rejected.append((cand["label"], "section 8 QC failed: " + "; ".join(fails))); out.unlink(missing_ok=True); continue
            n = len(results) + 1
            final_path = out.with_name(f"clip{n}-16x9-1920x1080.mp4"); out.rename(final_path)
            dur = _probe_full(final_path)[1]
            text_card, qc_txt, meta = card(n, cand, sents, info, dur, offset, checks)
            transcript = TS.format_transcript(info["plan"]["kept"])
            (outdir / f"clip{n}-card.txt").write_text(text_card + "\n\n" + qc_txt + "\n" + "\n".join(f"  {'PASS' if ok else 'FAIL'} {nm}: {dt}" for nm, ok, dt in checks) + "\n")
            (outdir / f"clip{n}-transcript.txt").write_text(transcript + "\n")
            res = {"elite": True, "n": n, "path": str(final_path), "card": text_card, "qc": qc_txt, "checks": checks, "duration": dur, "width": W, "height": H_,
                   "start": ts(info["plan"]["t0"] + offset), "end": ts(info["plan"]["t1"] + offset), "transcript": transcript, **meta}
            if dur >= EXPORT_MAX_S:   # final export check (edited 16:9)
                rejected.append((cand["label"], f"under-1-minute rule: edited clip measured {dur:.2f}s"))
                for fp in (final_path, outdir / f"clip{n}-card.txt", outdir / f"clip{n}-transcript.txt"): Path(fp).unlink(missing_ok=True)
                continue
            # @katsuxbt X strategy: raw unedited 16:9 X clip + quote-led X caption + separate credit self-reply, paired with this clip
            raw_too_long = None
            try:
                raw_path, raw_dur = X.render_raw_x(source, info["plan"], words, work, outdir / f"clip{n}-X-raw-16x9.mp4", info.get("crop"))
                raw_words = X.raw_window_words(words, info["plan"])
                xb = X.build_x(cand["src"], raw_words, META, opts)
                res.update(x_raw_path=str(raw_path), x_raw_duration=raw_dur, x_caption=xb["caption"], x_credit=xb["credit"], x_warnings=xb["warnings"],
                           story_score=cand.get("story_score"), story_notes=cand.get("story_notes"))
                (outdir / f"clip{n}-X-caption.txt").write_text(xb["caption"] + "\n\n----- first self-reply -----\n" + xb["credit"] + "\n")
                if raw_dur >= EXPORT_MAX_S: raw_too_long = raw_dur   # final export check (raw X 16:9)
            except Exception as e:
                log(f"clip {n}: X raw clip/caption failed: {repr(e)[:200]}"); res["x_error"] = f"{type(e).__name__}: {str(e)[:120]}"
                if "under-1-minute" in str(e): raw_too_long = info["plan"]["t1"] - info["plan"]["t0"]
            if raw_too_long is not None:   # never deliver a clip whose X version reaches 1 minute
                rejected.append((cand["label"], f"under-1-minute rule: raw X clip measured {raw_too_long:.2f}s"))
                for fp in (final_path, outdir / f"clip{n}-X-raw-16x9.mp4", outdir / f"clip{n}-card.txt", outdir / f"clip{n}-transcript.txt", outdir / f"clip{n}-X-caption.txt"):
                    Path(fp).unlink(missing_ok=True)
                continue
            results.append(res); emit("clip", **res)
        except Exception as e:
            log(f"candidate {k} failed: {repr(e)[:300]}")
            rejected.append((cand["label"], f"render failed: {type(e).__name__}: {str(e)[:120]}"))
    emit("rejected", items=rejected, none=not results)
    (outdir / "cards.md").write_text("\n\n---\n\n".join(r["card"] + "\n\n" + r["qc"] for r in results) + ("\n\n---\n\nREJECTED:\n" + "\n".join(f"- {l}: {r}" for l, r in rejected) if rejected else ""))
    shutil.rmtree(work, ignore_errors=True)
    return results
