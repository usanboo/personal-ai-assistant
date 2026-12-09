#!/usr/bin/env python3
"""Send an email (SENDING — only after the owner's explicit «yes» in the chat).

  python3 mail_send.py --box main|job|ews '<json>'

json: {"to":"a@b.com[,c@d.com]","subject":"...","body":"...",
       "cc":"...", "in_reply_to":"<message-id>"}   (cc/in_reply_to are optional)

Mailboxes: main = main Gmail, job = second Gmail, ews = Exchange (EWS).
Secrets come from the bot's .env and are never printed.
"""
import argparse
import json
import sys

import mail_common as mc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--box", required=True, choices=["main", "job", "ews"])
    ap.add_argument("spec", help="JSON: to/subject/body[/cc/in_reply_to]")
    args = ap.parse_args()
    spec = json.loads(args.spec)
    for k in ("to", "subject", "body"):
        if not spec.get(k):
            sys.exit(f"missing field: {k}")
    if args.box == "ews":
        info = mc.ews_send(spec)
    else:
        info = mc.gmail_send(args.box, spec)
    print("OK: sent", info)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{type(e).__name__}: {e}")
