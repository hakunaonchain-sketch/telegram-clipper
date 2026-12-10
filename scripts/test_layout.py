"""Offline checks for the title card, the 9:16 stack placement and the two-speaker detection (no video needed)."""
import sys, tempfile, random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import titlecard, render as R, track

tmp = Path(tempfile.mkdtemp())
# title card: rounded white box, big type, 2 lines (3 only for long titles), 9:16 box <= ~75% of the width
for t, maxlines in (("AI hacked its own security?", 2), ("160 lab tests for $365 a year", 2), ("Sanborn Map was selling for $45 a share", 3), ("Why did Buffett buy soggy cigar butts?", 3)):
    c = titlecard.make_card(t, tmp / "c.png", 1080, "9:16")
    assert len(c["lines"]) <= maxlines and c["w"] <= 0.76 * 1080 and c["px"] >= 62, (t, c)
    assert " ".join(c["lines"]).replace("  ", " ") == t.upper()
c16 = titlecard.make_card("AI hacked its own security?", tmp / "c16.png", 1920, "16:9")
assert c16["w"] <= 0.42 * 1920 and len(c16["lines"]) == 2

# stack: title card + captions inside the safe box; chin always above the card when a zoom can do it
L = R.LAYOUTS["9:16"]; T = 250
for cy, fh in ((430, 270), (380, 200), (500, 330), (330, 160), (None, None)):
    st = R.stack_9x16(None if cy is None else (cy, fh), 1080, T)
    top, bottom = st["title_cy"] - T / 2, st["cap_cy"] + R._cap_h(L) / 2
    assert R.SAFE9["y0"] <= top and bottom <= R.SAFE9["y1"] + 1, (cy, st)
    if cy is not None and st["zoom"] < 1.4:
        k = 1920 / (1080 / st["zoom"]); chin_out = (cy + 0.58 * fh - st["y0"]) * k
        assert chin_out <= top - 20, (cy, fh, st, chin_out, top)
        assert st["y0"] <= 1080 - 1080 / st["zoom"] + 1
assert R._wide_title_y(170, None) == 70 and R._wide_title_y(170, 150) > 300 and R._wide_title_y(170, 400) == 70

# two-speaker detection on synthetic face tracks (source px, 1920x1080)
def faces(n, left=True, right=True, act_l=1.0, act_r=1.0):
    out = []
    for i in range(n):
        fs = []
        if left: fs.append((560 + random.uniform(-6, 6), 430, 170, act_l if (i // 20) % 2 == 0 else 0.1))
        if right: fs.append((1360 + random.uniform(-6, 6), 440, 175, act_r if (i // 20) % 2 == 1 else 0.1))
        out.append(fs)
    return out
an = {"ok": True, "faces": faces(80)}
sp = track.detect_split(an, 1920, 1080)
assert sp and sp["A"]["cy"] > 0 and sp["A"]["xs"][5] < sp["B"]["xs"][5] and sp["cw"] <= 1920, sp
assert track.detect_split({"ok": True, "faces": faces(80, right=False)}, 1920, 1080) is None                      # one person
alt = [faces(1, right=False)[0] if (i // 10) % 2 == 0 else faces(1, left=False)[0] for i in range(80)]
assert track.detect_split({"ok": True, "faces": alt}, 1920, 1080) is None                                            # alternating shots: never together
assert track.detect_split({"ok": True, "faces": faces(80, act_r=0.0)}, 1920, 1080) is None   # listener who barely speaks
silent = [[(a, b, c, 1.0 if i % 2 else 0.0) if k == 0 else (a, b, c, 0.0) for k, (a, b, c, d) in enumerate(fs)] for i, fs in enumerate(faces(80))]
assert track.detect_split({"ok": True, "faces": silent}, 1920, 1080) is None                                         # second person never speaks
near = [[(900, 430, 170, 1.0), (1000, 430, 170, 1.0)] for _ in range(80)]
assert track.detect_split({"ok": True, "faces": near}, 1920, 1080) is None                                           # too close together to give each a panel
# baked-in bars are cropped away, a dark textured studio backdrop is not
import subprocess
def mk(path, vf, src="testsrc2=s=1280x720:d=6:r=15"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src, "-vf", vf, "-pix_fmt", "yuv420p", str(path)], check=True)
mk(tmp / "bars.mp4", "scale=1280:648,pad=1280:720:0:36:black")
assert R.detect_content(tmp / "bars.mp4", 0, 6) == "1280:648:0:36", R.detect_content(tmp / "bars.mp4", 0, 6)
mk(tmp / "pill.mp4", "scale=540:720,pad=1280:720:370:0:0x14161b")
assert R.detect_content(tmp / "pill.mp4", 0, 6) == "540:720:370:0", R.detect_content(tmp / "pill.mp4", 0, 6)
mk(tmp / "dark.mp4", "format=gray,geq=lum='random(1)*30':cb=128:cr=128", "color=c=black:s=1280x720:d=6:r=15")
assert R.detect_content(tmp / "dark.mp4", 0, 6) is None
mk(tmp / "full.mp4", "null")
assert R.detect_content(tmp / "full.mp4", 0, 6) is None
print("OK layout")
