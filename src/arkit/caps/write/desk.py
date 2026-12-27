"""Desks: separate directories for the people who must not see how the paper was made.

A reviewer gets the manuscript, the real papers' tools and what scripts found; a reader gets the typeset manuscript and
a few printed papers. Neither gets the plan, the raw material, the results or the writer's notes.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from arkit import caps, util

from . import paperdir
from . import tools as T

HERE = Path(__file__).resolve().parent
NEAR = 400          # two quotations this close in the text (letters and digits only) are the same passage
PREV = ("Earlier issues are in `previous/`. Look each one up in the manuscript as it is now and say whether it is really gone; "
        "do not take the authors' word for it. Then read the whole paper afresh, including parts nobody complained about.\n\n")


def _references(R: Path) -> list[str]:
    d = util.jload(R / "plan" / "references.json", []) or []
    return [str(x["paper_id"]) for x in d if isinstance(x, dict) and x.get("paper_id")] if isinstance(d, list) else []


def _views(R: Path, dest: Path) -> None:
    """The typeset manuscript as the desk shows it: PDF (if any), page images (if any), text."""
    dest.mkdir(parents=True, exist_ok=True)
    b = R / "build"
    if (b / "two_col.pdf").is_file():
        shutil.copy2(b / "two_col.pdf", dest / "two_col.pdf")
    if (b / "pages").is_dir():
        shutil.copytree(b / "pages", dest / "pages")
    shutil.copy2(b / "text.txt", dest / "text.txt")


def _gap(R: Path, info: dict) -> str:
    if not info["corpus"]:
        return "style gap not measured: no corpus of real papers is installed in this project.\n"
    try:
        G = T.load("gap")
        corp = T.load("corpus").Corpus(info["corpus"])
        notes = []
        g, F, n = G.gap(R / "build" / "text.txt", info["journal"], corp, R / "tools" / "gap_cache", notes.append)
    except SystemExit as e:                         # numpy is not installed
        return f"style gap not measured: {e}\n"
    except Exception as e:                          # a measuring aid must never stop the round
        return f"style gap not measured ({type(e).__name__}: {e})\n"
    if n < G.MIN_PAPERS:
        return f"style gap not measured: the corpus has {n} real papers of {info['journal']}, a band needs {G.MIN_PAPERS}\n"
    return ("".join(f"note: {x}\n" for x in notes) + f"{len(g)} of {len(G.NAME)} features outside the 10-90% band of real {info['journal']} papers\n"
            + "".join(f"  {x['what']:<66} ours {x['ours']:<7} typical {x['typical']:<6} band {x['band'][0]}-{x['band'][1]}\n" for x in g))


def _lint(R: Path) -> str:
    """lint.py reads the paper directory it sits in, so the copy in R/tools is the one to load."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"_arkit_lint_{abs(hash(str(R)))}", R / "tools" / "lint.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.report(m.scan()) + "\n"


def review_desk(R: Path, k: int, info: dict, S: dict) -> Path:
    """Lay out the reviewer's desk of content round k from the built paper; the task is in TASK.md."""
    R = Path(R)
    D = R.parent / "_desk" / f"{R.name}-r{k}"
    shutil.rmtree(D, ignore_errors=True)
    (D / "checks").mkdir(parents=True)
    shutil.copytree(R / "paper", D / "paper", ignore=shutil.ignore_patterns("*.md", "*provenance*", "derived_facts*", "preview", "src", "*.json", "__pycache__"))
    for t in (D / "paper").rglob("*.tex"):              # the writer's comments are not the reviewer's business
        s = "\n".join(l for l in (util.read_text(t) or "").split("\n") if not l.lstrip().startswith("%"))
        util.write_text(t, s)
    _views(R, D / "pdf")
    paperdir.copy_tools(D / "tools", info, names=("toolcfg.py", "corpus.py", "evidence.py", "gap.py", "textfeats.py"))
    util.write_text(D / "checks" / "style_gap.txt", _gap(R, info))
    util.write_text(D / "checks" / "wording.txt", _lint(R))
    if (R / "build" / "BUILD_SKIPPED").is_file():
        util.write_text(D / "checks" / "typesetting.txt", "The manuscript could not be typeset here: " + (util.read_text(R / "build" / "BUILD_SKIPPED") or "")
                        + "pdf/text.txt was made from the source and there are no page images. Judge layout and figures from the source, and say so.\n")
    shutil.copy2(R / "guides" / "profile.md", D / "profile.md")
    prev = [(i, R / "reviews" / f"r{i}" / "issues.json") for i in range(1, k)]
    prev = [(i, f) for i, f in prev if f.is_file()]
    if prev:
        (D / "previous").mkdir()
        for i, f in prev:
            shutil.copy2(f, D / "previous" / f"issues_r{i}.json")
    used = _references(R)
    us = ("The authors worked from " + ", ".join(used) + "; at least one of yours must be a different paper.") if used else ""
    caps.write_instructions(D, caps.render(util.read_text(HERE / "prompts" / "reviewer.md"), {**S, "USED": us}))
    util.write_text(D / "TASK.md", caps.render(util.read_text(HERE / "prompts" / "round.md"), {**S, "K": k, "PREV": PREV if prev else ""}))
    (R / "reviews" / f"r{k}").mkdir(parents=True, exist_ok=True)
    return D


def file_issues(R: Path, k: int, info: dict) -> list[str]:
    """Check the reviewer's issues.json with the evidence tool; when it passes, file it in the paper's reviews/."""
    D = Path(R).parent / "_desk" / f"{Path(R).name}-r{k}"
    C = T.load("corpus")
    bad, _ = T.load("evidence").check(D, C.Corpus(info["corpus"]) if info["corpus"] else None)
    if not bad:
        shutil.copy2(D / "issues.json", Path(R) / "reviews" / f"r{k}" / "issues.json")
    return bad


def candidates(R: Path, j: int, info: dict) -> list[str]:
    """Printed papers nearest in subject, by the words of our title and abstract; none the authors modelled the paper on
    or that an earlier round used."""
    if not info["corpus"]:
        return []
    corp = T.load("corpus").Corpus(info["corpus"])
    t = util.read_text(R / "build" / "text.txt", "") or ""
    q = " ".join(re.findall(r"[A-Za-z][A-Za-z\-]{3,}", t[:2500])[:70])
    def near(journal=None):
        return [x["paper_id"] for s, x in corp.find(q, journal, info["since"], 40) if not re.search(r"(?i)\b(survey|review|overview)\b", x["title"])]
    own, any_ = near(info["journal"]), near()
    ids = []                                   # five of the journal, then three of any journal, and so on: its voice, and the nearest subject
    while own or any_:
        ids += own[:5] + [x for x in any_[:3] if x not in own[:5]]
        own, any_ = own[5:], [x for x in any_[3:] if x not in ids]
    ids = list(dict.fromkeys(ids))
    taken = set(_references(R))
    for f in (R / "reviews").glob("p*/reader[0-9]*.json"):
        if f.parent.name != f"p{j}":
            taken |= set((util.jload(f, {}) or {}).get("papers", []))
    return [x for x in ids if x not in taken]


def reader_desk(R: Path, j: int, i: int, of: int, info: dict, S: dict) -> dict:
    """Lay out the desk of reader i in reading round j. Each reader has a pool of printed papers of its own."""
    R = Path(R)
    D = R.parent / "_desk" / f"{R.name}-p{j}-{i}"
    P = R / "reviews" / f"p{j}"
    c = candidates(R, j, info)[:8 * of]
    mine = c[i - 1::of]
    shutil.rmtree(D, ignore_errors=True)
    for f in (P / f"reader{i}.json", P / "readers.json"):          # nothing of an earlier, broken try of this round may be merged
        f.unlink(missing_ok=True)
    _views(R, D / "ours")
    (D / "ours" / "two_col.pdf").unlink(missing_ok=True)
    check = f"{S['PY']} tools/evidence.py reader"
    if len(mine) >= 3:
        paperdir.copy_tools(D / "tools", info, names=("toolcfg.py", "corpus.py", "evidence.py"), exclude=[x for x in c if x not in mine])
        util.jsave(D / "tools" / "pool.json", mine)
        task = caps.render(util.read_text(HERE / "prompts" / "reader.md"), {**S, "IDS": ", ".join(mine), "CHECK": check})
    else:                                       # no corpus, or too few papers left: the reader has the profile only
        mine = []
        paperdir.copy_tools(D / "tools", {**info, "corpus": None}, names=("toolcfg.py", "corpus.py", "evidence.py"))
        shutil.copy2(R / "guides" / "profile.md", D / "profile.md")
        task = caps.render(util.read_text(HERE / "prompts" / "reader_nocorpus.md"), {**S, "CHECK": check})
    util.write_text(D / "TASK.md", task)
    P.mkdir(parents=True, exist_ok=True)
    return {"desk": str(D), "pool": mine}


def file_reader(R: Path, j: int, i: int) -> list[str]:
    """Check reader i's found.json against the manuscript; when it passes, file it as reviews/p<j>/reader<i>.json."""
    R = Path(R)
    D = R.parent / "_desk" / f"{R.name}-p{j}-{i}"
    import importlib.util                        # the desk's own copy: it reads the pool next to itself
    spec = importlib.util.spec_from_file_location(f"_arkit_ev_{abs(hash(str(D)))}", D / "tools" / "evidence.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    bad, rec = m.check_reader(D)
    if not bad:
        util.jsave(R / "reviews" / f"p{j}" / f"reader{i}.json", {"reader": i, **rec})
    return bad


def merge(R: Path, j: int) -> dict:
    """reviews/p<j>/readers.json: passages named by several readers first. Returns {"points", "shared", "readers"}."""
    R = Path(R)
    P = R / "reviews" / f"p{j}"
    E = T.load("evidence")
    text = E.norm(util.read_text(R / "build" / "text.txt", "") or "")
    files, pts = sorted(P.glob("reader[0-9]*.json")), []
    for f in files:
        d = util.jload(f, {}) or {}
        for x in d.get("found", []):
            parts = [E.norm(s)[:60] for s in re.split(r"\.\.\.|…|\$[^$]*\$|\\[a-zA-Z]+(?:\{[^}]*\})?", x["ours"])]       # the parts evidence.found looks for
            at = [text.find(q) for q in parts if len(q) >= 12]
            pts.append({**x, "reader": d.get("reader"), "at": min([n for n in at if n >= 0], default=-1)})
    pts.sort(key=lambda x: (x["at"] < 0, x["at"]))
    groups: list[list[dict]] = []
    for x in pts:
        g = groups[-1] if groups else None
        if g and x["at"] >= 0 and g[0]["at"] >= 0 and x["at"] - g[0]["at"] < NEAR:
            g.append(x)
        else:
            groups.append([x])
    out = [{"readers": sorted({x["reader"] for x in g}), "page": g[0]["page"],
            "points": [{k: x[k] for k in ("ours", "real", "why")} for x in g]} for g in groups]
    one = len(files) == 1                       # a single reader: every point counts
    out.sort(key=lambda g: (-len(g["readers"]), int(g["page"])))
    shared = sum(one or len(g["readers"]) > 1 for g in out)
    good = [(util.jload(f, {}) or {}).get("good", "") for f in files]
    util.jsave(P / "readers.json", {"readers": len(files), "passages": len(out), "shared": shared, "keep": good, "found": out})
    return {"points": len(out), "shared": int(shared), "readers": len(files)}
