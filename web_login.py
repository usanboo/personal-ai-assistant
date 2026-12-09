#!/usr/bin/env python3
"""Один раз войти в портал для бота. Запускает ВЛАДЕЛЕЦ, сидя у ноута (нужен экран).

  ~/assistant/.venv-web/bin/python ~/assistant/web_login.py <профиль из config.json>

Откроется окно Chromium. Войди как обычно (логин, пароль, 2FA), убедись, что
видишь свою страницу, и закрой окно. Вход сохранится в browser_profiles/<имя>/,
и бот сможет читать портал (только читать). Боту этот скрипт не разрешён.
"""
import os
import sys

from playwright.sync_api import sync_playwright

from web import PROFILES, PROFILES_DIR, save_cookies


def lock_down(path):
    for root, dirs, files in os.walk(path):
        os.chmod(root, 0o700)
        for f in files:
            try:
                os.chmod(os.path.join(root, f), 0o600)
            except OSError:
                pass


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in PROFILES:
        sys.exit("укажи профиль: " + " | ".join(sorted(PROFILES)))
    name = sys.argv[1]
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        sys.exit("нужен экран: запусти в терминале на самом ноуте, не по ssh")
    os.makedirs(PROFILES_DIR, mode=0o700, exist_ok=True)
    os.chmod(PROFILES_DIR, 0o700)
    pdir = os.path.join(PROFILES_DIR, name)
    start = PROFILES[name][0]
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(pdir, headless=False, channel="chromium", no_viewport=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(start)
        print(f"Войди в {start} и закрой окно браузера, когда увидишь свою страницу.")
        # снимаем cookies, пока окно открыто: сессионные пропадут при закрытии
        while True:
            try:
                if not ctx.pages:
                    break
                save_cookies(ctx, pdir)
                ctx.pages[0].wait_for_timeout(2000)
            except Exception:
                break
        try:
            ctx.close()
        except Exception:
            pass
    lock_down(pdir)
    print("Готово, вход сохранён. Можно писать боту.")


if __name__ == "__main__":
    main()
