"""Add a reference that refs/ does not have yet.

  cite.py search "<title words, author>"            candidates from Crossref with their DOI
  cite.py add <doi> --supports "<what it shows>"    verified entry into refs/refs.bib, paper/refs.bib and refs/whitelist.json; prints the key
Say in --supports only what you have read (abstract printed by `add`, or the paper itself in the corpus).
"""
import argparse, html, json, re, sys, unicodedata, urllib.parse, urllib.request
from pathlib import Path
R = Path(__file__).resolve().parents[1]


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "reference-check/1.0"}), timeout=40) as r:
        return json.loads(r.read())["message"]


def first(x):
    return html.unescape(re.sub(r"<[^>]+>", "", (x or [""])[0])).strip()


def year(m):
    return (m.get("published-print") or m.get("published") or m.get("issued") or {}).get("date-parts", [[None]])[0][0]



def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = ap.add_subparsers(dest="c", required=True)
    p = s.add_parser("search"); p.add_argument("q")
    p = s.add_parser("add"); p.add_argument("doi"); p.add_argument("--supports", required=True)
    a = ap.parse_args()
    if a.c == "search":
        for m in get("https://api.crossref.org/works?rows=6&query.bibliographic=" + urllib.parse.quote(a.q))["items"]:
            print(m["DOI"], "|", year(m), "|", (m.get("author") or [{}])[0].get("family", ""), "|", first(m.get("title")), "|", first(m.get("container-title")))
        return 0
    m = get("https://api.crossref.org/works/" + urllib.parse.quote(a.doi))
    bib = R / "refs/refs.bib"; old = bib.read_text(encoding="utf-8") if bib.exists() else ""
    if m["DOI"].lower() in old.lower():
        sys.exit("already there: " + re.search(r"@\w+\{([^,]+),(?:(?!\n@)[\s\S])*?" + re.escape(m["DOI"]), old, re.I).group(1))
    au = m.get("author") or []
    fam = re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", (au or [{"family": "anon"}])[0].get("family", "anon")).lower())
    w = next((x for x in re.findall(r"[a-z]+", first(m["title"]).lower()) if len(x) > 3), "x")
    key = f"{fam}{year(m)}{w}"
    kind = {"journal-article": "article", "proceedings-article": "inproceedings", "book": "book", "monograph": "book"}.get(m["type"], "misc")
    f = {"author": " and ".join(f"{x.get('family', x.get('name', ''))}, {x.get('given', '')}".rstrip(", ") for x in au), "title": first(m["title"]),
         {"article": "journal", "inproceedings": "booktitle"}.get(kind, "howpublished"): first(m.get("container-title")), "year": year(m), "volume": m.get("volume"),
         "number": m.get("issue"), "pages": (m.get("page") or m.get("article-number") or "").replace("-", "--"), "publisher": m.get("publisher") if kind == "book" else None, "doi": m["DOI"]}
    entry = f"\n@{kind}{{{key},\n" + ",\n".join(f"  {k} = {{{str(v).replace('&', chr(92) + '&')}}}" for k, v in f.items() if v) + "\n}\n"
    for b in (bib, R / "paper/refs.bib"):
        b.write_text((b.read_text(encoding="utf-8") if b.exists() else "") + entry, encoding="utf-8")
    wl = R / "refs/whitelist.json"; d = json.loads(wl.read_text(encoding="utf-8")) if wl.exists() else []
    rec = {"key": key, "doi": m["DOI"], "title": f["title"], "supports": a.supports, "verified": "Crossref"}
    (d.append(rec) if isinstance(d, list) else d.setdefault("added", []).append(rec))
    wl.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(key, entry, re.sub(r"<[^>]+>", " ", m.get("abstract", "no abstract at Crossref"))[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
