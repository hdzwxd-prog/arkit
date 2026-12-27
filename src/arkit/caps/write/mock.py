"""Offline stand-in for the authors, reviewers and readers: writes what a real session would write, as little as is valid.

The toy paper has two planted weaknesses, so that every phase has something to do:
  WEAK_CLAIM  an overstated sentence in the results section: the reviewer and the checker name it in the first content
              round, the planner decides one computation for it (if any is allowed), the writer replaces it;
  WEAK_STYLE  an empty sentence in the conclusion: every reader names it, the writer of the reading round removes it.
Whoever is asked looks at the text in front of it, not at a round counter, so a resumed run answers as the first did.

Tests steer single replies with the environment variable ARKIT_WRITE_MOCK, a JSON object {"<key>": {field: value}}
merged into the reply of that call, e.g. {"plan.review.1": {"ok": false}, "sub.analyst.1": {"plan_is_wrong": true}}.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from arkit.agents.mock import MARK

WEAK_CLAIM = "The proposed method lowers the cost by 12.5 percent relative to the baseline in all conceivable cases."
FIXED_CLAIM = "The proposed method lowers the cost by 12.5 percent relative to the baseline in the 20 cases of Table 1."
WEAK_STYLE = "This is a very important result that clearly demonstrates the remarkable power of the method."
MAIN = r"""\documentclass[11pt]{article}
\usepackage{amsmath}
\title{[MARK] A Toy Paper Written Offline}
\author{TODO(author): names and affiliations}
\date{}
\begin{document}
\maketitle
\begin{abstract}
\input{sections/abstract}
\end{abstract}
\input{sections/intro}
\input{sections/problem}
\input{sections/method}
\input{sections/results}
\input{sections/conclusion}
\end{document}
""".replace("MARK", MARK)      # the title says it wherever the paper is opened: nothing in it is a result
TITLE = r"\title{[MARK] A Toy Paper Written Offline}".replace("MARK", MARK)


def _j(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


def _w(p: Path, s) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


def _sub(p: Path, old: str, new: str) -> None:
    if p.is_file():
        _w(p, p.read_text(encoding="utf-8").replace(old, new))


def _plan(R: Path, changed: str = "") -> None:
    P = R / "plan"
    _w(P / "story.md", "# Story\n\nA simple rule lowers the cost of a toy problem; the paper says by how much and why.\n")
    old = (P / "outline.md").read_text(encoding="utf-8") if (P / "outline.md").is_file() else "# Outline\n\n1. Introduction\n2. Problem\n3. Method\n4. Results\n5. Conclusion\n"
    _w(P / "outline.md", (f"Changed: {changed}\n\n" if changed else "") + old)
    _w(P / "terms.md", "- cost: the scalar that is minimized, symbol $J$\n")
    _w(P / "figures.md", "- Table 1 (tables/results.tex): cost of baseline and method in the test cases\n")
    if not (P / "requests.json").is_file():
        _w(P / "requests.json", [{"id": "Q1", "what": "cost of baseline and method in 20 cases", "why": "the main comparison"}])
    _w(P / "references.json", [])
    _w(P / "never.txt", "world-first\n")


def _sections(R: Path, names) -> None:
    S = R / "paper" / "sections"
    main = R / "paper" / "main.tex"
    if not main.is_file() or "sections/results" not in main.read_text(encoding="utf-8", errors="replace"):
        _w(main, MAIN)
    tex = main.read_text(encoding="utf-8", errors="replace")
    if MARK not in tex:      # the journal template's own main.tex: the title is where a reader of the PDF sees it
        _w(main, re.sub(r"\\title\{[^{}\n]*\}", lambda m: TITLE, tex, count=1))
    body = {"abstract": "A simple rule is studied on a toy problem. It lowers the cost by 12.5 percent.\n",
            "intro": "\\section{Introduction}\nToy problems are useful because every step can be checked by hand.\n",
            "problem": "\\section{Problem}\nMinimize the cost $J(x)=x^2$ over the admissible set.\n",
            "method": "\\section{Method}\nThe rule moves $x$ toward zero by a fixed fraction in every step.\n",
            "results": "\\section{Results}\n" + WEAK_CLAIM + "\nTable 1 lists the cost of both in every case.\n",
            "conclusion": "\\section{Conclusion}\nThe rule lowers the cost of the toy problem. " + WEAK_STYLE + "\n"}
    for n in names:
        _w(S / f"{n}.tex", body[n])


def _text(*files: Path) -> str:
    return " ".join(f.read_text(encoding="utf-8", errors="replace") for f in files if f.is_file())


def _has(hay: str, s: str) -> bool:
    n = lambda t: re.sub(r"[^a-z0-9]+", "", t.lower())  # noqa: E731
    return n(s) in n(hay)


def _issue(i: str, size: str, needs: str, title: str, quote: str, change: str, **more) -> dict:
    return {"id": i, "size": size, "needs": needs, "title": title, "where": ["Results, first paragraph"], "ours": f"“{quote}”", "change": change, **more}


def _planner(R: Path, key: str, task: str) -> dict:
    m = re.match(r"r(\d+)\.decide", key)
    if not m:
        _plan(R, "" if key.startswith("plan.planner") else f"revised in {key}")
        if key.startswith("plan.revise"):
            _w(R / "plan" / "history.md", "The corresponding author asked for changes before the work started:\n" + task[:2000] + "\n")
        return {"summary": f"plan written ({key})", "plan_is_wrong": False}
    k = int(m.group(1))
    V = R / "reviews" / f"r{k}"
    issues = [i for f in ("issues.json", "check.json") for i in (_j(V / f, {}) or {}).get("issues", []) if i.get("size") in ("large", "medium")]
    allowed = re.search(r"(\d+) are allowed", task) or re.search(r"New computations still allowed for this paper: (\d+)", task)
    left = int(allowed.group(1)) if allowed else 0
    last = "last round on content" in task
    dec, opened = [], []
    for n, i in enumerate(issues):
        if n == 0 and left > 0 and i["id"].startswith("R"):
            dec.append({"id": i["id"], "do": "compute", "how": "count the cases and state the claim for them", "request": f"Q{k + 1}"})
            req = _j(R / "plan" / "requests.json", []) or []
            if not any(q.get("id") == f"Q{k + 1}" for q in req):
                _w(R / "plan" / "requests.json", req + [{"id": f"Q{k + 1}", "what": "number of cases the claim holds in", "why": i["id"]}])
        elif last and n == len(issues) - 1 and len(issues) > 1:
            dec.append({"id": i["id"], "do": "open", "how": "left for the corresponding author"})
            opened.append(f"- {i['id']}: {i['title']}")
        else:
            dec.append({"id": i["id"], "do": "retell", "how": "narrow the claim to what was computed"})
    _w(V / "decisions.json", dec)
    if opened:
        _w(R / "reviews" / "open.md", "\n".join(opened) + "\n")
    c = lambda d: sum(x["do"] == d for x in dec)  # noqa: E731
    return {"retell": c("retell"), "compute": c("compute"), "drop": 0, "open": c("open"), "derivation": False,
            "figures": bool(c("compute")), "whole_outline": False, "summary": f"round {k}: {len(dec)} issues decided"}


def _writer(R: Path, key: str) -> dict:
    S = R / "paper" / "sections"
    if key == "write.front":
        _sections(R, ("intro", "problem", "method"))
    elif key == "write.back":
        _sections(R, ("results", "abstract", "conclusion"))
    elif m := re.match(r"r(\d+)\.writer", key):
        _sub(S / "results.tex", WEAK_CLAIM, FIXED_CLAIM)
        if (R / "reviews" / f"r{m.group(1)}" / "decisions.json").is_file():
            _w(R / "reviews" / f"r{m.group(1)}" / "answers.md", "- R: the claim now names the 20 cases it was computed for.\n")
    elif m := re.match(r"p(\d+)\.writer", key):
        _sub(S / "conclusion.tex", " " + WEAK_STYLE, "")
        _w(R / "reviews" / f"p{m.group(1)}" / "answers.md", "- the closing sentence said nothing and was removed.\n")
    return {"summary": f"text written ({key})", "plan_is_wrong": False}


def _reviewer(D: Path) -> dict:
    weak = _has(_text(D / "pdf" / "text.txt", *sorted((D / "paper").rglob("*.tex"))), WEAK_CLAIM)
    k = (re.search(r"-r(\d+)$", D.name) or [0, "1"])[1]
    iss = [_issue(f"R{k}-01", "medium", "compute", "The main claim is wider than what was computed", WEAK_CLAIM,
                  "say how many cases were computed and claim the result for them")] if weak else []
    _w(D / "issues.json", {"references": [], "previous": [], "issues": iss, "strengths": ["short and checkable"], "ready": not iss,
                           "summary": "The main claim is too wide." if iss else "No large or medium issue is left."})
    return {"large": 0, "medium": len(iss), "small": 0, "summary": f"{len(iss)} issue(s)"}


def _checker(R: Path, key: str) -> dict:
    final = key.startswith("fin.")
    k = "final" if final else re.match(r"r(\d+)", key).group(1)
    weak = _has(_text(*sorted((R / "paper" / "sections").glob("*.tex"))), WEAK_CLAIM)
    iss = [_issue(f"C{k}-01", "medium", "text", "The claim is not covered by results/facts.json", WEAK_CLAIM, "state it for the 20 cases",
                  truth="facts.json: n_cases = 20")] if weak and not final else []
    _w(R / "reviews" / k / "check.json" if final else R / "reviews" / f"r{k}" / "check.json",
       {"issues": iss, "checked": {"equations": 1, "numbers": 2, "references": 0}, "summary": f"{len(iss)} wrong"})
    return {"large": 0, "medium": len(iss), "small": 0, "summary": f"{len(iss)} issue(s)"}


def _reader(D: Path) -> dict:
    pool = _j(D / "tools" / "pool.json", []) or []
    weak = _has(_text(D / "ours" / "text.txt"), WEAK_STYLE)
    pts = [{"page": 1, "ours": WEAK_STYLE, "real": "the printed papers end on what was shown, not on praise", "why": "an empty sentence at the end"}] if weak else []
    _w(D / "found.json", {"papers": pool[:3], "found": pts, "good": "short sentences"})
    return {"points": len(pts), "summary": f"{len(pts)} point(s)"}


def respond(call: dict) -> str:
    W, role, key = Path(call["workdir"]), str(call.get("role") or ""), str(call.get("key") or "")
    task = str(call.get("task") or call.get("prompt") or "")
    if role == "planner":
        r = _planner(W, key, task)
    elif role == "plan_reviewer":
        _w(W / "plan" / "review.json", {"ok": True, "issues": [], "summary": "the plan carries"})
        r = {"ok": True, "summary": "the plan carries"}
    elif role == "theorist":
        _w(W / "theory" / "theory.md", "# Theory\n\nWith $x_{n+1}=(1-a)x_n$ the cost falls by the factor $(1-a)^2$ per step.\n")
        r = {"summary": "theory written", "plan_is_wrong": False}
    elif role == "analyst":
        f = _j(W / "results" / "facts.json", {}) or {}
        f.update({"cost_reduction": {"value": 12.5, "unit": "percent", "what": "mean reduction of cost against the baseline", "source": "scores.json"},
                  "n_cases": {"value": 20, "unit": "", "what": "number of test cases", "source": f"request of {key}"}})
        _w(W / "results" / "facts.json", f)
        _w(W / "results" / "README.md", "facts.json: every scalar the text may quote.\n")
        r = {"summary": "computed", "plan_is_wrong": False}
    elif role == "illustrator":
        _w(W / "paper" / "tables" / "results.tex", "\\begin{tabular}{lr}\nbaseline & 1.000\\\\\nmethod & 0.875\\\\\n\\end{tabular}\n")
        r = {"summary": "one table", "plan_is_wrong": False}
    elif role == "writer":
        r = _writer(W, key)
    elif role == "reviewer":
        r = _reviewer(W)
    elif role == "checker":
        r = _checker(W, key)
    elif role == "reader":
        r = _reader(W)
    else:                                               # editor
        r = {"summary": "language edited", "plan_is_wrong": False}
    try:
        r.update((json.loads(os.environ.get("ARKIT_WRITE_MOCK") or "{}") or {}).get(key) or {})
    except ValueError:
        pass
    text = json.dumps(r, ensure_ascii=False)
    if call.get("reply_path"):
        _w(Path(call["reply_path"]), text)
    return text
