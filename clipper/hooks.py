"""Hook-first scoring helpers. Everything here works on the REAL transcript (words/lines); nothing is invented.
Sources for the rules: OpusClip's score = Hook + Flow + Value + Trend (help.opus.pro/docs/article/virality-score);
top clips open on a complete, arresting sentence, never mid-thought (marcandrews.com/opusclip-virality-score-what-it-measures);
specific-number claims, contrarian claims and story cold-opens dominate 1M+ view openings, with personal finance best served by a
specific number (fluxnote.io/blog/short-form-hook-library-500-viral-videos); the first 3 s is what Instagram/YouTube measure as skip rate
(blog.redhub.ai/first-3-seconds-of-a-video); weak hooks lose over half the audience by second 5 (reelstck.com/blog/anatomy-of-a-3-second-viral-hook)."""
import re

TERMINAL = re.compile(r"[.?!][\"')\]]*$")
# Filler we can safely trim off the front of a sentence (the rest of the sentence still stands on its own).
TRIM_FILLER = ["you see", "you know", "i mean", "sort of", "kind of", "um", "uh", "er", "erm", "hmm", "yeah", "yes", "yep", "so", "well", "okay", "ok", "right", "like", "oh", "ah", "look", "basically", "honestly", "now", "alright", "all right", "anyway", "anyways"]
# Openers that mean the sentence continues a previous thought: never start a clip here.
MID_THOUGHT = re.compile(r"^(and|but|or|nor|because|cause|then|also|plus|yet|though|although|which|whereas|while|so that|that's why|which is why|as well|anyway|however|otherwise|instead|including|especially|first off|even if|for instance|for example|for me|in other words|in fact|that is|meaning|i mean|you know)\b", re.I)
LEADIN = re.compile(r"^(here's (how|what|why|the|a|an|buffett|he|she|they|some)|here is|let me|let's|so let's|i want to|i'm going to|i am going to|what i('d| would) like|we're going to|today we|welcome|in this (episode|video|show)|talk(ed|ing) about|moving on|next up|speaking of|maybe|perhaps|as i (said|mentioned)|like i said|all (of )?(that|this|those|these)|that (money|stuff|thing|company|deal))\b", re.I)
ANAPHORA = re.compile(r"^(he|she|they|them|his|her|hers|their|those|these|that|that's|which|him)\b", re.I)
WEAK_PRONOUN = re.compile(r"^(it|it's|that|that's|this|these|those|they|them|he|she|his|her|their|its|there)\b", re.I)
VISUAL = re.compile(r"\b(as you can see|look at this|look at that|on the screen|this chart|that chart|this candle|right here|over here|over there|as i show|you can see)\b", re.I)

NUMBER = re.compile(r"(\$\s?\d|\b\d[\d,\.]*\s?(?:%|percent|k|m|bn|x|million|billion|trillion|thousand|grand|dollars|bucks)\b|\b(?:a|one|two|three|four|five|ten|twenty|fifty|hundred|thousand)\s+(?:million|billion|trillion|thousand|hundred)\b|\b(?:million|billion|trillion)s?\b|\b(?:19|20)\d\d\b|\b\d{2,}\b)", re.I)
CONTRARIAN = re.compile(r"\b(wrong|lie|lies|myth|nobody|no one|never|stop|mistake|scam|secret|truth|overrated|dead|fake|lying|trash|crash|collapse|broke|bankrupt|lost|losing|wiped|rug|ponzi|bubble|nobody tells|doesn't work|don't|isn't|aren't|worst|biggest|insane|crazy|shocking|hidden)\b", re.I)
YOU = re.compile(r"\b(you|your|you're|you've|you'll)\b", re.I)
STORY = re.compile(r"^(i was|i lost|i made|i bought|i sold|i turned|i had|we were|we lost|back in|years ago|when i|the day|one day|in \d{4}|in (?:19|20)\d\d)\b", re.I)
NAMES = re.compile(r"\b(Buffett|Berkshire|Munger|Musk|Tesla|Nvidia|Apple|Amazon|Google|Microsoft|Meta|JPMorgan|Goldman|BlackRock|Vanguard|Fed|Federal Reserve|Powell|Dalio|Saylor|Bitcoin|Ethereum|Solana|Coinbase|Binance|S&P|Nasdaq|Dow|Trump|Biden|Soros|Burry|Ackman|Cathie|Wood|Robinhood|GameStop|FTX|Bezos|Gates|Geico|Coca-Cola|Disney|Walmart|OpenAI)\b")
FINANCE = re.compile(r"\b(money|cash|dollar|dollars|price|prices|stock|stocks|share|shares|market|markets|invest|investor|investing|investment|portfolio|fund|funds|etf|index|bond|bonds|yield|rate|rates|inflation|recession|debt|loan|mortgage|tax|taxes|income|salary|wealth|rich|profit|profits|loss|losses|revenue|earnings|valuation|bubble|crash|rally|bull|bear|trade|trading|trader|trades|leverage|margin|crypto|bitcoin|btc|ethereum|eth|solana|token|coin|coins|memecoin|airdrop|defi|bank|banks|fed|dividend|buyback|float|insurance|capital|acquisition|acquired|billion|million|trillion|retire|retirement|savings|budget|broke|bankrupt|hedge|short|long)\b", re.I)
WORD = re.compile(r"[A-Za-z0-9$%'’\-]+")

def clean(w): return re.sub(r"[^a-z0-9'’\s-]", "", w.lower()).strip()

def toks(text): return WORD.findall(text)

def strip_filler(words):
    """Return (n_words_to_skip) so the clip opens on the first real word. Only trims filler when >=4 words remain in the sentence."""
    i, n = 0, len(words)
    while i < min(n, 4):
        two = " ".join(clean(w) for w in words[i:i + 2])
        one = clean(words[i])
        if two in TRIM_FILLER: i += 2; continue
        if one in TRIM_FILLER: i += 1; continue
        break
    return i

def sentence_words(words, i):
    """Index range [i, j] of the sentence that starts at word index i (ends at terminal punctuation or after 40 words)."""
    j = i
    while j < len(words) - 1 and not TERMINAL.search(words[j]["word"]) and j - i < 40: j += 1
    return j

def opener_info(words, lines, k):
    """Best way to open a clip on line k. Returns dict(i0, t0, text, mid_thought, filler_skipped, reasons) using real word timestamps."""
    ln = lines[k]
    i0, i1 = ln["i0"], ln["i1"]
    raw = [w["word"] for w in words[i0:i1 + 1]]
    skip = strip_filler(raw)
    if len(raw) - skip < 4: skip = 0
    i0n = i0 + skip
    first = words[i0n]["word"]
    prev_term = True
    if k > 0:
        prev = lines[k - 1]
        prev_term = bool(TERMINAL.search(prev["text"].strip()))
        if ln["start"] - prev["end"] > 1.2: prev_term = True  # a real pause: treat as a new thought
    text = " ".join(w["word"] for w in words[i0n:i1 + 1])
    lower_start = first[:1].islower() and clean(first) not in ("i", "i'm", "i've", "i'll", "i'd", "iphone", "ipad")
    mid = (not prev_term) or bool(MID_THOUGHT.match(text)) or (lower_start and skip == 0 and k > 0 and not prev_term)
    if MID_THOUGHT.match(text) or ANAPHORA.match(text) or LEADIN.match(text): mid = True
    j = sentence_words(words, i0n)
    if j - i0n + 1 < 5: mid = True   # a 1-4 word fragment is not a hook sentence
    return {"i0": i0n, "t0": words[i0n]["start"], "text": text, "mid_thought": mid, "skipped": skip, "line": k}

def window_text(words, i0, secs=3.0):
    t0 = words[i0]["start"]; out = []
    for w in words[i0:]:
        if w["start"] - t0 > secs: break
        out.append(w["word"])
    return " ".join(out)

def hook_strength(words, i0):
    """0-100 heuristic for the opening ~3 s / first sentence. Heaviest signals: money/number, contrarian claim, direct 'you', story open, famous name."""
    first3 = window_text(words, i0, 3.0)
    j = sentence_words(words, i0)
    sent = " ".join(w["word"] for w in words[i0:j + 1])
    n = len(sent.split())
    s, why = 30.0, []
    if NUMBER.search(first3): s += 22; why.append("number/money in first 3s")
    elif NUMBER.search(sent): s += 10; why.append("number in opening line")
    if CONTRARIAN.search(first3): s += 14; why.append("bold/contrarian claim")
    elif CONTRARIAN.search(sent): s += 6
    if YOU.search(first3) or re.match(r"^(stop|don't|never|listen|imagine|think about|if you)\b", sent, re.I): s += 12; why.append("speaks to 'you'")
    if STORY.match(sent): s += 10; why.append("story cold-open")
    if NAMES.search(first3): s += 10; why.append("famous name/company")
    elif NAMES.search(sent): s += 4
    if sent.rstrip().endswith("?"): s += 6; why.append("question")
    if FINANCE.search(first3): s += 4
    if n <= 18: s += 6
    elif n > 30: s -= 12
    if WEAK_PRONOUN.match(sent): s -= 15; why.append("starts on a pronoun with no context")
    if len(first3.split()) < 4: s -= 10
    return max(0.0, min(100.0, s)), sent, why

def finance_score(text):
    hits = len(FINANCE.findall(text)); nums = len(NUMBER.findall(text))
    return min(100.0, 25 + 9 * min(hits, 6) + 5 * min(nums, 3))

def standalone_score(text, opener):
    s = 85.0
    if WEAK_PRONOUN.match(opener): s -= 25
    s -= 18 * len(VISUAL.findall(text))
    return max(0.0, s)

def payoff_score(lines_text):
    last = lines_text[-1].strip()
    s = 55.0
    if TERMINAL.search(last): s += 15
    if last.endswith("?"): s -= 20
    if len(last.split()) >= 6: s += 10
    tail = " ".join(lines_text[-2:])
    if NUMBER.search(tail): s += 8
    if CONTRARIAN.search(tail) or re.search(r"\b(that's|which is|so|means|why|because|lesson|point)\b", tail, re.I): s += 7
    return max(0.0, min(100.0, s))

def headline_from(opening, clip_text, proposed=None):
    """5-8 word on-screen hook. Use the model's if it passes checks, else build from the real opening line."""
    def ok(h):
        w = h.split()
        if not (5 <= len(w) <= 8): return False
        ct = clip_text.lower().replace(",", "")
        return all(x.replace(",", "").strip(".") in ct for x in re.findall(r"\d[\d,\.]*", h))
    if proposed:
        p = re.sub(r"\s+", " ", str(proposed)).strip().strip("\"'")
        if len(p.split()) > 8: p = " ".join(p.split()[:8]).rstrip(",;:-")
        if ok(p): return p[:1].upper() + p[1:]
    opening = tidy(opening)
    w = [x for x in opening.split()]
    w = w[: 8]
    while len(w) < 5 and len(opening.split()) > len(w): w = opening.split()[: len(w) + 1]
    h = " ".join(w).rstrip(",;:-")
    return h if h.endswith(("?", "!")) else h.rstrip(".") + ("…" if len(opening.split()) > 8 else "")

def tidy(t):
    """Display clean-up only: collapse '..' left by punctuation merging and capitalise the first letter."""
    t = re.sub(r"(?<![.])\.\.(?![.])", ".", t.strip())
    t = re.sub(r"([?!])\1+", r"\1", t)
    return t[:1].upper() + t[1:]


# ---------------------------------------------------------------------------------------------------------------------------------------------
# @Yonann 100-point moment rubric (X clipping reset). Evidence: /workspace/research/yonann-study (154 original video posts, Jan-Dec 2026):
# the top posts open on a concrete, surprising first-person claim with named stakes (a number, a person, a cost), carry a revelation or confession,
# and end on the punchline; clips run median ~51 s with a 60-90 s sweet spot (median impressions 5.2k at 60-90 s vs 2.0-2.8k below 60 s);
# no host set-up question, no filler opening. Every signal below is computed on the REAL transcript; nothing is invented.
# Points: claim 25 + stakes 20 + revelation 15 + contrarian 10 + story/punchline 20 + clean open 6 + length fit 4 = 100.
# ---------------------------------------------------------------------------------------------------------------------------------------------
Y_MAX = {"claim": 25, "stakes": 20, "revelation": 15, "contrarian": 10, "story": 20, "open": 6, "length": 4}
Y_NAMES = {"claim": "concrete surprising claim", "stakes": "personal/financial stakes", "revelation": "unexpected revelation", "contrarian": "contrarian take",
           "story": "complete story + punchline", "open": "clean open", "length": "length fit"}
Y_RULES_GATE = 30           # the rule-based score alone must reach this too, so an over-generous model can never turn filler into a pick
Y_MIN_SCORE = 50            # below this the moment is filler: the bot skips it instead of sending it
Y_LLM_KEYS = ("claim", "stakes", "revelation", "contrarian", "story")   # the five content parts a model may score 1-10; open + length are always computed by code

# A host set-up question or welcome is never the first line of a clip.
HOST_SETUP = re.compile(r"^(tell (me|us)|talk (to )?(me|us)|walk (me|us)|take us|so tell|let's talk|welcome|thanks for|thank you|good to have|great to have|i want to ask|my guest|joining me|today (we|i)|on today's|what (sticks|stands) out|what do you|what does|what was it like|how did you|how do you|why did you)\b", re.I)

def is_host_setup(text):
    """A host set-up line: a welcome/lead-in, or a question that is not the speaker's own first-person or money hook ("How much do you think I lost?" is a hook; "What sticks out to you?" is not)."""
    t = (text or "").strip()
    m = re.match(r"(.+?[.?!])(\s|$)", t, re.S)
    t = m.group(1) if m else t   # first sentence only
    if HOST_SETUP.match(t): return True
    return t.endswith("?") and not (re.search(r"\b(i|i'm|i've|i'd|we|we're|my|me)\b", t, re.I) or MONEY_AMT.search(t))
GENERIC = re.compile(r"\b(generous|funny|articulate|amazing|wonderful|great guy|great man|legacy|incredible|inspiring|brilliant|awesome|fantastic|lovely|nice guy|so important|really important|a lot of people|important to remember)\b", re.I)
CLAIM_VERB = re.compile(r"\b(said|says|told|paid|spent|lost|made|earned|bought|sold|raised|borrowed|owed|quit|fired|sued|refused|turned down|walked away|almost|nearly|never|only|first|last|biggest|worst|best|realized|found out|discovered|admitted|confessed|hid|lied|stole|robbed|died|cost|wired|invested|saved|wasted|blew)\b", re.I)
STAKES_PERSONAL = re.compile(r"\b(wife|husband|girlfriend|boyfriend|kids?|children|son|daughter|mom|mother|dad|father|family|parents|brother|sister|friend|divorce|die|died|death|dying|cancer|sick|hospital|jail|prison|arrest(ed)?|fired|homeless|evict(ed|ion)|bankrupt(cy)?|broke|savings|debt|mortgage|rent|house|home|scared|afraid|fear|terrified|embarrass(ed|ing)?|ashamed|regret|risk|gamble[d]?|everything|all[- ]in|last (dollar|penny|\$\d+)|nothing left|cried|crying|tears)\b", re.I)
MONEY_AMT = re.compile(r"(\$\s?\d[\d,\.]*\s?(?:k|m|bn|b|million|billion|trillion|thousand|grand)?|\b\d[\d,\.]*\s?(?:k|m|bn|million|billion|trillion|thousand|grand|dollars|bucks|percent|%)\b|\b(?:a|one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|hundred)\s+(?:hundred|thousand|million|billion|trillion|grand)\b|\b(?:million|billion|trillion)s?\b)", re.I)
MONEY_WORDS = re.compile(r"\b(money|cash|dollars?|paid|pay|salary|income|rich|wealth|worth|profit|loss(es)?|lost|debt|loan|invest(ed|ment|ing)?|stock|shares?|bitcoin|crypto|market|bank|company|business|deal|contract|fund(ed|ing)?|price|cost|bonus|fee|tax(es)?|rent|net worth|valuation|revenue|raise[d]?)\b", re.I)
REVELATION = re.compile(r"(\bi never told\b|\bnobody knew\b|\bno one knew\b|\bi('ll| will) be honest\b|\bto be honest\b|\bthe truth is\b|\bi (didn't|did not|had no|have no) (know|idea|clue)\b|\bi had no idea\b|\bturns? out\b|\bturned out\b|\bit turned out\b|\bi was (afraid|scared|terrified|embarrassed|ashamed)\b|\bi('m| am) (afraid|scared|terrified)\b|\bi admit\b|\bi confess\b|\bi lied\b|\bi hid\b|\bi found out\b|\bi realized\b|\bi couldn't believe\b|\bi was (shocked|stunned|blown away)\b|\bwhat (they|he|she|people) didn't (know|realize)\b|\bhere's the (thing|crazy part|wild part)\b|\bthe (crazy|wild|funny|weird) (thing|part)\b|\bout of nowhere\b|\bsuddenly\b|\band then\b|\bi (still )?can't believe\b|\bi (was|got) (wrong|lucky)\b|\bi almost\b)", re.I)
CONTRA = re.compile(r"\b(wrong|myth|overrated|underrated|nobody|no one|everyone (thinks|says|knows)|most people|(a )?lie|lies|scam|stupid|dumb|waste|fake|worthless|disagree|opposite|not what you think|backwards|the problem (is|with)|stop (doing|buying|saving|investing)|never (buy|invest|borrow|trust|save|sell|quit)|don't (buy|invest|borrow|trust|save|sell|quit|work)|instead of|rather than|isn't|aren't|doesn't|won't work|bubble|ponzi|rug|trash)\b", re.I)
PUNCH = re.compile(r"\b(that's (it|why|how|the|what)|that is (it|why|how|the|what)|which is why|and that's|so that's|turns? out|the (point|lesson|moral|answer) is|in the end|at the end of the day|best (decision|thing|move)|worst (decision|thing|mistake|move)|never (again|went back)|still (have|do|own|use)|to this day|ever since|and (he|she|they|i) (said|told|looked|just)|that was (it|the|my)|just like that|for free|nothing)\b", re.I)
PROGRESS = re.compile(r"\b(then|so|but|until|when|after|before|next|finally|eventually|later|suddenly|because|and then|ended up|ended)\b", re.I)

def _sentences(words, i0, i1):
    """[(text, first word idx, last word idx)] of the words i0..i1, split on terminal punctuation."""
    out, cur, s = [], [], i0
    for k in range(i0, i1 + 1):
        cur.append(words[k]["word"])
        if TERMINAL.search(words[k]["word"].strip()) or k == i1:
            out.append((" ".join(cur), s, k)); cur = []; s = k + 1
    return out

def _hit(rx, text, cap):
    return min(cap, len(set(m.group(0).lower() for m in rx.finditer(text))))

def y_signals(words, i0, i1, t0=None, t1=None, mid=False):
    """Rule-based scoring of the moment words[i0..i1] against the @Yonann rubric. Returns {"parts": {name: points}, "total": 0-100, "why": [...], "flags": [...]}."""
    t0 = words[i0]["start"] if t0 is None else t0; t1 = words[i1]["end"] if t1 is None else t1
    sents = _sentences(words, i0, i1)
    text = " ".join(s[0] for s in sents); opening = sents[0][0] if sents else ""
    first5 = window_text(words, i0, 5.0); first_sent_secs = (words[sents[0][2]]["end"] - words[i0]["start"]) if sents else 0.0
    tail = " ".join(s[0] for s in sents[-2:]); last = sents[-1][0].strip() if sents else ""
    why, flags = [], []
    host = is_host_setup(opening)
    if host: flags.append("opens on a host set-up question")
    # 1. concrete surprising claim, judged on the first ~5 s (25)
    c = 4.0
    nums = MONEY_AMT.search(first5) or re.search(r"\b\d+\b", first5)
    if nums: c += 8; why.append("number in the first 5 s")
    if NAMES.search(first5) or re.search(r"(?<!^)(?<![.?!] )\b[A-Z][a-z]{2,}\b", " ".join(first5.split()[1:])): c += 4; why.append("named person/company up front")
    if CLAIM_VERB.search(first5): c += 5
    if STORY.match(opening.strip()) or re.match(r"^(i|we)\b", opening.strip(), re.I): c += 3; why.append("first-person story open")
    if CONTRA.search(first5): c += 3
    if STAKES_PERSONAL.search(first5): c += 4; why.append("personal stakes in the first 5 s")
    if MONEY_WORDS.search(first5): c += 3
    if host: c -= 16
    if WEAK_PRONOUN.match(opening.strip()) or mid: c -= 8; flags.append("starts mid-thought / on a pronoun")
    if GENERIC.search(first5) and not nums: c -= 8; flags.append("generic praise in the opening")
    if len(opening.split()) < 6: c -= 5
    claim = max(0.0, min(25.0, c))
    # 2. personal / financial stakes (20): money amounts 4 each (max 12) + personal-stakes words 2 each (max 8) + money words
    amts = len(set(m.group(0).lower().strip() for m in MONEY_AMT.finditer(text)))
    stakes = min(12, 4 * min(amts, 3)) + min(8, 2 * _hit(STAKES_PERSONAL, text, 4)) + min(4, _hit(MONEY_WORDS, text, 4))
    stakes = float(min(20, stakes))
    if stakes >= 12: why.append("real money/personal stakes")
    # 3. unexpected revelation / confession (15)
    rev = float(min(15, 5 * _hit(REVELATION, text, 3)))
    if rev >= 5: why.append("revelation or confession")
    # 4. strong contrarian take (10)
    con = float(min(10, 4 * _hit(CONTRA, text, 3)))
    if con >= 4: why.append("contrarian take")
    # 5. complete story with a clear punchline (20)
    st = 0.0
    if TERMINAL.search(last) and not last.endswith("?"): st += 5
    if len(last.split()) >= 6: st += 3
    if PUNCH.search(tail) or NUMBER.search(tail): st += 4; why.append("lands on a punchline/payoff")
    st += min(5, 2 * _hit(PROGRESS, text, 3))   # narrative progression (then / but / until / after ...)
    st += 3 if len(sents) >= 4 else (1 if len(sents) >= 3 else 0)
    if last.endswith("?"): st -= 6; flags.append("ends on a question")
    story = max(0.0, min(20.0, st))
    # 6. clean open (6): not a host question/filler, the claim starts at once, the first sentence is short enough to land in ~5 s
    op = 0.0
    if not host and not mid: op += 3
    if first_sent_secs <= 5.5 or (nums and not host): op += 3
    # 7. length fit (4): 45-90 s is the verified sweet spot
    d = t1 - t0
    ln = 4.0 if 45 <= d <= 92 else 2.0 if 30 <= d < 45 or 92 < d <= 112 else 0.0
    parts = {"claim": claim, "stakes": stakes, "revelation": rev, "contrarian": con, "story": story, "open": op, "length": ln}
    return {"parts": {k: int(round(v)) for k, v in parts.items()}, "raw": parts, "total": int(round(sum(parts.values()))), "why": why, "flags": flags, "host_setup": host, "opening": opening.strip()}

def y_blend(sig, llm=None):
    """Combine the rule-based parts with a model's 1-10 scores (claim/stakes/revelation/contrarian/story), 50/50, then add the always-coded open + length parts.
    Returns (parts, total) with integers; a model can lift a part only by agreeing with the rules half-way, and a host set-up opening stays penalised."""
    parts = dict(sig["raw"])
    for k in Y_LLM_KEYS:
        try: v = float((llm or {}).get(k)); v = max(0.0, min(10.0, v)) / 10.0 * Y_MAX[k]
        except Exception: continue
        parts[k] = min(0.5 * parts[k] + 0.5 * v, parts[k] + 0.4 * Y_MAX[k])   # the model can lift a part by at most 40% of its maximum
    if sig.get("host_setup"): parts["claim"] = min(parts["claim"], 9.0)
    return {k: int(round(v)) for k, v in parts.items()}, int(round(sum(parts.values())))

def y_verdict(total):
    return "strong" if total >= 70 else "good" if total >= 60 else "ok" if total >= Y_MIN_SCORE else "filler: skip"
