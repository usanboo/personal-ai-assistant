#!/usr/bin/env python3
"""List Google Calendar events (to find/show/delete them).

  python3 gcal_list.py [--days 14] [--past 0] [--query "text"]   (--past N — start N days ago)

Prints JSON: events with id/summary/start/end/location. Calendar: GCAL_ID or primary.
Credentials: gcal_sa.json (service account, scope calendar.events).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from google.oauth2 import service_account
from googleapiclient.discovery import build

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(BOT_DIR, "gcal_token.json")
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CAL = os.environ.get("GCAL_ID", "primary")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--past", type=int, default=0, help="start N days ago (past events)")
    ap.add_argument("--query", default=None)
    args = ap.parse_args()
    creds = service_account.Credentials.from_service_account_file(os.path.join(BOT_DIR, "gcal_sa.json"), scopes=SCOPES)
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    now = datetime.now(timezone.utc)
    params = dict(calendarId=CAL, timeMin=(now - timedelta(days=args.past)).isoformat(),
                  timeMax=(now + timedelta(days=args.days)).isoformat(),
                  singleEvents=True, orderBy="startTime", maxResults=50)
    if args.query:
        params["q"] = args.query
    items = svc.events().list(**params).execute().get("items", [])
    out = []
    for e in items:
        s, en = e.get("start", {}), e.get("end", {})
        out.append({
            "id": e.get("id"),
            "summary": e.get("summary", ""),
            "start": s.get("dateTime") or s.get("date"),
            "end": en.get("dateTime") or en.get("date"),
            "location": e.get("location", ""),
        })
    print(json.dumps({"count": len(out), "events": out}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
