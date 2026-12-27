"""Capability "lit" offline: recorded OpenAlex pages (paging, year split, resume), relevance rule, audit,
PDF title check and the download fallbacks. The recorded pages are synthetic records in the shape of
OpenAlex answers (written by this file); no network is used."""
from __future__ import annotations

import datetime
import importlib.util
import json
import re
import urllib.parse
from pathlib import Path

import pytest

from arkit.artifacts import library as art_library
from arkit.caps.lit import cap, mock
from arkit.caps.lit.tools import openalex, pdfs, relevance
from arkit.caps.lit.tools.net import Net, NetError, key_of

_spec = importlib.util.spec_from_file_location("_stubrun", Path(__file__).with_name("test_cap_lit_stubrun.py"))
stub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stub)


def work(n: int, year: int, title: str, topic: str = "T1", cites: int = 0, oa: bool = False) -> dict:
    words = f"Abstract of {title}".split()
    return {"id": f"https://openalex.org/W{n}", "doi": f"https://doi.org/10.1234/X.{n}", "title": title,
            "publication_year": year, "cited_by_count": cites, "fwci": 1.5,
            "primary_topic": {"id": f"https://openalex.org/{topic}", "display_name": f"Topic {topic}"},
            "open_access": {"is_oa": oa, "oa_url": f"https://pub.example/landing/{n}" if oa else None},
            "best_oa_location": {"pdf_url": f"https://pub.example/pdf/{n}.pdf"} if oa else None,
            "authorships": [{"author": {"display_name": f"A{i}"}} for i in range(5)],
            "abstract_inverted_index": {w: [i] for i, w in enumerate(words)}}


def record_pages(rec: Path, journal: dict, y0: int, y1: int, works: list[dict], per_page: int, count=None) -> None:
    flt = f"publication_year:{y0}-{y1},type:article,{openalex.source_filter(journal)}"
    pages = [works[i:i + per_page] for i in range(0, len(works), per_page)] or [[]]
    if len(pages[-1]) == per_page:
        pages.append([])
    for k, pg in enumerate(pages, 1):
        body = json.dumps({"meta": {"count": len(works) if count is None else count}, "results": pg}).encode()
        Net.put(rec, openalex.works_url(flt, k), body)


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """Two journals, 2021-2024 in two chunks; page size 3 so that paging happens with a handful of records."""
    monkeypatch.setattr(openalex, "PER_PAGE", 3)
    d = tmp_path / "domain"
    d.mkdir()
    (d / "domain.md").write_text("# Toy orbital mechanics\n\nKeywords: spacecraft, orbit transfer, 卫星\n", encoding="utf-8")
    journals = [{"id": "JA", "name": "Journal A", "family": "x", "openalex_source": "https://openalex.org/S1"},
                {"id": "GB", "name": "General B", "family": "x", "issn": "1234-5678", "kind": "general"}]
    (d / "journals.json").write_text(json.dumps(journals), encoding="utf-8")
    (d / "lit.json").write_text(json.dumps({"core_topics": ["https://openalex.org/T1"], "broad_topics": ["T2"]}),
                                encoding="utf-8")
    rec = tmp_path / "rec"
    ja1 = [work(100 + i, 2021 + i % 2, f"Spacecraft study {i}", "T1" if i % 2 else "T2", cites=i, oa=i == 6)
           for i in range(7)]                                     # 7 records -> pages of 3, 3, 1
    ja2 = [work(200 + i, 2023, f"Fluid note {i}", "T9", cites=50 + i) for i in range(3)]   # exactly one full page
    gb1 = [work(300, 2022, "Optimal orbit transfers of spacecraft", "T9", cites=9, oa=True),
           work(301, 2022, "Consensus of networks", "T9", cites=99),
           work(302, 2021, "Antispacecraft is one word", "T2", cites=1)]
    record_pages(rec, journals[0], 2021, 2022, ja1, 3)
    record_pages(rec, journals[0], 2023, 2024, ja2, 3)
    record_pages(rec, journals[1], 2021, 2022, gb1, 3)
    record_pages(rec, journals[1], 2023, 2024, [], 3)
    return tmp_path


def make_run(root, **params):
    base = {"offline": "rec", "year_from": 2021, "year_to": 2024, "year_span": 2}
    return stub.StubRun(root, "lit", params=base | params, inputs={"domain": root / "domain"})


def read_lib(root):
    return [json.loads(x) for x in (root / "library" / "papers.jsonl").read_text(encoding="utf-8").splitlines()]


def test_card_is_valid_and_honest():
    card = json.loads((Path(cap.__file__).parent / "card.json").read_text(encoding="utf-8"))
    assert card["id"] == "lit" and card["outputs"][0]["kind"] == "library" and card["resumable"] is True
    assert card["cost"]["tokens"] is None and "没有" in card["cost"]["basis_zh"]
    assert {p["name"] for p in card["params"]} >= {"offline", "pdf", "audit_sample", "refresh_years"}


def test_url_keeps_source_form_and_hides_identity():
    u = openalex.works_url("publication_year:2021-2022,type:article,primary_location.source.id:S1", 2,
                           {"mailto": "someone@example.org", "api_key": "k"})
    assert "filter=publication_year:2021-2022,type:article,primary_location.source.id:S1" in u
    assert "per_page=200" in u and "page=2" in u and "cursor" not in u
    assert "someone" not in key_of(u) and "api_key" not in key_of(u)


def test_offline_build_paging_and_relevance(proj):
    run = make_run(proj)
    assert cap.check(run.project, run.inputs, run.params) == []
    out = cap.run(run)
    assert out["articles"] == 13 and out["source"] == "recorded"
    recs = read_lib(proj)
    by = {r["id"]: r for r in recs}
    # journal of kind "domain": core topic T1 or broad topic T2; T9 is out
    assert all(f"W{100 + i}" in by for i in range(7)) and not any(f"W{200 + i}" in by for i in range(3))
    assert by["W101"]["rule"] == "core_topic" and by["W100"]["rule"] == "broad_topic"
    # general journal: a title keyword is needed, a broad topic alone or a longer word is not enough
    assert by["W300"]["rule"] == "keyword" and "W301" not in by and "W302" not in by
    assert out["in_domain"] == 8 == len(recs)
    r = by["W106"]
    assert r["doi"] == "10.1234/x.106" and r["cites"] == 6 and r["journal"] == "JA" and r["year"] == 2021
    assert r["abstract"] == "Abstract of Spacecraft study 6" and r["authors"] == "A0, A1, A2 et al."
    assert r["oa_url"].endswith("/landing/106") and r["oa_pdf"].endswith("/106.pdf")
    assert [x["cites"] for x in recs] == sorted((x["cites"] for x in recs), reverse=True)
    assert art_library.check(proj / "library") == [] and out["incomplete"] == []
    # 3 + 2 pages for JA (the full page is followed by an empty one), 2 + 1 for GB
    assert out["calls"] == {"api.openalex.org": 8}
    topics = json.loads((proj / "library" / "topics.json").read_text(encoding="utf-8"))
    assert {t["topic_id"] for t in topics} == {"T1", "T2", "T9"} and sum(t["count"] for t in topics) == 8
    yearly = (proj / "library" / "yearly.csv").read_text(encoding="utf-8").splitlines()
    assert yearly[0] == "journal,year,articles,in_domain" and "JA,2023,3,0" in yearly


def test_resume_after_interruption_fetches_only_missing_pages(proj, monkeypatch):
    real_get, seen = Net.get, []

    def flaky(self, url, **kw):
        if len(seen) == 4:
            raise NetError("simulated network loss")
        seen.append(url)
        return real_get(self, url, **kw)

    monkeypatch.setattr(Net, "get", flaky)
    with pytest.raises(NetError):
        cap.run(make_run(proj))
    assert not (proj / "library" / "papers.jsonl").exists()
    monkeypatch.setattr(Net, "get", real_get)
    run = make_run(proj)                      # a new process: only state.json and the files survive
    out = cap.run(run)
    assert out["calls"] == {"api.openalex.org": 4}          # 8 pages in all, 4 were already on disk
    assert out["articles"] == 13 and len(read_lib(proj)) == 8
    again = cap.run(make_run(proj))
    assert again["calls"] == {} and again["articles"] == 13  # a third run needs no request at all


def test_keep_all_and_keyword_param(proj):
    out = cap.run(make_run(proj, keep_all=True, keywords=["consensus"]))
    by = {r["id"]: r for r in read_lib(proj)}
    assert len(by) == 13 and by["W301"]["in_domain"] and not by["W300"]["in_domain"]
    assert out["written"] == 13


def test_query_over_ceiling_is_split_by_year(tmp_path, monkeypatch):
    monkeypatch.setattr(openalex, "PER_PAGE", 3)
    j = {"id": "J", "openalex_source": "S7"}
    rec = tmp_path / "rec"
    record_pages(rec, j, 2020, 2021, [work(1, 2020, "a")], 3, count=openalex.CEILING + 1)
    record_pages(rec, j, 2020, 2020, [work(1, 2020, "a"), work(2, 2020, "b")], 3)
    record_pages(rec, j, 2021, 2021, [work(3, 2021, "c")], 3)
    net = Net(replay=rec)
    got = openalex.fetch_years(net, tmp_path / "cache", j, 2020, 2021)
    assert [r["id"] for r in got] == ["W1", "W2", "W3"] and net.calls["api.openalex.org"] == 3
    net2 = Net(replay=rec)
    assert len(openalex.fetch_years(net2, tmp_path / "cache", j, 2020, 2021)) == 3 and net2.calls == {}
    assert openalex.drop_cached_years(tmp_path / "cache", "J", [2021]) == 2   # the split marker and 2021's page


def test_keywords_from_domain_md_and_rule():
    assert relevance.keywords_from_md("# D\n\n**关键词**：轨道、 卫星；制导\n") == ["轨道", "卫星", "制导"]
    assert relevance.keywords_from_md("# D\n\n## Keywords\n- alpha beta\n- gamma, delta\n\n## Next\n- no\n") == \
        ["alpha beta", "gamma", "delta"]
    tag = relevance.tagger(dict(relevance.DEFAULT, keywords=["satellite", "卫星"], exclude_keywords=["missile"]))
    assert tag({"title": "Two Satellites in formation"}, "general") == (True, "keyword")
    assert tag({"title": "低轨卫星编队"}, "domain") == (True, "keyword")
    assert tag({"title": "Satellite versus missile"}, "general") == (False, "excluded")
    assert tag({"title": "Plain control"}, "domain") == (False, "none")
    assert relevance.tagger(dict(relevance.DEFAULT))({"title": "x"}, "domain") == (True, "journal")
    assert relevance.tagger(dict(relevance.DEFAULT))({"title": "x"}, "general") == (False, "none")


def test_audit_with_mock_agent_reports_error_rate(proj):
    run = make_run(proj, audit_sample=8)
    out = cap.run(run)
    a = json.loads((proj / "library" / "audit.json").read_text(encoding="utf-8"))
    assert run.calls == ["audit"] and a["labelled"] == 8 and a["tagged_in"] + a["tagged_out"] == 8
    sample = json.loads((run.dir / "audit" / "sample.json").read_text(encoding="utf-8"))
    assert all("in_domain" not in s and "rule" not in s for s in sample)      # the agent judges blind
    assert (run.dir / "audit" / "AGENTS.md").is_file() and (run.dir / "audit" / "roles" / "tagger.md").is_file()
    wrong = a["judged_out_of_those"] + a["judged_in_of_those"]
    assert len(a["disagreements"]) == wrong and 0 <= a["error_rate_est"] <= 1 and out["audit"]["sample"] == 8
    again = make_run(proj, audit_sample=8)
    cap.run(again)
    assert again.calls == []                                                   # memoized on resume


def test_mock_mode_runs_with_no_recording(tmp_path):
    d = tmp_path / "domain"
    d.mkdir()
    (d / "domain.md").write_text("# Toy\n", encoding="utf-8")
    (d / "journals.json").write_text(json.dumps([{"id": "J1", "name": "J", "family": "x", "issn": "0000-0001"}]),
                                     encoding="utf-8")
    run = stub.StubRun(tmp_path, "lit", params={"year_from": 2022, "year_to": 2024}, inputs={"domain": d})
    out = cap.run(run)                         # no "offline" param: the mock profile switches it on
    assert out["source"] == "synthetic (mock)" and out["articles"] == 9 and out["in_domain"] == 9
    assert art_library.check(tmp_path / "library") == []
    assert not (tmp_path / "library" / "cache").exists()      # synthetic pages never enter the library cache


def test_check_reports_problems(tmp_path):
    d = tmp_path / "domain"
    d.mkdir()
    (d / "journals.json").write_text(json.dumps([{"id": "J1", "name": "no source"}]), encoding="utf-8")
    run = stub.StubRun(tmp_path, "lit", params={"offline": "nowhere", "pdf": "all", "year_from": 2025, "year_to": 2020})
    msgs = cap.check(run.project, {}, run.params)
    assert len(msgs) == 4 and any("J1" in m for m in msgs) and any("index.json" in m for m in msgs)


def test_library_checker(tmp_path):
    lib = tmp_path / "library"
    lib.mkdir()
    assert art_library.check(lib)
    good = {"id": "W1", "title": "t", "year": 2020, "journal": "J", "doi": "", "cites": 0}
    rows = [good, dict(good, id="W1"), {"id": "W3", "title": "t"}, dict(good, id="W4", year="2020"),
            dict(good, id="W5", pdf="pdf/none.pdf")]
    (lib / "papers.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n{bad\n", encoding="utf-8")
    msgs = art_library.check(lib)
    assert len(msgs) == 5 and "重复" in msgs[0] and "缺字段" in msgs[1] and "JSON" in msgs[4]
    (lib / "papers.jsonl").write_text(json.dumps(good) + "\n", encoding="utf-8")
    assert art_library.check(lib) == []


# ---------------------------------------------------------------------------------------------- PDFs
TITLE = "Optimal orbit transfers of spacecraft"
TEXT_OK = lambda _b: {"pages": 9, "head": "Optimal Orbit\nTransfers of Spacecraft\nJ. Doe", "last_chars": 300}


def test_verify_pdf_title_words_doi_and_rejections():
    pdf = b"%PDF-1.4 fake"
    assert pdfs.verify_pdf(pdf, TITLE, "", TEXT_OK)["ok"] is True
    v = pdfs.verify_pdf(pdf, "Annual report of the institute library", "10.1/abc", TEXT_OK)
    assert v["ok"] is False and v["title_hit"] < 0.8 and "title" in v["why"]
    by_doi = lambda _b: {"pages": 2, "head": "Something else\ndoi: 10.1/\nABC", "last_chars": 5}
    assert pdfs.verify_pdf(pdf, "Unrelated words here", "10.1/abc", by_doi)["doi_on_page"] is True
    assert pdfs.verify_pdf(pdf, TITLE, "", lambda _b: dict(TEXT_OK(_b), last_chars=0))["ok"] is False
    assert pdfs.verify_pdf(pdf, TITLE, "", lambda _b: {"pages": 3, "head": "", "last_chars": 0})["why"] == "no text layer"
    assert pdfs.verify_pdf(b"<html>", TITLE)["why"] == "not a PDF"


def test_verify_real_pdf_with_pymupdf():
    pytest.importorskip("pymupdf")
    data = mock.tiny_pdf([TITLE, "J. Doe", "doi 10.1234/x.300"])
    v = pdfs.verify_pdf(data, TITLE, "10.9999/other")
    assert v["ok"] and v["title_hit"] == 1.0 and v["pages"] == 1 and not v["doi_on_page"]
    assert pdfs.verify_pdf(data, "Completely different heading words", "10.1234/x.300")["doi_on_page"]
    assert not pdfs.verify_pdf(data, "Completely different heading words", "10.9999/other")["ok"]


def text_of(data: bytes) -> dict:
    """Stand-in for PyMuPDF in the download tests: the fake PDFs carry their text after the header."""
    t = data.decode("latin-1").split("\n", 1)[1]
    return {"pages": 1, "head": t, "last_chars": len(t)}


def fake_pdf(text: str) -> bytes:
    return b"%PDF-1.4\n" + text.encode()


ARXIV = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Optimal orbit transfers
 of spacecraft</title><link title="pdf" href="http://arxiv.org/pdf/2401.00001v1"/></entry>
<entry><title>Something about orbit transfers</title><link title="pdf" href="http://arxiv.org/pdf/1"/></entry></feed>"""


def rec_of(**kw):
    return {"id": "W300", "doi": "10.1234/x.300", "cites": 9, "year": 2022, "journal": "General B", "title": TITLE,
            "oa_pdf": "https://pub.example/pdf/300.pdf", "oa_url": "https://pub.example/landing/300"} | kw


def net_of(table: dict):
    def fake(url):
        for k, v in table.items():
            if url.startswith(k):
                if isinstance(v, Exception):
                    raise v
                return url, v
        raise NetError("HTTP 404 for " + url)
    return Net(fake=fake)


def test_download_wrong_file_then_landing_page_link(tmp_path):
    net = net_of({"https://pub.example/pdf/300.pdf": fake_pdf("Annual report of the institute"),     # wrong file
                  "https://pub.example/landing/300": b'<html><meta name="citation_pdf_url" content="/real/300.pdf">',
                  "https://pub.example/real/300.pdf": fake_pdf(TITLE)})
    row = pdfs.fetch_pdf(net, rec_of(), tmp_path, text_fn=text_of)
    assert row["status"] == "ok" and row["source"].endswith("/real/300.pdf") and row["title_hit"] == 1.0
    assert (tmp_path / row["file"]).read_bytes() == fake_pdf(TITLE) and row["file"].endswith("_W300.pdf")


def test_download_falls_back_to_arxiv_then_semantic_scholar(tmp_path):
    arx = {"https://export.arxiv.org/api/query": ARXIV.encode(),
           "https://arxiv.org/pdf/2401.00001v1": fake_pdf(TITLE + " preprint")}
    row = pdfs.fetch_pdf(net_of(arx), rec_of(), tmp_path, text_fn=text_of)
    assert row["status"] == "ok(arXiv preprint)" and row["source"].startswith("https://arxiv.org/pdf/2401")
    s2 = {"https://api.semanticscholar.org/graph/v1/paper/DOI:10.1234/x.300":
          json.dumps({"openAccessPdf": {"url": "https://repo.example/300.pdf"}, "externalIds": {}}).encode(),
          "https://repo.example/300.pdf": fake_pdf("see doi 10.1234/x.300")}
    row = pdfs.fetch_pdf(net_of(s2), rec_of(id="W301"), tmp_path, text_fn=text_of)
    assert row["status"] == "ok(alt)" and row["sha256"]
    # arXiv offers a similar but different title (below 0.9): not accepted
    row = pdfs.fetch_pdf(net_of({"https://export.arxiv.org/api/query": ARXIV.encode(),
                                 "https://arxiv.org/pdf/1": fake_pdf("x")}),
                         rec_of(id="W9", title="Something about orbit transfer costs and more words"), tmp_path,
                         text_fn=text_of)
    assert row["status"] == "failed" and row["file"] == "" and row["note"]


def test_download_all_resume_todo_list_and_inbox_claim(tmp_path, monkeypatch):
    out = tmp_path / "pdf"
    recs = [rec_of(id=f"W{i}", doi=f"10.1234/x.{i}", title=f"{TITLE} part {w}", cites=i,
                   oa_pdf=f"https://pub.example/pdf/{i}.pdf", oa_url="")
            for i, w in ((1, "alpha"), (2, "bravo"), (3, "charlie"))]
    table = {"https://pub.example/pdf/1.pdf": fake_pdf(recs[0]["title"]),
             "https://pub.example/pdf/2.pdf": NetError("HTTP 403")}
    real = pdfs.fetch_pdf

    def crash_on_third(net, rec, *a, **kw):
        if rec["id"] == "W3":
            raise KeyboardInterrupt
        return real(net, rec, *a, **kw)

    monkeypatch.setattr(pdfs, "fetch_pdf", crash_on_third)
    with pytest.raises(KeyboardInterrupt):
        pdfs.download_all(net_of(table), recs, out, workers=1, text_fn=text_of)
    assert set(pdfs.load_manifest(out)) == {"W1", "W2"}                # written before the stop
    monkeypatch.setattr(pdfs, "fetch_pdf", real)
    net = net_of(table)
    rows = pdfs.download_all(net, recs, out, workers=2, text_fn=text_of)
    assert rows["W1"]["status"] == "ok" and rows["W2"]["status"] == "failed" and rows["W3"]["status"] == "failed"
    assert net.calls["pub.example"] == 1          # only W3 was asked: W1 is on disk, the failed W2 is not retried
    todo = (out / "todo_manual.csv").read_text(encoding="utf-8-sig").splitlines()
    assert todo[0].startswith("cites,year,journal,title,doi_url") and len(todo) == 3 and "x.2" in todo[2]
    # a person saves the paper by hand; the next run claims it by its content, whatever the file is called
    (out / "inbox").mkdir()
    (out / "inbox" / "download (3).pdf").write_bytes(fake_pdf(recs[1]["title"]))
    (out / "inbox" / "other.pdf").write_bytes(fake_pdf("an unrelated report"))
    rows = pdfs.download_all(net_of({}), recs, out, text_fn=text_of)
    assert rows["W2"]["status"] == "ok(manual)" and (out / rows["W2"]["file"]).is_file()
    assert (out / "inbox" / "other.pdf").is_file() and not (out / "inbox" / "download (3).pdf").exists()
    assert len((out / "todo_manual.csv").read_text(encoding="utf-8-sig").splitlines()) == 2


def test_lit_run_with_pdfs_end_to_end(proj, monkeypatch):
    pytest.importorskip("pymupdf")
    rec = proj / "rec"
    Net.put(rec, "https://pub.example/pdf/300.pdf", mock.tiny_pdf(["Optimal orbit transfers", "of spacecraft"]))
    Net.put(rec, "https://pub.example/pdf/106.pdf", mock.tiny_pdf(["Proceedings cover page"]))   # the wrong file
    out = cap.run(make_run(proj, pdf="oa"))
    assert out["pdf"]["wanted"] == 2 and out["pdf"]["ok"] == 1
    by = {r["id"]: r for r in read_lib(proj)}
    assert by["W300"]["pdf_status"] == "ok" and (proj / "library" / by["W300"]["pdf"]).is_file()
    assert by["W106"]["pdf_status"] == "failed" and "pdf" not in by["W106"]
    assert art_library.check(proj / "library") == []
    assert "x.106" in (proj / "library" / "pdf" / "todo_manual.csv").read_text(encoding="utf-8-sig")


def dated_net(works: list[tuple[str, dict]]):
    """A fake OpenAlex over (publication date, work) pairs that honours the year and the date filters."""
    def fake(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        flt = q["filter"]
        m = re.search(r"publication_year:(\d+)-(\d+)", flt)
        if m:
            lo, hi = m.group(1) + "-01-01", m.group(2) + "-12-31"
        else:
            lo = re.search(r"from_publication_date:([\d-]+)", flt).group(1)
            hi = re.search(r"to_publication_date:([\d-]+)", flt).group(1)
        hit = [w for d, w in works if lo <= d <= hi]
        per, page = openalex.PER_PAGE, int(q["page"])       # the tests shrink the page size in the module only
        return url, json.dumps({"meta": {"count": len(hit)}, "results": hit[(page - 1) * per:page * per]}).encode()
    return Net(fake=fake)


def test_single_year_over_ceiling_is_split_by_date(tmp_path, monkeypatch):
    monkeypatch.setattr(openalex, "PER_PAGE", 4)
    monkeypatch.setattr(openalex, "CEILING", 8)
    days = [datetime.date(2020, 1, 1) + datetime.timedelta(days=13 * k) for k in range(28)]     # spread over 2020
    works = [(str(d), work(k, 2020, f"paper {k}")) for k, d in enumerate(days)]
    works += [("2021-03-01", work(900, 2021, "next year"))]
    j, cut, logs = {"id": "JX", "openalex_source": "S7"}, [], []
    got = openalex.fetch_years(dated_net(works), tmp_path / "c", j, 2020, 2021, log=logs.append, cut=cut)
    assert sorted(r["id"] for r in got) == sorted(f"W{k}" for k in list(range(28)) + [900])     # nothing lost, nothing twice
    assert cut == [] and logs == []
    net2 = dated_net(works)                                       # a resume reads the cache only
    assert len(openalex.fetch_years(net2, tmp_path / "c", j, 2020, 2021, cut=cut)) == 29 and net2.calls == {} and cut == []
    # the date-split files of 2020 are dropped with the year
    n = openalex.drop_cached_years(tmp_path / "c", "JX", [2020])
    assert n > 4 and [p.name for p in (tmp_path / "c" / "JX").iterdir()] == ["2021-2021.p1.json"]


def test_one_day_over_ceiling_is_reported_also_on_resume(proj, monkeypatch):
    monkeypatch.setattr(openalex, "CEILING", 6)                   # PER_PAGE is 3 in this fixture
    works = [("2022-05-17", work(k, 2022, f"Spacecraft bulk {k}")) for k in range(10)]          # one day, cannot be split
    works += [("2022-09-01", work(50, 2022, "Spacecraft later"))]
    monkeypatch.setattr(cap, "Net", lambda **kw: dated_net(works))
    want = [{"journal": j, "from": "2022-05-17", "to": "2022-05-17", "count": 10, "fetched": 6} for j in ("JA", "GB")]
    for _ in range(2):                                            # second pass: every page comes from the cache
        run = make_run(proj, year_from=2022, year_to=2022, year_span=1)
        out = cap.run(run)
        summary = json.loads((proj / "library" / "summary.json").read_text(encoding="utf-8"))
        assert out["incomplete"] == want == summary["incomplete"]
        assert any("取数不全" in s for s in summary["notes_zh"]) and out["articles"] == 7
    assert out["calls"] == {}
