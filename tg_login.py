#!/usr/bin/env python3
"""Вход в ЛИЧНЫЙ аккаунт Telegram для чтения чатов (Telethon). Запускает ВЛАДЕЛЕЦ:

  cd ~/assistant && .venv-tg/bin/python tg_login.py

Спросит api_id / api_hash (с my.telegram.org), номер телефона, код из Telegram
и облачный пароль, если включён. Ничего из этого не печатается. Сохраняет:
  tg_user.env      — api_id/api_hash (600)
  tg_user.session  — вход (600). Это ПОЛНЫЙ доступ к аккаунту: не копировать,
                     не коммитить. Отозвать: Telegram → Настройки → Устройства.
Боту этот скрипт НЕ разрешён; бот только читает через tg_read.py.
"""
import asyncio
import getpass
import os
import sys

from telethon import TelegramClient, errors


def where(t) -> str:
    """Куда Telegram отправил код — по типу SentCodeType*."""
    n = type(t).__name__ if t is not None else ""
    return {
        "SentCodeTypeApp": "в приложение Telegram — чат «Telegram» с синей галочкой (проверь и Архив)",
        "SentCodeTypeSms": "по SMS",
        "SentCodeTypeCall": "звонком (код продиктуют)",
        "SentCodeTypeFlashCall": "сбросом звонка (код = последние цифры номера)",
        "SentCodeTypeMissedCall": "пропущенным звонком (код = последние цифры номера)",
        "SentCodeTypeEmailCode": "на почту, привязанную ко входу в Telegram",
        "SentCodeTypeFragmentSms": "через Fragment (анонимный номер)",
        "SentCodeTypeFirebaseSms": "по SMS",
        "CodeTypeSms": "по SMS",
        "CodeTypeCall": "звонком",
        "CodeTypeFlashCall": "сбросом звонка",
        "CodeTypeMissedCall": "пропущенным звонком",
        "CodeTypeFragmentSms": "через Fragment",
    }.get(n, n or "неизвестно куда")

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(BOT_DIR, "tg_user.env")
SESSION = os.path.join(BOT_DIR, "tg_user")  # Telethon допишет .session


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
        sys.exit("Запусти в терминале (нужен ввод кода).")
    env = load_env()
    if not (env.get("TG_API_ID") and env.get("TG_API_HASH")):
        api_id = input("api_id (число с my.telegram.org): ").strip()
        api_hash = getpass.getpass("api_hash (ввод скрыт): ").strip()
        if not api_id.isdigit() or len(api_hash) < 16:
            sys.exit("Похоже на опечатку: api_id — число, api_hash — длинная строка.")
        with open(ENV, "w", encoding="utf-8") as f:
            f.write(f"TG_API_ID={api_id}\nTG_API_HASH={api_hash}\n")
        env = {"TG_API_ID": api_id, "TG_API_HASH": api_hash}
    os.chmod(ENV, 0o600)

    client = TelegramClient(SESSION, int(env["TG_API_ID"]), env["TG_API_HASH"],
                            device_model="Ассистент (ноут, только чтение)",
                            system_version="Linux", app_version="1.0")
    await client.connect()
    if not await client.is_user_authorized():
        phone = input("Номер телефона (+49...): ").strip().replace(" ", "")
        sent = await client.send_code_request(phone)
        while True:
            print(f"Код отправлен: {where(sent.type)}."
                  + (f" Если не придёт — введи r, и Telegram пришлёт иначе ({where(sent.next_type)})."
                     if getattr(sent, "next_type", None) else ""))
            code = input("Код (или r — прислать ещё раз): ").strip()
            if code.lower() == "r":
                sent = await client.send_code_request(phone, force_sms=True)
                continue
            try:
                await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
                break
            except errors.SessionPasswordNeededError:
                await client.sign_in(password=getpass.getpass("Облачный пароль (ввод скрыт): "))
                break
            except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError):
                print("Код неверный, попробуй ещё раз.")
    me = await client.get_me()
    await client.disconnect()
    os.chmod(SESSION + ".session", 0o600)
    print(f"\nГотово: вошёл как {me.first_name or ''} {me.last_name or ''}".rstrip()
          + ". Сессия сохранена в tg_user.session (600). Окно можно закрыть.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except errors.FloodWaitError as e:
        sys.exit(f"Telegram просит подождать {e.seconds // 60 + 1} мин. перед новым кодом — "
                 f"слишком много попыток. Не перезапускай раньше.")
    except errors.PhoneNumberInvalidError:
        sys.exit("Номер не принят: нужен полный формат с + и кодом страны, например +49...")
    except errors.PhoneCodeExpiredError:
        sys.exit("Код устарел — запусти скрипт заново.")
    except (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError):
        sys.exit("api_id/api_hash не приняты. Удали tg_user.env и введи ключи заново.")
    except KeyboardInterrupt:
        sys.exit("\nПрервано.")
