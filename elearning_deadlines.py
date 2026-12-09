#!/usr/bin/env python3
"""Deadlines from the owner's Moodle courses — for the watcher and the bot.

  .venv-web/bin/python elearning_deadlines.py [--days 30] [--site all|<site from config.json>]

Sites and login profiles — config.json → moodle.sites.
Takes the same list as Moodle's «Timeline» block (core_calendar_get_action_events_by_timesort):
only what still has to be done — Moodle removes submitted items itself. Also keeps the sessions alive.
JSON on stdout:
  {"events": [{"site", "id", "name", "course", "due" (ISO), "type", "url"}],
   "login_needed": ["uni", ...],      — profiles whose login expired
   "errors": {"site": "..."}}
"""
import profile_cfg as profile  # personal settings: config.json
import argparse
import fcntl
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

from playwright.sync_api import sync_playwright, Error as PWError

from web import PROFILES_DIR, check_url, is_login_page, load_cookies, save_cookies

# site -> (profile, Moodle «My courses»/dashboard page)
SITES = {k: (v["profile"], v["url"]) for k, v in profile.MOODLE_SITES.items()}

FETCH_JS = r"""async ([from, to]) => {
  if (typeof M === 'undefined' || !M.cfg || !M.cfg.sesskey) return {nomoodle: true};
  const body = [{index: 0, methodname: 'core_calendar_get_action_events_by_timesort',
                 args: {timesortfrom: from, timesortto: to, limitnum: 50}}];
  const r = await fetch(M.cfg.wwwroot + '/lib/ajax/service.php?sesskey=' + M.cfg.sesskey +
                        '&info=core_calendar_get_action_events_by_timesort',
                        {method: 'POST', body: JSON.stringify(body),
                         headers: {'Content-Type': 'application/json'}});
  return await r.json();
}"""
LOGIN_ERRORS = ("servicerequireslogin", "requireloginerror", "invalidsesskey", "sessiontimedout")
DENIED_RE = re.compile(r"zugang verweigert|nicht berechtigt|anmeldedienst", re.I)


class LoginNeeded(Exception):
    pass


def fetch_site(ctx, site, url, profile, t0, days):
    page = ctx.new_page()
    page.set_default_timeout(30000)
    try:
        page.goto(url, wait_until="domcontentloaded")
        final = page.url
        if check_url(final, profile) or is_login_page(final) or DENIED_RE.search(page.title() or ""):
            raise LoginNeeded
        res = page.evaluate(FETCH_JS, [t0, t0 + days * 86400])
    finally:
        page.close()
    if isinstance(res, dict) and res.get("nomoodle"):
        raise LoginNeeded
    if not isinstance(res, list) or not res or res[0].get("error"):
        exc = (res[0].get("exception") or {}) if isinstance(res, list) and res else {}
        if exc.get("errorcode") in LOGIN_ERRORS:
            raise LoginNeeded
        raise RuntimeError("moodle: " + str(exc.get("message") or res)[:200])
    events = []
    for e in res[0]["data"].get("events", []):
        events.append({
            "site": site,
            "id": f"{site}:{e.get('id')}",
            "name": e.get("activityname") or e.get("name"),
            "course": (e.get("course") or {}).get("fullname", ""),
            "due": datetime.fromtimestamp(e["timesort"], timezone.utc).astimezone().isoformat(),
            "type": e.get("modulename", ""),
            "url": e.get("url", ""),
        })
    return events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--site", default="all", choices=["all", *SITES])
    a = ap.parse_args()
    sites = list(SITES) if a.site == "all" else [a.site]
    by_profile = {}
    for s in sites:
        by_profile.setdefault(SITES[s][0], []).append(s)

    t0 = int(time.time())
    result = {"events": [], "login_needed": [], "errors": {}}
    with sync_playwright() as pw:
        for profile, psites in by_profile.items():
            pdir = os.path.join(PROFILES_DIR, profile)
            if not os.path.isdir(pdir):
                result["login_needed"].append(profile)
                continue
            with open(os.path.join(PROFILES_DIR, f".{profile}.lock"), "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                ctx = pw.chromium.launch_persistent_context(pdir, headless=True, channel="chromium")
                ok = False
                try:
                    load_cookies(ctx, pdir)
                    for s in psites:
                        try:
                            result["events"] += fetch_site(ctx, s, SITES[s][1], profile, t0, a.days)
                            ok = True
                        except LoginNeeded:
                            if profile not in result["login_needed"]:
                                result["login_needed"].append(profile)
                        except (PWError, RuntimeError) as e:
                            result["errors"][s] = str(e).splitlines()[0][:200]
                    if ok:
                        save_cookies(ctx, pdir)  # refreshed sessions — for next time
                finally:
                    ctx.close()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
