"""Entry points used by the GitHub Actions workflow.
  python -m clipper.bot peek     -> read new Telegram messages, answer strangers/help, write jobs.json, set has_jobs output
  python -m clipper.bot process  -> run every job in jobs.json and send results back
  python -m clipper.bot fail     -> tell chats in jobs.json that the run crashed
  python -m clipper.bot listen N -> GitHub listener: long-polls Telegram for N minutes and starts a clipper run per link (workflow_dispatch)
  python -m clipper.bot from_input -> clipper run started by the listener: the job comes in the JOB_JSON input, no Telegram polling
  python -m clipper.bot serve    -> always-on mode for a home PC: long-polls Telegram and starts each link at once
                                    (switch the GitHub Actions schedule off first, or both will grab the same messages)"""
import json, os, re, sys, tempfile, time, traceback
from pathlib import Path
from . import tg

JOBS = Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "jobs.json"
HELP = ("Send me a link (YouTube, Google Drive, direct video URL) or a video file under 20 MB.\n\n"
        "I follow your elite clipping brief word for word (clipper/brief_verbatim.md in the repo):\n"
        "- I transcribe and study the WHOLE episode first, then pick only exceptional standalone moments. No fixed number: if only 2 are exceptional you get 2, if none you get none plus the reasons.\n"
        "- Every clip is 16:9 landscape 1920x1080. Never 9:16 or square. A vertical/square source gets a notice instead of a reformat.\n"
        "- Under 1 minute, always: every clip (the edited 16:9 clip and the raw 16:9 X clip) is under 60 s, so it fits X as well as TikTok/Shorts/Reels. Target 20-58 s. A longer moment is ended earlier on the last sentence that completes the thought within 58 s, or skipped if that can't be done. Never padded.\n"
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

def _send_long(chat, text):
    """Send text as one message, or split into <=4000-char pieces at paragraph breaks."""
    while len(text) > 4000:
        cut = text.rfind("\n\n", 0, 4000); cut = cut if cut > 1000 else 4000
        tg.send_message(chat, text[:cut]); text = text[cut:].lstrip()
    tg.send_message(chat, text)

def send_x_pack(chat, kw):
    """@katsuxbt X pack for this clip: the RAW 16:9 clip for X, then its X caption, then the separate credit self-reply, all labelled with the clip number."""
    n = kw["n"]
    if not kw.get("x_caption") and not kw.get("x_raw_path"):
        tg.send_message(chat, f"Clip {n}: I couldn't make the raw X clip and X caption this time" + (f" ({kw['x_error']})" if kw.get("x_error") else "") + ". The edited clip, card and QC above are unaffected."); return
    if kw.get("x_raw_path"):
        r = tg.send_video(chat, kw["x_raw_path"], f"CLIP {n} · RAW 16:9 FOR X · {kw.get('x_raw_duration', 0):.0f}s · no subtitles, no overlays, unedited (post this one on X)", 1920, 1080)
        if not r.get("ok"): tg.send_message(chat, f"Clip {n}: the raw X clip rendered but Telegram refused the upload: {r.get('description')}")
    if kw.get("x_caption"):
        _send_long(chat, f"CLIP {n} · X CAPTION (main post, paste with the RAW clip):\n\n" + kw["x_caption"])
        _send_long(chat, f"CLIP {n} · X FIRST SELF-REPLY (credit, post under the main post):\n\n" + kw["x_credit"])
        if kw.get("x_warnings"): tg.send_message(chat, f"Clip {n} X caption notes:\n- " + "\n- ".join(kw["x_warnings"]))

def set_output(k, v):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f: f.write(f"{k}={v}\n")

def jobs_from(ups):
    """Telegram updates -> jobs. Strangers, /start, /help and bad messages are answered here."""
    allowed = os.environ.get("ALLOWED_USER_ID", "").strip(); jobs = []
    for u in ups:
        m = u.get("message") or {}
        uid, chat = str((m.get("from") or {}).get("id", "")), (m.get("chat") or {}).get("id")
        if not chat: continue
        if not allowed or uid != allowed:
            tg.send_message(chat, f"This bot is private. Your Telegram ID is {uid}.\nOwner: add {uid} as ALLOWED_USER_ID (the GitHub secret, or the .env file if I run on your PC), then message me again.")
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
    return jobs

def peek():
    allowed = os.environ.get("ALLOWED_USER_ID", "").strip()
    res = tg.get_updates()
    if not res.get("ok"):
        print("getUpdates:", res.get("description")); set_output("has_jobs", "false"); return
    ups = res["result"]; jobs = jobs_from(ups)
    if ups:  # confirm: at-most-once, so a crash never loops
        tg.get_updates(offset=max(u["update_id"] for u in ups) + 1)
    JOBS.write_text(json.dumps(jobs))
    for j in jobs: tg.send_message(j["chat_id"], "Got it. Starting now. I'll message you at each step.")
    set_output("has_jobs", "true" if jobs else "false")

def process():
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else []
    for j in jobs: run_job(j)

def run_job(j):
    from . import pipeline, download
    chat = j["chat_id"]
    try:
        work = Path(tempfile.mkdtemp(prefix="clip-"))
        if j["file_id"]: src = tg.download_file(j["file_id"], work / "source.mp4")
        else: src = download.fetch(re.search(r"https?://\S+", j["text"]).group(0), work)
        opts = pipeline.parse_options(re.sub(r"https?://\S+", "", j["text"]))
        def emit(kind, **kw):
            print(time.strftime("%H:%M:%S"), kind, str(kw.get("text") or kw.get("title") or "")[:160], flush=True)   # stage timings in the Actions log
            if kind in ("status", "error"): tg.send_message(chat, kw["text"])
            elif kind == "clip":
                r = tg.send_video(chat, kw["path"], f"CLIP {kw['n']} · {kw['title']} · 16:9 1920x1080 · {kw['duration']:.0f}s · source {kw['start']} - {kw['end']}", 1920, 1080)
                if not r.get("ok"): tg.send_message(chat, f"Clip {kw['n']} rendered but Telegram refused the upload: {r.get('description')}")
                tg.send_message(chat, kw["card"])
                tg.send_message(chat, kw["qc"])
                send_x_pack(chat, kw)
            elif kind == "rejected":
                items = kw.get("items") or []
                if kw.get("none"): tg.send_message(chat, "No clip met the brief's standard in this video, so I'm sending none rather than weak clips." + ("\n\nWhat I checked and rejected:\n- " + "\n- ".join(f"{l}: {r}" for l, r in items[:10]) if items else ""))
                elif items: tg.send_message(chat, "Rejected (not sent), with the check each one failed:\n- " + "\n- ".join(f"{l}: {r}" for l, r in items[:10]))
        res = pipeline.run(src, opts, work / "out", emit)
        if res: tg.send_message(chat, f"Done. {len(res)} clip(s), each 16:9 1920x1080 with its clip card and QC result. Every timestamp, quote, opening and ending is taken from the transcript. Each clip also came with its RAW 16:9 X clip, its X caption and its X credit self-reply.")
    except Exception as e:
        traceback.print_exc()
        tg.send_message(chat, f"Failed: {str(e)[-500:]}")

def load_env(path=Path(__file__).resolve().parent.parent / ".env"):
    """Home-PC mode: read KEY=value lines from .env (values already set in the environment win)."""
    if not path.exists(): return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        k, v = line.split("=", 1); k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k): os.environ[k] = v

def serve():
    """Always-on mode (home PC). Long-polls Telegram, so a link is picked up within a second or two instead of waiting for GitHub's schedule.
    Messages are confirmed before work starts (at-most-once, like the Actions mode), so a crash never repeats a job forever."""
    load_env()
    import socket
    global _LOCK
    _LOCK = socket.socket(socket.AF_INET, socket.SOCK_STREAM)   # one copy per PC: a second window would fight the first for messages
    try: _LOCK.bind(("127.0.0.1", int(os.environ.get("CLIPCUT_LOCK_PORT", "47321"))))
    except OSError: print("ClipCut is already running in another window, so this one is closing.", flush=True); sys.exit(3)
    if not os.environ.get("TELEGRAM_BOT_TOKEN"): sys.exit("TELEGRAM_BOT_TOKEN is missing. Run setup.bat again, or open the .env file and paste it.")
    if not os.environ.get("ALLOWED_USER_ID"): print("Note: ALLOWED_USER_ID is empty, so the bot will reply with your Telegram ID and do nothing else until you add it to .env.", flush=True)
    offset, warned = None, False
    print(time.strftime("%H:%M:%S"), "ClipCut is running. Send a link to the bot in Telegram. Leave this window open.", flush=True)
    while True:
        try:
            res = tg.api("getUpdates", timeout=50, allowed_updates=["message"], **({"offset": offset} if offset else {}))
        except Exception as e:
            print(time.strftime("%H:%M:%S"), "Telegram not reachable (internet down?), retrying:", repr(e)[:120], flush=True); time.sleep(10); continue
        if not res.get("ok"):
            d = str(res.get("description"))
            if "Conflict" in d and not warned:
                print("Telegram says another copy is reading this bot's messages (the GitHub Actions schedule, or this bot opened twice). Turn the other one off.", flush=True); warned = True
            else: print(time.strftime("%H:%M:%S"), "getUpdates:", d, flush=True)
            time.sleep(10); continue
        ups = res["result"]
        if not ups: continue
        offset = max(u["update_id"] for u in ups) + 1
        jobs = jobs_from(ups)
        try: tg.api("getUpdates", timeout=0, offset=offset, allowed_updates=["message"])   # confirm before working
        except Exception: pass
        for j in jobs:
            print(time.strftime("%H:%M:%S"), "job:", (j.get("text") or "video file")[:120], flush=True)
            tg.send_message(j["chat_id"], "Got it. Starting now. I'll message you at each step.")
            t = time.time(); run_job(j)
            print(time.strftime("%H:%M:%S"), f"job finished in {time.time() - t:.0f}s", flush=True)

def _gh_dispatch(workflow, inputs=None):
    import requests
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    r = requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches", timeout=30,
                      headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
                      json={"ref": os.environ.get("GITHUB_REF_NAME", "main"), **({"inputs": inputs} if inputs else {})})
    if r.status_code >= 300: raise RuntimeError(f"GitHub dispatch HTTP {r.status_code}: {r.text[:200]}")

def listen(minutes="350"):
    """Runs inside a GitHub Actions job for up to ~6 hours: long-polls Telegram (a link is seen within a second), replies at once,
    and starts a separate clipper run for each link through workflow_dispatch, so links never wait for the delayed cron. Hands over to a fresh listener at the end."""
    end = time.time() + float(minutes) * 60
    offset = None
    print(time.strftime("%H:%M:%S"), f"listening for {minutes} min", flush=True)
    while time.time() < end:
        try:
            res = tg.api("getUpdates", timeout=min(50, max(1, int(end - time.time()))), allowed_updates=["message"], **({"offset": offset} if offset else {}))
        except Exception as e:
            print("getUpdates error:", repr(e)[:150], flush=True); time.sleep(5); continue
        if not res.get("ok"):
            print("getUpdates:", res.get("description"), flush=True); time.sleep(5); continue
        ups = res["result"]
        if not ups: continue
        offset = max(u["update_id"] for u in ups) + 1
        jobs = jobs_from(ups)
        try: tg.api("getUpdates", timeout=0, offset=offset, allowed_updates=["message"])   # confirm first: at-most-once
        except Exception: pass
        for j in jobs:
            try:
                _gh_dispatch("clipper.yml", {"job": json.dumps(j)})
                tg.send_message(j["chat_id"], "Got it, working on it now. A fresh server is starting (about 30 seconds), then I'll message you at each step.")
                print(time.strftime("%H:%M:%S"), "dispatched:", (j.get("text") or "video file")[:100], flush=True)
            except Exception as e:
                print("dispatch failed:", repr(e)[:200], flush=True)
                tg.send_message(j["chat_id"], f"Got your link, but I couldn't start the clipping server: {str(e)[:300]}. Please send it again in a minute.")
    try: _gh_dispatch("listener.yml"); print("handed over to a new listener", flush=True)
    except Exception as e: print("handover dispatch failed (the 30-min schedule will restart me):", repr(e)[:150], flush=True)

def from_input():
    """Clipper run started by the listener (or by hand with a job): take the job from JOB_JSON instead of polling Telegram."""
    allowed = os.environ.get("ALLOWED_USER_ID", "").strip()
    try: j = json.loads(os.environ.get("JOB_JSON") or "{}")
    except Exception: j = {}
    if str(j.get("chat_id")) == "owner": j["chat_id"] = int(allowed) if allowed.isdigit() else allowed
    ok = bool(allowed) and str(j.get("chat_id")) == allowed and (j.get("file_id") or re.search(r"https?://", j.get("text") or ""))
    if not ok:
        print("job input rejected (missing, or not from ALLOWED_USER_ID)"); JOBS.write_text("[]"); set_output("has_jobs", "false"); return
    j = {"chat_id": j["chat_id"], "text": j.get("text") or "", "file_id": j.get("file_id")}
    JOBS.write_text(json.dumps([j]))
    tg.send_message(j["chat_id"], "Server is up. Downloading the video now…")
    set_output("has_jobs", "true")

def fail():
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else []
    for j in jobs: tg.send_message(j["chat_id"], "The run crashed before finishing. Please send it again. If it keeps failing, check the Actions tab in the repo.")

if __name__ == "__main__":
    {"peek": peek, "process": process, "fail": fail, "serve": serve, "listen": listen, "from_input": from_input}[sys.argv[1]](*sys.argv[2:])
