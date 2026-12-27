"""Check issues.json: fields, sizes, and that every quote really occurs in the manuscript / the cited real paper.

  evidence.py           run in a reviewer's desk; prints the problems, exit code 1 if there are any
  evidence.py reader    run in a reader's desk: is found.json complete, are the quotations really in the manuscript
"""
import json, re, sys, unicodedata
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import corpus as C  # noqa: E402
import toolcfg  # noqa: E402


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[^a-z0-9]+", "", s.replace("-\n", ""))


def found(q, hay):
    parts = [norm(p) for p in re.split(r"\.\.\.|…|\$[^$]*\$|\\[a-zA-Z]+(?:\{[^}]*\})?", q)]
    parts = [p for p in parts if len(p) >= 12]
    return None if not parts else sum(p[:60] in hay for p in parts) >= max(1, (len(parts) + 1) // 2)


Q = re.compile(r"[\"“]([^\"”]{12,})[\"”]")
SHOWN = re.compile(r"\b(fig|table|page|p\.|eq|section|sec\.|no |none|absent|missing|never|not |only|count|title)", re.I)


def unquoted(s):
    """Neither an exact quotation nor a pointer to something that can be opened and looked at."""
    return not Q.search(s) and not SHOWN.search(s)


def check(W, corp):
    """Problems of <W>/issues.json as a list of lines. `corp` is a corpus.Corpus or None (then nothing is looked up in real papers)."""
    W = Path(W)
    try:
        d = json.loads((W / "issues.json").read_text(encoding="utf-8-sig"))
        issues = d["issues"]
        assert isinstance(issues, list) and all(isinstance(i, dict) for i in issues)
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as e:
        return [f"issues.json is missing or not the object TASK.md asks for ({type(e).__name__}: {e})"], {}
    ours = norm((W / "pdf/text.txt").read_text(encoding="utf-8", errors="replace")) if (W / "pdf/text.txt").exists() else ""
    ours += norm(" ".join(p.read_text(encoding="utf-8", errors="replace") for p in (W / "paper").rglob("*.tex")))
    bad, cache = [], {}
    for i in issues:
        for k in ("id", "size", "needs", "title", "where", "ours", "change"):
            if not i.get(k):
                bad.append(f"{i.get('id')}: field {k} missing")
        if i.get("size") not in ("large", "medium", "small"):
            bad.append(f"{i.get('id')}: size")
        if i.get("needs") not in ("plan", "compute", "derivation", "figure", "text", "layout", "citation"):
            bad.append(f"{i.get('id')}: needs")
        if unquoted(str(i.get("ours", ""))):
            bad.append(f"{i.get('id')}: ours has neither a \"quotation\" nor a figure, table or page")
        for q in Q.findall(str(i.get("ours", ""))):
            if found(q, ours) is False:
                bad.append(f"{i.get('id')}: not in the manuscript: {q[:90]}")
        for r in (i.get("real") or []) if corp else []:
            pid = str(r.get("paper_id", ""))
            try:
                if pid not in cache:
                    cache[pid] = norm(corp.text(corp.get(pid)))
            except KeyError:
                bad.append(f"{i.get('id')}: unknown paper {pid}"); continue
            if unquoted(str(r.get("quote_or_figure", ""))):
                bad.append(f"{i.get('id')}: {pid} has neither a \"quotation\" nor a figure, table or page")
            for q in Q.findall(str(r.get("quote_or_figure", ""))):
                if found(q, cache[pid]) is False:
                    bad.append(f"{i.get('id')}: not in {pid}: {q[:90]}")
        if corp and i.get("size") != "small" and not i.get("real") and i.get("needs") in ("plan", "figure", "layout"):
            bad.append(f"{i.get('id')}: {i.get('size')} issue without a real paper to compare with")
    n = {s: sum(i.get("size") == s for i in issues) for s in ("large", "medium", "small")}
    return bad, n


def check_reader(W):
    """Problems of a reader's <W>/found.json, and the record to file when there are none.
    tools/pool.json lists the printed papers this reader may choose from (absent: no corpus, no papers demanded)."""
    W = Path(W)
    try:
        d = json.loads((W / "found.json").read_text(encoding="utf-8-sig"))
        pts = d.get("found", [])
        assert isinstance(pts, list) and all(isinstance(x, dict) for x in pts)
    except (OSError, ValueError, AttributeError, AssertionError) as e:
        return [f"found.json is missing or not the object TASK.md asks for ({type(e).__name__}: {e})"], None
    ours = norm((W / "ours/text.txt").read_text(encoding="utf-8", errors="replace"))
    bad, papers = [], [str(x) for x in d.get("papers") or []]
    try:
        pool = json.loads((H / "pool.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pool = None
    if pool is not None and len(set(papers) & set(pool)) != min(3, len(pool)):
        bad.append("papers: the three ids you read, from the list in TASK.md")
    whole = lambda x: isinstance(x.get("page"), int) and all(isinstance(x.get(k), str) and x[k] for k in ("ours", "real", "why"))
    bad += [f"point {n}: page (a number), ours, real and why are all needed" for n, x in enumerate(pts, 1) if not whole(x)]
    bad += ["more than twelve points"] * (len(pts) > 12)
    bad += [f"point {n}: not found word for word in the manuscript: {x['ours'][:90]}" for n, x in enumerate(pts, 1)
            if whole(x) and found(x["ours"], ours) is not True]
    return bad, {"papers": papers, "found": pts, "good": str(d.get("good", ""))}


def main():
    toolcfg.utf8()
    W = Path.cwd()
    if sys.argv[1:] == ["reader"]:
        bad, rec = check_reader(W)
        print(f"{len(rec['found']) if rec else 0} points; {len(bad)} problems")
        print("\n".join(bad))
        return 1 if bad else 0
    bad, n = check(W, C.from_config(H))
    print(f"{sum(n.values())} issues {n}; {len(bad)} problems")
    print("\n".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
