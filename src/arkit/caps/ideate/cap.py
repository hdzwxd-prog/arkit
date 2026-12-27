"""Capability "ideate": directions -> recent top-journal papers -> dimension map -> problem cards
-> (optional) judging by another profile -> the user picks which card goes on.

Re-entrant: each direction works in its own directory and leaves out.json (or FAILED.json) there;
agent calls and the gates are memoized by the engine; the API answers about cited papers are kept in
verify_cache.json of the run (lookups that got no answer are tried again on a resume).
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from arkit.artifacts import card as card_kind

from .tools import checks, verify

try:
    from arkit.caps import render, write_instructions
except ImportError:  # the package helpers belong to another module; same contract (SPEC 6.1)
    def render(text: str, mapping: dict) -> str:
        return re.sub(r"\{\{([A-Z0-9_]+)\}\}", lambda m: str(mapping[m.group(1)]), text)

    def write_instructions(directory: Path, text: str) -> None:
        for n in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            _write(Path(directory) / n, text)

HERE = Path(__file__).parent
LANG = {"zh": "simplified Chinese", "en": "English"}
REPLY = {"type": "object", "required": ["status"], "properties": {
    "status": {"type": "string"}, "papers": {"type": "integer"}, "cards": {"type": "integer"}}}
JUDGE_REPLY = {"type": "object", "required": ["results"], "properties": {"results": {"type": "array", "items": {
    "type": "object", "required": ["card_id", "scoop_level", "scores", "recommendation"]}}}}
SCORES = ("significance", "difficulty_reality", "naturalness")
STAGES = (("find", "1 (Find)", "found.json", "the `found` object"),
          ("map", "2 (Map)", "map.json", "the `map` object"),
          ("gen", "3 (Cards)", "cards.json", 'one object {"cards": [...]}'))


def _write(path: Path, data) -> None:
    """Atomic state write (tmp + fsync + replace, retried while Windows holds the target)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}_{threading.get_ident()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for k in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == 19:
                raise
            time.sleep(0.1)


def _read(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _paused(e: BaseException) -> bool:
    # the engine's Paused must pass through untouched; matched by name so that this module does not
    # need the engine at import time
    return any(c.__name__ == "Paused" for c in type(e).__mro__)


# ---------------------------------------------------------------------------------------------- inputs
def _domain(project, inputs: dict) -> Path:
    return Path(inputs.get("domain") or getattr(project, "domain", None) or Path(project.root) / "domain")


def _roles(config: dict) -> tuple[str, str]:
    """(profile that writes the cards, profile that judges; "" when none is configured)"""
    r = (config or {}).get("roles") or {}
    return r.get("ideate.scout") or r.get("default") or "", r.get("ideate.judge") or ""


def _is_mock(config: dict) -> bool:
    prof = _roles(config)[0]   # a profile named after a CLI needs no [agents] entry (arkit.config)
    return (((config or {}).get("agents") or {}).get(prof) or {}).get("cli", prof) == "mock"


def _library_topics(lib: Path | None, n: int) -> list[str]:
    topics = _read(Path(lib) / "topics.json", []) if lib else []
    return [f"{t['topic']}. Representative papers of the project library: " + "; ".join(t.get("top_titles") or [])
            for t in topics[:n] if isinstance(t, dict) and t.get("topic")]


def check(project, inputs: dict, params: dict) -> list[str]:
    out, domain = [], _domain(project, inputs)
    if not (domain / "domain.md").is_file():
        out.append("领域包里没有 domain.md（要用它告诉智能体这是什么领域）")
    if not params.get("directions") and not _library_topics(inputs.get("library"), 1):
        out.append("没有研究方向：请在参数 directions 里写一到几个方向（每个一句话，或项目内一份材料的相对路径），"
                   "或先用 lit 能力建文献库（会按库里的主题出方向）")
    if params.get("stages", "one") not in ("one", "three"):
        out.append("参数 stages 只能是 one（每个方向一个智能体）或 three（找文献、维度图、出题分三步）")
    if params.get("judge", "auto") not in ("auto", "on", "off"):
        out.append("参数 judge 只能是 auto、on 或 off")
    if not 1 <= int(params.get("cards_per_direction") or 3) <= 7:
        out.append("cards_per_direction 应在 1 到 7 之间")
    if not card_kind.ID_RE.fullmatch(str(params.get("card_id") or "")):
        out.append("参数 card_id 只能用字母、数字、下划线、连字符和点")
    for f in ("dims.json", "ideate.json"):
        if (domain / f).is_file() and _read(domain / f) is None:
            out.append(f"domain/{f} 不是合法 JSON")
    return out


def _init(run, domain: Path) -> dict:
    p, cfg = run.params, _read(domain / "ideate.json", {}) or {}
    journals = _read(domain / "journals.json", []) or []
    journals = journals.get("journals", []) if isinstance(journals, dict) else journals
    names = lambda tier: [j.get("name") or j.get("id") for j in journals if isinstance(j, dict)
                          and (j.get("tier") or "top") == tier and (j.get("name") or j.get("id"))]
    md = (domain / "domain.md").read_text(encoding="utf-8", errors="replace") if (domain / "domain.md").is_file() else ""
    m = re.search(r"(?m)^#\s+(.+?)\s*$", md)
    y1 = int(p.get("year_to") or datetime.date.today().year)
    texts = [str(d).strip() for d in (p.get("directions") or []) if str(d).strip()] or \
        _library_topics(run.inputs.get("library"), int(p.get("n_directions") or 5))
    n = int(p.get("cards_per_direction") or 3)
    p1 = max(1, round(0.4 * n))
    p2 = max(1, round(0.3 * n)) if n >= 2 else 0
    rest = n - p1 - p2
    quota = f"{p1} of paradigm P1" + (f", {p2} of paradigm P2" if p2 else "") + \
        (f", and {rest} from P5, P6, P7 (the most natural for this direction; different paradigms when more than one)" if rest > 0 else "")
    excl = p.get("excluded_topics") or cfg.get("excluded_topics") or []
    second = names("second")
    return {"directions": [{"id": f"d{k:02d}", "text": t} for k, t in enumerate(texts, 1)],
            "year_from": int(p.get("year_from") or y1 - 3), "year_to": y1, "n_cards": n, "quota": quota,
            "domain_name": cfg.get("domain_name") or (m.group(1) if m else "the research field described in domain.md"),
            "top": "; ".join(names("top")) or "the leading journals of the field",
            "second": (f"Only if fewer than 2 such papers exist, add from {'; '.join(second)} (tier \"second\"). "
                       if second else ""),
            "swap": cfg.get("swap_examples") or "the same problem moved to another kind of object, platform or application area",
            "reader": cfg.get("reader") or "a researcher of the field who has not read the base material",
            "exclusion": ("\nExclusion: do not propose topics on " + ", ".join(excl) + ".\n") if excl else "",
            "language": LANG.get(run.project.language, run.project.language or "English")}


def _slots(ctx: dict) -> dict:
    return {"DOMAIN_NAME": ctx["domain_name"], "TOP_VENUES": ctx["top"], "SECOND_VENUES": ctx["second"],
            "YEAR_FROM": ctx["year_from"], "YEAR_TO": ctx["year_to"], "N_CARDS": ctx["n_cards"], "QUOTA": ctx["quota"],
            "SWAP_EXAMPLES": ctx["swap"], "READER": ctx["reader"], "EXCLUSION": ctx["exclusion"],
            "LANGUAGE": ctx["language"]}


def _workdir(wd: Path, domain: Path, ctx: dict, roles: tuple, dims=None) -> None:
    s = _slots(ctx)
    write_instructions(wd, render((HERE / "prompts" / "instructions.md").read_text(encoding="utf-8"), s))
    for r in roles:
        _write(wd / "roles" / f"{r}.md", render((HERE / "roles" / f"{r}.md").read_text(encoding="utf-8"), s))
    _write(wd / "prompts" / "problem_card.md", render((HERE / "prompts" / "problem_card.md").read_text(encoding="utf-8"), s))
    if (domain / "domain.md").is_file():
        shutil.copyfile(domain / "domain.md", wd / "domain.md")
    if dims is not None:
        _write(wd / "general_dims.json", dims)
    shutil.copyfile(HERE / "data" / "format_example.json", wd / "format_example.json")


def _material(root: Path, text: str, wd: Path) -> str:
    """A direction may be the relative path of a file or folder of the project: copy it next to the agent."""
    src = (root / text) if len(text) < 260 and not re.search(r"[\n<>|*?\"]", text) else None
    try:
        if src is None or not src.exists() or root.resolve() not in src.resolve().parents:
            return ""
    except OSError:
        return ""
    files = [src] if src.is_file() else sorted(f for f in src.iterdir() if f.is_file())[:12]
    for f in files:
        (wd / "material").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, wd / "material" / f.name)
    return ", ".join("material/" + f.name for f in files)


def _candidates(lib: Path | None, text: str, year_from: int, k: int = 40) -> list[dict]:
    """Script retrieval from the library, for agents without web search and as a start for the others."""
    f = Path(lib) / "papers.jsonl" if lib else None
    if not f or not f.is_file():
        return []
    words = {w for w in re.findall(r"[a-z][a-z-]{3,}", text.lower())} - {"representative", "papers", "project", "library"}
    scored = []
    with open(f, encoding="utf-8-sig") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("in_domain") is False or not r.get("title"):
                continue
            hay = (r["title"] + " " + (r.get("abstract") or "") + " " + (r.get("topic") or "")).lower()
            hit = sum(w in hay for w in words)
            if hit or not words:
                scored.append((hit, (r.get("year") or 0) >= year_from, r.get("cites") or 0, r))
    recent = sorted((s for s in scored if s[1]), key=lambda s: (-s[0], -s[2]))[:k * 3 // 4]
    older = sorted((s for s in scored if not s[1]), key=lambda s: (-s[0], -s[2]))[:k - len(recent)]
    return [{"title": r["title"], "year": r.get("year"), "venue": r.get("journal"), "doi": r.get("doi") or "",
             "authors": r.get("authors") or "", "cites": r.get("cites"), "abstract": (r.get("abstract") or "")[:700]}
            for _, _, _, r in recent + older]


def _library_dois(lib: Path | None) -> dict[str, dict]:
    f = Path(lib) / "papers.jsonl" if lib else None
    out = {}
    if f and f.is_file():
        with open(f, encoding="utf-8-sig") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("doi"):
                    out[verify.bare_doi(r["doi"])] = {"title": r.get("title")}
    return out


# ------------------------------------------------------------------------------------------ directions
def _dims(run, domain: Path, ctx: dict, pool: Path) -> list:
    """The general dimension table: built for this field on request, else the pack's, else the neutral default."""
    default = _read(domain / "dims.json") or _read(HERE / "data" / "general_dims.json")
    default = default.get("dims", []) if isinstance(default, dict) else default
    if not run.params.get("build_dims"):
        return default
    wd = Path(run.dir) / "dims"
    _workdir(wd, domain, ctx, ("dims",))
    _write(wd / "default_dims.json", default)
    _write(wd / "directions.md", "\n\n".join(f"## {d['id']}\n{d['text']}" for d in ctx["directions"]))
    for d in ctx["directions"]:
        _material(Path(run.project.root), d["text"], wd)
    run.agent("dims", "dims", "You are the dims role of topic selection. Read CLAUDE.md in the working directory, "
              "then roles/dims.md, then do this: build the general dimension table and write general_dims.json.",
              workdir=wd, schema=REPLY, need=["general_dims.json"])
    got = _read(wd / "general_dims.json") or {}
    dims = got.get("dims") if isinstance(got, dict) else got
    if not isinstance(dims, list) or not all(isinstance(x, dict) and x.get("id") for x in dims) or not dims:
        run.log("维度表智能体写的 general_dims.json 不合格，改用默认维度表")
        return default
    _write(pool / "general_dims.json", {"dims": dims, "notes": got.get("notes", "") if isinstance(got, dict) else ""})
    return dims


def _ask(run, key: str, wd: Path, task: str, out: str, probe) -> None:
    """One agent turn that must leave `out`; one repair turn when the script check finds faults."""
    intro = "You are the scout of topic selection. Read CLAUDE.md in the working directory, then roles/scout.md, then do this: "
    first = run.agent(key, "scout", intro + task, workdir=wd, schema=REPLY, need=[out])
    bad = probe(_read(wd / out))
    if bad:
        run.agent(key + ":fix", "scout", intro + f"the file {out} you wrote has these faults; correct the file and "
                  "check it again with python:\n- " + "\n- ".join(bad[:12]), workdir=wd, schema=REPLY, need=[out],
                  session=first.get("_session"))
        bad = probe(_read(wd / out))
        if bad:
            raise ValueError(f"{out} still faulty after one repair turn: " + "; ".join(bad[:4]))


def _direction(run, d: dict, ctx: dict, domain: Path, dims: list) -> dict:
    """Leaves <dir>/out.json, or FAILED.json when this direction cannot be done (the others go on)."""
    wd, n = Path(run.dir) / "dirs" / d["id"], ctx["n_cards"]
    if (wd / "FAILED.json").is_file():
        return {"id": d["id"], "ok": False, "error": _read(wd / "FAILED.json", {}).get("error", "")}
    try:
        _workdir(wd, domain, ctx, ("scout",), dims)
        mat = _material(Path(run.project.root), d["text"], wd)
        _write(wd / "direction.md", f"# Direction {d['id']}\n\n" + (f"The direction is defined by the material: {mat}\n"
                                                                    if mat else d["text"] + "\n"))
        cands = _candidates(run.inputs.get("library"), d["text"], ctx["year_from"])
        if cands:
            _write(wd / "candidates.json", cands)
        if run.params.get("stages", "one") == "one":
            _ask(run, f"scout:{d['id']}", wd, f"direction id \"{d['id']}\" (direction.md): do steps 1 to 3 and "
                 "write out.json.", "out.json", lambda r: checks.record_problems(r, n))
        else:
            probes = {"find": checks.found_problems, "map": checks.map_problems,
                      "gen": lambda r: checks.cards_problems((r or {}).get("cards") if isinstance(r, dict) else None, n)}
            for key, step, out, what in STAGES:
                _ask(run, f"{key}:{d['id']}", wd, f"direction id \"{d['id']}\" (direction.md): do only step {step} and "
                     f"write {out} holding {what} of the output shape; files of earlier steps (found.json, map.json), "
                     "if present, are your input.", out, probes[key])
            _write(wd / "out.json", {"direction": d["id"], "found": _read(wd / "found.json"), "map": _read(wd / "map.json"),
                                     "cards": _read(wd / "cards.json")["cards"]})
        return {"id": d["id"], "ok": True}
    except Exception as e:
        if _paused(e):
            raise
        err = f"{type(e).__name__}: {e}"[:400]
        # kept on disk so that a resume after the pick gate does not silently redo (and change) the pool
        _write(wd / "FAILED.json", {"error": err, "hint": "delete this file to try the direction again"})
        run.log(f"方向 {d['id']} 没做成，已跳过：{err}")
        return {"id": d["id"], "ok": False, "error": err}


# --------------------------------------------------------------------------------------------- judging
def _kind(config: dict, prof: str) -> tuple[str, str]:
    """What a profile really runs: (cli, model). Two names for the same pair are one kind of agent."""
    a = ((config or {}).get("agents") or {}).get(prof) or {}
    return str(a.get("cli", prof)).strip().lower(), str(a.get("model") or "").strip().lower()


def _judge_on(run) -> tuple[bool, str]:
    mode, cfg = run.params.get("judge", "auto"), run.project.config
    gen, jud = _roles(cfg)
    if mode == "off":
        return False, "评审已关闭（参数 judge=off）"
    # independence is decided by the CLI and model behind the profiles, not by the profile names
    same = bool(jud) and jud != gen and _kind(cfg, jud) == _kind(cfg, gen)
    other = bool(jud) and jud != gen and not same
    if mode == "on":
        return True, "" if other else ("评审与出题用的是同一种智能体（两个配置的命令行工具和模型相同，不是独立评审）" if same
                                       else "评审与出题用的是同一个智能体配置（不是独立评审）")
    if other:
        return True, ""
    if same:
        return False, ("\"ideate.judge\" 指到的配置与出题配置是同一种智能体（命令行工具和模型相同），不算独立评审，未评审；"
                       "要评审请换一种工具或模型，或用参数 judge=on（结果会注明不是独立评审）")
    return False, "没有配置另一种智能体做评审（arkit.toml [roles] \"ideate.judge\"），未评审"


def _judge(run, cards: list[dict], found: dict, domain: Path, ctx: dict, pool: Path) -> int:
    wd, size = Path(run.dir) / "judge", max(1, int(run.params.get("judge_batch") or 4))
    _workdir(wd, domain, ctx, ("judge",))
    strip = lambda c: {k: v for k, v in c.items() if k not in ("warnings", "judge", "source")}
    batches = [cards[i:i + size] for i in range(0, len(cards), size)]

    def one(i: int, batch: list[dict]) -> None:
        # the evidence pack the source never assembled in code: the direction's recent papers + the card's own
        _write(wd / f"batch_{i:02d}.json", [{"card_id": c["card_id"], "card": strip(c), "evidence": {
            "direction_papers": found.get(c["direction_id"], []), "related_papers": c.get("related_papers", [])}}
            for c in batch])
        try:
            rep = run.agent(f"judge:{i:02d}", "judge", "You are the judge of topic selection. Read CLAUDE.md in the "
                            f"working directory, then roles/judge.md, then do this: judge the cards in batch_{i:02d}.json."
                            "\nBudget rule: do NOT run additional searches; judge from the evidence pack only."
                            f"\nJudge each of the {len(batch)} cards independently (do not compare them with each other). "
                            'Reply with one JSON object {"results": [ {"card_id": "...", <all judgment fields>} , ... ]} '
                            "in the same order.", workdir=wd, schema=JUDGE_REPLY)
        except Exception as e:
            if _paused(e):
                raise
            run.log(f"评审第 {i} 批没做成，已跳过：{type(e).__name__}: {e}"[:300])
            return
        ids = {c["card_id"] for c in batch}
        for r in rep.get("results") or []:
            if isinstance(r, dict) and r.get("card_id") in ids and _judgment_ok(r):
                _write(pool / "judges" / f"{r['card_id']}.json", r)

    run.parallel([lambda i=i, b=b: one(i, b) for i, b in enumerate(batches)])
    n = 0
    for c in cards:
        j = _read(pool / "judges" / f"{c['card_id']}.json")
        if j:
            s = [j["scores"][k]["s"] for k in SCORES]
            c["judge"] = {"scoop_level": j["scoop_level"], "mean": round(sum(s) / len(s), 2),
                          "recommendation": j["recommendation"], "confidence": j.get("confidence", ""),
                          "biggest_risk": j.get("biggest_risk", ""), "delta": j.get("delta", "")}
            n += 1
    return n


def _judgment_ok(r: dict) -> bool:
    try:
        return (r["recommendation"] in ("keep", "revise", "reject") and 1 <= int(r["scoop_level"]) <= 5
                and all(1 <= int(r["scores"][k]["s"]) <= 5 for k in SCORES))
    except (KeyError, TypeError, ValueError):
        return False


# ------------------------------------------------------------------------------------------------ run
def run(run) -> dict:
    p, root = run.params, Path(run.project.root)
    domain, lib = _domain(run.project, run.inputs), run.inputs.get("library")
    name = str(p.get("card_id") or "idea")
    pool = root / "cards" / "pool" / name
    ctx = run.step("init", lambda: _init(run, domain))
    if not ctx["directions"]:
        raise RuntimeError("没有研究方向：请给参数 directions，或先建文献库")
    run.note(phase="dims", directions=len(ctx["directions"]))
    dims = _dims(run, domain, ctx, pool)

    run.note(phase="directions")
    res = run.parallel([lambda d=d: _direction(run, d, ctx, domain, dims) for d in ctx["directions"]])
    failed = [r for r in res if not r["ok"]]
    if len(failed) == len(res):
        raise RuntimeError("所有方向都没有做成：" + "；".join(f"{r['id']}: {r['error']}" for r in failed)[:600])

    # collect: ids, paper checks, warnings
    cards, found, papers, recs = [], {}, [], {}
    for d in ctx["directions"]:
        rec = _read(Path(run.dir) / "dirs" / d["id"] / "out.json")
        if not rec or (Path(run.dir) / "dirs" / d["id"] / "FAILED.json").is_file():
            continue
        rec["direction"] = d["id"]
        found[d["id"]] = rec["found"]["papers"]
        papers += rec["found"]["papers"]
        dname = (rec.get("map") or {}).get("direction_name") or d["text"][:80]
        for k, c in enumerate(rec["cards"], 1):
            par = checks.paradigm_of(c)
            c.update(card_id=f"{d['id']}-{k}", paradigm=par, direction=dname, direction_id=d["id"],
                     paradigm_name=checks.PARADIGMS[par][0 if run.project.language == "zh" else 1])
            papers += c["related_papers"]
            cards.append(c)
        recs[d["id"]] = rec
    run.note(phase="verify", cards=len(cards))
    library = _library_dois(lib)
    use_api = bool(p.get("verify_api", True)) and not _is_mock(run.project.config)
    mailto = os.environ.get(((run.project.config or {}).get("env") or {}).get("openalex_mailto") or "ARKIT_MAILTO", "")
    lookup = (lambda doi: verify.api_lookup(doi, mailto)) if use_api else None

    # Answers are kept in a file of the run, not in an engine step: a resume reuses what the services said,
    # and asks again for the DOIs no service answered (a memoized failure would never be retried).
    cache = _read(Path(run.dir) / "verify_cache.json", {}) or {}
    verify.check_all(papers, library, lookup, cache)
    _write(Path(run.dir) / "verify_cache.json", verify.settled(cache))
    unverified = sum(1 for x in papers if isinstance(x, dict) and not x.get("verified"))
    unchecked = sum(1 for x in papers if isinstance(x, dict) and x.get("check") == "unchecked")
    if unchecked:
        run.log(f"有 {unchecked} 篇相关论文的 DOI 脚本没能核对（Crossref 与 OpenAlex 都没有答复），已标为未核实；重跑本步骤会再试")
    for did, rec in recs.items():           # written after the checks, so the records carry the marks too
        _write(pool / "directions" / f"{did}.json", rec)

    judged, judge_note = None, ""
    on, judge_note = _judge_on(run)
    if on:
        run.note(phase="judge")
        judged = _judge(run, cards, found, domain, ctx, pool)
    for c in cards:
        c["warnings"] = checks.card_warnings(c)
        c["source"] = {"capability": "ideate", "pool": f"cards/pool/{name}", "judged": bool(c.get("judge"))}
        bad = card_kind.problems(c)
        if bad:
            raise RuntimeError(f"卡片 {c['card_id']} 不合格：" + "；".join(bad))
        _write(pool / f"{c['card_id']}.json", c)
    order = sorted(cards, key=lambda c: (({"keep": 0, "revise": 1, "reject": 2}[c["judge"]["recommendation"]],
                                          -c["judge"]["mean"]) if c.get("judge") else (1, 0)))
    _write(pool / "index.md", _index(order, failed, ctx, judge_note, unverified, use_api, judged, unchecked))

    # the user chooses
    run.note(phase="pick", cards=len(cards), unverified_papers=unverified)
    ids = [c["card_id"] for c in order]
    files = [f"cards/pool/{name}/index.md"]
    choice = run.gate("pick", title="选题：选哪张卡片往下做", options=ids + ["none"], files=files, detail=_listing(order),
                      question=f"共 {len(cards)} 张选题卡（详见 cards/pool/{name}/index.md）。选一张作为后续步骤的输入；"
                               "都不合适就选 none（本步骤以失败结束，可换方向重做）。")
    if choice == "none":
        raise RuntimeError("用户没有选中任何卡片；候选卡仍在 cards/pool/" + name + "，可换方向或调整参数后重做")
    picks = [choice]
    for k in range(2, int(p.get("pick_max") or 1) + 1):
        rest = [i for i in ids if i not in picks]
        if not rest:
            break
        more = run.gate(f"pick{k}", title=f"选题：要不要再选一张（第 {k} 张）", options=["done"] + rest, files=files,
                        detail=_listing([c for c in order if c["card_id"] in rest]),
                        question="已选：" + "、".join(picks) + "。还要再带一张往下做就选它的编号，否则选 done。")
        if more == "done":
            break
        picks.append(more)
    by, written = {c["card_id"]: c for c in cards}, []
    for k, pid in enumerate(picks, 1):
        cid = name if k == 1 else f"{name}_{k}"
        dest = Path(run.outputs["card"]) if k == 1 else Path(run.outputs["card"]).with_name(cid + ".json")
        _write(dest, dict(by[pid], card_id=cid, pool_id=pid))
        written.append(cid)
    run.note(phase="done", picked=",".join(picks))
    return {"directions": len(res), "failed_directions": [r["id"] for r in failed], "cards": len(cards),
            "picked": picks, "written": written, "unverified_papers": unverified, "unchecked_papers": unchecked,
            "judged": judged,
            "judge_note": judge_note, "pool": f"cards/pool/{name}"}


# -------------------------------------------------------------------------------------- plain listings
def _one_line(c: dict) -> str:
    j = c.get("judge")
    tail = f"｜评审：{j['recommendation']}，均分 {j['mean']}，查新等级 {j['scoop_level']}" if j else ""
    bad = sum(1 for x in c.get("related_papers") or [] if not x.get("verified"))
    return (f"{c['card_id']}（{c['paradigm']} {c['paradigm_name']}）{c.get('title_local') or c['title']}：" +
            (c.get("core_local") or c["core"]) + (f"｜{bad} 篇相关论文未核实" if bad else "") + tail)


def _listing(cards: list[dict]) -> str:
    return "\n".join(_one_line(c) for c in cards)


def _index(cards: list[dict], failed: list[dict], ctx: dict, judge_note: str, unverified: int, use_api: bool,
           judged: int | None = None, unchecked: int = 0) -> str:
    L = ["# 选题卡片一览 / Idea cards", "",
         f"领域：{ctx['domain_name']}；文献时间窗 {ctx['year_from']}–{ctx['year_to']}；共 {len(cards)} 张卡。",
         "", "怎么读：每张卡只定义**问题**（core），不规定解法；“可放宽的设定”是建议，求解时可以简化；"
         "“已有路线”只是以后可以试的一条路。", "",
         "核实情况：相关论文逐篇标了核实方式（library = 在项目文献库里；api = 脚本经 OpenAlex/Crossref 按 DOI 核对了标题；"
         "agent = 只有出题智能体自己说核实过；其余为**未核实**）。" +
         ("" if use_api else "本次没有做脚本联网核对。") + f"未核实的共 {unverified} 篇。" +
         (f"其中 {unchecked} 篇是脚本核对失败（Crossref 和 OpenAlex 都没有答复，标为 unchecked），"
          "智能体自己的说法不算数；重跑本步骤会再试。" if unchecked else ""),
         "新颖性只做到“没搜到已有工作”，没搜到不等于没人做过。", ""]
    how = "按查新等级（1–5，5 = 没有论文研究过）和三项分数（问题价值、难点真实、延拓自然，各 1–5）打分；单一评审未经人工标定，分数只用来排序。"
    if judged is None:                       # not judged at all: the note says why
        L += [f"评审：{judge_note or '未评审'}。", ""]
    elif judged == 0:
        L += ["评审：评审没有做成，" + f"{len(cards)} 张卡都没有评审结果（原因见运行日志）。" + (judge_note + "。" if judge_note else ""), ""]
    else:
        who = "由同一种智能体（" + judge_note + "）" if judge_note else "由另一种智能体"
        part = "" if judged == len(cards) else f"{len(cards)} 张卡里只评了 {judged} 张，其余 {len(cards) - judged} 张评审失败、没有分数。"
        L += [f"评审：{who}{how}{part}", ""]
    if failed:
        L += ["没做成的方向：" + "；".join(f"{r['id']}（{r['error'][:80]}）" for r in failed), ""]
    for c in cards:
        L += [f"## {c['card_id']}　{c.get('title_local') or c['title']}", "", f"- 英文标题：{c['title']}",
              f"- 方向：{c['direction']}｜范式：{c['paradigm']} {c['paradigm_name']}",
              f"- 问题（不可改的核心）：{c.get('core_local') or c['core']}", f"- core: {c['core']}"]
        for k, label in (("why", "为什么值得做"), ("difficulty", "难在哪"), ("closest_diff", "与最接近工作的差别"),
                         ("baseline_route", "已有路线（仅供以后尝试）"), ("evidence", "佐证"), ("risk", "风险")):
            if c.get(k):
                L.append(f"- {label}：{c[k]}")
        if isinstance(c.get("adjustable"), list) and c["adjustable"]:
            L.append("- 可放宽的设定：" + "；".join(f"{a.get('aspect')}（{a.get('suggested')}）" if isinstance(a, dict) else str(a)
                                              for a in c["adjustable"]))
        if c.get("extension_axes"):
            L.append("- 延拓维度：" + "；".join(f"{a.get('axis')}：{a.get('from')} → {a.get('to')}" for a in c["extension_axes"]
                                            if isinstance(a, dict)))
        if c.get("instances"):
            L.append("- 覆盖的已发表问题：" + "；".join(map(str, c["instances"])))
        if c.get("judge"):
            j = c["judge"]
            L.append(f"- 评审：建议 {j['recommendation']}，三项均分 {j['mean']}，查新等级 {j['scoop_level']}，把握 {j['confidence']}；"
                     f"最大风险：{j['biggest_risk']}")
        if c.get("warnings"):
            L.append("- 脚本提示：" + "；".join(c["warnings"]))
        L.append("- 相关论文：")
        for x in c.get("related_papers") or []:
            ref = ("https://doi.org/" + verify.bare_doi(x["doi"])) if x.get("doi") else (x.get("url") or "无链接")
            mark = x.get("check", "unverified") if x.get("verified") else f"**未核实**（{x.get('note') or x.get('check')}）"
            L.append(f"  - {x.get('title')}（{x.get('venue') or ''} {x.get('year') or ''}）{ref}｜{mark}｜{x.get('relation') or ''}")
        L.append("")
    return "\n".join(L)
