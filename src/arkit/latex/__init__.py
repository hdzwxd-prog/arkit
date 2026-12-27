"""LaTeX for arkit: journal template families, engine detection, compile + log parsing, page views, and the
optional two-column published look.  See docs/latex.md.

    from arkit import latex
    latex.init_paper(journal, dest, project)
    latex.build(paper_dir, journal, project) -> {"pdf", "pages", "page_images", "text", "log", "skipped", ...}
"""
from arkit.latex import build  # the module is callable: latex.build(...) == latex.build.build(...)
from arkit.latex.build import (compile, detect, families, fill_sample, init_paper, journals, page_views, parse_blg,
                               parse_log, selftest, template_info)
from arkit.latex.grid import make_grids

__all__ = ["build", "compile", "detect", "families", "fill_sample", "init_paper", "journals", "make_grids",
           "page_views", "parse_blg", "parse_log", "selftest", "template_info"]
