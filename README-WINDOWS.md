# Run ClipCut on your Windows laptop

On your laptop the bot picks up a link within a few seconds. On GitHub it can wait 30 minutes to 2 hours before it even starts. It also uses your home internet, which YouTube blocks much less often than GitHub's servers.

## Before you start: the 4 keys

setup.bat asks you to paste these. Keep them private and never send them in a chat.

| Key | Needed? | Where to get it |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Yes | In Telegram open **@BotFather**, send `/mybots`, tap your bot (@Cliponly_bot), then **API Token**, and copy it. **Don't tap "Revoke"**, because that breaks the token everywhere it's used, including Podcast Scout. |
| `ALLOWED_USER_ID` | Yes | Your Telegram number ID, so only you can use the bot. Message **@userinfobot** in Telegram and it replies with your ID. |
| `GROQ_API_KEY` | Yes | Go to **console.groq.com/keys** and tap **Create API Key**. It's free. It transcribes speech, and it's also the backup AI. |
| `GEMINI_API_KEY` | Recommended | Go to **aistudio.google.com/apikey** and tap **Create API key**. It's free, and it's the main AI that picks moments. It reads a whole long episode in one go, so long episodes are faster with it. |

## Setup (once, about 10 minutes)

1. Unzip **ClipCut-Windows.zip** to a simple folder such as `C:\ClipCut`. Avoid OneDrive and Desktop folders.
2. Double-click **setup.bat**. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
3. Let it install Python, ffmpeg and deno. If a Windows box asks for permission, click **Yes**.
4. Paste each key when it asks: right-click pastes, then press Enter.
5. When it asks "Start ClipCut now?", press Enter.

A window called **ClipCut bot** opens and says "ClipCut is running". Send the bot a YouTube or Google Drive link in Telegram and the clips arrive in that chat.

## Every day

- ClipCut **starts by itself** when you log in to Windows, as a minimised window. Leave that window open.
- If it ever crashes, it restarts itself after 15 seconds.
- **To stop it**, close the **ClipCut bot** window.
- **To start it by hand**, double-click **start-clipcut.bat**.
- The laptop must be on and awake. In **Settings > System > Power**, set "When plugged in, put my device to sleep after" to **Never**.
- **To stop it starting at login**, double-click `windows\uninstall-autostart.bat`.
- **To change a key**, run **setup.bat** again. It keeps what you already saved.

## Important: only one copy at a time

Only one copy of the bot can read Telegram messages at a time. Once the laptop bot works, the GitHub schedule must be turned off, which Boba will do with you. Until then, the same link can be grabbed by either one. If the window says "another copy is reading this bot's messages", the GitHub schedule is still on. Opening start-clipcut.bat twice on the same laptop is safe, because the second window just closes.

## If something goes wrong

- **"Download failed … Sign in to confirm you're not a bot":** YouTube refused that video. Send a Google Drive link instead, shared as "Anyone with the link".
- **Very long episodes without a Gemini key:** the free Groq AI reads the transcript in parts, about one part a minute, so picking takes about 10 minutes for a 1-hour episode. With a Gemini key it takes about 1 minute.
- **"Groq free hourly audio cap":** the bot then transcribes on your laptop instead. That's slower, but it works.
