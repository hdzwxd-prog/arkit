"""`arkit latex ...` sub-command (auto-discovered through register) and `python -m arkit.latex`."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile

from arkit.latex import build as B


def _doctor(a) -> int:
    d = B.detect(refresh=True)
    print(json.dumps({"engine": d["engine"], "miktex": d["miktex"], "why": d["why"],
                      "found": {k: bool(v) for k, v in d["found"].items()}, "families": B.families()},
                     ensure_ascii=False, indent=1))
    return 0 if d["engine"] else 1


def _families(a) -> int:
    for f in B.families():
        t = B.template_info(f)
        print(f"{f:10s} class={t.get('class')}  刊出样式={'有' if t.get('pub') else '无'}")
    return 0


def _init(a) -> int:
    print(B.init_paper(a.journal, a.dest, a.project))
    return 0


def _build(a) -> int:
    r = B.build(a.paper_dir, a.journal, a.project, out_dir=a.out, style=a.style, timeout=a.timeout)
    c = r["compile"]
    print(json.dumps({"pdf": r["pdf"], "pages": r["pages"], "style": r["style"], "skipped": r["skipped"],
                      "ok": c["ok"], "clean": c["clean"], "n_errors": len(c["errors"]), "first_errors": c["errors"][:5],
                      "undefined_refs": c["undefined_refs"], "undefined_cites": c["undefined_cites"],
                      "warnings": r["warnings"]}, ensure_ascii=False, indent=1))
    return 0 if (c["ok"] or r["skipped"]) else 1


def _selftest(a) -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        s = B.selftest(a.dest or tmp, style=a.style)
    print(json.dumps(s, ensure_ascii=False, indent=1))
    return 0 if s["ok"] else 1


def register(subparsers) -> None:
    p = subparsers.add_parser("latex", help="LaTeX：检查引擎、建论文骨架、编译、自检")
    sub = p.add_subparsers(dest="latex_cmd", required=True)
    sub.add_parser("doctor", help="找到了哪个 TeX 引擎").set_defaults(func=_doctor)
    sub.add_parser("families", help="随包提供的模板族").set_defaults(func=_families)
    q = sub.add_parser("init", help="把期刊骨架复制到目录")
    q.add_argument("journal"), q.add_argument("dest"), q.add_argument("--project", default=None)
    q.set_defaults(func=_init)
    q = sub.add_parser("build", help="编译论文目录")
    q.add_argument("paper_dir"), q.add_argument("journal"), q.add_argument("--project", default=None)
    q.add_argument("--out", default=None), q.add_argument("--timeout", type=int, default=600)
    q.add_argument("--style", default="submission", choices=("submission", "published", "auto"))
    q.set_defaults(func=_build)
    q = sub.add_parser("selftest", help="每个模板族编译一篇样例")
    q.add_argument("--dest", default=None)
    q.add_argument("--style", default="submission", choices=("submission", "published", "auto"))
    q.set_defaults(func=_selftest)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="arkit latex")
    sp = ap.add_subparsers(dest="cmd", required=True)
    register(sp)
    args = ap.parse_args(["latex", *(sys.argv[1:] if argv is None else argv)])
    return args.func(args)
