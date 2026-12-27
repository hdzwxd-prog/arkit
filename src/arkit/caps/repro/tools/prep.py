"""Paper -> page-marked text (+ page images). The only place of this capability that may need PyMuPDF."""
from __future__ import annotations

import re
from pathlib import Path

PAGE = "===== PAGE {n} ====="
NEED_PDF_ZH = ("读 PDF 需要 PyMuPDF：pip install pymupdf（arkit 的 pdf 附加依赖）。"
               "不装也可以：把论文逐页文本存成 .txt（页与页之间用换页符或 ===== PAGE n ===== 行分开）再作为 paper 传入，"
               "但没有页图时公式、图、表的核对会降级")


def have_pymupdf() -> bool:
    import importlib.util
    return any(importlib.util.find_spec(m) for m in ("pymupdf", "fitz"))


def _fitz():
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            raise RuntimeError(NEED_PDF_ZH) from None
    return fitz


def pdf_pages(pdf: Path, out: Path, dpi: int = 130) -> dict:
    """out/paper.txt with page markers and out/png/pNN.png at `dpi` (formulas, figures and tables are judged
    from the page images, the text is only for locating things)."""
    fitz = _fitz()
    (out / "png").mkdir(parents=True, exist_ok=True)
    parts, n = [], 0
    with fitz.open(str(pdf)) as doc:
        for n, page in enumerate(doc, 1):
            parts.append(PAGE.format(n=n) + "\n" + page.get_text())
            page.get_pixmap(dpi=dpi).save(str(out / "png" / f"p{n:02d}.png"))
    (out / "paper.txt").write_text("\n".join(parts), encoding="utf-8", newline="\n")
    return {"pages": n, "images": n}


def text_pages(src: Path, out: Path) -> dict:
    """A paper already given as text: keep its page markers, else split on form feeds, else one page."""
    out.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8-sig", errors="replace")
    if not re.search(r"^===== PAGE \d+ =====$", text, re.M):
        pages = [p for p in text.split("\f")] if "\f" in text else [text]
        text = "\n".join(PAGE.format(n=i) + "\n" + p.strip("\n") for i, p in enumerate(pages, 1))
    (out / "paper.txt").write_text(text, encoding="utf-8", newline="\n")
    return {"pages": len(re.findall(r"^===== PAGE \d+ =====$", text, re.M)), "images": 0}
