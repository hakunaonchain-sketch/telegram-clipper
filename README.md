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

## Hooks (Telegram message, X caption, TikTok text)
There is no on-screen title any more: the hook lives in the message and the post text. After the clips are picked, one small model call per job writes about 6 hook options per clip (number reveal, contrarian, named authority + reveal, stakes, curiosity gap, story open), each with the exact quote it is built from. The code then checks every option against that clip's own transcript: numbers and names must be in the clip, the quote must be real, a hedge ("could", "I think") can't become a flat claim, a "never" can't be dropped, and AI-sounding words and engagement bait are rejected. Options are 4-8 words, scored 0-100 (specificity, curiosity, stakes, human voice, truth) and ranked; clips in one job are pushed to sound different from each other. Telegram shows the top 3. X caption and TikTok text start with the best hook, then a one-line news sentence. With no model available the bot falls back to verbatim windows of the transcript. Research: `hook-research.md` (round 2).

## Look (split screen, captions)
- Running captions (73 px on 9:16, 65 px on 16:9) show from the first frame, in the safe zone. 9:16: just under the speaker's chin (clear of the handle badge, inside the safe box); on the seam when two people are stacked. 16:9: lower third.
- When two people are reliably in the same frame and both speak, the 9:16 is stacked: left person on top, right person below. Alternating single-person shots keep the normal single tracked crop. `speaker=Host & Guest` adds name tags (top = first name).
- Baked-in flat bars around the picture (letterbox, pillarbox, padding) are cropped away before anything else. The handle badge and name tags are PNG overlays; no libass opaque boxes are used.

## Speed
Both outputs of a clip render at the same time; x264 `veryfast` at CRF 19; Whisper chunks upload in parallel; the pick call no longer writes titles (a second small call does, only for the chosen clips); a static ffmpeg build is downloaded (about 3 s) instead of apt (about 30 s), with apt as the fallback, while pip installs in parallel. Actions: "Run workflow" has a `warm_install` switch that runs the install steps so you can time them.

## Raw mode (`raw` or `nocap`)
Add `raw` (or `nocap`) to the message, e.g. `https://youtu.be/... raw clips=3`. Same picking of payoff-ending moments, but: no subtitles, no hook text, no name tags, no badge (add `badge` to keep @hakuna_clips). Dead air over 0.45 s is cut to 120 ms of breath room each side, only between words and only where the audio is measured quiet; standalone um/uh/hmm of 0.2 s+ are cut; every join has a 30 ms audio fade; clips start about 120 ms before and end about 150 ms after the first and last word. Both 16:9 and face-tracked 9:16 are sent, then the exact transcript of the final cut as a message (a .txt file over 4096 characters): the words Whisper heard, only spacing, punctuation and capitals tidied, a paragraph at each long pause, no speaker labels (no diarization). The captioned mode is unchanged.

## Platform-smart output (X raw + TikTok/Shorts captioned)
Default now: **FOR X** = 16:9 raw (untouched source window on its own cut: no captions, badge, overlay or pause cuts) + storytelling X caption (1-2 sentence story hook naming the speaker, then 2-4 exact quotes with speaker labels), and **FOR TIKTOK / SHORTS** = 9:16 captioned, pauses shortened, with TikTok/Shorts text + hashtags. Moments are picked finance-story-first (crashes, wealth won/lost, candid founder/investor confessions, full arc). `story` = X-only raw 16:9 clip of 60-150 s. `raw` mode is unchanged. Test: `python scripts/test_platform.py`.
