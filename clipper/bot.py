"""Entry points used by the GitHub Actions workflow.
  python -m clipper.bot peek     -> read new Telegram messages, answer strangers/help, write jobs.json, set has_jobs output
  python -m clipper.bot process  -> run every job in jobs.json and send results back
  python -m clipper.bot fail     -> tell chats in jobs.json that the run crashed"""
import json, os, re, sys, tempfile, traceback
from pathlib import Path
from . import tg

JOBS = Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "jobs.json"
HELP = ("Send me a link (YouTube, Google Drive, direct video URL) or a video file under 20 MB.\n\n"
        "Every clip comes as TWO files, labelled in the chat:\n"
        "FOR X: 16:9 RAW. The untouched source window: no captions, no hook text, no overlay, natural pauses kept. It comes with a storytelling X caption "
        "(a 1-2 sentence story hook naming the speaker, then 2-4 exact quotes with speaker labels).\n"
        "FOR TIKTOK / SHORTS: 9:16 captioned, under 60 s: hook headline, burned-in captions, long pauses shortened. It comes with TikTok/Shorts text and hashtags.\n"
        "Moments are picked for finance stories: money stakes, crashes, wealth won or lost, candid founder/investor confessions, with a full arc (stakes, tension, payoff).\n\n"
        "Options in the same message:\n"
        "story  (long raw 16:9 story clip for X only, 60-150 s, nothing cut; no 9:16 because TikTok/Shorts need under 60 s)\n"
        "clips=4  (1 to 5)\nspeaker=DegenLotus  (name used in captions; speaker=Host & Guest adds name tags in the two-speaker split on the 9:16)\n"
        "len=short | len=medium | len=long  (clip length about 15-30 s, 30-45 s or 45-58 s; default: whatever fits best, up to 58 s)\n"
        "from=20:00 to=45:00  (only look at that part of a long video)\n"
        "trim=off  (keep every pause in the 9:16; by default long pauses are shortened a little)\n"
        "raw  (or nocap)  OLD RAW MODE: both files with no captions, hook text, name tags or overlay, dead air and um/uh cut out between words with soft audio fades, "
        "clips end on the payoff, and after the videos I send the exact transcript of the final cut. Add 'badge' to keep the small @hakuna_clips badge.\n\n"
        "Examples:\nhttps://drive.google.com/... clips=4 len=short speaker=DegenLotus\nhttps://youtu.be/... story clips=2\n\n"
        "Replies take about 5 to 15 minutes because I run on free servers. Telegram bots can't download files over 20 MB, so for bigger files upload to Google Drive (share: anyone with the link) and send me the link.")

def send_transcript(chat, kw):
    """Transcript of the final cut: a message if it fits in one (4096 characters), else a .txt file."""
    head, text = f"Clip {kw['n']} transcript (exact words heard, tidied for spacing, punctuation and capitals):", (kw.get("transcript") or "").strip()
    if not text: tg.send_message(chat, f"Clip {kw['n']}: no speech was recognised in the final cut, so there is no transcript."); return
    if len(head) + 2 + len(text) <= 4096: tg.api("sendMessage", chat_id=chat, text=f"{head}\n\n{text}"); return
    f = Path(tempfile.mkdtemp()) / f"clip{kw['n']}-transcript.txt"; f.write_text(text + "\n")
    r = tg.send_document(chat, f, head)
    if not r.get("ok"): tg.send_message(chat, text)   # upload refused: fall back to plain messages (split at 4000)

def set_output(k, v):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f: f.write(f"{k}={v}\n")

def peek():
    allowed = os.environ.get("ALLOWED_USER_ID", "").strip()
    res = tg.get_updates()
    if not res.get("ok"):
        print("getUpdates:", res.get("description")); set_output("has_jobs", "false"); return
    ups = res["result"]; jobs = []
    for u in ups:
        m = u.get("message") or {}
        uid, chat = str((m.get("from") or {}).get("id", "")), (m.get("chat") or {}).get("id")
        if not chat: continue
        if not allowed or uid != allowed:
            tg.send_message(chat, f"This bot is private. Your Telegram ID is {uid}.\nOwner: add {uid} as the GitHub secret ALLOWED_USER_ID (see SETUP.md step 6), then message me again.")
            continue
        text = (m.get("text") or m.get("caption") or "").strip()
        vid = m.get("video") or (m.get("document") if str((m.get("document") or {}).get("mime_type", "")).startswith("video") else None)
        if text.startswith("/start") or text.startswith("/help") or (not text and not vid):
            tg.send_message(chat, "Ready.\n\n" + HELP); continue
        if vid and (vid.get("file_size") or 0) > 20 * 1024 * 1024:
            tg.send_message(chat, "That file is over 20 MB and Telegram doesn't let bots download it. Upload it to Google Drive (share: anyone with the link) and send me the link instead."); continue
        if not vid and not re.search(r"https?://", text):
            tg.send_message(chat, "Send a video link or a video file.\n\n" + HELP); continue
        jobs.append({"chat_id": chat, "text": text, "file_id": vid["file_id"] if vid else None})
    if ups:  # confirm: at-most-once, so a crash never loops
        tg.get_updates(offset=max(u["update_id"] for u in ups) + 1)
    JOBS.write_text(json.dumps(jobs))
    for j in jobs: tg.send_message(j["chat_id"], "Got it. Starting now. I'll message you at each step.")
    set_output("has_jobs", "true" if jobs else "false")

def process():
    from . import pipeline, download
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else []
    for j in jobs:
        chat = j["chat_id"]
        try:
            work = Path(tempfile.mkdtemp(prefix="clip-"))
            if j["file_id"]: src = tg.download_file(j["file_id"], work / "source.mp4")
            else: src = download.fetch(re.search(r"https?://\S+", j["text"]).group(0), work)
            opts = pipeline.parse_options(re.sub(r"https?://\S+", "", j["text"]))
            def emit(kind, **kw):
                if kind in ("status", "error"): tg.send_message(chat, kw["text"])
                elif kind == "clip":
                    if kw.get("raw"):   # legacy raw mode: both files with nothing on screen, then the plain transcript
                        label = "9:16 (TikTok/Shorts/Reels)" if kw["ratio"] == "9:16" else "16:9 (X/YouTube)"
                        cut = f" · {kw['trimmed']:.1f}s of dead air/filler cut" if kw.get("trimmed", 0) >= 0.2 else ""
                        r = tg.send_video(chat, kw["path"], f"Clip {kw['n']}, {label} · raw · {kw['duration']:.0f}s{cut} · source {kw['start']}–{kw['end']}", *((1920, 1080) if kw["ratio"] == "16:9" else (1080, 1920)))
                        if not r.get("ok"): tg.send_message(chat, f"Clip {kw['n']} {kw['ratio']} rendered but Telegram refused the upload: {r.get('description')}")
                        if kw.get("last"): send_transcript(chat, kw)
                        return
                    pt = kw["parts"]
                    is_x = kw["ratio"] == "16:9"
                    label = "FOR X · 16:9 RAW, no captions, no overlay, natural pauses" + (" · STORY" if kw.get("story") else "") if is_x else "FOR TIKTOK / SHORTS · 9:16 captioned, pauses trimmed"
                    trimmed = f" · {kw['trimmed']:.1f}s of pauses removed" if kw.get("trimmed", 0) >= 0.2 else ""
                    cap = (f"Clip {kw['n']} · {label} · {kw['category']} · {kw['duration']:.0f}s{trimmed} · source {kw['start']}–{kw['end']}\n"
                           f"Score {kw['total']}/100: hook {pt['hook']} · payoff {pt['payoff']} · standalone {pt['standalone']} · finance {pt['finance']}\n"
                           f"Why: {kw['reason']}\n"
                           + ("" if is_x else f"Hooks (best first):\n" + "\n".join(f"{i + 1}. {o['text']} ({o['score']})" for i, o in enumerate((kw.get("options") or [{"text": kw["headline"], "score": kw["title_score"]}])[:3])) + "\n")
                           + f"Opening line: \"{kw['opening']}\"")
                    if len(cap) > 1000: cap = cap[:997] + "…"
                    r = tg.send_video(chat, kw["path"], cap, *((1920, 1080) if is_x else (1080, 1920)))
                    if not r.get("ok"): tg.send_message(chat, f"Clip {kw['n']} {kw['ratio']} rendered but Telegram refused the upload: {r.get('description')}")
                    if kw["framing"] == "split" and kw["ratio"] == "9:16": tg.send_message(chat, f"Clip {kw['n']}: two speakers are in frame, so the 9:16 is stacked (person on the left on top). With speaker=Name1 & Name2, name tags go top = Name1, bottom = Name2: swap the order if they are the wrong way round.")
                    if kw["framing"] == "center" and kw.get("tracking") and kw["ratio"] == "9:16": tg.send_message(chat, f"Clip {kw['n']}: couldn't track the speaker ({kw['tracking']}), so the 9:16 uses a centre crop.")
                    if kw.get("last"):
                        note = "" if kw["ai_hook"] else "\n\n(Hook was auto-built from a quote because the AI hook failed a check. Rewrite it if you want.)"
                        tg.send_message(chat, f"Clip {kw['n']} X caption (post with the 16:9 RAW file):\n\n{kw['x_caption']}{note}")
                        if not kw.get("story"): tg.send_message(chat, f"Clip {kw['n']} TikTok / Shorts / Reels text + hashtags (post with the 9:16 captioned file):\n\n{kw['post_text']}")
            res = pipeline.run(src, opts, work / "out", emit)
            n_clips = len({r["n"] for r in res})
            if res and opts.get("raw"): tg.send_message(chat, f"Done. {n_clips} raw clip(s), each as 9:16 and 16:9, no captions. Transcript follows each clip.")
            elif res and opts.get("story"): tg.send_message(chat, f"Done. {n_clips} raw 16:9 story clip(s) for X, each with its X caption. Check that each speaker label is right before posting: I don't detect who is talking, I use the name you gave (speaker=…).")
            elif res: tg.send_message(chat, f"Done. {n_clips} clip(s), each as a 16:9 RAW file for X and a 9:16 captioned file for TikTok/Shorts. Check that each speaker label is right before posting: I don't detect who is talking, I use the name you gave (speaker=…).")
        except Exception as e:
            traceback.print_exc()
            tg.send_message(chat, f"Failed: {str(e)[-500:]}")

def fail():
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else []
    for j in jobs: tg.send_message(j["chat_id"], "The run crashed before finishing. Please send it again. If it keeps failing, check the Actions tab in the repo.")

if __name__ == "__main__":
    {"peek": peek, "process": process, "fail": fail}[sys.argv[1]]()
