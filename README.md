# telegram-clipper
Telegram bot that cuts 3-5 short clips from a podcast/stream link and returns them with burned-in captions and X captions.
Runs free on GitHub Actions (public repo). See SETUP.md. Pipeline: `clipper/bot.py` (Telegram) -> `download.py` -> `transcribe.py` (Groq Whisper, local faster-whisper fallback) -> `pick.py` (Gemini/Groq free tiers, heuristic fallback) -> `render.py` (ffmpeg + libass) -> `captions.py`.
Local test: `python -m clipper.pipeline FILE "9:16 clips=3 speaker=Name from=21:30 to=28:30" --out out-test`; offline checks: `python scripts/test_pick.py`, `python scripts/test_bot.py`.
