#!/usr/bin/env python3
"""A browser for the bot — read-only.

  web.py open URL [--profile P] [--offset N]   open a page: text + numbered links
  web.py follow K [--profile P] [--offset N]   follow link #K from the last opened page
  web.py more [--profile P] --offset N          the next chunk of text of the last page
  web.py save URL [--profile P]                 save: a file as is, a page as PDF (work/files/web/)

Clicks nothing and submits nothing: only GET navigation to addresses.
A profile (--profile) is the owner's saved login (web_login.py); with a profile
only that profile's domains are allowed. Without a profile — a clean browser without cookies.
Output — JSON on stdout.
"""
import profile_cfg as profile  # personal settings: config.json
import argparse
import fcntl
import ipaddress
import json
import os
import re
import socket
from datetime import datetime
import sys
from urllib.parse import urljoin, urlparse

from playwright.sync_api import sync_playwright, Error as PWError

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES_DIR = os.path.join(BASE, "browser_profiles")
STATE_DIR = os.path.join(BASE, "browser_state")

# Profile -> (start page for logging in, allowed domains by suffix)
PROFILES = {k: (v["start"], v["domains"]) for k, v in profile.BROWSER_PROFILES.items()}
# Session cookies (portal logins often rely on them alone) are erased by the browser
# on close — so we keep a snapshot of the cookies separately and load it.
COOKIES_FILE = "session_state.json"


def load_cookies(ctx, pdir):
    try:
        with open(os.path.join(pdir, COOKIES_FILE), encoding="utf-8") as f:
            cookies = json.load(f).get("cookies", [])
        if cookies:
            ctx.add_cookies(cookies)
    except (OSError, ValueError):
        pass


def save_cookies(ctx, pdir):
    path = os.path.join(pdir, COOKIES_FILE)
    state = ctx.storage_state()
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"cookies": state.get("cookies", [])}, f)
    os.replace(path + ".tmp", path)

TEXT_LIMIT = 12000
LINKS_LIMIT = 120
TABLE_LIMIT = 10000
# Tables by column: every cell gets the header of the column it stands under
# (by on-screen position, so rowspan/colspan don't mix up the days in a timetable).
TABLES_JS = r"""() => [...document.querySelectorAll('table')].slice(0, 5).map(t => {
  let hdr = null;
  for (const r of t.rows) {
    const cs = [...r.cells].filter(c => c.innerText.trim());
    if (cs.length >= 3) { hdr = cs.map(c => { const b = c.getBoundingClientRect();
      return [c.innerText.trim().replace(/\s+/g, ' '), b.left, b.right]; }); break; }
  }
  if (!hdr) return null;
  const names = new Set(hdr.map(h => h[0])), out = [];
  for (const c of t.querySelectorAll('td,th')) {
    if (c.querySelector('table')) continue;
    const tx = c.innerText.trim().replace(/\s*\n\s*/g, ' / ');
    if (!tx || names.has(tx)) continue;
    const b = c.getBoundingClientRect(), mid = (b.left + b.right) / 2;
    const h = hdr.find(x => mid >= x[1] && mid <= x[2]);
    if (h) out.push([h[0], tx.slice(0, 300)]);
  }
  return out.length ? out : null;
}).filter(Boolean)"""
# Links that change something on the server even though they are GET: logout, delete, unsubscribe…
DANGER_RE = re.compile(
    r"log\s*-?out|sign\s*-?out|abmeld|ausloggen|logoff|delete|l[öo]sch|remove|entfern|"
    r"unsubscri|abbestell|k[üu]ndig|storn|cancel|confirm|best[äa]tig|zur[üu]ckzieh|"
    r"withdraw|revoke|widerruf|submit|absend|einreich|buchen|anmeld",
    re.I,
)


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    sys.exit(code)


def host_ok(host, profile):
    host = (host or "").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".local") or host.endswith(".localhost"):
        return False, "local addresses are not allowed"
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except OSError:
        return False, "domain does not resolve"
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False, "address in a private network"
    if profile:
        allowed = PROFILES[profile][1]
        if not any(host == d or host.endswith("." + d) for d in allowed):
            return False, f"with profile {profile} only {', '.join(allowed)} are allowed"
    return True, ""


def check_url(url, profile):
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return "only http(s) is allowed"
    ok, why = host_ok(p.hostname, profile)
    return None if ok else why


def guard(ctx):
    """Check EVERY request of the browser context: no private/local addresses, also not via redirects.
    Page/frame navigations are fetched without following redirects, and each redirect target is
    checked before the browser follows it. Other requests (images, scripts, XHR) are checked by host.
    Returns a list that collects blocked navigations (to report them instead of an empty page)."""
    cache, blocked = {}, []

    def ok(url):
        p = urlparse(url)
        if p.scheme in ("data", "blob", "about"):
            return True
        if p.scheme not in ("http", "https"):
            return False
        h = (p.hostname or "").lower()
        if h not in cache:
            cache[h] = host_ok(h, None)[0]
        return cache[h]

    def handle(route, request):
        nav = request.is_navigation_request()
        if not ok(request.url):
            if nav:
                blocked.append(request.url)
            return route.abort("blockedbyclient")
        if not nav:
            return route.continue_()
        try:
            resp = route.fetch(max_redirects=0)
        except PWError:
            return route.abort()
        loc = resp.headers.get("location")
        if 300 <= resp.status < 400 and loc and not ok(urljoin(request.url, loc)):
            blocked.append(urljoin(request.url, loc))
            return route.abort("blockedbyclient")
        return route.fulfill(response=resp)

    ctx.route("**/*", handle)
    return blocked


def fetch_checked(ctx, url, profile):
    """GET with redirects followed by hand: every hop is checked (no private network)."""
    for _ in range(10):
        resp = ctx.request.get(url, max_redirects=0)
        loc = resp.headers.get("location")
        if not (300 <= resp.status < 400 and loc):
            return resp, url
        nxt = urljoin(url, loc)
        why = check_url(nxt, None)
        if why:
            out({"error": "the link redirects to a blocked address: " + why, "url": nxt}, 1)
        url = nxt
    out({"error": "too many redirects", "url": url}, 1)


def is_login_page(url):
    return bool(re.search(r"/login(/|\.|$)|/Shibboleth\.sso|/idp/profile/", urlparse(url).path, re.I))


def state_path(profile):
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    return os.path.join(STATE_DIR, f"last_{profile or 'public'}.json")


def save_state(profile, data):
    path = state_path(profile)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def load_state(profile):
    try:
        with open(state_path(profile), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        out({"error": "no last page — open a URL first"}, 1)


def render(url, profile):
    """Open a URL, return (final url, title, text, links)."""
    lock = None
    with sync_playwright() as pw:
        if profile:
            pdir = os.path.join(PROFILES_DIR, profile)
            if not os.path.isdir(pdir):
                out({"error": f"profile {profile} doesn't exist — the owner must log in with web_login.py {profile}"}, 1)
            lock = open(os.path.join(PROFILES_DIR, f".{profile}.lock"), "w")
            fcntl.flock(lock, fcntl.LOCK_EX)
            ctx = pw.chromium.launch_persistent_context(pdir, headless=True, channel="chromium")
            load_cookies(ctx, pdir)
        else:
            browser = pw.chromium.launch(headless=True, channel="chromium")
            ctx = browser.new_context()
        ctx.set_default_timeout(30000)
        blocked = guard(ctx)
        try:
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except PWError:
                pass
            final = page.url
            if blocked:
                out({"error": "navigation blocked (private network): " + blocked[0], "url": url}, 1)
            title = page.title()
            text = page.inner_text("body")
            raw = page.eval_on_selector_all(
                "a[href]", "els => els.map(e => [e.innerText.trim().slice(0,120), e.getAttribute('href')])"
            )
            tables = page.evaluate(TABLES_JS)
            if profile and not check_url(final, profile) and not is_login_page(final):
                save_cookies(ctx, pdir)  # refreshed session — for next time
        finally:
            ctx.close()
            if lock:
                lock.close()
    links, seen = [], set()
    for t, href in raw:
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        absu = urljoin(final, href)
        if absu in seen or urlparse(absu).scheme not in ("http", "https"):
            continue
        seen.add(absu)
        links.append({"k": len(links) + 1, "text": re.sub(r"\s+", " ", t) or "(no text)", "url": absu})
        if len(links) >= LINKS_LIMIT:
            break
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    tv = []
    for t in tables or []:
        groups = {}
        for col, cell in t:
            groups.setdefault(col, []).append(cell)
        tv.append("\n".join(f"## {col}\n- " + "\n- ".join(cells) for col, cells in groups.items()))
    table_view = "\n\n".join(tv)[:TABLE_LIMIT]
    return final, title, text, links, table_view


def respond(profile, final, title, text, links, offset, table_view=""):
    save_state(profile, {"url": final, "title": title, "text": text, "links": links, "table_view": table_view})
    res = {
        "url": final,
        "title": title,
        "text": text[offset:offset + TEXT_LIMIT],
        "text_total": len(text),
        "offset": offset,
    }
    if offset + TEXT_LIMIT < len(text):
        res["next_offset"] = offset + TEXT_LIMIT
    if offset == 0:
        if table_view:
            res["tables_by_column"] = table_view
        res["links"] = links
    out(res)


SAVE_DIR = os.path.join(BASE, "work", "files", "web")
SAVE_MAX = 45 * 1024 * 1024


def _safe(name):
    name = re.sub(r"[^\w.\- ]+", "_", name, flags=re.U).strip(" ._") or "file"
    return name[:80]


def save(url, profile):
    """Save from a link: a file (PDF etc.) as is; a web page as PDF. GET only, clicks nothing.
    Prints {"saved": path, ...}; the file can then be sent to the owner with send_file.py."""
    os.makedirs(SAVE_DIR, mode=0o700, exist_ok=True)
    lock = None
    with sync_playwright() as pw:
        if profile:
            pdir = os.path.join(PROFILES_DIR, profile)
            if not os.path.isdir(pdir):
                out({"error": f"profile {profile} doesn't exist — the owner must log in with web_login.py {profile}"}, 1)
            lock = open(os.path.join(PROFILES_DIR, f".{profile}.lock"), "w")
            fcntl.flock(lock, fcntl.LOCK_EX)
            ctx = pw.chromium.launch_persistent_context(pdir, headless=True, channel="chromium")
            load_cookies(ctx, pdir)
        else:
            browser = pw.chromium.launch(headless=True, channel="chromium")
            ctx = browser.new_context()
        ctx.set_default_timeout(60000)
        guard(ctx)
        try:
            resp, final = fetch_checked(ctx, url, profile)
            why = check_url(final, profile)
            if why or (profile and is_login_page(final)):
                out({"error": "the link led to " + str(urlparse(final).hostname) + " — "
                     + (why or "a login page (session expired?)"), "url": final}, 1)
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            stamp = datetime.now().strftime("%Y%m%d-%H%M")
            if ctype in ("text/html", "application/xhtml+xml", ""):
                page = ctx.new_page()
                page.goto(url, wait_until="domcontentloaded")
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except PWError:
                    pass
                title = page.title() or urlparse(final).path.rsplit("/", 1)[-1]
                path = os.path.join(SAVE_DIR, f"{_safe(title)}_{stamp}.pdf")
                page.pdf(path=path, format="A4", landscape=True, print_background=True,
                         margin={"top": "8mm", "bottom": "8mm", "left": "8mm", "right": "8mm"})
                kind = "page saved as PDF"
            else:
                body = resp.body()
                if len(body) > SAVE_MAX:
                    out({"error": f"the file is over {SAVE_MAX // 1024 // 1024} MB", "url": final}, 1)
                name = urlparse(final).path.rsplit("/", 1)[-1] or "file"
                cd = resp.headers.get("content-disposition") or ""
                m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
                if m:
                    name = m.group(1)
                base, ext = os.path.splitext(_safe(name))
                if not ext:
                    ext = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}.get(ctype, ".bin")
                path = os.path.join(SAVE_DIR, f"{base}_{stamp}{ext}")
                with open(path, "wb") as f:
                    f.write(body)
                title, kind = name, "file downloaded"
            os.chmod(path, 0o600)
            if profile and not check_url(final, profile) and not is_login_page(final):
                save_cookies(ctx, pdir)
        finally:
            ctx.close()
            if lock:
                lock.close()
    out({"saved": path, "kind": kind, "type": ctype or "text/html", "title": title,
         "size_kb": round(os.path.getsize(path) / 1024), "url": final,
         "next": f"python3 {BASE}/send_file.py '{path}' --caption '...'"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["open", "follow", "more", "save"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--profile", choices=sorted(PROFILES))
    ap.add_argument("--offset", type=int, default=0)
    a = ap.parse_args()
    prof = a.profile

    if a.cmd == "save":
        if not a.arg:
            out({"error": "a URL is needed"}, 1)
        why = check_url(a.arg, prof)
        if why:
            out({"error": why, "url": a.arg}, 1)
        try:
            save(a.arg, prof)
        except PWError as e:
            out({"error": "browser: " + str(e).splitlines()[0][:300], "url": a.arg}, 1)

    if a.cmd == "more":
        st = load_state(prof)
        respond(prof, st["url"], st["title"], st["text"], st["links"], max(0, a.offset), st.get("table_view", ""))

    if a.cmd == "follow":
        st = load_state(prof)
        try:
            k = int(a.arg)
            if k < 1:
                raise IndexError
            link = st["links"][k - 1]
        except (TypeError, ValueError, IndexError):
            out({"error": "no link with that number"}, 1)
        if DANGER_RE.search(link["text"]) or DANGER_RE.search(link["url"]):
            out({"error": "the link looks like an action (logout, delete, unsubscribe, sign-up, confirmation) — not following it; ask the owner", "link": link}, 1)
        url = link["url"]
    else:
        if not a.arg:
            out({"error": "a URL is required"}, 1)
        url = a.arg

    why = check_url(url, prof)
    if why:
        out({"error": why, "url": url}, 1)
    try:
        final, title, text, links, table_view = render(url, prof)
    except PWError as e:
        out({"error": "browser: " + str(e).splitlines()[0][:300], "url": url}, 1)
    if not prof and check_url(final, None):
        out({"error": "the page led to a blocked address: " + check_url(final, None), "url": final}, 1)
    if prof and check_url(final, prof):
        # the server redirected to another domain — usually a login page (session expired)
        out({"error": "the session seems to have expired: the portal redirected to " + str(urlparse(final).hostname)
             + " — the owner needs to log in again: web_login.py " + prof, "url": final}, 1)
    if prof and is_login_page(final):
        out({"error": "session expired: the portal shows a login page — the owner needs to log in again: web_login.py " + prof,
             "url": final}, 1)
    respond(prof, final, title, text, links, max(0, a.offset), table_view)


if __name__ == "__main__":
    main()
