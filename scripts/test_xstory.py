"""Offline tests for the @katsuxbt X strategy layer (no network): python scripts/test_xstory.py"""
import sys, subprocess, tempfile, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import xstory as X, captions as C, elite as E, pipeline as PL

def W(text, t=0.0, step=0.4):
    out = []
    for tok in text.split(): out.append({"word": tok, "start": t, "end": t + step - 0.05}); t += step
    return out

story = ("Russell Wilson says Nike turned down his idea. They were selling 250,000 shirts in 48 hours. "
         "So I called my attorney and asked what 5% of nothing is. I said I would never make money unless I build my own brand. "
         "They said no, they were focused on Jordan and LeBron. I told them I own the logo because I drew it. "
         "We built Three Brand and we've done $450 million in four and a half years.")
tips = ("Here's my advice for you. You should wake up early and build a habit. Tip number one is consistency. "
        "The key is to keep going and never give up on your goals. That's how to be successful in life.")
s1, n1 = X.story_signals(story); s2, n2 = X.story_signals(tips)
assert s1 > s2 + 30, (s1, n1, s2, n2)
# (length preference is checked with the under-1-minute tests at the end)

# story-first ranking puts the money story above the generic tips even with a slightly lower brief score
S = E.sentences(W(story + " " + tips))
fa = {"a": 0, "b": 5, "drop": [], "avg": 8.0}; fb = {"a": 6, "b": len(S) - 1, "drop": [], "avg": 8.6}
assert X.rank_key(fa, S) < X.rank_key(fb, S), (fa, fb)

words = W(story)
meta = {"title": "Russell Wilson on the Pivot Podcast", "description": "Guest: Russell Wilson (@DangeRussWilson)\nSubscribe: youtube.com/@pivotpod\n",
        "channel": "Pivot", "channel_url": "https://www.youtube.com/@pivotpod", "uploader_id": "@pivotpod"}
assert X.show_handle(meta) == "@pivotpod"
assert X.guest_handle(meta, "Russell Wilson") == "@DangeRussWilson"
assert X.guest_handle(meta, "") == ""

src = {"speaker": "Russell Wilson", "x_hook": "Russell Wilson reveals Nike turned down his kids' clothing brand idea to focus on Jordan and LeBron, so he built his own brand that's done $450 million",
       "x_quotes": ["So I called my attorney and asked what 5% of nothing is.", "They said no, they were focused on Jordan and LeBron.", "We made $900 million in one year."]}
b = X.build_x(src, words, meta, {})
print(b["caption"]); print("---"); print(b["credit"]); print(b["warnings"])
assert b["hook"] == src["x_hook"]
assert "$900 million" not in b["caption"], "invented quote must be dropped"
assert 3 <= len(b["quotes"]) <= 6, b["quotes"]
for q in b["quotes"]: assert C.verify_quote(q, story), q
assert b["caption"].startswith("Russell Wilson reveals")
assert '\n\nRussell Wilson: "' in b["caption"]
assert b["caption"].count('Russell Wilson: "') == len(b["quotes"]), "every quote carries its speaker label"
assert "$450 million in four" in b["caption"], "payoff line kept"
assert b["credit"] == "via @pivotpod\n\nft. @DangeRussWilson"

# unknown speaker / no metadata: placeholders, never fabricated handles; bad model hook -> verbatim fallback
b2 = X.build_x({"speaker": "Elon Musk", "x_hook": "Elon Musk says he made $5 billion", "x_quotes": []}, words, {}, {})
print(b2["caption"]); print(b2["credit"]); print(b2["warnings"])
assert "Elon" not in b2["caption"] and "$5 billion" not in b2["caption"]
assert b2["caption"].startswith('[Speaker] says “')
assert b2["credit"] == "via [add @handle]\n\nft. [add @handle]"
for q in b2["quotes"]: assert C.verify_quote(q, story), q
# explicit option wins
b3 = X.build_x({}, words, {}, {"speaker": "Russell Wilson", "show": "@pivotpod"})
assert b3["caption"].startswith("Russell Wilson says") and b3["credit"].startswith("via @pivotpod")
o = PL.parse_options('https://x.y/v speaker="Russell Wilson" show=@pivotpod from=1:00'); assert o["speaker"] == "Russell Wilson" and o["show"] == "@pivotpod" and o["from"] == 60, o

# raw X render: 1920x1080, 16:9, full window kept (unedited), no subtitles
d = Path(tempfile.mkdtemp())
srcv = d / "src.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=40", "-f", "lavfi", "-i", "sine=frequency=440:duration=40",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(srcv)], check=True)
plan = {"t0": 5.0, "t1": 35.0, "cuts": [(10.0, 12.0)]}
out, dur = X.render_raw_x(srcv, plan, words, d, d / "raw.mp4")
v, dd, has_a = E._probe_full(out)
assert (int(v["width"]), int(v["height"])) == (1920, 1080) and has_a and abs(dur - 30) < 0.3, (v, dur)
lu, pk = E._loudness(out); assert lu is not None and abs(lu - X.X_LUFS) <= 1.5, lu
rw = X.raw_window_words(W(story), {"t0": 0.0, "t1": 1e9}); assert len(rw) == len(words)


# ---- under-1-minute rule (Dec 17 2026): every delivered clip, edited 16:9 and raw X 16:9, is strictly under 60 s
assert E.HARD_MAX_S <= 58.0 and E.EXPORT_MAX_S < 60.0 and X.EXPORT_MAX_S < 60.0
assert X.length_pref(40) == 1.0 and X.length_pref(58) == 1.0 and X.length_pref(75) < 1.0 and X.length_pref(120) < 1.0
assert "UNDER 1 MINUTE" in E.SELECT_TASK and "under 60 seconds" in E.SELECT_TASK

# a ~100 s story: clamped to the latest complete sentence that keeps the source window <= 58 s
sent_txt = ["I lost four million dollars in a single afternoon.", "The trade looked perfect on paper that morning.",
            "My broker called me and said the position was gone.", "I sat there staring at the screen for an hour.",
            "Then I realised I had ignored every risk rule I wrote.", "That lesson cost me more than any course ever could.",
            "Since then I never enter a trade without a stop.", "It changed how I think about money forever.",
            "My partners stopped trusting my judgement for a year.", "We rebuilt the fund slowly from almost nothing.",
            "Today the same fund manages two billion dollars.", "And I still keep that old statement on my desk.",
            "People ask me whether I regret that day.", "I tell them the loss was the best thing that happened."]
lw = []
tt = 0.0
for s_ in sent_txt:
    lw += W(s_, tt, step=0.62); tt = lw[-1]["end"] + 0.5
LS = E.sentences(lw)
assert len(LS) == len(sent_txt), [s["text"] for s in LS]
long_c = {"a": 0, "b": len(LS) - 1, "drop": [], "src": {}}
assert E.window_est(long_c, LS) > 80, E.window_est(long_c, LS)
cl, why = E.clamp_under_minute(long_c, LS, lw)
assert cl is not None and cl["b"] < long_c["b"] and cl.get("clamped_from") == long_c["b"], (cl, why)
assert E.window_est(cl, LS) <= E.HARD_MAX_S, E.window_est(cl, LS)
assert LS[cl["b"]]["text"].endswith("."), LS[cl["b"]]
# it is the LATEST such boundary
nxt = dict(cl, b=cl["b"] + 1)
assert E.window_est(nxt, LS) > E.HARD_MAX_S or not E._complete_end(LS, cl["b"] + 1), (cl["b"], E.window_est(nxt, LS))
# short clips are untouched
short_c = {"a": 0, "b": 3, "drop": [], "src": {}}
same, _ = E.clamp_under_minute(short_c, LS, lw); assert same is short_c and "clamped_from" not in same

# nothing can fit: one 70 s sentence -> rejected, not cut mid-sentence
one = W(" ".join(["word"] * 120) + " end.", 0.0, step=0.6)
OS = E.sentences(one)   # sentences() splits at 60 words, so build a manual long sentence list instead
OS = [{"id": 0, "start": 0.0, "end": 30.0, "i0": 0, "i1": 59, "text": "First half of a very long thought"},
      {"id": 1, "start": 30.2, "end": 75.0, "i0": 60, "i1": 119, "text": "and it keeps going without any stop."}]
ow = [{"word": "w", "start": i * 0.6, "end": i * 0.6 + 0.5} for i in range(125)]
bad, why = E.clamp_under_minute({"a": 0, "b": 1, "drop": [], "src": {}}, OS, ow)
assert bad is None and "under-1-minute" in why, (bad, why)

# render + export guards, on real files
d2 = Path(tempfile.mkdtemp())
src2 = d2 / "src.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=130", "-f", "lavfi", "-i", "sine=frequency=440:duration=130",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(src2)], check=True)
# raw X clip refuses a window of 59 s or more
try:
    X.render_raw_x(src2, {"t0": 2.0, "t1": 62.0, "cuts": []}, lw, d2, d2 / "toolong.mp4"); raise SystemExit("raw X render accepted a 60 s window")
except RuntimeError as e: assert "under-1-minute" in str(e), e
# a clamped candidate renders an edited 16:9 clip AND a raw X clip, both strictly under 59 s
out, info = E.render(src2, cl, LS, lw, d2, d2, 1)
ed = E._probe_full(out)[1]
raw_out, raw_d = X.render_raw_x(src2, info["plan"], lw, d2, d2 / "raw-clamped.mp4")
print(f"clamped clip: edited {ed:.2f}s, raw X {raw_d:.2f}s, window {info['plan']['t1'] - info['plan']['t0']:.2f}s")
assert ed < E.EXPORT_MAX_S and raw_d < E.EXPORT_MAX_S and ed < 60 and raw_d < 60, (ed, raw_d)
checks = E.qc(out, info, cl)
lc = [c for c in checks if c[0].startswith("Length")]; assert lc and lc[0][1] and "under-1-minute" in lc[0][0], lc
# QC fails an edited clip that reaches 59 s
long_short = {"a": 0, "b": len(LS) - 1, "drop": [], "src": {}}
plan_long = E.edit_plan(long_short, LS, lw, src2)
try:
    E.render(src2, long_short, LS, lw, d2, d2, 2); raise SystemExit("edited render accepted a window over 59 s")
except RuntimeError as e: assert "under-1-minute" in str(e), e
print("test_xstory: all passed")
