#!/usr/bin/env python3
"""Log in to a portal once for the bot. Run by the OWNER at the machine (needs a screen).

  ~/assistant/.venv-web/bin/python ~/assistant/web_login.py <profile from config.json>

A Chromium window opens. Log in as usual (login, password, 2FA), make sure
you see your page, and close the window. The login is saved in browser_profiles/<name>/,
and the bot can read the portal (read only). The bot is not allowed to run this script.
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
        sys.exit("give a profile: " + " | ".join(sorted(PROFILES)))
    name = sys.argv[1]
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        sys.exit("needs a screen: run it in a terminal on the machine itself, not over ssh")
    os.makedirs(PROFILES_DIR, mode=0o700, exist_ok=True)
    os.chmod(PROFILES_DIR, 0o700)
    pdir = os.path.join(PROFILES_DIR, name)
    start = PROFILES[name][0]
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(pdir, headless=False, channel="chromium", no_viewport=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(start)
        print(f"Log in at {start} and close the browser window once you see your page.")
        # snapshot cookies while the window is open: session cookies vanish on close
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
    print("Done, login saved. You can message the bot.")


if __name__ == "__main__":
    main()
