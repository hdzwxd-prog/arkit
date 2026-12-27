"""Corpus -> what the style checks of the writing step read:

  vocab.json         list of lower-case words of the real papers (mends ligatures lost in PDF text)
  vocab_counts.json  {word: [occurrences, papers]} behind that list
  real_feats.json    one row per paper: the 48 text features below + "id" + "j" (journal); null where not measurable
  bands.json         {journal: {feature: {"n", "p10", "p50", "p90"}}}, plus "_all" over every journal
  hardstats.json     {paper_id: {pages, words_body, words_abstract, n_figs, n_tables, n_eqs, n_sections, n_refs,
                                 recent5_ref_share}}
and per journal profiles/<J>/ranges.json: [p10, p90] of those counts.  Needs numpy.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

NEED_NUMPY = "文本特征统计需要 numpy：pip install numpy（或 pip install \"arkit[sci]\"）"
MIN_BAND_N = 15          # the gap check ignores a feature with fewer real papers than this in the journal

# feature key -> plain name (shown to the writer); the keys and their order are the contract of real_feats.json
FEATURES = {
 "words_abstract": "abstract, words", "num_abstract": "numbers in the abstract, per 1000 words", "num_intro": "numbers in the introduction, per 1000 words",
 "num_method": "numbers in formulation and method, per 1000 words", "num_results": "numbers in the results text, per 1000 words",
 "num_concl": "numbers in the conclusions, per 1000 words", "dec_num": "decimal numbers in the running text, per 1000 words",
 "sig_ge5": "numbers with 5+ significant digits, per 1000 words", "sents_with_2plus_num_pct_results": "result sentences with two or more numbers, %",
 "paralast_number_pct": "paragraphs ending on a number, %", "x_of_y_counts": "'n of the m' counts, per 1000 words", "percent": "percentages, per 1000 words",
 "fig_caption_words": "figure caption length, words", "tab_caption_words": "table caption length, words", "words_concl": "conclusions, words", "words_intro": "introduction, words",
 "sent_len_mean": "sentence length, words", "sent_long_ge40_pct": "sentences of 40+ words, %", "sent_with_semicolon_pct": "sentences with a semicolon, %",
 "emdash": "em dashes, per 1000 words", "hyphen_3part": "three-part hyphenated words, per 1000 words", "acronym_tokens": "acronyms, per 1000 words",
 "codes_repeated": "letter-number codes used repeatedly, per 1000 words", "baseline": "'baseline', per 1000 words", "case_num": "'case 3', 'scenario 7', per 1000 words",
 "checks_strict": "'independently verified', 'recomputed', 'checked', per 1000 words", "tolerance": "'tolerance', 'rounding', 'digits', per 1000 words",
 "however": "'However', per 1000 words", "therefore_group": "'therefore, thus, hence', per 1000 words", "moreover": "'moreover, furthermore, in addition', per 1000 words",
 "explain": "words that give a reason (because, due to, since), per 1000 words", "note_that": "'note that', per 1000 words",
 "it_can_be_seen": "'it can be seen' and similar, per 1000 words", "eval_adj": "evaluative words (good, effective, significant), per 1000 words",
 "adverb_ly": "-ly adverbs, per 1000 words", "passive": "passive verbs, per 1000 words", "is_defined": "'is defined as', 'denotes', per 1000 words", "assume": "'assume', per 1000 words",
 "respectively": "'respectively', per 1000 words", "every_each": "'every, each, all', per 1000 words", "with_abs": "', with a ...' tails, per 1000 words", "rather_than": "'rather than', 'instead of', per 1000 words",
 "cite_intro": "citations in the introduction, per 1000 words", "eq_density": "numbered equations per 1000 words", "where_after_eq_pct": "equations followed by 'where', %",
 "sents_per_cited_fig": "sentences spent on each figure", "para_words_median": "paragraph length, words", "para_1sent_pct": "one-sentence paragraphs, %"}
RANGE_KEYS = ("pages", "n_refs", "n_figs", "n_tables", "words_abstract", "recent5_ref_share", "n_eqs", "n_sections", "words_body")
_LIG = ("ffi", "ffl", "fi", "ff", "fl")
_WORD = re.compile(r"[a-z]{3,}")


def _np():
    try:
        import numpy
        return numpy
    except ImportError:
        raise RuntimeError(NEED_NUMPY) from None


def _T():
    _np()
    from . import textfeats
    return textfeats


def build_vocab(corpus: Path, rows: list[dict]) -> tuple[list[str], dict]:
    """Words of the corpus.  A word enters the list when it occurs at least twice (once in a corpus of fewer than
    ten papers), and not when it is the damaged form of a more frequent word: PDF text loses the ligatures fi, fl,
    ff, ffi, ffl ("dened"), and the list is what decides which spelling is the real one."""
    occ, papers = Counter(), Counter()
    for r in rows:
        f = Path(corpus) / r["txt"]
        if not f.is_file():
            continue
        words = _WORD.findall(f.read_text(encoding="utf-8", errors="replace").lower())
        occ.update(words)
        papers.update(set(words))
    floor = 2 if len(rows) >= 10 else 1

    def damaged(w: str) -> bool:
        if len(w) < 4:
            return False
        return any(occ.get(w[:i] + g + w[i:], 0) > occ[w] for i in range(len(w) + 1) for g in _LIG)
    vocab = sorted(w for w, n in occ.items() if n >= floor and not damaged(w))
    counts = {w: [occ[w], papers[w]] for w in vocab}
    return vocab, counts


def _clean(v):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v != v or v in (float("inf"), float("-inf")) else round(v, 4)


def _refs_stats(refs: list[str], body: str, year: int) -> tuple[int | None, float | None]:
    """Number of references and the share published within five years of the paper, estimated from the text."""
    n = sum(1 for ln in refs if re.match(r"^(?:\[\d{1,3}\]|\d{1,3}\.\s+[A-Z])", ln))
    if n < 3:   # reference list not recognisable: the highest bracketed citation number in the body
        cited = [int(x) for grp in re.findall(r"\[\s*(\d{1,3}(?:\s*[,–\-;]\s*\d{1,3})*)\s*\]", body)
                 for x in re.findall(r"\d+", grp)]
        n = max(cited) if cited else 0
    years = [int(y) for y in re.findall(r"\b((?:19|20)\d\d)\b", " ".join(refs))]
    years = [y for y in years if 1900 <= y <= (year or 9999)]
    share = sum(y >= year - 5 for y in years) / len(years) if year and len(years) >= 5 else None
    return (n or None), share


def measure(txt: Path, vocab_file: Path | None = None) -> tuple[dict, dict]:
    """(48 features, hard counts) of one extracted text."""
    T = _T()
    if vocab_file is not None:
        T.use_vocab(vocab_file)
    d = T.parse(T.fixlig(T.load(str(txt))))
    F, _ab, body, _S = T.feats(d, "")
    feats = {k: _clean(F.get(k)) for k in FEATURES}
    hard = {"words_body": int(F.get("_nw") or 0), "words_abstract": int(feats["words_abstract"]) if feats["words_abstract"] else None,
            "n_figs": len({n for a, n, _ in d["caps"] if a == "fig"}), "n_tables": len({n for a, n, _ in d["caps"] if a == "tab"}),
            "n_eqs": int(d["neq"]), "n_sections": len(d["heads"]), "_refs": d["refs"], "_body": body}
    return feats, hard


def build_feats(corpus: Path, rows: list[dict], log=None) -> tuple[list[dict], dict]:
    """real_feats rows and hardstats for every paper of the index (a paper whose text cannot be parsed is skipped
    and reported through log)."""
    feats, hard = [], {}
    vocab_file = Path(corpus) / "vocab.json"
    for r in rows:
        f = Path(corpus) / r["txt"]
        try:
            F, H = measure(f, vocab_file)
        except Exception as e:  # noqa: BLE001  one odd PDF text must not stop the corpus
            if log:
                log(f"features: {r['paper_id']} skipped ({type(e).__name__}: {e})")
            continue
        n_refs, share = _refs_stats(H.pop("_refs"), H.pop("_body"), int(r.get("year") or 0))
        feats.append({**F, "id": r["paper_id"], "j": r["journal"]})
        hard[r["paper_id"]] = {"pages": r.get("pages"), **H, "n_refs": n_refs, "recent5_ref_share": _clean(share)}
    return feats, hard


def _pct(vals: list[float]) -> dict:
    np = _np()
    lo, med, hi = np.percentile(np.array(vals, float), [10, 50, 90])
    return {"n": len(vals), "p10": round(float(lo), 3), "p50": round(float(med), 3), "p90": round(float(hi), 3)}


def bands(feats: list[dict]) -> dict:
    """10-50-90 % of every feature per journal ("_all" = every paper).  `n` is the number of papers in which the
    feature could be measured; a band with n below MIN_BAND_N is too thin to judge a draft by."""
    out: dict = {}
    for j in sorted({r["j"] for r in feats}) + ["_all"]:
        rows = [r for r in feats if j == "_all" or r["j"] == j]
        out[j] = {}
        for k in FEATURES:
            y = [r[k] for r in rows if r.get(k) is not None]
            if y:
                out[j][k] = _pct(y)
    return out


def ranges(hard: dict, rows: list[dict], journal: str) -> dict:
    """profiles/<J>/ranges.json: [p10, p90] of the hard counts over the journal's papers, medians, n."""
    ids = [r["paper_id"] for r in rows if r["journal"] == journal and r["paper_id"] in hard]
    years = sorted(int(r.get("year") or 0) for r in rows if r["journal"] == journal and r.get("year"))
    out: dict = {"_note": f"{journal}: empirical [p10, p90] ranges over {len(ids)} exemplar papers"
                          + (f" ({years[0]}-{years[-1]})" if years else "") + ", counted from extracted PDF text "
                          "(figures and tables from their captions, references from the reference list). "
                          "recent5_ref_share = share of references published within 5 years of the paper.",
                 "median": {}, "n": len(ids)}
    for k in RANGE_KEYS:
        y = [hard[i][k] for i in ids if hard[i].get(k) is not None]
        if y:
            p = _pct(y)
            out[k], out["median"][k] = [p["p10"], p["p90"]], p["p50"]
        else:
            out[k] = None
    return out


def dump(path: Path, obj) -> None:
    tmp = Path(path).with_suffix(Path(path).suffix + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8", newline="\n")
    tmp.replace(path)
