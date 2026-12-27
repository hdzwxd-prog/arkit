"""The paper directory: what the domain pack gives it, how it is laid out, the slots of its instruction and role files."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from arkit import caps, util
from arkit.compute import rule_text

from . import tools as T

HERE = Path(__file__).resolve().parent
NOCORPUS = (" No corpus of real papers is installed in this project: wherever a role file or a task asks you to open, choose or count in real papers, "
            "work from `guides/profile.md` (or `profile.md`) and from what you know of the journal, leave lists of real papers empty, "
            "and never invent a paper id, a page or a quotation.")
LEXICON = (" `guides/lexicon/` holds, by function (opening an introduction, stating a contribution, presenting a model, an algorithm, results; "
           "tense, cohesion, hedging, collocations), how the journal's papers phrase things: sentence patterns with the content removed. "
           "Consult the file for what you are writing; a pattern shows a form, it is never a sentence to copy.")
PATTERNS = " `guides/patterns.json` groups the journal's papers by how they are built, with representative papers to open."
TIMES = {1: "once", 2: "twice"}


def py_cmd() -> str:
    """How an agent starts the tools: the interpreter this orchestrator runs in (it has the packages the tools need)."""
    p = Path(sys.executable).as_posix()
    return f'"{p}" -X utf8' if " " in p else f"{p} -X utf8"


def domain_info(project, journal: str = "") -> dict:
    """What the domain pack provides for writing. `degraded` lists, in Chinese, what is missing and what that costs."""
    dom = Path(project.domain)
    rows = util.jload(dom / "journals.json", []) or []
    rows = [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []
    row = next((r for r in rows if r["id"] == journal), None) if journal else (rows[0] if rows else None)
    if row is None:
        raise ValueError(f"领域包 {dom / 'journals.json'} 里没有期刊 {journal!r}" if journal else f"领域包 {dom / 'journals.json'} 里没有任何期刊")
    j = str(row["id"])
    own = util.jload(dom / "write.json", {}) or {}
    since = int(own.get("since") or 2013)
    info = {"journal": j, "journal_name": str(row.get("name") or j), "since": since, "corpus": None, "corpus_n": 0, "journal_n": 0,
            "profile": None, "blacklist": None, "lexicon": None, "patterns": None, "slots": dict(own.get("slots") or {}), "lint": dict(own.get("lint") or {}), "degraded": []}
    croot = dom / "corpus"
    if (croot / "index.json").is_file():
        try:
            idx = T.load("corpus").Corpus(croot).index()
        except (ValueError, OSError, AttributeError, TypeError):
            idx = []
        info.update(corpus=str(croot), corpus_n=len(idx), journal_n=sum(x["journal"] == j for x in idx))
    if not info["corpus_n"]:
        info["corpus"] = None
        info["degraded"].append("领域包没有真实论文语料（domain/corpus/index.json）：语料工具不可用，规划、审稿和通读都无法对照真实论文，只能凭期刊画像和模型自身的了解")
    elif info["journal_n"] < 3:
        info["degraded"].append(f"语料里目标期刊 {j} 的论文只有 {info['journal_n']} 篇（通读每人要三篇、文风统计要 15 篇以上）：对照会很弱")
    prof = dom / "profiles" / j
    if (prof / "profile.md").is_file():
        info["profile"] = str(prof / "profile.md")
        if (prof / "blacklist.json").is_file():
            info["blacklist"] = str(prof / "blacklist.json")
        if (prof / "lexicon").is_dir() and any((prof / "lexicon").glob("*.md")):
            info["lexicon"] = str(prof / "lexicon")
        if (prof / "patterns.json").is_file():
            info["patterns"] = str(prof / "patterns.json")
    else:
        info["degraded"].append(f"领域包没有期刊画像（domain/profiles/{j}/profile.md）：写作只有通用要求，不知道该刊的篇幅和写法统计")
    return info


def slots(project, info: dict, params: dict, entry: str) -> dict:
    """Values for every {{SLOT}} of the instruction, role and task texts."""
    s = {k: v for k, v in util.jload(HERE / "data" / "slots.json", {}).items() if not k.startswith("_")}
    s.update({k: str(v) for k, v in info["slots"].items()})
    if entry == "results" and "HOW_FOUND" not in info["slots"]:
        s["HOW_FOUND"] = s["HOW_FOUND_RESULTS"]
    n = int(params.get("content", 2))
    py = py_cmd()
    s.update(JOURNAL=info["journal"], JOURNAL_NAME=info["journal_name"], PY=py, SINCE=info["since"],
             CORPUS_N=info["corpus_n"], JOURNAL_N=info["journal_n"], CORPUS_NOTE="" if info["corpus"] else NOCORPUS,
             GUIDES_NOTE=(LEXICON if info.get("lexicon") else "") + (PATTERNS if info.get("patterns") else ""),
             CONTENT_ROUNDS=TIMES.get(n, f"{n} times"),
             COMPUTE_RULE=rule_text(project, arkit=f"{py} tools/far.py"))
    return s


def tool_config(info: dict) -> dict:
    import arkit
    return {"corpus": info["corpus"], "journal": info["journal"], "since": info["since"],
            "pythonpath": str(Path(arkit.__file__).resolve().parents[1])}


def copy_tools(dest: Path, info: dict, names=T.FILES, exclude=()) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.copy2(T.HERE / n, dest / n)
    util.jsave(dest / "config.json", tool_config(info))
    if exclude:
        util.write_text(dest / "exclude.txt", "\n".join(exclude) + "\n")


def _template(project, info: dict, dest: Path) -> str:
    """The LaTeX skeleton: the journal's own (domain pack or shipped family) through arkit.latex, else a plain article."""
    if dest.exists() and any(dest.iterdir()):
        return "kept"
    try:
        from arkit import latex
        latex.init_paper(info["journal"], dest, project)
        return "arkit.latex"
    except (ImportError, AttributeError, ValueError, OSError) as e:
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(HERE / "data" / "template", dest)
        m = dest / "main.tex"
        util.write_text(m, (util.read_text(m) or "").replace("{{JOURNAL_NAME}}", info["journal_name"]))
        return f"plain article ({type(e).__name__}: {e})"


def create(R: Path, project, info: dict, params: dict, entry: str, pid: str) -> dict:
    """Lay out papers/<name>/. Safe to call again after a break: what exists is kept, the tools and instructions are renewed."""
    R = Path(R)
    for d in ("plan", "theory", "results", "refs", "reviews", "guides", "build", "final"):
        (R / d).mkdir(parents=True, exist_ok=True)
    S = slots(project, info, params, entry)
    copy_tools(R / "tools", info)
    (R / "roles").mkdir(exist_ok=True)
    for f in sorted((HERE / "roles").glob("*.md")):
        util.write_text(R / "roles" / f.name, caps.render(util.read_text(f), S))
    caps.write_instructions(R, caps.render(util.read_text(HERE / "prompts" / "paper.md"), S))
    if info["profile"]:
        shutil.copy2(info["profile"], R / "guides" / "profile.md")
    else:
        util.write_text(R / "guides" / "profile.md", f"# {info['journal_name']}\n\nNo measured profile of this journal is installed in this project. "
                        "Follow the journal's author guidelines as far as you know them, and say in your reply where you had to guess.\n")
    if info["blacklist"]:
        shutil.copy2(info["blacklist"], R / "guides" / "blacklist.json")
    if info.get("lexicon"):                              # renewed whole: a file the pack no longer has does not linger
        shutil.rmtree(R / "guides" / "lexicon", ignore_errors=True)
        shutil.copytree(info["lexicon"], R / "guides" / "lexicon", ignore=shutil.ignore_patterns("_*", ".*"))
    if info.get("patterns"):
        shutil.copy2(info["patterns"], R / "guides" / "patterns.json")
    lint = {k: v for k, v in info["lint"].items() if k != "leak_extra"}
    if info["lint"].get("leak_extra"):
        lint["leak"] = list(lint.get("leak") or T.load("lint").DEFAULT["leak"]) + list(info["lint"]["leak_extra"])
    if lint:
        util.jsave(R / "guides" / "lint.json", lint)
    util.jsave(R / "job.json", {"pid": pid, "journal": info["journal"], "entry": entry})
    if not (R / "log.md").exists():
        util.write_text(R / "log.md", "")
    return {"template": _template(project, info, R / "paper"), "journal": info["journal"], "degraded": info["degraded"]}
