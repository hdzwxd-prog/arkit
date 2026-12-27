"""OpenAlex queries of the literature index (no key needed).

Kept from the source scripts: page-based paging (cursor paging is refused without a key), queries split
by year so no query passes the 10 000-record ceiling of page-based paging, `select` to keep pages small.
Added here: a single year over the ceiling is split by publication date, down to one day.
Every page is cached as a file, so an interrupted build continues at the first missing page.
"""
from __future__ import annotations

import datetime
import json
import re
import urllib.parse
from pathlib import Path
from typing import Callable

from .net import Net, atomic_write

API = "https://api.openalex.org"
SELECT = ("id,doi,title,publication_year,cited_by_count,fwci,primary_topic,open_access,best_oa_location,"
          "authorships,abstract_inverted_index")
PER_PAGE = 200
CEILING = 10000          # page * per_page may not pass this
ABSTRACT_MAX = 3000


def ident_query(ident: dict | None) -> dict:
    """mailto (polite pool) and optional api_key; both are stripped from cache keys and logs."""
    return {k: v for k, v in (ident or {}).items() if k in ("mailto", "api_key") and v}


def short_id(x: str | None) -> str:
    return (x or "").rstrip("/").rsplit("/", 1)[-1]


def source_filter(journal: dict) -> str | None:
    if journal.get("openalex_source"):
        return "primary_location.source.id:" + short_id(journal["openalex_source"])
    if journal.get("issn"):
        return "primary_location.source.issn:" + str(journal["issn"]).strip()
    return None


def works_url(flt: str, page: int, ident: dict | None = None, *, select: str = SELECT,
              per_page: int = PER_PAGE) -> str:
    q = {"filter": flt, "per_page": str(per_page), "page": str(page), "select": select, **ident_query(ident)}
    return API + "/works?" + urllib.parse.urlencode(q, safe=":,*|!=@")


def abstract_text(inv: dict | None) -> str:
    """OpenAlex stores abstracts as word -> positions; put the words back in order."""
    if not inv:
        return ""
    pos = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in pos)[:ABSTRACT_MAX]


def to_record(w: dict, journal_id: str, abstracts: bool = True) -> dict:
    oa, best = w.get("open_access") or {}, w.get("best_oa_location") or {}
    topic = w.get("primary_topic") or {}
    au = [(a.get("author") or {}).get("display_name") or "" for a in (w.get("authorships") or [])]
    rec = {"id": short_id(w.get("id")), "title": w.get("title") or "", "year": w.get("publication_year"),
           "journal": journal_id, "doi": (w.get("doi") or "").replace("https://doi.org/", "").lower(),
           "cites": w.get("cited_by_count") or 0, "fwci": w.get("fwci"),
           "topic_id": short_id(topic.get("id")), "topic": topic.get("display_name") or "",
           "authors": ", ".join(au[:3]) + (" et al." if len(au) > 3 else ""),
           "is_oa": bool(oa.get("is_oa")), "oa_url": oa.get("oa_url") or "", "oa_pdf": best.get("pdf_url") or ""}
    if abstracts:
        rec["abstract"] = abstract_text(w.get("abstract_inverted_index"))
    return rec


def year_chunks(y0: int, y1: int, span: int) -> list[tuple[int, int]]:
    span = max(1, int(span))
    return [(a, min(a + span - 1, y1)) for a in range(y0, y1 + 1, span)]


def cache_stem(cache: Path, journal_id: str, y0: int, y1: int) -> Path:
    return Path(cache) / re.sub(r"[^A-Za-z0-9_.-]+", "_", journal_id) / f"{y0}-{y1}"


def fetch_years(net: Net, cache: Path, journal: dict, y0: int, y1: int, ident: dict | None = None, *,
                abstracts: bool = True, log: Callable[[str], None] = lambda s: None,
                cut: list[dict] | None = None, days: tuple[datetime.date, datetime.date] | None = None) -> list[dict]:
    """All articles of one journal published in y0..y1.

    A query over the paging ceiling is halved: by year, and inside one year by publication date (`days`,
    set only by this recursion). One day over the ceiling cannot be halved; what is missing is then appended
    to `cut` ({journal, from, to, count, fetched}) on every call, also when the pages come from the cache."""
    stem = cache_stem(cache, journal["id"], y0, y1)
    if days:
        flt = f"from_publication_date:{days[0]},to_publication_date:{days[1]},type:article,{source_filter(journal)}"
        # the name still starts with "<year>-<year>.", so drop_cached_years finds these files too
        stem = stem.with_name(f"{stem.name}.{days[0]:%m%d}-{days[1]:%m%d}")
    else:
        flt = f"publication_year:{y0}-{y1},type:article,{source_filter(journal)}"
    split, cutmark = stem.with_name(stem.name + ".split"), stem.with_name(stem.name + ".cut")
    kw = dict(abstracts=abstracts, log=log, cut=cut)

    def halves() -> list[dict]:
        if y1 > y0:
            mid = (y0 + y1) // 2
            return fetch_years(net, cache, journal, y0, mid, ident, **kw) + \
                fetch_years(net, cache, journal, mid + 1, y1, ident, **kw)
        d0, d1 = days or (datetime.date(y0, 1, 1), datetime.date(y0, 12, 31))
        mid = d0 + (d1 - d0) // 2
        return fetch_years(net, cache, journal, y0, y1, ident, days=(d0, mid), **kw) + \
            fetch_years(net, cache, journal, y0, y1, ident, days=(mid + datetime.timedelta(days=1), d1), **kw)

    if split.is_file():
        return halves()
    out, page = [], 1
    while True:
        p = stem.with_name(f"{stem.name}.p{page}.json")
        if p.is_file():
            recs = json.loads(p.read_text(encoding="utf-8"))
        else:
            d = net.json(works_url(flt, page, ident))
            count = (d.get("meta") or {}).get("count") or 0
            if page == 1 and count > CEILING:
                if y1 > y0 or not days or days[1] > days[0]:
                    atomic_write(split, str(count))
                    return halves()
                atomic_write(cutmark, str(count))
            recs = [to_record(w, journal["id"], abstracts) for w in d.get("results") or []]
            atomic_write(p, json.dumps(recs, ensure_ascii=False))
        out += recs
        if len(recs) < PER_PAGE or (page + 1) * PER_PAGE > CEILING:
            if cutmark.is_file():
                n = int(cutmark.read_text(encoding="utf-8") or 0)
                log(f"warning: {journal['id']} has {n} articles on {days[0]}; only {len(out)} could be fetched "
                    "(one day cannot be split further)")
                if cut is not None:
                    cut.append({"journal": journal["id"], "from": str(days[0]), "to": str(days[1]),
                                "count": n, "fetched": len(out)})
            return out
        page += 1


def drop_cached_years(cache: Path, journal_id: str, years: list[int]) -> int:
    """Remove cached chunks that contain one of `years` (citation counts and new papers are refetched)."""
    d = cache_stem(cache, journal_id, 0, 0).parent
    n = 0
    for p in (d.glob("*") if d.is_dir() else []):
        m = re.match(r"(\d+)-(\d+)\.", p.name)
        if m and any(int(m.group(1)) <= y <= int(m.group(2)) for y in years):
            p.unlink()
            n += 1
    return n


def alt_locations(net: Net, doi: str, ident: dict | None = None) -> list[str]:
    """Every open-access location OpenAlex lists for a DOI (PDF links first, then landing pages)."""
    q = urllib.parse.urlencode({"select": "locations", **ident_query(ident)}, safe="@")
    try:
        d = net.json(f"{API}/works/doi:{urllib.parse.quote(doi, safe='/:')}?{q}", tries=2, timeout=60)
    except Exception:
        return []
    locs = [x for x in d.get("locations") or [] if x.get("is_oa")]
    return [x["pdf_url"] for x in locs if x.get("pdf_url")] + \
        [x["landing_page_url"] for x in locs if x.get("landing_page_url")]
