# telegram-clipper
Telegram bot that cuts 3-5 short clips from a podcast/stream link and returns them with burned-in captions and X captions.
Runs free on GitHub Actions (public repo). See SETUP.md. Pipeline: `clipper/bot.py` (Telegram) -> `download.py` -> `transcribe.py` (Groq Whisper, local faster-whisper fallback) -> `pick.py` (Gemini/Groq free tiers, heuristic fallback) -> `render.py` (ffmpeg + libass) -> `captions.py`.
Local test: `python -m clipper.pipeline FILE "9:16 clips=3 speaker=Name from=21:30 to=28:30" --out out-test`; offline checks: `python scripts/test_pick.py`, `python scripts/test_bot.py`.

## Hook-first picking
`clipper/hooks.py` + `clipper/pick.py`: every clip must open on a standalone hook sentence (number/money, contrarian claim, story cold-open, direct "you", famous name), never on filler ("so", "yeah", "um", "and") or mid-thought, and must end on a complete sentence (the payoff). Score = 40% hook in the first ~3 s, 25% payoff, 15% works without visuals, 20% finance relevance. Each clip is sent with a hook score (0-100), the exact opening line and a 5-8 word on-screen headline. Cuts land on word boundaries.
Research links: help.opus.pro/docs/article/virality-score, marcandrews.com/opusclip-virality-score-what-it-measures, fluxnote.io/blog/short-form-hook-library-500-viral-videos, blog.redhub.ai/first-3-seconds-of-a-video, reelstck.com/blog/anatomy-of-a-3-second-viral-hook


## Clip length, pause removal, voice clean-up
- `len=short|medium|long` in the message picks clips of about 15-30 s, 30-45 s or 45-58 s (measured after pause removal). Default: best fit, 12-58 s. Clips are always under 60 s.
- Pauses over 0.6 s between words are shortened (0.14 s of the original kept each side), only where the audio is really quiet, never more than 20% of a clip. Captions and the face-tracking crop are computed on the trimmed cut so they stay in sync. `trim=off` keeps every pause.
- The voice gets a light chain before the -14 LUFS pass: 80 Hz high-pass, adaptive light denoise (afftdn), small mud cut and presence lift, 1.5:1 compression. If ffmpeg refuses a step, the bot falls back to the plain cut.
- The Telegram caption shows the score split into hook, payoff, standalone and finance, plus a one-line reason.

## Look (title card, split screen, captions)
- The hook title is a black Poppins ExtraBold, all-caps title on a white rounded card (Pillow PNG, `clipper/titlecard.py`), shown for the whole clip, two balanced lines (three only for long titles). 9:16: centred on the frame (type up to 92 px, card up to ~74% wide); if the speaker's chin would sit under the card the crop zooms in up to 1.4x so the face stays above it. 16:9: smaller card in the upper middle, moved just above the captions if a face is up there.
- Running captions (73 px on 9:16, 65 px on 16:9) show from the first frame, in the safe zone, directly under the card.
- When two people are reliably in the same frame and both speak, the 9:16 is stacked: left person on top, right person below, card on the seam. Alternating single-person shots keep the normal single tracked crop. `speaker=Host & Guest` adds name tags (top = first name).
- Baked-in flat bars around the picture (letterbox, pillarbox, padding) are cropped away before anything else. The handle badge and name tags are PNG overlays; no libass opaque boxes are used.
