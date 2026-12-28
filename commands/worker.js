// Answers the bot's commands at once. Runs as a free Cloudflare Worker: Telegram calls it for every
// message. Settings (Variables and Secrets): TELEGRAM_TOKEN, TELEGRAM_CHAT, WEBHOOK_SECRET,
// and optionally REPO and GITHUB_TOKEN.

const HELP = `Команды:
/last — последний выпуск
/list — прошлые выпуски
/release 1.9.3 — выпуск по номеру
/help — эта подсказка`;

const escape = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const day = (iso) => iso.slice(0, 10).split("-").reverse().join(".");
const size = (n) => (n >= 104858 ? `${(n / 1048576).toFixed(1)} МБ` : `${Math.max(1, Math.round(n / 1024))} КБ`);

function plain(text) {
  return (text || "")
    .replace(/\r/g, "")
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/!\[[^\]]*\]\([^)]*\)|<[^>]+>/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^.*\b[0-9a-fA-F]{64}\b.*$\n?|^\W*SHA-?256\W*$\n?/gm, "")
    .replace(/^\|[\s|:-]*\|\s*$\n?/gm, "")
    .replace(/^\|(.*)\|\s*$/gm, (_, row) => row.split("|").map((c) => c.trim()).join(" — "))
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/^(\s*)[-*]\s+/gm, "$1• ")
    .replace(/\*\*|`/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

async function releases(env) {
  const headers = { "User-Agent": "release-bot", Accept: "application/vnd.github+json" };
  if (env.GITHUB_TOKEN) headers.Authorization = `Bearer ${env.GITHUB_TOKEN}`;
  const repo = env.REPO || "axelsadovv/Axel-Keys";
  const r = await fetch(`https://api.github.com/repos/${repo}/releases?per_page=30`, { headers });
  if (!r.ok) throw new Error(`GitHub ${r.status}`);
  // Newest first.
  return (await r.json()).filter((x) => !x.draft).sort((a, b) => b.published_at.localeCompare(a.published_at));
}

function card(release) {
  const head = `📦 <b>${escape(release.name || release.tag_name)}</b> · ${day(release.published_at)}\n` +
    `<a href="${escape(release.html_url)}">Открыть выпуск</a>`;
  const files = release.assets.map((a) =>
    `• <a href="${escape(a.browser_download_url)}">${escape(a.name)}</a> — ${size(a.size)}`);
  const tail = files.length ? `<b>Файлы выпуска</b>\n${files.join("\n")}` : "";
  // Telegram takes 4096 characters.
  const room = 4096 - head.length - tail.length - 10;
  let notes = plain(release.body);
  if (escape(notes).length > room) {
    while (notes && escape(notes).length > room - 1) notes = notes.slice(0, -50);
    notes = notes && `${notes.trimEnd()}…`;
  }
  return [head, escape(notes), tail].filter(Boolean).join("\n\n");
}

export async function reply(text, env) {
  const [first, argument = ""] = text.trim().split(/\s+/);
  const command = first.split("@")[0].toLowerCase();
  if (command === "/help" || command === "/start") return HELP;
  if (!["/last", "/list", "/release"].includes(command)) return null;
  const all = await releases(env);
  if (!all.length) return "Выпусков пока нет.";
  if (command === "/last") return card(all[0]);
  if (command === "/list") {
    const rows = all.slice(0, 15).map((r) =>
      `• <a href="${escape(r.html_url)}">${escape(r.tag_name)}</a> — ${day(r.published_at)}`);
    return `<b>Прошлые выпуски</b>\n${rows.join("\n")}\n\nПодробнее: /release номер`;
  }
  if (!argument) return `Напишите номер: /release ${escape(all[0].tag_name.replace(/^v/, ""))}`;
  const wanted = argument.toLowerCase().replace(/^v/, "");
  const found = all.find((r) => r.tag_name.toLowerCase().replace(/^v/, "") === wanted);
  return found ? card(found) : "Такого выпуска нет. Список: /list";
}

export default {
  async fetch(request, env) {
    // Only Telegram knows the secret, so nobody else can make the bot speak.
    if (!env.WEBHOOK_SECRET || request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET)
      return new Response("no", { status: 403 });
    const message = (await request.json()).message;
    // The bot answers in its own group only.
    if (!message?.text || String(message.chat.id) !== String(env.TELEGRAM_CHAT)) return new Response("ok");
    let text;
    try {
      text = await reply(message.text, env);
    } catch {
      text = "GitHub сейчас не отвечает, попробуйте позже.";
    }
    if (text) {
      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: message.chat.id, text, parse_mode: "HTML",
          message_thread_id: message.is_topic_message ? message.message_thread_id : undefined,
          link_preview_options: { is_disabled: true },
        }),
      });
    }
    return new Response("ok");
  },
};
