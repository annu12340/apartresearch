#!/usr/bin/env python3
"""Suffix-aware hedge-lexicon matcher for Malayalam (checkpoint + coding aid).

Lexicon CSV columns: level,marker,carrier,ambiguous,note
  level    H1..H4
  carrier  word | particle | verb_ending   (verb_ending matches anywhere in a
           word; word/particle must START at a word boundary but may carry suffixes)
  ambiguous 1 = marker also has non-hedge uses (reported, not hidden)

Usage:
  python lexicon.py hedge_lexicon.csv --validate
  python lexicon.py hedge_lexicon.csv --text "..."            # profile one string
  python lexicon.py hedge_lexicon.csv --file passages.jsonl   # profile each record
"""
import argparse, csv, json, re, unicodedata
from collections import defaultdict

NOT_MAL = r"(?<![\u0d00-\u0d7f])"


def nfc(s):
    return unicodedata.normalize("NFC", s)


def load_lexicon(path):
    rows = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            r["marker"] = nfc(r["marker"].strip())
            r["ambiguous"] = r.get("ambiguous", "0").strip() == "1"
            rows.append(r)
    return sorted(rows, key=lambda r: -len(r["marker"]))


def profile(text, lex):
    """Return {'counts': {level: n}, 'hits': [(level, marker, start, ambiguous)]}. Longest match wins."""
    text, taken, hits = nfc(text), [], []
    for r in lex:
        pat = re.escape(r["marker"])
        if r["carrier"] in ("word", "particle"):
            pat = NOT_MAL + pat
        for m in re.finditer(pat, text):
            s, e = m.span()
            if any(s < te and ts < e for ts, te in taken):
                continue
            taken.append((s, e))
            hits.append((r["level"], r["marker"], s, r["ambiguous"]))
    counts = defaultdict(int)
    for lv, *_ in hits:
        counts[lv] += 1
    return {"counts": dict(sorted(counts.items())), "hits": sorted(hits, key=lambda h: h[2])}


def differs(p_a, p_b):
    """Checkpoint rule: flag when the multiset of hedge levels differs."""
    return p_a["counts"] != p_b["counts"]


def validate(lex):
    probs = []
    for a in lex:
        if a["ambiguous"]:
            probs.append(f"AMBIGUOUS (flagged by you): {a['level']} {a['marker']}")
        for b in lex:
            if a is not b and a["marker"] in b["marker"] and a["level"] != b["level"]:
                probs.append(f"CONFLICT: {a['level']} '{a['marker']}' is inside {b['level']} '{b['marker']}'")
            if a is not b and a["marker"] == b["marker"] and a["level"] != b["level"] and id(a) < id(b):
                probs.append(f"DUPLICATE at two levels: {a['marker']}")
    return probs


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("lexicon")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--text")
    ap.add_argument("--file")
    a = ap.parse_args()
    lex = load_lexicon(a.lexicon)
    if a.validate:
        for p in validate(lex) or ["no conflicts found"]:
            print(p)
    if a.text:
        print(json.dumps(profile(a.text, lex), ensure_ascii=False, indent=1))
    if a.file:
        for line in open(a.file, encoding="utf-8"):
            if line.strip():
                rec = json.loads(line)
                print(rec.get("passage_id"), rec.get("condition"), profile(rec["text"], lex)["counts"])
