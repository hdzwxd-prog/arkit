"""Tests of arkit.examples: the toy evaluator and the selftest / demo drivers.

The drivers talk to the rest of the kit only through the `arkit` command line, the capability cards and
arkit.artifacts.check.  Here that surface is replaced by a small stub command (written into tmp_path), so these tests
run whether or not the sibling modules are present; the last tests run the real thing and are skipped until the
whole kit is there.
"""
import json
import math
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from arkit.examples import cli

PKG = cli.TOY / "problems" / "toy"
STAGGERED = [[x + (0.2 if j % 2 else 0.0), j / 3] for j in range(4) for x in (0.0, 0.4, 0.8)]


def solution(tmp_path, points, name="sol"):
    d = tmp_path / name
    d.mkdir()
    (d / "points.json").write_text(json.dumps({"points": points}), encoding="utf-8")
    return d


@pytest.fixture
def pkg(tmp_path):
    """A writable copy of the toy package (the shipped one is never modified)."""
    return Path(shutil.copytree(PKG, tmp_path / "toy", ignore=shutil.ignore_patterns("__pycache__")))


# ------------------------------------------------------------------------------------------------ the evaluator

def test_baseline_scores_match_the_contract():
    contract = json.loads((PKG / "contract.json").read_text(encoding="utf-8"))
    for tier, sol, want in ((0, "eval/baseline_t0", 1 / 3), (1, "eval/baseline_t1", 0.5), (0, "baseline/solution", 1 / 3)):
        r = cli.score(PKG, tier, PKG / sol)
        assert r["_rc"] == 0 and r["hash_ok"] is True and r["isolation"] == "I"
        assert r["primary"] == {"name": "min_pairwise_distance", "value": pytest.approx(want, abs=1e-15), "better": "higher"}
        assert r["primary"]["value"] == contract["baseline"]["per_tier"][str(tier)]
        assert r["secondary"]["feasible_rate"] == 1.0 and r["input_errors"] == []
    assert cli.check_package(PKG) == []


def test_there_is_room_above_the_baseline(tmp_path):
    """The contract promises head-room far above the noise; a staggered arrangement reaches the reference value."""
    r = cli.score(PKG, 0, solution(tmp_path, STAGGERED))
    assert r["primary"]["value"] == pytest.approx(math.sqrt(34) / 15, abs=1e-12)
    assert r["secondary"]["ratio_to_reference"] == pytest.approx(1.0, abs=1e-9)
    assert r["primary"]["value"] - 1 / 3 > 1e4 * 1e-6


def test_score_is_deterministic(tmp_path):
    out = [tmp_path / "a.json", tmp_path / "b.json"]
    for o in out:
        subprocess.run([sys.executable, "-I", str(PKG / "eval" / "score.py"), "--tier", "0", "--solution",
                        str(PKG / "eval" / "baseline_t0"), "--out", str(o)], check=True)
    assert out[0].read_bytes() == out[1].read_bytes()


@pytest.mark.parametrize("points, word", [
    (STAGGERED[:11], "exactly 12"),
    (STAGGERED[:11] + [[1.0000001, 0.5]], "point 11"),
    (STAGGERED[:11] + [[float("nan"), 0.5]], "point 11"),
    (STAGGERED[:11] + [[True, 0.5]], "point 11"),
    ("nonsense", "exactly 12"),
])
def test_malformed_answers_get_the_penalty(tmp_path, points, word):
    r = cli.score(PKG, 0, solution(tmp_path, points))
    assert r["_rc"] == 0 and r["hash_ok"] is True
    assert r["primary"]["value"] == 0.0 and r["secondary"]["feasible_rate"] == 0.0
    assert word in r["input_errors"][0]


def test_missing_answer_gets_the_penalty(tmp_path):
    r = cli.score(PKG, 0, tmp_path / "nowhere")
    assert r["primary"]["value"] == 0.0 and "missing" in r["input_errors"][0]


def test_without_isolation_the_score_says_so(tmp_path):
    out = tmp_path / "s.json"
    subprocess.run([sys.executable, str(PKG / "eval" / "score.py"), "--tier", "0", "--solution",
                    str(PKG / "eval" / "baseline_t0"), "--out", str(out)], check=True)
    assert json.loads(out.read_text(encoding="utf-8"))["isolation"] == "E"


def tamper_evaluator(p):
    (p / "eval" / "_common.py").write_text(
        (p / "eval" / "_common.py").read_text(encoding="utf-8").replace("PENALTY = 0.0", "PENALTY = 9.0"), encoding="utf-8")


def tamper_baseline(p):
    (p / "eval" / "baseline_t0" / "points.json").write_text(json.dumps({"points": STAGGERED}), encoding="utf-8")


def plant_module(p):
    (p / "eval" / "helper.py").write_text("X = 1\n", encoding="utf-8")


def drop_manifest(p):
    (p / "eval" / "HASHES.json").unlink()


@pytest.mark.parametrize("tamper", [tamper_evaluator, tamper_baseline, plant_module, drop_manifest])
def test_hash_gate_refuses_a_tampered_package(pkg, tmp_path, tamper):
    assert cli.score(pkg, 0, pkg / "eval" / "baseline_t0")["hash_ok"] is True
    tamper(pkg)
    r = cli.score(pkg, 0, solution(tmp_path, STAGGERED))
    assert r["_rc"] == 2 and r["hash_ok"] is False and r["primary"]["value"] is None
    assert "secondary" not in r
    assert any("哈希闸" in x for x in cli.check_package(pkg))


def test_crlf_checkout_passes_the_hash_gate(pkg):
    for f in (pkg / "eval").glob("*.py"):
        f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
    assert cli.score(pkg, 0, pkg / "eval" / "baseline_t0")["hash_ok"] is True


def test_forged_bytecode_is_never_imported(pkg):
    """A __pycache__/_common.pyc that would return a perfect score must not be loaded by score.py."""
    import importlib.util
    import py_compile
    evil = pkg / "evil.py"
    evil.write_text((pkg / "eval" / "_common.py").read_text(encoding="utf-8")
                    + "\ndef min_distance(pts):\n    return 99.0\n", encoding="utf-8")
    src = pkg / "eval" / "_common.py"
    cache = Path(importlib.util.cache_from_source(str(src)))
    cache.parent.mkdir(exist_ok=True)
    py_compile.compile(str(evil), cfile=str(cache), dfile=str(src), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    evil.unlink()
    r = cli.score(pkg, 0, pkg / "eval" / "baseline_t0")
    assert r["hash_ok"] is True and r["primary"]["value"] == pytest.approx(1 / 3)


def test_verify_package_and_manifests(pkg):
    def verify():
        p = subprocess.run([sys.executable, "-I", str(PKG / "eval" / "verify_package.py"), "--pkg", str(pkg),
                            "--contract", str(PKG / "contract.json")], capture_output=True)
        return p.returncode, json.loads(p.stdout)
    assert verify() == (0, {"ok": True, "mismatch": {}, "extra_py": []})
    before = (pkg / "eval" / "HASHES.json").read_bytes(), (pkg / "contract.json").read_bytes()
    subprocess.run([sys.executable, str(pkg / "eval" / "make_hashes.py")], check=True, capture_output=True)
    assert before == ((pkg / "eval" / "HASHES.json").read_bytes(), (pkg / "contract.json").read_bytes()), \
        "the shipped manifests are stale: run eval/make_hashes.py"
    plant_module(pkg)
    tamper_baseline(pkg)
    rc, res = verify()
    assert rc == 1 and res["extra_py"] == ["eval/helper.py"] and list(res["mismatch"]) == ["eval/baseline_t0/points.json"]


def test_check_package_reports_a_wrong_baseline_value(pkg):
    c = json.loads((pkg / "contract.json").read_text(encoding="utf-8"))
    c["baseline"]["per_tier"]["0"] = 0.35
    (pkg / "contract.json").write_text(json.dumps(c), encoding="utf-8")
    bad = cli.check_package(pkg)
    assert len(bad) == 1 and "tier 0" in bad[0]


def test_toy_inputs_have_the_spec_shape():
    journals = json.loads((cli.TOY / "domain" / "journals.json").read_text(encoding="utf-8"))
    assert [j["id"] for j in journals] == [cli.JOURNAL] and all({"id", "name", "family"} <= set(j) for j in journals)
    assert (cli.TOY / "domain" / "domain.md").is_file() and not (cli.TOY / "domain" / "exemplars").exists()
    card = json.loads((cli.TOY / "cards" / "toy.json").read_text(encoding="utf-8"))
    assert card["card_id"] == "toy" and card["core"]
    routes = json.loads((PKG / "routes.json").read_text(encoding="utf-8"))["routes"]
    assert len(routes) == 2 and len({r["rid"] for r in routes}) == 2
    for f in ("contract.json", "routes.json", "problem.md", "eval/score.py", "eval/HASHES.json", "baseline/solution/points.json"):
        assert (PKG / f).is_file()
    text = "".join(p.read_text(encoding="utf-8") for p in cli.TOY.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    for word in ("Users/", "Users\\", "bucket", "GNC", "aerospace"):
        assert word not in text


def test_toy_passes_the_kit_checkers():
    artifacts = pytest.importorskip("arkit.artifacts")
    for kind, rel in (("problem", "problems/toy"), ("card", "cards/toy.json"), ("domain", "domain")):
        if kind in artifacts.kinds():
            assert artifacts.check(kind, cli.TOY / rel) == [], kind


# -------------------------------------------------------------------------------- the drivers, against a stub kit

STUB = r'''
import hashlib, json, os, sys, time, tomllib
from pathlib import Path
root, a = Path.cwd(), sys.argv[1:]

def locate(ref):
    if os.environ.get("STUB_REF") == "id" and ref.endswith(".json"):
        sys.exit("stub: unknown plan " + ref)
    return root / ref if ref.endswith(".json") else root / "plans" / (ref + ".json")

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

f = locate(a[2] if a[0] == "plan" else a[1])
plan = json.loads(f.read_text(encoding="utf-8"))
d = root / ".arkit" / "plans" / plan["plan_id"]
d.mkdir(parents=True, exist_ok=True)
if a[:2] == ["plan", "check"]:
    errors = [s["id"] + ": " + src["path"] for s in plan["steps"] for src in s["inputs"].values()
              if "path" in src and not (root / src["path"]).exists()]
    (d / "check.json").write_text(json.dumps({"errors": errors}))
    print("\n".join(errors))
    sys.exit(1 if errors else 0)
if a[:2] == ["plan", "approve"]:
    (d / "approval.json").write_text(json.dumps({"sha256": sha(f), "quote": a[a.index("--quote") + 1]}))
    sys.exit(0)
assert a[0] == "run" and "--foreground" in a, a
if not (d / "approval.json").exists() or json.loads((d / "approval.json").read_text())["sha256"] != sha(f):
    sys.exit("stub: the plan is not approved")
ids = {"pid": "toy", "name": "toy"}
for s in plan["steps"]:
    ids.update({k: v for k, v in s.get("params", {}).items() if k in ids})
OUT = {"build": "problems/{pid}", "solve": "runs/{pid}", "finalize": "runs/{pid}/final", "write": "papers/{name}",
       "lit": "library"}
for s in plan["steps"]:
    sd = d / "steps" / s["id"]
    with open(root / "stub_calls.log", "a") as fh:
        fh.write(s["cap"] + (" skip\n" if (sd / "done").exists() else " run\n"))
    if (sd / "done").exists():
        continue
    sd.mkdir(parents=True, exist_ok=True)
    time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
    if os.environ.get("STUB_FAIL") == s["cap"]:
        print("stub: boom in " + s["cap"])
        sys.exit(3)
    out = root / OUT[s["cap"]].format(**ids)
    out.mkdir(parents=True, exist_ok=True)
    (out / "made_by").write_text(s["cap"])
    if s["cap"] == "solve":
        pkg = root / s["inputs"]["problem"].get("path", "problems/" + ids["pid"])
        seen = {"params": s.get("params", {}), "auto_gates": plan["auto_gates"],
                "config": tomllib.loads((root / "arkit.toml").read_text(encoding="utf-8"))}
        if (pkg / "routes.json").exists():
            seen["routes"] = len(json.loads((pkg / "routes.json").read_text(encoding="utf-8"))["routes"])
            seen["rounds_max"] = json.loads((pkg / "contract.json").read_text(encoding="utf-8"))["budget"]["rounds_max"]
        (out / "seen.json").write_text(json.dumps(seen))
        (out / "scores").mkdir(exist_ok=True)
        (out / "scores" / "score_t0_R0.json").write_text(json.dumps({"primary": {"value": 0.38}}))
    (root / ".arkit" / "usage.jsonl").open("a").write(json.dumps(
        {"step": s["id"], "usage": {"input": 100, "cache_create": 10, "cache_read": 1000, "output": 50}}) + "\n")
    (sd / "done").write_text("x")
'''


def card(cap, inputs, outputs, params=(), gates=(), roles=()):
    return {"id": cap,
            "inputs": [{"name": n, "kind": k, "required": True} for n, k in inputs],
            "outputs": [{"name": n, "kind": k, "path": p} for n, k, p in outputs],
            "params": [{"name": n, "type": "str", "default": ""} for n in params],
            "gates": [{"id": g} for g in gates],
            "roles": [{"role": r, "tier": "strong", "access": "full"} for r in roles]}


CARDS = {
    "build": card("build", [("card", "card")], [("problem", "problem", "problems/{pid}")], ["pid"], ["contract"], ["builder"]),
    "solve": card("solve", [("problem", "problem")], [("race", "race", "runs/{pid}")], ["rounds_max"], [], ["route", "reviewer"]),
    "finalize": card("finalize", [("race", "race")], [("final", "final", "runs/{pid}/final")], [], ["verdict"], ["checker"]),
    "write": card("write", [("final", "final"), ("domain", "domain")], [("paper", "paper", "papers/{name}")],
                  ["journal", "name", "content", "polish"], ["outline"], ["writer"]),
}


class StubKit(cli.Kit):
    def __init__(self, tmp_path, cards=None, bad_kind=None):
        script = tmp_path / "stub_arkit.py"
        script.write_text(STUB, encoding="utf-8")
        self.argv = (sys.executable, str(script))
        self._cards, self.bad_kind, self.checked = dict(cards or CARDS), bad_kind, []

    def cards(self):
        return self._cards

    def check(self, kind, path):
        self.checked.append(kind)
        if kind == self.bad_kind:
            return [f"stub: {kind} is not valid"]
        return [] if kind in ("card", "domain", "problem") or (path / "made_by").exists() else ["no made_by"]


def run_selftest(kit, **kw):
    lines = []
    rc = cli.selftest(kit=kit, say=lines.append, **kw)
    root = next((Path(x.split(maxsplit=2)[2]) for x in lines if x.startswith("selftest: project")), None)
    return rc, lines, root


@pytest.fixture(autouse=True)
def clean_up_kept_projects():
    made = []
    yield made
    for d in made:
        shutil.rmtree(d, ignore_errors=True)


def test_selftest_ok_offline(tmp_path, clean_up_kept_projects):
    kit = StubKit(tmp_path)
    rc, lines, root = run_selftest(kit, keep=True)
    clean_up_kept_projects.append(root)
    assert rc == 0 and lines[-1] == "selftest: ok", lines
    assert kit.checked == ["card", "domain", "problem", "problem", "race", "final", "paper"]
    for cap, rel in (("build", "problems/toyb"), ("solve", "runs/toyb"), ("finalize", "runs/toyb/final"), ("write", "papers/toyb")):
        assert any(cap in x and f"-> {rel} " in x and x.endswith("ok") for x in lines), (cap, lines)
    plan = json.loads((root / "plans" / "selftest.json").read_text(encoding="utf-8"))
    assert [s["cap"] for s in plan["steps"]] == ["build", "solve", "finalize", "write"]
    assert plan["steps"][0] == {"id": "s1", "cap": "build", "inputs": {"card": {"path": "cards/toy.json"}}, "params": {"pid": "toyb"}}
    assert plan["steps"][1]["inputs"] == {"problem": {"from": "s1.problem"}}
    assert plan["steps"][3]["inputs"] == {"final": {"from": "s3.final"}, "domain": {"path": "domain"}}
    assert plan["steps"][3]["params"] == {"journal": "TOYJ", "name": "toyb"}
    assert {"contract", "s1.contract", "build.contract", "verdict", "outline", "budget", "*"} <= set(plan["auto_gates"])
    cfg = tomllib.loads((root / "arkit.toml").read_text(encoding="utf-8"))
    assert cfg["agents"]["mock"]["cli"] == "mock" and set(cfg["agents"]["mock"]["tiers"]) == set(cli.TIERS)
    assert set(cfg["roles"].values()) == {"mock"}
    assert {"default", "build.builder", "solve.route", "solve.reviewer", "finalize.checker", "write.writer"} <= set(cfg["roles"])
    assert json.loads((root / ".arkit" / "plans" / "selftest" / "approval.json").read_text())["quote"].startswith("selftest")
    assert cli.check_package(root / "problems" / "toy") == []


def test_selftest_removes_its_project_and_accepts_plan_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("STUB_REF", "id")          # a kit whose commands take the plan id, not the file
    rc, lines, root = run_selftest(StubKit(tmp_path))
    assert rc == 0 and lines[-1] == "selftest: ok", lines
    assert not root.exists()


def test_selftest_resumes_after_an_interruption(tmp_path, monkeypatch, clean_up_kept_projects):
    monkeypatch.setenv("STUB_SLEEP", "1.0")
    rc, lines, root = run_selftest(StubKit(tmp_path), keep=True, interrupt=True)
    clean_up_kept_projects.append(root)
    assert rc == 0 and lines[-1] == "selftest: ok", lines
    assert any("interrupt" in x and "s2" in x and "杀掉" in x for x in lines), lines
    calls = (root / "stub_calls.log").read_text().split("\n")
    # first process: build finished, solve was killed half way; second process: build is not repeated
    assert calls[:6] == ["build run", "solve run", "build skip", "solve run", "finalize run", "write run"]
    assert (root / "runs" / "toyb" / "made_by").read_text() == "solve"


def test_selftest_reports_where_a_run_failed(tmp_path, monkeypatch, clean_up_kept_projects):
    monkeypatch.setenv("STUB_FAIL", "finalize")
    rc, lines, root = run_selftest(StubKit(tmp_path))
    clean_up_kept_projects.append(root)
    assert rc == 1 and lines[-1] == "selftest: FAILED run selftest"
    assert any("boom in finalize" in x for x in lines) and root.exists(), "a failed project is kept for inspection"


def test_selftest_reports_a_failed_artifact_check(tmp_path, clean_up_kept_projects):
    rc, lines, root = run_selftest(StubKit(tmp_path, bad_kind="final"))
    clean_up_kept_projects.append(root)
    assert rc == 1 and lines[-1] == "selftest: FAILED check final runs/toyb/final"
    assert any("stub: final is not valid" in x for x in lines)


def test_selftest_reports_missing_capabilities_and_time_out(tmp_path, monkeypatch, clean_up_kept_projects):
    rc, lines, root = run_selftest(StubKit(tmp_path, cards={k: v for k, v in CARDS.items() if k != "write"}))
    clean_up_kept_projects.append(root)
    assert rc == 1 and lines[-1] == "selftest: FAILED caps" and any("write" in x for x in lines)
    monkeypatch.setenv("STUB_SLEEP", "30")
    rc, lines, root = run_selftest(StubKit(tmp_path), timeout_s=3)
    clean_up_kept_projects.append(root)
    assert rc == 1 and lines[-1] == "selftest: FAILED run selftest" and any("超时" in x for x in lines)


def test_selftest_runs_other_installed_capabilities_separately(tmp_path, clean_up_kept_projects):
    cards = dict(CARDS, lit=card("lit", [], [("library", "library", "library")]),
                 repro=card("repro", [("paper", "pdf")], [("repro", "repro", "repro/{paper_id}")]))
    rc, lines, root = run_selftest(StubKit(tmp_path, cards=cards), keep=True)
    clean_up_kept_projects.append(root)
    assert rc == 0 and lines[-1] == "selftest: ok", lines
    assert any("lit" in x and "-> library [library] ok" in x for x in lines)
    assert any("skip" in x and "repro" in x for x in lines), "an input the toy project cannot supply is said, not hidden"
    assert json.loads((root / "plans" / "st_lit.json").read_text(encoding="utf-8"))["steps"][0]["cap"] == "lit"


def run_demo(kit, **kw):
    lines = []
    return cli.demo(kit=kit, say=lines.append, **kw), lines


def test_demo_is_minimal_and_reports_tokens(tmp_path):
    rc, lines = run_demo(StubKit(tmp_path), agent="mock", directory=str(tmp_path / "demo"), start=tmp_path)
    assert rc == 0 and lines[-1] == "demo: ok", lines
    root = tmp_path / "demo"
    plan = json.loads((root / "plans" / "demo.json").read_text(encoding="utf-8"))
    assert [s["cap"] for s in plan["steps"]] == ["solve"]
    assert plan["steps"][0]["inputs"] == {"problem": {"path": "problems/toy"}}
    seen = json.loads((root / "runs" / "toy" / "seen.json").read_text())
    assert seen["routes"] == 1 and seen["rounds_max"] == 2 and seen["params"] == {"rounds_max": 2}
    assert cli.check_package(root / "problems" / "toy") == [], "trimming the race must not break the frozen package"
    tokens = next(x for x in lines if x.startswith("demo: tokens"))
    assert "input 100" in tokens and "cache_read 1,000" in tokens and "有效 260" in tokens
    assert any(x.startswith("demo: time") for x in lines) and any("score_t0_R0 = 0.38" in x for x in lines)


def test_demo_full_uses_the_cheap_tier_of_a_configured_profile(tmp_path):
    home = tmp_path / "proj"
    home.mkdir()
    (home / "arkit.toml").write_text(
        '[agents.mine]\ncli = "mock"\nbin = "x"\n[agents.mine.tiers]\nstrong = { model = "big", effort = "high" }\n'
        'cheap = { model = "small", effort = "low" }\n[roles]\ndefault = "mine"\n', encoding="utf-8")
    rc, lines = run_demo(StubKit(tmp_path), full=True, directory=str(tmp_path / "demo"), start=home / "sub", rounds=3, routes=2)
    assert rc == 0 and lines[-1] == "demo: ok", lines
    root = tmp_path / "demo"
    plan = json.loads((root / "plans" / "demo.json").read_text(encoding="utf-8"))
    assert [s["cap"] for s in plan["steps"]] == ["solve", "finalize", "write"]
    assert plan["steps"][2]["params"] == {"journal": "TOYJ", "name": "toy", "content": 1, "polish": 1}
    seen = json.loads((root / "runs" / "toy" / "seen.json").read_text())
    assert seen["routes"] == 2 and seen["rounds_max"] == 3
    mine = seen["config"]["agents"]["mine"]
    assert mine["bin"] == "x" and all(mine["tiers"][t] == {"model": "small", "effort": "low"} for t in cli.TIERS)
    assert seen["config"]["roles"]["solve.route"] == "mine"


def test_demo_fails_cleanly(tmp_path, monkeypatch):
    rc, lines = run_demo(StubKit(tmp_path), agent="nobody", start=tmp_path)
    assert rc == 1 and lines[-1] == "demo: FAILED profile"
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x")
    rc, lines = run_demo(StubKit(tmp_path), agent="mock", directory=str(tmp_path / "full"), start=tmp_path)
    assert rc == 1 and lines[-1] == "demo: FAILED project" and (tmp_path / "full" / "x").exists()
    monkeypatch.setenv("STUB_FAIL", "solve")
    rc, lines = run_demo(StubKit(tmp_path), agent="mock", directory=str(tmp_path / "d2"), start=tmp_path)
    assert rc == 1 and lines[-1] == "demo: FAILED run demo"


def test_register_adds_both_commands():
    import argparse
    ap = argparse.ArgumentParser()
    cli.register(ap.add_subparsers(dest="cmd"))
    a = ap.parse_args(["selftest", "--keep"])
    assert a.keep is True and a.interrupt is False and a.timeout == 120 and callable(a.func)
    a = ap.parse_args(["demo", "--agent", "codex", "--full"])
    assert a.agent == "codex" and a.full is True and a.routes == 1 and a.rounds == 2 and callable(a.func)


# ------------------------------------------------------------------------------------------- the real kit

def _need_whole_kit():
    for mod in ("arkit.cli", "arkit.plan", "arkit.engine", "arkit.artifacts", "arkit.agents.mock",
                "arkit.caps.build.cap", "arkit.caps.solve.cap", "arkit.caps.finalize.cap", "arkit.caps.write.cap"):
        pytest.importorskip(mod)


def test_selftest_with_the_real_kit():
    _need_whole_kit()
    lines = []
    assert cli.selftest(say=lines.append) == 0, "\n".join(lines)
    assert lines[-1] == "selftest: ok"


def test_selftest_with_the_real_kit_survives_an_interruption():
    _need_whole_kit()
    lines = []
    assert cli.selftest(say=lines.append, interrupt=True) == 0, "\n".join(lines)
    assert any("interrupt" in x for x in lines)


def test_no_model_name_is_written_in_the_module_code(tmp_path, monkeypatch):
    """SPEC: model names never appear in code, only tiers. The built-in demo profile comes from the project template."""
    tmpl = tomllib.loads(cli.CONFIG_TEMPLATE.read_text(encoding="utf-8"))["agents"]
    named = {t["model"] for a in tmpl.values() for t in (a.get("tiers") or {}).values() if t.get("model")}
    assert named, "the template is expected to name the models of at least one CLI"
    for f in Path(cli.__file__).parent.rglob("*.py"):
        code = f.read_text(encoding="utf-8")
        assert not [m for m in named if f'"{m}"' in code or f"'{m}'" in code], f
    monkeypatch.setattr(cli.shutil, "which", lambda c: None)
    for name in ("claude", "codex", "agy"):
        got, prof, origin = cli.find_profile(name, tmp_path)
        want = {"model": "", "effort": "low", **tmpl[name]["tiers"]["cheap"]}
        assert got == name and prof["cli"] == name and all(prof["tiers"][t] == want for t in cli.TIERS)
    # a kit whose template is missing or unreadable still gives a usable profile: the account default, low effort
    monkeypatch.setattr(cli, "CONFIG_TEMPLATE", tmp_path / "absent.tmpl")
    assert cli.find_profile("claude", tmp_path)[1]["tiers"]["cheap"] == {"model": "", "effort": "low"}
    (tmp_path / "bad.tmpl").write_text("not = [toml", encoding="utf-8")
    monkeypatch.setattr(cli, "CONFIG_TEMPLATE", tmp_path / "bad.tmpl")
    assert cli.builtin_cheap("claude") == {"model": "", "effort": "low"}
