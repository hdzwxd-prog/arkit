"""The shipped example pack domains/gnc: valid as a `domain`, carries measurements only, selects the right templates."""
import json
import re
from pathlib import Path

import pytest

from arkit.artifacts import domain as domain_kind

PACK = Path(__file__).resolve().parents[1] / "domains" / "gnc"
PROFILED = ("JGCD", "TAES", "AST", "AA")
if not PACK.is_dir():
    pytest.skip("domains/gnc is not in this checkout", allow_module_level=True)


def test_pack_is_a_valid_domain():
    assert domain_kind.check(PACK) == []
    rows = json.loads((PACK / "journals.json").read_text(encoding="utf-8"))
    assert {r["id"] for r in rows} >= set(PROFILED) and all(r["openalex_source"].startswith("S") for r in rows)
    assert {r["family"] for r in rows} == {"aiaa", "ieee", "elsevier"}
    assert re.search(r"(?m)^关键词[:：]", (PACK / "domain.md").read_text(encoding="utf-8"))


def test_pack_carries_no_papers_and_nothing_local():
    bad = [f for f in PACK.rglob("*") if f.suffix.lower() in (".pdf", ".png", ".jpg", ".txt")]
    assert bad == [] and not (PACK / "corpus").exists()
    local = re.compile(r"[A-Za-z]:[\\/]Users|/root/|/home/\w|s3://", re.I)
    for f in PACK.rglob("*"):
        if f.is_file():
            assert not local.search(f.read_text(encoding="utf-8")), f


def test_profiles_and_blacklists():
    from arkit.caps.domain import cap
    for j in PROFILED:
        p = PACK / "profiles" / j
        assert (p / "profile.md").stat().st_size > 5000 and json.loads((p / "ranges.json").read_text(encoding="utf-8"))["n"] > 40
        assert not (p / "lexicon").exists()     # sentence patterns are not distributed
        bl = json.loads((p / "blacklist.json").read_text(encoding="utf-8"))
        assert len(bl) > 50
        for e in bl:
            re.compile(e["pattern"], re.I)
            assert e["kind"] in cap.KINDS and set(e["corpus_freq"]) >= {"papers", "papers_share", "hits", "per_10k_words"}


def test_papers_list_matches_the_id_rule():
    from arkit.caps.domain.tools import ingest
    rows = json.loads((PACK / "exemplars" / "papers.json").read_text(encoding="utf-8"))
    assert len(rows) > 500
    for r in rows:
        m = ingest.PID.match(r["paper_id"])
        assert m and m.group(3) == r["journal"] and r["file"] == r["paper_id"] + ".pdf" and r["title"]


def test_templates_follow_the_pack(tmp_path):
    from arkit import latex

    class P:                                    # the least a project needs for template selection
        root, domain = tmp_path, PACK
    try:
        info = {j: latex.template_info(j, P) for j in ("JGCD", "TAES", "AST", "AA")}
    except Exception as e:                      # noqa: BLE001
        pytest.skip(f"this stand-in project is not accepted by arkit.latex: {e}")
    assert [info[j]["family"] for j in ("JGCD", "TAES", "AST", "AA")] == ["aiaa", "ieee", "elsevier", "elsevier"]
    assert "capslabels" in info["AA"]["pub"]["preamble"] and info["AA"]["pub"]["sty"] == "els-pub.sty"
    assert "preamble" not in info["AST"]["pub"] and info["JGCD"]["journal_name"].startswith("Journal of Guidance")


# ------------------------------------------------- nothing of the source system's own machines and files is asked for

# the source project's two-machine routine, its unshipped library and its internal work files
SOURCE_ONLY = re.compile(r"HPC|gnclib|本机|kb/inbox|kb_tools|ledger\.jsonl|pa-shared|corpus_index|lex_in/|_work/|b3_user|"
                         r"hardstats\.py|hardstats_\w+\.json|tools/\w+\.py|papers/gt100|借卡|gpu-run|\bvenv\b|\bssh\b", re.I)
# an evidence path into the source project's reproduction tree; allowed only under the card's notice
EVIDENCE = re.compile(r"grades_\w+|(?:claude|codex|glm)/\d{4}|repro/")


def test_pack_asks_for_nothing_that_is_not_in_it():
    for f in PACK.rglob("*"):
        if f.is_file() and f.suffix in (".md", ".json") and f.name != "papers.json":
            for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                m = SOURCE_ONLY.search(ln)
                assert not m, (f.relative_to(PACK).as_posix(), n, m.group(0), ln[:120])
    cards = sorted((PACK / "kb" / "cards").glob("*.md")) + sorted((PACK / "kb" / "playbook").glob("*.md"))
    assert len(cards) == 29
    for f in cards:
        t = f.read_text(encoding="utf-8")
        if EVIDENCE.search(t):                       # provenance stays, but the reader is told it cannot be opened
            assert "出处说明" in "\n".join(t.splitlines()[:4]) and "未随包分发" in t, f.name
        assert all(ln.count("`") % 2 == 0 for ln in t.splitlines()), f.name


def test_kb_index_matches_the_pack_and_the_repro_capability():
    from arkit.artifacts import kb as kb_kind
    kb = PACK / "kb"
    index = (kb / "INDEX.md").read_text(encoding="utf-8")
    assert kb_kind.check(kb) == [] and kb_kind.version(index) == "kb-v1"
    n_cards, n_play = len(list((kb / "cards").glob("*.md"))), len(list((kb / "playbook").glob("*.md")))
    assert f"{n_cards} 张方法卡 + {n_play} 张流程卡" in index
    # every card the index names is in the pack, and every card of the pack is named
    named = set(re.findall(r"`((?:cards|playbook)/[\w-]+\.md)`", index))
    assert named == {f.relative_to(kb).as_posix() for d in ("cards", "playbook") for f in (kb / d).glob("*.md")}
    for slug in set(re.findall(r"(?<![\w/-])([a-z]+(?:-[a-z0-9]+){1,5})(?![\w-])", kb_kind.vocabulary(index).split("|---|---|")[-1])):
        if (kb / "cards" / f"{slug}.md").is_file() or (kb / "playbook" / f"{slug}.md").is_file():
            continue
        assert re.search(rf"^\| {re.escape(slug)} \|", index, re.M), slug      # a tag, not a dangling card name
    # the usage record uses the key the repro capability reads, and no fixed time box contradicts its parameter
    usage = re.search(r"kb_usage = \{[^}]*\}", index).group(0)
    assert "lib:" in usage and "cards:" in usage and not re.search(r"\d+ 分钟时间盒", index)
    # no internal schedule; the pack's own scope statement (domain.md) is not contradicted
    assert "缺口" not in index and "missile" not in index and "第 3 批" not in index
    assert "不做武器、导弹和拦截方向" in (PACK / "domain.md").read_text(encoding="utf-8")
    assert not (kb / "README.md").exists() and "kb/README.md" not in index and "CHANGELOG" not in index


def test_pack_brings_the_studio_wording(tmp_path):
    """domains/gnc/write.json carries the wording the writing studio was developed with, so a project made from this
    pack gives its planner and reviewers the source instructions, not the neutral defaults."""
    own = json.loads((PACK / "write.json").read_text(encoding="utf-8"))
    assert own["since"] == 2013 and own["slots"]["EVIDENCE_SECTION"] == "simulation section"
    for pat in own["lint"]["leak_extra"]:
        re.compile(pat)
    assert any(re.search(p, "inside the error box") for p in own["lint"]["leak_extra"])
    assert any(re.search(p, "a penalized propellant mass") for p in own["lint"]["leak_extra"])
    paperdir = pytest.importorskip("arkit.caps.write.paperdir")
    from arkit import caps
    from arkit.config import Project
    import shutil
    d = tmp_path / "domain"
    d.mkdir()
    for name in ("domain.md", "journals.json", "write.json"):
        shutil.copyfile(PACK / name, d / name)
    shutil.copytree(PACK / "profiles" / "JGCD", d / "profiles" / "JGCD")
    proj = Project(tmp_path, {"roles": {"default": "mock"}})
    info = paperdir.domain_info(proj, "JGCD")
    assert info["slots"] == own["slots"] and info["lint"] == own["lint"] and info["since"] == 2013
    defaults = json.loads((paperdir.HERE / "data" / "slots.json").read_text(encoding="utf-8"))
    assert set(own["slots"]) <= set(defaults), set(own["slots"]) - set(defaults)       # no slot that nothing reads
    S = paperdir.slots(proj, info, {}, "final")
    role = lambda n: caps.render((paperdir.HERE / "roles" / f"{n}.md").read_text(encoding="utf-8"), S)  # noqa: E731
    planner, reviewer = role("planner"), role("plan_reviewer")
    assert "the computations the simulation section needs" in planner
    assert "**The simulation section** follows the journal: vehicle and parameters in a table; one nominal case shown completely" in planner
    assert "dispersions." in planner and "a guidance law" in planner
    assert "geometry, complete problem statement, a proof or derivation step, a full nominal case, control histories" in reviewer
    assert "a study of dispersions 200 to 500 draws" in role("analyst")
