#!/usr/bin/env python3
"""Watcher логина Claude Code на сервере.

Раз в несколько часов (cron) делает пробный `claude -p` и, если видит, что
подписочный логин протух (Failed to authenticate / OAuth session expired),
шлёт владельцу в Telegram напоминание обновить токен. Пока логин жив — молчит.

Запуск:
  python3 auth_watch.py            # боевой: при протухании шлёт в Telegram
  python3 auth_watch.py --dry-run  # только проверить и напечатать вердикт, НЕ слать

Чинится протухание так: ssh на сервер -> `claude setup-token` -> токен в .env.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
CLAUDE = (os.environ.get("CLAUDE_BIN") or shutil.which("claude")
          or os.path.expanduser("~/.local/bin/claude"))
MODEL = "claude-sonnet-5-5"
STATE = os.path.join(BOT_DIR, "auth_watch_state.json")
CHECK_TIMEOUT = 120          # сек на пробный claude -p
REALERT_EVERY = 24 * 3600    # пока сломано — повторный пинг не чаще раза в сутки
# Специфичные маркеры ошибок авторизации (в обычном ответе на "ping" не встречаются).
AUTH_MARKERS = (
    "failed to authenticate", "oauth", "session expired",
    "could not be refreshed", "please run /login", "/login",
    "not authenticated", "invalid api key", "authentication_error",
    "log in to claude",
)

DRY = "--dry-run" in sys.argv


def load_env():
    env = {}
    try:
        with open(os.path.join(BOT_DIR, ".env"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return env


def tg_send(text):
    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN") or env.get("TELEGRAM_TOKEN")
    chat = env.get("TELEGRAM_CHAT_ID") or env.get("OWNER_CHAT_ID")
    if not token or not chat:
        print("tg: нет token/chat_id в .env", file=sys.stderr)
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    url = "https://api.telegram.org/bot%s/sendMessage" % token
    try:
        with urllib.request.urlopen(url, data=data, timeout=30) as r:
            return r.status == 200
    except Exception as e:  # noqa: BLE001
        print("tg send failed: %s" % e, file=sys.stderr)
        return False


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {"status": "unknown", "last_alert": 0}


def write_state(st):
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except OSError:
        pass


def check_auth():
    """Вернуть (status, detail): status = 'ok' | 'auth' | 'other'.

    'ok'    — логин жив; 'auth' — протух (надо алертить);
    'other' — неопределённый сбой (таймаут/нехватка RAM/транзиент) — НЕ алертим.
    """
    env = {**os.environ, "HOME": os.path.expanduser("~")}
    fenv = load_env()
    for k in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        if fenv.get(k):
            env[k] = fenv[k]
    try:
        p = subprocess.run(
            [CLAUDE, "-p", "--model", MODEL, "ping"],
            cwd=os.path.expanduser("~"), env=env,
            capture_output=True, text=True, timeout=CHECK_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "other", "timeout"
    except Exception as e:  # noqa: BLE001
        return "other", "spawn: %s" % e
    out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
    low = out.lower()
    if any(m in low for m in AUTH_MARKERS):
        return "auth", out[:200]
    if p.returncode == 0:
        return "ok", out[:120]
    return "other", "rc=%s: %s" % (p.returncode, out[:200])


def main():
    status, detail = check_auth()
    st = read_state()
    now = time.time()

    if status == "ok":
        if st.get("status") != "ok":
            print("авторизация восстановлена")
        write_state({"status": "ok", "last_alert": 0})
        print("OK: логин жив (%s)" % detail)
        return

    if status == "other":
        # не авторизационный сбой — не паникуем, состояние не трогаем
        print("неопределённо (%s) — пропускаю, не алертю" % detail)
        return

    # status == "auth"
    msg = (
        "⚠️ Claude на сервере: логин протух "
        "(Failed to authenticate / OAuth expired).\n"
        "Бот отвечать не будет, пока не обновишь.\n"
        "Чинить: ssh на сервер → `claude setup-token` → токен в .env."
    )
    if DRY:
        print("DRY-RUN: обнаружено протухание логина. Отправил бы в Telegram:")
        print(msg)
        return

    was_broken = st.get("status") == "auth"
    due = (now - st.get("last_alert", 0)) > REALERT_EVERY
    if (not was_broken) or due:
        if tg_send(msg):
            write_state({"status": "auth", "last_alert": now})
            print("ALERT отправлен в Telegram")
        else:
            print("ALERT: не удалось отправить")
    else:
        write_state({"status": "auth", "last_alert": st.get("last_alert", 0)})
        print("уже сломано, повторный алерт пока не нужен (<24ч)")


if __name__ == "__main__":
    main()
