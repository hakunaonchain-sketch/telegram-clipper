"""16:9 ONLY (no 9:16, square or face-tracked crop paths exist any more). Cut a clip and burn the reference caption style (see /workspace/telegram-clipper-ref/style.md): quiet lowercase white 1-3 word captions from the first frame,
amber key word, top-left @hakuna_clips badge (Pillow PNG overlay), -14 LUFS. No on-screen title: the hook goes in the Telegram message and the post text.
Renders 16:9 1920x1080 only."""
import json, math, re, subprocess, sys
from dataclasses import dataclass, replace
from pathlib import Path

FONTS = str(Path(__file__).resolve().parent.parent / "fonts-ui")
FONT = "Poppins"   # Poppins Bold (SIL OFL, Google Fonts), shipped in fonts-ui/
AMBER = r"{\c&H0030B0F8&}"
WHITE = r"{\c&H00FFFFFF&}"
# Safe zones (1080x1920, strictest of TikTok / Reels / Shorts, see hook-research.md): keep text 288 px from the top, 672 px from the bottom
# (text bottom <= y 1248), 120 px from the left and out of the right 300 px column below y 840 (so x <= 780). That box is x 120-780, y 288-1248.
# 16:9: EBU R95 graphics-safe 5% margins (96 px / 54 px) and captions kept ~15% of the height above the bottom edge, clear of YouTube/X player controls.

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

LAYOUT = Layout("16:9", 1920, 1080, 60, 960, 955, 1500, 100, 70, 28)   # the only output: 16:9 1920x1080 (the brief, section 1)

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


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True, text=True)

def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                                   "-of", "json", str(path)], text=True)
    j = json.loads(out)
    return int(j["streams"][0]["width"]), int(j["streams"][0]["height"]), float(j["format"]["duration"])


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

def _cut_graph(cuts, dur, voice, crop=None, fd=0.012):
    """filter_complex text: keep the segments between the removed pauses (video+audio, 12 ms audio fades at each join), then the voice chain."""
    from . import trim
    segs = trim.segments(dur, cuts) if cuts else [(0.0, dur)]
    parts, ins = [], ""
    for k, (a, b) in enumerate(segs):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{k}]")
        fade = f",afade=t=in:d={fd}" + f",afade=t=out:st={max(0.0, b - a - fd):.3f}:d={fd}" if len(segs) > 1 else ""
        parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS{fade}[a{k}]")
        ins += f"[v{k}][a{k}]"
    parts.append(f"{ins}concat=n={len(segs)}:v=1:a=1[vc0][ac]")
    parts.append(f"[vc0]crop={crop}[vc]" if crop else "[vc0]null[vc]")
    parts.append(f"[ac]{VOICE_CHAIN}[ao]" if voice else "[ac]anull[ao]")
    return ";".join(parts)

X_LUFS = -13.0   # @Yonann X clips: measured -12.9 / -13.1 / -16.5 LUFS on his three most recent downloaded videos; the bot targets -13

def prepare_cut(source, t0, t1, workdir, stem, cuts=None, voice=True, info=None, crop=None, fade=0.012, lufs=-14.0):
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
        gs = workdir / f"{stem}-cut.filter"; gs.write_text(_cut_graph(cuts if use_cuts else None, t1 - t0, use_voice, crop, fade))
        try:
            run(base + ["-filter_complex_script", str(gs), "-map", "[vc]", "-map", "[ao]"] + enc)
            done = {"cuts": list(cuts) if use_cuts else [], "voice": use_voice}; break
        except subprocess.CalledProcessError as e:
            print(f"cut step failed (cuts={use_cuts}, voice={use_voice}): {(e.stderr or '')[-300:]}", file=sys.stderr, flush=True)
    p = subprocess.run(["ffmpeg", "-hide_banner", "-vn", "-i", str(tmp), "-af", f"loudnorm=I={lufs:g}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       check=True, capture_output=True, text=True)
    m = re.search(r"\{[^{}]*input_i[^{}]*\}", p.stderr, re.S)
    meas = json.loads(m.group(0))
    ln = (f"loudnorm=I={lufs:g}:TP=-1.5:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:measured_LRA={meas['input_lra']}"
          f":measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    if info is not None: info.update(done)   # what was actually applied
    return tmp, ln


X264 = ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-pix_fmt", "yuv420p"]

def measure_lufs(path):

    """Integrated loudness (LUFS) of a rendered file, or None if it has no audio / ffmpeg fails."""
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "loudnorm=I=-14:print_format=json", "-f", "null", "-"], capture_output=True, text=True, check=True)
        m = re.search(r"\{[^{}]*input_i[^{}]*\}", p.stderr, re.S)
        return float(json.loads(m.group(0))["input_i"])
    except Exception: return None
