# Optional: Telegram webhook on Cloudflare Workers

This is the alternative to the `listener` workflow. A Telegram webhook calls the free Cloudflare Worker in `worker.js`, and the Worker starts one `clipper` run per link. Pickup is just as fast, and nothing runs between links. Use it only if the listener ever has to be switched off.

It needs a free Cloudflare account (no card). Use the listener **or** the webhook, never both: while a webhook is set, Telegram refuses getUpdates.

1. In the Cloudflare dashboard, go to **Workers & Pages > Create > Worker**. Paste `worker.js` and deploy it. Note its URL, `https://<name>.<account>.workers.dev`.
2. In the Worker's **Settings > Variables**, add these as secrets:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_SECRET`, a long random string
   - `ALLOWED_USER_ID`
   - `GH_REPO` = `hakunaonchain-sketch/telegram-clipper`
   - `GH_TOKEN`, a GitHub fine-grained token for this repo only, with **Actions: Read and write**
3. Test it: `curl -X POST <url> -H 'X-Telegram-Bot-Api-Secret-Token: wrong'` must return 403.
4. Disable the `listener` workflow in the Actions tab.
5. Set the webhook: `curl "https://api.telegram.org/bot<TOKEN>/setWebhook?url=<worker url>&secret_token=<TELEGRAM_SECRET>&allowed_updates=%5B%22message%22%5D"`
6. To roll back: `curl "https://api.telegram.org/bot<TOKEN>/deleteWebhook"`, then enable the listener workflow again.
