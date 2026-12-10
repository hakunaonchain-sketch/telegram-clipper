# Setup on your phone (about 20 minutes, all free, no card)

You need: Telegram, a browser, an email address.
Keep the three secrets (bot token, Groq key, Gemini key) private. Never send them in a chat or post them anywhere.

## 1. Create the bot (Telegram)
1. Open Telegram, search **@BotFather**, open it (blue tick).
2. Send `/newbot`.
3. Name it, for example `Hakuna Clipper`.
4. Username must end in `bot`, for example `hakuna_clipper_bot`.
5. BotFather sends a long token like `123456:ABC...`. Long-press it and copy. Save it in a private note. This is `TELEGRAM_BOT_TOKEN`.

## 2. Free AI keys (2 minutes each)
- **Groq** (transcribes speech, backup AI): go to console.groq.com, sign up, open **API Keys**, tap **Create API Key**, copy it. This is `GROQ_API_KEY`.
- **Gemini** (picks the moments): go to aistudio.google.com/apikey, sign in with Google, **Create API key**, copy it. This is `GEMINI_API_KEY`.
- You only need one of them to start, but Groq is the important one. With neither, the bot still works using a simple fallback picker, but it picks worse.

## 3. GitHub account and repo
1. Sign up at github.com (free).
2. Easiest: ask Boba to create a **public** repo called `telegram-clipper` with the project files and give you its link. Public matters: GitHub gives unlimited free run time on public repos. Your keys stay secret, they are never in the code.
3. If doing it by hand instead: github.com, tap **+**, **New repository**, name `telegram-clipper`, **Public**, Create. Then **Add file, Create new file** and paste each file from this project. Typing a name like `clipper/bot.py` creates the folder. Files needed: everything in `clipper/`, `.github/workflows/clipper.yml`, `requirements.txt`. The fonts are downloaded automatically.

## 4. Add the secrets (GitHub)
In your repo: **Settings, Secrets and variables, Actions, New repository secret**. Add one at a time (name exactly as written):
- `TELEGRAM_BOT_TOKEN` = the BotFather token
- `GROQ_API_KEY` = your Groq key
- `GEMINI_API_KEY` = your Gemini key

(On a phone browser, tap the menu and choose "Desktop site" if Settings is hidden.)

## 5. Turn it on
1. Repo, **Actions** tab, tap **I understand my workflows, enable them** if asked.
2. Tap **clipper** on the left, then **Run workflow**, **Run workflow**. A green tick means it works.
3. From now on GitHub checks Telegram by itself roughly every 5 minutes.

## 6. Lock it to you (important)
1. Open your bot in Telegram and send `/start`.
2. Within about 5 minutes it replies: "This bot is private. Your Telegram ID is 123456789".
3. In the repo add one more secret: `ALLOWED_USER_ID` = that number.
4. Send `/start` again. It now replies "Ready." That's it.

## Using it
Send a link or a video file under 20 MB.
- Links: Google Drive (set sharing to "Anyone with the link"), YouTube (may be blocked, see below), most direct video links.
- Files over 20 MB: Telegram does not let bots download them. Put the file in Google Drive and send the link.

Add options in the same message:
- `9:16` for vertical (default is 16:9)
- `clips=4` (1 to 5)
- `speaker=DegenLotus` (the name used in the captions and hook)
- `from=20:00 to=45:00` (only look at that part of a long video)

Example: `https://drive.google.com/file/d/XXXX/view 16:9 clips=5 speaker=DegenLotus`

Tip: for a long stream, use `from=` and `to=` for the part you care about. It is faster and uses less of the free AI quota.

You get each clip as a video, then its X caption as a text message, and the timestamps from the original video.

## Honest limits
- Takes 5 to 15 minutes, because it runs on a free server that is only checked every ~5 minutes.
- YouTube links often fail: YouTube blocks GitHub's servers. Google Drive links are reliable.
- The bot does not know who is talking. It uses the name you give with `speaker=`. If a call or second voice is on stream, check the clip before posting.
- 9:16 puts the 16:9 video in the middle on a blurred background (no face-tracking crop yet).
- Free AI limits can run out. Then it falls back to a simple picker and tells you ("heuristic"). Its picks and hooks are weaker, so read them before posting.
- Hooks written by the AI are checked against the clip (numbers, names, a real supporting quote, no flipped hedges). Read every hook. Quotes are copied word for word from the transcript.
- Whisper can mishear (names, tickers like SOL). Check quotes against the audio.
