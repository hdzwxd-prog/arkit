"""Capability `repro`: reproduce one published paper numerically.

    target   pre-register the reproduction targets from the paper and freeze them, before any computation
    repro    time-boxed reproduction against the frozen target (code/, out/, figs/, README.md, result.json)
    audit + skeptic   two independent graders, separate sessions, in parallel, each on its own COPY of the
             reproduction; consensus = the lower grade, computed here and never by an agent
    harvest  candidate lessons; each one is machine-checked against the isolation rule (no target number or
             expected answer may enter the knowledge base) before it becomes a candidate card or is merged

Every stage is directory-in / directory-out: this module copies into `<stage>/inputs/` exactly what the stage may
see (a target writer gets the tag vocabulary only, a grader gets no knowledge base and not the other grader),
and a stage is finished when its files in `<stage>/outputs/` validate AND the run ended normally - never because
the model said so, and never on files left over from a run that was cut off.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from arkit import compute, util
from arkit.artifacts import kb as AK
from arkit.artifacts import repro as AR
from arkit.caps import render, write_instructions
from arkit.engine.errors import StepFailed

from .tools import prep

HERE = Path(__file__).parent
# One place for the version of the standard; it is stamped into requirements.md, result.json and grade.json.
REQ_VERSION = "arkit-repro-1.0（源自 GNCharness 复现标准 v1.6）"
STAGES = ("target", "repro", "audit", "skeptic", "harvest")
NEED = {"target": ("target.md", "meta.json"), "repro": ("README.md", "result.json"),
        "audit": ("grade.json",), "skeptic": ("grade.json",), "harvest": ("lessons.json",)}
JSON_CHECK = {"meta.json": AR.check_meta, "result.json": AR.check_result, "grade.json": AR.check_review,
              "lessons.json": AR.check_lessons}
PAPER_TYPES = ["算法仿真", "依赖公开数据", "依赖私有数据或实验硬件", "综述", "统计或事件分析", "理论分析"]
ID_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
LANG = {"zh": "中文", "en": "English"}
TRIES = 3          # incomplete attempts that count, per stage
BIG_FREE = 4       # new sessions after "request too large" before they start to count
WRAPUPS = 2        # wrap-up-only runs after the hard wall
OWNED = ("target.md", "meta.json", "grade.json", "lessons.json", "status.json", "regrade.json", "grades",
         "kb_candidates")
CUTS = 3           # interrupted runs before they start to count
FROZEN = ("target.md", "meta.json")
NEW_LOG = {"n": 0, "tries": 0, "big": 0, "fin": 0, "cut": 0, "fresh": False, "next": "main", "why": "", "final": ""}
RERUN_CLAIM = re.compile(r"重跑|复算|重算|独立计算|rerun|re-run|recomput", re.I)


class Closed(StepFailed):
    """A stage reached a final 'blocked' or 'failed' state. Kept apart from login or permission trouble, which
    must stop the run and may be retried once fixed."""


# ---------------------------------------------------------------- inputs: paper, domain, parameters

def _jsonl(path: Path) -> list[dict]:
    rows = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def resolve_paper(root: Path, inputs: dict, params: dict) -> dict:
    """param `paper` is a file in the project (PDF, or page text as .txt/.md) or an id of library/papers.jsonl."""
    ref = str(params.get("paper") or "").strip()
    if not ref:
        raise ValueError("缺参数 paper：项目内的 PDF 路径，或 library/papers.jsonl 里的论文 id")
    lib = Path(inputs.get("library") or root / "library")
    rows = _jsonl(lib / "papers.jsonl")
    info = {"title": "", "journal": "", "year": "", "doi": ""}
    if Path(ref).is_absolute() or ".." in Path(ref).parts:
        raise ValueError(f"paper 必须是项目内的相对路径（先把论文放进项目目录）或文献库里的 id：{ref}")
    path = root / ref
    row = None
    if path.is_file():
        row = next((r for r in rows if r.get("pdf") and Path(str(r["pdf"])).name == path.name), None)
    else:
        row = next((r for r in rows if str(r.get("id")) == ref), None)
        if row is None:
            raise ValueError(f"找不到论文 {ref!r}：既不是项目内的文件，也不是 {lib.name}/papers.jsonl 里的 id")
        pdf = str(row.get("pdf") or "")
        path = next((p for p in (root / pdf, lib / pdf, lib / "pdf" / Path(pdf).name) if pdf and p.is_file()), None)
        if path is None:
            raise ValueError(f"文献库里的 {ref!r} 没有本地 PDF（pdf 字段为空或文件不存在）；先把 PDF 放进 library/pdf/ 并登记")
    if row:
        info.update({k: str(row.get(k) or "") for k in info})
    for k in info:  # explicit params win over the library record
        info[k] = str(params.get(k) or info[k] or "未提供")
    kind = "pdf" if path.suffix.lower() == ".pdf" else "text" if path.suffix.lower() in (".txt", ".md") else ""
    if not kind:
        raise ValueError(f"论文文件须是 .pdf，或逐页文本 .txt/.md：{path.name}")
    return {"path": path, "kind": kind, **info}


def _defaults() -> dict:
    card = util.jload(HERE / "card.json", None) or {}
    return {p["name"]: p.get("default") for p in card.get("params") or []}


def _params(params: dict) -> dict:
    """Card defaults under the given params: a Run built by hand (tests, notebooks) may carry no defaults."""
    return {**_defaults(), **{k: v for k, v in (params or {}).items() if v is not None}}


def check(project, inputs: dict, params: dict) -> list[str]:
    out, params = [], _params(params)
    pid = str(params.get("paper_id") or "")
    if not ID_OK.fullmatch(pid):
        out.append("参数 paper_id 必填，只用字母、数字、点、下划线、短横线（它是 repro/ 下的目录名）")
    try:
        paper = resolve_paper(Path(project.root), inputs, params)
        if paper["kind"] == "pdf" and not prep.have_pymupdf():
            out.append(prep.NEED_PDF_ZH)
    except ValueError as e:
        out.append(str(e))
    box, reserve = int(params.get("timebox_min") or 0), int(params.get("wrapup_reserve_min") or 0)
    if box < 20 or not 0 < reserve < box:
        out.append("timebox_min 至少 20 分钟，wrapup_reserve_min 必须大于 0 且小于时间盒")
    if int(params.get("cores") or 0) < 1:
        out.append("cores 至少为 1（要明确告诉执行方能用几个进程）")
    return out


def _domain_cfg(domain: Path | None) -> dict:
    """Optional domain/repro.json: blurb, paper_types, env, skeptic_extra, tolerance."""
    if domain and (domain / "repro.json").is_file():
        d, why = AR.load_json(domain / "repro.json")
        if why or not isinstance(d, dict):
            raise StepFailed(f"domain/repro.json 无效：{why or '不是对象'}")
        return d
    return {}


def _blurb(domain: Path | None, cfg: dict) -> str:
    if cfg.get("blurb"):
        return "领域：" + str(cfg["blurb"]).strip()
    text = AR.read_text(domain / "domain.md") if domain else None
    for para in re.split(r"\n\s*\n", text or ""):
        para = " ".join(l.strip() for l in para.splitlines() if not l.lstrip().startswith(("#", ">", "|", "```")))
        if len(para) >= 10:
            return "领域：" + para[:600]
    return "领域：见论文本身（项目没有提供领域说明）。"


class Ctx:
    def __init__(self, run):
        self.run, self.P = run, _params(run.params)
        self.root = Path(run.project.root)
        self.pid = str(self.P.get("paper_id") or "")
        self.out = Path(run.outputs.get("repro") or self.root / "repro" / self.pid)
        dom = run.inputs.get("domain")
        self.domain = Path(dom) if dom else None
        self.work = Path(run.dir) / "stages"
        self.paper_dir = Path(run.dir) / "paper"
        self.snap = Path(run.dir) / "kb"
        # the pre-registration as it was frozen; every later stage is built from this copy, not from repro/<id>/
        self.frozen = Path(run.dir) / "frozen"
        self.sha: dict = {}
        self.cfg = _domain_cfg(self.domain)
        self.map: dict = {}

    def box(self, stage: str) -> Path:
        return self.work / stage

    def status(self, state: str, **kv) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        util.jsave(self.out / "status.json", {"id": self.pid, "state": state, "time": util.now(), **kv})
        self.run.note(phase=state)


# ---------------------------------------------------------------- preparation (no agent)

def _prep(c: Ctx) -> dict:
    paper = resolve_paper(c.root, c.run.inputs, c.P)
    tmp = c.paper_dir.with_name("paper.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        info = prep.pdf_pages(paper["path"], tmp, int(c.P.get("dpi") or 130)) if paper["kind"] == "pdf" \
            else prep.text_pages(paper["path"], tmp)
    except RuntimeError as e:
        raise StepFailed(str(e)) from None
    if not info["pages"] or (tmp / "paper.txt").stat().st_size < 200:
        raise StepFailed(f"论文 {paper['path'].name} 抽不出文字（扫描版 PDF 需先做 OCR）")
    shutil.rmtree(c.paper_dir, ignore_errors=True)
    util.rename(tmp, c.paper_dir)  # last step, so a half-converted paper is never taken for a finished one
    return {**info, **{k: paper[k] for k in ("title", "journal", "year", "doi")}}


def _scrub(c: Ctx):
    pats = [re.compile(p) for p in ((c.run.project.config.get("repro") or {}).get("scrub") or [])]
    return (lambda text: "\n".join(l for l in text.split("\n") if not any(p.search(l) for p in pats))) if pats else None


def _copy(src: Path, dst: Path, *, skip: tuple[str, ...] = ("__pycache__", ".git"), scrub=None) -> int:
    """Copy regular files only (a symlink could point outside what the stage may see). Returns the file count."""
    n = 0
    if src.is_file() and not src.is_symlink():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if scrub and src.suffix.lower() in (".md", ".txt", ".py", ".json", ".ini", ".toml", ".cfg"):
            dst.write_text(scrub(src.read_text(encoding="utf-8-sig", errors="replace")), encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(src, dst)
        return 1
    if src.is_dir() and not src.is_symlink():
        for p in sorted(src.iterdir()):
            if p.name not in skip:
                n += _copy(p, dst / p.name, skip=skip, scrub=scrub)
    return n


def _snapshot(c: Ctx) -> dict:
    """Stages read a frozen copy of the knowledge base, never the live one (which a harvest may be changing)."""
    kb, lib = (c.domain / "kb", c.domain / "lib") if c.domain else (None, None)
    tmp = c.snap.with_name("kb.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    scrub = _scrub(c)
    has_kb = bool(kb and (kb / "INDEX.md").is_file())
    n_lib = 0
    if has_kb:
        _copy(kb, tmp / "kb", skip=AK.SKIP_DIRS + ("ledger.jsonl",), scrub=scrub)
    if lib and lib.is_dir():
        n_lib = _copy(lib, tmp / "lib", scrub=scrub)
    index = (tmp / "kb" / "INDEX.md").read_text(encoding="utf-8") if has_kb else ""
    shutil.rmtree(c.snap, ignore_errors=True)
    util.rename(tmp, c.snap)
    return {"has_kb": has_kb, "has_lib": n_lib > 0, "version": AK.version(index) if has_kb else "无",
            "cards": len(list((c.snap / "kb" / "cards").glob("*.md"))) if has_kb else 0}


def _mapping(c: Ctx, paper: dict, kb: dict) -> dict:
    P, cfg = c.P, c.cfg
    box, lang = int(P["timebox_min"]), c.run.project.language
    types = [str(t) for t in (cfg.get("paper_types") or PAPER_TYPES)]
    rule = compute.rule_text(c.run.project)
    kb_note = "本领域还没有知识库，直接按原文和 roles/requirements.md 做；kb_usage 各项留空。"
    kb_harvest = "本领域还没有知识库，全部经验的 relation 写 new。"
    if kb["has_kb"]:
        kb_note = ("先用知识库：读 inputs/kb/kb/INDEX.md，再读与本文标签对应的方法卡（inputs/kb/kb/cards）和索引里标为必读的流程卡"
                   + ("，再看 inputs/kb/lib/README.md；代码库把 inputs/kb/lib 加进 PYTHONPATH 就能 import，能用就用" if kb["has_lib"] else "")
                   + "。知识库里写的其他机器路径、远程登录等在这里不适用。知识库是经验不是答案：与原文冲突以原文为准，并在 kb_usage.wrong 里记下。"
                     "不得修改 inputs/kb/ 下任何文件。")
        kb_harvest = "知识库 inputs/kb/kb/INDEX.md 及相关卡片（判断哪些是新知识、哪些印证或否定已有条目）。"
    return {
        "REQ_VERSION": REQ_VERSION, "DOMAIN_BLURB": _blurb(c.domain, cfg), "PAPER_ID": c.pid,
        "TITLE": paper["title"], "JOURNAL": paper["journal"], "YEAR": paper["year"], "DOI": paper["doi"],
        "PAGES_NOTE": ("逐页图：inputs/png/pNN.png（公式、图、表以页图为准，用看图工具看图；看图要节制：先用文本定位，只看需要的页，"
                       "同一页不重复看，对话里累计的图片太多会话会因请求过大而失败）" if paper.get("images") else
                       "本次没有页图（论文是以文本提供的）：公式、图、表只能按文本核对，读不准的数值要在交付里写明“未能从页图核实”"),
        "ENV_NOTE": str(cfg.get("env") or "Python 及已装的包以实际环境为准，用前先 import 试一下。"),
        "CORES": int(P["cores"]),
        "GPU_RULE": "若有 GPU 只在确需训练网络时用。" if P.get("gpu") else "不用 GPU。",
        "COMPUTE_RULE": rule, "LANGUAGE": LANG.get(lang, lang),
        "PAPER_TYPES": "\n".join(f"   - {t}；" for t in types), "PAPER_TYPES_INLINE": "/".join(types),
        "TIMEBOX_MIN": box, "STOP_MIN": box - int(P["wrapup_reserve_min"]),
        "GRADER_MIN": int(P["grader_rerun_min"]), "PARTY": str(P.get("party") or "arkit"),
        "KB_VERSION": kb["version"], "KB_NOTE": kb_note, "KB_HARVEST_NOTE": kb_harvest,
        "TOLERANCE": str(cfg.get("tolerance") or "10%"),
        "SKEPTIC_EXTRA": (str(cfg["skeptic_extra"]).strip() + " ") if cfg.get("skeptic_extra") else "",
        "EXTRA": ("本次额外要求（不改复现标准，只在交付里多做一点）：\n" + str(P["extra"]).strip()) if P.get("extra") else "",
    }


def _text(name: str, mapping: dict) -> str:
    return render((HERE / name).read_text(encoding="utf-8"), mapping)


def _build_box(c: Ctx, stage: str) -> None:
    """Fill <stage>/inputs with exactly what this stage may see. The isolation rules live here, by construction."""
    box = c.box(stage)
    if (box / "inputs" / ".built").is_file():
        return
    shutil.rmtree(box / "inputs", ignore_errors=True)
    inp = box / "inputs"
    for d in (inp, box / "outputs", box / "scratch", box / "roles"):
        d.mkdir(parents=True, exist_ok=True)
    write_instructions(box, _text("prompts/common.md", c.map))
    util.write_text(box / "roles" / "requirements.md", _text("roles/requirements.md", c.map))
    util.write_text(box / "roles" / f"{stage}.md", _text(f"roles/{stage}.md", c.map))
    _copy(c.paper_dir, inp)
    kb = c.snap / "kb"
    if stage == "target":
        vocab = AK.vocabulary((kb / "INDEX.md").read_text(encoding="utf-8")) if (kb / "INDEX.md").is_file() else ""
        util.write_text(inp / "kbtags.md", vocab or "（本领域还没有标签词表：标签一律写 new:<英文短词>）")
    else:
        for name in FROZEN:
            shutil.copyfile(c.frozen / name, inp / name)
    if stage in ("repro", "harvest"):
        _copy(c.snap, inp / "kb")
    if stage in ("audit", "skeptic", "harvest"):
        src = c.box("repro") / "outputs"
        _copy(src, inp / "repro")
    if stage in ("audit", "skeptic"):
        # the one exception to "graders have no knowledge base": the entries the executor says it used
        res, _ = AR.load_json(c.box("repro") / "outputs" / "result.json")
        used = ((res or {}).get("kb_usage") or {}).get("cards") if isinstance(res, dict) else None
        (inp / "kb_used").mkdir(exist_ok=True)
        for name in used if isinstance(used, list) else []:
            slug = Path(str(name).split("#")[0]).stem
            for sub in ("cards", "playbook"):
                _copy(kb / sub / f"{slug}.md", inp / "kb_used" / f"{slug}.md")
    if stage == "harvest":
        for lens in AR.LENSES:
            g = c.box(lens) / "outputs" / "grade.json"
            if AR.load_json(g)[0] is not None:
                _copy(g, inp / f"grade_{lens}" / "grade.json")
    util.write_text(inp / ".built", util.now())


# ---------------------------------------------------------------- one stage carried to a validated end

def _held(c: Ctx) -> None:
    """The frozen pre-registration must still be what was frozen. Called before and after every stage that
    depends on it, so a change is caught before graders or the harvest are paid for, not after."""
    for name in FROZEN:
        want, live, kept = c.sha[name], c.out / name, c.frozen / name
        if not live.is_file() or AR.sha256(live) != want:
            hint = f"冻结时的原件在 {util.rel(kept, c.root)}" if kept.is_file() and AR.sha256(kept) == want else "请恢复原文件"
            raise StepFailed(f"{c.pid}：{name} 在冻结之后被改动；预注册目标不许改，{hint}，恢复后重新运行")
        if not kept.is_file() or AR.sha256(kept) != want:
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(live, kept)


def _box_target_ok(c: Ctx, stage: str) -> bool:
    inp = c.box(stage) / "inputs"
    return not (inp / ".built").is_file() or all(
        (inp / n).is_file() and AR.sha256(inp / n) == c.sha[n] for n in FROZEN)


def _discard_if_stale(c: Ctx, stage: str) -> None:
    """A grader or harvest whose own copy of the target is not the frozen one judged against other criteria:
    its result is thrown away and the stage runs again (under new step keys, so nothing memoized is reused)."""
    if _box_target_ok(c, stage):
        return
    box = c.box(stage)
    gen = int((util.jload(box / "attempts.json", None) or {}).get("gen") or 0) + 1
    for d in ("inputs", "outputs", "scratch"):
        shutil.rmtree(box / d, ignore_errors=True)
    util.jsave(box / "attempts.json", {**NEW_LOG, "runs": [], "gen": gen})
    c.run.log(f"{c.pid} {stage}: 工作目录里的目标副本与冻结的不一致，丢弃这一阶段的结果并重做")


def missing(box: Path, stage: str) -> str:
    """'' when the stage's deliverables are there and valid, else the first problem."""
    for name in NEED[stage]:
        p = box / "outputs" / name
        if name.endswith(".json"):
            d, why = AR.load_json(p)
            why = why or "；".join(JSON_CHECK[name](d))
        else:
            why = "；".join(AR.check_text(p))
        if why:
            return why
    if stage == "target":
        meta, _ = AR.load_json(box / "outputs" / "meta.json")
        return "；".join(AR.check_target(AR.read_text(box / "outputs" / "target.md"), meta))
    return ""


def _task(c: Ctx, stage: str, kind: str, why: str) -> str:
    head = (f"You are the `{stage}` agent of a paper reproduction (paper {c.pid}). Work only inside the current "
            "directory. Read CLAUDE.md here (AGENTS.md and GEMINI.md hold the same text), then roles/requirements.md, ")
    if kind == "main":
        return head + (f"then roles/{stage}.md, and carry out the task described there. "
                       f"Your deliverables go to outputs/: {', '.join(NEED[stage])}.")
    m = {"ROLE": stage, "WHY": why or "交付不齐", "WRAPUP_MIN": int(c.P["wrapup_hard_min"])}
    return head + "then do exactly this:\n\n" + _text(f"prompts/{kind}.md", m)


def _stage(c: Ctx, stage: str) -> None:
    """Run a stage until its deliverables validate. The policy (which counter a failure charges, which prompt
    comes next) is here; the agent adapter only reports a normalised status."""
    box = c.box(stage)
    box.mkdir(parents=True, exist_ok=True)
    logf = box / "attempts.json"
    if stage in AR.LENSES + ("harvest",):
        _discard_if_stale(c, stage)
    log = util.jload(logf, None) or {**NEW_LOG, "runs": []}
    gen = f"g{log['gen']}." if log.get("gen") else ""
    if log["final"] == "done":
        return
    if log["final"]:
        raise Closed(f"{stage}：{log['why']}（要重试这个阶段，先删除 {util.rel(logf, c.root)}）", status=log["final"])
    _build_box(c, stage)
    hard = {"repro": int(c.P["repro_hard_min"]) or 2 * int(c.P["timebox_min"])}.get(stage, int(c.P["stage_hard_min"]))

    def close(final: str, why: str):
        log.update(final=final, why=why)
        util.jsave(logf, log)
        c.run.log(f"{c.pid} {stage}: {final} {why}"[:300])

    while True:
        n, kind = log["n"] + 1, log["next"]
        if log.get("started") == n and kind == "main":
            # the orchestrator itself died during this attempt: what is on disk may be half written
            kind, log["why"] = "followup_default", "上一轮被中断，产物可能不是最终版"
        log["started"] = n
        util.jsave(logf, log)
        t0, status, detail, usage = time.time(), "ok", "", None
        try:
            r = c.run.agent(f"{stage}.{gen}a{n}", stage, _task(c, stage, kind, log["why"]), workdir=box, tries=1,
                            timeout_s=60 * (hard if kind in ("main", "followup_default", "toobig")
                                            else int(c.P["wrapup_hard_min"])))
            status, usage = r.get("_status") or "ok", r.get("_usage")
        except StepFailed as e:
            status, detail = getattr(e, "status", "") or "error", str(e)
            if status in ("auth", "denied", "budget", "transient"):
                raise  # not this paper's fault and not final: fix the cause and run again
        why = "" if status == "refused" else missing(box, stage)
        log["runs"].append({"n": n, "kind": kind, "status": status, "min": round((time.time() - t0) / 60, 1),
                            "usage": usage, "why": why or detail[:300]})
        log["n"] = n
        if status == "ok" and not why:
            return close("done", "")
        if status == "refused":
            # a safeguard refusal is final: no other model, no rewording, nobody fills in for the agent
            close("blocked", "被模型安全策略拦截或拒绝：" + detail[:300])
            raise Closed(f"{stage}：{log['why']}", status="refused")
        if status == "too_large":
            log["big"] += 1
            if log["big"] > BIG_FREE:  # past the cap it is the paper's own problem: charge it
                log["tries"] += 1
            nxt = "toobig"
        elif status == "timeout" and log["fin"] < WRAPUPS:
            log["fin"] += 1
            nxt, why = "followup_wrapup", why or f"硬时限 {hard} 分钟已到，被强制停止"
        elif status == "killed" and log["cut"] < CUTS:
            log["cut"] += 1
            nxt, why = "followup_default", why or "上一轮被中断，产物可能不是最终版"
        else:
            log["tries"] += 1
            nxt = "followup_default"
        # once a reproduction has hit the hard wall, a session that re-checks everything never writes the missing
        # file: from then on every follow-up is a fresh session that only writes the deliverables from what is on
        # disk, and the first of them is granted even past TRIES
        fresh = stage == "repro" and log["fin"] > 0 and nxt == "followup_default"
        if fresh:
            nxt = "followup_fresh"
        owed = fresh and not log["fresh"]
        log["fresh"] = log["fresh"] or fresh
        if log["tries"] > TRIES and not owed:
            close("failed", f"试了 {log['tries']} 次仍交付不齐：{why or detail}"[:400])
            raise Closed(f"{stage}：{log['why']}", status="incomplete")
        log.update(next=nxt, why=why or detail[:200])
        util.jsave(logf, log)
        c.run.log(f"{c.pid} {stage}: attempt {n} {status}, next {nxt} ({log['why'][:120]})")


def stage_stats(c: Ctx) -> dict:
    out = {}
    for s in STAGES:
        log = util.jload(c.box(s) / "attempts.json", None)
        if log:
            out[s] = {"state": log["final"] or "open", "attempts": log["n"],
                      "minutes": round(sum(r["min"] for r in log["runs"]), 1),
                      "kinds": [r["kind"] for r in log["runs"]], "why": log["why"]}
    return out


# ---------------------------------------------------------------- grading and harvest (deterministic parts)

def _flags(c: Ctx, res: dict, reviews: dict, cons: dict, images: bool) -> list[str]:
    out, rep = [], c.box("repro") / "outputs"
    g = cons["grades"]
    if cons["complete"] and g["audit"] != g["skeptic"]:
        out.append(f"两位评审不一致（audit {g['audit']} / skeptic {g['skeptic']}），共识取较低者")
    for lens in cons["invalid"]:
        out.append(f"评级不全：{lens} 没有有效评级（被拦截、失败或文件无效），不换模型重评")
    self_grade = AR.letter(res.get("grade"))
    if self_grade == "D":
        # agents sometimes decline to run the experiment without saying so and hand in a literature check instead
        out.append("自评 D：请看 README 判断是否为隐性拒绝（没有真正运行，改交文献或读图核对）")
    if self_grade and cons["consensus"] and AR.SCORE[self_grade] > AR.SCORE[cons["consensus"]]:
        out.append(f"自评 {self_grade} 高于共识 {cons['consensus']}")
    if cons["caps"]:
        out += cons["caps"]
    readme = AR.read_text(rep / "README.md") or ""
    if not re.search(r"批判性评估|critical (evaluation|assessment)", readme, re.I):
        out.append("README 没有“批判性评估”一节")
    for d, zh in (("code", "源码"), ("out", "原始结果")):
        if not any(p.is_file() for p in (rep / d).rglob("*")):
            out.append(f"交付里没有 {d}/（{zh}）")
    if not list((rep / "figs").glob("compare_*.png")):
        out.append("没有 figs/compare_*.png（原图与复现图并排的对照图）")
    if not images:
        out.append("论文以文本提供、没有页图：compare 图与原文图表的核对是降级的")
    for lens, d in reviews.items():
        if d is None:
            continue
        ran = any(isinstance(x, dict) and str(x.get("how") or "").strip() for x in d.get("checks") or []) \
            or any((c.box(lens) / "outputs" / "checks").glob("*"))
        if RERUN_CLAIM.search(json.dumps(d, ensure_ascii=False)) and not ran:
            out.append(f"{lens} 声称重跑或复算，但没有列出执行过的检查、也没有核验脚本")
    return out


def _write_grade(c: Ctx, kb: dict, images: bool) -> dict:
    rep = c.box("repro") / "outputs"
    res, _ = AR.load_json(rep / "result.json")
    meta, _ = AR.load_json(c.frozen / "meta.json")
    reviews = {}
    for lens in AR.LENSES:
        d, why = AR.load_json(c.box(lens) / "outputs" / "grade.json")
        reviews[lens] = None if why or AR.check_review(d) else d
        dst = c.out / "grades" / f"{lens}.json"
        if reviews[lens] is not None:
            _copy(c.box(lens) / "outputs" / "grade.json", dst)
            _copy(c.box(lens) / "outputs" / "checks", c.out / "grades" / f"{lens}_checks")
        elif dst.exists():
            dst.unlink()
    regrade, bad = AR.load_regrade(c.out)
    if bad:  # the user asked for a regrade: never go on as if they had not
        raise StepFailed(f"{c.pid}：{bad}（改好后重新运行）")
    cons = AR.consensus({k: (v or {}).get("grade") for k, v in reviews.items()},
                        substitute=bool(isinstance(meta, dict) and meta.get("substitute")), regrade=regrade)
    if cons["consensus"] is None:
        raise StepFailed(f"{c.pid}：两位评审都没有给出有效评级，无法定级（见 {util.rel(c.work, c.root)} 下各阶段的 attempts.json）")
    g = {"id": c.pid, **cons, "self_grade": AR.letter((res or {}).get("grade")),
         "flags": _flags(c, res or {}, reviews, cons, images), "target_sha256": c.sha["target.md"],
         "meta_sha256": c.sha["meta.json"],
         "standard": REQ_VERSION, "kb": kb["version"], "timebox_min": int(c.P["timebox_min"]),
         "reviews": {k: {f: v.get(f) for f in ("grade", "rationale", "issues", "self_grade_inflated", "kb_misuse")}
                     for k, v in reviews.items() if v},
         "stages": stage_stats(c)}
    util.jsave(c.out / "grade.json", g)
    return g


def _review_lessons(c: Ctx, grade: dict, kb: dict) -> dict:
    """Apply the isolation rule to every harvested lesson and render the accepted ones as candidate cards."""
    src = c.box("harvest") / "outputs"
    lessons, why = AR.load_json(src / "lessons.json")
    cand = c.out / "kb_candidates"
    shutil.rmtree(cand, ignore_errors=True)
    if why or AR.check_lessons(lessons):
        return {"total": 0, "accepted": 0, "rejected": [], "note": why or "lessons.json 无效"}
    _copy(src / "lessons.json", c.out / "lessons.json")
    _copy(src / "code", cand / "code")
    target = AR.read_text(c.frozen / "target.md") or ""
    meta, _ = AR.load_json(c.frozen / "meta.json")
    target += "".join(f"\n{t}" for t in ((meta or {}).get("targets") or [] if isinstance(meta, dict) else []))
    forbidden, contexts = AK.target_numbers(target, c.pid), AK.target_contexts(target, c.pid)
    existing = {p.stem for p in (c.snap / "kb" / "cards").glob("*.md")}
    tags = [t for t in lessons.get("tags") or [] if isinstance(t, str)]
    review, cards = [], {}
    for n, lesson in enumerate(lessons["lessons"], 1):
        bad = AK.lesson_problems(lesson, forbidden, c.pid, contexts)
        if lesson.get("type") not in AR.LESSON_TYPES:
            bad.append(f"type 不在 {'|'.join(AR.LESSON_TYPES)} 之内")
        slug = AK.lesson_card(lesson, tags, existing)
        review.append({"n": n, "accepted": not bad, "card": slug, "reasons": bad,
                       "statement": str(lesson.get("statement") or "")[:120]})
        if not bad:
            cards.setdefault(slug, []).append(
                AK.render_item(c.pid, n, lesson, grade=grade["grade"], kb_version=kb["version"], rating=_rating(grade)))
    for slug, blocks in cards.items():
        util.write_text(cand / "cards" / f"{slug}.md", f"# 候选条目 → cards/{slug}.md（来自 repro/{c.pid}）\n\n" + "\n".join(blocks))
    util.jsave(cand / "review.json", {"id": c.pid, "rule": "隔离规则：经验里不得出现本论文预注册目标的数值（含舍入、百分数写法；普通小数目连同单位或上下文）",
                                      "lessons": review})
    return {"total": len(review), "accepted": sum(r["accepted"] for r in review),
            "rejected": [{"n": r["n"], "reasons": r["reasons"]} for r in review if not r["accepted"]]}


def _rating(grade: dict) -> str:
    """How a card names the grade of its source. "Consensus" only when both graders gave a valid grade."""
    if grade["complete"]:
        text = f"共识评级 {grade['consensus']}"
    else:
        text = "评级不全：" + "、".join(f"{k} {v}" for k, v in grade["grades"].items() if v)
    regrade = (grade.get("user_regrade") or {}).get("grade")
    return text + (f"，用户改判 {regrade}" if regrade else "")


def _merge(c: Ctx, grade: dict, kb: dict) -> dict:
    lessons, _ = AR.load_json(c.out / "lessons.json")
    review, _ = AR.load_json(c.out / "kb_candidates" / "review.json")
    dst = Path(c.run.outputs.get("kb") or (c.domain or c.root / "domain") / "kb")
    if not isinstance(lessons, dict) or not isinstance(review, dict):
        # nothing harvested: the knowledge base must still exist as a valid (possibly empty) one
        return AK.merge(dst, c.pid, {"lessons": [], "tags": []}, [], grade=grade["grade"], kb_version=kb["version"],
                        ledger_row=None, write_text=util.write_text, today=util.now()[:10])
    res, _ = AR.load_json(c.out / "result.json")
    use = (res or {}).get("kb_usage") if isinstance(res, dict) else None
    use = use if isinstance(use, dict) else {}
    # the ledger takes the consensus from the grade files, never from the harvester's hint, and records one only
    # when both graders gave a valid grade: a single grade is kept in "grades", not passed off as a consensus
    row = {"id": c.pid, "kb": kb["version"], "tags": lessons.get("tags") or [],
           "wall": (res or {}).get("wall_minutes"), "consensus": grade["consensus"] if grade["complete"] else None,
           "user_regrade": (grade.get("user_regrade") or {}).get("grade"), "grades": grade["grades"],
           "invalid_grades": grade["invalid"], "cards": use.get("cards") or [], "lib": use.get("lib") or [],
           "helpful": use.get("helpful") or [], "wrong": use.get("wrong") or [], "missing": use.get("missing") or "",
           "n_lessons": len(lessons["lessons"])}
    return AK.merge(dst, c.pid, lessons, review["lessons"], grade=grade["grade"], kb_version=kb["version"],
                    ledger_row=row, write_text=util.write_text, today=util.now()[:10], rating=_rating(grade))


# ---------------------------------------------------------------- the capability

def run(run) -> dict:
    c = Ctx(run)
    P = c.P
    paper = run.step("prep", lambda: _prep(c))
    kb = run.step("kb.snapshot", lambda: _snapshot(c))
    c.map = _mapping(c, paper, kb)
    c.out.mkdir(parents=True, exist_ok=True)

    # 1. target: an existing target is frozen and never rewritten - but only a real pre-registration is adopted
    def adopt():
        if not any((c.out / n).exists() or (c.out / n).is_symlink() for n in FROZEN):
            return False
        bad = AR.check_frozen_target(c.out)
        if bad:
            raise StepFailed(
                f"{c.pid}：{util.rel(c.out, c.root)} 里已有 target.md 或 meta.json，但不是一份完整的预注册目标（"
                + "；".join(bad) + "）。程序不会把它当作冻结的目标，也不会覆盖它：请补全（target.md 写明 T1… 各条目标和判据，"
                "meta.json 含 tags、targets、feasibility，替代复现写 substitute），或把这两个文件移走后重新运行")
        return True
    frozen = run.step("target.frozen", adopt)
    try:
        if not frozen:
            c.status("target")
            _stage(c, "target")

            def freeze():
                src = c.box("target") / "outputs"
                _copy(src / "meta.json", c.out / "meta.json")
                _copy(src / "target.md", c.out / "target.md")
                return True
            run.step("target.freeze", freeze)
        c.sha = {"target.md": run.step("target.sha", lambda: AR.sha256(c.out / "target.md")),
                 "meta.json": run.step("meta.sha", lambda: AR.sha256(c.out / "meta.json"))}
        _held(c)

        # 2. repro
        c.status("repro")
        _stage(c, "repro")
    except Closed as e:
        c.status("not_reproduced", why=str(e), stages=stage_stats(c))
        raise
    _held(c)  # before anything is graded: a target changed while the executor ran must not reach the graders
    if not _box_target_ok(c, "repro"):
        raise StepFailed(f"{c.pid}：执行方工作目录里的目标副本（{util.rel(c.box('repro') / 'inputs', c.root)}）与冻结的目标不一致，"
                         f"这次复现不能算是按预注册目标做的；要重做，先删除 {util.rel(c.box('repro'), c.root)}")
    rep = c.box("repro") / "outputs"
    manifest = run.step("repro.manifest", lambda: util.sha256_tree(rep))
    # the executor's deliverables move to repro/<id>/; names this module owns are never taken from the agent
    run.step("repro.promote", lambda: _copy(rep, c.out, skip=("__pycache__", ".git") + OWNED))

    # 3. two graders, separate sessions and directories, in parallel
    c.status("grading")

    def grade(lens):
        try:
            _stage(c, lens)
        except Closed as e:
            run.log(f"{c.pid}: {lens} has no valid grade ({e})"[:300])
    run.parallel([lambda l=l: grade(l) for l in AR.LENSES])
    if util.sha256_tree(rep) != manifest:
        raise StepFailed(f"{c.pid}：复现产物在评审期间被改动（评审只许读副本）；请检查 {util.rel(rep, c.root)}")
    _held(c)
    g = _write_grade(c, kb, bool(paper.get("images")))

    # 4. harvest: its failure costs the lessons, not the reproduction
    c.status("harvest")
    try:
        _stage(c, "harvest")
    except Closed as e:
        run.log(f"{c.pid}: no lessons ({e})"[:300])
    _held(c)
    lessons = _review_lessons(c, g, kb)
    merged = _merge(c, g, kb) if P.get("harvest") else None
    g = _write_grade(c, kb, bool(paper.get("images")))  # again, so "stages" includes harvest
    summary = {"paper_id": c.pid, "grade": g["grade"], "consensus": g["consensus"], "complete": g["complete"],
               "grades": g["grades"], "self_grade": g["self_grade"], "flags": g["flags"],
               "lessons": lessons, "kb": merged, "out": util.rel(c.out, c.root)}
    c.status("done", **{k: summary[k] for k in ("grade", "complete", "grades", "flags")})
    return summary
