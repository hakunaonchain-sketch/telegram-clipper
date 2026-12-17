"""@katsuxbt X strategy (Dec 17 2026), layered on top of the elite clipping brief without changing it.
Measured on @katsuxbt (Dec 5-17): every clip is one raw landscape 16:9 video (median 40 s, no captions, banners or overlays) of a recognisable person
telling a money / deal / conflict story, with a long quote-led caption (a ~158-char news hook: famous name + says + surprising money figure or conflict,
then exact quotes) and the credit in the first self-reply (via @show / ft. @guest).
This module adds, per clip: a story-first ranking score, a RAW unedited 16:9 X clip (source window as spoken, no subtitles/zoom/pause cuts),
and the quote-led X caption + separate credit self-reply. Every quote is checked word for word against the clip transcript."""
import json, os, re, subprocess
from pathlib import Path
from . import render as R, captions as C, hooks as H

W, H_ = 1920, 1080
X_LUFS = -14.0
EXPORT_MAX_S = 59.0   # under-1-minute rule (Dec 17 2026): the raw X clip must measure strictly under 59 s, so always < 60 s

# ---------------------------------------------------------------- story-first scoring (computed on the real transcript)
MONEY = re.compile(r"(\$\s?\d|\b\d[\d,.]*\s?(k|m|b|grand|thousand|million|billion|trillion|dollars|bucks|percent|%)\b|\b(one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|hundred|half a|a few|several)\s+(hundred\s+)?(thousand|million|billion)\b|\b\d+(\.\d+)?\s?(k|m)\b)", re.I)
DEAL = re.compile(r"\b(deal|deals|contract|offer|offered|negotiat\w*|equity|shares?|stake|company|business|brand|invest\w*|bought|sold|sale|acquire\w*|acquisition|revenue|profit|salary|paid|pay|paycheck|royalt\w*|sponsor\w*|loan|debt|bankrupt\w*|ipo|valuation|founded|startup)\b", re.I)
CONFLICT = re.compile(r"\b(refus\w*|turned (me |it |him |her |them )?down|said no|rejected|fired|sued|lawsuit|beef|fight|fought|argu\w*|disagree\w*|against|betrayed|screw\w*|robbed|stole|cheat\w*|walked away|quit|left|kicked out|cut off|banned|hate[d]?|disrespect\w*|insult\w*)\b", re.I)
REGRET = re.compile(r"\b(regret\w*|mistake\w*|should(?:'ve| have)|wish i|i was wrong|my fault|if i could go back|looking back)\b", re.I)
CONFESS = re.compile(r"\b(honestly|to be honest|truth is|i admit|admit\w*|confess\w*|i never told|never told anyone|i've never|i had no idea|i almost|i cried|i was scared|i was broke|embarrass\w*|ashamed|candid)\b", re.I)
STORY = re.compile(r"\b(then|and then|so i|so we|i remember|one day|at the time|when i|after that|that's when|turned out|ended up|finally)\b", re.I)
TIPS = re.compile(r"\b(tip|tips|advice|you should|you need to|you have to|step one|first step|number one|rule number|habit|habits|how to|the key is|here's how|here is how)\b", re.I)
PROPER = re.compile(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?\b")
_NOT_NAME = {"The", "And", "But", "So", "I", "We", "You", "They", "He", "She", "It", "That", "This", "When", "Then", "There", "What", "Because", "If", "Now", "Well", "Yeah", "Okay", "Like", "My", "Our", "No", "Yes", "Just", "People"}

def story_signals(text, meta_text=""):
    """-> (score 0-100, notes). Money figures, deals, conflict, regret, confession, narrative arc and named people raise it; generic tips lower it."""
    t = text or ""; notes = []; s = 0
    money = len(MONEY.findall(t))
    if money: s += min(30, 14 + 6 * money); notes.append(f"{money} money figure(s)")
    for rx, pts, name in ((DEAL, 12, "business/deal"), (CONFLICT, 12, "conflict"), (REGRET, 10, "regret"), (CONFESS, 10, "candid admission"), (STORY, 8, "story arc")):
        n = len(rx.findall(t))
        if n: s += min(pts + 3, pts + n); notes.append(name)
    names = {m.group(0) for m in PROPER.finditer(t) if m.group(0).split()[0] not in _NOT_NAME}
    names_meta = {n for n in names if meta_text and n.lower() in meta_text.lower()}
    if names_meta: s += 10; notes.append("names from the episode title/description: " + ", ".join(sorted(names_meta)[:3]))
    elif len(names) >= 2: s += 5; notes.append("named people/companies")
    if re.search(r"\b(i|i'm|i've|i'd|my|me|we|our)\b", t, re.I): s += 5
    tips = len(TIPS.findall(t))
    if tips and not money: s -= min(20, 8 * tips); notes.append("generic tips/advice")
    return max(0, min(100, s)), notes

def length_pref(d):
    """@katsuxbt clips are tight (median 40 s): full preference 25-58 s, partial 20-25. Under-1-minute rule (Dec 17 2026): every clip is kept
    under 59 s, so anything longer scores low (it gets ended earlier on a complete sentence, or skipped, in elite.clamp_under_minute)."""
    if 25 <= d <= 58: return 1.0
    if 20 <= d < 25: return 0.6
    return 0.3

def rank_key(f, sents, meta_text=""):
    text = " ".join(s["text"] for s in sents[f["a"]:f["b"] + 1] if s["id"] not in f.get("drop", []))
    sc, notes = story_signals(text, meta_text)
    d = sents[f["b"]]["end"] - sents[f["a"]]["start"]
    f["story_score"], f["story_notes"] = sc, notes
    return -(0.55 * sc / 100 + 0.25 * length_pref(d) + 0.20 * f.get("avg", 0) / 10)

# ---------------------------------------------------------------- metadata: title/description/handles (never fabricated)
def load_meta(source):
    """yt-dlp --write-info-json sidecar next to the downloaded source, if present."""
    p = Path(source); cands = [p.with_suffix(".info.json"), p.parent / "source.info.json"]
    for c in cands:
        if c.exists():
            try:
                j = json.loads(c.read_text())
                return {"title": j.get("title") or "", "description": j.get("description") or "", "channel": j.get("channel") or j.get("uploader") or "",
                        "uploader_id": j.get("uploader_id") or "", "channel_url": j.get("channel_url") or j.get("uploader_url") or ""}
            except Exception: return {}
    return {}

_HANDLE = re.compile(r"(?<![\w/])@([A-Za-z0-9_]{2,15})\b")

def _yt_handle(url):
    m = re.search(r"youtube\.com/@([A-Za-z0-9_.\-]{2,30})", url or "")
    return "@" + m.group(1) if m else ""

def show_handle(meta):
    h = _yt_handle(meta.get("channel_url", ""))
    if h: return h
    uid = (meta.get("uploader_id") or "").strip()
    return uid if uid.startswith("@") else ""

def guest_handle(meta, speaker):
    """A handle in the description that sits on a line naming the speaker (e.g. 'Guest: Jane Doe (@janedoe)'). '' if not clearly tied to the speaker."""
    if not speaker: return ""
    last = speaker.split()[-1].lower(); first = speaker.split()[0].lower()
    for line in (meta.get("description") or "").splitlines():
        ll = line.lower()
        if last in ll or (len(first) > 3 and first in ll):
            hs = ["@" + h for h in _HANDLE.findall(line)]
            hs = [h for h in hs if h.lower() != show_handle(meta).lower()]
            if len(hs) == 1: return hs[0]
    return ""

# ---------------------------------------------------------------- raw 16:9 X clip
def render_raw_x(source, plan, words, work, out_path, crop=None):
    """RAW X clip: the clip's source window exactly as spoken (no pause/filler cuts), scaled/fitted to 1920x1080, no subtitles, no zoom, no overlays.
    Audio: loudness to -14 LUFS only (no voice filters). -> (path, duration)"""
    t0, t1 = plan["t0"], plan["t1"]
    if t1 - t0 >= EXPORT_MAX_S: raise RuntimeError(f"under-1-minute rule: raw X window is {t1 - t0:.1f}s (limit {EXPORT_MAX_S:.0f}s)")
    try: sw, sh, _ = R.probe(source)
    except Exception: sw, sh = 1920, 1080
    vf = []
    if crop: vf.append(f"crop={crop}")
    if not crop and abs(sw / max(1, sh) - 16 / 9) < 0.01: vf.append(f"scale={W}:{H_}:flags=bicubic")
    else: vf.append(f"scale={W}:{H_}:force_original_aspect_ratio=decrease:flags=bicubic,pad={W}:{H_}:(ow-iw)/2:(oh-ih)/2:black")
    vf.append("setsar=1")
    out_path = Path(out_path)
    for crf in (20, 25, 29):
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", str(source),
                        "-vf", ",".join(vf), "-af", f"loudnorm=I={X_LUFS:g}:TP=-1.5:LRA=11"] + R.X264 +
                       ["-crf", str(crf), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out_path)], check=True)
        if out_path.stat().st_size <= 48 * 1024 * 1024: break
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out_path)], text=True).strip())
    return out_path, d

def raw_window_words(words, plan):
    t0, t1 = plan["t0"], plan["t1"]
    return [w for w in words if t0 - 0.04 <= (w["start"] + w["end"]) / 2 <= t1 + 0.04]

# ---------------------------------------------------------------- X caption + credit self-reply
HOOK_LO, HOOK_HI = 110, 200          # target ~130-180

def _name_ok(name, clip_text, meta):
    if not name or name.startswith("["): return False
    hay = (clip_text + " " + meta.get("title", "") + " " + meta.get("description", "") + " " + meta.get("channel", "")).lower()
    parts = [p for p in re.findall(r"[A-Za-z'’\-]+", name) if len(p) > 1]
    return bool(parts) and all(p.lower() in hay for p in parts)

def _hook_ok(hook, speaker, clip_text):
    h = (hook or "").strip()
    if not h or "\n" in h or len(h) > HOOK_HI + 40 or C._EMOJI.search(h) or "#" in h or C._CTA.search(h): return False
    if not re.search(r"\b(says|said|reveals|revealed|admits|admitted|explains|recalls|tells)\b", h, re.I): return False
    if speaker and not h.lower().startswith(speaker.lower().split()[0]): return False
    ct = clip_text.lower().replace(",", "")
    return all(C._num_in(x, ct) for x in re.findall(r"\d[\d,\.]*", h))

def _fallback_hook(speaker, sents_text):
    """'<Speaker> says “<their own words>”' built only from the clip; extended with following sentences (verbatim) toward ~130 chars."""
    name = speaker or "[Speaker]"
    body = ""
    for s in sents_text:
        body = (body + " " + s).strip()
        if len(name) + len(body) + 9 >= 130: break
    budget = 195 - len(name) - 9
    if len(body) > budget:
        cut = body[:budget]; m = max(cut.rfind(". "), cut.rfind(", "))
        body = (cut[:m] if m > budget * 0.5 else cut[:cut.rfind(" ")]).rstrip(",;:- ")
    body = tidy(body).strip().rstrip(".")
    return f"{name} says “{body}”"

def _sentences_of(words):
    try: return [s[0] for s in H._sentences(words, 0, len(words) - 1)]
    except Exception:
        return [x for x in re.split(r"(?<=[.?!])\s+", " ".join(w["word"] for w in words)) if x]

def tidy(t):
    """Spacing/punctuation tidy only (Whisper artefacts like 'day one..' or 'route??'); no word is changed, added or removed."""
    t = re.sub(r"\s+([,.;:!?%])", r"\1", (t or "").strip())
    t = re.sub(r"\.{2,}(?!\.)", ".", t)
    t = re.sub(r"([?!])\1+", r"\1", t)
    t = re.sub(r"([,;:])\1+", r"\1", t)
    return t.strip()

def _label_for(quote, speaker):
    return speaker or "Speaker"

def pick_labeled_quotes(words, lo=3, hi=6):
    """3-6 verbatim quotes in clip order: whole sentences (short ones merged with the next), spread across the clip, strongest middle lines first."""
    sents = _sentences_of(words)
    units, k = [], 0
    while k < len(sents):
        t = sents[k]
        while len(t.split()) < 6 and k + 1 < len(sents):
            k += 1; t = t + " " + sents[k]
        units.append(t.strip()); k += 1
    units = [u for u in units if len(u.split()) >= 3]
    if not units: return []
    n = len(units)
    want = min(hi, max(lo, n if n <= hi else hi))
    if n <= want: idx = list(range(n))
    else:
        idx = {0, n - 1}
        rest = sorted((i for i in range(n) if i not in idx), key=lambda i: (-C._unit_score(units[i]), i))
        for i in rest:
            if len(idx) >= want: break
            idx.add(i)
        idx = sorted(idx)
    out = []
    for i in idx:
        q = tidy(units[i]).strip(" \"“”")
        out.append(q)
    return out

def build_x(src, raw_words, meta, opts=None):
    """-> dict(caption, credit, warnings, story_score...). Main post = hook + 3-6 verbatim quotes with speaker labels; credit = separate self-reply."""
    opts = opts or {}; warnings = []
    clip_text = " ".join(w["word"] for w in raw_words)
    sp_opt = (opts.get("speaker") or "").strip()
    speaker = sp_opt or str(src.get("speaker") or "").strip()
    if speaker and not sp_opt and not _name_ok(speaker, clip_text, meta):
        warnings.append(f"speaker name '{speaker}' isn't in the transcript or the video's title/description, so it was not used"); speaker = ""
    speaker = speaker.strip(" .,")
    hook = str(src.get("x_hook") or "").strip()
    if _hook_ok(hook, speaker, clip_text):
        if not speaker and not hook.startswith("["):
            lead = re.split(r"\s+(?:says|said|reveals|revealed|admits|admitted|explains|recalls|tells)\b", hook, 1)[0].strip()
            if _name_ok(lead, clip_text, meta) and len(lead.split()) <= 5: speaker = lead
            else: hook = ""
    else: hook = ""
    sents_text = _sentences_of(raw_words)
    if not hook:
        hook = _fallback_hook(speaker, sents_text)
        warnings.append("hook built from the speaker's own words (the model's line failed a check or was missing)")
    if not speaker: warnings.append("speaker unknown: replace [Speaker] in the hook before posting")
    # quotes: model quotes first (verified verbatim), topped up from the transcript to reach 3-6
    mq = [str(q).strip().strip("\"“”") for q in (src.get("x_quotes") or []) if str(q).strip()]
    mq = [tidy(q) for q in mq]
    ok, bad = C.verify_quotes(mq, clip_text)
    if bad: warnings.append(f"{len(bad)} model quote(s) were not word for word in the clip and were dropped")
    quotes = []
    auto = pick_labeled_quotes(raw_words)
    anchors = [auto[0], auto[-1]] if len(auto) >= 2 else auto          # the opening and the payoff line are always kept
    for q in anchors + ok + auto:
        if len(quotes) >= 6: break
        nq = C.norm(q)
        if not nq or not C.verify_quote(q, clip_text): continue
        if any(nq in C.norm(x) or C.norm(x) in nq for x in quotes): continue
        quotes.append(q)
    order = {C.norm(q): C.norm(clip_text).find(C.norm(q)) for q in quotes}
    quotes.sort(key=lambda q: order[C.norm(q)])
    if len(quotes) < 3: warnings.append(f"only {len(quotes)} verbatim quote(s) available")
    label = _label_for(None, speaker)
    lines = [hook, ""]
    for i, q in enumerate(quotes):
        lines.append(f'{label}: "{q}"')
    caption = "\n\n".join(x for x in lines if x is not None).replace("\n\n\n\n", "\n\n")
    # credit self-reply
    sh = (opts.get("show") or "").strip()
    if sh and not sh.startswith("@"): sh = ""
    sh = sh or show_handle(meta)
    gh = guest_handle(meta, speaker)
    credit = f"via {sh or '[add @handle]'}\n\nft. {gh or '[add @handle]'}"
    if not sh: warnings.append("show handle not found in the video metadata: fill in [add @handle] after 'via'")
    if not gh: warnings.append("guest handle not found in the video metadata: fill in [add @handle] after 'ft.'")
    return {"caption": caption, "credit": credit, "hook": hook, "quotes": quotes, "warnings": warnings, "speaker": speaker}
