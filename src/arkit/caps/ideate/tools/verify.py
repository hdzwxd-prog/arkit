"""Check the papers an agent cites: every one needs a DOI or URL that was verified; the rest is marked.

Order: the project's library (metadata already from OpenAlex) -> the Crossref and OpenAlex APIs by DOI
(the source's agents fell back to these when publisher pages answered 403) -> the agent's own
`verified_by`, which counts only when no script check was asked for. An API answer can also take a claim
away: a DOI that resolves to another title, or to nothing, or that no service could check, is marked
unverified whatever the agent wrote.
"""
from __future__ import annotations

import difflib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

UA = "Mozilla/5.0 (compatible; arkit-ideate/0.1; research literature tool)"
norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def bare_doi(x) -> str:
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", str(x or "").strip(), flags=re.I).lower()


SERVICES = (     # Crossref first: OpenAlex without a key often answers 429
    ("Crossref", lambda doi, q: "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/") + q.replace("&", "?", 1),
     lambda d: {"title": ((d.get("message") or {}).get("title") or [""])[0],
                "year": ((((d.get("message") or {}).get("issued") or {}).get("date-parts") or [[None]])[0] or [None])[0]}),
    ("OpenAlex", lambda doi, q: "https://api.openalex.org/works/doi:" + urllib.parse.quote(doi, safe="/:")
     + "?select=title,publication_year" + q,
     lambda d: {"title": d.get("title"), "year": d.get("publication_year")}))


def _ask(url: str, timeout: int, wait: float) -> dict | None | str:
    """The JSON answer; None for "this service does not know the DOI" (404); a string for "no answer"."""
    why = ""
    for k in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            why = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:      # other 4xx will not change on a retry
                return why
        except ValueError:
            return "not JSON"
        except OSError as e:
            why = type(e).__name__
        finally:
            time.sleep(0.2)
        if k == 0:
            time.sleep(wait)
    return why


def api_lookup(doi: str, mailto: str = "", timeout: int = 30, wait: float = 3.0) -> dict | None:
    """{"title", "year"} from the first service that knows the DOI. None only when every service answered
    "unknown". A service that fails (429, 403, 5xx, no network) is no answer, the next one is still asked;
    when the DOI was not found and at least one service gave no answer, OSError says which."""
    q = "&mailto=" + urllib.parse.quote(mailto) if mailto else ""
    said = []
    for name, url, pick in SERVICES:
        d = _ask(url(doi, q), timeout, wait)
        if isinstance(d, dict):
            hit = pick(d)
            if hit.get("title"):
                return hit
            d = "no title in the answer"
        said.append((name, d))
    if all(d is None for _, d in said):
        return None
    raise OSError("; ".join(f"{n}: {'unknown DOI' if d is None else d}" for n, d in said))


def check_paper(p: dict, library: dict[str, dict], lookup: Callable[[str], dict | None] | None,
                cache: dict[str, dict]) -> dict:
    """{"verified": bool, "check": library|api|agent|unverified|mismatch|not_found|unchecked, "note": str}

    `unchecked`: a script check was tried and no service answered. The agent's own claim does not count then
    (verified is false), because an invented DOI would pass the same way. `agent` is left for runs where no
    script check was asked for, and for papers that have a URL but no DOI."""
    doi = bare_doi(p.get("doi"))
    claim = bool(doi or str(p.get("url") or "").strip()) and bool(str(p.get("verified_by") or "").strip())
    by_agent = {"verified": claim, "check": "agent" if claim else "unverified",
                "note": "" if claim else "no DOI/URL, or the agent did not say how it was verified"}
    if not doi:
        return by_agent
    same = lambda t: difflib.SequenceMatcher(None, norm(t), norm(p.get("title"))).ratio() >= 0.8
    if doi in library:
        ok = same(library[doi].get("title"))
        return {"verified": ok, "check": "library" if ok else "mismatch",
                "note": "" if ok else f"this DOI is another paper in the library: {library[doi].get('title')}"}
    if doi not in cache and lookup is not None:
        try:
            hit = lookup(doi)
            cache[doi] = {"state": "unknown"} if hit is None else {"state": "found", **hit}
        except Exception as e:
            cache[doi] = {"state": "error", "why": f"{type(e).__name__}: {e}"[:160]}
    c = cache.get(doi)
    if c is None:
        return by_agent
    if c["state"] == "found" and c.get("title"):
        ok = same(c["title"])
        return {"verified": ok, "check": "api" if ok else "mismatch",
                "note": "" if ok else f"the DOI resolves to another title: {c['title']}"}
    if c["state"] == "unknown":
        return {"verified": False, "check": "not_found", "note": "neither Crossref nor OpenAlex knows this DOI"}
    return {"verified": False, "check": "unchecked",
            "note": "the script could not check this DOI (" + c.get("why", "no answer") + ")"}


def settled(cache: dict[str, dict]) -> dict[str, dict]:
    """The answers worth keeping between runs; failed lookups are asked again."""
    return {k: v for k, v in cache.items() if v.get("state") in ("found", "unknown")}


def check_all(papers: list[dict], library: dict[str, dict], lookup, cache: dict[str, dict]) -> None:
    for p in papers:
        if isinstance(p, dict):
            p.update(check_paper(p, library, lookup, cache))
