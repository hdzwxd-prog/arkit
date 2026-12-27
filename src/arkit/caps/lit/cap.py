"""Capability "lit": journals of the domain pack -> library/papers.jsonl (OpenAlex), optional PDFs.

Re-entrant: every OpenAlex page is a cache file and the PDF manifest is rewritten after every paper,
so a second call continues at the first thing that is missing.
"""
from __future__ import annotations

import csv
import datetime
import io
import json
import os
import random
from collections import Counter, defaultdict
from pathlib import Path

from .tools import openalex, pdfs, relevance
from .tools.net import Net, atomic_write

try:
    from arkit.caps import write_instructions
except ImportError:  # the package helper belongs to another module; same contract (SPEC 6.1)
    def write_instructions(directory: Path, text: str) -> None:
        for n in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            atomic_write(Path(directory) / n, text)

HERE = Path(__file__).parent
AUDIT_SCHEMA = {"type": "object", "required": ["labels"], "properties": {"labels": {"type": "array", "items": {
    "type": "object", "required": ["id", "in_domain"],
    "properties": {"id": {"type": "string"}, "in_domain": {"type": "boolean"}, "why": {"type": "string"}}}}}}


# ---------------------------------------------------------------------------------------------- inputs
def load_journals(domain: Path, only: list | None = None) -> list[dict]:
    data = json.loads((Path(domain) / "journals.json").read_text(encoding="utf-8"))
    js = data.get("journals", []) if isinstance(data, dict) else data
    only = set(only or [])
    return [dict(j, kind=j.get("kind") or "domain") for j in js if isinstance(j, dict) and j.get("id")
            and (not only or j["id"] in only)]


def _domain(project, inputs: dict) -> Path:
    return Path(inputs.get("domain") or getattr(project, "domain", None) or Path(project.root) / "domain")


def _mock_cli(config: dict) -> bool:
    roles = (config or {}).get("roles") or {}
    prof = roles.get("lit.tagger") or roles.get("default") or ""
    # a profile named after a CLI needs no [agents] entry (arkit.config)
    return (((config or {}).get("agents") or {}).get(prof) or {}).get("cli", prof) == "mock"


def _offline(project, params: dict) -> str:
    """"" (live), "mock" (synthetic pages) or the path of a directory of recorded responses."""
    off = str(params.get("offline") or "")
    if not off and _mock_cli(project.config):
        return "mock"
    return off


def _ident(config: dict) -> dict:
    env = (config or {}).get("env") or {}
    return {"mailto": os.environ.get(env.get("openalex_mailto") or "ARKIT_MAILTO", ""),
            "api_key": os.environ.get(env.get("openalex_api_key") or "ARKIT_OPENALEX_KEY", "")}


def check(project, inputs: dict, params: dict) -> list[str]:
    out, domain = [], _domain(project, inputs)
    try:
        js = load_journals(domain, params.get("journals"))
    except (OSError, ValueError) as e:
        return [f"读不了 {domain / 'journals.json'}：{e}"]
    if not js:
        out.append("domain/journals.json 里没有可用的期刊（每项至少要有 id；参数 journals 若给了，要与 id 对上）")
    off = _offline(project, params)
    for j in js:
        # synthetic pages (mock) need no real locator; a live or recorded run does
        if off != "mock" and not openalex.source_filter(j):
            out.append(f"期刊 {j['id']} 既没有 openalex_source 也没有 issn，无法在 OpenAlex 里定位")
    if off and off != "mock" and not (Path(project.root) / off / "index.json").is_file():
        out.append(f"离线目录 {off} 里没有 index.json（应是用参数 record 录下的应答）")
    if params.get("pdf", "none") not in ("none", "oa"):
        out.append("参数 pdf 只能是 none 或 oa")
    elif params.get("pdf") == "oa":
        import importlib.util
        if not (importlib.util.find_spec("pymupdf") or importlib.util.find_spec("fitz")):
            out.append('核对 PDF 内容需要 PyMuPDF：请运行 pip install "arkit[pdf]"（或 pip install pymupdf）')
    y0, y1 = int(params.get("year_from") or 0), int(params.get("year_to") or 0)
    if y0 and y1 and y0 > y1:
        out.append("year_from 不能晚于 year_to")
    return out


# ------------------------------------------------------------------------------------------------ run
def run(run) -> dict:
    p, root = run.params, Path(run.project.root)
    domain, lib = _domain(run.project, run.inputs), Path(run.outputs["library"])
    journals = load_journals(domain, p.get("journals"))
    if not journals:
        raise RuntimeError("domain/journals.json 里没有可用的期刊")
    # the window must not move between a stop and its resume
    y0, y1 = run.step("years", lambda: _years(p, domain))
    rule = relevance.load_rule(domain, p)
    off = _offline(run.project, p)
    ident = {} if off else _ident(run.project.config)
    if off == "mock":
        from . import mock
        net = Net(fake=mock.fake_get)
        journals = [j if openalex.source_filter(j) else dict(j, openalex_source="S" + str(j["id"])) for j in journals]
    else:
        net = Net(replay=root / off if off else None, record=root / p["record"] if p.get("record") else None,
                  openalex_gap=1.0 / max(0.1, float(p.get("rate_per_s") or 5)))
    # offline pages are not real data: keep them out of the library's own cache
    cache = (Path(run.dir) / "cache") if off else lib / "cache" / "openalex"
    if not off and not ident["mailto"]:
        run.log("未设置 OpenAlex 联系邮箱的环境变量（arkit.toml [env] openalex_mailto），走公共池，可能较慢或被限额")
    if p.get("refresh_years"):
        run.step("refresh", lambda: sum(openalex.drop_cached_years(cache, j["id"], list(p["refresh_years"]))
                                        for j in journals))

    # 1. index every journal, year chunk by year chunk
    chunks = openalex.year_chunks(y0, y1, int(p.get("year_span") or 5))
    tag, allrecs, seen, cut = relevance.tagger(rule), [], set(), []
    for k, j in enumerate(journals, 1):
        run.note(phase="index", journal=j["id"], progress=f"{k}/{len(journals)}")
        n0 = len(allrecs)
        for a, b in chunks:
            for r in openalex.fetch_years(net, cache, j, a, b, ident, abstracts=bool(p.get("abstracts", True)),
                                          log=run.log, cut=cut):
                if r["id"] and r["id"] not in seen:
                    seen.add(r["id"])
                    r["in_domain"], r["rule"] = tag(r, j["kind"])
                    allrecs.append(r)
        run.log(f"{j['id']}: {len(allrecs) - n0} 篇，其中本领域 {sum(r['in_domain'] for r in allrecs[n0:])} 篇")
    if not allrecs:
        raise RuntimeError(f"{y0}-{y1} 年在所列期刊里一篇文章也没取到，请核对 journals.json 的 openalex_source / issn")

    # 2. optional: a cheap agent labels a sample, to estimate how often the rule is wrong
    audit = _audit(run, allrecs, domain, rule, int(p.get("audit_sample") or 0)) if p.get("audit_sample") else None

    # 3. optional: open-access PDFs
    recs = allrecs if p.get("keep_all") else [r for r in allrecs if r["in_domain"]]
    recs.sort(key=lambda r: (-(r["cites"] or 0), r["id"]))
    pdf_stat = None
    if p.get("pdf", "none") == "oa":
        run.note(phase="pdf")
        want = [r for r in recs if r["in_domain"] and (r["oa_pdf"] or r["oa_url"])
                and r["cites"] >= int(p.get("pdf_min_cites") or 0)][:int(p.get("pdf_max") or 50)]
        rows = pdfs.download_all(net, want, lib / "pdf", ident, workers=int(p.get("pdf_workers") or 4),
                                 retry_failed=bool(p.get("pdf_retry_failed")), log=run.log)
        for r in recs:
            row = rows.get(r["id"])
            if row:
                r["pdf_status"] = row["status"]
                if row.get("file") and (lib / "pdf" / row["file"]).is_file():
                    r["pdf"] = "pdf/" + row["file"]
        st = Counter(str(rows[r["id"]]["status"]) for r in want if r["id"] in rows)
        pdf_stat = {"wanted": len(want), "ok": sum(v for k, v in st.items() if k.startswith("ok")), "by_status": dict(st)}

    # 4. write the library
    run.note(phase="write")
    atomic_write(lib / "papers.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
    atomic_write(lib / "yearly.csv", _yearly(allrecs))
    topics = _topics([r for r in allrecs if r["in_domain"]], y1)
    atomic_write(lib / "topics.json", json.dumps(topics, ensure_ascii=False, indent=1))
    summary = {"years": [y0, y1], "journals": [j["id"] for j in journals], "articles": len(allrecs),
               "in_domain": sum(r["in_domain"] for r in allrecs), "written": len(recs),
               "by_rule": dict(Counter(r["rule"] for r in allrecs)), "rule": rule, "topics": len(topics),
               "audit": audit and {k: v for k, v in audit.items() if k != "disagreements"}, "pdf": pdf_stat,
               "incomplete": cut, "calls": dict(net.calls), "source": {"": "openalex", "mock": "synthetic (mock)"}.get(off, "recorded"),
               "notes_zh": ["引用数是 OpenAlex 的累计值，通常高于 Web of Science",
                            "“是否本领域”按规则判定，源系统自测约有一两成误判；可用参数 audit_sample 抽样估计"]}
    if cut:     # said in the summary itself, not only in the log: the counts below are too low for these days
        miss = sum(c["count"] - c["fetched"] for c in cut)
        summary["notes_zh"].append(f"取数不全：有 {len(cut)} 个“期刊 + 单日”的文章数超过接口翻页上限，共少取约 {miss} 篇"
                                   "（明细见 incomplete）；这些期刊的篇数和 yearly.csv 相应偏低")
        run.log(f"警告：取数不全，少取约 {miss} 篇，明细见 library/summary.json 的 incomplete")
    atomic_write(lib / "summary.json", json.dumps(summary, ensure_ascii=False, indent=1))
    run.note(phase="done", papers=len(recs))
    return {k: summary[k] for k in ("years", "articles", "in_domain", "written", "audit", "pdf", "incomplete", "calls", "source")}


def _years(p: dict, domain: Path) -> list[int]:
    cfg = {}
    if (Path(domain) / "lit.json").is_file():
        cfg = json.loads((Path(domain) / "lit.json").read_text(encoding="utf-8"))
    span = (cfg.get("years") or [0, 0]) + [0, 0]
    y1 = int(p.get("year_to") or span[1] or datetime.date.today().year)
    return [int(p.get("year_from") or span[0] or y1 - 9), y1]


def _yearly(recs: list[dict]) -> str:
    n = defaultdict(lambda: [0, 0])
    for r in recs:
        c = n[(r["journal"], r["year"])]
        c[0] += 1
        c[1] += bool(r["in_domain"])
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["journal", "year", "articles", "in_domain"])
    w.writerows([j, y, a, d] for (j, y), (a, d) in sorted(n.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)))
    return buf.getvalue()


def _topics(recs: list[dict], y1: int) -> list[dict]:
    """Primary topics of the in-domain papers; `recent` counts the last three years (ideation starts there)."""
    g = defaultdict(list)
    for r in recs:
        if r.get("topic"):
            g[(r["topic_id"], r["topic"])].append(r)
    out = [{"topic_id": tid, "topic": name, "count": len(rs),
            "recent": sum((r["year"] or 0) >= y1 - 2 for r in rs),
            "top_titles": [r["title"] for r in sorted(rs, key=lambda r: -(r["cites"] or 0))[:3]]}
           for (tid, name), rs in g.items()]
    return sorted(out, key=lambda t: (-t["recent"], -t["count"], t["topic"]))


# ---------------------------------------------------------------------------------------------- audit
def _audit(run, recs: list[dict], domain: Path, rule: dict, n: int) -> dict:
    wd = Path(run.dir) / "audit"
    rng = random.Random(7)  # fixed seed, as the source's sampling check: a resume must draw the same sample
    ins = sorted((r for r in recs if r["in_domain"]), key=lambda r: r["id"])
    outs = sorted((r for r in recs if not r["in_domain"]), key=lambda r: r["id"])
    k_in = min(len(ins), max(n // 2, n - len(outs)))
    sample = rng.sample(ins, k_in) + rng.sample(outs, min(len(outs), n - k_in))
    rng.shuffle(sample)
    md = Path(domain) / "domain.md"
    scope = (md.read_text(encoding="utf-8", errors="replace") if md.is_file() else "") + \
        "\n\nKeywords of the field: " + ", ".join(rule["keywords"])
    atomic_write(wd / "scope.md", scope)
    # the rule's own verdict is left out, so the agent judges blind
    atomic_write(wd / "sample.json", json.dumps(
        [{"id": r["id"], "title": r["title"], "journal": r["journal"], "year": r["year"], "topic": r["topic"],
          "abstract": (r.get("abstract") or "")[:600]} for r in sample], ensure_ascii=False, indent=1))
    atomic_write(wd / "roles" / "tagger.md", (HERE / "roles" / "tagger.md").read_text(encoding="utf-8"))
    write_instructions(wd, "# Literature relevance check\n\nThis directory holds a sample of journal papers "
                       "(`sample.json`) and the description of a research field (`scope.md`). Your role file "
                       "is in `roles/`. Do not use the network; judge from the title, abstract and topic given.\n")
    reply = run.agent("audit", "tagger", "You are the tagger of a literature index. Read CLAUDE.md in the working "
                      "directory, then roles/tagger.md, then label every paper in sample.json.",
                      workdir=wd, schema=AUDIT_SCHEMA)
    lab = {x["id"]: bool(x["in_domain"]) for x in reply.get("labels") or [] if isinstance(x, dict) and "id" in x}
    got = [r for r in sample if r["id"] in lab]
    t_in, t_out = [r for r in got if r["in_domain"]], [r for r in got if not r["in_domain"]]
    f_in, f_out = [r for r in t_in if not lab[r["id"]]], [r for r in t_out if lab[r["id"]]]
    share_in = len(ins) / max(1, len(recs))
    rate = lambda bad, tot: round(len(bad) / len(tot), 3) if tot else None
    res = {"sample": len(sample), "labelled": len(got), "tagged_in": len(t_in), "judged_out_of_those": len(f_in),
           "tagged_out": len(t_out), "judged_in_of_those": len(f_out),
           "wrongly_in_rate": rate(f_in, t_in), "wrongly_out_rate": rate(f_out, t_out),
           # weighted by how many papers each side has in the whole index
           "error_rate_est": round(share_in * (rate(f_in, t_in) or 0) + (1 - share_in) * (rate(f_out, t_out) or 0), 3),
           "note_zh": "由便宜档智能体盲判的小样本估计，智能体本身也会判错；分歧清单在 audit.json，请人工过目",
           "disagreements": [{"id": r["id"], "title": r["title"], "journal": r["journal"], "rule_says": r["in_domain"],
                              "rule": r["rule"], "agent_says": lab[r["id"]]} for r in f_in + f_out]}
    atomic_write(Path(run.outputs["library"]) / "audit.json", json.dumps(res, ensure_ascii=False, indent=1))
    run.log(f"抽样核对 {len(got)} 篇：估计误判率 {res['error_rate_est']:.0%}（误收 {len(f_in)}/{len(t_in)}，漏收 {len(f_out)}/{len(t_out)}）")
    return res
