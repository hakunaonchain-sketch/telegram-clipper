"""Cut a clip and burn the reference caption style (see /workspace/telegram-clipper-ref/style.md): quiet lowercase white 1-3 word captions,
amber key word, boxed ALL-CAPS hook title for the first ~3 s, top-left @hakuna_clips badge, -14 LUFS. Renders both 9:16 (speaker-following
crop) and 16:9 (wide) from one cut."""
import json, math, re, subprocess, sys
from dataclasses import dataclass
from pathlib import Path
from . import track

FONTS = str(Path(__file__).resolve().parent.parent / "fonts-ui")
FONT = "Poppins"   # Poppins Bold (SIL OFL, Google Fonts), shipped in fonts-ui/
AMBER = r"{\c&H0030B0F8&}"
WHITE = r"{\c&H00FFFFFF&}"
# Safe zones (1080x1920, strictest of TikTok / Reels / Shorts, see hook-research.md): keep text 288 px from the top, 672 px from the bottom
# (text bottom <= y 1248), 120 px from the left and out of the right 300 px column below y 840 (so x <= 780). That box is x 120-780, y 288-1248.
SAFE9 = {"x0": 120, "x1": 780, "y0": 288, "y1": 1248}
# 16:9: EBU R95 graphics-safe 5% margins (96 px / 54 px) and captions kept ~15% of the height above the bottom edge, clear of YouTube/X player controls.
HOOK_S = 3.4     # how long the hook title stays up (it replaces the captions for that window, like the reference)

@dataclass
class Layout:
    name: str
    W: int
    H: int
    fontsize: int
    cap_x: int
    cap_y: int      # vertical centre of the caption
    max_w: int
    hl_size: int    # hook title font size
    hl_y: int       # vertical centre of the hook title block
    hl_w: int       # max width of the hook title block
    hl_lines: int
    tag_x: int
    tag_y: int
    tag_size: int

LAYOUTS = {
    "16:9": Layout("16:9", 1920, 1080, 50, 960, 855, 1500, 54, 735, 1250, 2, 100, 70, 24),
    "9:16": Layout("9:16", 1080, 1920, 56, 450, 1100, 640, 54, 1010, 580, 4, 120, 300, 27),
}

_ADV = {" ": 278, "!": 333, "?": 611, ".": 278, ",": 278, "'": 238, "$": 556, "%": 889, "-": 333, ":": 333, ";": 333, "&": 722, "/": 278, "’": 238}
_ADV.update({c: 556 for c in "0123456789"})
_ADV.update(dict(zip("abcdefghijklmnopqrstuvwxyz", [556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500])))
_ADV.update(dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", [722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611])))
STOP = set("a an the and or but so to of in on at for with is are was were be been it it's its i i'm you your we they he she that this what which who as if then than not no do did does have has had my me our their them just like there here would will can could".split())

def ass_time(t):
    t = max(0.0, t)
    cs_total = int(round(t * 100))
    h, rem = divmod(cs_total, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"

def esc(text):
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")

def text_width(s, L, size=None):
    return 1.12 * sum(_ADV.get(c, 556) for c in s) / 1000.0 * (size or L.fontsize)   # Poppins Bold runs ~12% wider than the Arial-metric table

def cap_width(words, L):
    s = re.sub(r"\s+([.,!?;:])", r"\1", " ".join(w["word"] for w in words))
    return text_width(s, L)

def is_key(w, prev):
    """Quiet highlight: only numbers/money and mid-sentence proper names get the amber colour."""
    t = re.sub(r"[^A-Za-z0-9$%'’.,-]", "", w)
    if re.search(r"[0-9$%]", t): return True
    core = t.strip(".,'’-")
    return len(core) >= 3 and core[:1].isupper() and core.lower() not in STOP and prev is not None and not re.search(r"[.?!]$", prev)

def style_word(w, key):
    if key: return w
    return w if re.fullmatch(r"I(['’][a-z]+)?[.,!?]*", w) else w.lower()

def wrap_title(text, L):
    """ALL-CAPS hook title wrapped into balanced lines (<= L.hl_lines) that fit L.hl_w."""
    words = text.upper().split()
    best = None
    for n in range(1, L.hl_lines + 1):
        # greedy balanced split into n lines
        total = text_width(" ".join(words), L, L.hl_size)
        target = total / n; lines, cur = [], []
        for w in words:
            cand = " ".join(cur + [w])
            if cur and text_width(cand, L, L.hl_size) > target * 1.08 and len(lines) < n - 1: lines.append(" ".join(cur)); cur = [w]
            else: cur.append(w)
        lines.append(" ".join(cur))
        widest = max(text_width(l, L, L.hl_size) for l in lines)
        if widest <= L.hl_w and len(lines) <= L.hl_lines: best = lines; break
        best = best or lines
    return best

def phrases_1to3(words, L):
    out, i, n = [], 0, len(words)
    while i < n:
        take = 1
        while take < 3 and i + take < n:
            if re.search(r"[.?!,]$", words[i + take - 1]["word"]): break
            if words[i + take]["start"] - words[i + take - 1]["end"] > 0.35: break
            if cap_width(words[i:i + take + 1], L) > L.max_w: break
            take += 1
        if n - (i + take) == 1 and take < 3 and not re.search(r"[.?!]$", words[i + take - 1]["word"]) and cap_width(words[i:i + take + 1], L) <= L.max_w:
            take += 1
        ch = words[i:i + take]
        out.append({"start": ch[0]["start"], "end": ch[-1]["end"], "words": [c["word"] for c in ch]})
        i += take
    for k, p in enumerate(out):
        nxt = out[k + 1]["start"] if k + 1 < len(out) else p["end"] + 0.6
        p["end"] = max(p["end"], min(p["start"] + 0.85, nxt - 0.02 if k + 1 < len(out) else nxt))
        if k + 1 < len(out): p["end"] = min(p["end"], nxt - 0.02)
        if p["end"] <= p["start"]: p["end"] = p["start"] + 0.12
    if out: out[0]["start"] = 0.0
    return out

def write_ass(path, phrases, duration, L, headline="", speaker=""):
    hl_end = min(HOOK_S, duration * 0.3) if headline else 0.0
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {L.W}
PlayResY: {L.H}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},{L.fontsize},&H00FFFFFF,&H000000FF,&H66000000,&H99000000,1,0,0,0,100,100,0,0,1,1.2,3,5,40,40,0,1
Style: Hook,{FONT},{L.hl_size},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,16,0,5,40,40,0,1
Style: Badge,{FONT},{L.tag_size},&H00000000,&H000000FF,&H00FFFFFF,&H00000000,1,0,0,0,100,100,0,0,3,7,0,7,0,0,0,1
Style: Name,{FONT},{int(L.tag_size * 0.95)},&H00FFFFFF,&H000000FF,&H66000000,&H99000000,1,0,0,0,100,100,0,0,1,1,2,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [hdr, f"Dialogue: 2,0:00:00.00,{ass_time(duration)},Badge,,0,0,0,,{{\\pos({L.tag_x},{L.tag_y})}}@hakuna_clips\n"]
    if speaker and speaker.strip().lower() != "speaker":
        ev.append(f"Dialogue: 2,0:00:00.00,{ass_time(duration)},Name,,0,0,0,,{{\\pos({L.tag_x + 8},{L.tag_y + int(L.tag_size * 1.9)})}}{esc(speaker.strip())}\n")
    if headline:
        lines = wrap_title(esc(headline), L)
        ev.append(f"Dialogue: 3,0:00:00.00,{ass_time(hl_end)},Hook,,0,0,0,,{{\\pos({L.cap_x},{L.hl_y})\\an5}}" + "\\N".join(lines) + "\n")
    for p in phrases:
        if p["end"] <= hl_end + 0.05: continue
        st = max(p["start"], hl_end)
        ws = p["words"]; parts = []
        for i, w in enumerate(ws):
            key = is_key(w, ws[i - 1] if i else None)
            parts.append((AMBER + esc(style_word(w, key)) + WHITE) if key else esc(style_word(w, key)))
        body = re.sub(r"\s+([.,!?;:])", r"\1", " ".join(parts)).replace(".,", ".").replace(",,", ",").replace("!?", "?")
        plain = re.sub(r"\s+([.,!?;:])", r"\1", " ".join(ws))
        wpx = text_width(plain, L)
        scale = 100 if wpx <= L.max_w else max(60, int(L.max_w / wpx * 100))
        sc = rf"\fscx{scale}\fscy{scale}" if scale < 100 else ""
        ev.append(f"Dialogue: 0,{ass_time(st)},{ass_time(p['end'])},Cap,,0,0,0,,{{\\pos({L.cap_x},{L.cap_y})\\an5{sc}\\blur0.6}}{body}\n")
    Path(path).write_text("".join(ev))

def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True, text=True)

def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                                   "-of", "json", str(path)], text=True)
    j = json.loads(out)
    return int(j["streams"][0]["width"]), int(j["streams"][0]["height"]), float(j["format"]["duration"])

def clip_words(all_words, t0, t1):
    """Words (dicts word/start/end, absolute seconds) inside [t0,t1], re-based to 0."""
    out = []
    for w in all_words:
        mid = (w["start"] + w["end"]) / 2
        if t0 - 0.04 <= mid <= t1 + 0.04:
            out.append({"word": w["word"].strip(), "start": max(0.0, w["start"] - t0), "end": min(t1 - t0, max(w["end"] - t0, w["start"] - t0 + 0.05))})
    for i, w in enumerate(out):
        if i and w["start"] < out[i - 1]["end"]: w["start"] = out[i - 1]["end"]
        if w["end"] <= w["start"]: w["end"] = w["start"] + 0.1
    return out

# Gentle voice clean-up (before loudnorm): rumble cut, adaptive light denoise, a touch less mud and a touch more presence, mild 1.5:1 compression.
VOICE_CHAIN = ("highpass=f=80,afftdn=nr=8:nf=-48:tn=1,equalizer=f=250:t=q:w=1:g=-1.2,equalizer=f=3200:t=q:w=1:g=1.6,"
               "acompressor=threshold=0.126:ratio=1.5:attack=25:release=350:makeup=1.1:knee=5")   # threshold 0.126 = -18 dBFS

def _cut_graph(cuts, dur, voice):
    """filter_complex text: keep the segments between the removed pauses (video+audio, 12 ms audio fades at each join), then the voice chain."""
    from . import trim
    segs = trim.segments(dur, cuts) if cuts else [(0.0, dur)]
    parts, ins = [], ""
    fd = 0.012
    for k, (a, b) in enumerate(segs):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{k}]")
        fade = f",afade=t=in:d={fd}" + f",afade=t=out:st={max(0.0, b - a - fd):.3f}:d={fd}" if len(segs) > 1 else ""
        parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS{fade}[a{k}]")
        ins += f"[v{k}][a{k}]"
    parts.append(f"{ins}concat=n={len(segs)}:v=1:a=1[vc][ac]")
    parts.append(f"[ac]{VOICE_CHAIN}[ao]" if voice else "[ac]anull[ao]")
    return ";".join(parts)

def prepare_cut(source, t0, t1, workdir, stem, cuts=None, voice=True, info=None):
    """Cut once at source quality (optionally dropping the `cuts` pauses, given in seconds relative to t0, and cleaning the voice) and measure loudness once;
    both aspect ratios reuse it. Each optional step falls back to the plain cut if ffmpeg refuses it."""
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    tmp = workdir / f"{stem}-tmp.mkv"
    base = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", str(source)]
    enc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-pix_fmt", "yuv420p", "-avoid_negative_ts", "make_zero", str(tmp)]
    done = {"cuts": [], "voice": False}
    for use_cuts, use_voice in ((bool(cuts), voice), (False, voice), (bool(cuts), False), (False, False)):
        if not use_cuts and not use_voice:
            run(base + enc); break
        gs = workdir / f"{stem}-cut.filter"; gs.write_text(_cut_graph(cuts if use_cuts else None, t1 - t0, use_voice))
        try:
            run(base + ["-filter_complex_script", str(gs), "-map", "[vc]", "-map", "[ao]"] + enc)
            done = {"cuts": list(cuts) if use_cuts else [], "voice": use_voice}; break
        except subprocess.CalledProcessError as e:
            print(f"cut step failed (cuts={use_cuts}, voice={use_voice}): {(e.stderr or '')[-300:]}", file=sys.stderr, flush=True)
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(tmp), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       check=True, capture_output=True, text=True)
    m = re.search(r"\{[^{}]*input_i[^{}]*\}", p.stderr, re.S)
    meas = json.loads(m.group(0))
    ln = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:measured_LRA={meas['input_lra']}"
          f":measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    if info is not None: info.update(done)   # what was actually applied
    return tmp, ln

BLUR_FIT = ("[0:v]split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:5,eq=brightness=-0.12[bg];"
            "[b]scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")

def place_layout(L, plan, headline):
    """Per-clip placement. 9:16: captions and title sit just below the chin of the tracked face, inside the safe box; if the face sits so low there is no room,
    they go above the head instead (never over the face/mouth). 16:9: fixed lower-third."""
    from dataclasses import replace
    if L.name != "9:16": return L
    n_title = len(wrap_title(esc(headline), L)) if headline else 1
    h_cap = L.fontsize * 1.45
    h_title = n_title * L.hl_size * 1.42 + 32
    face = (plan or {}).get("face_src")
    sh = (plan or {}).get("src_h")
    def slot(h):
        lo, hi = SAFE9["y0"], SAFE9["y1"]
        if face and sh:
            cy, fh = face; k = L.H / sh
            top, chin = (cy - 0.62 * fh) * k, (cy + 0.58 * fh) * k
            if chin + 45 + h <= hi: return chin + 45 + h / 2
            if top - 30 - h >= lo: return top - 30 - h / 2
            return max(lo + h / 2, min(hi - h / 2, chin + 45 + h / 2))
        return max(lo + h / 2, min(hi - h / 2, 1010 + h / 2 - 60))   # no face known: lower-middle of the safe box
    return replace(L, cap_y=int(slot(h_cap)), hl_y=int(slot(h_title)))

def render_ratio(tmp, ln, all_words, t0, t1, out_path, ratio, workdir, headline="", speaker="", plan=None, crf=18):
    """Render one aspect ratio from the prepared cut. 9:16 follows the speaker (plan from track.plan_crop) or centre-crops."""
    L = place_layout(LAYOUTS[ratio], plan, headline)
    out_path = Path(out_path); workdir = Path(workdir)
    stem = out_path.stem
    ass = workdir / f"{stem}.ass"; gs = workdir / f"{stem}.filter"
    dur = t1 - t0
    write_ass(ass, phrases_1to3(clip_words(all_words, t0, t1), L), dur, L, headline, speaker)
    q = lambda s: str(s).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    sub = f"subtitles='{q(ass)}':fontsdir='{q(FONTS)}'"
    sw, sh, _ = probe(tmp)
    mode = "wide"
    tracked = bool(plan and plan.get("mode") == "tracked" and plan.get("keys"))
    if abs(sw / sh - L.W / L.H) < 0.02:
        graph = f"[0:v]scale={L.W}:{L.H}:flags=lanczos,setsar=1,{sub}[v]"
    elif ratio == "9:16" and sw / sh > L.W / L.H:
        cw = (plan or {}).get("cw") or int(sh * 9 / 16 / 2) * 2
        if tracked: x = track.crop_x_expr(plan["keys"]); mode = "tracked"
        else: x = f"{(sw - cw) // 2}"; mode = "center"
        graph = f"[0:v]crop=w={cw}:h={sh}:x='{x}':y=0,scale={L.W}:{L.H}:flags=lanczos,setsar=1,{sub}[v]"
    else:  # source is the wrong shape for a crop (e.g. vertical source for 16:9): blurred fill + centred fit
        graph = BLUR_FIT.format(W=L.W, H=L.H) + f",{sub}[v]"
    gs.write_text(graph)
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp), "-filter_complex_script", str(gs), "-map", "[v]", "-map", "0:a",
         "-af", ln, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out_path)])
    return {"path": str(out_path), "duration": probe(out_path)[2], "size": out_path.stat().st_size, "framing": mode}

def make_plans(tmp, dur):
    """9:16 gets the speaker-following crop; 16:9 keeps its normal wide framing (no tracking, no punch-in). Never raises: a failed track gives a centre crop."""
    wide = {"mode": "full", "info": "normal wide framing"}
    try:
        sw, sh, _ = probe(tmp)
        cw9 = int(round(sh * 9 / 16 / 2)) * 2
        if sw <= cw9: return {"mode": "center", "info": "source is not wider than 9:16"}, wide
        p9 = track.make_plan(track.analyse(tmp, dur), cw9, sh, dur); p9["src_h"] = sh
        return p9, wide
    except Exception as e:
        msg = f"tracking failed ({type(e).__name__}: {str(e)[:100]})"
        print(msg, file=sys.stderr, flush=True)
        return {"mode": "center", "info": msg}, wide

def render_clip(source, all_words, t0, t1, out_path, ratio="16:9", workdir=None, crf=18, headline="", speaker=""):
    """Single-ratio convenience wrapper (kept for scripts/tests)."""
    out_path = Path(out_path); workdir = Path(workdir or out_path.parent)
    tmp, ln = prepare_cut(source, t0, t1, workdir, out_path.stem)
    try:
        p9, p16 = make_plans(tmp, t1 - t0)
        return render_ratio(tmp, ln, all_words, t0, t1, out_path, ratio, workdir, headline, speaker, p9 if ratio == "9:16" else p16, crf)
    finally:
        tmp.unlink(missing_ok=True)
