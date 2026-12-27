"""Offline stand-ins for the capability "lit".

`respond` plays the tagger agent. `fake_get` plays the network: it answers OpenAlex page queries with
synthetic records (clearly named as such) for whatever journal and years are asked, so the capability
runs end to end with any domain pack and no network. Nothing here is real bibliographic data.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

PER_YEAR = 3


def respond(call: dict) -> str | None:
    wd = Path(call["workdir"])
    sample = json.loads((wd / "sample.json").read_text(encoding="utf-8"))
    # deterministic and not always "yes", so that the error-rate arithmetic is exercised
    labels = [{"id": s["id"], "in_domain": int(re.sub(r"\D", "", s["id"]) or 0) % 4 != 0, "why": "mock"}
              for s in sample]
    reply = {"labels": labels}
    if call.get("reply_path"):
        Path(call["reply_path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(call["reply_path"]).write_text(json.dumps(reply), encoding="utf-8")
    return json.dumps(reply)


def tiny_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with the given ASCII lines (enough for the title check)."""
    esc = lambda s: s.encode("latin-1", "replace").decode("latin-1").replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    body = "BT /F1 11 Tf 40 760 Td 14 TL " + " ".join(f"({esc(x)}) Tj T*" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def synthetic_work(source: str, year: int, k: int) -> dict:
    n = abs(hash_int(source)) % 900 + 100
    wid = f"W{n}{year}{k:02d}"
    title = f"Synthetic offline record {k} of source {source} in {year}"
    words = (title + " generated for an offline run and not a real publication").split()
    return {"id": f"https://openalex.org/{wid}", "doi": f"https://doi.org/10.0000/mock.{wid.lower()}",
            "title": title, "publication_year": year, "cited_by_count": 10 * k + (year % 7), "fwci": 1.0,
            "primary_topic": {"id": f"https://openalex.org/T9000{k % 2 + 1}",
                              "display_name": f"Synthetic topic {'AB'[k % 2]}"},
            "open_access": {"is_oa": k == 1, "oa_url": f"https://mock.invalid/{wid}" if k == 1 else None},
            "best_oa_location": {"pdf_url": f"https://mock.invalid/{wid}.pdf"} if k == 1 else None,
            "authorships": [{"author": {"display_name": "Mock Author"}}],
            "abstract_inverted_index": {w: [i] for i, w in enumerate(dict.fromkeys(words))}}


def hash_int(s: str) -> int:
    v = 0
    for ch in s:  # str hash() differs between processes; a resume must see the same ids
        v = (v * 131 + ord(ch)) % 1000003
    return v


def fake_get(url: str) -> tuple[str, bytes]:
    u = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    if u.netloc == "api.openalex.org" and u.path == "/works":
        flt = q.get("filter", "")
        m = re.search(r"publication_year:(\d+)-(\d+)", flt)
        s = re.search(r"source\.(?:id|issn):([^,]+)", flt)
        y0, y1 = (int(m.group(1)), int(m.group(2))) if m else (2020, 2020)
        works = [synthetic_work(s.group(1) if s else "S0", y, k) for y in range(y0, y1 + 1)
                 for k in range(1, PER_YEAR + 1)]
        per, page = int(q.get("per_page", 200)), int(q.get("page", 1))
        return url, json.dumps({"meta": {"count": len(works)}, "results": works[(page - 1) * per:page * per]}).encode()
    if u.netloc == "mock.invalid" and u.path.endswith(".pdf"):
        wid = u.path.strip("/")[:-4]
        m = re.fullmatch(r"W(\d{3})(\d{4})(\d{2})", wid)
        title = f"Synthetic offline record {int(m.group(3))} of source" if m else wid
        return url, tiny_pdf([title, f"in {m.group(2) if m else ''}", f"doi 10.0000/mock.{wid.lower()}"])
    from .tools.net import NetError
    raise NetError(f"offline (mock): {u.netloc} is not simulated")
