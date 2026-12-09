#!/usr/bin/env python3
"""Log in to your PERSONAL Telegram account to read chats (Telethon). Run by the OWNER:

  cd ~/assistant && .venv-tg/bin/python tg_login.py

Asks for api_id / api_hash (from my.telegram.org), the phone number, the code from Telegram
and the cloud password if enabled. None of it is printed. Saves:
  tg_user.env      — api_id/api_hash (600)
  tg_user.session  — the login (600). This is FULL access to the account: don't copy it,
                     don't commit it. Revoke: Telegram → Settings → Devices.
The bot is NOT allowed to run this script; it only reads via tg_read.py.
"""
import asyncio
import getpass
import os
import sys

from telethon import TelegramClient, errors


def where(t) -> str:
    """Where Telegram sent the code — by SentCodeType*."""
    n = type(t).__name__ if t is not None else ""
    return {
        "SentCodeTypeApp": "to the Telegram app — the «Telegram» chat with a blue tick (check the Archive too)",
        "SentCodeTypeSms": "by SMS",
        "SentCodeTypeCall": "by a phone call (the code is read out)",
        "SentCodeTypeFlashCall": "by a flash call (code = last digits of the number)",
        "SentCodeTypeMissedCall": "by a missed call (code = last digits of the number)",
        "SentCodeTypeEmailCode": "to the e-mail linked to your Telegram login",
        "SentCodeTypeFragmentSms": "via Fragment (anonymous number)",
        "SentCodeTypeFirebaseSms": "by SMS",
        "CodeTypeSms": "by SMS",
        "CodeTypeCall": "by a phone call",
        "CodeTypeFlashCall": "by a flash call",
        "CodeTypeMissedCall": "by a missed call",
        "CodeTypeFragmentSms": "via Fragment",
    }.get(n, n or "unknown destination")

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(BOT_DIR, "tg_user.env")
SESSION = os.path.join(BOT_DIR, "tg_user")  # Telethon appends .session


def load_env():
    d = {}
    if os.path.exists(ENV):
        for line in open(ENV, encoding="utf-8"):
            if "=" in line:
                k, v = line.strip().split("=", 1)
                d[k] = v
    return d


async def main():
    os.umask(0o077)
    if not sys.stdin.isatty():
        sys.exit("Run it in a terminal (you need to type the code).")
    env = load_env()
    if not (env.get("TG_API_ID") and env.get("TG_API_HASH")):
        api_id = input("api_id (a number from my.telegram.org): ").strip()
        api_hash = getpass.getpass("api_hash (input hidden): ").strip()
        if not api_id.isdigit() or len(api_hash) < 16:
            sys.exit("Looks like a typo: api_id is a number, api_hash is a long string.")
        with open(ENV, "w", encoding="utf-8") as f:
            f.write(f"TG_API_ID={api_id}\nTG_API_HASH={api_hash}\n")
        env = {"TG_API_ID": api_id, "TG_API_HASH": api_hash}
    os.chmod(ENV, 0o600)

    client = TelegramClient(SESSION, int(env["TG_API_ID"]), env["TG_API_HASH"],
                            device_model="Assistant (read-only)",
                            system_version="Linux", app_version="1.0")
    await client.connect()
    if not await client.is_user_authorized():
        phone = input("Phone number (+1...): ").strip().replace(" ", "")
        sent = await client.send_code_request(phone)
        while True:
            print(f"Code sent: {where(sent.type)}."
                  + (f" If it doesn't arrive, type r and Telegram will send it another way ({where(sent.next_type)})."
                     if getattr(sent, "next_type", None) else ""))
            code = input("Code (or r to resend): ").strip()
            if code.lower() == "r":
                sent = await client.send_code_request(phone, force_sms=True)
                continue
            try:
                await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
                break
            except errors.SessionPasswordNeededError:
                await client.sign_in(password=getpass.getpass("Cloud password (input hidden): "))
                break
            except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError):
                print("Wrong code, try again.")
    me = await client.get_me()
    await client.disconnect()
    os.chmod(SESSION + ".session", 0o600)
    print(f"\nDone: logged in as {me.first_name or ''} {me.last_name or ''}".rstrip()
          + ". Session saved to tg_user.session (600). You can close the window.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except errors.FloodWaitError as e:
        sys.exit(f"Telegram asks to wait {e.seconds // 60 + 1} min before a new code — "
                 f"too many attempts. Don't restart earlier.")
    except errors.PhoneNumberInvalidError:
        sys.exit("Number rejected: use the full format with + and the country code, e.g. +1...")
    except errors.PhoneCodeExpiredError:
        sys.exit("The code expired — run the script again.")
    except (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError):
        sys.exit("api_id/api_hash rejected. Delete tg_user.env and enter the keys again.")
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
