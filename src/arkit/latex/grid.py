"""Render a PDF into 2x2 page-grid PNGs for vision-model layout review.

grid_01.png = pages 1-4, grid_02.png = pages 5-8, ... Each grid is ~`width` px wide (default 1600, i.e. ~800 px
per page), pages laid out row-major with a thin frame and a page-number label. Composition is done in vector
space (show_pdf_page) and rasterised once.  Needs PyMuPDF; returns [] without it.
"""
from __future__ import annotations

from pathlib import Path


def make_grids(pdf, out_dir=None, width: int = 1600, prefix: str = "grid_") -> list[str]:
    from arkit.latex.build import _fitz
    fitz = _fitz()
    if fitz is None:
        return []
    pdf = Path(pdf)
    out_dir = Path(out_dir) if out_dir else pdf.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(f"{prefix}[0-9][0-9].png"):
        old.unlink()  # avoid stale grids from a longer previous build
    src = fitz.open(pdf)
    gap, label_h = 12.0, 14.0
    out = []
    for g, start in enumerate(range(0, src.page_count, 4), 1):
        pnos = list(range(start, min(start + 4, src.page_count)))
        cw = max(src[p].rect.width for p in pnos)
        ch = max(src[p].rect.height for p in pnos)
        W = 2 * cw + 3 * gap
        H = 2 * (ch + label_h) + 3 * gap
        doc = fitz.open()
        page = doc.new_page(width=W, height=H)
        page.draw_rect(page.rect, color=None, fill=(0.85, 0.85, 0.85))
        for k, p in enumerate(pnos):
            r, c = divmod(k, 2)
            x0 = gap + c * (cw + gap)
            y0 = gap + r * (ch + label_h + gap)
            page.insert_text((x0, y0 + 10), f"p. {p + 1}", fontsize=10, color=(0.6, 0, 0))
            rect = fitz.Rect(x0, y0 + label_h, x0 + cw, y0 + label_h + ch)
            page.draw_rect(rect, color=None, fill=(1, 1, 1))
            page.show_pdf_page(rect, src, p)
            page.draw_rect(rect, color=(0.3, 0.3, 0.3), width=0.5)
        zoom = width / W
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        f = out_dir / f"{prefix}{g:02d}.png"
        pix.save(f)
        out.append(str(f))
        doc.close()
    src.close()
    return out
