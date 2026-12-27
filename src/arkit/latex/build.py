"""Build a paper from LaTeX source: pick the journal's template, find a TeX engine, compile, parse the logs,
render page images and page-marked text.

    from arkit import latex
    latex.init_paper("JGCD", paper_dir, project)          # copy the journal's skeleton
    r = latex.build(paper_dir, "JGCD", project)           # {"pdf","pages","page_images","text","log","skipped",...}

`build` never raises for a missing TeX installation or a missing PyMuPDF: it returns `pdf: None` with a `skipped`
reason, and the source stays the deliverable.  Everything here is standard library; PyMuPDF is imported lazily.

CLI (also `arkit latex ...` once the main CLI discovers `arkit.latex.cli`):
    python -m arkit.latex doctor | families | init <JOURNAL> <dest> | build <paper_dir> <JOURNAL> | selftest
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import types
from pathlib import Path

from arkit import util

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
FALLBACK_FAMILY = "article"
ENGINES = ("latexmk", "pdflatex", "tectonic")
INSTALL_HINT_ZH = ("没有可用的 LaTeX 引擎（latexmk / pdflatex+bibtex / tectonic 都没找到），所以只交付 LaTeX 源文件。"
                   "装一个 TeX 发行版（TeX Live、MiKTeX 或 tectonic）后重新运行即可得到 PDF；见 docs/latex.md。")
# switched off on purpose: telling the reader to install TeX would be wrong
OFF_HINT_ZH = "环境变量 ARKIT_LATEX_ENGINE=none 关闭了 LaTeX 编译，所以只交付 LaTeX 源文件；去掉这个变量后重新运行即可得到 PDF。"

_FLE = re.compile(r"^((?:[A-Za-z]:)?[^:\n]*?\.(?:tex|sty|cls|bbl|aux|toc|clo|def|cfg|ltx)):(\d+): (.*)$")
_REF = re.compile(r"Reference [`']([^']+)' on page \d+ undefined")
_CITE = re.compile(r"Citation [`']([^']+)' on page \d+ undefined")
_MULTI = re.compile(r"Label [`']([^']+)' multiply defined")
_OVER_ANY = re.compile(r"^Overfull \\([hv])box \(([\d.]+)pt too (?:wide|high)\)(?: .*?at lines? (\d+)(?:--(\d+))?)?")
_WARN_START = re.compile(r"^(LaTeX|Package|Class|pdfTeX) (?:(\S+) )?[Ww]arning")
_DIMS = re.compile(r"PA-DIMS: textwidth=([\d.]+)pt; columnwidth=([\d.]+)pt; textheight=([\d.]+)pt")
_FILE_OPEN = re.compile(r"\((\.{0,2}[/\\][^\s()]+|[A-Za-z]:[/\\][^\s()]+|[^\s()]+\.(?:tex|sty|cls|cfg|def|clo|fd|bbl|aux|ldf|out|toc|ltx|dfu))")
_PAGES = re.compile(r"Output written on .*?\((\d+) pages?")
_JOURNAL_ID = re.compile(r"^[A-Za-z0-9]+$")


# ---------------------------------------------------------------- journals and templates
def families() -> list[str]:
    """Template families shipped with the kit."""
    return sorted(d.name for d in TEMPLATES.iterdir() if (d / "template.json").is_file())


def domain_dir(project) -> Path | None:
    """`project` may be an arkit Project (has .domain), a project root, or the domain directory itself."""
    if project is None:
        return None
    if hasattr(project, "domain"):
        return Path(project.domain)
    p = Path(project)
    return p if (p / "journals.json").is_file() else p / "domain"


def _jread(path: Path):
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def journals(project) -> list[dict]:
    d = domain_dir(project)
    if d is None or not (d / "journals.json").is_file():
        return []
    rows = _jread(d / "journals.json")
    rows = rows.get("journals") if isinstance(rows, dict) else rows   # both forms are in use
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def template_info(journal: str, project=None) -> dict:
    """The merged template.json for a journal, plus where it came from.

    The family comes from `<domain>/templates/<JOURNAL>/template.json` ("family"), else from the journal's row in
    journals.json, else from the journal id itself when it names a shipped family ("ieee", "elsevier", ...).  An
    unknown family falls back to the plain `article` skeleton with a warning: no journal is preferred in code.
    Keys added: journal_id, journal_name, family, layers (directories copied in order), warnings.
    """
    if not _JOURNAL_ID.match(str(journal or "")):
        raise ValueError(f"期刊代号 {journal!r} 不合法：只能用字母和数字（不能有下划线、空格、路径符号）")
    row = next((r for r in journals(project) if r["id"] == journal), None) or \
        next((r for r in journals(project) if str(r["id"]).lower() == journal.lower()), None) or {}
    dom = domain_dir(project)
    over_dir = dom / "templates" / journal if dom else None
    over = _jread(over_dir / "template.json") if over_dir and (over_dir / "template.json").is_file() else {}
    family = over.get("family") or row.get("family") or (journal.lower() if journal.lower() in families() else None)
    warnings: list[str] = []
    own_main = bool(over_dir and (over_dir / "main.tex").is_file())
    if family not in families():
        if own_main and over:
            family = family or journal            # a self-contained journal directory brings everything itself
        else:
            warnings.append(f"期刊 {journal} 的模板族 {family!r} 没有随工具包提供，改用通用 article 版式；"
                            f"要用期刊自己的版式，请按 docs/latex.md 在 domain/templates/{journal}/ 放模板")
            family = FALLBACK_FAMILY
    layers = [TEMPLATES / family] if (TEMPLATES / family).is_dir() else []
    info = _jread(TEMPLATES / family / "template.json") if layers else {}
    if over_dir and over_dir.is_dir():
        layers.append(over_dir)
        info = _merge(info, over)
    info.update(journal_id=journal, journal_name=row.get("name") or over.get("journal") or journal, family=family,
                layers=[str(p) for p in layers], warnings=warnings)
    info.setdefault("main", "main.tex")
    return info


def init_paper(journal: str, dest, project=None) -> Path:
    """Copy the journal's skeleton into dest (must not exist or be empty) and fill its {{JOURNAL_NAME}} slot."""
    info = template_info(journal, project)
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"{dest} is not empty")
    for layer in info["layers"]:
        shutil.copytree(layer, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("template.json", "README*"))
    for sub in ("sections", "figs/src", "tables"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    for f in dest.rglob("*.tex"):
        t = f.read_bytes().decode("utf-8-sig")
        if "{{JOURNAL_NAME}}" in t:
            f.write_bytes(t.replace("{{JOURNAL_NAME}}", info["journal_name"]).encode("utf-8"))
    return dest


# ---------------------------------------------------------------- engine detection
_DETECT: dict[tuple, dict] = {}


def _version(exe: str) -> tuple[int, str]:
    try:
        rc, out = util.run([exe, "--version"], timeout=60)
    except (OSError, TimeoutError) as e:
        return -1, str(e)
    return rc, out


def detect(refresh: bool = False) -> dict:
    """Which TeX engine to use: {"engine": "latexmk"|"pdflatex"|"tectonic"|None, "miktex": bool, "found": {...},
    "why": str}.  Nothing is assumed about install locations: only PATH is searched.  ARKIT_LATEX_ENGINE forces one
    of the three (or "none", which is how the no-TeX path is exercised on a machine that has TeX)."""
    forced = (os.environ.get("ARKIT_LATEX_ENGINE") or "").strip().lower()
    key = (forced, os.environ.get("PATH", ""))
    if key in _DETECT and not refresh:
        return _DETECT[key]
    found = {x: shutil.which(x) for x in ("latexmk", "pdflatex", "bibtex", "tectonic", "perl")}
    miktex, why, engine = False, "", None
    if found["pdflatex"]:
        rc, out = _version(found["pdflatex"])
        miktex = "miktex" in out.lower()
        if rc != 0:
            found["pdflatex"], why = None, "pdflatex 存在但不能运行"
    if forced == "none":
        engine, why = None, "ARKIT_LATEX_ENGINE=none"
    elif forced in ENGINES:
        engine = forced if found[forced] else None
        why = why if engine else f"ARKIT_LATEX_ENGINE={forced} 但 PATH 里没有它"
    elif found["latexmk"] and found["pdflatex"] and _version(found["latexmk"])[0] == 0:
        engine = "latexmk"       # `latexmk --version` fails without Perl, which is the usual reason it is unusable
    elif found["pdflatex"]:
        engine, why = "pdflatex", ("latexmk 不可用（多半缺 Perl），改用 pdflatex+bibtex 手动循环" if found["latexmk"] else "")
    elif found["tectonic"]:
        engine = "tectonic"
    else:
        why = why or "PATH 里没有 latexmk、pdflatex 或 tectonic"
    _DETECT[key] = {"engine": engine, "miktex": miktex, "found": found, "why": why}
    return _DETECT[key]


# ---------------------------------------------------------------- log parsing
def _rel(path: str, paper_dir: Path) -> str:
    """Normalise a log file path to a paper-relative POSIX path when possible."""
    p = path.strip().replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    if not p or not Path(p).is_absolute():
        return p
    try:
        return Path(p).resolve().relative_to(paper_dir.resolve()).as_posix()
    except ValueError:
        return Path(p).name      # a file outside the paper (a system class): its name is enough, no machine path


def _file_stack_lines(lines: list[str]):
    """Yield (line, current_file) using a light-weight '(' / ')' file-stack tracker."""
    stack: list[str] = []
    for ln in lines:
        cur = stack[-1] if stack else ""
        yield ln, cur
        if ln.startswith(("Overfull", "Underfull", "!", "LaTeX Warning", "Package ")):
            continue  # message lines: do not let their parentheses touch the stack
        i = 0
        while i < len(ln):
            c = ln[i]
            if c == "(":
                m = _FILE_OPEN.match(ln, i)
                if m:
                    stack.append(m.group(1))
                    i = m.end()
                    continue
                stack.append("")  # non-file paren, keep balance
            elif c == ")" and stack:
                stack.pop()
            i += 1


def parse_log(log_text: str, paper_dir: Path) -> dict:
    lines = log_text.splitlines()
    errors, warnings, overfull = [], [], []
    undef_refs, undef_cites, multi = set(), set(), set()
    dims = None
    seen = set()
    for idx, (ln, cur) in enumerate(_file_stack_lines(lines)):
        m = _FLE.match(ln)
        if m:
            f, line_no, msg = _rel(m.group(1), paper_dir), int(m.group(2)), m.group(3).strip()
            # pull the offending source context line ("l.<n> ...") for readability
            ctx = next((lines[j].strip() for j in range(idx + 1, min(idx + 8, len(lines)))
                        if lines[j].startswith("l.")), "")
            key = (f, line_no, msg)
            if key not in seen:
                seen.add(key)
                errors.append({"file": f, "line": line_no, "msg": msg + (f"  [{ctx}]" if ctx else "")})
            continue
        if ln.startswith("! "):
            msg = ln[2:].strip()
            if msg.startswith("==> Fatal error") or msg == "Emergency stop.":
                if not errors:
                    errors.append({"file": _rel(cur, paper_dir) or "main.tex", "line": None, "msg": msg})
                continue
            key = (cur, None, msg)
            if key not in seen:
                seen.add(key)
                errors.append({"file": _rel(cur, paper_dir), "line": None, "msg": msg})
            continue
        mo = _OVER_ANY.match(ln)
        if mo:
            a, b = mo.group(3), mo.group(4)
            overfull.append({"file": _rel(cur, paper_dir), "kind": mo.group(1) + "box",
                             "amount_pt": float(mo.group(2)),
                             "lines": f"{a}--{b or a}" if a else None})
            continue
        if _WARN_START.match(ln):
            # warnings may continue on following lines until a blank line
            buf = [ln.strip()]
            j = idx + 1
            while j < len(lines) and lines[j].strip() and lines[j].startswith(("(", " ")) and len(buf) < 6:
                buf.append(re.sub(r"^\([\w.-]*\)\s*", "", lines[j].strip()))
                j += 1
            msg = " ".join(buf)
            for rx, bucket in ((_REF, undef_refs), (_CITE, undef_cites), (_MULTI, multi)):
                mm = rx.search(msg)
                if mm:
                    bucket.add(mm.group(1))
            lm = re.search(r"input line (\d+)", msg)
            warnings.append({"file": _rel(cur, paper_dir), "line": int(lm.group(1)) if lm else None, "msg": msg})
        md = _DIMS.search(ln)
        if md:
            dims = {"textwidth_pt": float(md.group(1)), "columnwidth_pt": float(md.group(2)),
                    "textheight_pt": float(md.group(3))}
    if re.search(r"There were undefined (references|citations)", log_text) and not (undef_refs or undef_cites):
        warnings.append({"file": "main.tex", "line": None, "msg": "There were undefined references (keys not parsed)."})
    pg = _PAGES.findall(log_text)
    return {"errors": errors, "warnings": warnings, "overfull": overfull,
            "undefined_refs": sorted(undef_refs), "undefined_cites": sorted(undef_cites),
            "multiply_defined": sorted(multi), "dims": dims, "pages": int(pg[-1]) if pg else None}


def parse_blg(blg_text: str) -> dict:
    """Parse a BibTeX .blg: errors (with bib file/line when given), warnings, missing entries."""
    errors, warnings, missing = [], [], set()
    lines = blg_text.splitlines()
    for k, ln in enumerate(lines):
        m = re.match(r"^(.*)---line (\d+) of file (.+)$", ln)
        if m:
            msg = m.group(1).strip() or (lines[k - 1].strip() if k else "")
            errors.append({"file": Path(m.group(3).strip()).name, "line": int(m.group(2)), "msg": "BibTeX: " + msg})
            continue
        if ln.startswith(("I couldn't open", "I found no", "I was expecting", "Illegal, another")):
            errors.append({"file": "main.aux", "line": None, "msg": "BibTeX: " + ln.strip()})
        elif ln.startswith("Warning--"):
            mm = re.search(r'database entry for "([^"]+)"', ln)
            if mm:
                missing.add(mm.group(1))
            warnings.append({"file": "refs.bib", "line": None, "msg": "BibTeX: " + ln[9:].strip()})
    return {"errors": errors, "warnings": warnings, "missing": sorted(missing)}


def _fitz():
    """PyMuPDF or None.  Its module is `pymupdf` in current releases and `fitz` in older ones."""
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        pass
    try:
        import fitz
        return fitz
    except ImportError:
        return None


def _pdf_pages(pdf: Path) -> int | None:
    fitz = _fitz()
    if fitz is None:
        return None
    try:
        with fitz.open(pdf) as d:
            return d.page_count
    except Exception:  # noqa: BLE001  a damaged PDF is reported as "no page count", the log decides the rest
        return None


# ---------------------------------------------------------------- compile
def _run(argv: list[str], cwd: Path, env: dict, deadline: float) -> tuple[int, str]:
    left = deadline - time.monotonic()
    if left <= 1:
        return -9, "timeout"
    try:
        return util.run(argv, cwd=cwd, env=env, timeout=left)   # stdin is DEVNULL: TeX can never wait for a key
    except TimeoutError as e:
        return -9, f"timeout: {str(e)[-600:]}"
    except OSError as e:
        return -1, f"{argv[0]} could not be started: {e}"


def _engine_runs(engine: str, miktex: bool, paper_dir: Path, out_dir: Path, main: str, env: dict,
                 deadline: float) -> tuple[int, str, list[str]]:
    """Run the engine; returns (rc, output tail, command as recorded)."""
    stem = Path(main).stem
    # MiKTeX only: never install a package on the fly (a missing one must be a reported error, not a download or a
    # prompt), and keep log lines unbroken.  TeX Live does not know these flags; it takes the line width from env.
    mik = ["--disable-installer", "--max-print-line=10000"] if miktex else []
    tex = ["pdflatex", *mik, "-file-line-error", "-interaction=nonstopmode"]
    if engine == "latexmk":
        # -outdir only: with -auxdir as well, MiKTeX and TeX Live disagree about where the .log and .blg land
        cmd = ["latexmk", "-pdf", "-f", "-g", "-interaction=nonstopmode", "-file-line-error",
               "-pdflatex=" + " ".join(tex) + " -synctex=1 %O %S", "-bibtex", f"-outdir={out_dir}", main]
        rc, out = _run(cmd, paper_dir, env, deadline)
        return rc, out, cmd
    if engine == "tectonic":
        cmd = ["tectonic", "-X", "compile", "--outdir", str(out_dir), "--keep-logs", "--keep-intermediates", main]
        rc, out = _run(cmd, paper_dir, env, deadline)
        return rc, out, cmd
    cmd = [*tex, f"-output-directory={out_dir}", main]
    rc, out = _run(cmd, paper_dir, env, deadline)
    aux = out_dir / f"{stem}.aux"
    auxt = aux.read_text(encoding="utf-8", errors="replace") if aux.is_file() else ""
    if rc != -9 and "\\bibdata" in auxt and shutil.which("bibtex"):
        _run(["bibtex", stem], out_dir, env, deadline)        # in out_dir: TeX Live refuses to write elsewhere
    for _ in range(4):                                         # resolve citations, then references, then settle
        rc, out = _run(cmd, paper_dir, env, deadline)
        log = out_dir / f"{stem}.log"
        logt = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        if rc == -9 or not re.search(r"Rerun to get|rerunfilecheck Warning|Label\(s\) may have changed", logt):
            break
    return rc, out, cmd


def compile(paper_dir, out_dir=None, main: str = "main.tex", timeout: int = 600, engine: str | None = None) -> dict:  # noqa: A001
    """Compile <paper_dir>/<main> into <out_dir> (default <paper_dir>/../build); returns the compile.json dict:

      {ok, clean, errors:[{file,line,msg}], warnings:[...], undefined_refs, undefined_cites, multiply_defined,
       overfull:[{file,lines,amount_pt,kind}], pages, dims, pdf, engine, rc, runtime_s, cmd, skipped}

    `ok` = a fresh PDF was produced and there are zero errors (LaTeX + BibTeX); `clean` = ok and no undefined
    refs/cites and no multiply-defined labels.  Paths inside are relative (pdf is a file name in out_dir), so the
    record can be shipped.  With no TeX engine: ok False, pdf None, `skipped` says why."""
    paper_dir = Path(paper_dir).resolve()
    out_dir = Path(out_dir).resolve() if out_dir else (paper_dir.parent / "build")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(main).stem
    pdf, log, blg = out_dir / f"{stem}.pdf", out_dir / f"{stem}.log", out_dir / f"{stem}.blg"
    for old in (pdf, log, blg):
        if old.exists():
            old.unlink()  # never report a stale PDF, nor parse a stale log as this build's
    det = detect()
    engine = engine or det["engine"]
    t0 = time.time()
    if engine is None:
        out = {"ok": False, "clean": False, "errors": [], "warnings": [], "undefined_refs": [], "undefined_cites": [],
               "multiply_defined": [], "overfull": [], "pages": None, "dims": None, "pdf": None, "engine": None,
               "rc": None, "runtime_s": 0.0, "cmd": [], "skipped": OFF_HINT_ZH if det["why"] == "ARKIT_LATEX_ENGINE=none"
               else INSTALL_HINT_ZH + (f"（{det['why']}）" if det["why"] else "")}
        util.jsave(out_dir / "compile.json", out)
        return out
    for sub in {p.parent.relative_to(paper_dir) for p in paper_dir.rglob("*.tex")} - {Path(".")}:
        (out_dir / sub).mkdir(parents=True, exist_ok=True)     # \include writes its .aux into the same sub-directory
    env = dict(os.environ)
    # class/bst/bib files that live in paper_dir must be visible to bibtex; TeX itself runs with cwd=paper_dir
    for var in ("BIBINPUTS", "BSTINPUTS"):
        env[var] = str(paper_dir) + os.pathsep + env.get(var, "")
    env.setdefault("max_print_line", "10000")
    rc, tail, cmd = _engine_runs(engine, det["miktex"], paper_dir, out_dir, main, env, time.monotonic() + timeout)
    res = parse_log(log.read_text(encoding="utf-8", errors="replace"), paper_dir) if log.exists() else \
        {"errors": [{"file": main, "line": None, "msg": "no .log produced"}], "warnings": [], "overfull": [],
         "undefined_refs": [], "undefined_cites": [], "multiply_defined": [], "dims": None, "pages": None}
    if blg.exists():
        b = parse_blg(blg.read_text(encoding="utf-8", errors="replace"))
        res["errors"] += b["errors"]
        res["warnings"] += b["warnings"]
        res["undefined_cites"] = sorted(set(res["undefined_cites"]) | set(b["missing"]))
    if rc == -9:
        res["errors"].append({"file": main, "line": None, "msg": f"timeout after {timeout}s"})
    if rc != 0 and not res["errors"] and not pdf.exists():
        res["errors"].append({"file": main, "line": None, "msg": f"{engine} rc={rc}: {tail[-800:]}"})
    pages = (_pdf_pages(pdf) or res["pages"]) if pdf.exists() else None
    ok = pdf.exists() and not res["errors"]
    out = {"ok": bool(ok),
           "clean": bool(ok and not res["undefined_refs"] and not res["undefined_cites"] and not res["multiply_defined"]),
           "errors": res["errors"], "warnings": res["warnings"],
           "undefined_refs": res["undefined_refs"], "undefined_cites": res["undefined_cites"],
           "multiply_defined": res["multiply_defined"], "overfull": res["overfull"],
           "pages": pages, "dims": res["dims"], "pdf": pdf.name if pdf.exists() else None,
           "engine": engine, "rc": rc, "runtime_s": round(time.time() - t0, 1),
           "cmd": [c.replace(str(out_dir), "<out>") for c in cmd], "skipped": None}
    util.jsave(out_dir / "compile.json", out)
    return out


# ---------------------------------------------------------------- views
def page_views(pdf, out_dir=None, dpi: int = 105) -> dict:
    """Page PNGs `pages/pNN.png` and `text.txt` with a `===== PAGE n =====` line before each page (the same
    marker the exemplar corpus uses, so the same tools read both).  Without PyMuPDF: no images, no text, and
    `missing` names the pip package."""
    pdf = Path(pdf)
    out_dir = Path(out_dir) if out_dir else pdf.parent
    fitz = _fitz()
    if fitz is None:
        return {"pages": None, "page_images": [], "text": None,
                "missing": "没有安装 PyMuPDF，所以没有页面图片和抽取文本；需要时运行 pip install pymupdf"}
    pg = out_dir / "pages"
    pg.mkdir(parents=True, exist_ok=True)
    for old in pg.glob("p[0-9]*.png"):
        old.unlink()  # a shorter rebuild must not leave pages of the longer one behind
    images, texts = [], []
    with fitz.open(pdf) as doc:
        for i, page in enumerate(doc):
            f = pg / f"p{i + 1:02d}.png"
            page.get_pixmap(dpi=dpi).save(f)
            images.append(str(f))
            texts.append(f"===== PAGE {i + 1} =====\n{page.get_text()}")
    util.write_text(out_dir / "text.txt", "\n".join(texts))
    return {"pages": len(images), "page_images": images, "text": str(out_dir / "text.txt"), "missing": None}


# ---------------------------------------------------------------- build
def build(paper_dir, journal: str, project=None, *, out_dir=None, style: str = "submission", timeout: int = 600,
          dpi: int = 105, views: bool = True) -> dict:
    """Compile the paper and render what a reviewer needs.

    Returns {"pdf": path|None, "pages": n, "page_images": [...], "text": path|None, "log": path|None,
             "skipped": reason|None, "style": "submission"|"published", "submission_pdf": path|None,
             "compile": {...}, "pub": {...}|None, "warnings": [...], "out_dir": path}.

    style: "submission" (the journal's manuscript layout; fast, the default inside write loops), "published"
    or "auto" (also set the two-column published look when the journal's family has one; any failure there
    falls back to the submission PDF and is recorded in warnings, it never fails the paper).
    One build at a time per output directory: a second caller waits for the first."""
    if style not in ("submission", "published", "auto"):
        raise ValueError("style must be submission, published or auto")
    paper_dir = Path(paper_dir).resolve()
    out_dir = Path(out_dir).resolve() if out_dir else paper_dir.parent / "build"
    info = template_info(journal, project)
    main = info.get("main") or "main.tex"
    if not (paper_dir / main).is_file():
        raise FileNotFoundError(f"{paper_dir / main} 不存在：先用 arkit.latex.init_paper 建立论文骨架")
    stem = Path(main).stem
    out = {"pdf": None, "pages": 0, "page_images": [], "text": None, "log": None, "skipped": None,
           "style": "submission", "submission_pdf": None, "compile": None, "pub": None,
           "warnings": list(info["warnings"]), "out_dir": str(out_dir)}
    out_dir.mkdir(parents=True, exist_ok=True)
    skip_mark = out_dir / "BUILD_SKIPPED"
    with util.FileLock(out_dir / ".build.lock", timeout=max(360, timeout)):
        res = compile(paper_dir, out_dir, main=main, timeout=timeout)
        out["compile"] = res
        if (out_dir / f"{stem}.log").is_file():
            out["log"] = str(out_dir / f"{stem}.log")
        if res["skipped"]:
            out["skipped"] = res["skipped"]
            util.write_text(skip_mark, res["skipped"] + "\n")
            return out
        skip_mark.unlink(missing_ok=True)
        if not res["pdf"]:
            return out
        pdf = out_dir / res["pdf"]
        out.update(pdf=str(pdf), submission_pdf=str(pdf), pages=res["pages"] or 0)
        if style != "submission" and res["ok"]:
            if not info.get("pub"):
                out["warnings"].append(f"模板族 {info['family']} 没有刊出样式，交付投稿版式")
            else:
                from arkit.latex import pubstyle
                try:
                    summ = pubstyle.build(paper_dir, out_dir / "pub", info, timeout=min(timeout, 240))
                except Exception as e:  # noqa: BLE001  the published look is a bonus: it must never fail the paper
                    summ = {"ok": False, "errors": [{"file": main, "line": None, "msg": f"{type(e).__name__}: {e}"}]}
                out["pub"] = summ
                if summ.get("ok") and not summ.get("errors"):
                    pdf = out_dir / "pub" / "build" / f"{stem}.pdf"
                    out.update(pdf=str(pdf), style="published", pages=summ.get("pages") or out["pages"])
                else:
                    first = (summ.get("errors") or [{}])[0].get("msg", "")
                    out["warnings"].append(f"刊出样式没有排成功，交付投稿版式（{first[:200]}）")
        if views:
            v = page_views(pdf, out_dir, dpi=dpi)
            out.update(page_images=v["page_images"], text=v["text"], pages=v["pages"] or out["pages"])
            if v["missing"]:
                out["warnings"].append(v["missing"])
    return out


# ---------------------------------------------------------------- self-test
_BIB = r"""@article{author2020first,
  author = {Author, First A. and Writer, Second},
  title = {A Placeholder Article Title},
  journal = {Journal of Placeholder Studies},
  year = {2020}, volume = {43}, number = {5}, pages = {901--915}}
@book{scholar1999,
  author = {Scholar, Third H.},
  title = {An Introduction to Placeholder Methods},
  publisher = {Example Press}, address = {City}, year = {1999}, edition = {Revised}}
@inproceedings{speaker2018conf,
  author = {Speaker, Kim and Panel, Min},
  title = {A Placeholder Conference Paper},
  booktitle = {Proceedings of the Placeholder Conference},
  year = {2018}, address = {City}}
"""

_RESULTS = r"""\section{Results}\label{sec:results}
The method of Sec.~\ref{sec:intro} is evaluated on the case of Ref.~\cite{author2020first}.
The model follows Eq.~(\ref{eq:dyn}) and the cost is Eq.~(\ref{eq:cost}) \cite{scholar1999,speaker2018conf}.
\begin{equation}\label{eq:dyn}
  \dot{\bm{x}} = \bm{A}\bm{x} + \bm{B}\bm{u}
\end{equation}
\begin{equation}\label{eq:cost}
  J = \int_{t_0}^{t_f} \lVert \bm{u}(t) \rVert \, \mathrm{d}t
\end{equation}
Figure~\ref{fig:traj} shows the response and Table~\ref{tab:mc} lists the statistics.
\begin{figure}[!t]
  \centering
  \includegraphics[width=\columnwidth]{dummy_curve.pdf}
  \caption{Dummy curve (vector).}\label{fig:traj}
\end{figure}
\input{tables/mc}
"""

_TABLE = r"""\begin{table}[!t]
  \centering
  \caption{Summary statistics}\label{tab:mc}
  \begin{tabular}{lccc}
    \toprule
    Method & Mean error & Std & Cost \\
    \midrule
    Baseline & 12.4 & 3.1 & 105.2 \\
    Proposed & 4.8 & 1.2 & 98.7 \\
    \bottomrule
  \end{tabular}
\end{table}
"""


def _dummy_figure(path: Path) -> bool:
    """Draw a small vector PDF figure with PyMuPDF (no matplotlib needed); False without PyMuPDF."""
    fitz = _fitz()
    if fitz is None:
        return False
    import math
    doc = fitz.open()
    W, H = 252, 180
    pg = doc.new_page(width=W, height=H)
    pg.draw_rect(fitz.Rect(30, 10, W - 10, H - 30), color=(0, 0, 0), width=0.6)
    pts = [fitz.Point(30 + t * (W - 40) / 100, (H - 30) - (H - 50) * (1 - math.exp(-t / 25)) * (0.9 + 0.1 * math.sin(t / 5)))
           for t in range(101)]
    pg.draw_polyline(pts, color=(0, 0.3, 0.8), width=1.0)
    pg.insert_text((W / 2 - 20, H - 10), "time, s", fontsize=8)
    doc.save(path)
    doc.close()
    return True


def fill_sample(paper: Path) -> Path:
    """Put a small complete paper (citations, equations, one figure, one table) into an initialised skeleton."""
    util.write_text(paper / "refs.bib", _BIB)
    util.write_text(paper / "tables" / "mc.tex", _TABLE)
    res = _RESULTS
    if not _dummy_figure(paper / "figs" / "dummy_curve.pdf"):
        res = re.sub(r"\\begin\{figure\}.*?\\end\{figure\}\n", "", res, flags=re.S).replace(
            "Figure~\\ref{fig:traj} shows the response and ", "")
    util.write_text(paper / "sections" / "results.tex", res)
    return paper


def selftest(dest, style: str = "submission") -> dict:
    """Build the sample paper in every shipped family under `dest`; returns {family: summary}, "ok" overall."""
    dest = Path(dest)
    summary: dict = {}
    for fam in families():
        root = dest / fam
        if root.exists():
            shutil.rmtree(root)
        paper = fill_sample(init_paper(fam, root / "paper"))
        r = build(paper, fam, out_dir=root / "build", style=style)
        c = r["compile"]
        summary[fam] = {"ok": c["ok"], "clean": c["clean"], "pages": r["pages"], "style": r["style"],
                        "skipped": r["skipped"], "errors": c["errors"][:3], "warnings": r["warnings"],
                        "runtime_s": c["runtime_s"]}
    summary["ok"] = all(v["clean"] or v["skipped"] for v in summary.values())
    return summary


class _Callable(types.ModuleType):
    # SPEC names both the file latex/build.py and the call arkit.latex.build(...): the module itself is callable,
    # so `arkit.latex.build(...)` and `arkit.latex.build.build(...)` are the same function.
    def __call__(self, *a, **kw):
        return build(*a, **kw)


sys.modules[__name__].__class__ = _Callable
