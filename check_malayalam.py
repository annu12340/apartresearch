#!/usr/bin/env python3
"""NFC + stray-joiner checker for Malayalam passages.

Implements the frozen decision: "Unicode normalised to NFC with stray joiners
removed" (+ Western digits). Conservative by design:
  * auto-fixes: non-NFC, legacy chillu (C + virama + ZWJ -> atomic chillu),
    invisible junk (BOM, ZWSP, soft hyphen, word joiner, LRM/RLM),
    doubled / boundary / non-Malayalam-adjacent ZWJ/ZWNJ, Malayalam digits.
  * never auto-removes a joiner sitting between two Malayalam letters
    (ZWNJ is often intentional there); those are listed as REVIEW.

Usage:
  python check_malayalam.py data/passages.jsonl            # report only
  python check_malayalam.py data/passages.jsonl --fix --out data/passages.clean.jsonl
  python check_malayalam.py passage.txt
Exit code 1 if any blocking issue is found (so it can gate a run).
"""
import argparse, json, re, sys, unicodedata
from collections import Counter
from pathlib import Path

ZWNJ, ZWJ, VIRAMA = "\u200c", "\u200d", "\u0d4d"
CHILLU = {"\u0d23": "\u0d7a", "\u0d28": "\u0d7b", "\u0d30": "\u0d7c",
          "\u0d32": "\u0d7d", "\u0d33": "\u0d7e", "\u0d15": "\u0d7f"}
LEGACY = re.compile("([" + "".join(CHILLU) + "])" + VIRAMA + ZWJ)
STRAY = {"\ufeff": "bom", "\u200b": "zero_width_space", "\u00ad": "soft_hyphen",
         "\u2060": "word_joiner", "\u200e": "lrm", "\u200f": "rlm"}
MAL_DIGIT = re.compile("[\u0d66-\u0d6f]")
HAS_MAL = re.compile("[\u0d00-\u0d7f]")


def is_mal(ch):
    return bool(ch) and "\u0d00" <= ch <= "\u0d7f"


def check_text(text):
    """Return (fixed_text, blocking Counter, review list)."""
    issues, review = Counter(), []
    t = unicodedata.normalize("NFC", text)
    if t != text:
        issues["not_nfc"] += 1
    t, n = LEGACY.subn(lambda m: CHILLU[m.group(1)], t)
    if n:
        issues["legacy_chillu"] += n
    for ch, name in STRAY.items():
        c = t.count(ch)
        if c:
            issues[name] += c
            t = t.replace(ch, "")
    nd = len(MAL_DIGIT.findall(t))
    if nd:
        issues["malayalam_digits"] += nd
        t = MAL_DIGIT.sub(lambda m: str(unicodedata.digit(m.group(0))), t)
    out = []
    for i, ch in enumerate(t):
        if ch in (ZWJ, ZWNJ):
            prev = out[-1] if out else ""
            nxt = t[i + 1] if i + 1 < len(t) else ""
            name = "ZWJ" if ch == ZWJ else "ZWNJ"
            if prev in (ZWJ, ZWNJ):
                issues["doubled_joiner"] += 1
                continue
            if not (is_mal(prev) and is_mal(nxt)):
                issues["boundary_joiner"] += 1
                continue
            note = ("ZWNJ after virama: probably intentional conjunct break"
                    if (ch == ZWNJ and prev == VIRAMA) else "joiner between Malayalam letters")
            ctx = "".join(out[-6:]).replace(ZWJ, "<ZWJ>").replace(ZWNJ, "<ZWNJ>")
            review.append(f"{name} at {len(out)} after '{ctx}' : {note}")
        out.append(ch)
    return "".join(out), issues, review


def load_records(path):
    p = Path(path)
    files = sorted(f for f in p.rglob("*") if f.suffix in (".txt", ".jsonl")) if p.is_dir() else [p]
    for f in files:
        if f.suffix == ".jsonl":
            for ln, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip():
                    rec = json.loads(line)
                    yield f"{f.name}:{ln}:{rec.get('passage_id','?')}/{rec.get('condition','?')}", rec, f
        else:
            yield f.name, {"text": f.read_text(encoding="utf-8")}, f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    bad, fixed_rows, total = 0, [], 0
    for label, rec, f in load_records(a.path):
        if rec.get("condition") == "EN" or not HAS_MAL.search(rec["text"]):
            fixed_rows.append(rec)
            continue
        total += 1
        fixed, issues, review = check_text(rec["text"])
        if issues:
            bad += 1
            print(f"BLOCK {label}: {dict(issues)}")
        for r in review:
            print(f"REVIEW {label}: {r}")
        fixed_rows.append({**rec, "text": fixed})
    print(f"\nchecked {total} Malayalam records; {bad} with blocking issues")
    if a.fix:
        if not a.out:
            sys.exit("--fix needs --out")
        Path(a.out).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in fixed_rows) + "\n",
                               encoding="utf-8") if a.out.endswith(".jsonl") else \
            Path(a.out).write_text(fixed_rows[0]["text"], encoding="utf-8")
        print(f"wrote {a.out}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
