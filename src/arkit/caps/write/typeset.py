"""Typesetting of a paper directory through arkit.latex, and what stands in for it when there is no LaTeX.

    typeset(R, journal)  -> build/two_col.pdf, build/pages/pNN.png, build/text.txt   (or build/BUILD_SKIPPED + text from the source)
    deliver(R, journal)  -> final/paper.pdf, or final/paper.tex + final/BUILD_SKIPPED; final/source.zip
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from arkit import util

_INPUT = re.compile(r"\\(?:input|include)\{([^}]+)\}")
_COMMENT = re.compile(r"(?<!\\)((?:\\\\)*)%.*")       # an unescaped % to the end of its line (\\% is a line break followed by a comment)


def flatten(paper: Path, main: str = "main.tex", _depth: int = 0) -> str:
    """main.tex with every \\input put in place: one file a user can compile anywhere."""
    f = paper / main
    if not f.suffix:
        f = f.with_suffix(".tex")
    t = util.read_text(f, "") or ""
    t = "\n".join(l for l in t.split("\n") if not l.lstrip().startswith("%"))
    if _depth > 8:
        return t
    return _INPUT.sub(lambda m: flatten(paper, m.group(1), _depth + 1), t)


def detex(tex: str) -> str:
    """Readable running text of a LaTeX source, for the tools that read build/text.txt when no PDF exists."""
    t = tex.split("\\begin{document}", 1)[-1].split("\\end{document}", 1)[0]
    t = _COMMENT.sub(r"\1", t)                       # remarks to the author are not text of the paper
    t = re.sub(r"\\begin\{(equation|align|gather|multline)\*?\}.*?\\end\{\1\*?\}", " <EQ> ", t, flags=re.S)
    t = re.sub(r"\\(?:sub)*section\*?\{([^}]*)\}", r"\n\n\1\n\n", t)
    t = re.sub(r"\\caption(?:\[[^\]]*\])?\{", "\nFig. ", t)
    t = re.sub(r"\\(?:label|ref|eqref|cite\w*|includegraphics|bibliography\w*|input|vspace|hspace)\*?(?:\[[^\]]*\])?\{[^}]*\}", " ", t)
    t = re.sub(r"\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?", " ", t)
    t = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", t)
    t = re.sub(r"\\([%&_#$])", r"\1", t)
    t = t.replace("~", " ").replace("{", "").replace("}", "")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t)).strip() + "\n"


def _from_source(R: Path, why: str) -> None:
    out = R / "build"
    out.mkdir(exist_ok=True)
    shutil.rmtree(out / "pages", ignore_errors=True)        # pages of an older, successful build would show another text
    (out / "two_col.pdf").unlink(missing_ok=True)
    util.write_text(out / "text.txt", "===== PAGE 1 =====\n" + detex(flatten(R / "paper")))
    util.write_text(out / "BUILD_SKIPPED", why.strip() + "\n")


def typeset(R, journal: str, project=None) -> dict:
    """{"pdf": path|None, "pages": n, "skipped": bool (no LaTeX here, as opposed to a failed compilation), "why", "messages"}"""
    R = Path(R)
    out = {"pdf": None, "pages": 0, "skipped": False, "why": "", "messages": []}
    try:
        from arkit import latex
        r = latex.build(R / "paper", journal, project if project is not None else _project(R), out_dir=R / "build", style="auto")
    except ImportError as e:
        out.update(skipped=True, why=f"arkit.latex is not available ({e})")
        _from_source(R, out["why"])
        return out
    except (FileNotFoundError, ValueError, OSError, TimeoutError) as e:
        out.update(why=f"{type(e).__name__}: {e}")
        _from_source(R, out["why"])
        return out
    c = r.get("compile") or {}
    for k in ("errors", "undefined_refs", "undefined_cites", "multiply_defined"):
        out["messages"] += [f"{k} {e}" for e in (c.get(k) or [])[:15]]
    out["messages"] += [f"overfull {e}" for e in (c.get("overfull") or []) if isinstance(e, dict) and e.get("amount_pt", 0) > 5][:10]
    out["messages"] += [f"note {w}" for w in r.get("warnings") or []]
    if not r.get("pdf"):
        out.update(skipped=bool(r.get("skipped")), why=str(r.get("skipped") or "LaTeX stopped with errors (see above and build/*.log)"))
        _from_source(R, out["why"])
        return out
    (R / "build" / "BUILD_SKIPPED").unlink(missing_ok=True)
    shutil.copy2(r["pdf"], R / "build" / "two_col.pdf")
    out.update(pdf=str(R / "build" / "two_col.pdf"), pages=int(r.get("pages") or 0))
    if not r.get("text"):                                    # no PyMuPDF: the PDF is there, its text and page images are not
        util.write_text(R / "build" / "text.txt", "===== PAGE 1 =====\n" + detex(flatten(R / "paper")))
    return out


def _project(R: Path):
    """The project a paper directory belongs to (papers/<name>/ under the project root), for the journal's template."""
    for up in R.resolve().parents:
        if (up / "arkit.toml").is_file() or (up / "domain" / "journals.json").is_file():
            return up
    return None


def pages(d) -> list[str]:
    """Page images of a build or desk directory, for the agent call's `images`."""
    return [str(p) for p in sorted(Path(d).glob("p[0-9]*.png"))][:40]


def deliver(R, journal: str, project=None) -> dict:
    """Fill final/: the PDF, or the flattened source with the reason why there is no PDF; always the source as a zip."""
    R = Path(R)
    fin = R / "final"
    fin.mkdir(exist_ok=True)
    r = typeset(R, journal, project)
    for f in ("paper.pdf", "paper.tex", "BUILD_SKIPPED"):
        (fin / f).unlink(missing_ok=True)
    if r["pdf"]:
        shutil.copy2(r["pdf"], fin / "paper.pdf")
    else:
        util.write_text(fin / "paper.tex", flatten(R / "paper"))
        util.write_text(fin / "BUILD_SKIPPED", (r["why"] or "no PDF") + "\npaper.tex is the whole source in one file; "
                        "source.zip has it with figures and references. Compile it where LaTeX is installed.\n")
    with zipfile.ZipFile(fin / "source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((R / "paper").rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(R / "paper").as_posix())
    return r
