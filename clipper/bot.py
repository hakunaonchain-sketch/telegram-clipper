"""Entry points used by the GitHub Actions workflow.
  python -m clipper.bot peek     -> read new Telegram messages, answer strangers/help, write jobs.json, set has_jobs output
  python -m clipper.bot process  -> run every job in jobs.json and send results back
  python -m clipper.bot fail     -> tell chats in jobs.json that the run crashed"""
import json, os, re, sys, tempfile, traceback
from pathlib import Path
from . import tg

JOBS = Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "jobs.json"
HELP = ("Send me a link (YouTube, Google Drive, direct video URL) or a video file under 20 MB.\n\n"
        "DEFAULT = the @Yonann X clipping system. Every clip comes as:\n"
        "1. the video: RAW 16:9 (1920x1080), 45-90 s (up to ~110 s if the story needs it), no captions, no hook banner, no pause cutting, natural pacing, about -13 LUFS. It opens on the claim and ends on the punchline.\n"
        "2. its @Yonann score (0-100): claim 25, stakes 20, revelation 15, contrarian 10, story/punchline 20, clean open 6, length 4. Moments under 50 are skipped, never sent as filler.\n"
        "3. the X caption to paste: line 1 '<Speaker> says <the surprising claim>' (no period, no hashtags/emoji), a blank line, then 3-4 exact quotes from the clip, each in double quotes as its own paragraph. Every quote is re-checked against the clip's transcript.\n"
        "4. the self-reply to paste under it: 'ft. @speaker @show'.\n\n"
        "Options in the same message:\n"
        "speaker=Simu Liu @SimuLiu  (who is talking: used in the hook and the ft. line; speaker=Host & Guest uses the guest)\n"
        "show=@KinoTv  (the podcast/show: a handle or a name; goes in the ft. line)\n"
        "clips=4  (1 to 5)\n"
        "len=short | len=medium | len=long  (about 25-45 s, 45-70 s or 70-110 s; default 45-90 s)\n"
        "story  (longer raw 16:9 story clip, 60-150 s, nothing cut)\n"
        "from=20:00 to=45:00  (only look at that part of a long video)\n"
        "badge  (keep a small @hakuna_clips watermark; clean by default)\n"
        "vertical  (or tiktok / shorts / 9:16: ONLY when you want TikTok/Shorts. Uses the older finance pipeline: a raw 16:9 for X plus a captioned 9:16 under 60 s with a 3 s hook, text and hashtags; trim=off keeps every pause there)\n"
        "raw / nocap  (older raw mode: both ratios, dead air and um/uh cut, transcript sent after each clip)\n\n"
        "Examples:\nhttps://youtu.be/... speaker=Seth Rogen @Sethrogen show=@ArmchairExpPod clips=3\nhttps://youtu.be/... speaker=Owen Wilson show=Jimmy Kimmel Live len=long\n\n"
        "Replies take about 5 to 15 minutes because I run on free servers. Telegram bots can't download files over 20 MB, so for bigger files upload to Google Drive (share: anyone with the link) and send me the link.")

def y_caption_text(kw):
    """Telegram caption (<= 1024 chars) of a delivered @Yonann clip: label, length, loudness and the 0-100 score breakdown."""
    from . import hooks as H
    pt = kw["parts"]
    split = " · ".join(f"{n} {pt[n]}/{H.Y_MAX[n]}" for n in H.Y_MAX)
    lufs = f" · {kw['lufs']:.1f} LUFS" if kw.get("lufs") is not None else ""
    cap = (f"Clip {kw['n']} · FOR X · 16:9 RAW {kw.get('width', 1920)}x{kw.get('height', 1080)}, no captions, no banner, natural pacing" + (" · STORY" if kw.get("story") else "") + f" · {kw['duration']:.0f}s{lufs} · source {kw['start']}–{kw['end']}\n"
           f"@Yonann score {kw['total']}/100 ({kw['y']['verdict']})\n{split}\n"
           f"Why: {kw['reason']}\nOpens: \"{kw['opening']}\"")
    return cap if len(cap) <= 1000 else cap[:997] + "…"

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
                    if kw.get("yonann"):   # default @Yonann X system: raw 16:9 + score + X caption + ft. self-reply
                        r = tg.send_video(chat, kw["path"], y_caption_text(kw), 1920, 1080)
                        if not r.get("ok"): tg.send_message(chat, f"Clip {kw['n']} rendered but Telegram refused the upload: {r.get('description')}")
                        tg.send_message(chat, f"Clip {kw['n']} X caption (paste as the post, with the 16:9 RAW video):\n\n{kw['x_caption']}")
                        tg.send_message(chat, f"Clip {kw['n']} self-reply (paste as the first reply to that post):\n\n{kw['credit']}")
                        if kw.get("warnings"): tg.send_message(chat, f"Clip {kw['n']} check before posting:\n- " + "\n- ".join(kw["warnings"]))
                        return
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
            if res and pipeline.is_x_mode(opts): tg.send_message(chat, f"Done. {n_clips} raw 16:9 clip(s) for X, each with its @Yonann score, X caption and ft. self-reply. Quotes are exact transcript text; check the speaker name (I use speaker=… and don't detect who is talking) and add @handles in the credit if you have them.")
            elif res and opts.get("raw"): tg.send_message(chat, f"Done. {n_clips} raw clip(s), each as 9:16 and 16:9, no captions. Transcript follows each clip.")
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
