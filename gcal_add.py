#!/usr/bin/env python3
"""Создать событие в Google Calendar по JSON-спецификации.

Использование:
  python3 gcal_add.py '{"summary":"...","start":"2026-10-20T15:00:00","end":"2026-10-20T16:00:00","tz":"Europe/Berlin","location":"...","description":"..."}'

Токен из gcal_token.json (авторизация — gcal_auth.py). Календарь: GCAL_ID или primary.
"""
import json
import os
import sys

from google.oauth2 import service_account
from googleapiclient.discovery import build

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(BOT_DIR, "gcal_token.json")
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CAL = os.environ.get("GCAL_ID", "primary")


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: gcal_add.py '<json spec>'")
    spec = json.loads(sys.argv[1])
    for k in ("summary", "start", "end"):
        if not spec.get(k):
            sys.exit(f"missing field: {k}")
    creds = service_account.Credentials.from_service_account_file(os.path.join(BOT_DIR, "gcal_sa.json"), scopes=SCOPES)
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    tz = spec.get("tz", os.environ.get("GCAL_TZ", "Europe/Berlin"))
    body = {
        "summary": spec["summary"],
        "start": {"dateTime": spec["start"], "timeZone": tz},
        "end": {"dateTime": spec["end"], "timeZone": tz},
    }
    if spec.get("location"):
        body["location"] = spec["location"]
    if spec.get("description"):
        body["description"] = spec["description"]
    ev = svc.events().insert(calendarId=CAL, body=body).execute()
    print("OK:", ev.get("summary"), "|", ev.get("start", {}).get("dateTime"), "|", ev.get("htmlLink"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
