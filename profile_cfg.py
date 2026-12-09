"""Personal settings — loaded from config.json next to this file (copy config.example.json).

Everything that is specific to *you* lives in config.json, not in the code:
who you are (for the AI prompts), the language of replies, Moodle sites/courses,
browser login profiles, a timetable page to watch, where your notes are.
"""
import json
import os

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
_PATH = os.path.join(BOT_DIR, "config.json")

try:
    with open(_PATH, encoding="utf-8") as f:
        CFG = json.load(f)
except FileNotFoundError:
    CFG = {}

# One line about you, used in every AI prompt, e.g. "Alex, CS student in Berlin, works part-time"
OWNER = CFG.get("owner", "the owner")
# Language of all AI-written messages (briefings, digests, reminders)
LANG = CFG.get("language", "English")
# Moodle: {"site_name": {"profile": "browser_profile_name", "url": "https://moodle.example.edu/my/"}}
MOODLE_SITES = CFG.get("moodle", {}).get("sites", {})
# Only courses whose name contains one of these strings (empty = all courses)
MOODLE_COURSES = CFG.get("moodle", {}).get("courses", [])
# Browser login profiles for web.py: {"name": {"start": "https://…/login", "domains": ["example.edu"]}}
BROWSER_PROFILES = CFG.get("browser_profiles", {})
# Optional public page with a timetable table; the watcher reports changed rows ("" = off)
SCHEDULE_URL = CFG.get("schedule_url", "")
# Folder with your lecture notes / markdown notes for notes.py
NOTES_DIR = os.path.expanduser(CFG.get("notes_dir", "~/notes"))


def fill(prompt: str) -> str:
    """Insert {OWNER} and {LANG} into a prompt (only these exact tokens are replaced)."""
    return prompt.replace("{OWNER}", OWNER).replace("{LANG}", LANG)
