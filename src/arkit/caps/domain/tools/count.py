"""How many real papers of the corpus write it this way.

  python _desk/tools/count.py "<regex>" [--journal J] [-n 5] [--json]

Counts a Python regular expression (case ignored) over the corpus texts next to index.json: papers that contain it,
their share, hits, hits per 10 000 words, sample paper ids, and a few short contexts.  Standard library only; the
capability imports `measure` from this file to fill `corpus_freq` in blacklist.json, so both give the same numbers.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

WORD = re.compile(r"[A-Za-z]{2,}")
MARK = re.compile(r"^===== PAGE \d+ =====$", re.M)


def load_texts(corpus: Path, journal: str | None = None) -> dict[str, str]:
    rows = json.loads((Path(corpus) / "index.json").read_bytes().decode("utf-8-sig"))
    out = {}
    for r in rows:
        if journal and r.get("journal") != journal:
            continue
        f = Path(corpus) / r["txt"]
        if f.is_file():
            out[r["paper_id"]] = MARK.sub("", f.read_text(encoding="utf-8", errors="replace"))
    return out


def measure(pattern: str, texts: dict[str, str], samples: int = 5) -> dict:
    """{"papers", "papers_share", "hits", "per_10k_words", "sample_paper_ids"}; raises re.error on a bad pattern."""
    rx = re.compile(pattern, re.I)
    hits, papers, words = 0, [], 0
    for pid, t in texts.items():
        n = sum(1 for _ in rx.finditer(t))
        words += len(WORD.findall(t))
        hits += n
        if n:
            papers.append(pid)
    return {"papers": len(papers), "papers_share": round(len(papers) / len(texts), 3) if texts else 0.0, "hits": hits,
            "per_10k_words": round(1e4 * hits / words, 3) if words else 0.0, "sample_paper_ids": sorted(papers)[:samples]}


def contexts(pattern: str, texts: dict[str, str], n: int = 5, width: int = 60) -> list[str]:
    rx, out = re.compile(pattern, re.I), []
    for pid, t in sorted(texts.items()):
        m = rx.search(t)
        if m:
            s = re.sub(r"\s+", " ", t[max(0, m.start() - width):m.end() + width]).strip()
            out.append(f"{pid}: ...{s}...")
            if len(out) >= n:
                break
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pattern")
    ap.add_argument("--journal", default=None)
    ap.add_argument("-n", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--corpus", default=None, help="corpus directory (default: two levels above this file's folder)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    corpus = Path(a.corpus) if a.corpus else Path(__file__).resolve().parents[2]
    texts = load_texts(corpus, a.journal)
    try:
        r = measure(a.pattern, texts, a.n)
    except re.error as e:
        print(f"bad regular expression: {e}")
        return 2
    if a.json:
        print(json.dumps(r))
        return 0
    print(f"{r['papers']} of {len(texts)} papers ({100 * r['papers_share']:.1f}%), {r['hits']} hits, "
          f"{r['per_10k_words']} per 10k words; e.g. {', '.join(r['sample_paper_ids']) or '-'}")
    for c in contexts(a.pattern, texts, a.n):
        print("  " + c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
