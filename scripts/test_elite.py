"""Offline tests for the elite-brief pipeline (no network): python scripts/test_elite.py"""
import sys, subprocess, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import elite as E, pipeline as PL, render as R, track

def W(text, t=0.0, step=0.4):
    out = []
    for tok in text.split(): out.append({"word": tok, "start": t, "end": t + step - 0.05}); t += step
    return out

# brief text ships verbatim and is the system prompt
brief = (Path(E.__file__).parent / "brief_verbatim.md").read_text()
assert brief.startswith("ROLE: ELITE PODCAST CLIPPING EDITOR") and "Deliver only exceptional 16:9 landscape clips." in brief and E.BRIEF == brief

words = W("I lost $2 million in one week. Here is exactly how it happened. And then he left. The lesson is simple: never use leverage you can't survive. What do you think?")
S = E.sentences(words)
assert [s["text"] for s in S][:2] == ["I lost $2 million in one week.", "Here is exactly how it happened."], S
# section 3: no mid-thought start, never end on a question
f, why = E.fit({"start_id": 2, "end_id": 3}, S); assert f is None or f["a"] != 2, (f, why)
f, why = E.fit({"start_id": 0, "end_id": 4}, S); assert f is None and "question" in why, why
f, why = E.fit({"start_id": 0, "end_id": 3, "drop_ids": [2]}, S); assert f and f["drop"] == [2], (f, why)
# a pronoun opener pulls back to the sentence that sets it up
S2 = E.sentences(W("My co-founder Sam wired the money to the wrong account. He lost every dollar of it. The bank never got it back."))
f, _ = E.fit({"start_id": 1, "end_id": 2}, S2); assert f["a"] == 0, f
# section 3 proof: only whole reviewed sentences and filler sounds may disappear, order kept
plan = {"span": words[:20], "dropped": [S[2]], "kept": [w for w in words[:20] if not (S[2]["start"] - 0.01 <= w["start"] <= S[2]["end"] + 0.01)]}
ok, msg = E.transcript_diff(plan); assert ok, msg
bad = dict(plan, kept=[w for w in plan["kept"] if w["word"] != "million"]); ok, msg = E.transcript_diff(bad); assert not ok and "million" in msg, msg
swap = dict(plan, kept=plan["kept"][1:2] + plan["kept"][:1] + plan["kept"][2:]); ok, msg = E.transcript_diff(swap); assert not ok, msg
# section 4 tiers
assert "20-30" in E.tier_for(25) and "30-60" in E.tier_for(45) and "60-90" in E.tier_for(80) and "90-180" in E.tier_for(150)
# section 5D: selective highlights (model words that occur + money/numbers only)
hi = E.highlight_set(["leverage", "not in clip"], words); toks = [words[i]["word"] for i in sorted(hi)]
assert "$2" in toks and "leverage" in toks and "lost" not in toks, toks
# section 1: vertical / square sources get the notice, landscape passes
d = Path(tempfile.mkdtemp())
for name, size, ok_exp in (("v.mp4", "720x1280", False), ("sq.mp4", "720x720", False), ("h.mp4", "1280x720", True)):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=gray:s={size}:d=1", "-c:v", "libx264", str(d / name)], check=True)
    ok, msg = E.source_check(d / name); assert ok == ok_exp, (name, msg)
    if not ok: assert "16:9" in msg and "reframing" in msg, msg
# no 9:16 / square / face-crop code paths remain
assert not hasattr(R, "LAYOUTS") and not hasattr(R, "render_ratio") and not hasattr(R, "make_plans") and not hasattr(track, "make_plan") and not hasattr(track, "crop_x_expr")
assert R.LAYOUT.W == 1920 and R.LAYOUT.H == 1080
o = PL.parse_options("https://x.y/v 9:16 clips=3 from=1:00 to=2:00"); assert o["vertical_asked"] and o["from"] == 60 and "n" not in o
# section 7 card field names, in order
names = ["CLIP ", "Clip title:", "Original timestamp:", "Duration:", "Opening hook:", "Why this clip works:", "Editing instructions:", "Subtitle instructions:", "16:9 framing instructions:", "Ending:", "Suggested thumbnail text:", "Caption:"]
src = Path(E.__file__).read_text(); blk = src[src.index("fields = ["):]; blk = blk[:blk.index("qc_txt")]; pos = [blk.index(n) for n in names]
assert pos == sorted(pos), pos
print("test_elite: all passed")
