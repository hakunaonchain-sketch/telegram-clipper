"""Cut a clip and burn the reference caption style (see /workspace/telegram-clipper-ref/style.md): quiet lowercase white 1-3 word captions from the first frame,
amber key word, a big black-on-white rounded hook title card for the whole clip (Pillow PNG overlay), top-left @hakuna_clips badge, -14 LUFS.
Renders 9:16 (speaker-following crop, or a two-speaker stack when two people are reliably detected) and 16:9 (wide) from one cut."""
import json, math, re, subprocess, sys
from dataclasses import dataclass, replace
from pathlib import Path
from . import track, titlecard

FONTS = str(Path(__file__).resolve().parent.parent / "fonts-ui")
FONT = "Poppins"   # Poppins Bold (SIL OFL, Google Fonts), shipped in fonts-ui/
AMBER = r"{\c&H0030B0F8&}"
WHITE = r"{\c&H00FFFFFF&}"
# Safe zones (1080x1920, strictest of TikTok / Reels / Shorts, see hook-research.md): keep text 288 px from the top, 672 px from the bottom
# (text bottom <= y 1248), 120 px from the left and out of the right 300 px column below y 840 (so x <= 780). That box is x 120-780, y 288-1248.
SAFE9 = {"x0": 120, "x1": 780, "y0": 288, "y1": 1248}
# 16:9: EBU R95 graphics-safe 5% margins (96 px / 54 px) and captions kept ~15% of the height above the bottom edge, clear of YouTube/X player controls.
GAP = 26   # px between the title card and the captions (9:16 stack)

@dataclass
class Layout:
    name: str
    W: int
    H: int
    fontsize: int   # caption size (30% bigger than the first version)
    cap_x: int
    cap_y: int      # vertical centre of the caption (placed per clip)
    max_w: int
    tag_x: int
    tag_y: int
    tag_size: int

LAYOUTS = {
    "16:9": Layout("16:9", 1920, 1080, 65, 960, 855, 1500, 100, 70, 28),
    "9:16": Layout("9:16", 1080, 1920, 73, 450, 1175, 660, 120, 300, 32),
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

def write_ass(path, phrases, duration, L, speaker="", labels=None):
    """Captions from the first frame (no title window: the title, badge and name tags are PNG overlays; no libass opaque boxes are used at all).
    labels: truthy in the split layout, where the name tags are PNG overlays instead of the text line under the badge."""
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {L.W}
PlayResY: {L.H}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},{L.fontsize},&H00FFFFFF,&H000000FF,&H66000000,&H99000000,1,0,0,0,100,100,0,0,1,1.4,3,5,40,40,0,1
Style: Name,{FONT},{int(L.tag_size * 0.95)},&H00FFFFFF,&H000000FF,&H66000000,&H99000000,1,0,0,0,100,100,0,0,1,1,2,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [hdr]
    if not labels and speaker and speaker.strip().lower() != "speaker":
        ev.append(f"Dialogue: 2,0:00:00.00,{ass_time(duration)},Name,,0,0,0,,{{\\pos({L.tag_x + 8},{L.tag_y + int(L.tag_size * 1.9)})}}{esc(speaker.strip())}\n")
    for p in phrases:
        st = max(0.0, p["start"])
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

def _gray_frame(source, t, w=480):
    import numpy as np
    sw, sh, _ = probe(source); h = int(round(sh * w / sw / 2)) * 2
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(source), "-frames:v", "1", "-vf", f"scale={w}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w) if len(raw) == w * h else None

def detect_content(source, t0, t1):
    """Baked-in bars (letterbox, pillarbox, padding bands) around the picture -> 'w:h:x:y' of the real picture, or None.
    cropdetect on two 2 s probes (25% and 75% in), union of the rectangles; accepted only if every strip it would remove is FLAT (std <= 4 grey levels, so a
    dark studio backdrop is never mistaken for bars), it removes >= 1.5% on a side and keeps >= 20% of the area."""
    rects, times = [], []
    for f in (0.25, 0.75):
        a = t0 + (t1 - t0) * f
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{a:.2f}", "-t", "2", "-i", str(source), "-vf", "cropdetect=limit=40:round=2:reset=0", "-an", "-f", "null", "-"],
                           capture_output=True, text=True)
        m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", p.stderr)
        if m: rects.append(tuple(int(v) for v in m[-1])); times.append(a + 1.0)
    if not rects: return None
    sw, sh, _ = probe(source)
    x0 = min(r[2] for r in rects); y0 = min(r[3] for r in rects)
    x1 = max(r[2] + r[0] for r in rects); y1 = max(r[3] + r[1] for r in rects)
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if w * h < 0.20 * sw * sh or w < 160 or h < 160: return None
    if max(x0, sw - x1, y0, sh - y1) < 0.015 * max(sw, sh): return None
    for t in times:   # every removed strip must be flat
        g = _gray_frame(source, t)
        if g is None: return None
        gh, gw = g.shape; k = gw / sw
        m = 2   # keep 2 px clear of the edge (the downscale blends bar and picture there)
        strips = [g[:, :max(0, int(x0 * k) - m)], g[:, int(x1 * k) + m:], g[:max(0, int(y0 * k) - m), :], g[int(y1 * k) + m:, :]]
        if any(st.size and float(st.std()) > 4.0 for st in strips): return None
    return f"{w}:{h}:{x0 // 2 * 2}:{y0 // 2 * 2}"

def _cut_graph(cuts, dur, voice, crop=None):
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
    parts.append(f"{ins}concat=n={len(segs)}:v=1:a=1[vc0][ac]")
    parts.append(f"[vc0]crop={crop}[vc]" if crop else "[vc0]null[vc]")
    parts.append(f"[ac]{VOICE_CHAIN}[ao]" if voice else "[ac]anull[ao]")
    return ";".join(parts)

def prepare_cut(source, t0, t1, workdir, stem, cuts=None, voice=True, info=None, crop=None):
    """Cut once at source quality (optionally dropping the `cuts` pauses, given in seconds relative to t0, and cleaning the voice) and measure loudness once;
    both aspect ratios reuse it. Each optional step falls back to the plain cut if ffmpeg refuses it."""
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    tmp = workdir / f"{stem}-tmp.mkv"
    base = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", str(source)]
    enc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-pix_fmt", "yuv420p", "-avoid_negative_ts", "make_zero", str(tmp)]
    done = {"cuts": [], "voice": False}
    for use_cuts, use_voice in ((bool(cuts), voice), (False, voice), (bool(cuts), False), (False, False)):
        if not use_cuts and not use_voice:
            run(base + (["-vf", f"crop={crop}"] if crop else []) + enc); break
        gs = workdir / f"{stem}-cut.filter"; gs.write_text(_cut_graph(cuts if use_cuts else None, t1 - t0, use_voice, crop))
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

def _card(headline, workdir, stem, L):
    """Title card PNG for this ratio, or None (no headline / drawing failed: the clip is still rendered)."""
    if not headline: return None
    try: return titlecard.make_card(headline, Path(workdir) / f"{stem}-card.png", L.W, L.name)
    except Exception as e:
        print(f"title card failed: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr, flush=True); return None

def _cap_h(L): return L.fontsize * 1.5

def stack_9x16(face, sh, T):
    """Vertical plan for 9:16 single speaker. Title card (height T) centred on the frame, captions right under it, both inside the safe box.
    If the speaker's chin would sit under the card, zoom in 1.05-1.4x and shift the window so the chin lands above it (never over the face/mouth).
    face = (median face centre-y, face height) in source px or None. -> dict(zoom, y0, title_cy, cap_cy, note)"""
    L = LAYOUTS["9:16"]; C = _cap_h(L); S = T + GAP + C
    top = 960 - T / 2
    if top + S > SAFE9["y1"]: top = SAFE9["y1"] - S
    plan = {"zoom": 1.0, "y0": 0, "note": ""}
    def fin(top):
        plan.update(title_cy=int(top + T / 2), cap_cy=int(top + T + GAP + C / 2)); return plan
    if not face or not sh: return fin(top)
    cy, fh = face; chin_s, top_s = cy + 0.58 * fh, cy - 0.62 * fh
    want = top - 24                                    # chin must land above the card
    z = 1.0
    while z <= 1.401:
        hh = sh / z; k = 1920 / hh
        y0 = max(0.0, chin_s - want / k)
        if y0 <= sh - hh and (top_s - y0) * k >= 10:   # feasible and the head is not cut off at the top
            plan.update(zoom=z, y0=int(y0), note=("zoom %.2fx" % z) if z > 1.001 else ""); return fin(top)
        z = round(z + 0.05, 2)
    # face too big even at 1.4x: best effort, push the stack down inside the safe box (the chin may touch the card)
    hh = sh / 1.4; k = 1920 / hh; y0 = max(0.0, min(sh - hh, chin_s - want / k))
    chin_out = (chin_s - y0) * k
    plan.update(zoom=1.4, y0=int(y0), note="zoom 1.40x (large face)")
    return fin(max(top, min(SAFE9["y1"] - S, chin_out + 24)))

def _wide_title_y(card_h, face_top_out):
    """16:9: title card in the upper middle unless a face is up there; then it sits just above the caption line instead. -> y of the card's top."""
    y = 70
    if face_top_out is not None and y + card_h > face_top_out - 20:
        y = int(855 - _cap_h(LAYOUTS["16:9"]) / 2 - 24 - card_h)
    return y

def render_ratio(tmp, ln, all_words, t0, t1, out_path, ratio, workdir, headline="", speaker="", plan=None, crf=18):
    """Render one aspect ratio from the prepared cut. 9:16: speaker-following crop (plan from make_plans), a two-speaker stack, or a centre crop; 16:9: wide."""
    L0 = LAYOUTS[ratio]; plan = plan or {}
    out_path = Path(out_path); workdir = Path(workdir)
    stem = out_path.stem
    ass = workdir / f"{stem}.ass"; gs = workdir / f"{stem}.filter"
    dur = t1 - t0
    sw, sh, _ = probe(tmp)
    card = _card(headline, workdir, stem, L0)
    T = card["h"] if card else 0
    q = lambda x: str(x).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    mode, labels = "wide", None
    base = None
    if ratio == "9:16" and plan.get("mode") == "split" and plan.get("panels"):
        mode = "split"
        pw, ph = plan["cw"], plan["ch"]
        pa, pb = plan["panels"]
        base = (f"[0:v]split=2[s1][s2];"
                f"[s1]crop=w={pw}:h={ph}:x='{track.crop_x_expr(pa['keys'])}':y={pa['y0']},scale=1080:960:flags=lanczos[ta];"
                f"[s2]crop=w={pw}:h={ph}:x='{track.crop_x_expr(pb['keys'])}':y={pb['y0']},scale=1080:960:flags=lanczos[tb];"
                f"[ta][tb]vstack=inputs=2,setsar=1[base]")
        top = 960 - T / 2
        C = _cap_h(L0)
        cap_cy = int(min(SAFE9["y1"] - C / 2, top + T + GAP + C / 2))
        L = replace(L0, cap_y=cap_cy)
        title_xy = (0, int(top)) if card else None
        names = plan.get("names")
        if names and len(names) == 2: labels = [(names[0], 120, 364), (names[1], 120, 1262)]   # white tags: top speaker under the badge, bottom speaker below the caption/title block
    elif ratio == "9:16" and sw / sh > L0.W / L0.H:
        if plan.get("mode") == "tracked" and plan.get("keys"): cw, ch = plan["cw"], plan["ch"]; x = track.crop_x_expr(plan["keys"]); mode = "tracked"; y0 = plan.get("y0", 0)
        else: ch = sh; cw = int(round(sh * 9 / 16 / 2)) * 2; x = f"{(sw - cw) // 2}"; mode = "center"; y0 = 0
        st = plan if (mode == "tracked" and plan.get("title_cy")) else stack_9x16(None, None, T)
        base = f"[0:v]crop=w={cw}:h={ch}:x='{x}':y={y0},scale={L0.W}:{L0.H}:flags=lanczos,setsar=1[base]"
        L = replace(L0, cap_y=int(st["cap_cy"]))
        title_xy = (0, int(st["title_cy"] - T / 2)) if card else None
    else:
        if abs(sw / sh - L0.W / L0.H) < 0.02: base = f"[0:v]scale={L0.W}:{L0.H}:flags=lanczos,setsar=1[base]"
        else: base = BLUR_FIT.format(W=L0.W, H=L0.H) + "[base]"
        if ratio == "9:16": st = stack_9x16(None, None, T); L = replace(L0, cap_y=int(st["cap_cy"])); title_xy = (0, int(st["title_cy"] - T / 2)) if card else None
        else:
            ft = plan.get("face_top")
            L = L0
            title_xy = (0, _wide_title_y(T, (ft * L0.H / plan["src_h"]) if ft and plan.get("src_h") else None)) if card else None
    if card and title_xy: title_xy = (int((L.W - card["w"]) / 2), title_xy[1])
    write_ass(ass, phrases_1to3(clip_words(all_words, t0, t1), L), dur, L, speaker, labels)
    sub = f"subtitles='{q(ass)}':fontsdir='{q(FONTS)}'"
    ovs = []   # PNG overlays (png, x, y) shown for the whole clip: title card, @hakuna_clips badge, name tags
    if card and title_xy: ovs.append((card["path"], title_xy[0], title_xy[1]))
    try:
        b = titlecard.make_label("@hakuna_clips", workdir / f"{stem}-badge.png", L.tag_size); ovs.append((b["path"], L.tag_x, L.tag_y))
        for k, (text, x, y) in enumerate(labels or []):
            t = titlecard.make_label(text, workdir / f"{stem}-name{k}.png", int(L.tag_size * 0.95)); ovs.append((t["path"], x, y))
    except Exception as e: print(f"label overlay failed: {type(e).__name__}: {str(e)[:100]}", file=sys.stderr, flush=True)
    inputs = ["-i", str(tmp)]; chain = base; last = "base"
    for k, (png, x, y) in enumerate(ovs, 1):
        inputs += ["-loop", "1", "-t", f"{dur + 0.5:.2f}", "-i", png]
        chain += f";[{last}][{k}:v]overlay=x={x}:y={y}:format=auto[o{k}]"; last = f"o{k}"
    graph = f"{chain};[{last}]{sub}[v]"
    gs.write_text(graph)
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + inputs + ["-filter_complex_script", str(gs), "-map", "[v]", "-map", "0:a",
         "-af", ln, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest", str(out_path)])
    return {"path": str(out_path), "duration": probe(out_path)[2], "size": out_path.stat().st_size, "framing": mode}

def make_plans(tmp, dur, headline="", names=None):
    """9:16: two-speaker stack when two people are reliably in frame, else the speaker-following crop (zoomed just enough to keep the chin above the title card),
    else a centre crop. 16:9 keeps its normal wide framing (no tracking, no punch-in) and only learns where faces are, to keep the title clear of them.
    Never raises: any failure gives a centre crop."""
    wide = {"mode": "full", "info": "normal wide framing"}
    try:
        sw, sh, _ = probe(tmp)
        cw9 = int(round(sh * 9 / 16 / 2)) * 2
        T = 0
        if headline:
            try: T = titlecard.make_card(headline, Path(tmp).with_name("_measure.png"), 1080, "9:16")["h"]
            except Exception: T = 260
        if sw <= cw9: return {"mode": "center", "info": "source is not wider than 9:16"}, wide
        an = track.analyse(tmp, dur)
        tops = sorted(f[1] - 0.62 * f[2] for fs in (an.get("faces") or []) for f in fs)
        if tops: wide.update(face_top=tops[len(tops) // 10], src_h=sh)
        sp = track.detect_split(an, sw, sh)
        if sp:
            dt = 1.0 / track.SAMPLE_FPS
            panels = []
            for who, top_frac in (("A", 0.14), ("B", 0.30)):   # head top at 14% of the top panel; at 30% of the bottom one, so its head starts under the captions (abs y ~1248)
                P = sp[who]
                keys = track.smooth_path(P["xs"], dt, sp["cw"], sw, dur)
                if keys is None: raise ValueError("no usable face in a panel")
                y0 = int(max(0, min(sh - sp["ch"], (P["cy"] - 0.62 * P["h"]) - top_frac * sp["ch"]))) // 2 * 2
                panels.append({"keys": keys, "y0": y0})
            return {"mode": "split", "panels": panels, "cw": sp["cw"], "ch": sp["ch"], "names": names, "info": sp["why"], "src_h": sh}, wide
        p9 = track.make_plan(an, cw9, sh, dur); p9["src_h"] = sh
        face = p9.get("face_src") if p9.get("mode") == "tracked" else None
        st = stack_9x16(face, sh, T)
        if st["zoom"] > 1.001 and p9.get("mode") == "tracked":   # smaller window: recompute the pan with the narrower crop
            ch = int(sh / st["zoom"]) // 2 * 2; cw = int(ch * 9 / 16) // 2 * 2
            p9 = track.make_plan(an, cw, ch, dur); p9["src_h"] = sh
        p9.update(zoom=st["zoom"], y0=st["y0"], title_cy=st["title_cy"], cap_cy=st["cap_cy"], face_src=face)
        if st["note"]: p9["info"] = (p9.get("info", "") + "; " + st["note"]).strip("; ")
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
        p9, p16 = make_plans(tmp, t1 - t0, headline)
        return render_ratio(tmp, ln, all_words, t0, t1, out_path, ratio, workdir, headline, speaker, p9 if ratio == "9:16" else p16, crf)
    finally:
        tmp.unlink(missing_ok=True)
