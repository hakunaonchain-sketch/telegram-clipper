"""source video -> transcript -> picked moments -> rendered clips + X captions. emit(kind, **kw) reports progress."""
import argparse, json, re, shutil, subprocess, sys, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import transcribe as T, pick as P, render as R, captions as C, hooks as H, track, trim as TR, transcript as TS

def hms(t):
    t = int(round(t)); return f"{t//3600}:{t%3600//60:02d}:{t%60:02d}"

def parse_time(s):
    parts = [float(x) for x in s.split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))

# option keys that end a free-text value (speaker=..., show=...)
_KEYS = r"(?:clips?|n|from|to|speaker|show|len|length|trim|badge)\s*[=:]"
_FLAGS = r"(?:raw|nocaps?|no-caps?|story|strict|badge|vertical|tiktok|shorts|reels)\b"

def parse_options(text):
    """'<link> speaker=Simu Liu @SimuLiu show=@KinoTv clips=2 len=long from=21:30 to=28:30 badge' (default: the @Yonann X system: raw 16:9, 45-90 s)
    Flags: `vertical` (or `tiktok`/`shorts`/`9:16`) = also make the captioned 9:16 for TikTok/Shorts (legacy platform-smart pipeline, under 60 s);
    `story` = 60-150 s raw 16:9; `raw`/`nocap` = legacy raw mode (both ratios, dead air cut); `badge` = small @hakuna_clips watermark."""
    o = {"ratio": "16:9", "n": 4, "speaker": "Speaker", "show": "", "from": None, "to": None, "len": None, "trim": True, "raw": False, "badge": False, "story": False, "vertical": False}
    if re.search(r"\b9\s*:\s*16\b", text): o["ratio"] = "9:16"
    if o["ratio"] == "9:16" or re.search(r"\b(vertical|tiktok|tik-tok|shorts|reels)\b", text, re.I): o["vertical"] = True   # explicit request for the TikTok/Shorts version
    if m := re.search(r"\b(?:clips?|n)\s*[=:]\s*(\d)", text, re.I): o["n"] = max(1, min(5, int(m.group(1))))
    if m := re.search(rf"speaker\s*[=:]\s*(.+?)(?=\s+{_KEYS}|\s+{_FLAGS}|\s+9\s*:\s*16|\s+16\s*:\s*9|$)", text, re.I | re.S): o["speaker"] = m.group(1).strip().strip("\"'") or "Speaker"
    if m := re.search(rf"\bshow\s*[=:]\s*(.+?)(?=\s+{_KEYS}|\s+{_FLAGS}|\s+9\s*:\s*16|\s+16\s*:\s*9|$)", text, re.I | re.S): o["show"] = m.group(1).strip().strip("\"'")
    if m := re.search(r"\b(?:len|length)\s*[=:]\s*(short|medium|long)\b", text, re.I): o["len"] = m.group(1).lower()
    if re.search(r"\btrim\s*[=:]\s*(off|no|false|0)\b", text, re.I): o["trim"] = False
    if re.search(r"\b(?:raw|nocaps?|no-caps?)\b", text, re.I): o["raw"] = True          # LEGACY raw mode: both ratios, no captions, dead air cut, transcript sent as text
    if re.search(r"\bbadge\b(?!\s*[=:]\s*(?:off|no|false|0)\b)", text, re.I): o["badge"] = True   # keep the small @hakuna_clips badge
    if re.search(r"\bstory\b", text, re.I): o["story"] = True; o["len"] = "story"; o["raw"] = False   # long raw 16:9 story clip for X only (60-150 s)
    for k in ("from", "to"):
        if m := re.search(rf"\b{k}\s*[=:]\s*([\d:.]+)", text, re.I): o[k] = parse_time(m.group(1))
    return o

def is_x_mode(opts):
    """Default pipeline = the @Yonann X system. Legacy platform-smart (9:16 + 16:9) only when the 9:16 / `vertical` flag or legacy `raw` is given."""
    return not (opts.get("vertical") or opts.get("raw"))

def _load(source, opts, outdir, emit):
    """Optional from/to section cut, then transcription. -> (work dir, source, time offset, words, lines)"""
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    work = outdir / "work"; work.mkdir(exist_ok=True)
    offset = 0.0
    if opts["from"] is not None or opts["to"] is not None:
        a, b = opts["from"] or 0.0, opts["to"]
        cut = work / "section.mp4"
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(a)] + (["-t", str(b - a)] if b else []) + ["-i", str(source), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(cut)]
        subprocess.run(cmd, check=True); source, offset = cut, a
    emit("status", text="Transcribing…")
    words, engine = T.transcribe(source, work)
    lines = T.make_lines(words)
    emit("status", text=f"Transcribed {hms(words[-1]['end'])} of speech ({len(words)} words, {engine}). Picking moments…")
    return work, source, offset, words, lines

def run_x(source, opts, outdir, emit):
    """@Yonann X system: moments scored on the 100-point rubric (hooks.y_signals), cut as RAW 16:9 (nothing burned in, no pause chopping, natural speech pacing, -13 LUFS),
    each with its X caption ('<Speaker> says <claim>' + 3-4 verified exact quotes) and the 'ft.' credit self-reply."""
    outdir = Path(outdir)
    work, source, offset, words, lines = _load(source, opts, outdir, emit)
    story = bool(opts.get("story"))
    picks, method = P.pick_x(lines, opts["n"], opts["speaker"], words, opts.get("len"))
    if not picks:
        emit("error", text=f"No moment scored {H.Y_MIN_SCORE}+/100 on the @Yonann rubric, so I sent nothing rather than a weak clip ({method}). "
                           "Try another episode, narrow it with from=20:00 to=45:00, or relax len=.")
        return []
    emit("status", text=f"Picked {len(picks)} moment(s) using {method}. Rendering raw 16:9…")
    results = []; cap_s = (P.STORY_MAX_S if story else P.Y_CAP)
    for k, p in enumerate(picks, 1):
        prev_end = words[p["i0"] - 1]["end"] if p["i0"] > 0 else 0.0
        t0 = max(0.0, min(p["t0"], max(prev_end + 0.03, p["t0"] - 0.12)))                      # ~120 ms of breath before the first word, never into the previous word
        nxt = words[p["i1"] + 1]["start"] if p["i1"] + 1 < len(words) else p["t1"] + 0.3
        t1 = min(max(p["t1"] + 0.05, min(p["t1"] + 0.15, nxt - 0.03)), t0 + cap_s + 1.0)      # ~150 ms after the last word, never into the next one
        stem = f"clip{k}-{p['category']}"
        try: crop = R.detect_content(source, t0, t1)   # baked-in black bars are cropped away first
        except Exception as e: crop = None; print(f"bar detection failed: {str(e)[-120:]}", file=sys.stderr, flush=True)
        tmp, ln = R.prepare_cut(source, t0, t1, work, stem, cuts=None, voice=False, crop=crop, fade=0.012, lufs=R.X_LUFS)   # one plain cut + loudness normalisation, nothing else
        try:
            out = outdir / f"{stem}-X-16x9-raw.mp4"
            kw = dict(speaker=opts["speaker"], plan={"mode": "full", "info": "X: raw source window, nothing cut or added"}, raw=True, badge=bool(opts.get("badge")))
            info = R.render_ratio(tmp, ln, words, t0, t1, out, "16:9", work, **kw)
            for crf in (26, 30):   # Telegram's 50 MB bot upload limit
                if info["size"] > 48 * 1024 * 1024: info = R.render_ratio(tmp, ln, words, t0, t1, out, "16:9", work, crf=crf, **kw)
            cap = C.yonann_caption(opts["speaker"], opts.get("show", ""), p["hook"], words, p["i0"], p["i1"])
            transcript = TS.format_transcript(TS.kept_words(words, t0, t1))
            (outdir / f"{stem}-transcript.txt").write_text(transcript + "\n")
            w, h, _ = R.probe(out)
            res = {"yonann": True, "n": k, "category": p["category"], "start": hms(t0 + offset), "end": hms(t1 + offset), "duration": info["duration"], "path": str(out), "size": info["size"],
                   "ratio": "16:9", "width": w, "height": h, "lufs": R.measure_lufs(out), "x_caption": cap["caption"], "credit": cap["credit"], "quotes": cap["quotes"], "hook": cap["hook"],
                   "hook_source": cap["hook_source"], "warnings": cap["warnings"], "y": p["y"], "total": p["y"]["total"], "parts": p["y"]["parts"], "opening": p["opening"],
                   "reason": "; ".join(p["y"]["why"][:3] + [f"flag: {x}" for x in p["y"]["flags"]]) or "no strong signals", "story": story, "x_raw": True, "last": True, "raw": True,
                   "transcript": transcript, "framing": info["framing"]}
            results.append(res); emit("clip", **res)
        finally:
            tmp.unlink(missing_ok=True)
    def ypart(r): return " · ".join(f"{n} {r['parts'][n]}/{H.Y_MAX[n]}" for n in H.Y_MAX)
    (outdir / "captions.md").write_text("\n\n---\n\n".join(
        f"Clip {r['n']} — 16:9 raw — {r['category']} — source {r['start']}–{r['end']} ({r['duration']:.1f}s, {r['width']}x{r['height']}, {r['lufs']} LUFS)\n@Yonann score {r['total']}/100 ({r['y']['verdict']}): {ypart(r)}\n"
        f"Why: {r['reason']}\nOpens: \"{r['opening']}\"\n\nX caption:\n{r['x_caption']}\n\nSelf-reply (credit):\n{r['credit']}" for r in results))
    shutil.rmtree(work, ignore_errors=True)
    return results

def run(source, opts, outdir, emit):
    if is_x_mode(opts): return run_x(source, opts, outdir, emit)   # default: the @Yonann X system
    # legacy platform-smart pipeline (9:16 captioned + 16:9 raw), only for vertical / 9:16 / raw requests
    outdir = Path(outdir)
    raw = bool(opts.get("raw")); story = bool(opts.get("story"))
    work, source, offset, words, lines = _load(source, opts, outdir, emit)
    picks, method = P.pick(lines, opts["n"], opts["speaker"], words, opts.get("len"), hooks=not raw)
    if not picks:
        emit("error", text="I couldn't find a moment of " + ("60 to 150 seconds" if story else "12 to 58 seconds") + " that opens on a clean, standalone hook sentence and ends on its payoff."); return []
    emit("status", text=f"Picked {len(picks)} moment(s) using {method}. Rendering…")
    results = []
    for k, p in enumerate(picks, 1):
        # word-level cut: start just before the hook word, end just after the last word, never clipping into a neighbouring word
        prev_end = words[p["i0"] - 1]["end"] if p["i0"] > 0 else 0.0
        t0 = max(0.0, min(p["t0"], max(prev_end + 0.03, p["t0"] - (0.12 if raw else 0.08))))
        nxt = words[p["i1"] + 1]["start"] if p["i1"] + 1 < len(words) else p["t1"] + 0.3
        t1 = min(max(p["t1"] + 0.05, min(p["t1"] + (0.15 if raw else 0.25), nxt - 0.03)), t0 + (P.STORY_MAX_S - 0.5 if story else 59.5))
        stem = f"clip{k}-{p['category']}"
        names = [x.strip() for x in re.split(r"\s*(?:&|\+|/)\s*", opts["speaker"]) if x.strip()]   # speaker=Host & Guest -> name tags in the split layout
        names = names if len(names) == 2 and not raw else None
        cuts = []
        if story: pass   # raw story clip for X: the source window as spoken, nothing cut
        elif raw:   # dead air and filler out, cuts only between words in measured silence, 120 ms of breath room kept, 30 ms audio fades at every join
            try: cuts = TR.plan_cuts_raw(words, t0, t1, TR.silences(source, t0, t1))
            except Exception as e: print(f"raw cut planning failed, no cuts: {str(e)[-200:]}", file=sys.stderr, flush=True)
        elif opts.get("trim", True):   # gentle pause removal: only where the words have a gap AND the audio is really quiet
            try: cuts = TR.plan_cuts(words, t0, t1, TR.silences(source, t0, t1))
            except Exception as e: print(f"pause detection failed, no trimming: {str(e)[-200:]}", file=sys.stderr, flush=True)
        applied = {}
        try: crop = R.detect_content(source, t0, t1)   # baked-in bars/padding around the picture are cropped away first
        except Exception as e: crop = None; print(f"bar detection failed: {str(e)[-120:]}", file=sys.stderr, flush=True)
        # Platform-smart output: X gets the untouched 16:9 source window on its own cut (no pause/filler cuts, no captions, no badge, no overlay);
        # TikTok/Shorts gets the tight 9:16 (pauses trimmed, captions). `story` = X only. Legacy `raw` keeps both ratios on the one trimmed cut.
        x_split = not raw
        tmp = ln = xtmp = xln = None; cwords = None; cdur = xdur = t1 - t0; removed = 0.0
        if not story:
            tmp, ln = R.prepare_cut(source, t0, t1, work, stem, cuts=cuts, info=applied, crop=crop, fade=0.03 if raw else 0.012)
            cuts = applied.get("cuts", [])
            cwords = TR.remap(words, t0, cuts) if cuts else None   # words on the trimmed timeline, so captions stay in sync
        if x_split:
            xtmp, xln = R.prepare_cut(source, t0, t1, work, stem + "-x", crop=crop, fade=0.012, info=(applied if story else {}))
        try:
            if tmp: cdur = R.probe(tmp)[2]; removed = sum(b - a for a, b in cuts)
            if xtmp: xdur = R.probe(xtmp)[2]
            xplan = {"mode": "full", "info": "X: raw source window, nothing cut or added"}
            plans = {"16:9": xplan} if story else dict(zip(('9:16', '16:9'), R.make_plans(tmp, cdur, p["headline"], names)))   # tracking runs on the trimmed cut, so the crop stays in sync   # never raises; centre crop / full frame on failure
            if x_split: plans["16:9"] = xplan
            cap = C.x_story_caption(p["hook"], opts["speaker"], p["quotes"])   # storytelling X caption: story hook + 2-4 exact quotes
            post = C.post_text(p["hook"], opts["speaker"], p["clip_text"], p["headline"] if p["title_score"] else None)
            transcript = TS.format_transcript(TS.kept_words(words, t0, t1, cuts)) if raw else ""
            if raw: (outdir / f"{stem}-transcript.txt").write_text(transcript + "\n")
            def do(ratio):
                is_x = ratio == "16:9" and x_split
                out = outdir / (f"{stem}-TikTok-9x16.mp4" if ratio == "9:16" else f"{stem}-X-16x9-raw.mp4" if is_x else f"{stem}-16x9.mp4")
                src_cut, src_ln, rw = (xtmp, xln, (words, t0, t1)) if is_x else (tmp, ln, (cwords, 0.0, cdur) if cwords else (words, t0, t1))   # (words, t0, t1) as render_ratio wants them
                kw = dict(speaker=opts["speaker"], plan=plans[ratio], raw=raw or is_x, badge=False if is_x else bool(opts.get("badge")))
                try:
                    info = R.render_ratio(src_cut, src_ln, *rw, out, ratio, work, **kw)
                    for crf in (26, 30):   # Telegram's 50 MB limit (long story clips)
                        if info["size"] > 48 * 1024 * 1024: info = R.render_ratio(src_cut, src_ln, *rw, out, ratio, work, crf=crf, **kw)
                except Exception as e:
                    print(f"render {ratio} failed: {(getattr(e, 'stderr', '') or str(e))[-600:]}", file=sys.stderr, flush=True)
                    if kw["plan"] and kw["plan"].get("mode") in ("tracked", "split"):   # tracked/split crop failed: redo with a centre crop / full frame
                        kw["plan"] = plans[ratio] = {"mode": "center" if ratio == "9:16" else "full", "keys": None, "info": "tracked render failed, used fallback"}
                        info = R.render_ratio(src_cut, src_ln, *rw, out, ratio, work, **kw)
                    else: raise
                return ratio, out, info
            ratios = ("16:9",) if story else ("9:16", "16:9")
            with ThreadPoolExecutor(max_workers=2) as ex:   # both outputs encode at the same time (ffmpeg runs as separate processes)
                done = dict((r, (o, i)) for r, o, i in ex.map(do, ratios))
            for ratio in ratios:
                out, info = done[ratio]
                opt = p["options"]; is_x = ratio == "16:9" and x_split
                res = {"n": k, "category": p["category"], "start": hms(t0 + offset), "end": hms(t1 + offset), "duration": info["duration"], "path": str(out),
                       "size": info["size"], "x_caption": cap, "post_text": post, "ai_hook": p["ai_hook"], "ratio": ratio, "framing": info["framing"], "tracking": plans[ratio].get("info", ""),
                       "headline": p["headline"], "title_score": p["title_score"], "options": opt, "runner_up": p["runner_up"], "runner_score": p["runner_score"],
                       "opening": p["opening"], "hook_score": p["hook_score"], "parts": p["parts"], "total": p["total"], "reason": p["reason"],
                       "source_len": t1 - t0, "trimmed": 0.0 if is_x else removed, "voice": bool(applied.get("voice")), "last": ratio == "16:9", "raw": raw, "transcript": transcript,
                       "x_raw": is_x, "story": story}
                results.append(res)
                emit("clip", **res)
        finally:
            for t in (tmp, xtmp):
                if t: t.unlink(missing_ok=True)
    def opts_txt(r): return "\n".join(f"  {i + 1}. {o['text']}  ({o['score']}/100, {o['type'].replace('_', ' ')})" for i, o in enumerate(r.get("options") or [{"text": r["headline"], "score": r["title_score"], "type": "plain_claim"}]))
    (outdir / "captions.md").write_text("\n\n---\n\n".join(
        f"Clip {r['n']} — {r['ratio']} — {r['category']} — source {r['start']}–{r['end']} ({r['duration']:.1f}s, framing: {r['framing']})\nScore {r['total']}/100 (hook {r['parts']['hook']}, payoff {r['parts']['payoff']}, standalone {r['parts']['standalone']}, finance {r['parts']['finance']}) — {r['reason']}\nLength {r['duration']:.1f}s (source {r['source_len']:.1f}s, {r['trimmed']:.1f}s of pauses removed) · voice clean-up {'on' if r['voice'] else 'off'}\nHook options (best first):\n{opts_txt(r)}\nOpens: \"{r['opening']}\"\n\nX caption:\n{r['x_caption']}\n\nTikTok/Shorts/Reels text:\n{r['post_text']}" for r in results))
    shutil.rmtree(work, ignore_errors=True)
    return results

if __name__ == "__main__":  # local test: python -m clipper.pipeline FILE [options as one string] --out DIR
    ap = argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("options", nargs="?", default=""); ap.add_argument("--out", default="out-test")
    a = ap.parse_args()
    def emit(kind, **kw):
        print(f"[{kind}]", kw.get("text") or json.dumps({k: v for k, v in kw.items() if k != 'x_caption'}), flush=True)
        if kind == "clip": print(kw["x_caption"], "\n", flush=True)
    run(a.file, parse_options(a.options), a.out, emit)
