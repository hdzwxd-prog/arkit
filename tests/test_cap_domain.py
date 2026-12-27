"""Capability "domain": corpus ingest on PDFs made here, features and bands, the black-list count, the artifact
checks, and the whole capability offline on the real engine with the mock CLI, including a resume after a pause in
the middle.  No paper text is involved: every PDF is generated from the filler sentences below."""
import json
import random
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")
pytest.importorskip("numpy")

from arkit.artifacts import domain as domain_kind, domain_built  # noqa: E402
from arkit.caps.domain.tools import count, features, ingest      # noqa: E402

SUBJ = ("The proposed controller", "The nonlinear observer", "The guidance law", "The estimation filter", "The reference model",
        "The adaptive scheme", "The optimal trajectory", "The closed loop system", "The sliding surface", "The tracking error")
VERB = ("is designed for", "is compared with", "is derived from", "is applied to", "is verified against", "converges under",
        "remains bounded for", "is shown to improve", "depends on", "is robust to")
OBJ = ("the uncertain plant", "a bounded disturbance", "the measured output", "all initial conditions", "the linearized dynamics",
       "the actuator limits", "a time varying delay", "the nominal case", "the sampled data", "an unknown parameter")
TAIL = ("in finite time", "with a smaller overshoot", "without additional sensors", "for every test case", "at a lower cost",
        "in the presence of noise", "over the whole envelope", "as the gain increases", "within the given bounds", "during the maneuver")


def prose(rng, n):
    """n sentences that are all different, so that the parser does not take them for running heads."""
    out = []
    for _ in range(n):
        s = f"{rng.choice(SUBJ)} {rng.choice(VERB)} {rng.choice(OBJ)} {rng.choice(TAIL)}"
        out.append(s + (f", and {rng.choice(SUBJ).lower()} {rng.choice(VERB)} {rng.choice(OBJ)}." if rng.random() < 0.5 else "."))
    return " ".join(out)


def make_pdf(path, title, year, k=0, pages=3, publisher="Synthetic Press"):
    """A small paper-like PDF: large title, abstract, numbered sections, an equation, captions, references."""
    rng = random.Random(k)
    W = lambda s: textwrap.wrap(s, 88)  # noqa: E731
    body = [
        ["Abstract", *W(f"This paper presents a method for test case {k}. " + prose(rng, 8)),
         "I. Introduction", *W(prose(rng, 6) + " However, the stability margin is defined only for the nominal case."),
         *W(prose(rng, 6) + " The damaged word dened appears once in this paper.")],
        ["II. Problem Formulation", *W("The state vector is defined as follows. " + prose(rng, 5)), "x = A x + B u      (1)",
         *W("where the matrix is known and the input is bounded by the limit. " + prose(rng, 4)),
         "III. Simulation Results", *W(prose(rng, 6)), "Fig. 1 Tracking error of the vehicle.",
         *W(prose(rng, 3)), "Table 1 Parameters of the simulation.", *W(prose(rng, 4))],
        ["IV. Conclusion", *W(prose(rng, 6)), "References",
         *[f"[{i}] A. Author and B. Writer, Synthetic title number {i}, Journal of Tests, {year - i}." for i in range(1, 9)]],
    ]
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        y = 60
        if n == 0:
            page.insert_text((60, y), title, fontsize=17)
            page.insert_text((60, y + 22), "A. Author and B. Writer", fontsize=10)
            page.insert_text((60, y + 38), f"(c) {year} {publisher}. Vol. 4, No. 2", fontsize=8)
            y += 60
        for line in body[n % 3]:
            page.insert_text((60, y), line, fontsize=9)
            y += 12
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def make_domain(root, per=None, names=True):
    d = root / "domain"
    d.mkdir(parents=True, exist_ok=True)
    (d / "domain.md").write_text("# Synthetic test field\n\nKeywords: test\n", encoding="utf-8")
    (d / "journals.json").write_text(json.dumps([
        {"id": "AAA", "name": "Annals of Artificial Articles", "family": "elsevier"},
        {"id": "BBB", "name": "Bulletin of Bogus Results", "family": "ieee"},
        {"id": "CCC", "name": "Unused Journal", "family": "article"}]), encoding="utf-8")
    k = 0
    for j, n in ({"AAA": 5, "BBB": 5} if per is None else per).items():
        for i in range(n):
            k += 1
            make_pdf(d / "exemplars" / j / f"paper{i}.pdf", f"Synthetic Study Number {k} of Control Methods", 2012 + k, k)
    return d


def ingest_all(d):
    corpus = d / "corpus"
    items = [{**x, **ingest.guess(d / x["file"])} for x in ingest.list_pdfs(d)]
    ingest.assign_ids(items, [])
    rows = [ingest.index_row(it, ingest.extract(d / it["file"], corpus, it["paper_id"])) for it in items]
    features.dump(corpus / "index.json", rows)
    return corpus, rows


# ------------------------------------------------------------------------------------------------ tools

def test_guess_ids_and_corpus_format(tmp_path):
    d = make_domain(tmp_path, {"AAA": 2, "BBB": 1})
    make_pdf(d / "exemplars" / "BBB" / "0042_2019_BBB.pdf", "A Paper Whose File Name Is Already An Id", 2019)
    pdfs = ingest.list_pdfs(d)
    assert [x["journal"] for x in pdfs] == ["AAA", "AAA", "BBB", "BBB"]
    g = ingest.guess(d / "exemplars" / "AAA" / "paper0.pdf")
    assert g["title"] == "Synthetic Study Number 1 of Control Methods" and g["year"] == 2013 and g["pages"] == 3
    assert "Abstract" in g["excerpt"]
    corpus, rows = ingest_all(d)
    ids = [r["paper_id"] for r in rows]
    assert "0042_2019_BBB" in ids and "0043_2013_AAA" in ids             # numbering goes on after the highest id
    assert all(ingest.PID.match(i) and i.split("_")[2] == r["journal"] for i, r in zip(ids, rows))
    for r in rows:
        assert set(ingest.INDEX_KEYS) <= set(r) and r["txt"] == f"txt/{r['paper_id']}.txt" and r["png"] == f"png/{r['paper_id']}"
        t = (corpus / r["txt"]).read_text(encoding="utf-8")
        assert t.startswith("===== PAGE 1 =====\n") and t.count("===== PAGE ") == 3 and r["chars"] == len(t)
        assert sorted(f.name for f in (corpus / r["png"]).iterdir()) == ["p01.png", "p02.png", "p03.png"]
    pix = pymupdf.Pixmap(str(corpus / rows[0]["png"] / "p01.png"))
    assert abs(pix.width - round(595 * 105 / 72)) <= 2                    # 105 dpi
    again = ingest.extract(d / rows[0]["source"], corpus, rows[0]["paper_id"])
    assert again["skipped"] and again["chars"] == rows[0]["chars"]
    # a paper already indexed keeps its id when more arrive
    more = [{"file": rows[0]["source"], "journal": rows[0]["journal"], "year": 1999},
            {"file": "exemplars/AAA/new.pdf", "journal": "AAA", "year": 2021}]
    ingest.assign_ids(more, rows)
    assert more[0]["paper_id"] == rows[0]["paper_id"] and more[1]["paper_id"] == "0046_2021_AAA"


def test_supplied_metadata(tmp_path):
    d = make_domain(tmp_path, {"AAA": 1})
    (d / "exemplars" / "papers.json").write_text(json.dumps(
        [{"file": "paper0.pdf", "journal": "AAA", "year": 2001, "title": "Given Title", "doi": "10.1000/x", "cites": 7}]),
        encoding="utf-8")
    assert ingest.supplied_meta(d)["paper0"]["title"] == "Given Title"


def test_features_bands_vocab(tmp_path):
    d = make_domain(tmp_path, {"AAA": 4, "BBB": 3})
    corpus, rows = ingest_all(d)
    vocab, counts = features.build_vocab(corpus, rows)
    assert "defined" in vocab and "dened" not in vocab and vocab == sorted(vocab)   # ligature damage is not a word
    assert counts["defined"][1] == 7 and counts["defined"][0] >= 7
    features.dump(corpus / "vocab.json", vocab)
    feats, hard = features.build_feats(corpus, rows)
    assert len(feats) == 7 and len(features.FEATURES) == 48
    for r in feats:
        assert set(r) == set(features.FEATURES) | {"id", "j"} and r["j"] in ("AAA", "BBB")
    json.dumps(feats, allow_nan=False)                                      # no NaN reaches real_feats.json
    assert sum(v is not None for v in feats[0].values()) > 20
    b = features.bands(feats)
    assert set(b) == {"AAA", "BBB", "_all"} and b["_all"]["words_abstract"]["n"] == 7
    for band in b["AAA"].values():
        assert band["n"] <= 4 and band["p10"] <= band["p50"] <= band["p90"]
    h = hard[rows[0]["paper_id"]]
    assert h["pages"] == 3 and h["n_refs"] == 8 and h["n_figs"] == 1 and h["n_tables"] == 1 and h["words_body"] > 100
    rg = features.ranges(hard, rows, "AAA")
    assert rg["n"] == 4 and rg["pages"] == [3.0, 3.0] and rg["median"]["n_refs"] == 8 and "_note" in rg


def test_count_measure_and_cli(tmp_path):
    d = make_domain(tmp_path, {"AAA": 2, "BBB": 1})
    corpus, rows = ingest_all(d)
    texts = count.load_texts(corpus, "AAA")
    assert len(texts) == 2 and "===== PAGE" not in next(iter(texts.values()))
    m = count.measure(r"defined as follows", texts)
    assert m["papers"] == 2 and m["papers_share"] == 1.0 and m["hits"] >= 2 and m["per_10k_words"] > 0
    assert count.measure(r"\bdelve into\b", texts)["papers"] == 0
    with pytest.raises(count.re.error):
        count.measure("(", texts)
    tool = corpus / "_desk" / "tools" / "count.py"                          # where an agent finds it
    tool.parent.mkdir(parents=True)
    tool.write_bytes(open(count.__file__, "rb").read())
    r = subprocess.run([sys.executable, str(tool), "is defined", "--json"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and json.loads(r.stdout)["papers"] == 3


# ---------------------------------------------------------------------------------------------- artifacts

def test_domain_kind(tmp_path):
    d = make_domain(tmp_path, {})
    assert domain_kind.check(d) == []
    (d / "journals.json").write_text(json.dumps({"journals": [{"id": "A_B", "name": "x", "family": "ieee"}, {"id": "C"}]}),
                                     encoding="utf-8")
    bad = domain_kind.check(d)
    assert any("A_B" in b for b in bad) and any("name" in b for b in bad) and any("family" in b for b in bad)
    (d / "domain.md").write_text("", encoding="utf-8")
    assert any("domain.md" in b for b in domain_kind.check(d))
    assert domain_kind.check(tmp_path / "nowhere")


def test_untouched_skeleton_is_not_a_domain(tmp_path):
    """What `arkit init` lays down must not pass as a filled-in pack: placeholder journal, blank questionnaire."""
    import shutil
    import arkit.project
    d = tmp_path / "domain"
    shutil.copytree(Path(arkit.project.__file__).parent / "domain_skeleton", d)
    bad = domain_kind.check(d)
    assert any("EXAMPLE" in b and "占位" in b for b in bad) and any("9 个问题没有回答" in b for b in bad)
    assert domain_built.check(d) == bad                                        # the built kind inherits it
    (d / "journals.json").write_text(json.dumps([{"id": "RJ", "name": "Real Journal", "family": "article"}]), encoding="utf-8")
    md = (d / "domain.md").read_text(encoding="utf-8")
    assert md.count("答：") == 9
    # answers may sit on the line or under it; one left blank is named
    filled = md.replace("答：", "答：不确定", 7).replace("答：\n\n## 9.", "答：\n\n写在下一行的答案\n\n## 9.")
    (d / "domain.md").write_text(filled, encoding="utf-8")
    bad = domain_kind.check(d)
    assert len(bad) == 1 and "1 个问题" in bad[0] and "9. 其他" in bad[0] and "8." not in bad[0]
    (d / "domain.md").write_text(filled + "无\n", encoding="utf-8")
    assert domain_kind.check(d) == []
    (d / "journals.json").write_text(json.dumps([{"id": "RJ", "name": "Real Journal (请替换成真实期刊)", "family": "article"}]),
                                     encoding="utf-8")
    assert any("占位" in b for b in domain_kind.check(d))


def test_domain_built_kind(tmp_path):
    d = make_domain(tmp_path, {"AAA": 1, "BBB": 1})
    assert any("index.json" in b for b in domain_built.check(d))
    corpus, rows = ingest_all(d)
    bad = domain_built.check(d)
    assert len(bad) == 2 and all("profile.md" in b for b in bad)             # CCC has no papers and needs nothing
    for j in ("AAA", "BBB"):
        (d / "profiles" / j).mkdir(parents=True)
        (d / "profiles" / j / "profile.md").write_text("# p\n", encoding="utf-8")
    assert domain_built.check(d) == []
    make_pdf(d / "exemplars" / "CCC" / "late.pdf", "A Paper Added Later And Not Ingested", 2020)
    assert any("CCC" in b for b in domain_built.check(d))
    (corpus / rows[0]["txt"]).unlink()
    assert any(rows[0]["paper_id"] in b for b in domain_built.check(d))


# --------------------------------------------------------------------------- the capability on the engine

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")
from arkit import engine                                         # noqa: E402
from arkit.agents.mock import MockStatus                         # noqa: E402
from arkit.caps.domain import cap, mock                          # noqa: E402
from arkit.config import Project                                 # noqa: E402

CFG = {"roles": {"default": "mock"}}


def real_run(root, step="s1", **params):
    return engine.Run(Project(root, CFG), "domain", root / ".arkit" / "plans" / "t" / "steps" / step,
                      inputs={"domain": root / "domain"}, outputs={"domain_built": root / "domain"},
                      params=params, plan="t", step=step)


def spy(monkeypatch):
    calls, real = [], mock.respond

    def respond(call):
        calls.append(call["key"])
        return real(call)
    monkeypatch.setattr(mock, "respond", respond)
    return calls


def test_check_says_how_many_papers(tmp_path):
    d = make_domain(tmp_path, {"AAA": 5, "BBB": 2})
    proj = Project(tmp_path, CFG)
    bad = cap.check(proj, {"domain": d}, {})
    assert len(bad) == 1 and "BBB" in bad[0] and "2 篇" in bad[0] and "30–50" in bad[0]
    assert cap.check(proj, {"domain": d}, {"journals": ["AAA"]}) == []
    assert cap.check(proj, {"domain": d}, {"min_papers": 2}) == []
    empty = make_domain(tmp_path / "e", {})
    assert any("exemplars" in b for b in cap.check(Project(tmp_path / "e", CFG), {"domain": empty}, {"offline": "no"}))
    card = json.loads((cap.HERE / "card.json").read_text(encoding="utf-8"))
    text = json.dumps(card, ensure_ascii=False)
    assert "5 篇" in text and "30–50" in text and card["needs"]["python_extras"] == ["pymupdf", "numpy"]
    assert {r["role"]: r["tier"] for r in card["roles"]} == {"indexer": "cheap", "profiler": "standard"}


def test_end_to_end_offline(tmp_path, monkeypatch):
    d = make_domain(tmp_path)
    calls = spy(monkeypatch)
    run = real_run(tmp_path, card_batch=2)
    assert cap.check(run.project, run.inputs, run.params) == []
    out = cap.run(run)
    assert out["papers"] == 10 and out["new_papers"] == 10 and domain_built.check(d) == []
    assert sum(k.startswith("ingest/confirm/") for k in calls) == 1
    assert sum("/cards/" in k for k in calls) == 6 and sum("/reduce/" in k for k in calls) == 2
    corpus = d / "corpus"
    rows = json.loads((corpus / "index.json").read_text(encoding="utf-8"))
    assert [r["paper_id"] for r in rows][:2] == ["0001_2013_AAA", "0002_2014_AAA"]
    assert rows[0]["title"] == "Synthetic Study Number 1 of Control Methods" and rows[0]["source"] == "exemplars/AAA/paper0.pdf"
    feats = json.loads((corpus / "real_feats.json").read_text(encoding="utf-8"))
    assert len(feats) == 10 and len(feats[0]) == 50
    assert set(json.loads((corpus / "bands.json").read_text(encoding="utf-8"))) == {"AAA", "BBB", "_all"}
    assert "dened" not in json.loads((corpus / "vocab.json").read_text(encoding="utf-8"))
    assert (corpus / "vocab_counts.json").is_file() and (corpus / "AGENTS.md").is_file()
    for j in ("AAA", "BBB"):
        p = d / "profiles" / j
        assert out["journals"][j]["profile"] == "built" and out["journals"][j]["card_coverage"] == 1.0
        bl = json.loads((p / "blacklist.json").read_text(encoding="utf-8"))
        assert [e["kind"] for e in bl] == ["ai_tone"] and bl[0]["corpus_freq"]["papers"] == 0   # counted by script
        dropped = json.loads((p / "blacklist_dropped.json").read_text(encoding="utf-8"))
        assert len(dropped) == 2 and dropped[0]["corpus_freq"]["papers_share"] == 1.0 and "regular expression" in dropped[1]["why"]
        assert len(list((p / "lexicon").glob("*.md"))) == 10 and len(list((p / "cards").glob("*.json"))) == 5
        assert json.loads((p / "ranges.json").read_text(encoding="utf-8"))["n"] == 5
        assert (p / "patterns.json").is_file() and (p / "hardstats.json").is_file()
    assert any("只有 5 篇" in w for w in out["warnings"])                     # thin corpus is said, not hidden
    # nothing machine-specific is asked of the agent beyond the interpreter it must call
    task = json.loads(next((run.dir / "agents").glob("profile_AAA_reduce*.call.json")).read_text(encoding="utf-8"))["task"]
    assert "{{" not in task and "_desk/jobs/AAA_reduce_" in task

    # a second run with two more papers: only they are ingested, existing profiles are kept
    n = len(calls)
    for i in (7, 8):
        make_pdf(d / "exemplars" / "AAA" / f"paper{i}.pdf", f"Another Synthetic Study Number {i} of Filters", 2000 + i, i)
    out2 = cap.run(real_run(tmp_path, "s2", card_batch=2))
    assert out2["papers"] == 12 and out2["new_papers"] == 2 and out2["journals"]["AAA"]["profile"] == "kept"
    assert [k.split("/")[1] for k in calls[n:]] == ["confirm"]
    rows2 = json.loads((corpus / "index.json").read_text(encoding="utf-8"))
    assert {r["paper_id"] for r in rows} < {r["paper_id"] for r in rows2} and "0011_2007_AAA" in {r["paper_id"] for r in rows2}
    assert json.loads((d / "profiles" / "AAA" / "ranges.json").read_text(encoding="utf-8"))["n"] == 7
    out3 = cap.run(real_run(tmp_path, "s3", journals=["AAA"], reprofile=True, cards_max=4, card_batch=4))
    assert out3["journals"] == {"AAA": {**out3["journals"]["AAA"], "profile": "built", "cards": 4}}


def test_resume_after_pause_in_the_middle(tmp_path, monkeypatch):
    d = make_domain(tmp_path)
    calls, real, state = [], mock.respond, {"stop": True}

    def respond(call):
        if state["stop"] and "/reduce/" in call["key"] and "/BBB/" in call["key"]:
            raise MockStatus("quota", "mock: out of quota")
        calls.append(call["key"])
        return real(call)
    monkeypatch.setattr(mock, "respond", respond)
    with pytest.raises(engine.Paused):
        cap.run(real_run(tmp_path, card_batch=3, max_parallel=1))
    first = list(calls)
    assert sum("/cards/" in k for k in first) == 4 and any("/AAA/reduce/" in k for k in first)
    assert (d / "profiles" / "AAA" / "profile.md").is_file() and not (d / "profiles" / "BBB" / "profile.md").exists()
    assert domain_built.check(d) != []
    with pytest.raises(engine.Paused):                       # still on hold: nothing is called
        cap.run(real_run(tmp_path, card_batch=3, max_parallel=1))
    assert calls == first
    state["stop"] = False
    assert engine.release_hold(Project(tmp_path, CFG), "mock")
    out = cap.run(real_run(tmp_path, card_batch=3, max_parallel=1))
    assert [k.split("/")[1:3] for k in calls[len(first):]] == [["BBB", "reduce"]]      # only the unfinished call
    assert out["papers"] == 10 and domain_built.check(d) == []
    assert out["journals"]["BBB"]["profile"] == "built" and out["journals"]["AAA"]["profile"] in ("built", "kept")


def test_resume_after_fault_at_the_first_call(tmp_path, monkeypatch):
    d = make_domain(tmp_path, {"AAA": 5})
    faults = tmp_path / "faults.json"
    faults.write_text(json.dumps({"*": ["quota"]}), encoding="utf-8")
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    with pytest.raises(engine.Paused):
        cap.run(real_run(tmp_path))
    assert not (d / "corpus" / "index.json").exists()
    assert engine.release_hold(Project(tmp_path, CFG), "mock")
    assert cap.run(real_run(tmp_path))["papers"] == 5 and domain_built.check(d) == []


def test_dry_run_without_pdfs_then_real_papers(tmp_path):
    d = make_domain(tmp_path, {})
    run = real_run(tmp_path)
    assert cap.check(run.project, run.inputs, run.params) == []          # mock agents and no PDF: a dry run
    out = cap.run(run)
    assert out["synthetic"] and out["papers"] == 15 and domain_built.check(d) == []
    rows = json.loads((d / "corpus" / "index.json").read_text(encoding="utf-8"))
    assert all(r["source"] == "synthetic:mock" for r in rows)
    assert "not a publication" in (d / "corpus" / rows[0]["txt"]).read_text(encoding="utf-8")
    assert (d / "profiles" / "AAA" / "SYNTHETIC").is_file() and any("合成" in w for w in out["warnings"])
    assert len(json.loads((d / "corpus" / "real_feats.json").read_text(encoding="utf-8"))) == 15
    # the user then supplies papers: nothing made up survives
    for i in range(5):
        make_pdf(d / "exemplars" / "AAA" / f"real{i}.pdf", f"A Real Looking Study Number {i} of Estimators", 2010 + i, 50 + i)
    out = cap.run(real_run(tmp_path, "s2"))
    rows = json.loads((d / "corpus" / "index.json").read_text(encoding="utf-8"))
    assert not out["synthetic"] and len(rows) == 5 and all(r["source"].startswith("exemplars/AAA/") for r in rows)
    assert out["journals"]["AAA"]["profile"] == "built" and not (d / "profiles" / "AAA" / "SYNTHETIC").exists()
    assert not (d / "profiles" / "BBB").exists() and domain_built.check(d) == []
    # with a real agent configured, an empty exemplars/ is a problem, not a dry run
    proj = Project(tmp_path / "x", {"roles": {"default": "claude"}})
    assert any("exemplars" in b for b in cap.check(proj, {"domain": make_domain(tmp_path / "x", {})}, {}))


class Kill(BaseException):
    """Stands for the worker process being killed: nothing may catch it."""


def test_profile_install_survives_a_kill_at_every_write(tmp_path, monkeypatch):
    """profile.md marks a profile as installed, so it must be the last thing written: a kill at any write of the
    install leaves a profile that neither the check nor a resumed run takes for finished, and the resumed run
    completes it to exactly what an undisturbed run gives."""
    d = make_domain(tmp_path, {"AAA": 5})
    dst = d / "profiles" / "AAA"
    cap.run(real_run(tmp_path))
    listing = lambda: {f.relative_to(dst).as_posix(): f.read_bytes() for f in dst.rglob("*") if f.is_file()}  # noqa: E731
    ref = listing()
    assert "profile.md" in ref and "hardstats.json" in ref and "SYNTHETIC" not in ref and len(ref) > 15
    rows = json.loads((d / "corpus" / "index.json").read_text(encoding="utf-8"))
    real_w, real_d, n = cap.util.write_bytes, cap.features.dump, {"left": -1, "seen": 0}

    def tick(path):
        n["seen"] += 1
        n["left"] -= 1
        if n["left"] == 0:
            Path(path).write_bytes(b"")                    # the kill came after the open: a 0-byte file is left
            raise Kill
    monkeypatch.setattr(cap.util, "write_bytes", lambda path, data: (tick(path), real_w(path, data))[1])
    monkeypatch.setattr(cap.features, "dump", lambda path, obj: (tick(path), real_d(path, obj))[1])
    p = cap._params({})
    cap._install(d, "AAA", rows, p)
    writes = n["seen"]
    assert writes > 15 and listing() == ref
    for k in range(1, writes + 1):
        n["left"] = k
        with pytest.raises(Kill):
            cap._install(d, "AAA", rows, p, synthetic=(k % 2 == 0))
        left = listing()
        # either nothing counts as installed, or (kill at the very last write) the 0-byte profile.md is seen as such
        assert not cap._built(dst) and any("profile.md" in b for b in domain_built.check(d)), k
        assert not left.get("profile.md"), k
        n["left"] = -1
        out = cap.run(real_run(tmp_path, "s2"))            # the resume: no agent is called again, the install is redone
        assert out["journals"]["AAA"]["profile"] == "built" and listing() == ref and domain_built.check(d) == [], k


def test_synthetic_marker_is_never_behind_the_profile(tmp_path, monkeypatch):
    """A dry-run profile carries SYNTHETIC from before the moment it counts as installed."""
    d = make_domain(tmp_path, {})
    seen, real = [], cap._put

    def put(src, dstf):
        if dstf.name == "profile.md":
            seen.append((dstf.parent / "SYNTHETIC").is_file())
        return real(src, dstf)
    monkeypatch.setattr(cap, "_put", put)
    assert cap.run(real_run(tmp_path))["synthetic"] and seen and all(seen)
    # an empty profile.md (a kill during an older, non-atomic install) is not a profile: it is rebuilt, not "kept"
    (d / "profiles" / "AAA" / "profile.md").write_bytes(b"")
    out = cap.run(real_run(tmp_path, "s2"))
    assert out["journals"]["AAA"]["profile"] == "built" and out["journals"]["BBB"]["profile"] == "kept"
    assert (d / "profiles" / "AAA" / "profile.md").stat().st_size > 0 and (d / "profiles" / "AAA" / "SYNTHETIC").is_file()
