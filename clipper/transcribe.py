"""Transcription with word timestamps. Groq whisper-large-v3-turbo (free tier) first, local faster-whisper as fallback.
Returns (words, lines): words = [{word,start,end}] absolute seconds from the real audio; lines = sentence-ish groups."""
import os, re, subprocess, sys, time
from pathlib import Path
import requests
from concurrent.futures import ThreadPoolExecutor

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
CHUNK_S = 600  # 10 min mp3 @32k ~2.4 MB, far under the 25 MB free-tier upload limit

def log(*a): print(*a, file=sys.stderr, flush=True)

def extract_audio(src, wav):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], check=True)
    return wav

def _attach_punct(words, segments):
    """Groq word entries carry no punctuation; copy it from the segment text when token counts line up."""
    for seg in segments:
        sw = [w for w in words if seg["start"] - 0.05 <= w["start"] < seg["end"] + 0.05 and not w.get("_done")]
        toks = seg["text"].split()
        if len(toks) == len(sw):
            for w, t in zip(sw, toks): w["word"] = t; w["_done"] = True
        elif sw:
            m = re.search(r"[.?!,]+$", seg["text"].strip())
            if m and not sw[-1]["word"].endswith(m.group(0)[-1]): sw[-1]["word"] += m.group(0)
            for w in sw: w["_done"] = True
    for w in words: w.pop("_done", None)

GROQ_ASR = [m.strip() for m in os.environ.get("GROQ_WHISPER_MODELS", "whisper-large-v3-turbo,whisper-large-v3").split(",") if m.strip()]
LONG_CHUNK_S = 1500   # 25 min mp3 @32k ~6 MB (free-tier upload limit 25 MB); fewer requests against the 100/day request cap

def _dur(path): return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], text=True))

def _mp3(wav, i, off, length):
    mp3 = Path(str(wav)).with_suffix(f".{i}.mp3")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(off), "-t", str(length), "-i", str(wav), "-ac", "1", "-b:a", "32k", str(mp3)], check=True)
    return mp3

def _groq_chunk(mp3, off, key, model):
    with open(mp3, "rb") as f:
        r = requests.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, files={"file": f},
                          data=[("model", model), ("response_format", "verbose_json"), ("timestamp_granularities[]", "word"),
                                ("timestamp_granularities[]", "segment"), ("temperature", "0")], timeout=300)
    if r.status_code != 200:
        wait = None
        try: wait = float(r.headers.get("retry-after") or 0) or None
        except Exception: pass
        raise RuntimeError(f"{model}: HTTP {r.status_code}" + (f" retry-after {wait:.0f}s" if wait else ""))
    j = r.json()
    cw = [{"word": w["word"].strip(), "start": w["start"] + off, "end": w["end"] + off} for w in j.get("words", [])]
    segs = [{"start": s["start"] + off, "end": s["end"] + off, "text": s["text"].strip()} for s in j.get("segments", [])]
    _attach_punct(cw, segs)
    return cw

GEMINI_ASR = [m.strip() for m in os.environ.get("GEMINI_ASR_MODELS", "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-flash-latest").split(",") if m.strip()]
ASR_PROMPT = ("Transcribe this audio verbatim in English: every word exactly as spoken, including repeated words and fillers, with normal punctuation. "
              "Split it into short segments of one sentence or phrase (at most about 12 words). Times are seconds from the start of this audio file. "
              'Return only JSON: {"segments":[{"start":0.0,"end":0.0,"text":""}]}')

def gemini_keys():
    return [k for k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_API_KEY_2")) if k]

def _gemini_chunk(mp3, off, length):
    """Fallback when Groq's free audio cap is used up: Gemini gives sentence-level times; word times are spread across each segment by length.
    Cuts stay safe because they only happen where ffmpeg hears real silence."""
    import base64, json as _j
    data = base64.b64encode(Path(mp3).read_bytes()).decode()
    last = "no Gemini key"
    for key in gemini_keys():
        for m in [x for x in GEMINI_ASR for _ in (0, 1)]:          # each model twice: 503 "high demand" is usually momentary
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", params={"key": key}, timeout=(10, 150),
                                  json={"contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "audio/mp3", "data": data}}, {"text": ASR_PROMPT}]}],
                                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0, "maxOutputTokens": 32000}})
                if r.status_code != 200:
                    last = f"{m}: HTTP {r.status_code}"; time.sleep(3 if r.status_code in (429, 500, 503) else 0); continue
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                segs = _j.loads(re.search(r"\{.*\}", txt, re.S).group(0)).get("segments", [])
            except Exception as e:
                last = f"{m}: {repr(e)[:80]}"; continue
            words = []
            for sg in segs:
                try: a, b, t = float(sg["start"]), float(sg["end"]), str(sg["text"]).split()
                except Exception: continue
                if not t or b <= a or a > length + 5: continue
                tot = sum(len(w) + 1 for w in t); x = a
                for w in t:
                    d = (b - a) * (len(w) + 1) / tot
                    words.append({"word": w, "start": off + x, "end": off + x + d * 0.92}); x += d
            if len(words) > 5 and (length < 20 or words[-1]["end"] - off >= 0.8 * length - 8): return words
            last = f"{m}: transcript stopped early" if len(words) > 5 else f"{m}: empty transcript"
    raise RuntimeError(last)

def groq_transcribe(wav, key, deadline_s=None):
    """Long audio: 25-min chunks spread over both Groq Whisper models (each has its own free hourly audio cap), all at once.
    A chunk Groq refuses goes to the other model, then to Gemini audio (2-min pieces in parallel), then to local whisper for that chunk only."""
    dur = _dur(wav)
    size = CHUNK_S if dur <= 2 * CHUNK_S else LONG_CHUNK_S
    offs = list(range(0, int(dur) + 1, size))
    engines = set()
    def chunk(i, off):
        length = min(size, dur - off)
        if length < 0.5: return []
        mp3 = _mp3(wav, i, off, length)
        if mp3.stat().st_size < 2000: mp3.unlink(missing_ok=True); return []
        errs = []
        try:
            order = GROQ_ASR[i % len(GROQ_ASR):] + GROQ_ASR[:i % len(GROQ_ASR)]
            for rnd in range(2):
                for m in order:
                    try:
                        w = _groq_chunk(mp3, off, key, m); engines.add(m); return w
                    except Exception as e:
                        errs.append(str(e))
                        mm = re.search(r"retry-after (\d+)s", str(e))
                        if rnd == 0 and mm and int(mm.group(1)) <= 20: time.sleep(int(mm.group(1)) + 1)
                if rnd == 0 and not any("429" in e for e in errs): time.sleep(5)
            log(f"Groq refused chunk {i} ({'; '.join(errs)[-200:]}), trying Gemini audio")
            pieces = list(range(0, int(length) + 1, 120))
            def piece(k_off):
                k, po = k_off; pl = min(120, length - po)
                if pl < 0.5: return []
                pm = _mp3(wav, f"{i}g{k}", off + po, pl)
                try: return _gemini_chunk(pm, off + po, pl)
                finally: pm.unlink(missing_ok=True)
            try:
                with ThreadPoolExecutor(max_workers=8) as ex2:
                    w = [x for part in ex2.map(piece, enumerate(pieces)) for x in part]
                engines.add("gemini-audio"); return w
            except Exception as e:
                log(f"Gemini audio failed for chunk {i} ({repr(e)[:120]}), using local whisper for this chunk")
            seg = Path(str(wav)).with_suffix(f".{i}.wav")
            subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(off), "-t", str(length), "-i", str(wav), "-c:a", "pcm_s16le", str(seg)], check=True)
            try: w = local_transcribe(seg)
            finally: seg.unlink(missing_ok=True)
            engines.add("faster-whisper")
            return [{"word": x["word"], "start": x["start"] + off, "end": x["end"] + off} for x in w]
        finally:
            mp3.unlink(missing_ok=True)
    with ThreadPoolExecutor(max_workers=4) as ex:   # chunks run at the same time; results are joined in order
        words = [w for part in ex.map(lambda t: chunk(*t), enumerate(offs)) for w in part]
    if not words: raise RuntimeError("no words transcribed")
    groq_transcribe.engines = sorted(engines)
    return words

def local_transcribe(wav):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "faster-whisper"], check=True)
        from faster_whisper import WhisperModel
    model = WhisperModel(os.environ.get("WHISPER_MODEL", "small.en"), device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    import wave, numpy as np  # decode the 16k mono wav ourselves (avoids PyAV version issues)
    with wave.open(str(wav), "rb") as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = model.transcribe(audio, language=os.environ.get("WHISPER_LANG", "en"), word_timestamps=True, beam_size=1,
                               vad_filter=True, vad_parameters=dict(min_silence_duration_ms=400), condition_on_previous_text=False, temperature=0.0)
    words = []
    for s in segs:
        for w in (s.words or []):
            words.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    if not words: raise RuntimeError("no speech found")
    return words

def transcribe(src, workdir):
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    wav = extract_audio(src, workdir / "audio.wav")
    key = os.environ.get("GROQ_API_KEY")
    engine = "faster-whisper"
    words = None
    if key and os.environ.get("FORCE_LOCAL_WHISPER") != "1":
        try:
            words = groq_transcribe(wav, key); engine = "+".join(getattr(groq_transcribe, "engines", [])) or "groq"
        except Exception as e:
            log("Groq transcription failed, using local whisper:", repr(e)[:200])
    if words is None:
        words = local_transcribe(wav)
    words = [w for w in words if w["word"]]
    words.sort(key=lambda w: w["start"])
    return words, engine

def make_lines(words, max_words=28, gap=0.8):
    lines, cur = [], []
    def flush():
        if cur:
            lines.append({"id": len(lines), "start": cur[0]["start"], "end": cur[-1]["end"], "text": " ".join(w["word"] for w in cur).replace(" ,", ",").replace(" -", "-").strip(), "i0": cur[0]["_i"], "i1": cur[-1]["_i"]})
            cur.clear()
    for i, w in enumerate(words):
        w = dict(w, _i=i)
        if cur and w["start"] - cur[-1]["end"] > gap: flush()
        cur.append(w)
        if re.search(r"[.?!]$", w["word"]) or len(cur) >= max_words: flush()
    flush()
    return lines
