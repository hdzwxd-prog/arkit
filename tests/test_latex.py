"""arkit.latex: template selection, log parsing, the no-engine path (always) and real builds (when TeX exists)."""
import json
import os
from pathlib import Path

import pytest

from arkit import latex
from arkit.latex import build as B
from arkit.latex import pubstyle

HAS_TEX = B.detect()["engine"] is not None
needs_tex = pytest.mark.skipif(not HAS_TEX, reason="no LaTeX engine on PATH")
needs_fitz = pytest.mark.skipif(B._fitz() is None, reason="PyMuPDF not installed")


def _domain(tmp_path: Path) -> Path:
    d = tmp_path / "proj" / "domain"
    d.mkdir(parents=True)
    (d / "journals.json").write_text(json.dumps([
        {"id": "JA", "name": "Journal of Alpha Studies", "family": "aiaa"},
        {"id": "TB", "name": "Transactions on Beta", "family": "ieee"},
        {"id": "EC", "name": "Gamma Letters", "family": "elsevier"},
        {"id": "ODD", "name": "Odd Review", "family": "springer"},
        {"id": "OWN", "name": "Own Journal", "family": "ownfam"}]), encoding="utf-8")
    return d.parent


def test_families_shipped():
    assert set(latex.families()) >= {"aiaa", "article", "elsevier", "ieee"}
    for fam in latex.families():
        t = latex.template_info(fam)
        assert t["family"] == fam and not t["warnings"]
        for s in t["sections"]:
            assert (B.TEMPLATES / fam / s["file"]).is_file(), s
        assert t["ai_statement"]["marker"] in (B.TEMPLATES / fam / t["ai_statement"]["file"]).read_text(encoding="utf-8")
    assert not latex.template_info("article").get("pub")
    assert {latex.template_info(f)["pub"]["adapter"] for f in ("aiaa", "ieee", "elsevier")} == {"aiaa", "ieee", "elsevier"}


def test_template_selection(tmp_path):
    proj = _domain(tmp_path)
    assert latex.template_info("JA", proj)["family"] == "aiaa"
    assert latex.template_info("TB", proj)["journal_name"] == "Transactions on Beta"
    assert latex.template_info("ec", proj)["family"] == "elsevier"        # id match ignores case
    odd = latex.template_info("ODD", proj)
    assert odd["family"] == "article" and odd["warnings"]
    none = latex.template_info("NOPE", proj)                               # not in journals.json at all
    assert none["family"] == "article" and none["warnings"]
    with pytest.raises(ValueError):
        latex.template_info("bad_id", proj)
    with pytest.raises(ValueError):
        latex.template_info("../x", proj)


def test_init_paper_and_override(tmp_path):
    proj = _domain(tmp_path)
    p = latex.init_paper("TB", tmp_path / "p1", proj)
    main = (p / "main.tex").read_text(encoding="utf-8")
    assert "\\markboth{Transactions on Beta}" in main and "{{" not in main.replace("{{figs/}}", "")
    assert not (p / "template.json").exists() and (p / "figs" / "src").is_dir() and (p / "tables").is_dir()
    with pytest.raises(FileExistsError):
        latex.init_paper("TB", p, proj)
    # journal directory layered over its family: one file replaced, template.json merged
    o = proj / "domain" / "templates" / "EC"
    (o / "sections").mkdir(parents=True)
    (o / "sections" / "intro.tex").write_text("\\section{Background}\\label{sec:intro}\nX.\n", encoding="utf-8")
    (o / "template.json").write_text(json.dumps({"pub": {"column_width_bp": 250}, "note": "mine"}), encoding="utf-8")
    t = latex.template_info("EC", proj)
    assert t["pub"]["column_width_bp"] == 250 and t["pub"]["adapter"] == "elsevier" and t["note"] == "mine"
    p2 = latex.init_paper("EC", tmp_path / "p2", proj)
    assert "Background" in (p2 / "sections" / "intro.tex").read_text(encoding="utf-8")
    assert "\\journal{Gamma Letters}" in (p2 / "main.tex").read_text(encoding="utf-8")
    # self-contained journal directory with a family the kit does not ship
    s = proj / "domain" / "templates" / "OWN"
    s.mkdir(parents=True)
    (s / "template.json").write_text(json.dumps({"family": "ownfam", "class": "article"}), encoding="utf-8")
    (s / "main.tex").write_text("\\documentclass{article}\\begin{document}{{JOURNAL_NAME}}\\end{document}\n", encoding="utf-8")
    t = latex.template_info("OWN", proj)
    assert t["family"] == "ownfam" and not t["warnings"] and len(t["layers"]) == 1
    p3 = latex.init_paper("OWN", tmp_path / "p3", proj)
    assert "Own Journal" in (p3 / "main.tex").read_text(encoding="utf-8")


def test_parse_log_and_blg(tmp_path):
    log = "\n".join([
        "(./main.tex (./sections/intro.tex",
        "./sections/intro.tex:7: Undefined control sequence.",
        "l.7 \\foo",
        "",
        "Overfull \\hbox (12.5pt too wide) in paragraph at lines 9--11",
        ")",
        "LaTeX Warning: Reference `fig:x' on page 1 undefined on input line 12.",
        "",
        "LaTeX Warning: Citation `k1' on page 2 undefined on input line 3.",
        "",
        "LaTeX Warning: Label `eq:a' multiply defined.",
        "",
        "PA-DIMS: textwidth=469.75pt; columnwidth=469.75pt; textheight=650.43pt",
        "Output written on main.pdf (3 pages, 1234 bytes).",
    ])
    r = B.parse_log(log, tmp_path)
    assert r["errors"][0]["file"] == "sections/intro.tex" and r["errors"][0]["line"] == 7
    assert r["undefined_refs"] == ["fig:x"] and r["undefined_cites"] == ["k1"] and r["multiply_defined"] == ["eq:a"]
    assert r["overfull"][0]["amount_pt"] == 12.5 and r["overfull"][0]["lines"] == "9--11"
    assert r["dims"]["textwidth_pt"] == 469.75 and r["pages"] == 3
    b = B.parse_blg('Warning--I didn\'t find a database entry for "zz"\nI was expecting a `,\' or a `}\'---line 4 of file refs.bib\n')
    assert b["missing"] == ["zz"] and b["errors"][0]["line"] == 4


def test_no_engine_delivers_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ARKIT_LATEX_ENGINE", "none")
    assert B.detect()["engine"] is None
    paper = latex.fill_sample(latex.init_paper("ieee", tmp_path / "paper"))
    stale = tmp_path / "build"
    stale.mkdir()
    (stale / "main.pdf").write_bytes(b"%PDF-stale")
    r = latex.build(paper, "ieee")
    assert r["pdf"] is None and r["pages"] == 0 and r["page_images"] == [] and r["text"] is None
    assert r["skipped"] and "LaTeX" in r["skipped"]
    assert not (stale / "main.pdf").exists(), "a stale PDF must never survive a build"
    assert (stale / "BUILD_SKIPPED").is_file() and (paper / "main.tex").is_file()
    assert json.loads((stale / "compile.json").read_text(encoding="utf-8"))["ok"] is False
    assert latex.build.build(paper, "ieee")["skipped"]      # module call and function are the same thing


def test_forced_engine_missing(monkeypatch):
    monkeypatch.setenv("ARKIT_LATEX_ENGINE", "tectonic")
    monkeypatch.setenv("PATH", "")
    assert B.detect()["engine"] is None


def test_adapt_main_all_families():
    for fam in ("aiaa", "ieee", "elsevier"):
        info = latex.template_info(fam)
        main = (B.TEMPLATES / fam / "main.tex").read_text(encoding="utf-8")
        out = pubstyle.adapt_main(main, info["pub"], "Journal X")
        assert f"\\usepackage{{{Path(info['pub']['sty']).stem}}}" in out and "newtxmath" in out
        assert out.index("newtxmath") < out.index("\\usepackage{bm}")
        assert ("\\suppressfloats[t]" in out) == bool(info["pub"]["keep_suppressfloats"])
        assert (pubstyle.STY / info["pub"]["sty"]).read_bytes()[:3] != b"\xef\xbb\xbf"
    # a writer who split the package line still gets newtxmath; amsthm is moved before it
    main = (B.TEMPLATES / "ieee" / "main.tex").read_text(encoding="utf-8").replace(
        "\\usepackage{amsmath,amssymb,bm}", "\\usepackage{amsmath}\n\\usepackage{amssymb}\n\\usepackage{bm}\n\\usepackage{amsthm}")
    out = pubstyle.adapt_main(main, latex.template_info("ieee")["pub"], "J")
    assert "amssymb" not in out and out.index("{amsthm}") < out.index("{newtxmath}")
    with pytest.raises(RuntimeError):
        pubstyle.adapt_main("\\documentclass{book}\\begin{document}\\end{document}", latex.template_info("ieee")["pub"], "J")


def test_pub_styles_do_not_imitate_a_published_article():
    for f in pubstyle.STY.glob("*.sty"):
        t = f.read_text(encoding="utf-8").lower()
        assert "preprint" in t and "doi.org" not in t and "includegraphics" not in t


def test_float_and_equation_adapters(tmp_path):
    tex = ("\\begin{figure}[!t]\\centering\\includegraphics[width=6in]{a}\\caption{c}\\label{fig:a}\\end{figure}\n"
           "\\begin{table}[H]\\caption{t}\\label{tab:t}\\begin{tabular}{ll}a&b\\\\\\end{tabular}\\end{table}\n")
    log: list = []
    out = pubstyle.adapt_floats(tex, tmp_path, 240.0, {"tab:t"}, log)
    assert "\\begin{figure*}" in out and "\\begin{table*}" in out and len(log) == 2
    assert "\\pamtab{\\begin{tabular}" in pubstyle.wrap_tabulars(out)
    eq = "\\begin{equation}\\label{eq:a}\na = b \\qquad c = d\n\\end{equation}"
    assert "gathered" in pubstyle.eq_apply(eq, "gather")
    assert pubstyle.next_eq_mode(eq, None, 0.9).startswith("shrink:")
    lt = "\\begin{longtable}{ll}\\caption{N}\\label{tab:n}\\\\ a & b \\\\ \\end{longtable}"
    assert "\\begin{table*}" in pubstyle.adapt_longtable(lt)


@needs_tex
@pytest.mark.parametrize("family", ["aiaa", "article", "elsevier", "ieee"])
def test_build_each_family(tmp_path, family):
    paper = latex.fill_sample(latex.init_paper(family, tmp_path / "paper"))
    r = latex.build(paper, family)
    c = r["compile"]
    assert c["ok"], c["errors"][:3]
    assert c["clean"], (c["undefined_refs"], c["undefined_cites"])
    assert Path(r["pdf"]).is_file() and r["pages"] >= 1 and r["skipped"] is None and Path(r["log"]).is_file()
    assert c["dims"] and c["pdf"] == "main.pdf" and str(tmp_path) not in json.dumps(c)
    if B._fitz() is not None:
        assert len(r["page_images"]) == r["pages"] and all(Path(p).is_file() for p in r["page_images"])
        assert Path(r["text"]).read_text(encoding="utf-8").startswith("===== PAGE 1 =====\n")
        assert latex.make_grids(r["pdf"], tmp_path / "grids")


@needs_tex
def test_build_reports_errors_and_no_stale_pdf(tmp_path):
    paper = latex.fill_sample(latex.init_paper("article", tmp_path / "paper"))
    assert latex.build(paper, "article", views=False)["compile"]["ok"]
    (paper / "sections" / "intro.tex").write_text("\\section{Introduction}\\label{sec:intro}\n\\undefinedmacro \\cite{nokey}\n", encoding="utf-8")
    c = latex.build(paper, "article", views=False)["compile"]
    assert not c["ok"] and any("Undefined control sequence" in e["msg"] for e in c["errors"])
    assert c["errors"][0]["file"] == "sections/intro.tex" and "nokey" in c["undefined_cites"]


@needs_tex
def test_pdflatex_fallback_loop(tmp_path, monkeypatch):
    if not B.detect()["found"]["pdflatex"]:
        pytest.skip("no pdflatex")
    monkeypatch.setenv("ARKIT_LATEX_ENGINE", "pdflatex")
    paper = latex.fill_sample(latex.init_paper("article", tmp_path / "paper"))
    c = latex.build(paper, "article", views=False)["compile"]
    assert c["engine"] == "pdflatex" and c["clean"], c["errors"][:3]


@needs_tex
@pytest.mark.skipif(not os.environ.get("ARKIT_TEST_PUBSTYLE"), reason="set ARKIT_TEST_PUBSTYLE=1 (slow, needs extra fonts)")
@pytest.mark.parametrize("family", ["aiaa", "elsevier", "ieee"])
def test_published_look(tmp_path, family):
    paper = latex.fill_sample(latex.init_paper(family, tmp_path / "paper"))
    r = latex.build(paper, family, style="auto")
    assert r["compile"]["ok"] and Path(r["pdf"]).is_file()
    assert r["style"] == "published", r["warnings"]
