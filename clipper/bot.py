"""Entry points used by the GitHub Actions workflow.
  python -m clipper.bot peek     -> read new Telegram messages, answer strangers/help, write jobs.json, set has_jobs output
  python -m clipper.bot process  -> run every job in jobs.json and send results back
  python -m clipper.bot fail     -> tell chats in jobs.json that the run crashed"""
import json, os, re, sys, tempfile, traceback
from pathlib import Path
from . import tg

JOBS = Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "jobs.json"
HELP = ("Send me a link (YouTube, Google Drive, direct video URL) or a video file under 20 MB.\n\n"
        "I follow your elite clipping brief word for word (clipper/brief_verbatim.md in the repo):\n"
        "- I transcribe and study the WHOLE episode first, then pick only exceptional standalone moments. No fixed number: if only 2 are exceptional you get 2, if none you get none plus the reasons.\n"
        "- Every clip is 16:9 landscape 1920x1080. Never 9:16 or square. A vertical/square source gets a notice instead of a reformat.\n"
        "- Natural length 20-180 s by tier (20-30 statement, 30-60 insight, 60-90 explanation, 90-180 story). Never padded.\n"
        "- Clean cut-in, pauses and um/uh removed without changing meaning, word-for-word subtitles with selective highlights kept off faces, subtle zoom only where it adds emphasis, -14 LUFS.\n"
        "- Each clip comes with its full clip card (title, exact timestamps, duration, opening hook, why it works, editing, subtitle and 16:9 framing instructions, ending, thumbnail text, caption) and the section-8 QC result. Clips that fail QC are not sent; I tell you which check they failed.\n\n"
        "Option: from=20:00 to=45:00 (only look at that part of a long video).\n\n"
        "Replies take about 10 to 20 minutes because I run on free servers. Telegram bots can't download files over 20 MB, so for bigger files share a Google Drive link (anyone with the link).")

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
                    r = tg.send_video(chat, kw["path"], f"CLIP {kw['n']} · {kw['title']} · 16:9 1920x1080 · {kw['duration']:.0f}s · source {kw['start']} - {kw['end']}", 1920, 1080)
                    if not r.get("ok"): tg.send_message(chat, f"Clip {kw['n']} rendered but Telegram refused the upload: {r.get('description')}")
                    tg.send_message(chat, kw["card"])
                    tg.send_message(chat, kw["qc"])
                elif kind == "rejected":
                    items = kw.get("items") or []
                    if kw.get("none"): tg.send_message(chat, "No clip met the brief's standard in this video, so I'm sending none rather than weak clips." + ("\n\nWhat I checked and rejected:\n- " + "\n- ".join(f"{l}: {r}" for l, r in items[:10]) if items else ""))
                    elif items: tg.send_message(chat, "Rejected (not sent), with the check each one failed:\n- " + "\n- ".join(f"{l}: {r}" for l, r in items[:10]))
            res = pipeline.run(src, opts, work / "out", emit)
            if res: tg.send_message(chat, f"Done. {len(res)} clip(s), each 16:9 1920x1080 with its clip card and QC result. Every timestamp, quote, opening and ending is taken from the transcript.")
        except Exception as e:
            traceback.print_exc()
            tg.send_message(chat, f"Failed: {str(e)[-500:]}")

def fail():
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else []
    for j in jobs: tg.send_message(j["chat_id"], "The run crashed before finishing. Please send it again. If it keeps failing, check the Actions tab in the repo.")

if __name__ == "__main__":
    {"peek": peek, "process": process, "fail": fail}[sys.argv[1]]()
