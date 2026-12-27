"""How far our text is from the real papers of the journal, feature by feature.

  gap.py build/text.txt [--journal J]          prints the features outside the 10-90% band of real papers
  gap.py --make                                measure the real papers afresh, if the domain pack has no measurement of its own

It is a smoke detector, not a target: read the real papers to see what to do about a flagged line, and never
insert words just to move a number. A typical real paper has 3-8 flagged lines of its own.
A band is only drawn for a journal with at least 15 real papers in the corpus; below that nothing is flagged, and the tool says so.

The measurement of the real papers belongs to the domain pack (<corpus>/real_feats.json and vocab.json, made when the pack
was built). This tool reads it and never writes there. Only when the pack has none does it measure the papers itself, by
the same rules, into gap_cache/ next to this file.
"""
import argparse, collections, json, os, re, sys
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import corpus as C  # noqa: E402
import toolcfg  # noqa: E402

MIN_PAPERS = 15

NAME = {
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


NEED = ('gap.py needs numpy (pip install "arkit[write]", or pip install numpy); '
        "without it the distance to the journal's prose is not measured")
_LIG = ("ffi", "ffl", "fi", "ff", "fl")


def _np():
    try:
        import numpy as np
        return np
    except ImportError:
        sys.exit(NEED)


def _save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(tmp, path)


def vocab(corp, X):
    """Words of the real papers, by the rule of the domain pack's own measurement: a word counts when it occurs at least
    twice (once in a corpus of fewer than ten papers) and is not the damaged form of a more frequent word (PDF text loses
    the ligatures fi, fl, ff, ffi, ffl: "dened")."""
    occ = collections.Counter()
    for x in X:
        try:
            occ.update(re.findall(r"[a-z]{3,}", corp.txt(x).read_text(encoding="utf-8", errors="replace").lower()))
        except OSError:
            continue
    floor = 2 if len(X) >= 10 else 1
    damaged = lambda w: len(w) >= 4 and any(occ.get(w[:i] + g + w[i:], 0) > occ[w] for i in range(len(w) + 1) for g in _LIG)  # noqa: E731
    return sorted(w for w, n in occ.items() if n >= floor and not damaged(w))


def make(corp, voc=None):
    """Measure every real paper: (rows as in real_feats.json, the vocabulary used). Writes nothing."""
    _np()
    import textfeats as T
    X = corp.index()
    voc = vocab(corp, X) if voc is None else voc
    T.use_vocab(voc)
    rows = []
    for x in X:
        try:
            F = T.feats(T.parse(T.fixlig(T.load(corp.txt(x)))), "")[0]
        except Exception as e:                      # one unreadable paper must not cost the band of the others
            print(f"  skipped {x['paper_id']}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        rows.append({"id": x["paper_id"], "j": x["journal"], **{k: (None if v is None or v != v else round(float(v), 4)) for k, v in F.items() if k in NAME}})
    return rows, voc


def real(corp, cache=None, note=None, fresh=False):
    """(rows of the real papers, vocabulary: a file or a list). The domain pack's own measurement is taken as it is and is
    never written by this tool, however old; `note` is told when papers have joined the corpus since. A pack without one is
    measured here, into `cache` (a directory of the paper, or None = kept in memory only)."""
    own, pv = corp.root / "real_feats.json", corp.root / "vocab.json"
    ids = sorted(x["paper_id"] for x in corp.index())
    if own.is_file():
        rows = json.loads(own.read_text(encoding="utf-8"))
        new = len(set(ids) - {r.get("id") for r in rows})
        if new and note:
            note(f"{new} of the {len(ids)} papers of the corpus are not in its measurement ({own.name}); the band is drawn "
                 "without them. Building the domain pack again measures them.")
        return rows, pv
    voc = json.loads(pv.read_text(encoding="utf-8")) if pv.is_file() else None
    if cache is not None and not fresh:
        try:
            c = json.loads((Path(cache) / "real_feats.json").read_text(encoding="utf-8"))
            if c["ids"] == ids and c["pack_vocab"] == (voc is not None):
                return c["rows"], (pv if voc is not None else Path(cache) / "vocab.json")
        except (OSError, ValueError, KeyError, TypeError):
            pass
    rows, used = make(corp, voc)
    if cache is not None:
        try:
            if voc is None:
                _save(Path(cache) / "vocab.json", used)
            _save(Path(cache) / "real_feats.json", {"ids": ids, "pack_vocab": voc is not None, "rows": rows})
        except OSError:                             # a cache that cannot be written costs time, not the measurement
            pass
    return rows, used


def measure(path, voc=None):
    """Features of one text. `voc`: the vocabulary of the real papers (file or list) that mends lost ligatures."""
    _np()
    import textfeats as T
    T.use_vocab(voc if voc is not None else [])
    return T.feats(T.parse(T.fixlig(T.load(path))), "")[0]


def gap(path, journal, corp, cache=None, note=None):
    """(flagged features, our features, number of real papers of the journal)"""
    np = _np()
    rows, voc = real(corp, cache, note)
    F = measure(path, voc)
    out, n = [], sum(r["j"] == journal for r in rows)
    for k, nm in NAME.items():
        y = np.array([r[k] for r in rows if r["j"] == journal and r.get(k) is not None], float)
        v = F.get(k)
        if v is None or v != v or len(y) < MIN_PAPERS:
            continue
        lo, med, hi = np.percentile(y, [10, 50, 90])
        if v < lo or v > hi:
            out.append(dict(what=nm, ours=round(float(v), 1), typical=round(float(med), 1), band=[round(float(lo), 1), round(float(hi), 1)],
                            far=round(float((v - hi) / max(hi - med, .3) if v > hi else (lo - v) / max(med - lo, .3)), 1)))
    return sorted(out, key=lambda o: -o["far"]), F, n


def main(argv=None):
    toolcfg.utf8()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text", nargs="?"); ap.add_argument("--journal"); ap.add_argument("--json"); ap.add_argument("--make", action="store_true")
    a = ap.parse_args(argv)
    corp = C.from_config(H)
    if corp is None:
        print("style gap not measured: " + C.NONE.split(". ")[0] + ".")
        return 0
    cache, notes = H / "gap_cache", []
    if a.make:
        if (corp.root / "real_feats.json").is_file():
            print(f"nothing to do: the domain pack holds its own measurement ({corp.root / 'real_feats.json'}), and this tool does not write there. "
                  "Building the domain pack again measures new papers.")
        else:
            print(f"measured {len(real(corp, cache, fresh=True)[0])} real papers -> {cache / 'real_feats.json'}")
        return 0
    if not a.text:
        ap.error("text file needed (build/text.txt)")
    journal = a.journal or toolcfg.load(H).get("journal") or ""
    G, F, n = gap(a.text, journal, corp, cache, notes.append)
    for x in notes:
        print("note: " + x)
    if n < MIN_PAPERS:
        print(f"style gap not measured: the corpus has {n} real papers of {journal}, a band needs {MIN_PAPERS} ({F['_nw']} words of running text)")
    else:
        print(f"{len(G)} of {len(NAME)} features outside the 10-90% band of real {journal} papers ({F['_nw']} words of running text)")
    for g in G:
        print(f"  {g['what']:<66} ours {g['ours']:<7} typical {g['typical']:<6} band {g['band'][0]}-{g['band'][1]}")
    if a.json:
        Path(a.json).write_text(json.dumps(G, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
