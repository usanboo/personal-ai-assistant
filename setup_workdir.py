#!/usr/bin/env python3
"""Prepare the agent's working folder for THIS machine (run once after cloning, and again
after you enable a new module):

  python3 setup_workdir.py

- work/CLAUDE.md          — the agent's instructions, from work/CLAUDE.md.example with real paths
                            (only created if missing — your edits are never overwritten)
- work/.claude/settings.json — the allow-list: the ONLY commands/files the agent may use.
                            Modules you haven't installed (no venv / no node) are left out.
"""
import json
import os
import shutil

import profile_cfg as profile

D = profile.BOT_DIR
WORK = os.path.join(D, "work")
os.makedirs(os.path.join(WORK, ".claude"), exist_ok=True)
os.makedirs(os.path.join(WORK, "tg_files"), exist_ok=True)
os.makedirs(os.path.join(WORK, "files"), mode=0o700, exist_ok=True)

allow = [
    f"Bash(python3 {D}/gcal_add.py:*)", f"Bash(python3 {D}/gcal_list.py:*)",
    f"Bash(python3 {D}/gcal_del.py:*)", f"Bash(python3 {D}/gcal_update.py:*)",
    f"Bash(python3 {D}/mail_read.py:*)", f"Bash(python3 {D}/mail_send.py:*)",
    f"Bash(python3 {D}/actions.py:*)", f"Bash(python3 {D}/life.py:*)",
    f"Bash(python3 {D}/notes.py:*)", f"Read(/{profile.NOTES_DIR}/**)",
    "Read(tg_files/**)", f"Read(/{WORK}/tg_files/**)",
    # the bot may write ONLY in work/files (not its own settings or CLAUDE.md) and in its notes folder
    "Write(files/**)", "Edit(files/**)", "Read(files/**)",
    f"Write(/{WORK}/files/**)", f"Edit(/{WORK}/files/**)", f"Read(/{WORK}/files/**)",
    f"Write(/{profile.ASSISTANT_DIR}/**)", f"Edit(/{profile.ASSISTANT_DIR}/**)",
    f"Bash(python3 {D}/send_file.py:*)", f"Bash(python3 {D}/status.py:*)",
    "WebSearch", "WebFetch",
]
for journal in ("dozor.md", "tg_digest.md", "morning.md", "weekly.md"):
    allow += [f"Read({journal})", f"Read(/{WORK}/{journal})"]
if os.path.isdir(os.path.join(D, ".venv-web")):
    allow += [f"Bash({D}/.venv-web/bin/python {D}/web.py:*)",
              f"Bash({D}/.venv-web/bin/python {D}/elearning_deadlines.py:*)",
              f"Bash({D}/.venv-web/bin/python {D}/doc_read.py:*)",
              f"Bash({D}/.venv-web/bin/python {D}/doc_make.py:*)"]
if os.path.isdir(os.path.join(D, ".venv-tg")):
    allow.append(f"Bash({D}/.venv-tg/bin/python {D}/tg_read.py:*)")
node = shutil.which("node")
if node and os.path.isdir(os.path.join(D, "wa", "node_modules")):
    allow.append(f"Bash({node} {D}/wa/read.js:*)")

settings = os.path.join(WORK, ".claude", "settings.json")
with open(settings, "w", encoding="utf-8") as f:
    json.dump({"permissions": {"allow": allow}}, f, ensure_ascii=False, indent=2)
print(f"{settings}: {len(allow)} rules")

md = os.path.join(WORK, "CLAUDE.md")
if os.path.exists(md):
    print(f"{md}: exists, not touched")
else:
    tpl = open(os.path.join(WORK, "CLAUDE.md.example"), encoding="utf-8").read()
    tpl = (tpl.replace("{BOT_DIR}", D).replace("{NOTES_DIR}", profile.NOTES_DIR)
              .replace("{ASSISTANT_DIR}", profile.ASSISTANT_DIR).replace("{MEMORY_FILE}", profile.MEMORY_FILE)
              .replace("{NODE}", node or "/usr/bin/node").replace("{OWNER}", profile.OWNER)
              .replace("{LANG}", profile.LANG))
    open(md, "w", encoding="utf-8").write(tpl)
    print(f"{md}: created — open it and fill in the «About me» section")
