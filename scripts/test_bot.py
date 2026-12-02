"""Offline test of bot.peek with a fake Telegram (no token needed). Run: python scripts/test_bot.py"""
import sys, os, json, tempfile; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RUNNER_TEMP"] = tempfile.mkdtemp(); os.environ["ALLOWED_USER_ID"] = "42"
from clipper import bot, tg
sent = []
def U(i, uid, text=None, video=None):
    m = {"from": {"id": uid}, "chat": {"id": uid}}
    if text: m["text"] = text
    if video: m["video"] = video
    return {"update_id": i, "message": m}
ups = [U(1, 7, "hi"), U(2, 42, "/start"), U(3, 42, "https://youtu.be/x 9:16 clips=3"), U(4, 42, video={"file_id": "a", "file_size": 30_000_000}),
       U(5, 42, video={"file_id": "b", "file_size": 5_000_000}), U(6, 42, "hello there")]
confirmed = []
tg.get_updates = lambda offset=None: confirmed.append(offset) or {"ok": True, "result": [] if offset else ups}
tg.send_message = lambda c, t: sent.append((c, t[:60]))
bot.peek()
jobs = json.load(open(bot.JOBS))
assert [j["file_id"] for j in jobs] == [None, "b"] and confirmed == [None, 7], (jobs, confirmed)
for s in sent: print(s)
print("OK jobs:", jobs)
