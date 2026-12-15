"""Claude's Markdown → Telegram HTML markup (bold, italic, code, links, headings, lists, tables).

Telegram doesn't understand plain Markdown (**bold** arrives with the asterisks), and its MarkdownV2
fails on any unescaped character. So we convert to HTML, which Telegram accepts reliably; if the
markup is still rejected, the senders send the original text without it.
"""
import html
import re

LIMIT = 3500  # headroom below 4096: the text grows a little after conversion to HTML

_FENCE = re.compile(r"```[^\n`]*\n(.*?)(?:\n)?```", re.S)
_INLINE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")
_ITAL = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_HEAD = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TSEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _inline(s, keep):
    """A line without code blocks → HTML. keep — list of pieces that are already done (code, links)."""
    def stash(piece):
        keep.append(piece)
        return f"\x00{len(keep) - 1}\x00"

    s = _INLINE.sub(lambda m: stash(f"<code>{html.escape(m.group(1), quote=False)}</code>"), s)
    s = _LINK.sub(lambda m: stash(
        f'<a href="{html.escape(m.group(2))}">{_inline(m.group(1), keep)}</a>'), s)
    s = html.escape(s, quote=False)
    s = _BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", s)
    s = _ITAL.sub(r"<i>\1</i>", s)
    s = _STRIKE.sub(r"<s>\1</s>", s)
    return s


def _table(rows):
    """A Markdown table → a monospace block with aligned columns."""
    cells = [[c.strip().replace("**", "") for c in r.strip().strip("|").split("|")]
             for r in rows if not _TSEP.match(r)]
    width = max(len(r) for r in cells)
    cells = [r + [""] * (width - len(r)) for r in cells]
    cols = [max(len(r[i]) for r in cells) for i in range(width)]
    lines = ["  ".join(c.ljust(cols[i]) for i, c in enumerate(r)).rstrip() for r in cells]
    return "<pre>" + html.escape("\n".join(lines), quote=False) + "</pre>"


def md_to_html(md):
    keep = []

    def stash(piece):
        keep.append(piece)
        return f"\x00{len(keep) - 1}\x00"

    text = _FENCE.sub(lambda m: stash(
        "<pre>" + html.escape(m.group(1), quote=False) + "</pre>"), md or "")
    out, table = [], []
    for line in text.split("\n") + [None]:
        if line is not None and line.lstrip().startswith("|") and line.count("|") >= 2:
            table.append(line)
            continue
        if table:
            out.append(stash(_table(table)) if len(table) > 1 else _inline(table[0], keep))
            table = []
        if line is None:
            break
        h = _HEAD.match(line)
        if h:
            out.append(f"<b>{_inline(h.group(1).replace('**', ''), keep)}</b>")
        elif _RULE.match(line):
            out.append("")
        else:
            b = _BULLET.match(line)
            if b:
                line = b.group(1) + "• " + line[b.end():]
            out.append(_inline(line, keep))
    res = "\n".join(out)
    for _ in range(3):  # pieces inside pieces (a link with code)
        res = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], res)
    return re.sub(r"\n{3,}", "\n\n", res).strip()


def chunks(md, limit=LIMIT):
    """Split the source Markdown by lines into pieces ≤ limit without breaking ```code``` blocks."""
    lines = []
    for line in (md or "").split("\n"):  # cut lines that are too long
        while len(line) > limit:
            lines.append(line[:limit])
            line = line[limit:]
        lines.append(line)
    parts, cur, fence = [], [], False
    for line in lines:
        if cur and sum(len(x) + 1 for x in cur) + len(line) > limit:
            parts.append("\n".join(cur + (["```"] if fence else [])))
            cur = ["```"] if fence else []
        cur.append(line)
        if line.strip().startswith("```"):
            fence = not fence
    parts.append("\n".join(cur))
    return [p for p in parts if p.strip()]


if __name__ == "__main__":
    import sys
    print(md_to_html(sys.stdin.read()))
