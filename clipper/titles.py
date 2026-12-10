"""Per-clip hook titles. Candidates come only from that clip's own transcript (model-written titles are validated against it,
plus verbatim phrases lifted from it). Every candidate is scored 0-100 on a rubric drawn from hook-research.md:
specificity 25 | curiosity gap 20 | tension 20 | clear in 2 s 15 | truthful payoff 20. Hard rejects: numbers not in the clip,
hype/AI-sounding words the speaker never said, generic template titles. Across a job the same structure is penalised."""
import re
from . import hooks as H

STOP = set("a an the and or but so to of in on at for with is are was were be been it its it's i i'm you your we they he she that this these those what which who as if then than not no do did does have has had my me our their them just like there here would will can could from by about into over also very really more most some any all out up down".split())
WEAK_EDGE = STOP | {"nobody", "anyone", "everyone", "one", "thing", "things", "way", "because", "when", "while", "where", "how", "why"}
HYPE = re.compile(r"\b(secret|secrets|ultimate|game[- ]?changer|mind[- ]?blowing|unlock|unlocking|revolutionary|shocking|insane|incredible|unbelievable|you won'?t believe|nobody tells you|guaranteed|get rich|hack|hacks|delve|dive into|landscape|unleash|supercharge|elevate|journey|masterclass|explosive|jaw[- ]?dropping|life[- ]?changing|goldmine|blueprint|skyrocket|crushing it|here'?s why|what you need to know|everything you need)\b", re.I)
GENERIC = re.compile(r"^(the (power|truth|secret|ultimate|hidden|art|science|key) (of|to|behind)|how (to|\w+ (built|changed|works|made))\b|why .* matters|inside |understanding |unlocking |lessons (from|on)|a (deep )?dive)", re.I)
LOSS = re.compile(r"\b(lose|lost|losing|loss|losses|wrong|mistake|mistakes|fail|failed|risk|cost|costs|broke|crash|crashed|debt|died|fired|bankrupt|scam|trap|never|stop|worst|dead|wiped|rug|ponzi|bubble|collapse|sold|bleed|burn|burned|zero)\b", re.I)
CONTRAST = re.compile(r"\b(but|instead|still|without|after|before|until|only|even|yet|despite)\b", re.I)
Q_START = re.compile(r"^(why|how|what|when|who|is|are|do|does|did|can|could|will|would|should|was|were)\b", re.I)

def _w(t): return re.findall(r"[A-Za-z0-9$%'’.,-]+", t)
def _lc(w): return re.sub(r"[^a-z0-9$%']", "", w.lower())
def content(t): return [x for x in (_lc(w) for w in _w(t)) if x and x not in STOP and len(x) >= 3]

def structure(t):
    s = t.strip()
    if s.endswith("?") or Q_START.match(s): return "question"
    if re.match(r"^if you\b", s, re.I): return "if-you"
    if H.CONTRARIAN.search(s) or re.match(r"^(stop|never|don't|nobody|no one)\b", s, re.I): return "contrarian"
    if H.STORY.match(s) or re.match(r"^(in|back in|by) (19|20)\d\d\b", s, re.I): return "story"
    if H.NUMBER.search(s): return "number"
    if re.search(r"\b[A-Z][a-z]+", s[1:]) or H.NAMES.search(s): return "name"
    return "statement"

def _grounded_numbers(title, clip_text):
    ct = clip_text.lower().replace(",", "")
    words = {"million": "million", "billion": "billion", "trillion": "trillion"}
    for x in re.findall(r"\d[\d,\.]*", title):
        x = x.replace(",", "").strip(".")
        if x and x not in ct: return False
    return True

def score_title(title, clip_text, tail_text, used=(), others=()):
    """Returns (total, parts) or (None, reason) when rejected."""
    t = re.sub(r"\s+", " ", title).strip().strip("\"'")
    w = t.split()
    if not 5 <= len(w) <= 8: return None, "length"
    if HYPE.search(t) and not HYPE.search(clip_text): return None, "hype word not in clip"
    if GENERIC.match(t): return None, "generic template"
    if not _grounded_numbers(t, clip_text): return None, "number not in clip"
    if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", t): return None, "emoji"
    ct_words = set(content(clip_text))
    tw = content(t)
    frac = sum(1 for x in tw if x in ct_words or x.rstrip("s") in ct_words or x + "s" in ct_words) / max(1, len(tw))
    caps = [x for x in re.findall(r"\b[A-Z][a-zA-Z'’]{2,}", " ".join(w[1:])) if x.lower() not in STOP]
    if any(c.lower().rstrip("'s’") not in clip_text.lower() for c in caps): return None, "name not in clip"
    if frac < 0.4: return None, f"only {frac:.0%} of key words come from the clip"
    spec = 0
    if H.NUMBER.search(t): spec += 14
    if H.NAMES.search(t) or re.search(r"\b[A-Z][a-z]{2,}\b", " ".join(w[1:])): spec += 8
    if re.search(r"\$|%", t): spec += 3
    spec = min(25, spec)
    cur = 0
    st = structure(t)
    if t.endswith("?"): cur += 14
    elif Q_START.match(t): cur += 10
    if st == "if-you": cur += 10
    if CONTRAST.search(t): cur += 6
    cur = min(20, cur)
    ten = min(20, 8 * len(LOSS.findall(t)) + (4 if H.CONTRARIAN.search(t) else 0))
    clarity = 10
    if len(w) in (6, 7): clarity += 3
    if sum(len(x) for x in w) / len(w) <= 6.2: clarity += 2
    if re.search(r"[;:]|,.*,", t): clarity -= 3
    if _lc(w[0]) in ("and", "but", "so", "because", "or") or _lc(w[-1]) in WEAK_EDGE: clarity -= 6
    clarity = max(0, clarity)
    tail = set(content(tail_text))
    truth = 15 * min(1.0, max(0.0, (frac - 0.3) / 0.6)) + (5 if (set(tw) & tail) else 0)
    parts = {"specificity": spec, "curiosity": cur, "tension": ten, "clarity": clarity, "truth": round(truth)}
    total = spec + cur + ten + clarity + truth
    # keep the same structure / wording from repeating across clips in one job
    if st in used: total -= 12
    tl = set(tw)
    for o in others:
        ow = set(content(o))
        if ow and len(tl & ow) / max(1, len(tl | ow)) > 0.5: total -= 15
        if _lc(o.split()[0]) == _lc(w[0]) and _lc(o.split()[1]) == _lc(w[1]): total -= 10
    return max(0, min(100, round(total))), dict(parts, structure=st)

def _smart_case(t):
    t = re.sub(r"(?<![.])\.\.(?![.])", ".", t).strip(" ,;:-")
    t = t.rstrip(".")
    return t[:1].upper() + t[1:]

def extractive_candidates(clip_text, opening=""):
    """Verbatim 5-8 word windows from the clip's own sentences. Truthful by construction; pick the ones that start and end on real words."""
    cands, seen = [], set()
    sents = re.split(r"(?<=[.?!])\s+", clip_text)
    for s in sents:
        ws = s.split()
        for n in (8, 7, 6, 5):
            for i in range(0, max(1, len(ws) - n + 1)):
                win = ws[i:i + n]
                if len(win) < n: continue
                if _lc(win[0]) in WEAK_EDGE or _lc(win[-1]) in WEAK_EDGE: continue
                if i + n < len(ws) and not win[-1].endswith((",", ";", ":")): continue   # a window must end where the sentence or clause ends, never mid-thought
                if win[0].endswith(",") or re.fullmatch(r"[\d$.,%]+", _lc(win[-1]) or "x") or re.fullmatch(r"\$?\d[\d,.]*", win[-1].strip(".,?!")): continue   # never cut a number off its unit
                t = _smart_case(" ".join(win))
                if t.lower() in seen: continue
                seen.add(t.lower()); cands.append(t + ("?" if s.rstrip().endswith("?") and i + n == len(ws) else ""))
    return cands

def choose(clip_text, tail_text, model_titles, used=(), others=(), opening=""):
    """Best + runner-up title for one clip. model_titles = candidates written by the model (validated here)."""
    pool = []
    for t in model_titles or []:
        if isinstance(t, str): pool.append((_smart_case(t), "model"))
    for t in extractive_candidates(clip_text, opening): pool.append((t, "transcript"))
    scored, rejected = [], []
    for t, src in pool:
        sc, parts = score_title(t, clip_text, tail_text, used, others)
        if sc is None: rejected.append((t, parts)); continue
        scored.append((sc + (5 if src == "model" else 0), t, src, parts))
    scored.sort(key=lambda x: -x[0])
    dedup, seen = [], set()
    for s in scored:
        k = frozenset(content(s[1]))
        if k in seen: continue
        seen.add(k); dedup.append(s)
    return dedup, rejected

def assign(clips):
    """clips: list of dicts with clip_text, tail_text, model_titles, opening. Greedy in order; returns per-clip dict(title, score, runner_up, runner_score, structure, parts)."""
    used, others, out = [], [], []
    for c in clips:
        ranked, rej = choose(c["clip_text"], c["tail_text"], c.get("model_titles"), used, others, c.get("opening", ""))
        if ranked:
            best = ranked[0]
            run = next((r for r in ranked[1:] if structure(r[1]) != structure(best[1]) or len(ranked) < 3), ranked[1] if len(ranked) > 1 else None)
            out.append({"title": best[1], "title_score": min(100, best[0]), "structure": best[3]["structure"], "parts": best[3], "source": best[2],
                        "runner_up": run[1] if run else None, "runner_score": min(100, run[0]) if run else None})
            used.append(best[3]["structure"]); others.append(best[1])
        else:  # nothing passed the truth/quality gates: plain 5-8 words from the opening line, flagged
            ws = (c.get("opening") or c["clip_text"]).split()[:8]
            t = _smart_case(" ".join(ws))
            out.append({"title": t, "title_score": 0, "structure": structure(t), "parts": {}, "source": "fallback", "runner_up": None, "runner_score": None})
            others.append(t)
    for o in out:
        for k in ("title", "runner_up"):
            if o.get(k): o[k] = re.sub(r"([?!,;:])\1+", r"\1", re.sub(r"\?!|!\?", "?", o[k]))
    return out
