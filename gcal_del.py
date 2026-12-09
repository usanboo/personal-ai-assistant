#!/usr/bin/env python3
"""Delete a Google Calendar event by id (DANGEROUS — only after an explicit «yes»).

  python3 gcal_del.py --id <eventId>

The id comes from gcal_list.py. Calendar: GCAL_ID or primary. Deletes ONE event.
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
        title = ev.get("summary", "(no title)")
    except Exception:  # noqa: BLE001
        pass
    svc.events().delete(calendarId=CAL, eventId=args.id).execute()
    print(f"OK: deleted «{title}» (id {args.id})")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
