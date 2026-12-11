import re

def _lead(title, hook):
    t = (title or "").strip()
    return f"{t}\n\n{hook.strip()}" if t and t.lower() not in hook.lower() else hook.strip()

def x_caption(hook, speaker, quotes, title=None):
    """X caption: the best hook line first, then the one-sentence news line, then verbatim quotes with speaker labels (quotes are copied from the transcript)."""
    body = "\n\n".join(f'{speaker}: "{q.strip()}"' for q in quotes)
    return f"{_lead(title, hook)}\n\n{body}"

_TAGS = [(r"\b(bitcoin|btc|crypto|ethereum|solana|memecoin|token|coin|coins|defi)\b", "#crypto"), (r"\b(stock|stocks|shares|nasdaq|s&p|earnings|dividend)\b", "#stocks"),
         (r"\b(invest|investor|investing|portfolio|etf|fund)\w*", "#investing"), (r"\b(trade|trading|trader|leverage|margin)\b", "#trading"),
         (r"\b(inflation|fed|rates|recession|economy|bank|banks|debt)\b", "#economy"), (r"\b(business|founder|company|revenue|profit|acquisition|acquired)\w*", "#business")]

def hashtags(text, speaker=""):
    tags = [t for rx, t in _TAGS if re.search(rx, text, re.I)][:3]
    tags += ["#finance", "#podcast"]
    sp = re.sub(r"[^A-Za-z0-9]", "", speaker or "")
    if sp and sp.lower() != "speaker": tags.append("#" + sp.lower())
    out = []
    for t in tags:
        if t not in out: out.append(t)
    return " ".join(out[:6])

def post_text(hook, speaker, clip_text, title=None):
    """Post format for TikTok/Shorts/Reels: best hook line, a one-line news-style summary (naming the speaker), then hashtags."""
    return f"{_lead(title, hook)}\n\n{hashtags(clip_text, speaker)}"

CLICHE = re.compile(r"\b(secret|secrets|shocking|insane|game[- ]?changer|mind[- ]?blowing|unlock|you won't believe|here's why|nobody tells you|the truth about|thread|retweet|follow for|watch till|wait for it)\b|[!?]|#|🧵", re.I)

def x_story_caption(hook, speaker, quotes):
    """X storytelling caption for the raw 16:9 file: a 1-2 sentence human story hook naming the speaker and the stakes, then 2-4 exact quotes with speaker labels
    (the quotes are transcript lines copied verbatim). A hook with a cliche, a question or a hashtag is replaced by a plain line so nothing generic or bait-like goes out."""
    sp = (speaker or "").strip() or "Speaker"
    h = (hook or "").strip()
    if not h or CLICHE.search(h) or len(h) > 320: h = f"{sp}, in their own words:"
    qs = [q.strip() for q in quotes if q and q.strip()][:4]
    body = "\n\n".join(f'{sp}: "{q}"' for q in qs)
    return f"{h}\n\n{body}" if body else h


# ---------------------------------------------------------------------------------------------------------------------------------------------
# @Yonann X caption (research: /workspace/research/yonann-study, 154 original video posts). Verified structure of his clip posts:
#   line 1  "<Speaker> says <concrete surprising claim>"   (no trailing period, no hashtags, no emoji, no CTA)
#   blank line, then 3-4 exact quotes, each in double quotes as its own short paragraph (~500-650 characters in total)
#   credit in a separate self-reply:  "ft. @speaker @show"  (or "ft. Name | @show" when a handle is unknown)
# Every quote is a contiguous run of words from the clip's own transcript and is re-verified against it; the bot never writes inside quotation marks.
# ---------------------------------------------------------------------------------------------------------------------------------------------
from . import hooks as _H

Q_TARGET = (500, 650)        # total characters of the quote body
Q_MAX_UNIT_WORDS = 55        # a quote block longer than this is not a "short paragraph"
HOOK_LEN = (60, 125)         # target 80-110 characters; the model is asked for that, the check allows a little slack
_SPEAKER_DEFAULT = "[Speaker]"
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\uFE0F]")
_CTA = re.compile(r"\b(follow|subscribe|retweet|repost|like (and|&)|link in|check out|must watch|watch (this|till|until)|thread|part \d)\b", re.I)

def parse_speaker(raw):
    """'Simu Liu @SimuLiu' -> ('Simu Liu', '@SimuLiu'); '@SimuLiu' -> ('SimuLiu', '@SimuLiu'); 'Host & Guest' -> ('Guest', ''): the guest is the one making the claim;
    ''/'Speaker' -> ('', '') (placeholders are used). Returns (name, handle)."""
    raw = (raw or "").strip()
    if not raw or raw.lower() == "speaker": return "", ""
    parts = [p.strip() for p in re.split(r"\s*(?:&|\+|/)\s*", raw) if p.strip()]
    raw = parts[-1] if parts else raw
    m = re.search(r"@\w+", raw)
    handle = m.group(0) if m else ""
    name = re.sub(r"\s+", " ", re.sub(r"@\w+", "", raw)).strip(" ,|-")
    return (name or handle.lstrip("@")), handle

def parse_show(raw):
    """'Jimmy Kimmel Live' -> ('Jimmy Kimmel Live', ''); '@JimmyKimmelLive' -> ('', '@JimmyKimmelLive'); 'Kimmel @JimmyKimmelLive' -> both."""
    raw = (raw or "").strip().strip("\"'")
    if not raw: return "", ""
    m = re.search(r"@\w+", raw)
    handle = m.group(0) if m else ""
    return re.sub(r"\s+", " ", re.sub(r"@\w+", "", raw)).strip(" ,|-"), handle

def credit_reply(speaker="", show=""):
    """The self-reply that credits the source, ready to paste: 'ft. @speaker @show' (handles) or 'ft. Name | @show' when one side is a plain name.
    Missing pieces become the literal placeholders @speaker / @show."""
    sn, sh = parse_speaker(speaker); wn, wh = parse_show(show)
    s = sh or sn or "@speaker"; w = wh or wn or "@show"
    return f"ft. {s} {w}" if s.startswith("@") and w.startswith("@") else f"ft. {s} | {w}"

def norm(s):
    """Comparison form for quote verification: lowercase, curly quotes folded, punctuation dropped, spaces collapsed. Words and their order must match exactly."""
    s = (s or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[^a-z0-9' ]+", " ", s.replace("-", " ").replace("—", " "))
    return re.sub(r"\s+", " ", s).strip()

def verify_quote(quote, transcript):
    """True only if every word of the quote appears, in order and uninterrupted, in the clip transcript."""
    q = norm(quote)
    return bool(q) and f" {q} " in f" {norm(transcript)} "

def verify_quotes(quotes, transcript):
    """(verified, rejected) lists; a quote that is not an exact run of the transcript is rejected."""
    ok = [q for q in quotes if verify_quote(q, transcript)]
    return ok, [q for q in quotes if q not in ok]

def _tidy_quote(text):
    t = re.sub(r"\s+([,.;:!?%])", r"\1", text.strip())
    t = re.sub(r"\.{2}(?!\.)", ".", t)
    t = t.strip(" \"“”")
    t = re.sub(r"[.]+$", "", t).rstrip(",;:- ")      # no closing full stop inside the quote (his style); ? and ! stay
    return t[:1].upper() + t[1:] if t else t

def _unit_score(t):
    return (3 * bool(_H.MONEY_AMT.search(t)) + 2 * bool(_H.STAKES_PERSONAL.search(t)) + 2 * bool(_H.REVELATION.search(t)) + 2 * bool(_H.CONTRA.search(t))
            + bool(_H.CLAIM_VERB.search(t)) + bool(re.match(r"(i|we)\b", t.strip(), re.I)) + (1 if 8 <= len(t.split()) <= 32 else 0) - 3 * bool(_H.GENERIC.search(t)))

def quote_units(words, i0, i1):
    """Quote candidates: whole sentences of the clip, a too-short sentence (< 8 words) merged with the one after it. [(text, first idx, last idx)]"""
    sents = _H._sentences(words, i0, i1); units, k = [], 0
    while k < len(sents):
        t, a, b = sents[k]
        while len(t.split()) < 8 and k + 1 < len(sents) and len((t + " " + sents[k + 1][0]).split()) <= Q_MAX_UNIT_WORDS:
            k += 1; t = t + " " + sents[k][0]; b = sents[k][2]
        units.append((t, a, b)); k += 1
    return units

def pick_quotes(words, i0, i1, lo=Q_TARGET[0], hi=Q_TARGET[1]):
    """3 (or 4) verbatim quote blocks from the clip, in clip order: the opening claim, the punchline at the end, and the strongest line in between; blocks grow by whole neighbouring
    sentences (still one contiguous run of the transcript) until the body is ~500-650 characters. Nothing is rewritten."""
    units = [u for u in quote_units(words, i0, i1) if len(u[0].split()) <= Q_MAX_UNIT_WORDS]
    if not units: return []
    n = len(units); txt = lambda b: " ".join(units[k][0] for k in range(b[0], b[1] + 1))
    def total(bl): return sum(len(_tidy_quote(txt(b))) + 2 for b in bl) + 2 * (len(bl) - 1)
    ids = {0, n - 1}
    rest = sorted((i for i in range(n) if i not in ids), key=lambda i: (-_unit_score(units[i][0]), i))
    for i in rest:
        if len(ids) >= 3: break
        ids.add(i)
    blocks = [[i, i] for i in sorted(ids)]
    def taken(k): return {x for j, b in enumerate(blocks) if j != k for x in range(b[0], b[1] + 1)}
    def grow():
        best = None
        for k, b in enumerate(blocks):
            for side, idx in (("end", b[1] + 1), ("start", b[0] - 1)):
                if not (0 <= idx < n) or idx in taken(k) or (k == 0 and side == "start") or (k == len(blocks) - 1 and len(blocks) > 1 and side == "end" and False): continue
                nb = [b[0], idx] if side == "end" else [idx, b[1]]
                if len(_tidy_quote(txt(nb))) > 340: continue
                sc = _unit_score(units[idx][0]) - 0.5 * (b[1] - b[0])
                if best is None or sc > best[0]: best = (sc, k, nb)
        return best
    while total(blocks) < lo:
        g = grow()
        if not g: break
        if total(blocks[:g[1]] + [g[2]] + blocks[g[1] + 1:]) > hi + 40: break
        blocks[g[1]] = g[2]
    if total(blocks) < lo and len(blocks) < 4 and n > len(taken(-1)):   # still short: a fourth block, then grow again
        left = [i for i in range(n) if i not in taken(-1)]
        if left:
            i = max(left, key=lambda i: _unit_score(units[i][0])); blocks = sorted(blocks + [[i, i]])
            while total(blocks) < lo:
                g = grow()
                if not g or total(blocks[:g[1]] + [g[2]] + blocks[g[1] + 1:]) > hi + 40: break
                blocks[g[1]] = g[2]
    return [_tidy_quote(txt(b)) for b in blocks]

_NUMW = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()

def _num_in(x, ct):
    """A number written in the hook must appear in the clip as digits or (for 0-20) as the spoken word."""
    x = x.replace(",", "").strip(".")
    if x and re.search(rf"(?<![\d.]){re.escape(x)}(?![\d])", ct): return True
    return x.isdigit() and int(x) <= 20 and re.search(rf"\b{_NUMW[int(x)]}\b", ct) is not None

def hook_ok(hook, name, clip_text):
    """Check a '<Speaker> says <claim>' line: starts with the speaker, 60-125 chars, no trailing period, no emoji/hashtag/CTA/cliche/question, numbers must come from the clip."""
    h = (hook or "").strip().rstrip(".")
    if not (HOOK_LEN[0] <= len(h) <= HOOK_LEN[1]) or not re.match(rf"{re.escape(name or _SPEAKER_DEFAULT)}\s+(says|said)\b", h, re.I): return False
    if CLICHE.search(h) or _EMOJI.search(h) or _CTA.search(h) or "\n" in h: return False
    ct = clip_text.lower().replace(",", "")
    return all(_num_in(x, ct) for x in re.findall(r"\d[\d,\.]*", h))

def fallback_hook(name, words, i0, i1):
    """No usable model line: '<Speaker> says “<their own opening words>”', cut at a clause or word boundary to ~100 characters. Always verbatim, never invented."""
    name = name or _SPEAKER_DEFAULT
    sent = _H._sentences(words, i0, i1)[0][0]
    skip = _H.strip_filler(sent.split()); toks = sent.split()[skip:] if len(sent.split()) - skip >= 4 else sent.split()
    text = _tidy_quote(" ".join(toks)); budget = 106 - len(name) - len(" says “”")
    if len(text) > budget:
        cut = text[:budget]; m = max(cut.rfind(", "), cut.rfind("; "), cut.rfind(" — "))
        text = (cut[:m] if m > budget * 0.55 else cut[:cut.rfind(" ")]).rstrip(",;:- ")
    return f"{name} says “{text}”"

def yonann_caption(speaker, show, hook, words, i0, i1):
    """-> dict(caption, credit, hook, quotes, hook_source, warnings). Line 1 hook (model line if it passes hook_ok, else verbatim fallback), blank line, 3-4 verified quotes,
    each its own paragraph in curly double quotes. The credit line is a separate self-reply."""
    name, _ = parse_speaker(speaker); clip_text = " ".join(w["word"] for w in words[i0:i1 + 1]); warnings = []
    ref = name or _SPEAKER_DEFAULT
    h = (hook or "").strip().rstrip(".")
    if hook_ok(h, ref, clip_text): src = "model"
    else: h, src = fallback_hook(name, words, i0, i1), "fallback"
    quotes, rejected = verify_quotes(pick_quotes(words, i0, i1), clip_text)
    if rejected: warnings.append(f"{len(rejected)} quote(s) failed the transcript check and were dropped")
    if len(quotes) < 3: warnings.append(f"only {len(quotes)} quotable line(s) in this clip (target 3-4)")
    if not name: warnings.append("no speaker=Name given: replace [Speaker] in the hook before posting")
    if src == "fallback": warnings.append("hook is built from the speaker's own opening words (the model line failed a check): rewrite it as '<Speaker> says <claim>' if you can")
    body = "\n\n".join(f"“{q}”" for q in quotes)
    return {"caption": f"{h}\n\n{body}" if body else h, "credit": credit_reply(speaker, show), "hook": h, "quotes": quotes, "hook_source": src, "warnings": warnings, "chars": len(body)}
