"""Sets the whole bot up: finds the group, stores the secrets on GitHub, puts the commands on
Cloudflare and switches them on. Run it once: python setup.py"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import bot

HERE = Path(__file__).parent
OWNER = "axelsadovv"
HOME = f"{OWNER}/axelkeys-release-bot"


def run(args, **kw):
    try:
        return subprocess.run(args, check=True, encoding="utf-8", **kw)
    except subprocess.CalledProcessError as e:
        sys.exit(f"Не получилось: {Path(args[0]).stem} {' '.join(args[1:4])}\n{e.stderr or ''}")


def need(name):
    path = shutil.which(name)
    if not path:
        sys.exit(f"Не найдена программа {name}")
    return path


def github_env():
    """The owner's GitHub key from Git's own store, for the commands below only. Never printed."""
    out = run([need("git"), "credential", "fill"], capture_output=True,
              input=f"protocol=https\nhost=github.com\nusername={OWNER}\n\n").stdout
    key = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)["password"]
    return {**os.environ, "GH_TOKEN": key}


def find_group():
    bot.telegram("deleteWebhook", {})  # Telegram hides messages from this call while commands are on
    print("\nДобавьте бота в группу и напишите там /start@имя_бота. Жду…")
    for _ in range(150):
        groups = {}
        for u in bot.telegram("getUpdates", {})["result"]:
            for part in u.values():
                if isinstance(part, dict) and part.get("chat", {}).get("type") in ("group", "supergroup", "channel"):
                    groups[str(part["chat"]["id"])] = part["chat"].get("title", "")
        if len(groups) == 1:
            return next(iter(groups.items()))
        if groups:
            for i, title in groups.items():
                print(i, title)
            chosen = input("Номер нужной группы: ").strip()
            return chosen, groups.get(chosen, "")
        time.sleep(2)
    sys.exit("Сообщения из группы так и не пришло. Запустите скрипт ещё раз.")


def deploy(npx, values):
    wrangler = [npx, "--yes", "wrangler@4"]
    where = HERE / "commands"
    print("\nСейчас откроется браузер: войдите в Cloudflare (или заведите аккаунт) и нажмите Allow.")
    run(wrangler + ["login"], cwd=where)
    log = Path(tempfile.mkdtemp()) / "deploy.ndjson"
    run(wrangler + ["deploy"], cwd=where, env={**os.environ, "WRANGLER_OUTPUT_FILE_PATH": str(log)})
    run(wrangler + ["secret", "bulk"], cwd=where, input=json.dumps(values))
    url = ""
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            for target in json.loads(line).get("targets") or []:
                if "workers.dev" in target:
                    url = target.split()[0]
    url = url or input("Вставьте адрес вида https://….workers.dev из вывода выше: ").strip()
    return url if url.startswith("https://") else "https://" + url


def main():
    gh, npx = need("gh"), need("npx")
    env = github_env()
    token = input("Токен бота от @BotFather: ").strip()
    os.environ["TELEGRAM_TOKEN"] = token
    print("Бот:", "@" + bot.telegram("getMe", {})["result"]["username"])
    chat, title = find_group()
    print("Группа:", title, chat)

    for name, value in (("TELEGRAM_TOKEN", token), ("TELEGRAM_CHAT", chat)):
        run([gh, "secret", "set", name, "-R", HOME], env=env, input=value)

    secret = secrets.token_hex(24)
    url = deploy(npx, {"TELEGRAM_TOKEN": token, "TELEGRAM_CHAT": chat, "WEBHOOK_SECRET": secret})
    os.environ["WEBHOOK_SECRET"] = secret
    time.sleep(10)  # a new address takes a moment to start answering
    bot.webhook(url)

    run([gh, "workflow", "run", "release-bot.yml", "-R", HOME, "-f", "test=true"], env=env)
    print("\nГотово. Напишите в группе /list. Через минуту туда придёт и последний выпуск.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
