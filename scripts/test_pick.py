"""Offline checks of the hook-first pick logic with a fake LLM answer (no keys needed). Run: python scripts/test_pick.py"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clipper import pick, transcribe, hooks as H

def build(sentences, wps=3.0):
    """sentences -> words with timestamps (0.33 s/word, 0.5 s gap between sentences)."""
    words, t = [], 0.0
    for s in sentences:
        for w in s.split():
            words.append({"word": w, "start": t, "end": t + 1 / wps}); t += 1 / wps
        t += 0.5
    return words

filler = "Warren Buffett bought a candy company and it earned him more than two billion dollars in profit over the years."
S = [
    "Welcome back to the show everybody.",                                          # 0 lead-in
    "Yeah so in 1972 Buffett bought See's Candies for $25 million and nobody thought it was worth it.",   # 1 filler + strong hook
    "That company has since earned more than $2 billion in profit for Berkshire.",      # 2
    "And the reason is simple the brand let him raise prices every single year.",       # 3
    "Because customers never switched they just paid more.",                           # 4
    "That is the whole lesson of pricing power in one sentence you can use today.",     # 5 payoff
    "He then went on to buy a lot of other things.",                                   # 6 anaphoric start
    "and that is why the market is wrong about this stock for sure and the next",     # 7 mid-thought, unterminated
    "bunch of other words that run on without any ending until the clip is long enough to matter",  # 8
]
S += [f"Filler sentence number {i} says nothing special at all today." for i in range(12)]
words = build(S)
lines = transcribe.make_lines(words)
# mid-thought line: no punctuation at the end of line 7/8 so the next line is a continuation
fake = [
    {"start_line": 0, "end_line": 5, "category": "educative", "hook_strength": 9, "payoff": 9, "standalone": 9, "finance": 10, "hook": "Speaker says Buffett paid $25 million for See's Candies",
     "headline": "Buffett paid $25 million and won big", "quote_lines": [1, 99]},      # starts on lead-in -> must snap to line 1 and trim 'Yeah so'
    {"start_line": 6, "end_line": 7, "category": "educative", "hook_strength": 9, "payoff": 9, "standalone": 9, "finance": 9, "hook": "x", "headline": "x"},   # anaphoric/too short -> rejected
    {"start_line": 2, "end_line": 5, "category": "educative", "hook_strength": 8, "payoff": 8, "standalone": 8, "finance": 9, "hook": "Speaker says 999 dollars", "headline": "bad 999 number headline here today"},  # invented number in hook/headline
    {"start_line": 900, "end_line": 905}]                                            # out of range
pick.llm_candidates = lambda l, n, s: (fake, "fake")
res, m = pick.pick(lines, 3, "Speaker", words)
assert res, "no picks"
for r in res:
    d = r["t1"] - r["t0"]
    print(round(r["t0"], 1), round(r["t1"], 1), round(d, 1), r["category"], r["hook_score"], "|", r["headline"], "|", r["opening"][:70])
    assert 12 <= d < 58 and r["t0"] >= 0
    first = words[r["i0"]]["word"].lower().strip(",")
    assert first not in ("so", "yeah", "and", "but", "um", "uh", "because", "he", "that"), f"filler/mid-thought open: {first}"
    assert words[r["i1"]]["word"].rstrip('"\')')[-1] in ".?!", "must end on a complete sentence"
    assert 5 <= len(r["headline"].split()) <= 8, r["headline"]
    assert "Welcome back" not in r["opening"]
    for q in r["quotes"]: assert q in " ".join(l["text"] for l in lines)  # quotes are verbatim transcript text
top = res[0] if len(res) == 1 else max(res, key=lambda r: r["hook_score"])
assert "1972" in top["opening"] and top["opening"].startswith("In 1972"), top["opening"]  # 'Yeah so' trimmed, starts on the hook line
assert not any("999" in r["hook"] or "999" in r["headline"] for r in res), "invented number leaked"
# filler / mid-thought detectors
assert H.strip_filler("Yeah so the Fed raised rates".split()) == 2
assert H.MID_THOUGHT.match("And the reason is") and H.MID_THOUGHT.match("Because it") and H.LEADIN.match("Here's how he did it")
print("OK", m)
