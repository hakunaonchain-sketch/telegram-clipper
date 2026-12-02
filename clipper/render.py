"""Cut a clip, burn Poppins ExtraBold 1-3 word captions (yellow key word), @hakuna_clips tag, -14 LUFS.
Adapted from /workspace/drive-clips/work/build_clips.py (same caption look), made parameter-driven
so it supports 16:9 (1920x1080) and 9:16 (1080x1920)."""
import json, math, re, subprocess
from dataclasses import dataclass
from pathlib import Path

FONTS = str(Path(__file__).resolve().parent.parent / "fonts")
YELLOW = r"{\c&H0000D4FF&}"
WHITE = r"{\c&H00FFFFFF&}"
STOP = set("a an the and or but so to of in on at for with is are was were be been it it's its i i'm you your we they he she that this what which who as if then than not no do did does have has had my me our their them just like there here would will can could".split())

@dataclass
class Layout:
    name: str
    W: int
    H: int
    fontsize: int
    outline: int
    shadow: int
    cap_x: int
    cap_y: int      # top of caption text (an8)
    max_w: int
    tag_y: int

LAYOUTS = {
    "16:9": Layout("16:9", 1920, 1080, 72, 6, 3, 960, 820, 1600, 1054),
    "9:16": Layout("9:16", 1080, 1920, 76, 6, 3, 540, 1330, 960, 1850),
}

_ADV86 = {'A':65,'B':58,'C':65,'D':63,'E':47,'F':48,'G':65,'H':64,'I':26,'J':50,'K':62,'L':42,'M':80,'N':66,'O':68,'P':55,'Q':68,'R':57,'S':53,'T':52,'U':61,'V':64,'W':93,'X':64,'Y':60,'Z':53,'0':56,'1':33,'2':49,'3':52,'4':59,'5':56,'6':55,'7':45,'8':56,'9':52,'.':26,',':27,'!':36,'?':46,';':31,':':26,"'":21,'%':78,'$':57,'&':70,'-':50,' ':16}

def ass_time(t):
    t = max(0.0, t)
    cs_total = int(round(t * 100))
    h, rem = divmod(cs_total, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"

def esc(text):
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")

def keyword(words):
    toks = [re.sub(r"[^a-z0-9$%'-]", "", w.lower()) for w in words]
    for i, t in enumerate(toks):
        if re.search(r"[0-9$%]", t):
            return i
    cands = [(len(t), i) for i, t in enumerate(toks) if t not in STOP and len(t) >= 4]
    return max(cands)[1] if cands else None

def text_width(s, L):
    scale = L.fontsize / 86
    return sum(_ADV86.get(c, 52) * scale for c in s.upper())

def cap_width(words, L):
    s = re.sub(r"\s+([.,!?;:])", r"\1", " ".join(w["word"] for w in words))
    return text_width(s, L)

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

def write_ass(path, phrases, duration, L):
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {L.W}
PlayResY: {L.H}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Poppins ExtraBold,{L.fontsize},&H00FFFFFF,&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,{L.outline},{L.shadow},8,80,80,0,1
Style: Tag,Poppins SemiBold,28,&H00FFFFFF,&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,3,1,2,40,40,28,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [hdr, f"Dialogue: 1,0:00:00.00,{ass_time(duration)},Tag,,0,0,0,,{{\\an2\\pos({L.W//2},{L.tag_y})\\alpha&H30&}}@hakuna_clips\n"]
    for n, p in enumerate(phrases):
        ws = [w.upper() for w in p["words"]]
        k = keyword(p["words"])
        body = " ".join((YELLOW + esc(w) + WHITE) if i == k else esc(w) for i, w in enumerate(ws))
        body = re.sub(r"\s+([.,!?;:])", r"\1", body).replace(".,", ".").replace(",,", ",").replace("!?", "?")
        plain = re.sub(r"\s+([.,!?;:])", r"\1", " ".join(ws))
        wpx = text_width(plain, L)
        scale = 100 if wpx <= L.max_w else max(60, int(L.max_w / wpx * 100))
        if n == 0:
            anim = rf"{{\pos({L.cap_x},{L.cap_y})" + (rf"\fscx{scale}\fscy{scale}" if scale < 100 else "") + "}"
        else:
            s0 = max(55, int(scale * 0.85)); s1 = min(110, int(scale * 1.06))
            anim = rf"{{\pos({L.cap_x},{L.cap_y})\fad(30,0)\fscx{s0}\fscy{s0}\t(0,90,\fscx{s1}\fscy{s1})\t(90,160,\fscx{scale}\fscy{scale})}}"
        lines.append(f"Dialogue: 0,{ass_time(p['start'])},{ass_time(p['end'])},Cap,,0,0,0,,{anim}{body}\n")
    Path(path).write_text("".join(lines))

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

def render_clip(source, all_words, t0, t1, out_path, ratio="16:9", workdir=None, crf=18):
    """t0/t1 are real source timestamps (word boundaries). Returns dict with duration/size."""
    L = LAYOUTS[ratio]
    out_path = Path(out_path); workdir = Path(workdir or out_path.parent)
    workdir.mkdir(parents=True, exist_ok=True)
    stem = out_path.stem
    ass, tmp = workdir / f"{stem}.ass", workdir / f"{stem}-tmp.mkv"
    words = clip_words(all_words, t0, t1)
    dur = t1 - t0
    write_ass(ass, phrases_1to3(words, L), dur, L)
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", str(source),
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
         "-pix_fmt", "yuv420p", "-avoid_negative_ts", "make_zero", str(tmp)])
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(tmp), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       check=True, capture_output=True, text=True)
    m = re.search(r"\{[^{}]*input_i[^{}]*\}", p.stderr, re.S)
    meas = json.loads(m.group(0))
    ln = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:measured_LRA={meas['input_lra']}"
          f":measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    q = lambda s: str(s).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    sub = f"subtitles='{q(ass)}':fontsdir='{q(FONTS)}'"
    sw, sh, _ = probe(tmp)
    if abs(sw / sh - L.W / L.H) < 0.01:
        graph = f"[0:v]scale={L.W}:{L.H},setsar=1,{sub}[v]"
    else:  # blurred fill + centered fit (no cropping of the speaker)
        graph = (f"[0:v]split[a][b];[a]scale={L.W}:{L.H}:force_original_aspect_ratio=increase,crop={L.W}:{L.H},boxblur=30:5,eq=brightness=-0.12[bg];"
                 f"[b]scale={L.W}:{L.H}:force_original_aspect_ratio=decrease,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,{sub}[v]")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp), "-filter_complex", graph, "-map", "[v]", "-map", "0:a",
         "-af", ln, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out_path)])
    tmp.unlink(missing_ok=True)
    return {"path": str(out_path), "duration": probe(out_path)[2], "size": out_path.stat().st_size}
