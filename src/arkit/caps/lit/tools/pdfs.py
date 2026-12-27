"""Download open-access PDFs and check that each file is the paper it claims to be.

Order (as in the source scripts): the OA link, every other OA location OpenAlex knows, links found on
HTML landing pages (citation_pdf_url, HAL /document, *.pdf), then arXiv by title (accepted only when
the titles agree to 0.9), then Semantic Scholar by DOI. Only content starting with %PDF- is a PDF.
Added here, because the source once kept an unrelated file: the first two pages must contain the DOI
or at least 80 % of the title words, and the last page must have text.
What cannot be fetched goes to `todo_manual.csv`; PDFs the user drops into `inbox/` are claimed.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import html
import io
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .net import Net, NetError, atomic_write
from .openalex import alt_locations

FIELDS = ["id", "doi", "cites", "year", "journal", "title", "file", "sha256", "bytes", "source", "status",
          "title_hit", "note"]
ATOM = {"a": "http://www.w3.org/2005/Atom"}
MAX_TRIED = 14
words = lambda s: [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 3]
norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def slug(s: str, n: int = 60) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s or "").strip("_")[:n].rstrip("_")


def file_name(rec: dict) -> str:
    # the id (not the citation count, as in the source) ends the name: counts change at every refresh
    return f"{rec.get('year')}_{slug(rec.get('journal'), 20)}_{slug(rec.get('title'))}_{rec['id']}.pdf"


def pdf_text(data: bytes) -> dict:
    """Text of the first two pages and the size of the last page's text. Needs PyMuPDF."""
    try:
        import pymupdf as mu
    except ImportError:
        try:
            import fitz as mu
        except ImportError:
            raise RuntimeError('核对 PDF 内容需要 PyMuPDF：请运行 pip install "arkit[pdf]"（或 pip install pymupdf）'
                               ' / PDF verification needs PyMuPDF') from None
    doc = mu.open(stream=data, filetype="pdf")
    try:
        n = doc.page_count
        head = " ".join(doc[i].get_text() for i in range(min(2, n)))
        return {"pages": n, "head": head, "last_chars": len(doc[n - 1].get_text().strip()) if n else 0}
    finally:
        doc.close()


def verify_pdf(data: bytes, title: str, doi: str = "", text_fn: Callable[[bytes], dict] | None = None) -> dict:
    """{"pdf", "pages", "lastpage_chars", "doi_on_page", "title_hit", "ok", "why"}"""
    rec = {"pdf": b"%PDF-" in data[:1024], "ok": False, "title_hit": 0.0}
    if not rec["pdf"]:
        return dict(rec, why="not a PDF")
    try:
        t = (text_fn or pdf_text)(data)
    except RuntimeError:
        raise
    except Exception as e:
        return dict(rec, why=f"cannot open: {type(e).__name__}")
    txt = (t.get("head") or "").lower()
    flat = re.sub(r"\s+", "", txt)
    tw = words(title)
    rec.update(pages=t.get("pages", 0), lastpage_chars=t.get("last_chars", 0),
               doi_on_page=bool(doi) and doi.lower() in flat,
               title_hit=round(sum(w in txt for w in tw) / max(1, len(tw)), 2))
    if not flat and not rec["lastpage_chars"]:
        return dict(rec, why="no text layer")
    rec["ok"] = rec["lastpage_chars"] > 0 and (rec["doi_on_page"] or rec["title_hit"] >= 0.8)
    rec["why"] = "" if rec["ok"] else ("last page has no text" if not rec["lastpage_chars"] else "title and DOI not found on the first pages")
    return rec


def candidates(body: bytes, final: str) -> list[str]:
    """PDF links offered by an HTML landing page."""
    out, text = [], body[:400000].decode("utf-8", "ignore")
    for pat in (r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_pdf_url'):
        out += [urllib.parse.urljoin(final, html.unescape(m.group(1))) for m in re.finditer(pat, text, re.I)]
    if "hal.science" in final and not final.rstrip("/").endswith("/document"):
        out.append(final.rstrip("/") + "/document")
    out += [urllib.parse.urljoin(final, html.unescape(m.group(1)))
            for m in re.finditer(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', text, re.I)]
    return list(dict.fromkeys(out))[:6]


def arxiv_pdf_url(net: Net, title: str) -> tuple[str, float]:
    """(pdf url, title similarity) of the best arXiv match by title words, ("", score) when below 0.9."""
    q = " AND ".join(f"ti:{w}" for w in [w for w in norm(title).split() if len(w) > 3][:5])
    if not q:
        return "", 0.0
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": q, "max_results": "5"})
    try:
        root = ET.fromstring(net.get(url, tries=2, timeout=60)[1])
    except Exception:
        return "", 0.0
    best, score = None, 0.0
    for e in root.findall("a:entry", ATOM):
        s = difflib.SequenceMatcher(None, norm(e.findtext("a:title", "", ATOM)), norm(title)).ratio()
        if s > score:
            best, score = e, s
    if best is None or score < 0.9:
        return "", score
    pdf = [x.get("href") for x in best.findall("a:link", ATOM) if x.get("title") == "pdf"]
    return (pdf[0].replace("http://", "https://") if pdf else ""), score


def s2_urls(net: Net, doi: str) -> list[str]:
    url = ("https://api.semanticscholar.org/graph/v1/paper/DOI:" + urllib.parse.quote(doi, safe="/")
           + "?fields=openAccessPdf,externalIds")
    try:
        d = net.json(url, tries=3, timeout=30)
    except Exception:
        return []
    out = [u for u in [(d.get("openAccessPdf") or {}).get("url")] if u]
    ax = (d.get("externalIds") or {}).get("ArXiv")
    return out + ([f"https://arxiv.org/pdf/{ax}"] if ax else [])


def fetch_pdf(net: Net, rec: dict, outdir: Path, ident: dict | None = None, *,
              text_fn: Callable[[bytes], dict] | None = None, fallbacks: tuple = ("arxiv", "s2")) -> dict:
    """Try every source for one paper; returns its manifest row."""
    row = {"id": rec["id"], "doi": rec.get("doi") or "", "cites": rec.get("cites", 0), "year": rec.get("year"),
           "journal": rec.get("journal"), "title": rec.get("title"), "file": "", "sha256": "", "bytes": 0,
           "source": rec.get("oa_pdf") or rec.get("oa_url") or "", "status": "failed", "title_hit": "", "note": ""}
    tried, notes, scan = set(), [], None

    def accept(body: bytes, src: str, status: str) -> bool:
        nonlocal scan
        v = verify_pdf(body, rec.get("title") or "", rec.get("doi") or "", text_fn)
        if not v["ok"]:
            notes.append(f"{v['why']} ({urllib.parse.urlsplit(src).netloc})")
            if v["why"] == "no text layer" and scan is None:
                scan = (body, src)
            return False
        _store(row, outdir, file_name(rec), body, src, status, v["title_hit"])
        return True

    def pull(u: str, status: str, follow: list | None = None) -> bool:
        if not u or u in tried or len(tried) >= MAX_TRIED:
            return False
        tried.add(u)
        try:
            final, body = net.get(u)
        except NetError as e:
            notes.append(str(e)[:80])
            return False
        if body[:5] == b"%PDF-":
            return accept(body, final, status)
        if follow is not None:
            follow += candidates(body, final)
        return False

    queue = [rec.get("oa_pdf"), rec.get("oa_url")]
    if rec.get("doi"):
        queue += alt_locations(net, rec["doi"], ident)
    while queue:
        if pull(queue.pop(0), "ok", queue):
            return row
    if "arxiv" in fallbacks:
        u, _ = arxiv_pdf_url(net, rec.get("title") or "")
        if pull(u, "ok(arXiv preprint)"):
            return row
    if "s2" in fallbacks and rec.get("doi"):
        for u in s2_urls(net, rec["doi"]):
            if pull(u, "ok(alt)"):
                return row
    if scan:  # a scanned file cannot be checked by its text: keep it, but never call it ok
        _store(row, outdir, file_name(rec), scan[0], scan[1], "unverified(no text layer)", "")
    row["note"] = "; ".join(dict.fromkeys(notes))[:300] or "no open-access source answered"
    return row


def _store(row: dict, outdir: Path, name: str, body: bytes, src: str, status: str, hit) -> None:
    atomic_write(Path(outdir) / name, body)
    row.update(file=name, sha256=hashlib.sha256(body).hexdigest(), bytes=len(body), source=src, status=status,
               title_hit=hit, note="")


def load_manifest(outdir: Path) -> dict[str, dict]:
    p = Path(outdir) / "manifest.csv"
    if not p.is_file():
        return {}
    with open(p, encoding="utf-8-sig", newline="") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save_manifest(outdir: Path, rows: dict[str, dict]) -> None:
    def table(items, fields):
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(items)
        return "\ufeff" + buf.getvalue()

    items = sorted(rows.values(), key=lambda r: -int(r.get("cites") or 0))
    atomic_write(Path(outdir) / "manifest.csv", table(items, FIELDS))
    # the closing step of the loop the source needed: what a person has to fetch by hand
    todo = [dict(r, doi_url="https://doi.org/" + r["doi"] if r.get("doi") else "", save_as=r.get("file") or "")
            for r in items if not str(r.get("status", "")).startswith("ok")]
    atomic_write(Path(outdir) / "todo_manual.csv",
                 table(todo, ["cites", "year", "journal", "title", "doi_url", "source", "status", "note"]))


def claim_inbox(outdir: Path, pending: list[dict], rows: dict[str, dict], *,
                text_fn: Callable[[bytes], dict] | None = None) -> int:
    """PDFs a person saved to <outdir>/inbox/ are matched to papers still missing, by the same check."""
    inbox, n = Path(outdir) / "inbox", 0
    left = {r["id"]: r for r in pending}
    for p in sorted(inbox.glob("*.pdf")) if inbox.is_dir() else []:
        data = p.read_bytes()
        if data[:5] != b"%PDF-":
            continue
        try:
            t = (text_fn or pdf_text)(data)
        except RuntimeError:
            raise
        except Exception:
            continue
        best, hit = None, 0.0
        for rec in left.values():
            v = verify_pdf(data, rec.get("title") or "", rec.get("doi") or "", lambda _b: t)
            score = 2.0 if v.get("doi_on_page") else v["title_hit"]
            if v["ok"] and score > hit:
                best, hit = rec, score
        if best is None:
            continue
        row = dict(rows.get(best["id"]) or {"id": best["id"], "doi": best.get("doi") or "",
                                              "cites": best.get("cites", 0), "year": best.get("year"),
                                              "journal": best.get("journal"), "title": best.get("title")})
        _store(row, outdir, file_name(best), data, "inbox/" + p.name, "ok(manual)", min(hit, 1.0))
        rows[best["id"]] = row
        del left[best["id"]]
        p.unlink()
        n += 1
    return n


def download_all(net: Net, recs: list[dict], outdir: Path, ident: dict | None = None, *, workers: int = 4,
                 retry_failed: bool = False, text_fn: Callable[[bytes], dict] | None = None,
                 log: Callable[[str], None] = lambda s: None) -> dict[str, dict]:
    """Fetch what is still missing. The manifest is rewritten after every paper, so a stop loses nothing."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    rows = load_manifest(outdir)
    have = lambda r: str(r.get("status", "")).startswith("ok") and (outdir / r.get("file", "")).is_file()
    pending = [r for r in recs if not (r["id"] in rows and have(rows[r["id"]]))]
    if claim_inbox(outdir, pending, rows, text_fn=text_fn):
        save_manifest(outdir, rows)
        pending = [r for r in pending if not have(rows.get(r["id"], {}))]
    todo = [r for r in pending if retry_failed or r["id"] not in rows]
    lock, done = threading.Lock(), [0]

    def one(rec: dict) -> None:
        row = fetch_pdf(net, rec, outdir, ident, text_fn=text_fn)
        with lock:
            rows[rec["id"]] = row
            save_manifest(outdir, rows)
            done[0] += 1
            log(f"pdf [{done[0]}/{len(todo)}] {row['status']:10s} {(rec.get('title') or '')[:60]}")

    with ThreadPoolExecutor(max(1, workers)) as ex:
        list(ex.map(one, todo))
    if not todo:
        save_manifest(outdir, rows)
    return rows
