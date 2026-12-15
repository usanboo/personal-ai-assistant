#!/usr/bin/env python3
"""Send file(s) to the owner in Telegram.

  python3 send_file.py PATH [PATH ...] [--caption "caption"]

Only from allowed folders: email attachments and files the owner sent (work/tg_files), the bot's own
folder (work/files — web.py save and doc_make.py put files there too) and the notes folder (config.json).
Secrets (.env, sessions, keys, tokens) are never sent. Up to 50 MB per file.
The recipient is always the owner (OWNER_CHAT_ID).
"""
import argparse
import asyncio
import json
import os
import re
import sys

import profile_cfg as profile

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOTS = [os.path.join(BOT_DIR, "work", "tg_files"), os.path.join(BOT_DIR, "work", "files"), profile.NOTES_DIR]
DENY = re.compile(r"(^|/)\.env|session|token|secret|credential|password|_sa\.json|\.pem$|\.key$|rclone\.conf|"
                  r"cookies|session_state", re.I)
MAX_BYTES = 50 * 1024 * 1024


def env():
    d = {}
    with open(os.path.join(BOT_DIR, ".env"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def check(path):
    real = os.path.realpath(os.path.expanduser(path))
    if not any(real == r or real.startswith(os.path.realpath(r) + os.sep) for r in ROOTS):
        return real, "only files from work/tg_files, work/files and the notes folder can be sent"
    if DENY.search(real):
        return real, "looks like a secret — not sending it"
    if not os.path.isfile(real):
        return real, "no such file"
    if os.path.getsize(real) > MAX_BYTES:
        return real, "over 50 MB — Telegram won't accept it"
    return real, None


async def send(paths, caption):
    from telegram import Bot
    e = env()
    out = []
    async with Bot(e["TELEGRAM_TOKEN"]) as bot:
        for i, real in enumerate(paths):
            with open(real, "rb") as f:
                await bot.send_document(int(e["OWNER_CHAT_ID"]), f, filename=os.path.basename(real),
                                        caption=(caption[:1000] if caption and i == 0 else None))
            out.append(os.path.basename(real))
    return out


def main():
    ap = argparse.ArgumentParser(description="send a file to the owner in Telegram")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--caption")
    a = ap.parse_args()
    ok, bad = [], []
    for p in a.paths:
        real, why = check(p)
        (bad.append({"path": p, "error": why}) if why else ok.append(real))
    sent = asyncio.run(send(ok, a.caption)) if ok else []
    print(json.dumps({"sent": sent, "rejected": bad}, ensure_ascii=False))
    sys.exit(1 if bad and not sent else 0)


if __name__ == "__main__":
    main()
