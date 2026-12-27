"""Artifact kind `kb`: the domain knowledge base under domain/kb/ (INDEX.md + cards/*.md).

Holds the item format, the isolation rule (methods and engineering experience only, never a paper's target
numbers or expected answers) and the merge of harvested lessons, so that `arkit check kb` and the `repro`
capability apply the same rule.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

DESC_ZH = ("领域知识库：INDEX.md（标签词表、卡片清单）与 cards/*.md（方法卡，每条经验带结论、适用条件、证据、强度、"
           "反例和来源）。只记方法和工程经验，不记任何论文的目标数值")

MOJIBAKE = re.compile(r"\?{4,}|\ufffd")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,60}")
ITEM = re.compile(r"<!-- arkit:item (?P<paper>[^#\s]+)#(?P<n>\d+) -->")
FIELDS = ("结论", "适用条件", "证据", "强度", "反例与失效情形", "来源")
PENDING = "## 待验证"
VOCAB_HEAD = re.compile(r"词表|标签|vocabular|\btags?\b", re.I)
SKIP_DIRS = ("inbox", "candidates", "__pycache__", ".git")

# A number starts at a non-identifier position, so T1, p.9 and v2 are not numbers; a unit may follow (3.5km).
# ".42" and "0,42" (decimal comma) are numbers too.
_NUM = re.compile(r"(?<![A-Za-z0-9_.])(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}")
_PATHISH = re.compile(r"[\w./\\-]+\.(?:py|json|md|csv|png|txt|npz|log|sh)\b")
_TID = re.compile(r"(?<![A-Za-z0-9_])T\d+(?![A-Za-z0-9_])")
# a tolerance ("within 10%") is a rule of the comparison, not a result: lessons may repeat it
_TOL = re.compile(r"偏差|容差|容许|允许|误差限|不超过|以内|之内|tolerance|within|±", re.I)
_CJK = re.compile(r"[\u3400-\u9fff]")
_AFTER = re.compile(r"\s{0,2}(?:([%％‰°])|([A-Za-zμµΩ]+(?:/[A-Za-z]+)?)|([\u3400-\u9fff]))")
_BEFORE = re.compile(r"(?:([\u3400-\u9fff]{2})|(?<![A-Za-z])([A-Za-z]+))[\s:：=≈~约为是的到至共有]*$")


def _readings(tok: str) -> list[str]:
    """Plain decimal strings a number token may stand for. "1,234" is read both as 1234 and as 1.234 because
    the text does not say which; "1,2,3" is three numbers."""
    m = re.fullmatch(r"([^eE]+)([eE][-+]?\d+)?", tok)
    mant, exp = m.group(1), m.group(2) or ""
    if "," not in mant:
        return [mant + exp]
    out = []
    head, *rest = mant.split(".")[0].split(",")
    frac = "." + mant.split(".")[1] if "." in mant else ""
    if all(len(g) == 3 for g in rest) and len(head) <= 3:
        out.append(head + "".join(rest) + frac + exp)
    if len(rest) == 1 and not frac:
        out.append(f"{head}.{rest[0]}{exp}")
    return out or [g + exp for g in [head, *rest[:-1], rest[-1] + frac]]


def _canon(tok: str) -> str | None:
    try:
        return f"{float(tok.replace(',', '')):.10g}"
    except ValueError:
        return None


def _sig(tok: str) -> int:
    """Significant digits as written; the trailing zeros of an integer do not count (150 may be 1.5e2)."""
    mant = re.split(r"[eE]", tok)[0]
    digits = mant.replace(".", "").lstrip("0")
    return len(digits) if "." in mant else len(digits.rstrip("0"))


def _year(tok: str) -> bool:
    return tok.isdigit() and 1900 <= int(tok) <= 2100


def _distinctive(tok: str) -> bool:
    """Would this number identify a result on its own? 6.22 and 1234 do; 3, 10, 85 and 2011 (a year) do not."""
    mant = re.split(r"[eE]", tok.replace(",", ""))[0]
    sig = len(mant.replace(".", "").lstrip("0"))
    if "." in mant:
        return sig >= 2
    return sig >= 3 and not 1900 <= int(mant) <= 2100


def _clean(text: str, drop: tuple[str, ...] = ()) -> str:
    for d in drop:
        if d:
            text = text.replace(d, " ")
    return _PATHISH.sub(" ", _DATE.sub(" ", text))


def numbers(text: str, drop: tuple[str, ...] = ()) -> set[str]:
    return {c for t in _NUM.findall(_clean(text, drop)) for r in _readings(t) if (c := _canon(r))}


def target_numbers(target_text: str, paper_id: str = "") -> set[str]:
    """The numbers of a frozen target that no knowledge-base entry may repeat, in any rounding."""
    return {c for t in _NUM.findall(_clean(target_text, (paper_id,))) for r in _readings(t)
            if _distinctive(r) and (c := _canon(r))}


def _context(text: str, m: re.Match) -> list[tuple[str, str]]:
    """What a number is a number of: the unit or word right after it, the word right before it."""
    out = []
    a = _AFTER.match(text, m.end())
    if a:
        out.append(("after", a.group(1) or a.group(2) or a.group(3)))
    b = _BEFORE.search(text[max(0, m.start() - 16):m.start()])
    if b:
        out.append(("before", b.group(1) or b.group(2)))
    return out


def _target_lines(text: str) -> str:
    """The lines that state targets: those naming a T<n> and those under a T<n> heading. A target that names no
    T<n> anywhere is taken whole."""
    if not _TID.search(text):
        return text
    out, on = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            on = bool(_TID.search(line))
        if on or _TID.search(line):
            out.append(line)
    return "\n".join(out)


def target_contexts(target_text: str, paper_id: str = "") -> set[tuple[str, str, str]]:
    """Target values too plain to forbid outright ("31 of 34 converged, 85 s, 91%") are forbidden together with
    their unit or the word before them: (value, "after"|"before", word). One-digit integers are left out."""
    out = set()
    for line in _target_lines(_clean(target_text, (paper_id,))).splitlines():
        for m in _NUM.finditer(line):
            for r in _readings(m.group(0)):
                mant = re.split(r"[eE]", r)[0]
                if _distinctive(r) or _year(r) or (len(mant) < 2 and "." not in mant) or not (c := _canon(r)):
                    continue
                if _TOL.search(line[max(0, m.start() - 14):m.start()]):
                    continue
                out |= {(c, side, word) for side, word in _context(line, m)}
    return out


def leaks(text: str, forbidden: set[str], contexts=(), drop: tuple[str, ...] = ()) -> list[str]:
    """Target values that `text` gives away. A value counts as repeated when the text has a number of at least
    two significant digits that agrees with it to min(3, digits written) significant digits, also as a percentage
    or fraction (x100, /100); plain values count when they come with the same unit or leading word."""
    text = _clean(text, drop)
    targets = [(t, Decimal(t), _sig(t)) for t in forbidden]
    contexts = set(contexts)
    hit = set()
    for m in _NUM.finditer(text):
        for r in _readings(m.group(0)):
            try:
                x = Decimal(r)
            except InvalidOperation:
                continue
            c = _canon(r)
            hit |= {f"{c}（连同“{w}”）" for side, w in _context(text, m) if (c, side, w) in contexts}
            sx = _sig(r)
            if sx < 2 or _year(r) or not x.is_finite():
                continue
            for name, t, st in targets:
                if t == 0:
                    continue
                half = Decimal(5).scaleb(t.adjusted() - min(3, sx, st))  # half a unit of the last digit compared
                if any(abs(x * k - t) <= half for k in (1, 100, Decimal("0.01"))):
                    hit.add(name)
    return sorted(hit)


def lesson_text(lesson: dict) -> str:
    return "\n".join(str(lesson.get(k) or "") for k in ("statement", "conditions", "evidence", "counter"))


def lesson_problems(lesson: dict, forbidden: set[str], paper_id: str = "", contexts=()) -> list[str]:
    """Why a harvested lesson may not enter the knowledge base (empty = accepted)."""
    out = []
    if not str(lesson.get("statement") or "").strip():
        out.append("缺 statement")
    if not str(lesson.get("evidence") or "").strip():
        out.append("缺 evidence（只收有文件或日志为证的经验）")
    text = lesson_text(lesson)
    if MOJIBAKE.search(text):
        out.append("含乱码")
    hit = leaks(text, forbidden, contexts, (paper_id,))
    if hit:
        out.append("隔离规则：含本论文预注册目标里的数值（含舍入、百分数写法，或与单位、上下文同时出现）" + "、".join(hit))
    return out


def slug_of(text: str, default: str = "unsorted") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:60]
    return s if SLUG.fullmatch(s) else default


def lesson_card(lesson: dict, tags: list, cards: set[str]) -> str:
    """Which card a lesson belongs to: the one it confirms or contradicts, else the one the harvester named,
    else one per first tag. Deterministic, so a re-run files every lesson in the same place."""
    rel = str(lesson.get("relation") or "")
    if ":" in rel:
        s = slug_of(rel.split(":", 1)[1].split("#")[0].split("/")[-1], "")
        if s in cards:
            return s
    s = slug_of(lesson.get("card"), "")
    if s:
        return s
    for t in tags or []:
        s = slug_of(str(t).removeprefix("new:"), "")
        if s:
            return s
    return "unsorted"


def render_item(paper_id: str, n: int, lesson: dict, *, grade: str | None, kb_version: str,
                rating: str | None = None) -> str:
    """`rating` is the wording for the source line; only a grade both graders gave may be called a consensus."""
    one = lambda s: " ".join(str(s or "").split()) or "无"
    rel = one(lesson.get("relation") or "new")
    # one paper is one observation; "verified" needs two reproductions and no grader refuting it
    strength = "有争议（本条否定已有条目，两种做法都要跑）" if rel.startswith("contradicts") else "单次观察"
    head = one(lesson.get("statement"))[:40]
    return "\n".join([
        f"**条目 {paper_id}#{n}：{head}** <!-- arkit:item {paper_id}#{n} -->",
        f"- 结论：{one(lesson.get('statement'))}",
        f"- 适用条件：{one(lesson.get('conditions'))}",
        f"- 证据：repro/{paper_id}：{one(lesson.get('evidence'))}",
        f"- 强度：{strength}",
        f"- 反例与失效情形：{one(lesson.get('counter'))}",
        f"- 来源：repro/{paper_id}（{rating or '共识评级 ' + (grade or '无')}；类型 {one(lesson.get('type'))}；关系 {rel}；"
        f"复现时所用知识库 {kb_version}）",
    ]) + "\n"


def card_skeleton(slug: str, tags: list) -> str:
    return (f"# {slug}\n\n"
            f"> 标签：{'、'.join(str(t) for t in tags) or '（待补）'}\n"
            "> 隔离：本卡只有方法和工程经验，没有任何论文的目标数值。知识库是经验不是答案，与原文冲突以原文为准。\n\n"
            "## 1. 适用场景（怎么认出需要这张卡）\n\n（待整理）\n\n"
            "## 2. 标准做法\n\n（待整理：一条经验在 ≥2 篇复现中成立、且没有被评审否定，才能从“待验证”移到这里并标“已验证（n 篇）”）\n\n"
            f"{PENDING}\n\n## 版本\n\n")


INDEX_SKELETON = ("# 复现知识库索引\n\n"
                  "> 隔离：本库只有方法和工程经验，没有任何论文的目标数值。写目标的智能体只读标签词表，评审不读本库。\n\n"
                  "## 1. 怎么用\n\n"
                  "1. 按预注册目标里的标签查到对应的方法卡，读完再动手。\n"
                  "2. 用条目时看“强度”：`已验证` 可直接照做；`单次观察` 当起点，要自行核验；`有争议` 两种做法都跑。\n"
                  "3. 在 result.json 的 kb_usage 里写明读了哪些卡、哪些条目有用或有误、缺什么。\n\n"
                  "## 2. 标签词表（标签 → 方法卡）\n\n"
                  "## 3. 方法卡\n\n"
                  "## 版本\n\n")


def _insert(text: str, heading: str, block: str) -> str:
    """Append block at the end of the section `heading` (created at the end of the file when absent)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == heading or line.strip().startswith(heading + " "):
            j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ")), len(lines))
            while j > i + 1 and not lines[j - 1].strip():
                j -= 1
            return "\n".join(lines[:j] + ["", block.rstrip("\n"), ""] + lines[j:]).rstrip("\n") + "\n"
    return text.rstrip("\n") + f"\n\n{heading}\n\n{block.rstrip(chr(10))}\n"


def vocabulary(index_text: str) -> str:
    """Only the tag sections of INDEX.md: all a target writer may see of the knowledge base."""
    out, keep = [], False
    for line in index_text.splitlines():
        if line.startswith("## "):
            keep = bool(VOCAB_HEAD.search(line))
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def version(index_text: str) -> str:
    m = re.search(r"\bkb-v\d+\b", index_text)
    return m.group(0) if m else "kb-v0"


def merge(kb: Path, paper_id: str, lessons: dict, review: list[dict], *, grade: str | None, kb_version: str,
          ledger_row: dict | None, write_text, today: str, rating: str | None = None) -> dict:
    """Merge the accepted lessons of one paper into the live knowledge base. Idempotent: an item already
    present (same paper and lesson number) is left alone, so an interrupted merge can simply run again."""
    kb = Path(kb)
    (kb / "cards").mkdir(parents=True, exist_ok=True)
    tags = [t for t in (lessons.get("tags") or []) if isinstance(t, str)]
    index_path = kb / "INDEX.md"
    index = index_path.read_text(encoding="utf-8-sig") if index_path.is_file() else INDEX_SKELETON
    added, touched, new_cards = 0, [], []
    for r in review:
        if not r.get("accepted"):
            continue
        lesson = lessons["lessons"][r["n"] - 1]
        slug = r["card"]
        path = kb / "cards" / f"{slug}.md"
        if path.is_file():
            text = path.read_text(encoding="utf-8-sig")
        else:
            text = card_skeleton(slug, tags)
            new_cards.append(slug)
        if f"<!-- arkit:item {paper_id}#{r['n']} -->" in text and path.is_file():
            continue
        text = _insert(text, PENDING, render_item(paper_id, r["n"], lesson, grade=grade, kb_version=kb_version,
                                                    rating=rating))
        write_text(path, text)
        added += 1
        if slug not in touched:
            touched.append(slug)
    for slug in touched:
        if f"cards/{slug}" not in index:
            index = _insert(index, "## 3. 方法卡" if "## 3. 方法卡" in index else "## 新增卡片（待整理）",
                            f"- `cards/{slug}.md`：首批条目来自 repro/{paper_id}，适用场景待整理")
    known = vocabulary(index)
    for t in tags:
        t = t.removeprefix("new:")
        home = next((r["card"] for r in review if r.get("accepted")), None)
        if home and slug_of(t, "") and not re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", known):
            index = _insert(index, "## 新增标签（待整理）", f"- {t} → `cards/{home}.md`（来自 repro/{paper_id}）")
            known += "\n" + t
    if added:
        index = _insert(index, "## 版本", f"- {today}：并入 repro/{paper_id} 的 {added} 条经验（{'、'.join(touched)}），均为待验证")
        log = kb / "CHANGELOG.md"
        old = log.read_text(encoding="utf-8-sig") if log.is_file() else "# 知识库变更记录\n"
        write_text(log, old.rstrip("\n") + f"\n- {today} repro/{paper_id}：新增 {added} 条待验证经验，卡片 "
                   f"{'、'.join(touched)}；被隔离规则或格式拒收 {sum(1 for r in review if not r.get('accepted'))} 条\n")
    if added or not index_path.is_file():
        write_text(index_path, index)
    if ledger_row:
        # one row per paper, rewritten whole: the ledger is what tells whether the knowledge base helps
        led = kb / "ledger.jsonl"
        rows = []
        if led.is_file():
            for line in led.read_text(encoding="utf-8-sig").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("id") != paper_id:
                    rows.append(row)
        rows.append(ledger_row)
        write_text(led, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return {"added": added, "cards": touched, "new_cards": new_cards}


def items(card_text: str):
    """(paper_id, n, block) for every merged item of a card."""
    marks = list(ITEM.finditer(card_text))
    for m in marks:
        start = card_text.rfind("\n", 0, m.start()) + 1
        tail = card_text[m.end():]
        stop = re.search(r"\n(?=\*\*条目 |## )", tail)
        yield m["paper"], int(m["n"]), card_text[start:m.end() + (stop.start() if stop else len(tail))]


def check(path: Path, project=None) -> list[str]:
    kb = Path(path)
    if not (kb / "INDEX.md").is_file():
        return [f"缺 INDEX.md：{kb}"]
    if not (kb / "cards").is_dir():
        return [f"缺 cards/ 目录：{kb}"]
    out = []
    index = (kb / "INDEX.md").read_text(encoding="utf-8-sig", errors="replace")
    if MOJIBAKE.search(index):
        out.append("INDEX.md 含乱码")
    if not index.strip():
        out.append("INDEX.md 是空的")
    elif not vocabulary(index):
        out.append("INDEX.md 没有标签词表一节（标题含“标签”或“词表”的二级标题；写目标的智能体只读这一节）")
    cards = sorted((kb / "cards").glob("*.md"))
    if not cards:
        out.append("cards/ 里没有任何方法卡（*.md）")
    root = Path(getattr(project, "root", "")) if project is not None else None
    forbidden: dict[str, tuple] = {}
    for card in cards:
        text = card.read_text(encoding="utf-8-sig", errors="replace")
        if not text.strip():
            out.append(f"cards/{card.name} 是空文件")
        if MOJIBAKE.search(text):
            out.append(f"cards/{card.name} 含乱码")
        for paper, n, block in items(text):
            lack = [f for f in FIELDS if f"- {f}：" not in block]
            if lack:
                out.append(f"cards/{card.name} 条目 {paper}#{n} 缺字段：{'、'.join(lack)}")
            if root is None:
                continue
            if paper not in forbidden:
                t = root / "repro" / paper / "target.md"
                tt = t.read_text(encoding="utf-8-sig", errors="replace") if t.is_file() else ""
                forbidden[paper] = (target_numbers(tt, paper), target_contexts(tt, paper))
            # the "来源" line is written by the program (grade, kb version), not by the harvester
            body = "\n".join(l for l in block.splitlines() if not l.startswith("- 来源："))
            hit = leaks(body, *forbidden[paper], (paper,))
            if hit:
                out.append(f"cards/{card.name} 条目 {paper}#{n} 违反隔离规则：含该论文目标数值 {'、'.join(hit)}")
    return out
