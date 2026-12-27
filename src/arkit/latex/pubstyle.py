r"""Published-look two-column build of a finished paper (optional; `arkit.latex.build(..., style="published")`).

The paper source is untouched.  It is copied to <pub_dir>/src and adapted:
  * class/style lines -> the family's pub style (latex/pub/*.sty), chosen by the template's "pub" block;
  * floats are re-sized for two columns: a figure whose graphic is wider than ~1.25 column widths at its natural
    size becomes figure* (full width), otherwise it is set to the column; tables/algorithms that overflow a column
    after the first pass become table*/algorithm*;
  * longtable -> tabular inside table* (longtable cannot run in two-column mode);
  * \clearpage-based float barriers of the submission layout are neutralised;
  * where the family asks for it: drop cap on the first word of the Introduction; nomenclature (any source
    format) re-set as hanging-indent entries in the column;
  * display equations that overflow the column are split at top-level break points or shrunk (never below 0.6).
Text, numbers, equations and references are not changed.

The styles print "Author preprint" and no volume, issue, DOI, dates or publisher logo: the result must not pass
for a published article.  They need newtxtext/newtxmath, microtype, titlesec, caption, fancyhdr, etoolbox, plus
lettrine (aiaa), the URW Classico font `uop` (ieee), XCharter (elsevier) and an xfp-capable LaTeX.  If one is
missing the build reports errors and the caller keeps the submission PDF.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from arkit import util

STY = Path(__file__).resolve().parent / "pub"
WIDE_FACTOR = 1.25
_MATH = r"\\usepackage\{amsmath,amssymb,bm\}"


def _name_def(journal_name: str) -> str:
    return "\\makeatletter\\def\\pa@journalname{" + journal_name + "}\\makeatother\n"


# --------------------------------------------------------------------------- main.tex
def adapt_main(main: str, pub: dict, journal_name: str = "") -> str:
    """Swap the class and math packages for the published look.  `pub` is the template's "pub" block:
    {adapter: aiaa|ieee|elsevier, sty, column_width_bp, dropcap, nomenclature, keep_suppressfloats, preamble}.
    Writers rewrite preambles, so each adapter has a fallback for split package lines and fails with a clear
    RuntimeError (the caller then keeps the submission PDF) when the class line is not recognisable."""
    adapter, sty = pub["adapter"], Path(pub["sty"]).stem
    pre = (pub.get("preamble") or "") + ("\n" if pub.get("preamble") else "")
    newtx = "\\usepackage[xcharter]{newtxmath}" if adapter == "elsevier" else "\\usepackage{newtxmath}"
    if adapter == "aiaa":
        main = re.sub(r"\\IfFileExists\{new-aiaa\.cls\}\{%.*?\n\}\{%.*?\n\}\s*\n",
                      lambda _: "\\documentclass[twocolumn]{article}\n" + pre + _name_def(journal_name)
                      + f"\\usepackage{{{sty}}}\n", main, count=1, flags=re.S)
        main = main.replace("\\usepackage{aiaa-fallback}", "")
        if f"\\usepackage{{{sty}}}" not in main:
            raise RuntimeError("aiaa: class block (\\IfFileExists{new-aiaa.cls}...) not found in main.tex")
    elif adapter == "ieee":
        main = re.sub(r"\\documentclass\[[^\]]*\]\{IEEEtran\}",
                      lambda _: "\\documentclass[twocolumn,twoside]{article}\n" + pre + _name_def(journal_name)
                      + f"\\usepackage{{{sty}}}", main, count=1)
        if f"\\usepackage{{{sty}}}" not in main:
            raise RuntimeError("ieee: \\documentclass[...]{IEEEtran} not found in main.tex")
    elif adapter == "elsevier":
        names = [re.sub(r"\\\w+\{[^}]*\}|\\\w+", "", n).strip()
                 for n in re.findall(r"\\author(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", main)]
        run = (names[0] + (" et al." if len(names) > 1 else "")) if names else "Author et al."
        main = re.sub(r"\\documentclass\[[^\]]*\]\{elsarticle\}",
                      lambda _: "\\documentclass[final,5p,twocolumn]{elsarticle}\n" + pre + f"\\usepackage{{{sty}}}\n"
                                f"\\makeatletter\\def\\pa@runauthor{{{run}}}\\makeatother", main, count=1)
        if f"\\usepackage{{{sty}}}" not in main:
            raise RuntimeError("elsevier: \\documentclass[...]{elsarticle} not found in main.tex")
    else:
        raise RuntimeError(f"unknown pub adapter {adapter!r}")
    # newtxmath supplies the AMS symbols; it must follow amsmath and precede bm
    main = re.sub(_MATH, lambda _: "\\usepackage{amsmath}" + newtx + "\\usepackage{bm}", main, count=1)
    if "newtxmath" not in main:  # the writer split the packages: amssymb dropped, newtxmath after amsmath
        main = re.sub(r"\\usepackage\{amssymb,\s*", r"\\usepackage{", main)
        main = re.sub(r"\\usepackage\{amssymb\}\s*\n", "", main)
        main = re.sub(r"(\\usepackage(\[[^\]]*\])?\{amsmath\}[^\n]*\n)", lambda m: m.group(1) + newtx + "\n", main, count=1)
    if "newtxmath" not in main:
        raise RuntimeError(f"{adapter}: math package line (amsmath) not found in main.tex")
    # neutralise float barriers / page clears defined for the one-column layout
    extra = ["% --- pubstyle: two-column float policy ---",
             "\\providecommand\\pacurfloat{none}\\newsavebox{\\patabbox}",
             "\\providecommand\\appendices{\\appendix}",  # IEEEtran command that sources keep using after the class swap
             "\\makeatletter\\newcommand\\pashrink[1]{\\fontsize{\\fpeval{\\f@size*#1}}{\\the\\baselineskip}\\selectfont}\\makeatother",
             "\\newcommand\\pamtab[1]{\\sbox\\patabbox{#1}\\typeout{PA-TABW \\pacurfloat\\space\\the\\wd\\patabbox}\\usebox\\patabbox}",
             "\\renewcommand{\\topfraction}{0.9}\\renewcommand{\\bottomfraction}{0.6}",
             "\\renewcommand{\\textfraction}{0.08}\\renewcommand{\\floatpagefraction}{0.8}",
             "\\renewcommand{\\dbltopfraction}{0.9}\\renewcommand{\\dblfloatpagefraction}{0.8}",
             "\\setcounter{topnumber}{3}\\setcounter{bottomnumber}{2}\\setcounter{totalnumber}{4}\\setcounter{dbltopnumber}{2}"]
    for name in re.findall(r"\\newcommand\{?\\(\w+)\}?[^\n]*?(?:clearpage|newpage)", main):
        extra.append(f"\\renewcommand{{\\{name}}}{{}}")
    main = main.replace("\\begin{document}", "\n".join(extra) + "\n\\begin{document}", 1)
    if not pub.get("keep_suppressfloats"):  # a title set in the first column keeps page-1 top floats barred
        main = main.replace("\\suppressfloats[t]", "")
    # amsthm must precede newtxmath (both define \openbox): theorem papers load it late
    return hoist_amsthm(main)


NEWTX_RE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\{newtxmath\}")
PKG_RE = re.compile(r"\\usepackage(\[[^\]]*\])?\{([^}]*)\}")


def hoist_amsthm(main: str) -> str:
    """amsthm must be loaded before newtxmath (both define \\openbox). Works for any newtxmath option list
    ([xcharter] in the Elsevier build) and for amsthm inside a comma list (\\usepackage{amsmath,amsthm})."""
    m = NEWTX_RE.search(main)
    if not m:
        return main
    found, opt = False, ""

    def drop(mm):
        nonlocal found, opt
        pk = [x.strip() for x in mm.group(2).split(",")]
        if "amsthm" not in pk:
            return mm.group(0)
        if mm.start() < m.start():          # already before newtxmath: fine as is
            return mm.group(0)
        found = True
        if len(pk) == 1:
            opt = mm.group(1) or ""
        rest = [x for x in pk if x and x != "amsthm"]
        return f"\\usepackage{mm.group(1) or ''}{{{','.join(rest)}}}" if rest else ""
    main2 = PKG_RE.sub(drop, main)
    if not found:
        return main
    m2 = NEWTX_RE.search(main2)
    return main2[:m2.start()] + f"\\usepackage{opt}{{amsthm}}" + main2[m2.start():]


# --------------------------------------------------------------------------- floats
ENV_RE = re.compile(r"\\begin\{(figure|table|algorithm)(\*?)\}(\[[^\]]*\])?(.*?)\\end\{\1\2\}", re.S)


def graphic_width_bp(paperdir: Path, name: str) -> float | None:
    from arkit.latex.build import _fitz
    fitz = _fitz()
    if fitz is None:  # without PyMuPDF a figure with no explicit width keeps its source width
        return None
    for cand in [paperdir / "figs" / name, paperdir / "figs" / f"{name}.pdf", paperdir / name, paperdir / f"{name}.pdf"]:
        if cand.is_file() and cand.suffix.lower() == ".pdf":
            with fitz.open(cand) as d:
                return d[0].rect.width
        if cand.is_file() and cand.suffix.lower() in (".png", ".jpg", ".jpeg"):
            return None
    return None


UNIT_BP = {"in": 72.0, "cm": 72 / 2.54, "mm": 72 / 25.4, "pt": 72 / 72.27, "bp": 1.0}


def abs_width_bp(gopt: str | None) -> float | None:
    m = re.search(r"width=\s*([0-9.]+)\s*(in|cm|mm|pt|bp)\b", gopt or "")
    return float(m.group(1)) * UNIT_BP[m.group(2)] if m else None


def fit_graphic(gopt: str | None, gname: str, paperdir: Path, colw: float) -> str:
    """One-column figure: an absolute width wider than the column, or no width with a wider
    drawing, becomes width=\\columnwidth."""
    gopt = gopt or ""
    w = abs_width_bp(gopt)
    if w is not None:
        if w > colw:
            gopt = re.sub(r"width=\s*[0-9.]+\s*(in|cm|mm|pt|bp)\b", r"width=\\columnwidth", gopt)
    elif "width" not in gopt and "height" not in gopt and "scale" not in gopt:
        nat = graphic_width_bp(paperdir, gname)
        if nat and nat > colw:
            gopt = "[width=\\columnwidth" + ("," + gopt[1:] if gopt else "]")
    return "\\includegraphics" + gopt + "{" + gname + "}"


def adapt_floats(tex: str, paperdir: Path, colw: float, force_wide: set[str], log: list) -> str:

    def repl(m: re.Match) -> str:
        env, star, opt, body = m.group(1), m.group(2), m.group(3) or "", m.group(4)
        lab = re.search(r"\\label\{([^}]*)\}", body)
        key = lab.group(1) if lab else f"{env}@{m.start()}"
        wide = bool(star)
        if env == "figure":
            gws = []
            for gopt, gname in re.findall(r"\\includegraphics(\[[^\]]*\])?\{([^}]*)\}", body):
                w = abs_width_bp(gopt) or graphic_width_bp(paperdir, gname)
                if w:
                    gws.append(w)
            n_side = len(re.findall(r"\\begin\{minipage\}|\\subfloat|\\begin\{subfigure\}", body))
            natural = sum(gws) if n_side > 1 else (max(gws) if gws else 0)
            wide = wide or natural > WIDE_FACTOR * colw or n_side > 1
        if key in force_wide:
            wide = True
        body = "\\gdef\\pacurfloat{" + key + "}" + body
        if wide:
            body = re.sub(r"\\(columnwidth|linewidth|figcolw)\b", r"\\textwidth", body) if env == "figure" else body
            log.append(f"{key}: {env}*")
            return f"\\begin{{{env}*}}[tbp]{body}\\gdef\\pacurfloat{{none}}\\end{{{env}*}}"
        # one column: everything is scaled to the column
        body = re.sub(r"(width=\s*)([0-9.]*)\\(textwidth|figcolw|linewidth)", lambda mm: f"{mm.group(1)}{mm.group(2)}\\columnwidth", body)
        if env == "figure":
            body = re.sub(r"\\includegraphics(\[[^\]]*\])?\{([^}]*)\}",
                          lambda mm: fit_graphic(mm.group(1), mm.group(2), paperdir, colw), body)
        o = opt if opt and "H" not in opt else "[tbp]"
        return f"\\begin{{{env}}}{o}{body}\\gdef\\pacurfloat{{none}}\\end{{{env}}}"

    return ENV_RE.sub(repl, tex)


LONGTABLE_RE = re.compile(r"\\begin\{longtable\}(\{(?:[^{}]|\{[^{}]*\})*\})(.*?)\\end\{longtable\}", re.S)


def adapt_longtable(tex: str) -> str:
    def repl(m):
        spec, body = m.group(1), m.group(2)
        cap = re.search(r"\\caption\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", body)
        lab = re.search(r"\\label\{[^}]*\}", body)
        # keep the first header block only, drop repeated heads/feet
        parts = re.split(r"\\endfirsthead|\\endhead|\\endfoot|\\endlastfoot", body)
        if len(parts) > 1:
            first, rest = parts[0], parts[-1]
            # rows between \endfirsthead and \endhead are the continuation head: drop
            body2 = first + rest
        else:
            body2 = body
        body2 = re.sub(r"\\caption\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}\s*(\\label\{[^}]*\})?\s*(\\\\)?", "", body2, count=1)
        capl = f"\\caption{{{cap.group(1)}}}" if cap else ""
        return (f"\\begin{{table*}}[tbp]\\centering{capl}{lab.group(0) if lab else ''}\n"
                f"\\begin{{tabular}}{spec}{body2}\\end{{tabular}}\\end{{table*}}")
    return LONGTABLE_RE.sub(repl, tex)


def adapt_intro_dropcap(tex: str) -> str:
    m = re.search(r"\\section\{[^}]*\}(\s*\\label\{[^}]*\})?\s*\n\s*([A-Z])([a-z]+)", tex)
    if not m:
        return tex
    s, e = m.start(2), m.end(3)
    return tex[:s] + f"\\lettrine[lines=2,findent=1pt,nindent=0pt]{{{m.group(2)}}}{{{m.group(3).upper()}}}" + tex[e:]


def _braced(t: str, i: int) -> tuple[str, int]:
    """Content of the brace group starting at t[i] == '{', and the index after it."""
    depth = 0
    for k in range(i, len(t)):
        depth += {"{": 1, "}": -1}.get(t[k], 0)
        if depth == 0:
            return t[i + 1:k], k + 1
    raise ValueError("unbalanced")


def adapt_nomenclature(tex: str) -> str:
    """The submission layouts write the nomenclature as tabulars, side-by-side minipages, tabbing or
    custom \\nomitem macros sized for a 6.5 in page. Re-set every entry as a hanging-indent paragraph in
    the column (breaks across columns, like a published AIAA nomenclature)."""
    head = "\\section*{Nomenclature}"
    if head not in tex:
        return tex
    pre, body = tex.split(head, 1)
    out: list[str] = []
    for raw in body.splitlines():
        line = re.sub(r"(?<!\\)%.*", "", raw).strip()
        if not line:
            continue
        if re.match(r"\\(newcommand|renewcommand|def)\b", line):
            continue
        m = re.match(r"\\nomhead\s*\{(.*)\}\s*$", line)
        if m:
            out.append(("h", m.group(1), ""))
            continue
        m = re.match(r"\\nom\w*\s*\{", line)
        if m:
            try:
                a, k = _braced(line, m.end() - 1)
                b, _ = _braced(line, line.index("{", k))
                out.append(("e", a, b))
                continue
            except ValueError:
                pass
        m = re.match(r"\\multicolumn\{\d+\}\{(?:[^{}]|\{[^{}]*\})*\}\{(.*)\}\s*\\\\", line)
        if m:
            out.append(("h", re.sub(r"^\\textit\{(.*)\}$", r"\1", m.group(1).strip()), ""))
            continue
        m = re.match(r"(.+?)\s*\\>\s*=\s*(?:\\>)?\s*(.*?)\s*(\\\\(\[[^\]]*\])?)?\s*$", line)
        if m:
            out.append(("e", m.group(1), m.group(2)))
            continue
        m = re.match(r"(?!\\(begin|end|hspace|noindent|newcommand|renewcommand|setlength|vspace)\b)(.+?)\s*&\s*(.*?)\s*\\\\(\[[^\]]*\])?\s*$", line)
        if m and "&" not in m.group(3):
            out.append(("e", m.group(2), m.group(3)))
            continue
        m = re.search(r"\\textit\{([^}]*)\}\s*(.*)$", line)
        if m and not re.match(r"\\(begin|end)", line):
            rest = re.sub(r"^\\par\s*|\\par\s*$|\\\\(\[[^\]]*\])?\s*$", "", m.group(2)).strip()
            out.append(("h", m.group(1), rest))
    entries = [o for o in out if o[0] == "e"]
    if len(entries) < 3:
        return tex
    L = [head, "\\begingroup\\footnotesize\\raggedright\\setlength\\parindent{0pt}\\setlength\\parskip{0pt}%",
         "\\newcommand\\panom[2]{\\par\\hangindent=6.4em\\hangafter=1\\sbox0{#1}%",
         "\\ifdim\\wd0>5.2em\\usebox0\\ =\\ \\else\\makebox[5.2em][l]{\\usebox0}\\makebox[1.2em][c]{=}\\fi\\ignorespaces #2}%"]
    for kind, a, b in out:
        if kind == "e":
            L.append(f"\\panom{{{a}}}{{{b}}}")
        else:
            L.append(f"\\par\\vspace{{3pt}}\\textit{{{a}}}" + (f" {b}" if b else "") + "\\par\\vspace{1pt}")
    L.append("\\par\\endgroup\\vspace{6pt}")
    return pre + "\n".join(L) + "\n"


# --------------------------------------------------------------------------- build
def wrap_tabulars(tex: str) -> str:
    r"""Wrap each top-level tabular/tabular* in \pamtab{...} so its width is logged (PA-TABW)."""
    out, i = [], 0
    depth, start = 0, None
    for m in re.finditer(r"\\(begin|end)\{(tabular\*?)\}", tex):
        if m.group(1) == "begin":
            if depth == 0:
                start = m.start()
            depth += 1
        else:
            depth -= 1
            if depth == 0 and start is not None:
                out.append(tex[i:start])
                out.append("\\pamtab{" + tex[start:m.end()] + "}")
                i, start = m.end(), None
    out.append(tex[i:])
    return "".join(out)


def _top_level_cuts(body: str, pattern: str) -> list[int]:
    """Start offsets of `pattern` matches outside braces and nested environments."""
    cuts, depth, env = [], 0, 0
    tokens = re.finditer(r"\\begin\{[^}]*\}|\\end\{[^}]*\}|\\left\b|\\right\b|[{}]|" + pattern, body)
    for m in tokens:
        t = m.group(0)
        if t == "{":
            depth += 1
        elif t == "}":
            depth -= 1
        elif t.startswith("\\begin") or t == "\\left":
            env += 1
        elif t.startswith("\\end") or t == "\\right":
            env -= 1
        elif depth == 0 and env == 0:
            cuts.append(m.start())
    return cuts


def eq_split(eq: str, how: str) -> str | None:
    """Break an over-wide single-number `equation` into lines without changing its content:
    'gather' at top-level \\qquad separators, 'multline' before top-level +/- terms that start a
    source line. None if the equation has no such break points."""
    if how == "alignbreak":
        m = re.fullmatch(r"\\begin\{align(\*?)\}(.*)\\end\{align\1\}", eq, re.S)
        if not m:
            return None
        body = m.group(2)
        cuts = [c for c in _top_level_cuts(body, r"\n[ \t]*[-+]") if body[:c].strip()
                and not re.search(r"\\\\\s*$", body[:c])]
        if not cuts:
            return None
        out, i = [], 0
        for c in cuts:
            out.append(body[i:c].rstrip() + " \\nonumber\\\\\n&\\qquad")
            i = c + 1
        out.append(body[i:])
        return f"\\begin{{align{m.group(1)}}}" + "".join(out) + f"\\end{{align{m.group(1)}}}"
    m = re.fullmatch(r"\\begin\{equation(\*?)\}(.*)\\end\{equation\1\}", eq, re.S)
    if not m:
        return None
    star, body = m.group(1), m.group(2)
    lab = re.search(r"\\label\{[^}]*\}", body)
    label = lab.group(0) if lab else ""
    body = body.replace(label, "") if label else body
    if how == "gather":
        cuts = [mm for mm in re.finditer(r"\\q?quad\b", body) if mm.start() in set(_top_level_cuts(body, r"\\q?quad\b"))]
        if not cuts:
            return None
        parts, i = [], 0
        for mm in cuts:
            parts.append(body[i:mm.start()].strip())
            i = mm.end()
        parts.append(body[i:].strip())
        return (f"\\begin{{equation{star}}}{label}\n\\begin{{gathered}}\n" + " \\\\\n".join(parts)
                + f"\n\\end{{gathered}}\n\\end{{equation{star}}}")
    cuts = [c for c in _top_level_cuts(body, r"\n[ \t]*[-+]") if body[:c].strip()]
    if not cuts:
        return None
    out, i = [], 0
    for c in cuts:
        out.append(body[i:c].rstrip())
        i = c
    out.append(body[i:])
    return f"\\begin{{multline{star}}}{label}\n" + " \\\\".join(out).strip() + f"\n\\end{{multline{star}}}"


def eq_apply(eq: str, mode: str) -> str:
    """mode: 'gather' | 'multline' | 'alignbreak' | 'shrink:f', optionally '<split>+shrink:f'."""
    out = eq
    for part in mode.split("+"):
        if part in ("gather", "multline", "alignbreak"):
            out = eq_split(out, part) or out
        elif part.startswith("shrink:"):
            out = "{\\pashrink{" + part.split(":")[1] + "}" + out + "}"
    return out


def next_eq_mode(eq: str, prev: str | None, f: float) -> str:
    if prev is None:
        if f >= 0.8:
            return f"shrink:{f:.3f}"
        for how in ("gather", "multline", "alignbreak"):
            if eq_split(eq, how):
                return how
        return f"shrink:{max(f, 0.65):.3f}"
    old = re.search(r"shrink:([0-9.]+)", prev)
    split = prev.split("+")[0] if prev.split("+")[0] in ("gather", "multline", "alignbreak") else ""
    g = max(float(old.group(1)) * f if old else f, 0.6)
    return (split + "+" if split else "") + f"shrink:{g:.3f}"


DISPLAY_RE = re.compile(r"\\begin\{(equation|align|gather|multline|eqnarray)(\*?)\}.*?\\end\{\1\2\}", re.S)


def overflow_displays(src: Path, res: dict) -> dict[str, float]:
    """Exact source text of display-math environments that overflow the column by >= 3 pt -> overflow (pt)."""
    hits: dict[str, float] = {}
    for o in res.get("overfull", []):
        if o.get("kind") != "hbox" or (o.get("amount_pt") or 0) < 3 or not o.get("lines"):
            continue
        f = src / (o.get("file") or "")
        if not f.is_file():
            continue
        t = f.read_text(encoding="utf-8")
        b = int(str(o["lines"]).split("--")[-1])
        for m in DISPLAY_RE.finditer(t):
            l0 = t.count("\n", 0, m.start()) + 1
            l1 = t.count("\n", 0, m.end()) + 1
            if l0 <= b <= l1 + 1:
                hits[m.group(0)] = max(hits.get(m.group(0), 0.0), float(o["amount_pt"]))
    return hits


def wide_tables_from_log(logf: Path, colw_pt: float) -> set[str]:
    if not logf.is_file():
        return set()
    return {k for k, w in re.findall(r"PA-TABW (\S+) ([0-9.]+)pt", logf.read_text(encoding="latin-1"))
            if k != "none" and float(w) > colw_pt + 2}


def build(paper_dir, pub_dir, info: dict, timeout: int = 240) -> dict:
    """Set <paper_dir> in the published look under <pub_dir> (src/, build/, build.json).  `info` is
    `arkit.latex.template_info(journal, project)`; its "pub" block picks the style.  Returns the summary also
    written to build.json: {journal, ok, pages, errors, overfull_ge3pt, floats_wide, promoted_after_overflow,
    equations_shrunk, equations_split, pdf (relative to pub_dir)}."""
    from arkit.latex import build as B
    pub = info.get("pub") or {}
    if not pub.get("adapter"):
        raise RuntimeError(f"template family {info.get('family')!r} has no published-look style")
    paper, pub_dir = Path(paper_dir), Path(pub_dir)
    main_name = info.get("main") or "main.tex"
    stem = Path(main_name).stem
    src = pub_dir / "src"
    if src.exists():
        shutil.rmtree(src)
    shutil.copytree(paper, src, ignore=shutil.ignore_patterns("*.md", "*.json", "aiaa-fallback.sty"))
    sty = STY / pub["sty"]
    # utf-8-sig: a style saved with a byte-order mark would otherwise put three stray bytes before \NeedsTeXFormat
    (src / sty.name).write_bytes(sty.read_bytes().decode("utf-8-sig").encode("utf-8"))

    force_wide: set[str] = set()
    eq_mode: dict[str, str] = {}   # display source -> "gather" | "multline" | "shrink:<f>" (combinable with +)
    colw = float(pub["column_width_bp"])
    colw_pt = colw * 72.27 / 72
    res, log = {}, []
    for attempt in range(6):
        log = []
        # fresh copies of the section/table sources each attempt
        for sub in ("sections", "tables"):
            if (src / sub).exists():
                shutil.rmtree(src / sub)
            if (paper / sub).exists():
                shutil.copytree(paper / sub, src / sub)
        util.write_text(src / main_name, adapt_main((paper / main_name).read_bytes().decode("utf-8-sig"), pub,
                                                    info.get("journal_name") or ""))
        for f in [*(src / "sections").glob("*.tex"), *(src / "tables").glob("*.tex")]:
            t = f.read_bytes().decode("utf-8-sig")
            t0 = t
            t = adapt_longtable(t)
            t = adapt_floats(t, paper, colw, force_wide, log)
            t = wrap_tabulars(t)
            t = re.sub(r"\\(clearpage|newpage)\b", "", t)
            for eq, mode in eq_mode.items():
                if eq in t:
                    t = t.replace(eq, eq_apply(eq, mode))
            if pub.get("dropcap") and f.name == "intro.tex":
                t = adapt_intro_dropcap(t)
            if pub.get("nomenclature") and f.name == "nomenclature.tex":
                t = adapt_nomenclature(t)
            if t != t0:
                util.write_text(f, t)
        res = B.compile(src, pub_dir / "build", main=main_name, timeout=timeout)
        if not res.get("pdf"):
            break   # a missing package or a broken preamble does not improve by re-flowing floats
        new_t = wide_tables_from_log(pub_dir / "build" / f"{stem}.log", colw_pt) - force_wide
        # equations are judged only once the table layout is settled
        new_e = {k: v for k, v in overflow_displays(src, res).items()
                 if not re.search(r"shrink:0\.6(00)?$", eq_mode.get(k, ""))} if not new_t else {}
        if not new_t and not new_e:
            break
        force_wide |= new_t
        for eq, over in new_e.items():
            f = 0.98 * colw_pt / (colw_pt + over)
            eq_mode[eq] = next_eq_mode(eq, eq_mode.get(eq), f)
    big = [o for o in res.get("overfull", []) if (o.get("amount_pt") or 0) >= 3]
    summary = {"journal": info.get("journal_id"), "family": info.get("family"), "ok": bool(res.get("ok")),
               "pages": res.get("pages"), "errors": res.get("errors", [])[:5], "overfull_ge3pt": big, "floats_wide": log,
               "promoted_after_overflow": sorted(force_wide),
               "equations_shrunk": sum("shrink" in m for m in eq_mode.values()),
               "equations_split": sum(m.split("+")[0] in ("gather", "multline", "alignbreak") for m in eq_mode.values()),
               "pdf": f"build/{stem}.pdf" if res.get("pdf") else None, "skipped": res.get("skipped")}
    util.jsave(pub_dir / "build.json", summary)
    return summary
