"""The documentation must agree with the tool: every plan the driver guide shows passes `plan check` against the
installed capability cards, statements about access, quota holds and the stand-in agent match what the code does,
and nothing from the source system's private vocabulary reaches the reader."""
import json
import re
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1]
for _m in ("arkit.plan", "arkit.project", "arkit.config", "arkit.caps"):
    pytest.importorskip(_m)

from arkit import plan, project  # noqa: E402

GUIDE = project.render_guide("demo", "zh")
USERS = (KIT / "docs" / "GUIDE_FOR_USERS.md").read_text(encoding="utf-8")
INSTALL = (KIT / "INSTALL.md").read_text(encoding="utf-8")
README_USER = ("我们用自己的程序在三个公开测试系统上比较了两种方法。主要结果：新方法的平均代价比基线低百分之四，"
               "数据在 data.csv，画图脚本是 plot.py，图是 fig1.png。已核实的结论：三个系统上的代价数值各重跑过两次，"
               "结果一致。尚未核实的结论：对更大规模系统的外推只是推测，没有计算支持。") * 2


def _section(n: int) -> str:
    m = re.search(rf"^## {n}\. .*?(?=^## {n + 1}\. |\Z)", GUIDE, re.S | re.M)
    assert m, f"guide has no section {n}"
    return m.group(0)


def example_plans() -> list[dict]:
    blocks = re.findall(r"```json\n(.*?)```", _section(11), re.S)
    return [json.loads(b) for b in blocks]


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    project.init(root, agent="mock")
    return root


def _supply(root: Path, pl: dict) -> None:
    """Put in place what the guide's prose says the user (or an earlier conversation) provides for this example."""
    journals = [{"id": "MYJOURNAL", "name": "My Journal", "family": "article", "issn": "1234-5678"}]
    (root / "domain" / "journals.json").write_text(json.dumps(journals), encoding="utf-8")
    md = root / "domain" / "domain.md"
    md.write_text(re.sub(r"^(答：)\s*$", r"\1不确定", md.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
    for step in pl["steps"]:
        for src in (step.get("inputs") or {}).values():
            rel = src.get("path")
            if not rel or "from" in src or (root / rel).exists():
                continue
            if rel.startswith("cards/"):
                (root / rel).write_text(json.dumps({"card_id": Path(rel).stem, "title": "题目",
                                                    "core": "在给定约束下比较两种方法的代价。" * 5},
                                                   ensure_ascii=False), encoding="utf-8")
            elif rel.startswith("results/"):
                (root / rel).mkdir(parents=True)
                (root / rel / "README.md").write_text(README_USER, encoding="utf-8")
                (root / rel / "data.csv").write_text("case,cost\na,1.0\n", encoding="utf-8")
        paper = (step.get("params") or {}).get("paper")
        if paper:
            (root / paper).parent.mkdir(parents=True, exist_ok=True)
            (root / paper).write_bytes(b"%PDF-1.4\n")


def _errors(res: dict) -> list[str]:
    return [f"[{e['step']}] {e['msg_zh']}" for e in res["errors"]]


def test_guide_has_plan_examples_for_the_three_entry_points():
    caps = [[s["cap"] for s in p["steps"]] for p in example_plans()]
    assert ["write"] in caps and ["repro"] in caps and any(len(c) >= 3 for c in caps)


@pytest.mark.parametrize("i", range(3))
def test_every_guide_plan_example_passes_plan_check(tmp_path, i):
    pl = example_plans()[i]
    if any((s.get("params") or {}).get("paper", "").endswith(".pdf") for s in pl["steps"]):
        pytest.importorskip("fitz")  # a PDF paper needs the optional PDF reader; that is the card's precondition
    root = _project(tmp_path)
    _supply(root, pl)
    f = root / "plans" / f"{pl['plan_id']}.json"
    f.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    res = plan.check(root, f, for_run=True)
    assert not res["errors"], _errors(res)
    assert not res["todos"]


def test_own_results_example_uses_the_results_input_and_missing_dir_is_a_todo(tmp_path):
    pl = next(p for p in example_plans() if [s["cap"] for s in p["steps"]] == ["write"])
    src = pl["steps"][0]["inputs"]
    assert "results" in src and "final" not in src and "user" in src["results"]
    root = _project(tmp_path)
    _supply(root, {"steps": []})  # the filled domain pack only; the results directory is still missing
    f = root / "plans" / "write_only.json"
    f.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    res = plan.check(root, f)
    assert not res["errors"], _errors(res)
    assert [t["path"] for t in res["todos"]] == ["results/mywork"]
    # the guide must say who writes the README, and that a final directory is not made by hand
    s11, s9 = _section(11), _section(9)
    assert "comes from the user" in s11 and "cannot be made by hand" in s11
    assert "results/<name>/README.md" in s9 and "what the user told you" in s9


def test_repro_example_matches_the_card_and_says_the_pdf_comes_first(tmp_path):
    pl = next(p for p in example_plans() if [s["cap"] for s in p["steps"]] == ["repro"])
    step = pl["steps"][0]
    card = plan.load_cards()["repro"]
    assert set(step.get("inputs") or {}) <= {d["name"] for d in card["inputs"]}
    assert {"paper", "paper_id"} <= set(step["params"]) <= {p["name"] for p in card["params"]}
    assert "must be in place before the plan check" in _section(11)
    # what the guide claims about the missing file is what the tool does: an error, so no approval
    root = _project(tmp_path)
    f = root / "plans" / "try_repro.json"
    f.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    res = plan.check(root, f)
    assert any("找不到论文" in e for e in _errors(res))
    with pytest.raises(plan.PlanError):
        plan.approve(root, f, "可以")
    assert "Only a declared input can be a to-do" in _section(5)


def test_access_paragraph_matches_the_cards_and_the_check_message(tmp_path):
    cards = plan.load_cards()
    below_full = sorted(c for c, d in cards.items()
                        if all(r.get("access") != "full" for r in d.get("roles") or [])
                        and (d.get("needs") or {}).get("agent_access") != "full")
    s3 = _section(3)
    m = re.search(r"every capability except (.*?), which needs only", s3, re.S)
    assert m, "the guide must say which capabilities need full access"
    assert sorted(re.findall(r"`(\w+)`", m.group(1))) == below_full
    assert "three choices" in s3 and '[access] max = "full"' in s3
    # the message the guide quotes is the one the check prints
    root = _project(tmp_path)
    toml = root / "arkit.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('max = "full"', 'max = "write"'), encoding="utf-8")
    pl = next(p for p in example_plans() if len(p["steps"]) >= 3)
    _supply(root, pl)
    f = root / "plans" / f"{pl['plan_id']}.json"
    f.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    msgs = _errors(plan.check(root, f))
    assert any("需要 full 权限，但 arkit.toml 的 [access] max 只给到 write" in e for e in msgs)
    assert "需要 full 权限，但 arkit.toml 的 [access] max 只给到 write" in s3


def test_mock_dry_run_is_documented_and_works(tmp_path):
    assert "--agent mock" in INSTALL and "synthetic" in INSTALL
    assert "--agent mock" in _section(2) and "synthetic" in _section(2)
    res = project.init(tmp_path / "dry", agent="mock")
    assert res["agent"] == "mock"
    assert 'default = "mock"' in (tmp_path / "dry" / "arkit.toml").read_text(encoding="utf-8")
    # the warning text the guide quotes exists in the checker
    assert "只产出占位内容，不是真实结果" in Path(plan.__file__).read_text(encoding="utf-8")
    assert "只产出占位内容，不是真实结果" in _section(2)


def test_quota_hold_is_not_described_as_self_resuming():
    engine = KIT / "src" / "arkit" / "engine"
    waits = [f.name for f in engine.glob("*.py") if re.search(r"sleep\(\s*(hold|until|reset|quota)", f.read_text(encoding="utf-8"))]
    if waits:
        pytest.skip(f"the engine now waits for the reset itself ({waits}); the docs may say so")
    assert "系统会自己等到恢复时间再继续" not in USERS
    faq = USERS[USERS.index("额度用完了"):]
    assert "不会自己恢复" in faq[:300]
    assert "once the limit has reset" in _section(7)


def test_user_dialogue_supplies_material_before_approval():
    talk = USERS[USERS.index("## 四、"):USERS.index("## 五、")]
    placed, yes = talk.index("放好了"), talk.index("开始吧")
    assert talk.index("domain/exemplars/") < placed < yes
    assert "PDF 我今晚放" not in talk
    assert "先放好" in USERS[:USERS.index("## 三、")]


JARGON = ("车道", "中转", "q09a3", "gnclib")


def test_no_source_system_jargon_in_the_documents():
    files = [KIT / "README.md", KIT / "INSTALL.md", KIT / "src" / "arkit" / "project" / "guide.md"]
    files += [f for f in (KIT / "docs").rglob("*.md") if f.name != "SPEC.md"]
    hits = [f"{f.relative_to(KIT).as_posix()}: {w}" for f in files for w in JARGON
            if w in f.read_text(encoding="utf-8").lower()]
    assert not hits, hits
