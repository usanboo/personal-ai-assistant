#!/usr/bin/env python3
"""Update the assistant's notes in your notes folder (config.json → assistant_dir) from the bot's data.

Writes only below the AUTO marker — everything you wrote above it is kept.
A file is rewritten only if its content changed (less noise for sync tools).
  «Deadlines»   — personal deadlines (life.py) + Moodle tasks for 60 days (from the watcher's state);
  «Agreements»  — «Agreements:» blocks from the chat digests of the last 30 days;
  «Chat digest» — the last 14 digests.
Only notes that already exist are updated: create the files you want (e.g. in Obsidian) and they get filled.
Run it from cron or before syncing the notes folder (deploy/notes_pull.sh.example).
"""
import json
import os
import re
from datetime import date, datetime, timedelta

import life
import profile_cfg as profile

BOT = os.path.dirname(os.path.abspath(__file__))
DIR = profile.ASSISTANT_DIR
AUTO = "<!-- below is updated by the assistant automatically — edits here will be overwritten -->"
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def put(name, body):
    p = os.path.join(DIR, name + ".md")
    if not os.path.exists(p):
        return  # only existing notes
    old = open(p, encoding="utf-8").read()
    head = old.split(AUTO)[0].rstrip() if AUTO in old else old.rstrip()
    new = f"{head}\n\n{AUTO}\n_Updated: {datetime.now():%Y-%m-%d %H:%M}_\n\n{body.strip()}\n"
    strip_stamp = lambda s: re.sub(r"_Updated: [^_]*_", "", s)  # noqa: E731
    if strip_stamp(new) != strip_stamp(old):
        open(p, "w", encoding="utf-8").write(new)


def fmt_date(d):
    return f"{WD[d.weekday()]} {d:%Y-%m-%d}"


def deadlines():
    rows = []
    for x in life.load():
        d = date.fromisoformat(x["date"])
        if d >= date.today():
            rows.append((d, f"- **{fmt_date(d)}** — {x['title']}" + (f" _({x['note']})_" if x.get("note") else "")))
    try:
        st = json.load(open(os.path.join(BOT, "dozor_state.json"), encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    edge = datetime.now().astimezone() + timedelta(days=60)
    for e in (st.get("el") or {}).values():
        try:
            due = datetime.fromisoformat(e["due"])
        except (KeyError, ValueError):
            continue
        if datetime.now().astimezone() <= due <= edge:
            rows.append((due.date(), f"- **{fmt_date(due)} {due:%H:%M}** — {e.get('course', '')}: {e.get('name', '')}"))
    rows.sort(key=lambda r: r[0])
    return "\n".join(r[1] for r in rows) or "_No deadlines._"


def digests():
    try:
        txt = open(os.path.join(BOT, "work", "tg_digest.md"), encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for part in txt.split("\n## ")[1:]:
        stamp, _, body = part.partition("\n")
        out.append((stamp.strip(), body.strip()))
    return out


def agreements(dg):
    edge = datetime.now() - timedelta(days=30)
    blocks = []
    for stamp, body in dg:
        try:
            if datetime.strptime(stamp, "%Y-%m-%d %H:%M") < edge:
                continue
        except ValueError:
            pass
        m = re.search(r"Agreements:\s*\n((?:\s*- .*\n?)+)", body + "\n")
        if m:
            blocks.append(f"### {stamp[:10]}\n{m.group(1).rstrip()}")
    return "\n\n".join(blocks) or "_No agreements from chats yet._"


def main():
    if not os.path.isdir(DIR):
        return
    dg = digests()
    put("Deadlines", deadlines())
    put("Agreements", agreements(dg))
    put("Chat digest", "\n\n".join(f"### {s}\n{b}" for s, b in dg[:14]) or "_No digests yet._")


if __name__ == "__main__":
    main()
