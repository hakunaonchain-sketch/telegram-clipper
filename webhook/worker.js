// Optional alternative to the listener workflow: a Telegram webhook on a free Cloudflare Worker that starts one clipper run per link.
// Use it only if the always-on listener has to go (for example GitHub objects to it). Needs a free Cloudflare account. Setup: webhook/README.md.
// Worker secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_SECRET (any random string, also given to setWebhook), ALLOWED_USER_ID,
//                 GH_TOKEN (fine-grained token, this repo only, "Actions: read and write"), GH_REPO (e.g. hakunaonchain-sketch/telegram-clipper)
export default {
  async fetch(req, env) {
    if (req.method !== "POST") return new Response("ok");
    if (req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TELEGRAM_SECRET) return new Response("forbidden", { status: 403 });
    const u = await req.json().catch(() => ({}));
    const m = u.message || {};
    const chat = m.chat && m.chat.id, uid = String((m.from || {}).id || "");
    if (!chat) return new Response("ok");
    const tg = (method, body) => fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    if (uid !== String(env.ALLOWED_USER_ID)) { await tg("sendMessage", { chat_id: chat, text: `This bot is private. Your Telegram ID is ${uid}.` }); return new Response("ok"); }
    const text = (m.text || m.caption || "").trim();
    const vid = m.video || ((m.document || {}).mime_type || "").startsWith("video") && m.document;
    if (!vid && !/https?:\/\//.test(text)) { await tg("sendMessage", { chat_id: chat, text: "Send a video link (YouTube, Google Drive, direct video URL) or a video file under 20 MB." }); return new Response("ok"); }
    if (vid && (vid.file_size || 0) > 20 * 1024 * 1024) { await tg("sendMessage", { chat_id: chat, text: "That file is over 20 MB and Telegram doesn't let bots download it. Share it as a Google Drive link instead." }); return new Response("ok"); }
    const job = JSON.stringify({ chat_id: chat, text, file_id: vid ? vid.file_id : null });
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/clipper.yml/dispatches`, {
      method: "POST", headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "clipcut-webhook" },
      body: JSON.stringify({ ref: "main", inputs: { job } }) });
    await tg("sendMessage", { chat_id: chat, text: r.ok ? "Got it, working on it now. A fresh server is starting (about 30 seconds), then I'll message you at each step."
                                                         : `Got your link, but I couldn't start the clipping server (GitHub ${r.status}). Please send it again in a minute.` });
    return new Response("ok");
  },
};
