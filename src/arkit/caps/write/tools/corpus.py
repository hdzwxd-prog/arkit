"""Look things up in the real papers.

  corpus.py find "<topic words>" [--journal J] [--since 2013] [-n 12]      rank papers by topic words
  corpus.py show <paper_id>            section headings, figure/table captions (with page), abstract, page-image folder
  corpus.py read <paper_id> [--pages 2-4]                                     full text of some pages
  corpus.py count "<regex>" [--journal J] [-n 6]   how many papers write it this way, with example sentences

Page images: the folder `show` prints, files pNN.png - open them; layout and figures cannot be judged from text.
"""
import argparse, json, math, re, sys, unicodedata
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import toolcfg  # noqa: E402

SEC = re.compile(r"^\s*(?:(?:[IVX]+|\d{1,2})\.\s+[A-Z]|[A-K]\.\s+[A-Z]|\d\.\d\.?\s+[A-Z]|(?:Introduction|Conclusions?|Nomenclature|Appendix|References)\b)")
NONE = ("no corpus of real papers is installed in this project (domain/corpus/index.json is missing). "
        "Work from guides/profile.md and from what you know of the journal, and say in your reply that no real paper could be opened.")


class Corpus:
    """index.json: a list (or {"papers": [...]}) of {paper_id, journal, year, title, txt, png}; txt and png are paths
    relative to the corpus directory (default txt/<paper_id>.txt and pages/<paper_id>/)."""

    def __init__(self, root, skip=()):
        self.root, self.skip = Path(root), set(skip)

    def index(self):
        d = json.loads((self.root / "index.json").read_text(encoding="utf-8-sig"))
        d = d.get("papers", []) if isinstance(d, dict) else d
        out = []
        for x in d:
            x = dict(x)
            x["paper_id"] = str(x.get("paper_id") or x.get("id") or "")
            x.setdefault("journal", ""); x.setdefault("title", "")
            try:
                x["year"] = int(x.get("year") or 0)
            except (TypeError, ValueError):
                x["year"] = 0
            if x["paper_id"] and x["paper_id"] not in self.skip:
                out.append(x)
        return out

    def get(self, pid):
        for x in self.index():
            if x["paper_id"] == pid:
                return x
        raise KeyError(pid)

    def txt(self, x):
        return self.root / (x.get("txt") or f"txt/{x['paper_id']}.txt")

    def png(self, x):
        return self.root / (x.get("png") or f"pages/{x['paper_id']}")

    def text(self, x):
        try:
            t = self.txt(x).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return unicodedata.normalize("NFKC", t).replace("\u00ad", "").replace("\u2010", "-")

    def sel(self, journal=None, since=0):
        return [x for x in self.index() if (not journal or x["journal"] == journal) and x["year"] >= since]

    def find(self, query, journal=None, since=0, n=12):
        terms = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", query)]
        X = self.sel(journal, since)
        T = {x["paper_id"]: self.text(x).lower() for x in X}
        df = {w: sum(w in t for t in T.values()) for w in terms}
        out = []
        for x in X:
            t, title = T[x["paper_id"]], x["title"].lower()
            s = sum(math.log((len(X) + 1) / (df[w] + 1)) * (min(t.count(w), 40) ** .5 + (4 if w in title else 0)) for w in terms)
            out.append((s, x))
        return sorted(out, key=lambda z: -z[0])[:n]

    def count(self, query, journal=None, since=0, n=6):
        rx = re.compile(query, 0 if re.search(r"[A-Z]", query) else re.I)
        X, hit = self.sel(journal, since), []
        for x in X:
            t = re.sub(r"\s+", " ", re.sub(r"-\n(?=[a-z])", "", self.text(x)))
            m = list(rx.finditer(t))
            if m:
                hit.append((len(m), x, t[max(0, m[0].start() - 110):m[0].end() + 110]))
        return len(X), sorted(hit, key=lambda h: -h[1]["year"])[:n], len(hit)


def pages(t):
    parts = re.split(r"=====\s*PAGE\s*(\d+)[^\n]*\n", t)
    if len(parts) < 3:
        return [(i + 1, p) for i, p in enumerate(t.split("\f"))]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def from_config(here=HERE):
    """The corpus this tool directory points to, or None when there is none."""
    c = toolcfg.load(here)
    root = c.get("corpus")
    if not root or not (Path(root) / "index.json").is_file():
        return None
    ex = Path(here) / "exclude.txt"
    return Corpus(root, ex.read_text(encoding="utf-8").split() if ex.exists() else ())


def _show(C, a):
    x = C.get(a.paper_id)
    print(f"{x['paper_id']}  {x['journal']} {x['year']}  {x['title']}\npage images: {C.png(x)}\n")
    for n, p in pages(C.text(x)):
        p = re.sub(r"(?m)^((?:[IVX]+|[A-K]|\d{1,2}(?:\.\d)?)\.)\s*\n(?=[A-Z][a-z])", r"\1 ", p)     # number and title on two lines
        for l in (l.strip() for l in p.split("\n")):
            if re.match(r"(?i)^(fig\.|figure|table)\s*\d+\S*\s+\S", l) and not re.match(r"(?i)^(fig\.|figure|table)\s*\d+\S*\s+(shows?|gives?|lists?|presents?|illustrates?|and|is)\b", l):
                print(f"  p{n:>2}  {l[:150]}")
            elif SEC.match(l) and len(l) < 90 and not re.search(r"\d{4}|,.*,.*,", l):
                print(f"p{n:>2}  ## {l}")


def _read(C, a):
    x = C.get(a.paper_id)
    lo, hi = 1, 999
    if a.pages:
        q = [int(v) for v in a.pages.split("-")]
        lo, hi = q[0], q[-1]
    for n, p in pages(C.text(x)):
        if lo <= n <= hi:
            print(f"--- {a.paper_id} page {n}\n{p.strip()}\n")


def main(argv=None):
    toolcfg.utf8()
    cfg = toolcfg.load(HERE)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("find", "count"):
        p = sp.add_parser(c); p.add_argument("query"); p.add_argument("--journal"); p.add_argument("--since", type=int, default=0)
        p.add_argument("-n", type=int, default=12 if c == "find" else 6)
    p = sp.add_parser("show"); p.add_argument("paper_id")
    p = sp.add_parser("read"); p.add_argument("paper_id"); p.add_argument("--pages")
    a = ap.parse_args(argv)
    C = from_config()
    if C is None:
        print(NONE)
        return 2
    try:
        if a.cmd == "find":
            for s, x in C.find(a.query, a.journal, a.since, a.n):
                print(f"{s:6.1f}  {x['paper_id']:<18} {x['journal']} {x['year']}  {x['title']}")
        elif a.cmd == "count":
            total, hit, n = C.count(a.query, a.journal or None, a.since, a.n)
            print(f"{n} of {total} papers ({100 * n / max(1, total):.0f}%)")
            for k, x, s in hit:
                print(f"  {x['paper_id']} (x{k}): ...{s}...")
        elif a.cmd == "show":
            _show(C, a)
        else:
            _read(C, a)
    except KeyError as e:
        print(f"no such paper: {e.args[0]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
