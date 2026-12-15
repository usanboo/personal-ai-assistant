#!/usr/bin/env python3
"""Status of every part of the assistant in one message (/status in the bot).

Only reads journals and state files — re-runs nothing, answers in seconds.
  python3 status.py
Log names match deploy/crontab.example; a part you don't use shows as «never».
"""
import json
import os
import re
import shutil
from datetime import datetime, timedelta

import profile_cfg as profile

B = os.path.dirname(os.path.abspath(__file__))
NOW = datetime.now().astimezone()
OK, WARN, BAD = "✅", "⚠️", "❌"


def jload(p, default=None):
    try:
        with open(os.path.join(B, p), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default if default is not None else {}


def last_line(p, pattern=None):
    try:
        lines = open(os.path.join(B, p), encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return None
    lines = [l for l in lines if l.strip() and (not pattern or re.search(pattern, l))]
    return lines[-1] if lines else None


def stamp_of(line):
    m = re.match(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2})", line or "")
    return datetime.fromisoformat(m.group(1).replace(" ", "T")).astimezone() if m else None


def ago(dt):
    if not dt:
        return "never"
    m = int((NOW - dt).total_seconds() // 60)
    if m < 60:
        return f"{m} min ago"
    if m < 48 * 60:
        return f"{m // 60} h ago"
    return f"{m // 1440} days ago"


def fresh(dt, hours):
    return dt is not None and NOW - dt < timedelta(hours=hours)


def main():
    out = [f"🩺 Status · {NOW:%d.%m %H:%M}"]

    # Watcher, briefings, digest
    rows = []
    dzt = stamp_of(last_line("dozor.log", r"^\d{4}-"))
    dz_ok = fresh(dzt, 2.5) if 9 <= NOW.hour <= 23 else fresh(dzt, 12)
    dz_err = last_line("dozor.log", r"ERROR")
    rows.append(f"{OK if dz_ok else WARN} Watcher: last run {ago(dzt)}"
                + (f" · last error {ago(stamp_of(dz_err))}" if dz_err and fresh(stamp_of(dz_err), 24) else ""))
    mo = stamp_of(last_line("morning.log", r"^\d{4}-"))
    rows.append(f"{OK if fresh(mo, 26) else WARN} Morning briefing: {ago(mo)}")
    wk = stamp_of(last_line("weekly.log", r"^\d{4}-"))
    rows.append(f"{OK if fresh(wk, 8 * 24) else WARN} Weekly review: {ago(wk)}")
    dg = stamp_of(last_line("tg_digest.log", r"^\d{4}-.*chats with news"))
    rows.append(f"{OK if fresh(dg, 26) else WARN} Chat digest: {ago(dg)}")
    out.append("\n🔔 Messages\n" + "\n".join(rows))

    # Messengers (read-only access), only if set up
    rows = []
    if os.path.exists(os.path.join(B, "tg_user.session")):
        tg_bad = last_line("tg_digest.log", r"not logged in")
        tg_bad = tg_bad and fresh(stamp_of(tg_bad), 26)
        rows.append(f"{BAD if tg_bad else OK} Telegram (reading): "
                    + ("login lost — run tg_login.py" if tg_bad else "logged in"))
    if os.path.isdir(os.path.join(B, "wa", "node_modules")):
        wa_err = last_line("tg_digest.log", r"whatsapp:")
        wa_bad = wa_err and fresh(stamp_of(wa_err), 26)
        rows.append(f"{BAD if wa_bad else OK} WhatsApp (reading): "
                    + ("error in the last digest — see the bot's message" if wa_bad else "read in the last digest"))
    if rows:
        out.append("\n💬 Messengers\n" + "\n".join(rows))

    # Claude login, notes
    rows = []
    aw = last_line("auth_watch.log")
    aw_ok = bool(aw) and aw.startswith("OK")
    rows.append(f"{OK if aw_ok else BAD} Claude login: " + ("works" if aw_ok else (aw or "no data")[:80]))
    np_err = last_line("notes_pull.log", r"ERROR|Failed|error")
    mem = profile.MEMORY_FILE
    mt = datetime.fromtimestamp(os.path.getmtime(mem)).astimezone() if os.path.exists(mem) else None
    sync_bad = np_err and fresh(stamp_of(np_err), 2)
    rows.append(f"{WARN if sync_bad else OK} Notes: " + ("sync error" if sync_bad else "ok")
                + (f" · memory note changed {ago(mt)}" if mt else " · no memory note yet"))
    out.append("\n🧩 Other\n" + "\n".join(rows))

    # Machine
    try:
        up = float(open("/proc/uptime").read().split()[0])
        meminfo = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        free_gb = meminfo.get("MemAvailable", 0) / 1024 / 1024
        disk_free = shutil.disk_usage(os.path.expanduser("~")).free / 1024 ** 3
        out.append(f"\n💻 Machine: up {int(up // 86400)} d {int(up % 86400 // 3600)} h · "
                   f"free memory {free_gb:.1f} GB{' ' + WARN if free_gb < 0.8 else ''} · "
                   f"disk {disk_free:.0f} GB{' ' + WARN if disk_free < 5 else ''}")
    except OSError:
        pass

    # Coming up
    try:
        import life
        nxt = life.upcoming(14)
    except Exception:  # noqa: BLE001
        nxt = []
    rem = jload("reminders.json", [])
    extra = []
    if nxt:
        extra.append(f"⏳ Next deadline: {nxt[0]['title']} — {nxt[0]['date']} (in {nxt[0]['days_left']} days)")
    if rem:
        extra.append(f"⏰ Reminders scheduled: {len(rem)}")
    if extra:
        out.append("\n" + "\n".join(extra))

    bad = sum(l.count(BAD) for l in out)
    warn = sum(l.count(WARN) for l in out)
    out.insert(1, "Everything works." if not bad and not warn else
               f"Needs attention: {bad} ❌, {warn} ⚠️ — details below.")
    print("\n".join(out))


if __name__ == "__main__":
    main()
