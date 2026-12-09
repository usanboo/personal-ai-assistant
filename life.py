#!/usr/bin/env python3
"""Личные сроки: документы, ВНЖ/визы, страховка, налоги, договоры, продления.

  python3 life.py add "Паспорт истекает" --date 2027-03-31 [--note "записаться на продление за 2 месяца"]
  python3 life.py list            все сроки (ближайшие сверху)
  python3 life.py del N           удалить N-й из list

Дозор напоминает за 30, 14, 7, 3 и 1 день (каждый раз по одному сообщению);
утренняя сводка показывает сроки ближе 30 дней. Файл life_deadlines.json (600) — вне git.
"""
import argparse
import json
import os
import secrets
import sys
from datetime import date, datetime

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BOT_DIR, "life_deadlines.json")
REMIND_DAYS = (1, 3, 7, 14, 30)  # по возрастанию


def load():
    try:
        with open(FILE, encoding="utf-8") as f:
            return sorted(json.load(f), key=lambda x: x["date"])
    except (OSError, ValueError):
        return []


def save(items):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(items, key=lambda x: x["date"]), f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, FILE)


def days_left(item, today=None):
    return (date.fromisoformat(item["date"]) - (today or date.today())).days


def upcoming(within=30):
    return [{**x, "days_left": days_left(x)} for x in load() if 0 <= days_left(x) <= within]


def due_reminders(reminded):
    """→ [(ключ, срок с days_left)] — ближайшая наступившая ступень, каждая по разу."""
    out = []
    for x in load():
        left = days_left(x)
        if left < 0:
            continue
        for d in REMIND_DAYS:
            if left <= d:
                key = f"life|{x['id']}|{x['date']}|{d}"
                if key not in reminded:
                    out.append((key, {**x, "days_left": left}))
                break
    return out


def main():
    p = argparse.ArgumentParser(description="личные сроки: документы, договоры, продления")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("add")
    s.add_argument("title")
    s.add_argument("--date", required=True, help="YYYY-MM-DD")
    s.add_argument("--note", default="")
    sp.add_parser("list")
    s = sp.add_parser("del")
    s.add_argument("index", type=int)
    a = p.parse_args()
    items = load()
    if a.cmd == "add":
        try:
            d = date.fromisoformat(a.date)
        except ValueError:
            sys.exit("дата нужна как YYYY-MM-DD")
        item = {"id": secrets.token_hex(4), "title": a.title.strip()[:200], "date": d.isoformat(),
                "note": a.note.strip()[:500], "added": datetime.now().astimezone().isoformat(timespec="minutes")}
        save(items + [item])
        print(json.dumps({"ok": True, **item, "days_left": days_left(item)}, ensure_ascii=False))
    elif a.cmd == "list":
        print(json.dumps([{"n": i + 1, **x, "days_left": days_left(x)} for i, x in enumerate(items)],
                         ensure_ascii=False, indent=1))
    else:
        if not 1 <= a.index <= len(items):
            sys.exit("нет такого номера")
        gone = items.pop(a.index - 1)
        save(items)
        print(json.dumps({"ok": True, "deleted": gone}, ensure_ascii=False))


if __name__ == "__main__":
    main()
