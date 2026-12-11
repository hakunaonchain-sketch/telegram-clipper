"""LEGACY platform-smart output (now opt-in with `vertical` / 9:16): raw 16:9 for X (no captions/badge/overlay/cuts) + captioned 9:16 for TikTok/Shorts, X storytelling caption, `story` mode, /help and Telegram labels.
Offline: transcription and picking are stubbed; ffmpeg renders for real. Run: python scripts/test_platform.py"""
import sys, os, json, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RUNNER_TEMP"] = tempfile.mkdtemp()
from pathlib import Path
from clipper import pipeline as PL, captions as C, pick as P, render as R, bot, tg, download

o = PL.parse_options("speaker=Bob story clips=2"); assert o["story"] and o["len"] == "story" and o["n"] == 2 and not o["raw"] and o["speaker"] == "Bob", o
d = PL.parse_options("clips=3 9:16"); assert not d["story"] and d["len"] is None and not d["raw"]
assert not PL.parse_options("speaker=Storyteller")["story"] and PL.parse_options("raw")["raw"] and not PL.parse_options("raw")["story"]
assert P.cap_for("story") == P.STORY_MAX_S > 150 and P.cap_for(None) == P.MAX_S == 58.0 and P.LENGTHS["story"] == (60.0, 150.0)

# X storytelling caption: hook first, 2-4 exact quotes with speaker labels, no bait; a cliche/question/hashtag hook is replaced
q = ['I put it all on one trade.', 'I lost 90 percent in a week.', 'My wife did not know for a month.', 'I never told anyone how close I came.', 'extra fifth']
x = C.x_story_caption("Trader Bob reveals he lost 90% of his savings in a week and hid it from his wife.", "Bob", q)
parts = x.split("\n\n"); assert parts[0].startswith("Trader Bob") and len(parts) == 5 and all(p.startswith('Bob: "') and p.endswith('"') for p in parts[1:]), x
assert 'extra fifth' not in x
for bad in ("This shocking secret will change your trading!", "Why did he lose it all?", "Follow for more #trading"):
    assert C.x_story_caption(bad, "Bob", q[:2]).startswith("Bob, in their own words:"), bad
# _pick_quotes: 2-4 verbatim lines
L = [{"text": f"This is sentence number {i} of the story, in full."} for i in range(8)]
qs = P._pick_quotes(L, {"a": 0, "b": 7, "quote_lines": []}); assert 2 <= len(qs) <= 4 and all(t in [l["text"] for l in L] for t in qs), qs
assert len(P._pick_quotes(L, {"a": 0, "b": 7, "quote_lines": [1, 2, 3, 4, 5]})) == 4 and len(P._pick_quotes(L, {"a": 0, "b": 7, "quote_lines": [2]})) >= 2
# finance-focused story lens in the moment prompt
assert "ALWAYS FINANCE" in P.PROMPT and "confessions" in P.PROMPT and "vague question openers" in P.PROMPT and "COMPLETE ARC" in P.PROMPT
h = bot.HELP; assert "RAW 16:9" in h and "vertical" in h and "story" in h and "60-150 s" in h and "@Yonann" in h

tmp = Path(tempfile.mkdtemp())
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=40:r=15", "-f", "lavfi", "-i", "sine=f=300:d=40,volume=enable='between(t,5,6.4)+between(t,21.5,22.9)':volume=0", "-shortest", "-pix_fmt", "yuv420p", str(tmp / "s.mp4")], check=True)
words = []
for i in range(70):
    t = i * 0.5 + (1.5 if i >= 10 else 0) + (1.5 if i >= 40 else 0)
    words.append({"word": f"w{i}" + ("." if i % 10 == 9 else ""), "start": t, "end": t + 0.4})
lines = [{"id": k, "start": words[k * 10]["start"], "end": words[k * 10 + 9]["end"], "text": " ".join(w["word"] for w in words[k * 10:k * 10 + 10]), "i0": k * 10, "i1": k * 10 + 9} for k in range(7)]
def cand(a, b):
    return {"t0": words[a * 10]["start"], "t1": words[b * 10 + 9]["end"], "category": "educative", "hook": "Bob lost $10 billion and kept going.", "ai_hook": True, "quotes": [lines[a]["text"], lines[b]["text"]],
            "clip_text": " ".join(l["text"] for l in lines[a:b + 1]), "i0": a * 10, "i1": b * 10 + 9, "headline": "Bob lost $10 billion", "title_score": 80,
            "options": [{"text": "Bob lost $10 billion", "score": 80, "type": "stakes"}], "runner_up": "", "runner_score": 0, "opening": "Bob lost $10 billion in a week.", "hook_score": 80, "total": 80,
            "reason": "stub", "parts": {"hook": 80, "payoff": 80, "standalone": 80, "finance": 80}}
PL.T.transcribe = lambda src, work: (words, "stub"); PL.T.make_lines = lambda w: lines
filters = {}; real = R.render_ratio
def spy(tmpcut, ln, aw, t0, t1, out, ratio, workdir, **kw):
    info = real(tmpcut, ln, aw, t0, t1, out, ratio, workdir, **kw)
    filters[Path(out).name] = ((Path(workdir) / f"{Path(out).stem}.filter").read_text(), kw.get("raw"), kw.get("badge")); return info
PL.R.render_ratio = spy
def run(opts_text, last_line):
    PL.P.pick = lambda *a, **k: ([cand(0, last_line)], "stub")
    got = []
    res = PL.run(tmp / "s.mp4", PL.parse_options(opts_text), tmp / f"o{len(filters)}", lambda kind, **kw: got.append(kw) if kind == "clip" else None)
    return res

filters.clear(); res = run("clips=1 speaker=Bob vertical", 3)
by = {r["ratio"]: r for r in res}; assert set(by) == {"9:16", "16:9"} and by["16:9"]["x_raw"] and not by["9:16"]["x_raw"]
xf = [n for n in filters if "X-16x9-raw" in n][0]; tf = [n for n in filters if "TikTok-9x16" in n][0]
g, raw, badge = filters[xf]; assert raw and not badge and "subtitles" not in g and "overlay" not in g, g
g9, raw9, badge9 = filters[tf]; assert not raw9 and "subtitles" in g9 and "overlay" in g9, g9
assert abs(by["16:9"]["duration"] - by["16:9"]["source_len"]) < 0.6 and by["9:16"]["duration"] < by["16:9"]["duration"] - 1.0, (by["16:9"]["duration"], by["9:16"]["duration"])   # X keeps pauses, 9:16 trims
assert by["16:9"]["trimmed"] == 0 and by["9:16"]["trimmed"] > 1 and by["16:9"]["duration"] < 60
assert by["16:9"]["x_caption"].startswith("Bob lost $10 billion and kept going.") and by["16:9"]["x_caption"].count('Bob: "') == 2

# Telegram labels, caption order and the Done line (bot.process with stubs)
calls = []
tg.send_video = lambda chat, path, cap, *a: calls.append(("video", Path(path).name, cap)) or {"ok": True}
tg.send_message = lambda chat, text: calls.append(("msg", text)); tg.send_document = lambda *a, **k: {"ok": True}
download.fetch = lambda url, work: tmp / "s.mp4"
def process(text, ln):
    PL.P.pick = lambda *a, **k: ([cand(0, ln)], "stub"); calls.clear()
    bot.JOBS.write_text(json.dumps([{"chat_id": 1, "text": text, "file_id": None}])); bot.process()
process("https://x clips=1 speaker=Bob vertical", 3)
v = [c for c in calls if c[0] == "video"]; assert len(v) == 2 and "FOR TIKTOK / SHORTS" in v[0][2] and "FOR X" in v[1][2] and "RAW, no captions, no overlay" in v[1][2], v
msgs = [c[1] for c in calls if c[0] == "msg"]
assert any(m.startswith("Clip 1 X caption (post with the 16:9 RAW file)") for m in msgs) and any("post with the 9:16 captioned file" in m for m in msgs) and any(m.startswith("Done. 1 clip(s), each as a 16:9 RAW file for X") for m in msgs), msgs

# story mode: one raw 16:9 file, no 9:16, nothing cut, no TikTok text
filters.clear(); process("https://x story vertical clips=1 speaker=Bob", 6)
v = [c for c in calls if c[0] == "video"]; assert len(v) == 1 and "FOR X" in v[0][2] and "STORY" in v[0][2], v
assert len(filters) == 1; g, raw, badge = list(filters.values())[0]; assert raw and not badge and "subtitles" not in g and "overlay" not in g
msgs = [c[1] for c in calls if c[0] == "msg"]; assert any("X caption" in m for m in msgs) and not any("TikTok / Shorts / Reels text" in m for m in msgs) and any("story clip(s) for X" in m for m in msgs), msgs
print("OK platform")
