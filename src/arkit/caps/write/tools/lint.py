"""Words and numbers in paper/ that need a second look.  lint.py [--json file]

  leak      vocabulary of the way the method was found (plan/never.txt and a general list); also looked for in theory/ and results/ notes
  number    values in problem / theory / method sections, where symbols are expected
  untraced  numbers in abstract, results, conclusion and tables that results/ does not contain
  caption   captions longer than the journal's
  phrase    expressions the journal does not use (count in its real papers in brackets)
Each line is a question, not an order: a flagged word may be right in its place.
"""
import argparse, bisect, json, re, sys
from pathlib import Path
R = Path(__file__).resolve().parents[1]
# what guides/lint.json (from the domain pack) may replace, key by key
DEFAULT = {
    "leak": [r"\bdev[-_ ]?\d+", r"\bablat\w+", r"\bbenchmark(ed|ing)? (scenario|case|suite|score)\w*", r"\bevaluator\b", r"\bscor(e|es|ed|ing)\b",
             r"\bfailure[- ]penal\w+", r"\bgroup[- ](weighted|mean|averaged)\b", r"\bdevelopment (scenario|case|set|instance)s?\b", r"\bheld[- ]out\b", r"\bleaderboard\b",
             r"\b(time|compute|cpu) budget\b", r"\btime ?out\b", r"\bfall[- ]?back\b", r"\bpipeline\b", r"\bbaseline\b", r"\bharness\b", r"\bhyper-?parameter\w*",
             r"\brandom seeds?\b", r"\bpenali[sz]ed (score|cost)\b", r"\bwarm[- ]?start cache\b", r"\bvariants? (A|B|C|R\d)\b",
             r"\bswitch(ed|ing)? (on|off) (the )?(module|component|feature)\w*"],
    "symbol_sections": ["problem", "method", "theory", "model", "formulation"],
    "traced_sections": ["abstract", "results", "conclusion", "conclusions"],
    "units": r"km|m|s|kg|N|deg|days?|h|min|rad|percent|\\%|nodes?|iterations?",
    "caption_words": 22,
}
NUM = re.compile(r"(?<![\w.\\{])[-−]?\d[\d,]*(?:\.\d+)?(?:\s*(?:\\times|\\cdot)\s*10\^\{?-?\d+\}?)?")


def config():
    c = dict(DEFAULT)
    try:
        c.update({k: v for k, v in json.loads((R / "guides/lint.json").read_text(encoding="utf-8")).items() if k in DEFAULT})
    except (OSError, ValueError):
        pass
    return c


def plain(t):
    t = re.sub(r"(?m)(?<!\\)%.*$", "", t)
    t = re.sub(r"\\(label|ref|eqref|cite\w*|includegraphics|input|begin|end|vspace|hspace|setlength|cmidrule|multicolumn|multirow)\*?(\[[^\]]*\])?(\([^)]*\))?\{[^}]*\}(\{[^}]*\})?", " ", t)
    return t


def values():
    v = []
    for f in [*(R / "results").glob("*.json"), *(R / "results").glob("*.md"), *(R / "results").glob("*.csv"), *(R / "theory").glob("constants.md")]:
        if f.stat().st_size < 4e6:
            v += [float(x) for x in re.findall(r"-?\d+\.?\d*(?:[eE][-+]?\d+)?", f.read_text(encoding="utf-8", errors="replace"))]
    v = sorted({abs(x) for x in v})
    def has(x, tol):
        for s in (1, 100, .01, 1000, .001):                       # percent, unit prefixes
            i = bisect.bisect_left(v, (x - tol) * s)
            if i < len(v) and v[i] <= (x + tol) * s * (1 + 1e-9):
                return True
        return False
    return has


def scan():
    C, out, has = config(), [], values()
    never = [l.strip() for l in (R / "plan/never.txt").read_text(encoding="utf-8").splitlines() if l.strip() and l[0] != "#"] if (R / "plan/never.txt").exists() else []
    try:
        bl = json.loads((R / "guides/blacklist.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        bl = []
    unit = re.compile(r"(?<![\w^_{.])\d+(?:\.\d+)?\s*(?:\\,|~|\s)?\s*(?:\\(?:mathrm|text|si|unit)\{[^}]*\}|(?:" + C["units"] + r")\b)")
    files = [*(R / "paper/sections").glob("*.tex"), *(R / "paper/tables").glob("*.tex"), *(R / "paper/figs").glob("captions.md")]
    notes = [*(R / "theory").glob("*.md"), *(R / "results").glob("*.md")]      # the writer reads these: nothing of the material's vocabulary may sit there
    for f in files + notes:
        raw = f.read_text(encoding="utf-8", errors="replace"); t = plain(raw)
        def hits(p, flags=re.I):
            for m in re.finditer(p, t, flags):
                yield t[:m.start()].count("\n") + 1, t[max(0, m.start() - 35):m.end() + 35].replace("\n", " ")
        where = f.name if f in files else f"{f.parent.name}/{f.name}"
        for p in never + (C["leak"] if f in files else [r"_material\b"]):
            try:
                out += [("leak", where, n, c) for n, c in hits(p)]
            except re.error as e:
                out.append(("leak", "never.txt", 0, f"bad expression {p}: {e}"))
        if f not in files:
            continue
        for b in bl:
            try:
                out += [("phrase", f.name, n, f"{c}  [{b['corpus_freq']['papers']} papers; {b['hint']}]") for n, c in list(hits(b["pattern"]))[:3]]
            except (re.error, KeyError, TypeError):
                pass
        if f.stem in C["symbol_sections"]:
            out += [("number", f.name, t[:m.start()].count("\n") + 1, t[max(0, m.start() - 35):m.end() + 35].replace("\n", " ")) for m in unit.finditer(t)]
        if f.stem in C["traced_sections"] or f.parent.name == "tables":
            for m in NUM.finditer(t):
                s = m.group().replace(",", "").replace("−", "-")
                if re.search(r"times|cdot", s) or len(re.sub(r"[^\d]", "", s).strip("0")) < 3:
                    continue
                d = len(s.split(".")[1]) if "." in s else 0
                if not has(abs(float(s)), .5000001 * 10 ** -d):
                    out.append(("untraced", f.name, t[:m.start()].count("\n") + 1, t[max(0, m.start() - 35):m.end() + 25].replace("\n", " ")))
        for m in re.finditer(r"\\caption(?:\[[^\]]*\])?\{", raw):
            i, n = m.end(), 1
            while i < len(raw) and n:
                n += {"{": 1, "}": -1}.get(raw[i], 0); i += 1
            w = len(re.sub(r"\$[^$]*\$", "x", raw[m.end():i - 1]).split())
            if w > C["caption_words"]:
                out.append(("caption", f.name, raw[:m.start()].count("\n") + 1, f"{w} words"))
    return out


def report(out):
    lines = []
    for k in ("leak", "number", "untraced", "caption", "phrase"):
        x = [o for o in out if o[0] == k]
        lines.append(f"{k}: {len(x)}")
        lines += [f"  {o[1]}:{o[2]}  {o[3].strip()}" for o in x[:40]]
    return "\n".join(lines)


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--json"); a = ap.parse_args()
    out = scan()
    print(report(out))
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
