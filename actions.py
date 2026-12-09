#!/usr/bin/env python3
"""Кнопки под сообщениями дозора/дайджеста + напоминания. Только stdlib.

Claude в конце ответа может добавить блок
    ---ACTIONS---
    [{"type":"cal","title":"Созвон с Алексом","start":"2027-01-12T18:00","end":"2027-01-12T19:00",
      "location":"","note":""},
     {"type":"draft","source":"wa","chat":"Алекс","about":"ответить про встречу"},
     {"type":"remind","title":"Оплатить счёт за телефон"}]
`split()` отделяет текст от действий, `send()` шлёт текст с кнопками; нажатие обрабатывает
bot.py (callback "a:<id>"). Ничего не выполняется без нажатия владельцем.

Напоминания: `python3 actions.py remind "текст" --at 2026-12-10T09:00` (бот может так
ставить «напомни…»); бот проверяет reminders.json раз в 30 с и присылает вовремя.
"""
import argparse
import fcntl
import json
import os
import secrets
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
ACTIONS = os.path.join(BOT_DIR, "actions.json")
REMINDERS = os.path.join(BOT_DIR, "reminders.json")
MARK = "---ACTIONS---"
MAX_ACTIONS = 6
KEEP_DAYS = 14


def now():
    return datetime.now().astimezone()


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class _Lock:
    def __init__(self, path):
        self.path = path + ".lock"

    def __enter__(self):
        self.f = open(self.path, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        self.f.close()


def _dt(s):
    try:
        d = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.astimezone()


def _clean(a):
    """Проверка одного действия от Claude; мусор отбрасываем."""
    t = a.get("type")
    title = str(a.get("title") or a.get("about") or "").strip()[:120]
    if t == "cal":
        start = _dt(a.get("start"))
        if not start or not title:
            return None
        end = _dt(a.get("end")) or start + timedelta(hours=1)
        if end <= start:
            end = start + timedelta(hours=1)
        return {"type": "cal", "title": title, "start": start.isoformat(timespec="minutes"),
                "end": end.isoformat(timespec="minutes"),
                "location": str(a.get("location") or "")[:200], "note": str(a.get("note") or "")[:500]}
    if t == "draft":
        chat = str(a.get("chat") or "").strip()[:80]
        if not chat:
            return None
        src = a.get("source") if a.get("source") in ("tg", "wa", "mail") else "tg"
        return {"type": "draft", "source": src, "chat": chat,
                "title": title or "ответить", "about": str(a.get("about") or title)[:300]}
    if t == "remind" and title:
        return {"type": "remind", "title": title}
    return None


def split(text):
    """Ответ Claude → (текст без блока, [действия])."""
    if not text or MARK not in text:
        return text, []
    body, _, tail = text.partition(MARK)
    try:
        raw = json.loads(tail.strip().strip("`").removeprefix("json").strip())
    except ValueError:
        return body.strip(), []
    acts = [c for c in (_clean(a) for a in raw if isinstance(a, dict)) if c]
    return body.strip(), acts[:MAX_ACTIONS]


def register(acts):
    """Сохраняем действия, возвращаем [(id, действие)]."""
    out = []
    with _Lock(ACTIONS):
        db = _load(ACTIONS, {})
        edge = (now() - timedelta(days=KEEP_DAYS)).isoformat()
        db = {k: v for k, v in db.items() if v.get("created", "") > edge}
        for a in acts:
            i = secrets.token_hex(4)
            db[i] = {**a, "created": now().isoformat()}
            out.append((i, a))
        _save(ACTIONS, db)
    return out


def get(i):
    return _load(ACTIONS, {}).get(i)


def mark_done(i, status):
    with _Lock(ACTIONS):
        db = _load(ACTIONS, {})
        if i in db:
            db[i]["done"] = status
            _save(ACTIONS, db)


def _fmt_dt(s):
    d = _dt(s)
    wd = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"][d.weekday()]
    return f"{wd} {d:%d.%m %H:%M}"


def button_text(a):
    if a["type"] == "cal":
        return f"📅 {a['title'][:28]} · {_fmt_dt(a['start'])}"
    if a["type"] == "draft":
        return f"✍️ Ответ: {a['chat'][:30]}"
    return f"⏰ Завтра: {a['title'][:32]}"


def keyboard(pairs):
    return {"inline_keyboard": [[{"text": button_text(a)[:60], "callback_data": f"a:{i}"}]
                                for i, a in pairs]} if pairs else None


def send(text, acts=None):
    """Отправить владельцу текст (+ кнопки). URL с токеном нигде не печатаем."""
    token = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("OWNER_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("нет TELEGRAM_TOKEN/OWNER_CHAT_ID в .env")
    payload = {"chat_id": chat, "text": text[:4000]}
    kb = keyboard(register(acts)) if acts else None
    if kb:
        payload["reply_markup"] = json.dumps(kb, ensure_ascii=False)
    data = urllib.parse.urlencode(payload).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                                data=data, timeout=30) as r:
        if r.status != 200:
            raise RuntimeError(f"telegram HTTP {r.status}")


PROMPT_ADDON = f"""
Если в сообщении есть что-то, с чем владелец может сразу что-то сделать, добавь В САМОМ КОНЦЕ
блок (он превратится в кнопки и владелец его не увидит как текст):
{MARK}
[JSON-массив, максимум {MAX_ACTIONS} элементов]
Типы:
- {{"type":"cal","title":"кратко","start":"YYYY-MM-DDTHH:MM","end":"YYYY-MM-DDTHH:MM","location":"","note":"откуда"}}
  — только встреча/событие с ТОЧНОЙ датой и временем, которого ещё нет в календаре;
- {{"type":"draft","source":"tg|wa|mail","chat":"имя чата или отправитель","about":"на что ответить"}}
  — вопрос или просьба к владельцу, на которую он ещё не ответил;
- {{"type":"remind","title":"что сделать"}} — важное дело без точного времени.
Нет таких — блок не добавляй. Если ответ NICHEGO — только NICHEGO, без блока.
"""


# --- напоминания ---------------------------------------------------------------

def add_reminder(text, at):
    with _Lock(REMINDERS):
        r = _load(REMINDERS, [])
        r.append({"at": at.isoformat(timespec="minutes"), "text": text[:500]})
        _save(REMINDERS, r)


def pop_due():
    """Забрать наступившие напоминания (вызывает bot.py)."""
    with _Lock(REMINDERS):
        r = _load(REMINDERS, [])
        t = now()
        due = [x for x in r if (_dt(x.get("at")) or t) <= t]
        if due:
            _save(REMINDERS, [x for x in r if x not in due])
    return due


def list_reminders():
    return sorted(_load(REMINDERS, []), key=lambda x: x.get("at", ""))


def main():
    p = argparse.ArgumentParser(description="напоминания владельцу в Telegram")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("remind")
    s.add_argument("text")
    s.add_argument("--at", required=True, help="2027-01-10T09:00 (местное время машины)")
    sp.add_parser("list")
    s = sp.add_parser("cancel")
    s.add_argument("index", type=int, help="номер из list (с 1)")
    a = p.parse_args()
    if a.cmd == "remind":
        at = _dt(a.at)
        if not at:
            sys.exit("неверное время, нужно YYYY-MM-DDTHH:MM")
        if at <= now():
            sys.exit("это время уже прошло")
        add_reminder(a.text, at)
        print(json.dumps({"ok": True, "at": at.isoformat(timespec="minutes")}, ensure_ascii=False))
    elif a.cmd == "list":
        print(json.dumps(list_reminders(), ensure_ascii=False, indent=1))
    else:
        with _Lock(REMINDERS):
            r = sorted(_load(REMINDERS, []), key=lambda x: x.get("at", ""))
            if not 1 <= a.index <= len(r):
                sys.exit("нет такого номера")
            gone = r.pop(a.index - 1)
            _save(REMINDERS, r)
        print(json.dumps({"ok": True, "cancelled": gone}, ensure_ascii=False))


if __name__ == "__main__":
    main()
