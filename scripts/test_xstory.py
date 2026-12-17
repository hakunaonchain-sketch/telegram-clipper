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
assert X.length_pref(40) == 1.0 and X.length_pref(120) < X.length_pref(75) < 1.0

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
print("test_xstory: all passed")
