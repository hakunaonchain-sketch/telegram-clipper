"""source video -> transcript -> the elite clipping brief (clipper/elite.py, brief text in clipper/brief_verbatim.md). 16:9 1920x1080 only. emit(kind, **kw) reports progress."""
import argparse, json, re, subprocess
from pathlib import Path
from . import transcribe as T, elite as E

def hms(t):
    t = int(round(t)); return f"{t//3600}:{t%3600//60:02d}:{t%60:02d}"

def parse_time(s):
    parts = [float(x) for x in s.split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))

def parse_options(text):
    """'<link> from=21:30 to=28:30'. No clip count (the brief: only exceptional moments), no vertical/square output (the brief: 16:9 only)."""
    o = {"from": None, "to": None, "vertical_asked": bool(re.search(r"\b(9\s*:\s*16|1\s*:\s*1|vertical|tiktok|shorts|reels|square)\b", text, re.I))}
    for k in ("from", "to"):
        if m := re.search(rf"\b{k}\s*[=:]\s*([\d:.]+)", text, re.I): o[k] = parse_time(m.group(1))
    for k in ("speaker", "show"):   # optional, for the X hook and credit self-reply: speaker="Jane Doe" show=@showhandle
        if m := re.search(rf"\b{k}\s*=\s*(\"[^\"]+\"|'[^']+'|\S+)", text, re.I): o[k] = m.group(1).strip("\"'")
    return o

def _load(source, opts, outdir, emit):
    """Optional from/to section, then transcription of the whole (section of the) episode. -> (work dir, source, time offset, words, lines)"""
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    work = outdir / "work"; work.mkdir(exist_ok=True)
    offset = 0.0
    from . import xstory
    opts["meta"] = xstory.load_meta(source)          # before any from/to cut renames the source
    if opts["from"] is not None or opts["to"] is not None:
        a, b = opts["from"] or 0.0, opts["to"]
        cut = work / "section.mp4"
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(a)] + (["-t", str(b - a)] if b else []) + ["-i", str(source), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(cut)]
        subprocess.run(cmd, check=True); source, offset = cut, a
    emit("status", text="Transcribing the whole episode first (the brief: analyse first, then select)…")
    words, engine = T.transcribe(source, work)
    if not words: raise RuntimeError("no speech found")
    emit("status", text=f"Transcribed {hms(words[-1]['end'])} of speech ({len(words)} words, {engine}). Studying the full transcript…")
    return work, source, offset, words, None

def run(source, opts, outdir, emit):
    if opts.get("vertical_asked"): emit("status", text="Your brief says every clip is 16:9 landscape 1920x1080, never 9:16 or 1:1, so I'm only making 16:9.")
    return E.run(source, opts, outdir, emit, _load)

if __name__ == "__main__":  # local test: python -m clipper.pipeline FILE [options] --out DIR
    ap = argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("options", nargs="?", default=""); ap.add_argument("--out", default="out-test")
    a = ap.parse_args()
    def emit(kind, **kw):
        if kind == "clip": print(kw["card"], "\n", kw["qc"], "\n", flush=True)
        elif kind == "rejected": print("[rejected]", json.dumps(kw.get("items")), flush=True)
        else: print(f"[{kind}]", kw.get("text"), flush=True)
    run(a.file, parse_options(a.options), a.out, emit)
