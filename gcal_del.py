#!/usr/bin/env python3
"""Удалить событие Google Calendar по id (ОПАСНО — только после явного «да»).

  python3 gcal_del.py --id <eventId>

id берётся из gcal_list.py. Календарь: GCAL_ID или primary. Удаляет ОДНО событие.
"""
import argparse
import os
import sys

from google.oauth2 import service_account
from googleapiclient.discovery import build

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(BOT_DIR, "gcal_token.json")
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CAL = os.environ.get("GCAL_ID", "primary")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    args = ap.parse_args()
    creds = service_account.Credentials.from_service_account_file(os.path.join(BOT_DIR, "gcal_sa.json"), scopes=SCOPES)
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    title = "?"
    try:
        ev = svc.events().get(calendarId=CAL, eventId=args.id).execute()
        title = ev.get("summary", "(без названия)")
    except Exception:  # noqa: BLE001
        pass
    svc.events().delete(calendarId=CAL, eventId=args.id).execute()
    print(f"OK: удалено «{title}» (id {args.id})")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
