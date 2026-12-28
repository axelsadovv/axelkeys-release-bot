"""Sends every new GitHub release of a repository to a Telegram group. Standard library only.

  python bot.py --preview    print the message for the latest release, send nothing
  python bot.py --chats      show the ids of the chats that have written to the bot
  python bot.py --test       send the latest release to the group
  python bot.py --webhook <address of the Worker>   switch the commands on
  python bot.py              send the releases that have not been sent yet

Settings come from the environment: TELEGRAM_TOKEN, TELEGRAM_CHAT, REPO, GITHUB_TOKEN (optional).
"""
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = os.environ.get("REPO") or "axelsadovv/Axel-Keys"
STATE = Path(__file__).with_name("state.json")
LIST = Path(__file__).with_name("releases.json")
LIMIT = 4096  # the longest message Telegram takes
FILES_SHOWN = 20
STATUS = {"added": "➕", "removed": "➖", "renamed": "🔀"}


def request(url, data=None, headers=None):
    head = {"User-Agent": "release-bot", **(headers or {})}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        head["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, body, head), timeout=30) as r:
        return json.load(r)


def github(path):
    head = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        head["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return request(f"https://api.github.com/repos/{REPO}/{path}", headers=head)


def telegram(method, data):
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        sys.exit("TELEGRAM_TOKEN is not set")
    try:
        return request(f"https://api.telegram.org/bot{token}/{method}", data)
    except urllib.error.HTTPError as e:
        # The address holds the token, so only Telegram's own explanation is printed.
        sys.exit(f"Telegram: {e.code} {e.read().decode(errors='replace')}")
    except urllib.error.URLError as e:
        sys.exit(f"Telegram: {e.reason}")


def releases():
    """Published releases, oldest first."""
    found = [r for r in github("releases?per_page=30") if not r["draft"]]
    return sorted(found, key=lambda r: r["published_at"])


def publish(found):
    """The list the commands read. From Cloudflare's shared addresses GitHub's API mostly refuses."""
    keep = ("name", "tag_name", "html_url", "published_at", "body")
    data = [{**{k: r[k] for k in keep},
             "assets": [{k: a[k] for k in ("name", "browser_download_url", "size")} for a in r["assets"]]}
            for r in found]
    LIST.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def plain(text):
    """Release notes without pictures and markup, as ordinary text."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^(\s*)[-*]\s+", r"\1• ", text, flags=re.M)
    # Checksums are noise in a chat, and Telegram has no tables.
    text = re.sub(r"^.*\b[0-9a-fA-F]{64}\b.*$\n?|^\W*SHA-?256\W*$\n?", "", text, flags=re.M)
    text = re.sub(r"^\|[\s|:-]*\|\s*$\n?", "", text, flags=re.M)
    text = re.sub(r"^\|(.*)\|\s*$", lambda m: " — ".join(c.strip() for c in m[1].split("|")), text, flags=re.M)
    text = text.replace("**", "").replace("`", "").replace("\r", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def size(n):
    return f"{n / 1048576:.1f} МБ" if n >= 104858 else f"{max(1, round(n / 1024))} КБ"


def changed(previous, tag):
    """The block about files changed since the previous release, or nothing if GitHub cannot compare."""
    if not previous:
        return ""
    try:
        files = github(f"compare/{previous}...{tag}").get("files", [])
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return ""
        raise
    if not files:
        return ""
    lines = [f"{STATUS.get(f['status'], '✏️')} {html.escape(f['filename'])}" for f in files[:FILES_SHOWN]]
    if len(files) > FILES_SHOWN:
        lines.append(f"…и ещё {len(files) - FILES_SHOWN}")
    link = f"https://github.com/{REPO}/compare/{previous}...{tag}"
    count = f"{len(files)}+" if len(files) >= 300 else str(len(files))
    return f'<b>Изменено файлов с {html.escape(previous)}: {count}</b>\n' + "\n".join(lines) + \
        f'\n<a href="{html.escape(link)}">Все изменения</a>'


def message(release, previous):
    tag = release["tag_name"]
    head = f'🚀 <b>{html.escape(release["name"] or tag)}</b>\n<a href="{html.escape(release["html_url"])}">Открыть выпуск</a>'
    blocks = []
    if release["assets"]:
        blocks.append("<b>Файлы выпуска</b>\n" + "\n".join(
            f'• <a href="{html.escape(a["browser_download_url"])}">{html.escape(a["name"])}</a> — {size(a["size"])}'
            for a in release["assets"]))
    files = changed(previous and previous["tag_name"], tag)
    if files:
        blocks.append(files)
    used = len("\n\n".join([head, *blocks]))
    notes = plain(release["body"])
    room = LIMIT - used - 10
    if notes and room > 100:
        if len(html.escape(notes)) > room:
            notes = notes[:room]
            while len(html.escape(notes)) > room - 1:
                notes = notes[:-50]
            notes = notes.rstrip() + "…"
        blocks.insert(0, html.escape(notes))
    return "\n\n".join([head, *blocks])


def send(text):
    chat = os.environ.get("TELEGRAM_CHAT")
    if not chat:
        sys.exit("TELEGRAM_CHAT is not set")
    telegram("sendMessage", {"chat_id": chat, "text": text, "parse_mode": "HTML",
                             "link_preview_options": {"is_disabled": True}})


def save(sent):
    STATE.write_text(json.dumps({"repo": REPO, "sent": sorted(sent)}, indent=1) + "\n", encoding="utf-8")


def chats():
    seen = {}
    for u in telegram("getUpdates", {})["result"]:
        for part in u.values():
            if isinstance(part, dict) and "chat" in part:
                c = part["chat"]
                seen[c["id"]] = c.get("title") or c.get("first_name", "")
    for i, title in seen.items():
        print(i, title)
    if not seen:
        print("Пусто. Напишите в группе /start@имя_бота и запустите ещё раз.")


def webhook(url):
    secret = os.environ.get("WEBHOOK_SECRET")
    if not url or not secret:
        sys.exit("Нужны адрес Worker и WEBHOOK_SECRET")
    telegram("setWebhook", {"url": url, "secret_token": secret, "allowed_updates": ["message"]})
    telegram("setMyCommands", {"commands": [
        {"command": "last", "description": "Последний выпуск"},
        {"command": "list", "description": "Прошлые выпуски"},
        {"command": "release", "description": "Выпуск по номеру"},
        {"command": "help", "description": "Подсказка"}]})
    print("Команды включены")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "--chats":
        return chats()
    if mode == "--webhook":
        return webhook(sys.argv[2] if len(sys.argv) > 2 else "")
    if mode not in ("", "--preview", "--test"):
        sys.exit(__doc__)
    all_ = releases()
    if mode:
        if not all_:
            sys.exit("Выпусков нет")
        text = message(all_[-1], all_[-2] if len(all_) > 1 else None)
        return print(text) if mode == "--preview" else send(text)

    publish(all_)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("repo") != REPO:
        # The first run only remembers what is already out, so the group gets no old releases.
        save([r["id"] for r in all_])
        return print(f"Запомнил {len(all_)} выпусков {REPO}, новые буду присылать")
    sent = set(state["sent"])
    for i, release in enumerate(all_):
        if release["id"] in sent:
            continue
        send(message(release, all_[i - 1] if i else None))
        sent.add(release["id"])
        save(sent)  # one by one: a failure later must not send this one twice
        print("Отправил", release["tag_name"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
