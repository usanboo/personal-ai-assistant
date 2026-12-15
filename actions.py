#!/usr/bin/env python3
"""Buttons under watcher/digest messages + reminders. Standard library only.

At the end of its answer Claude may add a block
    ---ACTIONS---
    [{"type":"cal","title":"Call with Alex","start":"2027-01-12T18:00","end":"2027-01-12T19:00",
      "location":"","note":""},
     {"type":"draft","source":"wa","chat":"Alex","about":"reply about the meeting"},
     {"type":"remind","title":"Pay the phone bill"}]
`split()` separates the text from the actions, `send()` sends the text with buttons; presses are handled by
bot.py (callback "a:<id>"). Nothing runs unless the owner presses a button.

Reminders: `python3 actions.py remind "text" --at 2026-12-10T09:00` (the bot uses this for
«remind me…»); the bot checks reminders.json every 30 s and sends them on time.
"""
import argparse
import fcntl
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

import tgfmt  # Markdown → Telegram HTML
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
    """Validate one action from Claude; drop garbage."""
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
                "title": title or "reply", "about": str(a.get("about") or title)[:300]}
    if t == "remind" and title:
        return {"type": "remind", "title": title}
    return None


def split(text):
    """Claude's answer → (text without the block, [actions])."""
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
    """Store the actions, return [(id, action)]."""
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
    wd = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d.weekday()]
    return f"{wd} {d:%d.%m %H:%M}"


def button_text(a):
    if a["type"] == "cal":
        return f"📅 {a['title'][:28]} · {_fmt_dt(a['start'])}"
    if a["type"] == "draft":
        return f"✍️ Reply: {a['chat'][:30]}"
    return f"⏰ Tomorrow: {a['title'][:32]}"


def keyboard(pairs):
    return {"inline_keyboard": [[{"text": button_text(a)[:60], "callback_data": f"a:{i}"}]
                                for i, a in pairs]} if pairs else None


def send(text, acts=None):
    """Send text (+ buttons) to the owner. The URL with the token is never printed."""
    token = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("OWNER_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("no TELEGRAM_TOKEN/OWNER_CHAT_ID in .env")
    kb = keyboard(register(acts)) if acts else None
    parts = tgfmt.chunks(text) or [text]
    for n, part in enumerate(parts):
        payload = {"chat_id": chat}
        if kb and n == len(parts) - 1:  # buttons go under the last piece
            payload["reply_markup"] = json.dumps(kb, ensure_ascii=False)
        try:
            _post(token, {**payload, "text": tgfmt.md_to_html(part), "parse_mode": "HTML"})
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            _post(token, {**payload, "text": part[:4000]})  # markup rejected — send without it


def _post(token, payload):
    data = urllib.parse.urlencode(payload).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                                data=data, timeout=30) as r:  # never print the URL with the token
        if r.status != 200:
            raise RuntimeError(f"telegram HTTP {r.status}")


PROMPT_ADDON = f"""
If the message contains something the owner can act on right away, add AT THE VERY END
a block (it becomes buttons; the owner won't see it as text):
{MARK}
[a JSON array, at most {MAX_ACTIONS} items]
Types:
- {{"type":"cal","title":"short","start":"YYYY-MM-DDTHH:MM","end":"YYYY-MM-DDTHH:MM","location":"","note":"source"}}
  — only a meeting/event with an EXACT date and time that is not in the calendar yet;
- {{"type":"draft","source":"tg|wa|mail","chat":"chat name or sender","about":"what to reply to"}}
  — a question or request to the owner they haven't answered yet;
- {{"type":"remind","title":"what to do"}} — an important task without an exact time.
None of these — don't add the block. If the answer is NICHEGO — only NICHEGO, no block.
"""


# --- reminders -----------------------------------------------------------------

def add_reminder(text, at):
    with _Lock(REMINDERS):
        r = _load(REMINDERS, [])
        r.append({"at": at.isoformat(timespec="minutes"), "text": text[:500]})
        _save(REMINDERS, r)


def pop_due():
    """Take the reminders that are due (called by bot.py)."""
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
    p = argparse.ArgumentParser(description="reminders to the owner in Telegram")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("remind")
    s.add_argument("text")
    s.add_argument("--at", required=True, help="2027-01-10T09:00 (local time of the machine)")
    sp.add_parser("list")
    s = sp.add_parser("cancel")
    s.add_argument("index", type=int, help="number from list (starting at 1)")
    a = p.parse_args()
    if a.cmd == "remind":
        at = _dt(a.at)
        if not at:
            sys.exit("invalid time, need YYYY-MM-DDTHH:MM")
        if at <= now():
            sys.exit("that time has already passed")
        add_reminder(a.text, at)
        print(json.dumps({"ok": True, "at": at.isoformat(timespec="minutes")}, ensure_ascii=False))
    elif a.cmd == "list":
        print(json.dumps(list_reminders(), ensure_ascii=False, indent=1))
    else:
        with _Lock(REMINDERS):
            r = sorted(_load(REMINDERS, []), key=lambda x: x.get("at", ""))
            if not 1 <= a.index <= len(r):
                sys.exit("no such number")
            gone = r.pop(a.index - 1)
            _save(REMINDERS, r)
        print(json.dumps({"ok": True, "cancelled": gone}, ensure_ascii=False))


if __name__ == "__main__":
    main()
