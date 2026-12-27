"""Exemplar PDFs -> corpus: `txt/<paper_id>.txt` with page markers, `png/<paper_id>/pNN.png`, `index.json`.

The layout is a contract with the writing tools (docs/caps/domain.md).  Needs PyMuPDF.
"""
from __future__ import annotations

import datetime
import json
import re
from collections import Counter
from pathlib import Path

PID = re.compile(r"^(\d{4})_(\d{4})_([A-Za-z0-9]+)(?:_\d+)?$")   # a trailing _2 marks a second paper with the same number
JOURNAL_ID = re.compile(r"^[A-Za-z0-9]+$")
INDEX_KEYS = ("paper_id", "journal", "year", "title", "doi", "cites", "source", "txt", "png", "chars")
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>{}|\\^]+)")
NEED_PYMUPDF = "读 PDF 需要 PyMuPDF：pip install pymupdf（或 pip install \"arkit[pdf]\"）"


def pymupdf():
    try:
        import pymupdf as m
        return m
    except ImportError:
        pass
    try:
        import fitz as m
        return m
    except ImportError:
        raise RuntimeError(NEED_PYMUPDF) from None


def jread(path: Path, default=None):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return default


def load_journals(domain: Path) -> list[dict]:
    data = jread(Path(domain) / "journals.json", [])
    rows = data.get("journals", []) if isinstance(data, dict) else data
    return [j for j in rows or [] if isinstance(j, dict) and j.get("id")]


def list_pdfs(domain: Path, journals: list[str] | None = None) -> list[dict]:
    """[{"file": "exemplars/<J>/<name>.pdf", "journal": J}], sorted; only sub-directories named after a journal id."""
    out = []
    ex = Path(domain) / "exemplars"
    for d in sorted(ex.iterdir()) if ex.is_dir() else []:
        if not d.is_dir() or (journals and d.name not in journals):
            continue
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() == ".pdf":
                out.append({"file": f"exemplars/{d.name}/{f.name}", "journal": d.name})
    return out


def supplied_meta(domain: Path) -> dict[str, dict]:
    """Optional `exemplars/papers.json`: rows {paper_id | file, journal, year, title, doi, cites}. A PDF whose stem
    equals `paper_id` (or whose name equals `file`) takes its metadata from the row and needs no confirmation."""
    rows = jread(Path(domain) / "exemplars" / "papers.json", [])
    out: dict[str, dict] = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict):
            for k in (r.get("paper_id"), Path(str(r.get("file") or "")).stem):
                if k:
                    out[str(k)] = r
    return out


def _title_from_layout(page) -> str:
    """The largest type in the upper part of page 1 that makes at least three words."""
    by_size: dict[float, list[str]] = {}
    for b in page.get_text("dict").get("blocks", []):
        for ln in b.get("lines", []):
            for sp in ln.get("spans", []):
                t = sp.get("text", "").strip()
                if t and sp["bbox"][1] < 0.6 * page.rect.height:
                    by_size.setdefault(round(sp["size"], 1), []).append(t)
    for size in sorted(by_size, reverse=True):
        t = re.sub(r"\s+", " ", " ".join(by_size[size])).strip()
        if len(re.findall(r"[A-Za-z]{2,}", t)) >= 3:
            return t[:300]
    return ""


def _year_guess(text: str, meta: dict, stem: str) -> int | None:
    now = datetime.date.today().year
    ok = lambda y: 1900 <= y <= now + 1  # noqa: E731
    m = PID.match(stem)
    if m and ok(int(m.group(2))):
        return int(m.group(2))
    for rx in (r"(?:©|\(c\)|Copyright)\D{0,40}((?:19|20)\d\d)", r"(?:Published|Accepted|Received|Revised)\D{0,60}?((?:19|20)\d\d)",
               r"(?:Vol\.|Volume)\s*\d+\D{0,40}((?:19|20)\d\d)"):
        y = [int(x) for x in re.findall(rx, text, re.I) if ok(int(x))]
        if y:
            return max(y)
    m = re.search(r"D:((?:19|20)\d\d)", str(meta.get("creationDate") or ""))
    if m and ok(int(m.group(1))):
        return int(m.group(1))
    c = Counter(int(x) for x in re.findall(r"\b((?:19|20)\d\d)\b", text) if ok(int(x)))
    return c.most_common(1)[0][0] if c else None


def guess(pdf: Path) -> dict:
    """Cheap reading of one PDF: {"title", "year", "doi", "pages", "excerpt"} (any of the first three may be empty)."""
    fz = pymupdf()
    with fz.open(pdf) as doc:
        meta = doc.metadata or {}
        first = doc[0].get_text() if doc.page_count else ""
        two = first + ("\n" + doc[1].get_text() if doc.page_count > 1 else "")
        title = re.sub(r"\s+", " ", str(meta.get("title") or "")).strip()
        if not (15 <= len(title) <= 250) or re.search(r"(?i)untitled|\.(pdf|docx?|tex|dvi)\b|microsoft word", title):
            title = _title_from_layout(doc[0]) if doc.page_count else ""
        m = DOI.search(two)
        return {"title": title, "year": _year_guess(two, meta, Path(pdf).stem),
                "doi": m.group(1).rstrip(".,;)") if m else "", "pages": doc.page_count, "excerpt": first[:1800]}


def assign_ids(items: list[dict], old_rows: list[dict]) -> list[dict]:
    """Give every item a `paper_id` of the form NNNN_YYYY_<JOURNAL>.  A paper already in the index keeps its id
    (matched by `source`), a file already named like an id keeps that name, the others take the next free number.
    The journal is always the third field: tools split the id on "_" to get it."""
    by_source = {r.get("source"): r.get("paper_id") for r in old_rows if r.get("source") and r.get("paper_id")}
    taken = set(by_source.values())
    for it in items:
        stem = Path(it["file"]).stem
        m = PID.match(stem)
        if it["file"] in by_source:
            it["paper_id"] = by_source[it["file"]]
        elif m and m.group(3) == it["journal"] and stem not in taken:
            it["paper_id"] = stem
        taken.add(it.get("paper_id"))
    seq = max([int(p[:4]) for p in taken if p and PID.match(p)] or [0])
    for it in items:
        if not it.get("paper_id"):
            seq += 1
            it["paper_id"] = f"{seq:04d}_{int(it.get('year') or 0):04d}_{it['journal']}"
            taken.add(it["paper_id"])
    return items


def extract(pdf: Path, corpus: Path, pid: str, dpi: int = 105, png: bool = True) -> dict:
    """Write the paper's page images and then its text; returns {"pages", "chars", "skipped"}.  The text file is
    written last and atomically, so a text file with all its page images means the paper is complete and a re-run
    skips it."""
    txt, pdir = corpus / "txt" / f"{pid}.txt", corpus / "png" / pid
    if txt.is_file():
        t = txt.read_text(encoding="utf-8", errors="replace")
        n = len(re.findall(r"^===== PAGE \d+ =====$", t, re.M))
        if n and (not png or len(list(pdir.glob("p[0-9]*.png"))) == n):
            return {"pages": n, "chars": len(t), "skipped": True}
    fz = pymupdf()
    parts = []
    with fz.open(pdf) as doc:
        if png:
            pdir.mkdir(parents=True, exist_ok=True)
            for old in pdir.glob("p[0-9]*.png"):
                old.unlink()
        for i, page in enumerate(doc):
            if png:
                page.get_pixmap(dpi=dpi).save(pdir / f"p{i + 1:02d}.png")
            parts.append(f"===== PAGE {i + 1} =====\n{page.get_text()}")
    t = "\n".join(parts)
    txt.parent.mkdir(parents=True, exist_ok=True)
    tmp = txt.with_suffix(".txt.tmp")
    tmp.write_text(t, encoding="utf-8", newline="\n")
    tmp.replace(txt)
    return {"pages": len(parts), "chars": len(t), "skipped": False}


def index_row(it: dict, ext: dict) -> dict:
    row = {"paper_id": it["paper_id"], "journal": it["journal"], "year": int(it.get("year") or 0),
           "title": str(it.get("title") or "").strip(), "doi": str(it.get("doi") or ""), "cites": it.get("cites"),
           "source": it["file"], "txt": f"txt/{it['paper_id']}.txt", "png": f"png/{it['paper_id']}",
           "chars": ext["chars"]}
    row["pages"] = ext["pages"]           # one field more than the ten of the contract; readers ignore it
    return row
