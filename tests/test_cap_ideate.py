"""Capability "ideate", offline with its mock agents (a stand-in Run that follows SPEC section 6)."""
import importlib.util
import json
from pathlib import Path

import pytest

from arkit.artifacts import card as card_kind
from arkit.caps.ideate import cap
from arkit.caps.ideate.tools import checks, verify

_spec = importlib.util.spec_from_file_location("stubrun", Path(__file__).with_name("test_cap_lit_stubrun.py"))
stub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stub)

# the judge counts as another kind of agent only when its CLI or model differs from the scout's
TWO = {"agents": {"m": {"cli": "mock"}, "j": {"cli": "mock", "model": "another-model"}},
       "roles": {"default": "m", "ideate.judge": "j"}, "env": {}}
SAME = {"agents": {"m": {"cli": "mock", "model": "x"}, "j": {"cli": "mock", "model": "X"}},
        "roles": {"default": "m", "ideate.judge": "j"}, "env": {}}


def project(tmp_path, library=False) -> Path:
    d = tmp_path / "domain"
    d.mkdir(parents=True)
    (d / "domain.md").write_text("# Toy scheduling research\n\nKeywords: scheduling, setup\n", encoding="utf-8")
    (d / "journals.json").write_text(json.dumps([{"id": "JE", "name": "Journal of Examples", "tier": "top"},
                                                 {"id": "JS", "name": "Second Journal", "tier": "second"}]), encoding="utf-8")
    (d / "ideate.json").write_text(json.dumps({"excluded_topics": ["toy weapons"]}), encoding="utf-8")
    if library:
        lib = tmp_path / "library"
        lib.mkdir()
        rows = [{"id": f"W{k}", "title": f"Scheduling of shared instruments part {k}", "year": 2025, "journal": "JE",
                 "doi": f"10.1/x{k}", "cites": k, "in_domain": True, "topic": "Scheduling"} for k in (1, 2, 3)]
        (lib / "papers.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        (lib / "topics.json").write_text(json.dumps([{"topic": "Scheduling", "n": 3, "top_titles": [r["title"] for r in rows]},
                                                     {"topic": "Setup times", "n": 1, "top_titles": []}]), encoding="utf-8")
    return tmp_path


def mk(root, **kw):
    kw.setdefault("params", {}).setdefault("directions", ["scheduling a shared instrument", "setup times in batches"])
    return stub.StubRun(root, "ideate", **kw)


def test_card_json_is_honest_and_complete():
    c = json.loads((Path(cap.__file__).parent / "card.json").read_text(encoding="utf-8"))
    assert c["id"] == "ideate" and c["resumable"] and c["gates"][0]["id"] == "pick"
    assert any("从未端到端跑过" in s for s in c["cannot_zh"])
    assert {r["role"] for r in c["roles"]} == {"scout", "judge", "dims"}
    assert all(r["tier"] in ("strong", "standard", "cheap") for r in c["roles"])


def test_offline_cards_pause_at_pick_then_write_the_chosen_card(tmp_path):
    root = project(tmp_path)
    r = mk(root)
    with pytest.raises(stub.Paused):
        cap.run(r)
    pool = root / "cards" / "pool" / "idea"
    ids = sorted(p.stem for p in pool.glob("d*.json"))
    assert ids == ["d01-1", "d01-2", "d01-3", "d02-1", "d02-2", "d02-3"]
    for i in ids:
        assert card_kind.check(pool / f"{i}.json") == []
    g = r.state["gates"]["pick"]
    assert g["options"][-1] == "none" and set(g["options"][:-1]) == set(ids)
    assert "d01-1" in g["detail"] and "方向 d01 的模拟选题 1" in g["detail"]       # plain words, project language
    assert not (root / "cards" / "idea.json").exists()
    index = (pool / "index.md").read_text(encoding="utf-8")
    assert "未核实" in index and "没有配置另一种智能体做评审" in index
    wd = r.dir / "dirs" / "d01"
    scout = (wd / "roles" / "scout.md").read_text(encoding="utf-8")
    assert "{{" not in scout and "Toy scheduling research" in scout and "Journal of Examples" in scout
    assert "toy weapons" in scout and (wd / "CLAUDE.md").is_file() and (wd / "AGENTS.md").is_file()

    # the user decides; a new process resumes without calling any agent again
    r.decide("pick", "d02-2")
    r2 = mk(root)
    out = cap.run(r2)
    assert r2.calls == [] and out["picked"] == ["d02-2"] and out["cards"] == 6 and out["judged"] is None
    card = json.loads((root / "cards" / "idea.json").read_text(encoding="utf-8"))
    assert card["card_id"] == "idea" and card["pool_id"] == "d02-2" and card["paradigm"] == "P2"
    assert card_kind.check(root / "cards" / "idea.json") == []


def test_unverified_papers_are_marked_and_library_ones_confirmed(tmp_path):
    root = project(tmp_path, library=True)
    r = mk(root, inputs={"library": root / "library"}, auto_gates=["pick"], params={"directions": []})
    out = cap.run(r)                 # directions come from the library topics
    assert out["directions"] == 2 and out["unverified_papers"] == out["cards"]
    card = json.loads((root / "cards" / "idea.json").read_text(encoding="utf-8"))
    a, b = card["related_papers"]
    assert a["verified"] and a["check"] == "library" and a["doi"].startswith("10.1/x")
    assert not b["verified"] and b["check"] == "unverified"
    assert any("未核实" in w for w in card["warnings"])
    assert (r.dir / "dirs" / "d01" / "candidates.json").is_file()


def test_resume_after_a_kill_in_the_middle(tmp_path):
    root = project(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        cap.run(mk(root, kill_keys=["scout:d02"], auto_gates=["pick"]))
    assert not (root / "cards" / "idea.json").exists()
    r = mk(root, auto_gates=["pick"])
    out = cap.run(r)
    assert r.calls == ["scout:d02"]          # d01 was not asked again
    assert out["cards"] == 6 and out["failed_directions"] == []


def test_refusal_of_one_direction_is_tolerated_and_remembered(tmp_path):
    root = project(tmp_path)
    r = mk(root, refuse_keys=["scout:d01"], auto_gates=["pick"])
    out = cap.run(r)
    assert out["failed_directions"] == ["d01"] and out["cards"] == 3 and out["picked"] == ["d02-1"]
    assert (r.dir / "dirs" / "d01" / "FAILED.json").is_file()
    assert "没做成的方向" in (root / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    # a later run keeps the recorded failure instead of silently changing the pool
    r2 = mk(root, auto_gates=["pick"])
    assert cap.run(r2)["failed_directions"] == ["d01"] and r2.calls == []
    with pytest.raises(RuntimeError, match="所有方向"):
        cap.run(mk(project(tmp_path / "p2"), refuse_keys=["scout:d01", "scout:d02"]))


def test_repair_turn_and_giving_up(tmp_path):
    root = project(tmp_path)
    r = mk(root, auto_gates=["pick"], params={"directions": ["first [mock:bad-first]", "second [mock:always-bad]"]})
    out = cap.run(r)
    assert sorted(r.calls) == ["scout:d01", "scout:d01:fix", "scout:d02", "scout:d02:fix"]
    assert out["cards"] == 3 and out["failed_directions"] == ["d02"]


def test_three_stage_mode(tmp_path):
    root = project(tmp_path)
    r = mk(root, auto_gates=["pick"], params={"stages": "three", "directions": ["one direction"], "cards_per_direction": 5})
    out = cap.run(r)
    assert r.calls == ["find:d01", "map:d01", "gen:d01"] and out["cards"] == 5
    rec = json.loads((root / "cards" / "pool" / "idea" / "directions" / "d01.json").read_text(encoding="utf-8"))
    assert set(rec) >= {"direction", "found", "map", "cards"} and "check" in rec["found"]["papers"][0]
    assert [c["paradigm"] for c in rec["cards"]] == ["P1", "P2", "P5", "P6", "P7"]


def test_judging_only_with_a_different_profile(tmp_path):
    root = project(tmp_path)
    r = mk(root, config=TWO, auto_gates=["pick"], params={"judge_batch": 4})
    out = cap.run(r)
    assert out["judged"] == 6 and out["judge_note"] == "" and {"judge:00", "judge:01"} <= set(r.calls)
    batch = json.loads((r.dir / "judge" / "batch_00.json").read_text(encoding="utf-8"))
    assert batch[0]["evidence"]["direction_papers"] and "warnings" not in batch[0]["card"]
    card = json.loads((root / "cards" / "idea.json").read_text(encoding="utf-8"))
    assert card["judge"]["recommendation"] == "keep" and card["source"]["judged"]      # kept cards are listed first
    assert (root / "cards" / "pool" / "idea" / "judges" / "d01-1.json").is_file()
    # same profile: auto does not judge, "on" does and says it is not independent
    r3 = mk(project(tmp_path / "p3"), auto_gates=["pick"], params={"judge": "on"})
    assert "同一个智能体" in cap.run(r3)["judge_note"]
    r4 = mk(project(tmp_path / "p4"), config=TWO, auto_gates=["pick"], params={"judge": "off"})
    assert cap.run(r4)["judged"] is None and not any(k.startswith("judge") for k in r4.calls)


def test_two_profile_names_for_one_cli_and_model_are_not_an_independent_judge(tmp_path):
    r = mk(project(tmp_path), config=SAME, auto_gates=["pick"])
    out = cap.run(r)
    assert out["judged"] is None and "同一种智能体" in out["judge_note"] and not any(k.startswith("judge") for k in r.calls)
    index = (tmp_path / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    assert "同一种智能体" in index and "由另一种智能体" not in index
    r2 = mk(project(tmp_path / "p2"), config=SAME, auto_gates=["pick"], params={"judge": "on"})
    out = cap.run(r2)
    assert out["judged"] == 6 and "不是独立评审" in out["judge_note"]
    index = (tmp_path / "p2" / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    assert "不是独立评审" in index and "由另一种智能体" not in index


def test_judge_failure_does_not_lose_the_cards(tmp_path):
    r = mk(project(tmp_path), config=TWO, auto_gates=["pick"], refuse_keys=["judge:00"])
    out = cap.run(r)
    assert out["cards"] == 6 and out["judged"] == 2
    index = (tmp_path / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    assert "6 张卡里只评了 2 张" in index and "由另一种智能体" in index
    # no card judged: the index must not say the cards were scored
    r = mk(project(tmp_path / "p2"), config=TWO, auto_gates=["pick"], refuse_keys=["judge:00", "judge:01"])
    out = cap.run(r)
    assert out["cards"] == 6 and out["judged"] == 0
    index = (tmp_path / "p2" / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    assert "评审没有做成" in index and "打分" not in index and "由另一种智能体" not in index
    index = (tmp_path / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    full = mk(project(tmp_path / "p3"), config=TWO, auto_gates=["pick"])
    cap.run(full)
    index = (tmp_path / "p3" / "cards" / "pool" / "idea" / "index.md").read_text(encoding="utf-8")
    assert "由另一种智能体" in index and "只评了" not in index


def test_pick_none_and_more_than_one(tmp_path):
    root = project(tmp_path)
    r = mk(root, params={"pick_max": 2})
    with pytest.raises(stub.Paused):
        cap.run(r)
    r.decide("pick", "d01-2")
    with pytest.raises(stub.Paused):
        cap.run(r)
    g = r.state["gates"]["pick2"]
    assert g["options"][0] == "done" and "d01-2" not in g["options"]
    r.decide("pick2", "d02-1")
    out = cap.run(r)
    assert out["written"] == ["idea", "idea_2"]
    second = json.loads((root / "cards" / "idea_2.json").read_text(encoding="utf-8"))
    assert second["pool_id"] == "d02-1" and card_kind.check(root / "cards" / "idea_2.json") == []

    r5 = mk(project(tmp_path / "p5"))
    with pytest.raises(stub.Paused):
        cap.run(r5)
    r5.decide("pick", "none")
    with pytest.raises(RuntimeError, match="没有选中"):
        cap.run(r5)


def test_build_dims_and_domain_table(tmp_path):
    root = project(tmp_path)
    (root / "domain" / "dims.json").write_text(json.dumps([{"id": "X1", "name_en": "Own dimension"}]), encoding="utf-8")
    r = mk(root, auto_gates=["pick"], params={"build_dims": True, "directions": ["one"]})
    cap.run(r)
    assert r.calls[0] == "dims"
    assert json.loads((r.dir / "dirs" / "d01" / "general_dims.json").read_text(encoding="utf-8"))[0]["id"] == "X1"
    assert (root / "cards" / "pool" / "idea" / "general_dims.json").is_file()


def test_direction_given_as_material_path(tmp_path):
    root = project(tmp_path)
    (root / "notes").mkdir()
    (root / "notes" / "a.md").write_text("my idea", encoding="utf-8")
    r = mk(root, auto_gates=["pick"], params={"directions": ["notes"]})
    cap.run(r)
    wd = r.dir / "dirs" / "d01"
    assert (wd / "material" / "a.md").read_text(encoding="utf-8") == "my idea"
    assert "material/a.md" in (wd / "direction.md").read_text(encoding="utf-8")


def test_check_reports_in_plain_chinese(tmp_path):
    from types import SimpleNamespace
    proj = SimpleNamespace(root=tmp_path, domain=tmp_path / "domain")
    bad = cap.check(proj, {}, {"card_id": "a b", "stages": "two", "judge": "maybe", "cards_per_direction": 9})
    assert len(bad) == 6 and any("domain.md" in b for b in bad) and any("directions" in b for b in bad)
    root = project(tmp_path)
    assert cap.check(proj, {}, {"card_id": "idea", "directions": ["x"]}) == []
    assert cap.check(proj, {"library": root / "nolib"}, {"card_id": "idea"}) != []


def test_card_checker_accepts_hand_written_and_rejects_broken(tmp_path):
    d = tmp_path / "cards"
    d.mkdir()
    (d / "mine.json").write_text(json.dumps({"card_id": "mine", "title": "手写的题", "core": "一句话的问题"}, ensure_ascii=False),
                                 encoding="utf-8")
    assert card_kind.check(d / "mine.json") == []
    (d / "bad.json").write_text(json.dumps({"card_id": "other", "title": "", "related_papers": "x"}), encoding="utf-8")
    assert len(card_kind.check(d / "bad.json")) >= 3
    (d / "broken.json").write_text("{", encoding="utf-8")
    assert card_kind.check(d / "broken.json") and card_kind.check(d / "absent.json")


def test_script_checks_of_agent_output():
    good = {"title": "Scheduling with Random Arrivals", "core": "c", "paradigm": "P1 extension", "related_papers": [{"title": "t"}]}
    assert checks.cards_problems([good], 1) == [] and checks.paradigm_of(good) == "P1"
    assert checks.cards_problems([dict(good, paradigm="P3")], 1) and checks.cards_problems([good], 2)
    assert checks.cards_problems([dict(good, related_papers=["t"])])
    w = checks.card_warnings(dict(good, title="Scheduling via Deep Learning: A Study"))
    assert any("方法" in x for x in w) and any("冒号" in x for x in w) and any("延拓" in x for x in w)
    assert checks.found_problems({"problem": "p", "search_notes": "s", "papers": [{"title": "t"}]})
    assert checks.record_problems([]) and checks.map_problems({}) and checks.map_problems([])


def test_verify_marks_by_library_api_and_agent():
    lib = {"10.1/a": {"title": "Scheduling of a shared instrument"}}
    paper = lambda **k: {"title": "Scheduling of a Shared Instrument", "doi": "https://doi.org/10.1/A", "verified_by": "x"} | k
    cache = {}
    assert verify.check_paper(paper(), lib, None, cache)["check"] == "library"
    assert verify.check_paper(paper(title="Another thing entirely"), lib, None, cache)["check"] == "mismatch"
    hits = {"10.2/b": {"title": "Scheduling of a shared instrument", "year": 2024}, "10.2/c": {"title": "Unrelated"}}
    calls = []
    def lookup(doi):
        calls.append(doi)
        if doi == "10.2/down":
            raise OSError("offline")
        return hits.get(doi)
    assert verify.check_paper(paper(doi="10.2/b"), lib, lookup, cache) == {"verified": True, "check": "api", "note": ""}
    assert verify.check_paper(paper(doi="10.2/c"), lib, lookup, cache)["check"] == "mismatch"
    r = verify.check_paper(paper(doi="10.2/zz"), lib, lookup, cache)       # the agent claimed it, the APIs do not know it
    assert r["check"] == "not_found" and not r["verified"]
    r = verify.check_paper(paper(doi="10.2/down"), lib, lookup, cache)
    # a check that was tried and got no answer does not let the agent's claim stand
    assert r["check"] == "unchecked" and not r["verified"] and "offline" in r["note"]
    assert set(verify.settled(cache)) == {"10.2/b", "10.2/c", "10.2/zz"}       # the failed lookup is not kept
    verify.check_paper(paper(doi="10.2/b"), lib, lookup, cache)
    assert calls.count("10.2/b") == 1                                         # cached
    assert verify.check_paper(paper(doi="", url="", verified_by="memory"), lib, lookup, cache)["check"] == "unverified"
    assert verify.check_paper(paper(doi="", url="https://x.example/p"), lib, None, cache)["check"] == "agent"
    assert verify.bare_doi("DOI: 10.1/X") == "10.1/x"


def _fake_net(monkeypatch, table):
    """urlopen stand-in: table[host] is an HTTP status, or a dict to answer with."""
    import io
    import urllib.error
    import urllib.parse
    asked = []

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=None):
        host = urllib.parse.urlsplit(req.full_url).netloc
        asked.append(host)
        a = table[host]
        if isinstance(a, int):
            raise urllib.error.HTTPError(req.full_url, a, "x", {}, None)
        if isinstance(a, Exception):
            raise a
        return Resp(json.dumps(a).encode())
    monkeypatch.setattr(verify.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(verify.time, "sleep", lambda s: None)
    return asked


def test_api_lookup_asks_the_other_service_when_one_fails(monkeypatch):
    OA, CR = "api.openalex.org", "api.crossref.org"
    paper = {"title": "Scheduling of a shared instrument", "doi": "10.9/q", "verified_by": "publisher page"}
    # an invented DOI: OpenAlex throttles, Crossref does not know it -> not a silent pass
    asked = _fake_net(monkeypatch, {OA: 429, CR: 404})
    with pytest.raises(OSError, match="OpenAlex: HTTP 429"):
        verify.api_lookup("10.9/q")
    assert asked == [CR, OA, OA]                                  # Crossref first; 429 is tried once more
    r = verify.check_paper(dict(paper), {}, verify.api_lookup, {})
    assert r["check"] == "unchecked" and not r["verified"]
    # OpenAlex refuses, Crossref resolves the DOI to another title
    asked = _fake_net(monkeypatch, {OA: 403, CR: {"message": {"title": ["Something else"], "issued": {"date-parts": [[2024]]}}}})
    assert verify.api_lookup("10.9/q") == {"title": "Something else", "year": 2024} and asked == [CR]
    assert verify.check_paper(dict(paper), {}, verify.api_lookup, {})["check"] == "mismatch"
    # Crossref down (no network to it), OpenAlex knows the paper
    asked = _fake_net(monkeypatch, {CR: OSError("down"), OA: {"title": paper["title"], "publication_year": 2023}})
    assert verify.check_paper(dict(paper), {}, verify.api_lookup, {}) == {"verified": True, "check": "api", "note": ""}
    assert asked == [CR, CR, OA]
    _fake_net(monkeypatch, {OA: 404, CR: 404})
    assert verify.api_lookup("10.9/q") is None
    asked = _fake_net(monkeypatch, {OA: 403, CR: 403})           # other 4xx: no retry, and no answer at all
    with pytest.raises(OSError):
        verify.api_lookup("10.9/q")
    assert asked == [CR, OA]


def test_failed_api_checks_are_counted_shown_and_retried_on_resume(tmp_path, monkeypatch):
    root = project(tmp_path)
    live = {"agents": {"m": {"cli": "some-cli"}}, "roles": {"default": "m"}, "env": {}}    # not the mock: API checks on
    tried = []

    def down(doi, mailto=""):
        tried.append(doi)
        raise OSError("OpenAlex: HTTP 429; Crossref: HTTP 503")
    monkeypatch.setattr(verify, "api_lookup", down)
    r = mk(root, config=live)
    with pytest.raises(stub.Paused):
        cap.run(r)
    pool = root / "cards" / "pool" / "idea"
    cards = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pool.glob("d*.json"))]
    with_doi = [x for c in cards for x in c["related_papers"] if x.get("doi")]
    assert with_doi and all(x["check"] == "unchecked" and not x["verified"] for x in with_doi)
    index = (pool / "index.md").read_text(encoding="utf-8")
    assert "脚本核对失败" in index and "unchecked" in index and "｜agent｜" not in index
    rec = json.loads((pool / "directions" / "d01.json").read_text(encoding="utf-8"))
    assert all(x["check"] == "unchecked" for x in rec["found"]["papers"] if x.get("doi"))
    assert json.loads((r.dir / "verify_cache.json").read_text(encoding="utf-8")) == {}
    n_first = len(tried)
    assert n_first == len(set(tried)) > 0                         # one try per DOI in a run

    # the services are back: the resume asks again (the failure was not memoized) and keeps the answers
    titles = {verify.bare_doi(x["doi"]): x["title"] for x in with_doi}
    monkeypatch.setattr(verify, "api_lookup", lambda doi, mailto="": tried.append(doi) or
                        ({"title": titles[doi], "year": 2025} if doi in titles else None))
    r.decide("pick", "d01-1")
    r2 = mk(root, config=live)
    out = cap.run(r2)
    assert r2.calls == [] and len(tried) == 2 * n_first and out["unchecked_papers"] == 0
    card = json.loads((root / "cards" / "idea.json").read_text(encoding="utf-8"))
    assert all(x["check"] == "api" and x["verified"] for x in card["related_papers"] if x.get("doi"))
    assert "脚本核对失败" not in (pool / "index.md").read_text(encoding="utf-8")
    kept = json.loads((r2.dir / "verify_cache.json").read_text(encoding="utf-8"))
    assert kept and all(v["state"] in ("found", "unknown") for v in kept.values())
    tried.clear()
    cap.run(mk(root, config=live))                                # settled answers are not asked a third time
    assert tried == []
