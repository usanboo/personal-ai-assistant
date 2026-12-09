#!/usr/bin/env python3
"""Браузер для бота — только чтение.

  web.py open URL [--profile P] [--offset N]   открыть страницу: текст + пронумерованные ссылки
  web.py follow K [--profile P] [--offset N]   перейти по ссылке №K с последней открытой страницы
  web.py more [--profile P] --offset N          следующая порция текста последней страницы

Ничего не нажимает и не отправляет: только GET-переходы по адресам.
Профиль (--profile) — сохранённый вход владельца (web_login.py); с профилем
разрешены только домены этого профиля. Без профиля — чистый браузер без cookies.
Ответ — JSON в stdout.
"""
import profile_cfg as profile  # личные настройки: config.json
import argparse
import fcntl
import ipaddress
import json
import os
import re
import socket
import sys
from urllib.parse import urljoin, urlparse

from playwright.sync_api import sync_playwright, Error as PWError

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES_DIR = os.path.join(BASE, "browser_profiles")
STATE_DIR = os.path.join(BASE, "browser_state")

# Профиль -> (стартовая страница для входа, разрешённые домены по суффиксу)
PROFILES = {k: (v["start"], v["domains"]) for k, v in profile.BROWSER_PROFILES.items()}
# Сессионные cookies (вход в порталы часто держится только на них) браузер
# стирает при закрытии — поэтому снимок cookies храним отдельно и подгружаем.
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
# Таблицы по колонкам: каждой ячейке — заголовок колонки, над которой она стоит
# (по положению на экране, так что rowspan/colspan не путают дни в расписании).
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
# Ссылки, которые меняют что-то на сервере, хотя это GET: выход, удаление, отписка…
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
        return False, "локальные адреса запрещены"
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except OSError:
        return False, "домен не резолвится"
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False, "адрес во внутренней сети"
    if profile:
        allowed = PROFILES[profile][1]
        if not any(host == d or host.endswith("." + d) for d in allowed):
            return False, f"с профилем {profile} разрешены только {', '.join(allowed)}"
    return True, ""


def check_url(url, profile):
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return "разрешены только http(s)"
    ok, why = host_ok(p.hostname, profile)
    return None if ok else why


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
        out({"error": "нет последней страницы — сначала open URL"}, 1)


def render(url, profile):
    """Открыть URL, вернуть (итоговый url, title, text, links)."""
    lock = None
    with sync_playwright() as pw:
        if profile:
            pdir = os.path.join(PROFILES_DIR, profile)
            if not os.path.isdir(pdir):
                out({"error": f"профиль {profile} не создан — владелец должен войти через web_login.py {profile}"}, 1)
            lock = open(os.path.join(PROFILES_DIR, f".{profile}.lock"), "w")
            fcntl.flock(lock, fcntl.LOCK_EX)
            ctx = pw.chromium.launch_persistent_context(pdir, headless=True, channel="chromium")
            load_cookies(ctx, pdir)
        else:
            browser = pw.chromium.launch(headless=True, channel="chromium")
            ctx = browser.new_context()
        ctx.set_default_timeout(30000)
        try:
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except PWError:
                pass
            final = page.url
            title = page.title()
            text = page.inner_text("body")
            raw = page.eval_on_selector_all(
                "a[href]", "els => els.map(e => [e.innerText.trim().slice(0,120), e.getAttribute('href')])"
            )
            tables = page.evaluate(TABLES_JS)
            if profile and not check_url(final, profile) and not is_login_page(final):
                save_cookies(ctx, pdir)  # продлённая сессия — на следующий раз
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
        links.append({"k": len(links) + 1, "text": re.sub(r"\s+", " ", t) or "(без текста)", "url": absu})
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["open", "follow", "more"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--profile", choices=sorted(PROFILES))
    ap.add_argument("--offset", type=int, default=0)
    a = ap.parse_args()
    prof = a.profile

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
            out({"error": "нет ссылки с таким номером"}, 1)
        if DANGER_RE.search(link["text"]) or DANGER_RE.search(link["url"]):
            out({"error": "ссылка похожа на действие (выход, удаление, отписка, запись, подтверждение) — не перехожу; спроси владельца", "link": link}, 1)
        url = link["url"]
    else:
        if not a.arg:
            out({"error": "нужен URL"}, 1)
        url = a.arg

    why = check_url(url, prof)
    if why:
        out({"error": why, "url": url}, 1)
    try:
        final, title, text, links, table_view = render(url, prof)
    except PWError as e:
        out({"error": "браузер: " + str(e).splitlines()[0][:300], "url": url}, 1)
    if prof and check_url(final, prof):
        # сервер увёл на чужой домен — чаще всего это страница входа (сессия истекла)
        out({"error": "сессия, похоже, истекла: портал увёл на " + str(urlparse(final).hostname)
             + " — владельцу нужно заново войти: web_login.py " + prof, "url": final}, 1)
    if prof and is_login_page(final):
        out({"error": "сессия истекла: портал показывает страницу входа — владельцу нужно заново войти: web_login.py " + prof,
             "url": final}, 1)
    respond(prof, final, title, text, links, max(0, a.offset), table_view)


if __name__ == "__main__":
    main()
