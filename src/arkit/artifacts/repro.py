"""Artifact kind `repro`: one reproduced paper under repro/<paper_id>/.

Also the single home of the file validators and of the consensus rule, so that the capability and
`arkit check repro <dir>` can never disagree about what a valid grade is.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

DESC_ZH = ("一篇论文的数值复现：预注册目标 target.md（先于任何计算冻结）、复现产物 README.md / result.json / "
           "code/ / out/ / figs/、两位独立评审 grades/、共识评级 grade.json（取较低者）、候选经验 lessons.json")

GRADES = ("A", "B", "C", "D")
SCORE = {"A": 4, "B": 3, "C": 2, "D": 1}
LENSES = ("audit", "skeptic")
TARGET_STATUS = ("reproduced", "partial", "failed")
LESSON_TYPES = ("method", "param_default", "solver", "pitfall", "process", "env", "grading")
# Shells that pipe through a legacy code page turn non-ASCII text into runs of "?" or U+FFFD.
MOJIBAKE = re.compile(r"\?{4,}|\ufffd")
MIN_BYTES = 20


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_text(path: Path) -> str | None:
    """A deliverable counts only as a regular, non-trivial file: a symlink or a stub is 'missing'."""
    p = Path(path)
    try:
        if p.is_symlink() or not p.is_file() or p.stat().st_size < MIN_BYTES:
            return None
        # utf-8-sig: some agents write a BOM although told not to
        return p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def load_json(path: Path) -> tuple[object | None, str]:
    """(object, "") or (None, reason). A truncated or garbled file is invalid, never guessed at."""
    text = read_text(path)
    name = Path(path).name
    if text is None:
        return None, f"{name} 缺失或不足 {MIN_BYTES} 字节"
    if MOJIBAKE.search(text):
        return None, f"{name} 含乱码（连续问号或替换字符）"
    try:
        return json.loads(text), ""
    except ValueError as e:
        return None, f"{name} 不是合法 JSON：{e}"


def letter(value) -> str | None:
    return value if isinstance(value, str) and value in GRADES else None


def check_text(path: Path) -> list[str]:
    text = read_text(path)
    name = Path(path).name
    if text is None:
        return [f"{name} 缺失或不足 {MIN_BYTES} 字节"]
    return [f"{name} 含乱码（连续问号或替换字符）"] if MOJIBAKE.search(text) else []


def check_meta(d) -> list[str]:
    if not isinstance(d, dict):
        return ["meta.json 不是对象"]
    out = []
    if not isinstance(d.get("tags"), list):
        out.append("meta.json 缺 tags 列表")
    if not isinstance(d.get("targets"), list) or not d.get("targets"):
        out.append("meta.json 缺 targets 列表")
    if letter(d.get("feasibility")) is None:
        out.append("meta.json 的 feasibility 必须是 A/B/C/D 一个字母")
    return out


TARGET_ID = re.compile(r"(?<![A-Za-z0-9_])T\d+(?![A-Za-z0-9_])")
CRITERION = re.compile(r"判据|判定|criteri|[AB]\s*级|(?:grade|level)\s*[AB]\b", re.I)


def check_target(text: str | None, meta) -> list[str]:
    """Is this a pre-registration and not a placeholder: at least one T<n> entry, a criterion, and every T<n>
    that meta.json names."""
    text = text or ""
    out = []
    if not TARGET_ID.search(text):
        out.append("target.md 里没有任何目标条目（T1、T2…）")
    if not CRITERION.search(text):
        out.append("target.md 里没有判据（每条目标要写明可量化的 A/B 级判据）")
    named = []
    for t in (meta.get("targets") if isinstance(meta, dict) else None) or []:
        m = TARGET_ID.search(str(t.get("id") or "") if isinstance(t, dict) else str(t))
        if m and m.group(0) not in named:
            named.append(m.group(0))
    lack = [i for i in named if i not in TARGET_ID.findall(text)]
    if lack:
        out.append(f"meta.json 列出的目标 {'、'.join(lack)} 在 target.md 里找不到")
    return out


def check_frozen_target(root: Path) -> list[str]:
    """target.md + meta.json of one paper, as a pair: neither is a valid pre-registration without the other."""
    root = Path(root)
    out = check_text(root / "target.md")
    meta, why = load_json(root / "meta.json")
    out += [why] if why else check_meta(meta)
    return out or check_target(read_text(root / "target.md"), meta)


def load_regrade(root: Path) -> tuple[dict | None, str]:
    """The user's regrade.json: (None, "") when there is none, (None, reason) when it is there but unusable.
    The user's file is the only source of a regrade; what grade.json says about it is a copy."""
    p = Path(root) / "regrade.json"
    if not p.exists():
        return None, ""
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        return None, f"regrade.json 不是合法 JSON：{e}"
    if not isinstance(d, dict) or letter(d.get("grade")) is None:
        return None, 'regrade.json 须形如 {"grade": "C", "reason": "..."}，grade 是 A/B/C/D 一个字母'
    return d, ""


def check_result(d) -> list[str]:
    if not isinstance(d, dict):
        return ["result.json 不是对象"]
    out = []
    if letter(d.get("grade")) is None:
        out.append("result.json 的 grade 必须是 A/B/C/D 一个字母")
    ts = d.get("targets")
    if not isinstance(ts, list) or not ts:
        out.append("result.json 缺 targets 列表")
    else:
        for t in ts:
            if not isinstance(t, dict) or t.get("status") not in TARGET_STATUS:
                out.append("result.json 的 targets[].status 只能是 reproduced / partial / failed")
                break
    return out


def check_review(d) -> list[str]:
    """One grader's grade.json."""
    if not isinstance(d, dict):
        return ["grade.json 不是对象"]
    out = []
    if letter(d.get("grade")) is None:
        out.append("grade.json 的 grade 必须是 A/B/C/D 一个字母")
    if not str(d.get("rationale") or "").strip():
        out.append("grade.json 缺 rationale")
    return out


def check_lessons(d) -> list[str]:
    if not isinstance(d, dict):
        return ["lessons.json 不是对象"]
    ls = d.get("lessons")
    if not isinstance(ls, list):
        return ["lessons.json 缺 lessons 列表"]
    return ["lessons.json 的 lessons 每一项必须是对象"] if any(not isinstance(x, dict) for x in ls) else []


def consensus(grades: dict, *, substitute: bool = False, regrade: dict | None = None) -> dict:
    """The lower of the valid grades; decided here, never by an agent.

    `complete` only when both lenses delivered a valid grade: a refused or broken review leaves the
    remaining grade standing but marked incomplete. A substitute reproduction (private data or hardware
    replaced by public data or simulation) is capped at B. A user regrade overrides everything.
    """
    valid = {k: letter(grades.get(k)) for k in LENSES}
    got = [g for g in valid.values() if g]
    cons = min(got, key=SCORE.__getitem__) if got else None
    caps = []
    if cons == "A" and substitute:
        cons, caps = "B", ["替代复现最高 B"]
    out = {"consensus": cons, "grade": cons, "grades": valid, "complete": len(got) == len(LENSES),
           "status": "graded" if len(got) == len(LENSES) else "incomplete" if got else "ungraded",
           "invalid": [k for k in LENSES if not valid[k]], "caps": caps, "user_regrade": None}
    if regrade and letter(regrade.get("grade")):
        out["user_regrade"] = {"grade": regrade["grade"], "reason": str(regrade.get("reason") or "")}
        out["grade"] = regrade["grade"]
    return out


def check(path: Path, project=None) -> list[str]:
    root = Path(path)
    if not root.is_dir():
        return [f"目录不存在：{root}"]
    out = []
    out += check_frozen_target(root)
    out += check_text(root / "README.md")
    res, why = load_json(root / "result.json")
    out += [why] if why else check_result(res)
    g, why = load_json(root / "grade.json")
    if why:
        return out + [why]
    if not isinstance(g, dict) or letter(g.get("grade")) is None:
        return out + ["grade.json 的 grade 必须是 A/B/C/D 一个字母"]
    # Recompute from the graders' own files: grade.json must be what the rule gives, not what someone typed.
    seen = {}
    for lens in LENSES:
        f = root / "grades" / f"{lens}.json"
        if f.exists():
            d, bad = load_json(f)
            seen[lens] = None if bad or check_review(d) else d["grade"]
    # A regrade counts only when the user's own regrade.json is there: a user_regrade typed into grade.json
    # would otherwise let any grade pass the recomputation below.
    regrade, bad = load_regrade(root)
    if bad:
        out.append(bad)
    said = g.get("user_regrade")
    if said and (regrade is None or not isinstance(said, dict) or said.get("grade") != regrade["grade"]):
        out.append("grade.json 里的 user_regrade 没有对应的 regrade.json（人工改判只认 regrade.json，改完重新运行）")
    if seen:
        meta, _ = load_json(root / "meta.json")
        want = consensus(seen, substitute=bool(isinstance(meta, dict) and meta.get("substitute")), regrade=regrade)
        if want["grade"] != g["grade"]:
            out.append(f"grade.json 的评级 {g['grade']} 与两份评审按“取较低者”算出的 {want['grade']} 不一致")
        if bool(g.get("complete")) != want["complete"]:
            out.append("grade.json 的 complete 与评审文件数不符")
    else:
        out.append("缺 grades/audit.json 与 grades/skeptic.json（没有评审文件）")
    frozen = g.get("target_sha256")
    if frozen and (root / "target.md").is_file() and sha256(root / "target.md") != frozen:
        out.append("target.md 在冻结之后被改动（与 grade.json 记录的哈希不符）")
    frozen = g.get("meta_sha256")
    if frozen and (root / "meta.json").is_file() and sha256(root / "meta.json") != frozen:
        out.append("meta.json 在冻结之后被改动（与 grade.json 记录的哈希不符）")
    if (root / "lessons.json").exists():
        d, bad = load_json(root / "lessons.json")
        out += [bad] if bad else check_lessons(d)
    return out
