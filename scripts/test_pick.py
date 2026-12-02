"""Offline checks of the pick logic with a fake LLM answer (no keys needed). Run: python scripts/test_pick.py"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clipper import pick, transcribe
words, t = [], 0.0
for i in range(400):
    w = f"word{i}" + ("." if i % 12 == 11 else ""); words.append({"word": w, "start": t, "end": t + 0.3}); t += 0.35
lines = transcribe.make_lines(words)
fake = {"clips": [
    {"start_line": 0, "end_line": 8, "category": "funny", "score": 9, "hook": "Speaker says 999 dollars", "quote_lines": [1, 99]},   # invented number + out-of-range quote id
    {"start_line": 5, "end_line": 6, "category": "educative", "score": 8, "hook": "too short", "quote_lines": []},                    # too short -> rejected
    {"start_line": 12, "end_line": 33, "category": "x", "score": 7, "hook": "Speaker explains word170 plainly.", "quote_lines": [14, 20]},  # too long -> trimmed
    {"start_line": 900, "end_line": 905, "score": 10}]}                                                                              # out of range -> rejected
pick.llm_candidates = lambda l, n, s: (fake["clips"], "fake")
res, m = pick.pick(lines, 4, "Speaker")
for r in res:
    d = r["t1"] - r["t0"]; print(round(r["t0"], 1), round(r["t1"], 1), round(d, 1), r["category"], r["ai_hook"], r["hook"][:50], len(r["quotes"]))
    assert 12 <= d < 58 and r["t0"] >= 0
    for q in r["quotes"]: assert q in " ".join(l["text"] for l in lines)  # quotes are verbatim transcript text
assert not any("999" in r["hook"] for r in res), "invented number leaked"
print("OK", m)
