"""Offline stand-in for the agents of the capability "domain".

`indexer` accepts the script's guesses; `profiler` writes small but well-formed cards and a profile whose every
sentence says it is a mock.  The black list deliberately holds a rare expression, a very common one and a broken
regular expression, so that the re-count that follows is exercised.
"""
from __future__ import annotations

import json
import random
import re
import struct
import textwrap
import zlib
from pathlib import Path

LEXICON = ("tense_voice", "cohesion", "skel_intro", "skel_contrib", "skel_model_math", "skel_algorithm",
           "skel_results", "skel_citation", "collocations", "hedge_scale")


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _reply(call: dict, obj: dict) -> str:
    if call.get("reply_path"):
        _dump(Path(call["reply_path"]), obj)
    return json.dumps(obj)


def _card(p: dict) -> dict:
    return {"paper_id": p["paper_id"], "type": "full paper (mock)",
            "outline": [{"title": "Introduction", "paragraphs": 4, "moves": ["establish territory", "gap", "contributions"]},
                        {"title": "Method", "paragraphs": 6, "moves": ["model", "derivation"]},
                        {"title": "Results", "paragraphs": 5, "moves": ["setup", "comparison"]}],
            "lit_review": "inside the introduction", "contrib": {"where": "end of introduction", "form": "numbered list", "n": 3},
            "validation": {"cases": 2, "baselines": 1, "monte_carlo": False},
            "figs_tables": [{"kind": "line plot", "page": 1, "style": "mock entry"}],
            "math": "mock entry", "components": ["keywords"],
            "phrases": [{"scene": "intro-gap", "skeleton": "However, [X] has not been addressed."},
                        {"scene": "contribution", "skeleton": "The main contributions of this paper are [X]."}]}


_S = ("The toy controller", "The reference filter", "The sample estimator", "The placeholder model", "The mock scheme")
_V = ("is compared with", "is derived from", "is applied to", "converges under", "remains bounded for", "depends on")
_O = ("the nominal case", "a bounded disturbance", "the sampled data", "all initial conditions", "an unknown parameter")
_T = ("in finite time", "with a smaller overshoot", "for every test case", "at a lower cost", "within the given bounds")


def _prose(rng: random.Random, n: int) -> list[str]:
    words = " ".join(f"{rng.choice(_S)} {rng.choice(_V)} {rng.choice(_O)} {rng.choice(_T)}." for _ in range(n))
    return textwrap.wrap(words, 88)


def _png() -> bytes:
    """A valid one-pixel white PNG, so that the page-image directory of a synthetic paper is not empty."""
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff")) + chunk(b"IEND", b""))


def synthetic_corpus(corpus: Path, journals: list[str], old: list[dict], per: int = 5) -> list[dict]:
    """Index rows of a made-up corpus (`per` texts per journal, written in the corpus format) for a dry run without
    PDFs.  Every text says that it is synthetic; rows carry source "synthetic:mock".  Existing rows are kept."""
    rows = {r["paper_id"]: r for r in old}
    seq = max([int(str(p)[:4]) for p in rows if str(p)[:4].isdigit()] or [0])
    for j in journals:
        have = sum(1 for r in rows.values() if r.get("journal") == j)
        for k in range(have, per):
            seq += 1
            year, rng = 2015 + k, random.Random(f"{j}{k}")
            pid, title = f"{seq:04d}_{year}_{j}", f"Synthetic offline text {k + 1} for {j}"
            pages = [
                [title, "Mock Author", "Abstract",
                 *textwrap.wrap("This text was generated for an offline dry run and is not a publication. ", 88), *_prose(rng, 9),
                 "I. Introduction", *_prose(rng, 8), *_prose(rng, 7)],
                ["II. Problem Formulation", *_prose(rng, 6), "x = A x + B u      (1)",
                 *textwrap.wrap("where the matrix is known and the input is bounded by the limit.", 88), *_prose(rng, 5),
                 "III. Simulation Results", *_prose(rng, 6), "Fig. 1 Synthetic caption of a figure.", *_prose(rng, 4),
                 "IV. Conclusion", *_prose(rng, 6), "References",
                 *[f"[{i}] M. Author, Synthetic reference number {i}, Journal of Mock Results, {year - i}." for i in range(1, 7)]]]
            text = "\n".join(f"===== PAGE {n} =====\n" + "\n".join(lines) + "\n" for n, lines in enumerate(pages, 1))
            _dumptext(corpus / "txt" / f"{pid}.txt", text)
            for n in range(1, len(pages) + 1):
                f = corpus / "png" / pid / f"p{n:02d}.png"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(_png())
            rows[pid] = {"paper_id": pid, "journal": j, "year": year, "title": title, "doi": "", "cites": None,
                         "source": "synthetic:mock", "txt": f"txt/{pid}.txt", "png": f"png/{pid}", "chars": len(text),
                         "pages": len(pages)}
    return sorted(rows.values(), key=lambda r: r["paper_id"])


def _dumptext(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def respond(call: dict) -> str | None:
    wd = Path(call["workdir"])
    if call.get("role") == "indexer":
        cands = json.loads((wd / "candidates.json").read_text(encoding="utf-8"))
        _dump(wd / "confirmed.json", [{"file": c["file"], "title": c.get("title") or Path(c["file"]).stem,
                                       "year": c.get("year") or 2020, "journal": c["journal"], "note": "mock: guess kept"}
                                      for c in cands])
        return _reply(call, {"status": "done", "notes": f"{len(cands)} entries"})
    m = re.search(r"_desk/jobs/([A-Za-z0-9_.-]+)\.json", call.get("task") or call.get("prompt") or "")
    if not m:
        return _reply(call, {"status": "failed", "notes": "no job file named in the task"})
    job = json.loads((wd / "_desk" / "jobs" / f"{m.group(1)}.json").read_text(encoding="utf-8"))
    out = wd / "_desk" / job["journal"]
    if job["mode"] == "cards":
        n = 0
        for p in job["papers"]:
            f = out / "cards" / f"{p['paper_id']}.json"
            if not f.is_file():
                _dump(f, _card(p))
                n += 1
        return _reply(call, {"status": "done", "notes": f"{n} cards"})
    ids = job["cards"]
    _dump(out / "patterns.json", [{"macro": "mock", "fine": "mock pattern", "description": "mock", "n": len(ids),
                                   "paper_ids": ids, "representative": ids[-2:],
                                   "typical_outline": ["Introduction", "Method", "Results", "Conclusion"]}])
    _dump(out / "figstyle_index.json", {"entries": [{"paper_id": i, "year": 0, "page": 1, "kind": "line plot",
                                                     "notes": "mock"} for i in ids], "counts": {"line plot": len(ids)}})
    for x in LEXICON:
        (out / "lexicon").mkdir(parents=True, exist_ok=True)
        (out / "lexicon" / f"{x}.md").write_text(f"# {x} ({job['journal']}, mock)\n\n- [X] is shown in [X]. "
                                                 f"(from {ids[0]})\n", encoding="utf-8")
    _dump(out / "blacklist.json", [
        {"pattern": r"\bdelve(s|d)? into\b", "kind": "ai_tone", "hint": "examine / study"},
        {"pattern": r"\bthe\b", "kind": "non_journal", "hint": "mock entry that is common in real papers"},
        {"pattern": r"it is worth noting (that", "kind": "hedge", "hint": "mock entry with a broken pattern"}])
    (out / "profile.md").write_text(
        f"# {job['journal_name']} ({job['journal']}): writing profile (mock)\n\n"
        f"Corpus: {len(ids)} papers. This file was written by the offline mock agent and measures nothing.\n\n"
        + "".join(f"## {i}. {t}\n\nMock ({ids[0]}).\n\n" for i, t in enumerate(
            ("Volume and layout", "Narrative and paragraphs", "Contributions", "Validation",
             "Figures, tables and mathematics", "Language"), 1)), encoding="utf-8")
    return _reply(call, {"status": "done", "notes": "profile written"})
