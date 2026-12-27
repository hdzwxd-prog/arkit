"""The raw material of a paper: what the planner, analyst, theorist and checker read, and nobody else.

    pack_final(final_dir, project, out)    from a finished race: final/, the credited routes, the problem package
    pack_results(results_dir, out)         from a directory of the user's own results (README.md, data, code)

How the result was produced (tokens, rounds, reviews, which agent) is not research: it is taken out of what the authors
read and kept in `<out>.internal_only.md` next to the material, so that it cannot leak into the paper.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from arkit import util
from arkit.artifacts import results as _results_kind

MAX_FILE = _results_kind.MAX_FILE        # bytes (5 MB): larger files are listed in MANIFEST.json "skipped"
MAX_ROUTE = 20_000_000      # per credited route
IGNORE = shutil.ignore_patterns("__pycache__", ".git", "*.pyc", ".arkit*")


class PackError(ValueError):
    """The input is not what the packer was promised. Never papered over: a paper on incomplete material is worse than none."""


# Process vocabulary (how the result was produced, never the research). Keys are matched per token so that research
# keys survive (n_agents of a swarm problem, candidate, update ...). "agent" alone is NOT process.
PROCESS_KEY_TOKENS = {"token", "tokens", "usd", "round", "rounds", "judge", "judged", "outage", "orchestrator", "guidance",
                      "review", "reviews", "critic", "harness", "cache", "reports", "eff", "date", "subagent", "subagents",
                      "llm", "codex", "rejudge", "rejudged", "orch"}
PROCESS_KEY_FULL = re.compile(r"strong_vs_weak|verdict_semantics|stop_reason|^stop$|critic_fixes|verdict_before|^engines?$|"
                              r"engine_(?:comparison|compare|split|stats|summary)|by_engine|^pair$|self_reported|self_mismatch", re.I)
# HARD: a line / bullet that mentions these is about the production process -> internal_only.md
PROCESS_HARD = re.compile(r"\btokens?\b|token 合计|有效 token|费用|cost_usd|\$\d|强引导|弱引导|强/弱|strong[/ _-]*(?:vs[ ._]*)?weak|"
                          r"guidance variant|停摆|outage|judge|评测机|(?<![A-Za-z])harness|venv|scratchpad|refresh token|"
                          r"Codex|cache_read|cache_create|缓存命中|子智能体|subagent|sub-agent|\bLLM\b|Claude|Gemini|Antigravity|"
                          r"\barkit\b|state\.json|综合者", re.I)
PROCESS_HEAD = re.compile(r"成本|审校|cost|token|强弱|guidance|review record", re.I)
# SOFT: process words inside research statements: the statement stays, the words are neutralized
SOFT_SUBS = [(re.compile(r"(?:路线)?第\s*[\d、,，–\-\s]*\d\s*轮(?:的)?"), "早期阶段的"),
             (re.compile(r"\b[Rr]ounds?\s*\[?[\d,\s–\-]+\]?"), "an intermediate stage"),
             (re.compile(r"\b(?:in|after|by)\s+round\s+\d+"), "at an intermediate stage"),
             (re.compile(r"最后一轮后?|上一轮|下一轮|每一?轮|逐轮|轮内|本轮|轮次|轮数上限|轮数"), "阶段"),
             (re.compile(r"\d+\s*轮"), "若干阶段"),
             (re.compile(r"编排器"), "评测"), (re.compile(r"orchestrator", re.I), "evaluation"),
             (re.compile(r"downgraded by (?:the )?critic", re.I), "downgraded on re-check"),
             (re.compile(r"\bcritic\b", re.I), "re-check"), (re.compile(r"审稿作业|审稿反馈|审稿"), "复核"),
             (re.compile(r"路线"), "方法"), (re.compile(r"(?<![/\w])routes?(?![/\w])", re.I), "approach")]
PAPER_FORM = {"confirmed": "theorem/proposition", "verified": "theorem/proposition", "pass": "theorem/proposition",
              "passed": "theorem/proposition", "plausible": "conjecture or numerical observation",
              "not_checked": "conjecture or numerical observation", "refuted": "exclude", "gap": "exclude",
              "retracted": "exclude", "self-refuted": "exclude", "fail": "exclude", "failed": "exclude"}


def is_process_key(k) -> bool:
    k = str(k)
    return bool(PROCESS_KEY_FULL.search(k)) or bool(PROCESS_KEY_TOKENS & set(re.split(r"[^a-z0-9]+", k.lower())))


def neutralize(s: str) -> str:
    for rx, rep in SOFT_SUBS:
        s = rx.sub(rep, s)
    return s


def pub_value(o):
    """Public view of a fragment: process keys dropped, process strings dropped (None), soft process words neutralized."""
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if is_process_key(k):
                continue
            pv = pub_value(v)
            if pv is not None or v is None:
                out[k] = pv
        return out
    if isinstance(o, list):
        return [pv for pv in (pub_value(v) for v in o) if pv is not None]
    if isinstance(o, str):
        return None if PROCESS_HARD.search(o) else neutralize(o)
    return o


def proc_value(o):
    """Complement of pub_value, for internal_only.md."""
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if is_process_key(k):
                out[k] = v
            else:
                pv = proc_value(v)
                if pv not in (None, {}, []):
                    out[k] = pv
        return out
    if isinstance(o, list):
        return [pv for pv in (proc_value(v) for v in o) if pv not in (None, {}, [])]
    if isinstance(o, str):
        return o if PROCESS_HARD.search(o) else None
    return None


def split_process(md: str) -> tuple[str, str]:
    """(public, internal). Level-1/2 sections whose heading is a process topic go to internal whole. Elsewhere the unit
    is a top-level bullet block or a plain line: a unit whose first line has a HARD process word goes to internal, other
    lines with a HARD word go one by one, the rest stays with SOFT words neutralized - so research qualifiers
    ("do not claim ...", "valid only for ...") stay visible even when they mention how a number was produced."""
    pub, internal = [], []
    in_proc = block_proc = False
    for line in md.splitlines():
        if re.match(r"^#{1,2}\s", line):
            in_proc, block_proc = bool(PROCESS_HEAD.search(line)), False
        elif re.match(r"^#{3,}\s", line):
            block_proc = False
        elif re.match(r"^\s{0,1}[-*]\s|^\d+\.\s", line):
            block_proc = bool(PROCESS_HARD.search(line))
        elif line.strip() and not line[:1].isspace() and not line.startswith("|"):
            block_proc = False
        if in_proc or block_proc or (PROCESS_HARD.search(line) and not line.startswith("|---")):
            internal.append(line)
        else:
            pub.append(neutralize(line))
    return "\n".join(pub).strip() + "\n", "\n".join(internal).strip() + "\n"


def _copy(src: Path, dst: Path, skipped: list, budget: list | None = None, label: str = "", leave=None) -> None:
    """Copy a file or tree under the size caps; what does not fit is named in `skipped`, never silently dropped."""
    files = [src] if src.is_file() else sorted(f for f in src.rglob("*") if f.is_file() and not IGNORE(str(f.parent), [f.name])
                                                  and "__pycache__" not in f.parts and ".git" not in f.parts)
    for f in files:
        if leave is not None and leave.match(f.name):
            continue
        rel = Path(f.name) if src.is_file() else f.relative_to(src)
        n = f.stat().st_size
        if n > MAX_FILE or (budget is not None and budget[0] + n > MAX_ROUTE):
            skipped.append({"file": f"{label}{rel.as_posix()}", "bytes": n, "why": "larger than 5 MB" if n > MAX_FILE else "route copy cap of 20 MB reached"})
            continue
        if budget is not None:
            budget[0] += n
        t = (dst if src.is_file() else dst / rel)
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, t)


TEXT, FRONT = (".md", ".txt"), re.compile(r"\A---\r?\n(?:[\w.-]+:.*\r?\n)+---[ \t]*\r?\n")
BEST_LEAVE = re.compile(r"^score(?:_orch)?\.json$")     # in a route's best/: its own report of the score, and the orchestrator's stamp
PLAN_KEYS = {"tier", "profile", "engine", "model"}      # in the problem's routes.json: which agent was to work on an approach


def _drop(o, keys):
    if isinstance(o, dict):
        return {k: _drop(v, keys) for k, v in o.items() if k not in keys}
    return [_drop(v, keys) for v in o] if isinstance(o, list) else o


def _filtered(src: Path, dst: Path, rel: str, skipped: list, notes: list, budget: list | None = None) -> None:
    """Copy a file or tree into the material with the process information taken out: JSON through pub_value, JSON lines
    row by row, text through split_process (a front matter block of bookkeeping goes whole). Data and code that are none
    of these are copied as they are. What was taken out is appended to `notes` as (path in the material, text)."""
    if src.is_dir():
        for f in sorted(x for x in src.rglob("*") if x.is_file() and "__pycache__" not in x.parts and ".git" not in x.parts and x.suffix != ".pyc"):
            _filtered(f, dst / f.relative_to(src), f"{rel}/{f.relative_to(src).as_posix()}", skipped, notes, budget)
        return
    suf, n = src.suffix.lower(), src.stat().st_size
    if suf not in (".json", ".jsonl", *TEXT) or n > MAX_FILE:
        return _copy(src, dst, skipped, budget, label=rel.rsplit("/", 1)[0] + "/" if "/" in rel else "")
    if budget is not None:
        if budget[0] + n > MAX_ROUTE:
            skipped.append({"file": rel, "bytes": n, "why": "route copy cap of 20 MB reached"})
            return
        budget[0] += n
    raw = util.read_text(src, "") or ""
    took = ""
    if suf in TEXT:
        m = FRONT.match(raw)
        pub, took = split_process(raw[m.end():] if m else raw)
        took = ((m.group(0) if m else "") + took).strip()
        util.write_text(dst, pub)
    else:
        try:
            rows = [json.loads(l) for l in raw.splitlines() if l.strip()] if suf == ".jsonl" else json.loads(raw)
        except ValueError:                              # not what its name says: the authors get it as it is
            return _copy(src, dst, skipped, label=rel.rsplit("/", 1)[0] + "/" if "/" in rel else "")
        pv, proc = pub_value(rows), proc_value(rows)
        if suf == ".jsonl":
            util.write_text(dst, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in pv or []))
        else:
            util.jsave(dst, pv)
        took = "```json\n" + json.dumps(proc, ensure_ascii=False, indent=1) + "\n```" if proc not in (None, {}, []) else ""
    if took:
        notes.append((rel, took))


def leaks(root: Path) -> list[str]:
    """Process information still in the part of the material the filter is responsible for (everything except the problem
    as posed, the evaluating program and the solutions' own files): the check a pack must pass before authors get it."""
    def walk(o, where):
        if isinstance(o, dict):
            for k, v in o.items():
                if is_process_key(k):
                    yield f"{where}: key {k!r}"
                yield from walk(v, where)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v, where)
        elif isinstance(o, str) and (PROCESS_HARD.search(o) or neutralize(o) != o):
            yield f"{where}: {o[:60]!r}"
    bad = []
    for f in sorted(x for x in Path(root).rglob("*") if x.is_file()):
        p = f.relative_to(root).parts
        rel = "/".join(p)
        if p[0] == "model" or (p[0] == "problem" and rel != "problem/routes.json") or (p[0] == "routes" and len(p) > 2 and p[2] == "best") \
                or rel in ("README.md", "MANIFEST.json"):
            continue
        if p[0] == "scores" and not SCORE.match(f.name):
            bad.append(f"{rel}: not a score file")
        suf = f.suffix.lower()
        if suf in (".json", ".jsonl"):
            raw = util.read_text(f, "") or ""
            try:
                o = [json.loads(l) for l in raw.splitlines() if l.strip()] if suf == ".jsonl" else json.loads(raw)
            except ValueError:
                continue
            bad += list(dict.fromkeys(walk(o, rel)))[:3]
        elif suf in TEXT:
            raw = util.read_text(f, "") or ""
            hit = [l for l in raw.splitlines() if (PROCESS_HARD.search(l) and not l.startswith("|---")) or neutralize(l) != l]
            if FRONT.match(raw):
                hit.insert(0, "front matter block")
            bad += [f"{rel}: {l[:60]!r}" for l in hit[:3]]
    return bad


def credited_routes(summary: dict, all_routes: list[str]) -> list[str]:
    """Routes the summary credits: the best one and any route named in a result field other than the route table itself."""
    txt = json.dumps({k: v for k, v in summary.items() if k != "routes" and not is_process_key(k)}, ensure_ascii=False)
    got = [r for r in all_routes if re.search(rf"(?<![A-Za-z0-9]){re.escape(r)}(?![A-Za-z0-9])", txt)]
    return got or list(all_routes)


def claims_ledger(summary: dict, routes_dir: Path, rids: list[str]) -> list[dict]:
    """One row per claim with the form it may take in the paper. Claims the final checks never examined stay conjectures."""
    route_claims = {}
    for r in rids:
        cl = util.jload(routes_dir / r / "claims.json", []) or []
        if isinstance(cl, dict):
            cl = cl.get("claims") or list(cl.values())
        route_claims[r] = {str(c.get("id")): c for c in cl if isinstance(c, dict) and c.get("id")}
    seen, out = set(), []
    for v in summary.get("claims") or []:
        if not isinstance(v, dict):
            continue
        cid = str(v.get("id"))
        r = v.get("route") or next((r for r in rids if cid in route_claims[r]), None)
        rc = route_claims.get(r, {}).get(cid, {})
        verdict = str(v.get("verdict") or "not_checked").lower()
        out.append({"route": r, "id": cid, "statement": v.get("statement") or rc.get("statement"), "assumptions": rc.get("assumptions"),
                    "proof_level": v.get("level") or rc.get("level"), "status": v.get("status"), "verdict": verdict,
                    "paper_form": PAPER_FORM.get(verdict, "conjecture or numerical observation"), "evidence": rc.get("evidence"),
                    "source": "summary.json claims"})
        seen.add((r, cid))
    for r, cl in route_claims.items():
        for cid, c in cl.items():
            if (r, cid) in seen:
                continue
            st = str(c.get("status") or "").lower()
            verdict = "refuted" if re.search(r"refut|retract|withdraw|否|撤回", st) else "not_checked"
            out.append({"route": r, "id": cid, "statement": c.get("statement"), "assumptions": c.get("assumptions"),
                        "proof_level": c.get("level"), "status": c.get("status"), "verdict": verdict, "paper_form": PAPER_FORM[verdict],
                        "evidence": c.get("evidence"), "source": f"routes/{r}/claims.json (not examined by the final checks)"})
    for n, c in enumerate(out, 1):
        c["key"] = f"L{n:02d}"          # neutral key for a "% claim: L07" comment in the source: no route label survives
    return out


SCORE = re.compile(r"^score_t(\d+)_(.+)\.json$")
README_FINAL = """# Raw material of this paper

For the planner, analyst, theorist and checker only. Nothing here is written for a reader: labels, file names and
approach ids are internal and never appear in the paper (the planner lists them in plan/never.txt).

- `summary.json`   the result: the measured quantity, the reference value, each approach's value, the best one, the claims and their verdicts, what is open
- `handoff.md`     what was done and found, in the words of those who did it
- `claims.json`    every claim with `paper_form`: theorem/proposition, conjecture or numerical observation, or exclude. Nothing marked exclude is claimed
- `scores.json`, `scores/`   the measurements as the independent evaluation wrote them; these, not any self-reported number, are the values
- `problem/`       the problem as it was posed (statement, contract, literature notes)
- `model/`         the program that evaluates a solution: the model every number of the paper is computed with
- `routes/<id>/`   the credited approaches: notes, claims, and `best/` (the solution and the code that produced it)
- `MANIFEST.json`  what was copied, what was left out because of its size, and which files had bookkeeping removed (`filtered`)
"""
README_RESULTS = """# Raw material of this paper

For the planner, analyst, theorist and checker only. This is the directory of results the paper is to be written from, as its
owner left it; start with `README.md` there (kept here as `SOURCE_README.md` too). File names and working labels are internal
and never appear in the paper (the planner lists them in plan/never.txt). `MANIFEST.json` says what was left out because of its size.
"""


def _begin(out: Path) -> Path:
    tmp = out.with_name(out.name + ".tmp")          # packed next to its place and moved there only when complete
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    return tmp


def _end(tmp: Path, out: Path, manifest: dict, internal: str) -> dict:
    manifest["files"] = sorted(f.relative_to(tmp).as_posix() for f in tmp.rglob("*") if f.is_file())
    util.jsave(tmp / "MANIFEST.json", manifest)
    shutil.rmtree(out, ignore_errors=True)
    util.rename(tmp, out)
    util.write_text(out.with_name(out.name + ".internal_only.md"),
                    "# Not for the authors\n\nHow the result was produced. Kept out of the material so that it cannot reach the paper.\n\n" + internal)
    return manifest


def pack_final(final_dir, project_root, out) -> dict:
    """Material from runs/<pid>/final/. Raises PackError when summary.json, handoff.md or the score files are missing."""
    fin, root, out = Path(final_dir), Path(project_root), Path(out)
    summary = util.jload(fin / "summary.json")
    miss = []
    if not isinstance(summary, dict):
        miss.append("summary.json（缺失或不是 JSON 对象）")
    if not (fin / "handoff.md").is_file():
        miss.append("handoff.md")
    scores = {m.group(2): [] for f in (fin / "scores").glob("score_t*_*.json") if (m := SCORE.match(f.name))} if (fin / "scores").is_dir() else {}
    for f in sorted((fin / "scores").glob("score_t*_*.json")) if scores else []:
        m = SCORE.match(f.name)
        scores[m.group(2)].append((int(m.group(1)), f))
    if "baseline" not in scores:
        miss.append("scores/score_t<k>_baseline.json")
    if not [r for r in scores if r != "baseline"]:
        miss.append("scores/score_t<k>_<rid>.json")
    if miss:
        raise PackError(f"写作素材打包失败: {fin} 缺少 " + "、".join(miss) + "。这些文件由 finalize 写出（分数由编排器复评，不是智能体自报）；"
                        "先完成 finalize，或改用输入 results。(final directory incomplete: packing refused)")
    best = str((summary.get("best") or {}).get("rid") or "")
    if best and best not in scores:
        raise PackError(f"写作素材打包失败: summary.json 的最优路线 {best} 在 {fin / 'scores'} 里没有分数文件 score_t<k>_{best}.json")
    pid = str(summary.get("pid") or fin.parent.name)
    race, pkg = fin.parent, root / "problems" / pid
    tmp, skipped = _begin(out), []
    rids = [str(r.get("rid")) for r in summary.get("routes") or [] if isinstance(r, dict) and r.get("rid")] or sorted(r for r in scores if r != "baseline")
    credit = [r for r in dict.fromkeys(([best] if best else []) + credited_routes(summary, rids)) if r]
    util.jsave(tmp / "summary.json", pub_value(summary))
    pub, internal = split_process(util.read_text(fin / "handoff.md", "") or "")
    util.write_text(tmp / "handoff.md", pub)
    notes, left_out = [], []                            # what the filter took out of other files, for internal_only.md
    clean = {}
    for rid, v in sorted(scores.items()):               # the orchestrator's stamp (who, when, which round) is not a measurement
        for t, f in sorted(v):
            _filtered(f, tmp / "scores" / f.name, f"scores/{f.name}", skipped, notes)
            clean.setdefault(rid, {})[f"tier{t}"] = util.jload(tmp / "scores" / f.name)
    left_out += [f"scores/{f.name}" for f in sorted((fin / "scores").iterdir()) if f.is_file() and not SCORE.match(f.name)]
    util.jsave(tmp / "scores.json", clean)
    for extra in sorted(fin.iterdir()):                 # whatever else finalize left (figures, tables, verification records)
        if extra.name not in ("summary.json", "handoff.md", "scores") and not extra.name.startswith("."):
            _filtered(extra, tmp / "evidence" / extra.name, f"evidence/{extra.name}", skipped, notes)
    for r in credit:
        d, budget = race / "routes" / r, [0]
        for name in ("STATE.md", "claims.json"):
            if (d / name).is_file():
                _filtered(d / name, tmp / "routes" / r / name, f"routes/{r}/{name}", skipped, notes, budget)
        if (d / "best").is_dir():                       # the solution and its code, as they are; the score files there are
            _copy(d / "best", tmp / "routes" / r / "best", skipped, budget, label=f"routes/{r}/best/", leave=BEST_LEAVE)   # a self-report and a stamp
            left_out += [f"routes/{r}/best/{f.relative_to(d / 'best').as_posix()}" for f in sorted((d / "best").rglob("*")) if f.is_file() and BEST_LEAVE.match(f.name)]
    ledger = claims_ledger(summary, race / "routes", credit)
    kept = [c for c in (pub_value(c) for c in ledger) if c.get("statement")]      # a claim about the process is no claim of the paper
    if len(kept) < len(ledger) or proc_value(ledger):
        notes.append(("claims.json", "```json\n" + json.dumps(proc_value(ledger), ensure_ascii=False, indent=1) + "\n```"))
    util.jsave(tmp / "claims.json", kept)
    for name in ("problem.md", "contract.json", "lit"):
        if (pkg / name).exists():
            _copy(pkg / name, tmp / "problem" / name, skipped, label=f"problem/{name}/" if (pkg / name).is_dir() else "problem/")
    planned = util.jload(pkg / "routes.json")
    if planned is not None:                             # which approaches were planned; who was to work on them is not research
        util.jsave(tmp / "problem" / "routes.json", pub_value(_drop(planned, PLAN_KEYS)))
    if (pkg / "eval").is_dir():
        shutil.copytree(pkg / "eval", tmp / "model", ignore=shutil.ignore_patterns("__pycache__", "runs", "*.npz"))
    util.write_text(tmp / "README.md", README_FINAL)
    proc = proc_value(summary)
    internal = ("## summary.json (process fields)\n\n```json\n" + json.dumps(proc, ensure_ascii=False, indent=1) + "\n```\n\n## handoff.md\n\n" + internal
                + "".join(f"\n## {rel}\n\n{txt}\n" for rel, txt in notes)
                + ("\n## Left out\n\n" + "".join(f"- {x}\n" for x in left_out) if left_out else ""))
    bad = leaks(tmp)
    if bad:                                             # the filter and this check are the same rules: a hit means a file went round the filter
        shutil.rmtree(tmp, ignore_errors=True)
        raise PackError("写作素材打包失败: 过滤之后素材里仍有研究过程信息（" + "；".join(bad[:8]) + f"{' 等' if len(bad) > 8 else ''}），"
                        "没有交给作者。(process information left in the material after filtering: packing refused)")
    return _end(tmp, out, {"entry": "final", "pid": pid, "title": summary.get("title"), "best": best, "credited_routes": credit,
                           "problem_package": pkg.is_dir(), "skipped": skipped, "filtered": sorted(rel for rel, _ in notes)}, internal)


def results_problems(results_dir) -> list[str]:
    """Why a directory cannot serve as the user's own results (Chinese; empty = it can). The test itself is the artifact
    kind "results" (arkit.artifacts.results): one rule for the plan check, for `arkit check results` and for the packer, so
    that what is refused at run time is already refused before approval."""
    return _results_kind.check(Path(results_dir))


def pack_results(results_dir, out) -> dict:
    """Material from a directory of the user's own results. Raises PackError without a README.md that describes the work."""
    src, out = Path(results_dir), Path(out)
    readme = src / "README.md"
    bad = results_problems(src)
    if bad:
        raise PackError(f"写作素材打包失败: 结果目录 {src} " + "；".join(bad) + "。(results directory needs a README.md describing the work, and data or code)")
    tmp, skipped = _begin(out), []
    _copy(src, tmp / "results", skipped, label="results/")
    shutil.copy2(readme, tmp / "SOURCE_README.md")
    util.write_text(tmp / "README.md", README_RESULTS)
    if not [f for f in (tmp / "results").rglob("*") if f.is_file() and f.name != "README.md"]:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PackError(f"写作素材打包失败: {src} 里除了 README.md 没有可用的数据或代码文件（超过 5 MB 的文件不拷贝）")
    return _end(tmp, out, {"entry": "results", "pid": src.name, "title": None, "skipped": skipped}, "(nothing was filtered: the directory was taken as it is)\n")
