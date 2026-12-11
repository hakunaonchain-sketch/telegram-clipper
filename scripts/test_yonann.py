"""Offline tests of the @Yonann X clipping reset: 100-point scorer, host-setup rejection, 45-90 s window + len overrides, raw 16:9 render (no subtitles/banner/overlay/pause cuts,
-13 LUFS, 1920x1080), caption + `ft.` reply with verbatim quote verification, options and Telegram delivery.
Transcription and the AI picker are stubbed; ffmpeg renders for real. Run: python scripts/test_yonann.py"""
import sys, os, json, re, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RUNNER_TEMP"] = tempfile.mkdtemp()
from pathlib import Path
from clipper import pipeline as PL, captions as C, pick as P, render as R, hooks as H, bot, tg, download, transcribe

def build(sentences, gap=0.45, wps=2.8, t=0.0):
    words = []
    for s in sentences:
        for w in s.split():
            words.append({"word": w, "start": t, "end": t + 0.9 / wps}); t += 1 / wps
        t += gap
    return words

HOST = ["What sticks out to you about the life and legacy of Warren Buffett?",
        "He was generous, funny, articulate, and a wonderful person to be around.",
        "A lot of people really admire what he built over the years."]
STORY = [   # a complete finance story: claim -> stakes -> revelation -> turn -> punchline (about 68 s)
    "I'm afraid I'm going to die with ten million dollars in the bank that I never spent.",
    "I don't have kids, and my wife keeps telling me to enjoy it, but I just save every single dollar.",
    "In 2019 I sold my first company for $12 million and I told nobody, not even my own mother.",
    "I put all of it into one stock because a friend swore it could not go down.",
    "Within eleven months I lost seven million dollars and I was too ashamed to tell my wife.",
    "I sat in the car outside our house for two hours every night and pretended the market was fine.",
    "Then one night she opened the brokerage statement and she did not say a single word.",
    "She just looked at me and said, you could have told me, we would have figured it out together.",
    "That is when I realized the money was never the real problem, hiding it was the problem.",
    "I sold what was left of that stock the next morning and I bought us a small house by the sea.",
    "People tell me it was a terrible mistake, but it turned out to be the best decision I ever made.",
    "Now I spend it, and honestly I still have the boat to this day."]
TAIL = [f"We talked about other things for a while, sentence number {i} of the show." for i in range(6)]
SENTS = HOST + STORY + TAIL
words = build(SENTS)
lines = transcribe.make_lines(words)
story_line = next(l["id"] for l in lines if l["text"].startswith("I'm afraid"))
end_line = next(l["id"] for l in lines if l["text"].startswith("Now I spend it"))
dur = lines[end_line]["end"] - lines[story_line]["start"]; assert 55 < dur < 85, dur

# 1. rubric: concrete claim + stakes + revelation + punchline scores high; host set-up + generic praise scores as filler
hw = build(HOST)
strong = H.y_signals(words, lines[story_line]["i0"], lines[end_line]["i1"]); weak = H.y_signals(hw, 0, len(hw) - 1)
assert sum(H.Y_MAX.values()) == 100 and set(strong["parts"]) == set(H.Y_MAX), strong["parts"]
assert strong["total"] >= 80 and not strong["host_setup"], strong
assert weak["total"] < H.Y_MIN_SCORE and weak["host_setup"] and any("host" in f for f in weak["flags"]), weak
assert all(0 <= v <= H.Y_MAX[k] for k, v in strong["parts"].items())
assert H.is_host_setup("What sticks out to you about the life and legacy of Warren Buffett?") and H.is_host_setup("Welcome back to the show everybody.")
assert not H.is_host_setup("When I was twenty I lost it all.") and not H.is_host_setup("How much do you think I lost? Seven million dollars.")
parts, total = H.y_blend(strong, {"claim": 10, "stakes": 10, "revelation": 10, "contrarian": 0, "story": 10})
assert total <= 100 and parts["claim"] >= strong["parts"]["claim"] - 1 and H.y_verdict(80) == "strong" and H.y_verdict(30).startswith("filler")

# 2. picking: opens on the claim (never the host question), 45-90 s, ends on the punchline, nothing below the cut-off, len overrides
for mode, fake in (("llm", [{"start_line": 0, "end_line": end_line, "claim": 9, "stakes": 9, "revelation": 9, "contrarian": 3, "story": 9, "hook": "Guest says he lost $7 million and hid it from his wife"}]), ("heuristic", [])):
    P.llm_candidates = lambda l, n, s, *a, **k: (fake, "fake" if fake else None)
    res, method = P.pick_x(lines, 3, "Guest", words)
    assert res, (mode, method)
    r = res[0]; d = r["t1"] - r["t0"]
    assert lines[r["a"]]["text"].startswith(("I'm afraid", "In 2019")), (mode, lines[r["a"]]["text"])   # never the host question
    assert 45 <= d <= 90 and H.TERMINAL.search(lines[r["b"]]["text"]) and r["total"] >= H.Y_MIN_SCORE and "parts" in r["y"], (mode, d, r["total"])
    assert not H.is_host_setup(r["opening"]) and 0 <= (r["t0"] - lines[story_line]["start"]) < 20, r["opening"]
# only host talk + filler -> nothing is sent
P.llm_candidates = lambda *a, **k: ([{"start_line": 0, "end_line": 2, "claim": 8, "stakes": 8, "revelation": 8, "contrarian": 8, "story": 8}], "fake")
fl = build(HOST + TAIL * 6); fl_lines = transcribe.make_lines(fl)
res, method = P.pick_x(fl_lines, 3, "Guest", fl)
assert res == [] and ("cut-off" in method or "nothing valid" in method), (res, method)
assert P.y_window(None) == (45.0, 110.0, 110.0) and P.y_window("short")[1] <= 45 and P.y_window("long")[0] >= 70 and P.y_window("story")[0] == 60.0
P.llm_candidates = lambda *a, **k: ([], None)
res, _ = P.pick_x(lines, 3, "Guest", words, "short")   # short: 25-45 s
assert all(25 <= r["t1"] - r["t0"] <= 46 for r in res), [(r["t1"] - r["t0"]) for r in res]
res, _ = P.pick_x(lines, 3, "Guest", words, "long"); assert all(r["t1"] - r["t0"] >= 69 for r in res)
P.llm_candidates = lambda *a, **k: ([], None)
assert "{speaker} says" in P.Y_PROMPT and "NEVER start on the host's question" in P.Y_PROMPT and "punchline" in P.Y_PROMPT

# 3. captions: '<Speaker> says <claim>' + 3-4 exact quote blocks + ft. reply
i0, i1 = lines[story_line]["i0"], lines[end_line]["i1"]; ctext = " ".join(w["word"] for w in words[i0:i1 + 1])
cap = C.yonann_caption("Guest Name @GuestName", "@ShowPod", "Guest Name says he lost $7 million on one stock and hid it from his wife for eleven months", words, i0, i1)
first, _, body = cap["caption"].partition("\n\n")
assert cap["hook_source"] == "model" and first.startswith("Guest Name says ") and not first.endswith(".") and 60 <= len(first) <= 125 and "#" not in first, first
blocks = body.split("\n\n"); assert 3 <= len(blocks) <= 4 and all(b.startswith("“") and b.endswith("”") for b in blocks), blocks
assert all(C.verify_quote(b.strip("“”"), ctext) for b in blocks) and 420 <= cap["chars"] <= 700, cap["chars"]
assert cap["credit"] == "ft. @GuestName @ShowPod" and not cap["warnings"], cap
assert C.credit_reply("Owen Wilson", "@JimmyKimmelLive") == "ft. Owen Wilson | @JimmyKimmelLive" and C.credit_reply("", "") == "ft. @speaker @show" and C.credit_reply("Simu Liu @SimuLiu", "Kino Tv") == "ft. @SimuLiu | Kino Tv"
assert C.parse_speaker("Host & Guest Name") == ("Guest Name", "") and C.parse_speaker("@SimuLiu") == ("SimuLiu", "@SimuLiu") and C.parse_speaker("Speaker") == ("", "")
# bad model hooks are replaced by a verbatim fallback (never invented): wrong speaker, trailing period kept as text rule, invented number, hashtag, question, cliche
for bad in ("He says he lost $7 million", "Guest Name says he lost $9 million on one stock and hid it from his wife for a year", "Guest Name says he lost it all #money and hid it from his wife for eleven months",
            "Guest Name says why did he hide it from his wife for eleven months after losing seven million dollars?", "Guest Name says this shocking secret will change how you see losing money forever and ever"):
    c2 = C.yonann_caption("Guest Name", "", bad, words, i0, i1)
    assert c2["hook_source"] == "fallback" and c2["hook"].startswith("Guest Name says “") and C.verify_quote(c2["hook"].split("“")[1].rstrip("”"), ctext) and len(c2["hook"]) <= 125, c2["hook"]
# quote verification: an invented or reordered quote is rejected, exact runs (any case/punctuation) pass
assert C.verify_quote("I sold what was left of that stock the next morning", ctext) and C.verify_quote("i SOLD what was left of that stock, the next morning!", ctext)
assert not C.verify_quote("I sold everything the next morning", ctext) and not C.verify_quote("the next morning I sold what was left", ctext)
ok, rej = C.verify_quotes(["I put all of it into one stock", "I put none of it into one stock"], ctext); assert ok == ["I put all of it into one stock"] and len(rej) == 1
assert "[Speaker]" in C.yonann_caption("", "", "", words, i0, i1)["caption"] and any("speaker=Name" in w for w in C.yonann_caption("", "", "", words, i0, i1)["warnings"])

# 4. options: speaker/show parsing, X mode by default, vertical only when asked, len overrides keep working
o = PL.parse_options("speaker=Simu Liu @SimuLiu show=@KinoTv clips=2 len=long"); assert (o["speaker"], o["show"], o["n"], o["len"]) == ("Simu Liu @SimuLiu", "@KinoTv", 2, "long") and PL.is_x_mode(o) and not o["vertical"], o
o = PL.parse_options("show=Jimmy Kimmel Live speaker=Owen Wilson badge"); assert (o["speaker"], o["show"], o["badge"]) == ("Owen Wilson", "Jimmy Kimmel Live", True), o
assert PL.is_x_mode(PL.parse_options("")) and PL.is_x_mode(PL.parse_options("story clips=2")) and PL.parse_options("story")["len"] == "story"
for t in ("9:16", "vertical", "tiktok", "shorts speaker=Bob", "raw"): assert not PL.is_x_mode(PL.parse_options(t)), t
for ln_ in ("short", "medium", "long"): assert PL.parse_options(f"len={ln_}")["len"] == ln_

# 5. synthetic FFmpeg render through the default pipeline: raw 16:9, 1920x1080, no subtitles/overlay/pause cuts, -13 LUFS, valid audio
tmp = Path(tempfile.mkdtemp()); total = words[-1]["end"] + 2
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1280x720:d={total:.1f}:r=15", "-f", "lavfi", "-i", f"sine=f=300:d={total:.1f},volume=-24dB", "-shortest", "-pix_fmt", "yuv420p", str(tmp / "s.mp4")], check=True)
PL.T.transcribe = lambda src, work: (words, "stub"); P.llm_candidates = lambda *a, **k: ([], None)
graphs = {}; real = R.render_ratio
def spy(tmpcut, ln, aw, t0, t1, out, ratio, workdir, **kw):
    info = real(tmpcut, ln, aw, t0, t1, out, ratio, workdir, **kw)
    graphs[Path(out).name] = ((Path(workdir) / f"{Path(out).stem}.filter").read_text(), kw.get("raw"), kw.get("badge"), ln); return info
PL.R.render_ratio = spy
got = []; res = PL.run(tmp / "s.mp4", PL.parse_options("clips=1 speaker=Guest Name @GuestName show=@ShowPod"), tmp / "o1", lambda kind, **kw: got.append((kind, kw)))
assert len(res) == 1 and [k for k, _ in got].count("clip") == 1, got
r = res[0]; g, raw, badge, ln = graphs[Path(r["path"]).name]
assert r["yonann"] and raw and not badge and "subtitles" not in g and "overlay" not in g and "trim=" not in g and "concat" not in g, g
assert "loudnorm=I=-13" in ln and abs(R.X_LUFS + 13) < 1e-9
pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", r["path"]], capture_output=True, text=True, check=True).stdout)["streams"]
v = [s for s in pr if s["codec_type"] == "video"][0]; a = [s for s in pr if s["codec_type"] == "audio"]
assert (v["width"], v["height"]) == (1920, 1080) and a and a[0]["codec_name"] == "aac" and not [s for s in pr if s["codec_type"] == "subtitle"], pr
assert 45 <= r["duration"] <= 90 and abs(r["duration"] - (R.probe(r["path"])[2])) < 0.1 and r["total"] >= H.Y_MIN_SCORE
l = R.measure_lufs(r["path"]); assert l is not None and abs(l + 13.0) <= 1.0, l          # about -13 LUFS
# natural pacing: the output is the plain source window (no pause chopping): its length equals the cut window
src_win = float(r["end"].split(":")[0]) * 3600 + float(r["end"].split(":")[1]) * 60 + float(r["end"].split(":")[2]) - (float(r["start"].split(":")[0]) * 3600 + float(r["start"].split(":")[1]) * 60 + float(r["start"].split(":")[2]))
assert abs(r["duration"] - src_win) <= 1.6, (r["duration"], src_win)
assert r["x_caption"].startswith("Guest Name says ") and r["credit"] == "ft. @GuestName @ShowPod" and 3 <= r["x_caption"].count("“") <= 4
assert (tmp / "o1" / "captions.md").exists() and "@Yonann score" in (tmp / "o1" / "captions.md").read_text()
# badge only on request
graphs.clear(); res = PL.run(tmp / "s.mp4", PL.parse_options("clips=1 speaker=Guest Name badge"), tmp / "o2", lambda *a, **k: None)
g, raw, badge, _ = graphs[Path(res[0]["path"]).name]; assert badge and "overlay" in g and "subtitles" not in g
# nothing good enough -> no file, a plain explanation
PL.T.transcribe = lambda src, work: (fl, "stub"); msgs = []
res = PL.run(tmp / "s.mp4", PL.parse_options("clips=1"), tmp / "o3", lambda kind, **kw: msgs.append((kind, kw.get("text"))))
assert res == [] and msgs[-1][0] == "error" and "rather than a weak clip" in msgs[-1][1], msgs
PL.T.transcribe = lambda src, work: (words, "stub")

# 6. Telegram: /help, video + score caption, X caption message, ft. reply message
h = bot.HELP
for needle in ("@Yonann", "RAW 16:9", "45-90 s", "-13 LUFS", "ft. @speaker @show", "speaker=", "show=", "vertical", "len=short", "3-4 exact quotes", "score (0-100)"): assert needle in h, needle
calls = []
tg.send_video = lambda chat, path, cap, *a: calls.append(("video", Path(path).name, cap)) or {"ok": True}
tg.send_message = lambda chat, text: calls.append(("msg", text)); tg.send_document = lambda *a, **k: {"ok": True}
download.fetch = lambda url, work: tmp / "s.mp4"
bot.JOBS.write_text(json.dumps([{"chat_id": 1, "text": "https://x clips=1 speaker=Guest Name @GuestName show=@ShowPod", "file_id": None}])); bot.process()
vids = [c for c in calls if c[0] == "video"]; msgs = [c[1] for c in calls if c[0] == "msg"]
assert len(vids) == 1 and vids[0][1].endswith("-X-16x9-raw.mp4") and "FOR X · 16:9 RAW" in vids[0][2] and "@Yonann score" in vids[0][2] and "claim " in vids[0][2] and "LUFS" in vids[0][2] and len(vids[0][2]) <= 1024, vids
cm = [m for m in msgs if "X caption (paste as the post" in m]; rp = [m for m in msgs if m.startswith("Clip 1 self-reply")]
assert len(cm) == 1 and "Guest Name says " in cm[0] and len(rp) == 1 and rp[0].endswith("ft. @GuestName @ShowPod") and any(m.startswith("Done. 1 raw 16:9 clip(s) for X") for m in msgs), msgs
order = [c[0] + (":x" if c[0] == "msg" and c[1].startswith("Clip 1 X caption") else ":r" if c[0] == "msg" and c[1].startswith("Clip 1 self-reply") else "") for c in calls]
assert order.index("video") < order.index("msg:x") < order.index("msg:r"), order
print("OK yonann")
