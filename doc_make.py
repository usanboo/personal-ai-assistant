#!/usr/bin/env python3
"""Make a document (PDF and/or Word) from Markdown text — for the owner.

  .venv-web/bin/python doc_make.py SOURCE.md [--format pdf|docx|both] [--title "Title"] [--name name]

SOURCE is Markdown that you first wrote to work/files/ (Write): headings #, lists, **bold**,
tables | a | b |, quotes. PDF is made by Chromium (A4, page numbers, any script), Word by LibreOffice.
The result goes to work/files/out/; then send it with send_file.py.
Needs: pip install markdown playwright in .venv-web (+ playwright install chromium), LibreOffice for Word.
"""
import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

import markdown

BOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BOT, "work", "files", "out")
LO_PROFILE = "-env:UserInstallation=file:///tmp/lo_profile_assistant"
CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
body { font-family: "Noto Sans", "Ubuntu Sans", "DejaVu Sans", sans-serif; font-size: 11pt; line-height: 1.45; color: #1d2a22; }
h1 { font-size: 20pt; color: #1f5d3a; border-bottom: 2px solid #2e7d4f; padding-bottom: 4px; margin: 0 0 12px; }
h2 { font-size: 14.5pt; color: #1f5d3a; margin: 18px 0 6px; }
h3 { font-size: 12pt; color: #2e7d4f; margin: 14px 0 4px; }
p { margin: 6px 0; } ul, ol { margin: 4px 0 8px 20px; } li { margin: 2px 0; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 10pt; }
th { background: #e6f2ea; color: #1f5d3a; text-align: left; }
th, td { border: 1px solid #b9d6c3; padding: 5px 7px; vertical-align: top; }
tr:nth-child(even) td { background: #f6fbf8; }
blockquote { border-left: 3px solid #2e7d4f; margin: 8px 0; padding: 2px 10px; color: #3c5245; background: #f3f9f5; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 9.5pt; background: #f1f4f2; padding: 1px 3px; }
pre code { display: block; padding: 8px; white-space: pre-wrap; }
hr { border: none; border-top: 1px solid #b9d6c3; margin: 14px 0; }
"""


def build_html(md_text, title):
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists", "nl2br"])
    if title and not md_text.lstrip().startswith("# "):
        body = f"<h1>{html.escape(title)}</h1>\n" + body
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title or '')}</title>"
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def to_pdf(doc_html, out):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, channel="chromium")
        pg = b.new_page()
        pg.set_content(doc_html, wait_until="load")
        pg.pdf(path=out, format="A4", print_background=True, display_header_footer=True,
               header_template="<span></span>",
               footer_template="<div style='font-size:8px;color:#6b8a76;width:100%;text-align:center'>"
                               "<span class='pageNumber'></span> / <span class='totalPages'></span></div>",
               margin={"top": "16mm", "bottom": "18mm", "left": "16mm", "right": "16mm"})
        b.close()


def to_docx(doc_html, out):
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, os.path.splitext(os.path.basename(out))[0] + ".html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(doc_html)
        subprocess.run(["soffice", LO_PROFILE, "--headless", "--norestore", "--convert-to",
                        "docx:MS Word 2007 XML", "--outdir", tmp, src], capture_output=True, timeout=180)
        made = src[:-5] + ".docx"
        if not os.path.exists(made):
            raise RuntimeError("LibreOffice did not make the .docx")
        shutil.move(made, out)  # /tmp may be on another device — move, not rename


def main():
    ap = argparse.ArgumentParser(description="PDF/Word from Markdown")
    ap.add_argument("source")
    ap.add_argument("--format", choices=["pdf", "docx", "both"], default="pdf")
    ap.add_argument("--title", default="")
    ap.add_argument("--name", default="")
    a = ap.parse_args()
    src = os.path.realpath(a.source)
    if not src.startswith(os.path.realpath(os.path.join(BOT, "work")) + os.sep):
        sys.exit(json.dumps({"error": "the source must be in work/ (write it to work/files/)"}))
    md_text = open(src, encoding="utf-8").read()
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    name = "".join(c if c.isalnum() or c in " ._-" else "_" for c in (a.name or a.title or
                   os.path.splitext(os.path.basename(src))[0])).strip()[:80] or "document"
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    doc_html = build_html(md_text, a.title)
    made = []
    if a.format in ("pdf", "both"):
        p = os.path.join(OUT, f"{name}_{stamp}.pdf")
        to_pdf(doc_html, p)
        made.append(p)
    if a.format in ("docx", "both"):
        p = os.path.join(OUT, f"{name}_{stamp}.docx")
        to_docx(doc_html, p)
        made.append(p)
    for p in made:
        os.chmod(p, 0o600)
    print(json.dumps({"made": made, "next": f"python3 {BOT}/send_file.py " + " ".join(f"'{p}'" for p in made)
                      + " --caption '...'"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
