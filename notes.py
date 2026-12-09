#!/usr/bin/env python3
"""Поиск по конспектам лекций владельца (папка notes_dir из config.json).

  python3 notes.py list [ПРЕДМЕТ]          какие конспекты есть (новые сверху)
  python3 notes.py search СЛОВА [--subject Math] [--n 15]
                                           строки, где есть ВСЕ слова (без учёта регистра и умлаутов)

Конспект целиком — инструментом Read: <notes_dir>/<file>.
Транскрипты (папки Transkripte) ищутся тоже, но в выдаче идут после конспектов.
Копию обновляет ПК раз в час, если он включён.
"""
import profile_cfg as profile  # личные настройки: config.json
import argparse
import json
import os
import unicodedata

ROOT = profile.NOTES_DIR


def norm(s):
    s = s.lower().replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))  # ö→o, ä→a, ü→u


def all_files(subject=None):
    out = []
    for dp, _, fs in os.walk(ROOT):
        for f in fs:
            if f.endswith(".md"):
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, ROOT)
                if subject and norm(subject) not in norm(rel):
                    continue
                out.append((rel, p))
    # конспекты раньше транскриптов, внутри — новые сверху
    return sorted(out, key=lambda x: ("Transkript" in x[0], -os.path.getmtime(x[1])))


def cmd_list(a):
    return {"root": ROOT, "files": [{"file": r, "kb": round(os.path.getsize(p) / 1024, 1),
                                     "transcript": "Transkript" in r}
                                    for r, p in all_files(a.subject)]}


def cmd_search(a):
    words = [norm(w) for w in a.words if w.strip()]
    hits = []
    for rel, p in all_files(a.subject):
        try:
            lines = open(p, encoding="utf-8").read().splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            nl = norm(line)
            if all(w in nl for w in words):
                ctx = " ⏎ ".join(x.strip() for x in lines[max(0, i - 1):i + 2] if x.strip())
                hits.append({"file": rel, "line": i + 1, "snippet": ctx[:400]})
                if len(hits) >= a.n:
                    return {"query": " ".join(a.words), "hits": hits, "more": True}
    return {"query": " ".join(a.words), "hits": hits}


def main():
    p = argparse.ArgumentParser(description="поиск по конспектам лекций")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("list")
    s.add_argument("subject", nargs="?")
    s = sp.add_parser("search")
    s.add_argument("words", nargs="+")
    s.add_argument("--subject")
    s.add_argument("--n", type=int, default=15)
    a = p.parse_args()
    if not os.path.isdir(ROOT):
        print(json.dumps({"error": "конспектов на ноуте нет — ПК ещё не синхронизировал"}, ensure_ascii=False))
        return
    if a.cmd == "search":
        a.n = max(1, min(a.n, 60))
    print(json.dumps((cmd_list if a.cmd == "list" else cmd_search)(a), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
