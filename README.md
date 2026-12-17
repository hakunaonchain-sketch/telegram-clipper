# Under 1 minute only (Dec 17 2026)
Every clip ClipCut delivers is **under 60 seconds**, so it fits X as well as TikTok, Shorts and Reels. This overrides the brief's 60-90 s and 90-180 s tiers and the older 60-150 s `story` clips.
- **Plan:** the source window of each clip (first word minus up to 0.10 s, to last word plus up to 0.25 s) is kept at **58.0 s or less** (`elite.HARD_MAX_S`). The RAW 16:9 X clip is exactly this window, and the edited 16:9 clip is this window minus removed pauses.
- **Selection prompt:** asks the model for clips of 20-57 s and to pick the self-contained part of a longer story, or skip it.
- **Clamping:** a longer moment is ended earlier, on the latest sentence that completes a thought and keeps the window within 58 s (`elite.clamp_under_minute`), before the first-time-viewer review, so the review judges the clip as delivered. If no such ending keeps at least ~20 s, the moment is rejected with the reason. A review fix can never push a clip back over the limit. Cuts are never mid-sentence or mid-word.
- **Render/export:** the edited render and the raw X render refuse a window of 59 s or more; QC fails an edited clip that measures 59 s or more; after export, if the edited clip or the raw X clip measures **59.0 s or more** (`EXPORT_MAX_S`), the clip is not delivered. So every exported .mp4 is strictly under 60.0 s.
- Tests: `python scripts/test_xstory.py`.

# @katsuxbt X strategy (added Dec 17 2026, on top of the elite brief)
The elite brief above still governs selection quality, the edited 16:9 clip, the clip card and the section-8 QC. On top of it, each delivered clip now also gets the @katsuxbt X package (clipper/xstory.py):
- **Story-first ranking**: moments are ranked by a story score computed on the transcript (money figures, business deals, conflict, regret, candid admissions, story arc, names that appear in the video's title/description; generic tips lose points) plus a preference for tight 25-60 s clips, then the brief's own scores. The selection prompt also asks for self-contained money/conflict stories told by a recognisable speaker. Nothing is cut mid-sentence.
- **RAW 16:9 FOR X**: a second 1920x1080 file per clip, the clip's source window exactly as spoken, with no subtitles, no zoom, no overlays and no pause cuts (audio only loudness-normalised to -14 LUFS). One fast extra encode per clip.
- **X caption** (main post): one news-style hook sentence, `<Speaker> says/reveals <surprising money figure, stake or conflict>`, then 3-6 quotes copied word for word from the raw clip's transcript, each with a speaker label. Model quotes that are not verbatim are dropped; if the model's hook fails the checks (speaker, verb, numbers that are not in the clip), the hook is built from the speaker's own words. An unknown speaker shows as [Speaker].
- **X first self-reply** (credit), sent as its own message: `via @show` and `ft. @guest`. Handles come only from the video metadata (yt-dlp info json) or the optional `speaker=` / `show=@handle` options; otherwise `[add @handle]`.

# ClipCut (telegram-clipper): elite clipping brief

Since Dec 13 2026 the bot follows Hakuna's elite clipping brief word for word. The exact brief text is clipper/brief_verbatim.md and is the system prompt for both the selection pass and the first-time-viewer review. clipper/elite.py also enforces each section in code: 16:9 1920x1080 only (a vertical or square source gets the section-1 notice), whole-transcript analysis with no fixed clip count, sentence-boundary cuts with a transcript diff proving no meaning-changing word is dropped or reordered, 20-180 s tiers (capped under 60 s since Dec 17 2026), word-for-word subtitles kept off faces, the section-7 clip card, and the section-8 QC that rejects failing clips and says why. Tests: python scripts/test_elite.py. Optional secret YT_COOKIES (cookies.txt text) for when YouTube bot-checks GitHub's servers.

# telegram-clipper
Telegram bot (the first one we built, `@hakunaonchain-sketch/telegram-clipper`) that cuts clips from a podcast/stream link and sends them back for X. Runs free on GitHub Actions (public repo). See SETUP.md.

## DEFAULT: the @Yonann X clipping system (reset of 2026-12-11)
The default pipeline now copies what the research on **@Yonann** found (`/workspace/research/yonann-study`: 154 original video posts, Jan-Dec 2026; median 51 s, best impressions at 60-90 s, raw unedited 16:9 source video at 1920x1080, loudness measured -12.9 / -13.1 / -16.5 LUFS on his three newest downloaded clips, quote-led captions with the credit in a self-reply). Send a link or a video and you get, per clip:
1. **The video**: RAW 16:9 (1920x1080), **45-90 s** (a story that needs it may run to ~110 s), no captions, no hook banner, no overlay, **no pause chopping** (the source window exactly as spoken), audio normalised to **-13 LUFS** (no voice filters). Cuts sit on word boundaries with about 120 ms of breath before the first word and 150 ms after the last.
2. **Its @Yonann score (0-100)**, and the one-line reason.
3. **The X caption to paste**: line 1 `<Speaker> says <concrete surprising claim>` (about 80-110 characters, no full stop, no hashtags, no emoji, no CTA), a blank line, then **3 (or 4) exact quotes** from the clip, each in double quotes as its own paragraph (about 500-650 characters in total).
4. **The self-reply to paste under it**: `ft. @speaker @show` (or `ft. Name | @show` when a handle is unknown).

### Moment scoring: the 100-point rubric (`clipper/hooks.py`, `y_signals`, used by `pick.pick_x`)
| Part | Points | What earns it (computed on the real transcript) |
|---|---|---|
| Concrete surprising claim | 25 | the first ~5 s carry a number/amount, a named person or company, a claim verb (paid, lost, refused...), a first-person story open or personal stakes; a host question, a welcome or generic praise ("generous, funny, articulate") costs points |
| Personal / financial stakes | 20 | money amounts, family/fear/debt/job words, money terms across the clip |
| Unexpected revelation | 15 | confessions and turns ("I never told", "turned out", "I had no idea", "I almost") |
| Strong contrarian take | 10 | "everyone thinks / most people ... but", "overrated", "stop doing", "myth" |
| Complete story + punchline | 20 | ends on a complete sentence (not a question), lands on a payoff, narrative progression (then / but / until), 3+ sentences |
| Clean open | 6 | does not start on a host question, filler or mid-thought; first sentence lands within ~5 s |
| Length fit | 4 | 45-90 s full marks, 30-45 s or 90-110 s half |
When an AI key is available the model also scores the five content parts (1-10) and the code blends them 50/50 with the rule score (a model can lift a part by at most 40% of its maximum, and the rules alone must reach 30), so an over-generous model can never turn filler into a pick. **Anything under 50/100 is skipped**: if nothing in the video scores 50+, the bot says so instead of sending a weak clip (the failure on 2026-12-11 was a Warren Buffett clip that opened on a 10 s host question and 15 s of generic praise). Host set-up questions, welcomes and filler openers can never be the first line of a clip. Evidence for each weight is in the research folder; the weights themselves are our reading of it (assumption, to be tuned on real results).

### Message options
```
https://youtu.be/... speaker=Simu Liu @SimuLiu show=@KinoTv clips=3 len=long from=20:00 to=45:00
```
- `speaker=Name` (optional `@handle`): used in the hook and the `ft.` line. `speaker=Host & Guest` uses the guest. Without it the hook shows `[Speaker]` and the bot warns you.
- `show=ShowName` or `show=@handle`: the podcast/show for the `ft.` line.
- `clips=1..5`, `from=` / `to=`: as before.
- `len=short | medium | long`: about 25-45 s, 45-70 s or 70-110 s (default 45-90 s, falling back to a complete 30-45 s story only if there is no 45 s one). `story`: was 60-150 s raw 16:9; since Dec 17 2026 capped under 60 s like every clip.
- `badge`: add a small `@hakuna_clips` watermark (clean by default).
- `vertical` (also `tiktok`, `shorts`, `reels`, `9:16`): ONLY when you want TikTok/Shorts. Runs the older finance pipeline below (clips under 60 s: raw 16:9 for X plus a captioned 9:16 with a 3 s hook, text and hashtags). `raw`/`nocap` is the older raw mode (both ratios, dead air cut).

### Caption rules (`clipper/captions.py`, `yonann_caption`)
Hook: a model line is used only if it starts with the speaker, says it, is 60-125 characters, has no full stop, hashtag, emoji, question, CTA or cliche, and every number in it is in the clip (digit or spoken word). Otherwise the hook is `<Speaker> says "<their own opening words>"`, cut to about 100 characters, and the bot tells you to rewrite it. Quotes: whole transcript sentences (neighbouring sentences are joined, never reworded), opening claim + strongest line + punchline, the closing full stop dropped as in his posts; **every quote is re-verified against the clip's transcript** (`verify_quote`: same words, same order, uninterrupted) and a quote that fails is dropped, never invented or paraphrased.

### Tests
`python scripts/test_yonann.py` (scorer, host-setup rejection, 45-90 s window and `len` overrides, caption + `ft.` reply with quote verification, options, a real synthetic FFmpeg render checked for 1920x1080, no subtitles/overlay/cuts, -13 LUFS, and the Telegram delivery order), plus the older `test_bot.py`, `test_hooks.py`, `test_layout.py`, `test_pick.py`, `test_platform.py` (legacy `vertical` pipeline), `test_raw.py`.
Local run: `python -m clipper.pipeline FILE "speaker=Name show=@Show clips=2" --out out-test`.

# Older pipelines (kept for `vertical` / `raw`)
Telegram bot that cuts 3-5 short clips from a podcast/stream link and returns them with burned-in captions and X captions.
Runs free on GitHub Actions (public repo). See SETUP.md. Pipeline: `clipper/bot.py` (Telegram) -> `download.py` -> `transcribe.py` (Groq Whisper, local faster-whisper fallback) -> `pick.py` (Gemini/Groq free tiers, heuristic fallback) -> `render.py` (ffmpeg + libass) -> `captions.py`.


## Hook-first picking (older finance pipeline)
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
Default now: **FOR X** = 16:9 raw (untouched source window on its own cut: no captions, badge, overlay or pause cuts) + storytelling X caption (1-2 sentence story hook naming the speaker, then 2-4 exact quotes with speaker labels), and **FOR TIKTOK / SHORTS** = 9:16 captioned, pauses shortened, with TikTok/Shorts text + hashtags. Moments are picked finance-story-first (crashes, wealth won/lost, candid founder/investor confessions, full arc). `story` = X-only raw 16:9 clip (was 60-150 s; under 60 s since Dec 17 2026). `raw` mode is unchanged. Test: `python scripts/test_platform.py`.

## Running on your own Windows PC
See [README-WINDOWS.md](README-WINDOWS.md): double-click `setup.bat`, then the bot runs as an always-on long-polling process (`python -m clipper.bot serve`) that starts at login. Turn the GitHub Actions schedule off once it works, so only one copy reads the bot's messages.
