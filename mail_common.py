"""Shared mail helpers for the bot: Gmail (IMAP/SMTP) and Exchange/Outlook (EWS, optional).

Imported by mail_read.py and mail_send.py (in the same folder).
Secrets come only from the environment (the bot's .env) and are never printed:
  GMAIL_MAIN_USER / GMAIL_MAIN_PASS   — main Gmail (app password)
  GMAIL_JOB_USER  / GMAIL_JOB_PASS    — second Gmail, optional
  EWS_USER / EWS_PASSWORD             — Exchange login and password (university/work), optional
  EWS_ADDRESS / EWS_SERVER            — mailbox address and EWS server (e.g. mail.example.edu)
"""
import email
import imaplib
import mimetypes
import os
import re
import smtplib
import ssl
from datetime import datetime
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
# Attachments are saved here — the bot puts received files here too, and it is
# allowed to read them (Read(tg_files/**)).
ATTACH_DIR = os.path.join(BOT_DIR, "work", "tg_files")


# Outgoing attachments: ONLY from these folders, and never anything that looks like a secret —
# so that text in a read email can't get .env, keys or sessions sent out.
ATTACH_ROOTS = [os.path.join(BOT_DIR, "work", "tg_files"), os.path.join(BOT_DIR, "work", "files")]
SECRET_RE = re.compile(r"(^|/)\.env|session|token|secret|credential|password|_sa\.json|\.pem$|\.key$|"
                       r"rclone\.conf|cookies", re.I)


def attach_path(att):
    """A path from the spec ("tg_files/x.pdf" or absolute) → the real path, or SystemExit."""
    p = os.path.expanduser(att)
    if not os.path.isabs(p):
        p = os.path.join(BOT_DIR, "work", p)
    real = os.path.realpath(p)
    if not any(real.startswith(os.path.realpath(r) + os.sep) for r in ATTACH_ROOTS):
        raise SystemExit("attachments only from work/tg_files or work/files")
    if SECRET_RE.search(real):
        raise SystemExit("looks like a secret — not attaching it")
    if not os.path.isfile(real):
        raise SystemExit(f"no such attachment: {att}")
    return real


def _load_env():
    # read the .env next to the script ourselves: the scripts are started by the child process
    # claude -p, which doesn't have the bot's .env variables. setdefault — so that
    # an already set environment takes priority.
    p = os.path.join(BOT_DIR, ".env")
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_env()

# Per mailbox — a list of allowed key pairs (the first filled one is used).
# job also accepts older GMAIL2_* names, main — GMAIL1_* as fallback names.
GMAIL = {
    "main": [("GMAIL_MAIN_USER", "GMAIL_MAIN_PASS"), ("GMAIL1_USER", "GMAIL1_APP_PASSWORD")],
    "job": [("GMAIL_JOB_USER", "GMAIL_JOB_PASS"), ("GMAIL2_USER", "GMAIL2_APP_PASSWORD")],
}
EWS_ADDRESS = os.environ.get("EWS_ADDRESS", "")
SNIPPET = 600       # in lists — a short snippet
FULL_LIMIT = 20000  # «full»: a cap so 100 KB newsletters don't flood the context


# --- text / html --------------------------------------------------------------

class _Html(HTMLParser):
    SKIP = {"script", "style", "head"}
    BLOCK = {"p", "div", "br", "tr", "li", "ul", "ol", "table", "h1", "h2", "h3", "blockquote"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html):
    p = _Html()
    p.feed(html)
    p.close()
    return "".join(p.parts)


def tidy(text):
    text = re.sub(r"[ \t ​]+", " ", text or "")
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _dh(value):
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def safe_name(name):
    name = os.path.basename(name or "")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return name[:80]


def _full(text):
    return {"body": text[:FULL_LIMIT], "truncated": len(text) > FULL_LIMIT,
            "length": len(text)}


# --- Gmail IMAP (reading) -------------------------------------------------------

def _gmail_creds(box):
    for uk, pk in GMAIL[box]:
        user, pwd = os.environ.get(uk), os.environ.get(pk)
        if user and pwd:
            return user, pwd
    names = " or ".join(f"{uk}+{pk}" for uk, pk in GMAIL[box])
    raise SystemExit(f"no credentials for mailbox {box}: set {names} in the bot's .env")


# Which folder to read: "inbox" or "sent". mail_read.py --folder changes it.
FOLDER = "inbox"


def set_folder(folder):
    global FOLDER
    FOLDER = folder


def _gmail_sent_folder(imap):
    """The sent folder by its \\Sent flag (its name depends on the mailbox language)."""
    _, rows = imap.list()
    for raw in rows or []:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        if "\\Sent" in line:
            name = line.rsplit(' "/" ', 1)[-1].strip()
            return name if name.startswith('"') else f'"{name}"'
    return '"[Gmail]/Sent Mail"'


def _imap(box):
    user, pwd = _gmail_creds(box)
    imap = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    imap.login(user, pwd)
    imap.select(_gmail_sent_folder(imap) if FOLDER == "sent" else "INBOX", readonly=True)
    return imap


def _logout(imap):
    try:
        imap.logout()
    except Exception:
        pass


def _part_text(msg):
    if msg.is_multipart():
        plain = html = None
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if part.get("Content-Disposition", "").startswith("attachment"):
                continue
            ctype = part.get_content_type()
            try:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                text = payload.decode(part.get_content_charset() or "utf-8", "replace")
            except Exception:
                continue
            if ctype == "text/plain" and plain is None:
                plain = text
            elif ctype == "text/html" and html is None:
                html = text
        body = plain if plain else (html_to_text(html) if html else "")
    else:
        try:
            body = (msg.get_payload(decode=True) or b"").decode(
                msg.get_content_charset() or "utf-8", "replace")
        except Exception:
            body = ""
        if msg.get_content_type() == "text/html":
            body = html_to_text(body)
    return tidy(body)


def _gmail_attachments(msg):
    """Attachment parts of a message in order: (part, name)."""
    out = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        fn = part.get_filename()
        disp = part.get("Content-Disposition", "")
        if fn or disp.startswith("attachment"):
            out.append((part, _dh(fn) or "attachment"))
    return out


def _gmail_meta(box, uid, msg, unseen):
    try:
        dt = parsedate_to_datetime(msg.get("Date"))
        date = dt.astimezone().isoformat(timespec="minutes") if dt else (msg.get("Date") or "")
    except Exception:
        date = msg.get("Date") or ""
    name, addr = parseaddr(_dh(msg.get("From")))
    return {
        "box": box,
        "uid": uid,
        "message_id": (msg.get("Message-ID") or "").strip(),
        "from": f"{name} <{addr}>" if name else addr,
        "to": _dh(msg.get("To")),
        "date": date,
        "subject": _dh(msg.get("Subject")),
        "unread": unseen,
    }


def _gmail_fetch(imap, uid):
    typ, data = imap.uid("FETCH", uid, "(RFC822)")
    if typ != "OK" or not data or not data[0] or not isinstance(data[0], tuple):
        return None
    return email.message_from_bytes(data[0][1])


def _gmail_summaries(box, imap, uids):
    _, un = imap.uid("SEARCH", None, "UNSEEN")
    unseen = set(un[0].split()) if un and un[0] else set()
    out = []
    for u in uids:
        msg = _gmail_fetch(imap, u)
        if msg is None:
            continue
        body = _part_text(msg)
        rec = _gmail_meta(box, u.decode(), msg, u in unseen)
        rec["snippet"] = body[:SNIPPET]
        rec["truncated"] = len(body) > SNIPPET
        rec["attachments"] = len(_gmail_attachments(msg))
        out.append(rec)
    return out


def gmail_list(box, n=10):
    imap = _imap(box)
    try:
        _, data = imap.uid("SEARCH", None, "ALL")
        uids = data[0].split()[-n:][::-1]  # the last n, newest first
        return _gmail_summaries(box, imap, uids)
    finally:
        _logout(imap)


def gmail_search(box, query, n=10):
    """Search with Gmail syntax (as in the search box): from:, subject:,
    newer_than:7d, has:attachment, words..."""
    imap = _imap(box)
    try:
        imap.literal = query.encode("utf-8")
        typ, data = imap.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        if typ != "OK":
            raise SystemExit(f"Gmail search failed: {typ}")
        uids = (data[0] or b"").split()[-n:][::-1]
        return _gmail_summaries(box, imap, uids)
    finally:
        _logout(imap)


def gmail_get(box, uid):
    """The full email: headers, full text (up to FULL_LIMIT), attachments."""
    imap = _imap(box)
    try:
        msg = _gmail_fetch(imap, str(uid))
        if msg is None:
            raise SystemExit(f"email uid={uid} not found in {box}")
        _, un = imap.uid("SEARCH", None, "UNSEEN")
        unseen = str(uid).encode() in set(un[0].split()) if un and un[0] else False
        rec = _gmail_meta(box, str(uid), msg, unseen)
        rec["cc"] = _dh(msg.get("Cc"))
        rec.update(_full(_part_text(msg)))
        rec["attachments"] = [
            {"index": i, "filename": fn, "type": part.get_content_type(),
             "size": len(part.get_payload(decode=True) or b"")}
            for i, (part, fn) in enumerate(_gmail_attachments(msg))]
        return rec
    finally:
        _logout(imap)


def gmail_attachment(box, uid, index):
    """Save attachment #index to work/tg_files/, return the path relative to work/."""
    imap = _imap(box)
    try:
        msg = _gmail_fetch(imap, str(uid))
        if msg is None:
            raise SystemExit(f"email uid={uid} not found in {box}")
        atts = _gmail_attachments(msg)
        if not 0 <= index < len(atts):
            raise SystemExit(f"the email has {len(atts)} attachments, no index {index}")
        part, fn = atts[index]
        return _save_attachment(fn, part.get_payload(decode=True) or b"")
    finally:
        _logout(imap)


def _save_attachment(filename, data):
    os.makedirs(ATTACH_DIR, exist_ok=True)
    name = f"mail_{datetime.now():%Y%m%d%H%M%S}_{safe_name(filename)}"
    path = os.path.join(ATTACH_DIR, name)
    with open(path, "wb") as f:
        f.write(data)
    return {"saved": f"tg_files/{name}", "size": len(data)}


# --- Gmail SMTP (sending) -------------------------------------------------------

def gmail_send(box, spec):
    user, pwd = _gmail_creds(box)
    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = spec["to"]
    if spec.get("cc"):
        msg["Cc"] = spec["cc"]
    msg["Subject"] = spec["subject"]
    if spec.get("in_reply_to"):
        msg["In-Reply-To"] = spec["in_reply_to"]
        msg["References"] = spec["in_reply_to"]
    msg.set_content(spec["body"])
    att = spec.get("attach")
    if att:
        att = attach_path(att)
        with open(att, "rb") as f:
            data = f.read()
        ctype, _ = mimetypes.guess_type(att)
        maintype, subtype = (ctype.split("/", 1) if ctype else ("application", "octet-stream"))
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=os.path.basename(att))
    ctx = ssl.create_default_context()
    with smtplib.SMTP("smtp.gmail.com", 587) as s:
        s.starttls(context=ctx)
        s.login(user, pwd)
        s.send_message(msg)
    return f"{user} -> {spec['to']}"


# --- Exchange EWS ---------------------------------------------------------------

def _ews_account():
    from exchangelib import (DELEGATE, NTLM, Account, Configuration,
                             Credentials)
    user, pwd = os.environ.get("EWS_USER"), os.environ.get("EWS_PASSWORD")
    if not user or not pwd:
        raise SystemExit("EWS_USER/EWS_PASSWORD are not set in the bot's .env")
    cfg = Configuration(server=os.environ.get("EWS_SERVER", ""),
                        credentials=Credentials(user, pwd), auth_type=NTLM)
    return Account(primary_smtp_address=EWS_ADDRESS, config=cfg,
                   autodiscover=False, access_type=DELEGATE)


def _mb(mb):
    if not mb:
        return ""
    if mb.name and mb.email_address and mb.name != mb.email_address:
        return f"{mb.name} <{mb.email_address}>"
    return mb.email_address or mb.name or ""


def _ews_text(item):
    from exchangelib import HTMLBody
    text = getattr(item, "text_body", None)
    body = getattr(item, "body", None)
    if not text and body:
        text = html_to_text(str(body)) if isinstance(body, HTMLBody) else str(body)
    return tidy(text or "")


def _ews_meta(item):
    rec = getattr(item, "datetime_received", None)
    return {
        "box": "ews",
        "item_id": item.id,
        "message_id": getattr(item, "message_id", "") or "",
        "from": _mb(getattr(item, "author", None) or getattr(item, "sender", None)),
        "date": datetime.fromtimestamp(rec.timestamp()).astimezone().isoformat(timespec="minutes") if rec else "",
        "subject": item.subject or "",
        "unread": not bool(getattr(item, "is_read", False)),
    }


def _ews_files(item):
    from exchangelib import FileAttachment
    return [a for a in (getattr(item, "attachments", None) or [])
            if isinstance(a, FileAttachment)]


def _ews_summary(item):
    text = _ews_text(item)
    rec = _ews_meta(item)
    rec["snippet"] = text[:SNIPPET]
    rec.setdefault("to", ", ".join(_mb(m) for m in (getattr(item, "to_recipients", None) or [])))
    rec["truncated"] = len(text) > SNIPPET
    rec["attachments"] = len(_ews_files(item))
    return rec


def _ews_folder(acc):
    return acc.sent if FOLDER == "sent" else acc.inbox


def ews_list(n=10):
    acc = _ews_account()
    return [_ews_summary(it) for it in _ews_folder(acc).all().order_by("-datetime_received")[:n]]


def ews_search(query, n=10):
    """Search the EWS inbox: an Exchange query string (words, from:, subject:);
    if the server doesn't understand it — by subject."""
    from exchangelib import Q
    acc = _ews_account()
    try:
        items = list(_ews_folder(acc).filter(query).order_by("-datetime_received")[:n])
    except Exception:
        items = list(_ews_folder(acc).filter(Q(subject__icontains=query))
                     .order_by("-datetime_received")[:n])
    return [_ews_summary(it) for it in items]


def _ews_item(acc, item_id):
    try:
        return _ews_folder(acc).get(id=item_id)
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"EWS email not found: {type(e).__name__}")


def ews_get(item_id):
    acc = _ews_account()
    item = _ews_item(acc, item_id)
    rec = _ews_meta(item)
    rec["to"] = ", ".join(_mb(m) for m in (getattr(item, "to_recipients", None) or []))
    rec["cc"] = ", ".join(_mb(m) for m in (getattr(item, "cc_recipients", None) or []))
    rec.update(_full(_ews_text(item)))
    rec["attachments"] = [
        {"index": i, "filename": a.name or "attachment",
         "type": a.content_type or "", "size": a.size or 0}
        for i, a in enumerate(_ews_files(item))]
    return rec


def ews_attachment(item_id, index):
    acc = _ews_account()
    files = _ews_files(_ews_item(acc, item_id))
    if not 0 <= index < len(files):
        raise SystemExit(f"the email has {len(files)} attachments, no index {index}")
    a = files[index]
    return _save_attachment(a.name or "attachment", a.content or b"")


def ews_send(spec):
    from exchangelib import Mailbox, Message
    acc = _ews_account()
    to = [Mailbox(email_address=a.strip()) for a in spec["to"].split(",") if a.strip()]
    cc = [Mailbox(email_address=a.strip()) for a in spec.get("cc", "").split(",") if a.strip()]
    m = Message(account=acc, subject=spec["subject"], body=spec["body"],
                to_recipients=to, cc_recipients=cc or None)
    att = spec.get("attach")
    if att:
        att = attach_path(att)
        from exchangelib import FileAttachment
        with open(att, "rb") as f:
            m.attach(FileAttachment(name=os.path.basename(att), content=f.read()))
    m.send()
    return f"{EWS_ADDRESS} -> {spec['to']}"
