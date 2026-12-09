#!/usr/bin/env python3
"""Change a Google Calendar event (reschedule / edit) by id.

  python3 gcal_update.py '{"id":"...","start":"...","end":"...","summary":"...","location":"...","tz":"Europe/Berlin"}'

Changes only the given fields. To reschedule pass both start and end. Scope calendar.events.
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
        sys.exit("usage: gcal_update.py '<json {id,start?,end?,summary?,location?}>'")
    spec = json.loads(sys.argv[1])
    eid = spec.get("id")
    if not eid:
        sys.exit("an id is required (take it from gcal_list.py)")
    tz = spec.get("tz", os.environ.get("GCAL_TZ", "Europe/Berlin"))
    creds = service_account.Credentials.from_service_account_file(os.path.join(BOT_DIR, "gcal_sa.json"), scopes=SCOPES)
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    body = {}
    if spec.get("start"):
        body["start"] = {"dateTime": spec["start"], "timeZone": tz}
    if spec.get("end"):
        body["end"] = {"dateTime": spec["end"], "timeZone": tz}
    for k in ("summary", "location", "description"):
        if spec.get(k):
            body[k] = spec[k]
    if not body:
        sys.exit("nothing to change: pass start/end or summary/location")
    ev = svc.events().patch(calendarId=CAL, eventId=eid, body=body).execute()
    s = ev.get("start", {})
    print("OK:", ev.get("summary"), "|", s.get("dateTime") or s.get("date"), "|", ev.get("htmlLink"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
