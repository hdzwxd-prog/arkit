"""Capability "domain": exemplar PDFs -> corpus, measured features, journal profiles.

Three stages, each of which continues where it stopped:
  ingest    scripts read the PDFs, a cheap-tier agent confirms title and year, text and page images are written
  features  scripts only: vocabulary, 48 text features per paper, bands per journal, hard counts and ranges
  profile   a standard-tier agent writes one card per paper (map), then one profile per journal (reduce); the
            black list is re-counted against the real texts by script before it is installed

The agent works in `domain/corpus/` with its files under `_desk/`; only checked files are copied to
`domain/profiles/<JOURNAL>/`.  Layout and formats: docs/caps/domain.md.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from ... import caps, util
from ...engine import StepFailed
from .tools import count, features, ingest

HERE = Path(__file__).resolve().parent
MIN_PAPERS, GOOD_PAPERS = 5, "30–50"
LEXICON = ("tense_voice", "cohesion", "skel_intro", "skel_contrib", "skel_model_math", "skel_algorithm",
           "skel_results", "skel_citation", "collocations", "hedge_scale")
KINDS = ("ai_tone", "limitation", "hedge", "non_journal")
REPLY = {"type": "object", "required": ["status"],
         "properties": {"status": {"type": "string"}, "notes": {"type": "string"}}}
DEFAULTS = {"journals": [], "min_papers": MIN_PAPERS, "png": True, "dpi": 105, "profile": True, "reprofile": False,
            "cards_max": 0, "card_batch": 6, "confirm_batch": 25, "max_parallel": 4, "blacklist_max_share": 0.10,
            "offline": ""}


def _params(params: dict) -> dict:
    p = {**DEFAULTS, **{k: v for k, v in (params or {}).items() if v is not None}}
    for k in ("min_papers", "dpi", "cards_max", "card_batch", "confirm_batch", "max_parallel"):
        p[k] = int(p[k])
    p["card_batch"], p["confirm_batch"], p["max_parallel"] = max(1, p["card_batch"]), max(1, p["confirm_batch"]), max(1, p["max_parallel"])
    p["journals"] = [str(j) for j in (p["journals"] or [])]
    return p


def _h(*parts) -> str:
    return hashlib.sha1("\n".join(map(str, parts)).encode("utf-8")).hexdigest()[:8]


def _text(rel: str) -> str:
    return (HERE / rel).read_bytes().decode("utf-8-sig")


def _old_index(corpus: Path) -> list[dict]:
    rows = ingest.jread(corpus / "index.json", [])
    return [r for r in rows if isinstance(r, dict) and r.get("paper_id")] if isinstance(rows, list) else []


def _targets(domain: Path, p: dict) -> tuple[list[str], dict[str, int], list[str]]:
    """(target journal ids, {journal: papers on hand}, warnings).  Papers on hand = PDFs under exemplars/<J>/ plus
    papers already in the index whose PDF is no longer there."""
    known = {j["id"] for j in ingest.load_journals(domain)}
    warns, ex = [], domain / "exemplars"
    loose = [f.name for f in ex.glob("*.pdf")] if ex.is_dir() else []
    if loose:
        warns.append(f"exemplars/ 下有 {len(loose)} 个 PDF 没有放进期刊子目录，未处理（应放到 exemplars/<期刊id>/）")
    for d in sorted(ex.iterdir()) if ex.is_dir() else []:
        if d.is_dir() and d.name not in known and any(f.suffix.lower() == ".pdf" for f in d.iterdir()):
            warns.append(f"exemplars/{d.name}/ 不是 journals.json 里的期刊 id，未处理")
    pdfs = [x for x in ingest.list_pdfs(domain) if x["journal"] in known]
    have: dict[str, set] = {}
    for x in pdfs:
        have.setdefault(x["journal"], set()).add(x["file"])
    for r in _old_index(domain / "corpus"):
        if str(r.get("source") or "").startswith("synthetic:"):
            continue
        if r.get("journal") in known and (domain / "corpus" / str(r.get("txt"))).is_file():
            have.setdefault(r["journal"], set()).add(r.get("source") or r["paper_id"])
    n = {j: len(s) for j, s in have.items()}
    targets = [j for j in (p["journals"] or sorted(n)) if j in known]
    for j in p["journals"]:
        if j not in known:
            warns.append(f"参数 journals 里的 {j} 不在 journals.json 中")
    return targets, n, warns


SYNTHETIC = "synthetic:"      # `source` prefix of index rows that the offline mode made up
MARK = "SYNTHETIC"            # file in profiles/<J>/ of a profile that rests on such rows


def _offline(project, domain: Path, p: dict) -> bool:
    """True when the run is a dry run: asked for with offline="mock", or every role is played by the mock CLI and
    the user has supplied no PDF at all (the install self-test).  Then a small synthetic corpus stands in."""
    mode = str(p.get("offline") or "").strip().lower()
    if mode:
        return mode == "mock"
    if ingest.list_pdfs(domain):
        return False
    try:
        return all(project.role_profile("domain", r).get("cli") == "mock" for r in ("indexer", "profiler"))
    except Exception:  # noqa: BLE001  no usable configuration: not a dry run
        return False


def _purge_synthetic(domain: Path, log) -> None:
    """Real papers have arrived: what an earlier dry run made up must not be mixed with them."""
    corpus = domain / "corpus"
    rows = _old_index(corpus)
    fake = [r for r in rows if str(r.get("source") or "").startswith(SYNTHETIC)]
    if not fake:
        return
    for r in fake:
        (corpus / str(r.get("txt"))).unlink(missing_ok=True)
        shutil.rmtree(corpus / str(r.get("png")), ignore_errors=True)
    features.dump(corpus / "index.json", [r for r in rows if r not in fake])
    for j in {r["journal"] for r in fake}:
        if (domain / "profiles" / j / MARK).is_file():
            shutil.rmtree(domain / "profiles" / j, ignore_errors=True)
        shutil.rmtree(corpus / "_desk" / j, ignore_errors=True)
    log(f"ingest: 已清除上次离线试跑留下的 {len(fake)} 篇合成论文及其画像")


def check(project, inputs: dict, params: dict) -> list[str]:
    """Problems that would stop the run, in Chinese.  Cheap and re-entrant: reads directory listings only."""
    from ...artifacts import domain as kind
    p = _params(params)
    domain = Path((inputs or {}).get("domain") or getattr(project, "domain", "domain"))
    out = list(kind.check(domain, project))
    if out or _offline(project, domain, p):
        return out
    try:
        ingest.pymupdf()
    except RuntimeError as e:
        out.append(str(e))
    try:
        import numpy  # noqa: F401
    except ImportError:
        out.append(features.NEED_NUMPY)
    targets, n, _ = _targets(domain, p)
    if not targets or not any(n.get(j) for j in targets):
        out.append("domain/exemplars/ 下没有可用的范文 PDF：请把已发表论文的 PDF 放到 exemplars/<期刊id>/ "
                   f"（期刊 id 见 journals.json；每刊至少 {MIN_PAPERS} 篇，建议 {GOOD_PAPERS} 篇）")
        return out
    for j in targets:
        if n.get(j, 0) < p["min_papers"]:
            out.append(f"期刊 {j} 只有 {n.get(j, 0)} 篇范文，少于 {p['min_papers']} 篇（最低可用 {MIN_PAPERS} 篇，"
                       f"建议 {GOOD_PAPERS} 篇；篇数太少时画像和分位带不可靠）。请补充 PDF，或用参数 journals 去掉这本期刊")
    return out


# ---------------------------------------------------------------------------------------------- ingest

def _scan(domain: Path, targets: list[str], old: list[dict], log) -> dict:
    """Guess title and year of every PDF that is not in the index yet."""
    done = {r.get("source") for r in old if (domain / "corpus" / str(r.get("txt"))).is_file()}
    meta = ingest.supplied_meta(domain)
    items, unreadable = [], []
    for x in ingest.list_pdfs(domain, targets):
        if x["file"] in done:
            continue
        stem = Path(x["file"]).stem
        try:
            g = ingest.guess(domain / x["file"])
        except Exception as e:  # noqa: BLE001  a damaged PDF is reported, the others go on
            unreadable.append({"file": x["file"], "why": f"{type(e).__name__}: {e}"})
            log(f"ingest: {x['file']} 打不开，跳过（{type(e).__name__}）")
            continue
        it = {**x, **g, "confirm": True}
        m = meta.get(stem) or meta.get(Path(x["file"]).name)
        if m and m.get("title") and m.get("year"):
            it.update(title=str(m["title"]), year=int(m["year"]), doi=str(m.get("doi") or g["doi"]),
                      cites=m.get("cites"), confirm=False)
        items.append(it)
    return {"items": items, "unreadable": unreadable}


def _confirm(run, domain: Path, items: list[dict], p: dict, name: str) -> list[str]:
    """A cheap-tier agent corrects the guessed titles and years in place; returns warnings."""
    todo = [it for it in items if it["confirm"]]
    if not todo:
        return []
    known = {j["id"] for j in ingest.load_journals(domain)}
    batches = [todo[i:i + p["confirm_batch"]] for i in range(0, len(todo), p["confirm_batch"])]
    warns: list[str] = []

    def one(b: int, batch: list[dict]):
        tag = _h(*[it["file"] for it in batch])
        wd = run.dir / "ingest" / f"confirm_{tag}"
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "roles").mkdir(exist_ok=True)
        features.dump(wd / "candidates.json", [{k: it.get(k) for k in ("file", "journal", "title", "year", "doi", "excerpt")}
                                               for it in batch])
        features.dump(wd / "journals.json", ingest.load_journals(domain))
        (wd / "roles" / "indexer.md").write_text(_text("roles/indexer.md"), encoding="utf-8", newline="\n")
        caps.write_instructions(wd, caps.render(_text("prompts/ingest_desk.md"), {"DOMAIN_NAME": name}))
        run.agent(f"ingest/confirm/{tag}", "indexer", caps.render(_text("prompts/confirm_task.md"), {"N": len(batch)}),
                  workdir=wd, schema=REPLY, need=("confirmed.json",))
        rows = ingest.jread(wd / "confirmed.json", [])
        got = {str(r.get("file")): r for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
        for it in batch:
            r = got.get(it["file"])
            if not r:
                warns.append(f"{it['file']}: 标题和年份未经确认（智能体没有给出这一篇），用的是脚本的猜测")
                continue
            t = re.sub(r"\s+", " ", str(r.get("title") or "")).strip()
            if t:
                it["title"] = t[:400]
            try:
                y = int(r.get("year"))
                it["year"] = y if 1900 <= y <= 2200 else it.get("year")
            except (TypeError, ValueError):
                pass
            j = str(r.get("journal") or "")
            if j and j != it["journal"]:
                # the directory is the user's statement; a different reading is reported, not applied
                warns.append(f"{it['file']}: 首页看起来属于 {j if j in known else '别的期刊'}，但文件放在 "
                             f"exemplars/{it['journal']}/ 下，仍按目录归入 {it['journal']}，请核对")
            if r.get("note"):
                it["note"] = str(r["note"])[:200]

    run.parallel([lambda b=b, batch=batch: one(b, batch) for b, batch in enumerate(batches)],
                 max_workers=p["max_parallel"])
    return warns


def _ingest(run, domain: Path, targets: list[str], p: dict, name: str) -> dict:
    corpus = domain / "corpus"
    old = _old_index(corpus)
    scan = _scan(domain, targets, old, run.log)
    items = scan["items"]
    warns = _confirm(run, domain, items, p, name)
    for it in items:
        if not it.get("title"):
            it["title"] = Path(it["file"]).stem
            warns.append(f"{it['file']}: 读不出标题，暂用文件名")
        if not it.get("year"):
            warns.append(f"{it['file']}: 读不出年份，记为 0（可在 exemplars/papers.json 里补上后删掉 corpus 中这一篇重跑）")
    ingest.assign_ids(items, old)
    rows = {r["paper_id"]: r for r in old}
    new = 0
    for it in items:
        try:
            ext = ingest.extract(domain / it["file"], corpus, it["paper_id"], dpi=p["dpi"], png=p["png"])
        except Exception as e:  # noqa: BLE001
            scan["unreadable"].append({"file": it["file"], "why": f"{type(e).__name__}: {e}"})
            continue
        if ext["chars"] < 2000:
            warns.append(f"{it['file']}（{it['paper_id']}）: 抽出的文字只有 {ext['chars']} 个字符，可能是扫描版")
        rows[it["paper_id"]] = ingest.index_row(it, ext)
        new += 1
        features.dump(corpus / "index.json", sorted(rows.values(), key=lambda r: r["paper_id"]))  # kept after every paper
        run.log(f"ingest: {it['paper_id']} {ext['pages']} 页")
    index = sorted(rows.values(), key=lambda r: r["paper_id"])
    if index:
        features.dump(corpus / "index.json", index)
    for u in scan["unreadable"]:
        warns.append(f"{u['file']}: 读不了，未入库（{u['why']}）")
    return {"index": index, "new": new, "warnings": warns}


# -------------------------------------------------------------------------------------------- features

def _features(run, domain: Path, index: list[dict]) -> dict:
    corpus = domain / "corpus"
    vocab, counts = features.build_vocab(corpus, index)
    features.dump(corpus / "vocab.json", vocab)
    features.dump(corpus / "vocab_counts.json", counts)
    feats, hard = features.build_feats(corpus, index, run.log)
    features.dump(corpus / "real_feats.json", feats)
    features.dump(corpus / "bands.json", features.bands(feats))
    features.dump(corpus / "hardstats.json", hard)
    kept = []
    for j in sorted({r["journal"] for r in index}):
        rg = features.ranges(hard, index, j)
        f = domain / "profiles" / j / "ranges.json"
        prev = ingest.jread(f, {})
        # ranges that came with a pack and rest on more papers than the user has supplied stay
        if isinstance(prev, dict) and int(prev.get("n") or 0) > rg["n"]:
            kept.append(j)
            continue
        features.dump(f, rg)
    return {"papers": len(feats), "vocab": len(vocab), "ranges_kept": kept}


# --------------------------------------------------------------------------------------------- profile

def _valid_card(f: Path, pid: str) -> bool:
    c = ingest.jread(f)
    if not isinstance(c, dict) or c.get("paper_id") != pid:
        return False
    return c.get("type") == "unreadable" or bool(c.get("outline")) or bool(c.get("phrases"))


def _pick(rows: list[dict], k: int) -> list[dict]:
    """At most k papers, spread evenly over the years."""
    rows = sorted(rows, key=lambda r: (r.get("year") or 0, r["paper_id"]))
    if k <= 0 or len(rows) <= k:
        return rows
    return [rows[round(i * (len(rows) - 1) / (k - 1))] for i in range(k)] if k > 1 else [rows[-1]]


def _periods(years: list[int]) -> list[str]:
    ys = sorted(y for y in years if y)
    if not ys or ys[-1] - ys[0] < 8:
        return []
    a, b = ys[0], ys[-1]
    c1, c2 = a + (b - a) // 3, a + 2 * (b - a) // 3
    return [f"{a}-{c1}", f"{c1 + 1}-{c2}", f"{c2 + 1}-{b}"]


def _corpus_note(rows: list[dict]) -> str:
    ys = sorted(int(r.get("year") or 0) for r in rows if r.get("year"))
    span = f", published {ys[0]}-{ys[-1]}" if ys else ""
    thin = " With fewer than 15 papers every statistic is a rough indication only." if len(rows) < 15 else ""
    return (f"{len(rows)} papers{span}, supplied by the user as examples; they are not a random sample of the "
            f"journal, and how they were chosen is not recorded.{thin}")


def _desk(domain: Path, index: list[dict], p: dict, name: str) -> Path:
    corpus = domain / "corpus"
    desk = corpus / "_desk"
    for d in ("roles", "tools", "jobs"):
        (desk / d).mkdir(parents=True, exist_ok=True)
    by_j: dict[str, int] = {}
    for r in index:
        by_j[r["journal"]] = by_j.get(r["journal"], 0) + 1
    note = (f"{len(index)} papers supplied by the user (" + ", ".join(f"{j} {n}" for j, n in sorted(by_j.items()))
            + "); not a random sample of the journals.")
    py = '"' + Path(sys.executable).as_posix() + '"'
    caps.write_instructions(corpus, caps.render(_text("prompts/desk.md"),
                                                {"DOMAIN_NAME": name, "PY": py, "CORPUS_NOTE": note}))
    role = caps.render(_text("roles/profiler.md"), {"MAX_SHARE_PCT": f"{100 * float(p['blacklist_max_share']):g}"})
    (desk / "roles" / "profiler.md").write_text(role, encoding="utf-8", newline="\n")
    shutil.copyfile(HERE / "tools" / "count.py", desk / "tools" / "count.py")
    return desk


def _domain_name(domain: Path, project) -> str:
    try:
        for ln in (domain / "domain.md").read_bytes().decode("utf-8-sig").splitlines():
            if ln.startswith("#") and ln.lstrip("# ").strip():
                return ln.lstrip("# ").strip()[:120]
    except OSError:
        pass
    return str(((getattr(project, "config", None) or {}).get("project") or {}).get("name") or "this field")


def _built(dst: Path) -> bool:
    """A profile counts as installed only when its profile.md has content: `_install` writes that file last."""
    try:
        return bool((dst / "profile.md").read_bytes().strip())
    except OSError:
        return False


def _put(src: Path, dst: Path) -> None:
    util.write_bytes(dst, src.read_bytes())     # tmp + replace: a kill leaves the old file or the new one, never half


def _install(domain: Path, j: str, rows: list[dict], p: dict, synthetic: bool = False) -> dict:
    """Check what the agent wrote for journal j, re-count the black list, copy into profiles/<j>/.

    profile.md is what marks a profile as installed (`_built`, and the `domain_built` check), so it is taken away
    first and written last: a run killed anywhere in between leaves a directory that is plainly unfinished, and the
    resumed run installs it again from the desk."""
    corpus = domain / "corpus"
    src, dst = corpus / "_desk" / j, domain / "profiles" / j
    if not (src / "profile.md").is_file() or not (src / "profile.md").read_text(encoding="utf-8", errors="replace").strip():
        raise StepFailed(f"期刊 {j} 的画像 profile.md 是空的或没有写出来")
    texts = count.load_texts(corpus, j)
    raw = ingest.jread(src / "blacklist.json", [])
    raw = raw.get("entries", []) if isinstance(raw, dict) else raw
    keep, dropped, seen = [], [], set()
    for e in raw if isinstance(raw, list) else []:
        pat = e.get("pattern") if isinstance(e, dict) else None
        if not isinstance(pat, str) or not pat.strip():
            dropped.append({"entry": e, "why": "no pattern"})
            continue
        if pat in seen:
            continue
        seen.add(pat)
        try:
            freq = count.measure(pat, texts)
        except re.error as err:
            dropped.append({"pattern": pat, "why": f"not a valid regular expression: {err}"})
            continue
        if freq["papers_share"] > float(p["blacklist_max_share"]):
            dropped.append({"pattern": pat, "why": "common in the real papers", "corpus_freq": freq})
            continue
        keep.append({"pattern": pat, "kind": e.get("kind") if e.get("kind") in KINDS else "non_journal",
                     "hint": str(e.get("hint") or ""), "corpus_freq": freq})
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "profile.md").unlink(missing_ok=True)
    for d in (dst, dst / "lexicon", dst / "cards"):          # what an interrupted write left behind
        for f in d.glob("*.tmp*") if d.is_dir() else []:
            f.unlink(missing_ok=True)
    if synthetic:
        util.write_text(dst / MARK, "profile of a synthetic corpus (offline dry run)\n")
    else:
        (dst / MARK).unlink(missing_ok=True)
    features.dump(dst / "blacklist.json", keep)
    if dropped:
        features.dump(dst / "blacklist_dropped.json", dropped)
    else:
        (dst / "blacklist_dropped.json").unlink(missing_ok=True)
    for f in ("patterns.json", "figstyle_index.json"):
        if ingest.jread(src / f) is not None:
            _put(src / f, dst / f)
        else:
            (dst / f).unlink(missing_ok=True)
    (dst / "lexicon").mkdir(exist_ok=True)
    lex = 0
    for f in sorted((src / "lexicon").glob("*.md")) if (src / "lexicon").is_dir() else []:
        _put(f, dst / "lexicon" / f.name)
        lex += 1
    (dst / "cards").mkdir(exist_ok=True)
    ids = {r["paper_id"] for r in rows}
    cards = 0
    for f in sorted((src / "cards").glob("*.json")):
        if f.stem in ids and _valid_card(f, f.stem):
            _put(f, dst / "cards" / f.name)
            cards += 1
    for f in (dst / "cards").glob("*.json"):                 # cards of an earlier, different selection
        if f.stem not in ids:
            f.unlink(missing_ok=True)
    hard = ingest.jread(corpus / "hardstats.json", {}) or {}
    features.dump(dst / "hardstats.json", {k: v for k, v in hard.items() if k in ids})
    _put(src / "profile.md", dst / "profile.md")             # last: the profile is installed from here on
    return {"blacklist": len(keep), "blacklist_dropped": len(dropped), "lexicon": lex, "cards": cards}


def _profile(run, domain: Path, index: list[dict], targets: list[str], p: dict, name: str,
             synthetic: bool = False) -> tuple[dict, list[str]]:
    corpus = domain / "corpus"
    names = {j["id"]: j.get("name") or j["id"] for j in ingest.load_journals(domain)}
    out, warns, todo = {}, [], []
    for j in targets:
        rows = [r for r in index if r["journal"] == j]
        if not rows:
            continue
        if _built(domain / "profiles" / j) and not p["reprofile"]:
            out[j] = {"papers": len(rows), "profile": "kept"}
            continue
        todo.append((j, rows))
    if not todo:
        return out, warns
    desk = _desk(domain, index, p, name)
    ins = caps.INSTRUCTION_FILES[1]   # the task names one file; all three hold the same text

    def cards_call(j: str, batch: list[dict], tag: str):
        missing = [r for r in batch if not _valid_card(desk / j / "cards" / f"{r['paper_id']}.json", r["paper_id"])]
        if not missing:
            return
        job = f"{j}_cards_{tag}"
        features.dump(desk / "jobs" / f"{job}.json", {
            "mode": "cards", "journal": j, "journal_name": names[j], "out": f"_desk/{j}/cards/",
            "papers": [{k: r.get(k) for k in ("paper_id", "year", "title", "txt", "png", "pages")} for r in batch]})
        task = caps.render(_text("prompts/cards_task.md"), {"INSTRUCTIONS": ins, "JOB": job, "JOURNAL": j,
                                                             "JOURNAL_NAME": names[j], "N": len(batch)})
        run.agent(f"profile/{j}/cards/{tag}", "profiler", task, workdir=corpus, schema=REPLY,
                  need=tuple(f"_desk/{j}/cards/{r['paper_id']}.json" for r in batch))

    thunks, chosen = [], {}
    for j, rows in todo:
        (desk / j / "cards").mkdir(parents=True, exist_ok=True)
        (desk / j / "lexicon").mkdir(exist_ok=True)
        rg = domain / "profiles" / j / "ranges.json"
        if rg.is_file():
            shutil.copyfile(rg, desk / j / "ranges.json")
        chosen[j] = _pick(rows, p["cards_max"])
        for i in range(0, len(chosen[j]), p["card_batch"]):
            batch = chosen[j][i:i + p["card_batch"]]
            thunks.append(lambda j=j, batch=batch: cards_call(j, batch, _h(*[r["paper_id"] for r in batch])))
    run.parallel(thunks, max_workers=p["max_parallel"])

    def reduce_call(j: str, rows: list[dict]):
        sel = chosen[j]
        good = [r for r in sel if _valid_card(desk / j / "cards" / f"{r['paper_id']}.json", r["paper_id"])]
        # a card that exists but says nothing useful gets one more turn of its own
        bad = [r for r in sel if r not in good]
        if bad:
            for f in (desk / j / "cards" / f"{r['paper_id']}.json" for r in bad):
                f.unlink(missing_ok=True)
            cards_call(j, bad, "redo_" + _h(*[r["paper_id"] for r in bad]))
            good = [r for r in sel if _valid_card(desk / j / "cards" / f"{r['paper_id']}.json", r["paper_id"])]
        cover = len(good) / len(sel)
        if not good:
            raise StepFailed(f"期刊 {j}: 没有一张可用的论文卡片，无法归纳画像")
        if cover < 0.95:
            warns.append(f"期刊 {j}: 只有 {len(good)}/{len(sel)} 篇写出了合格卡片（要求 95%），画像基于这 {len(good)} 篇")
        tag = _h(*[r["paper_id"] for r in good])
        job = f"{j}_reduce_{tag}"
        features.dump(desk / "jobs" / f"{job}.json", {
            "mode": "reduce", "journal": j, "journal_name": names[j], "out": f"_desk/{j}/",
            "cards": [r["paper_id"] for r in good], "periods": _periods([r.get("year") or 0 for r in good]),
            "papers_in_journal": len(rows)})
        task = caps.render(_text("prompts/reduce_task.md"), {
            "INSTRUCTIONS": ins, "JOB": job, "JOURNAL": j, "JOURNAL_NAME": names[j], "N": len(good),
            "CORPUS_NOTE": _corpus_note(good)})
        need = [f"_desk/{j}/{f}" for f in ("profile.md", "blacklist.json", "patterns.json", "figstyle_index.json")]
        need += [f"_desk/{j}/lexicon/{x}.md" for x in LEXICON]
        run.agent(f"profile/{j}/reduce/{tag}", "profiler", task, workdir=corpus, schema=REPLY, need=tuple(need))
        out[j] = {"papers": len(rows), "profile": "built", "card_coverage": round(cover, 3),
                  **_install(domain, j, good, p, synthetic)}
        run.log(f"profile: {j} 画像完成（{len(good)} 张卡片，禁用表达 {out[j]['blacklist']} 条，"
                f"剔除 {out[j]['blacklist_dropped']} 条）")

    run.parallel([lambda j=j, rows=rows: reduce_call(j, rows) for j, rows in todo], max_workers=p["max_parallel"])
    return out, warns


# ------------------------------------------------------------------------------------------------- run

def run(run) -> dict:
    p = _params(run.params)
    domain = Path(run.inputs["domain"])
    problems = check(run.project, {"domain": domain}, p)
    if problems:
        raise StepFailed("；".join(problems))
    name = _domain_name(domain, run.project)
    offline = _offline(run.project, domain, p)
    if offline:
        from . import mock
        known = [j["id"] for j in ingest.load_journals(domain)]
        targets = [j for j in (p["journals"] or known) if j in known]
        index = mock.synthetic_corpus(domain / "corpus", targets, _old_index(domain / "corpus"))
        features.dump(domain / "corpus" / "index.json", index)
        ing = {"index": index, "new": sum(str(r["source"]).startswith(SYNTHETIC) for r in index), "warnings": []}
        warns = ["离线试跑：没有读任何真实论文，corpus/ 里是合成文字，画像是占位内容；放入真实范文后再跑会自动清除它们"]
        run.log("offline: 用合成语料试跑（没有范文 PDF，智能体是 mock）")
    else:
        _purge_synthetic(domain, run.log)
        targets, n, warns = _targets(domain, p)
        targets = [j for j in targets if n.get(j)]
        ing = _ingest(run, domain, targets, p, name)
    index = ing["index"]
    warns += ing["warnings"]
    if not index:
        raise StepFailed("没有一篇范文能读出来，语料是空的：" + "；".join(warns[-5:]))
    run.note(papers=len(index), new_papers=ing["new"])

    # scripts only and quick, but keyed by what is in the corpus so that a resumed run does not repeat them
    try:
        import numpy  # noqa: F401
        have_numpy = True
    except ImportError:        # only a dry run gets this far without numpy
        have_numpy = False
        warns.append("没有安装 numpy，离线试跑跳过了文本特征与分位带")
    feat = run.step("features/" + _h(*[f"{r['paper_id']}:{r['chars']}" for r in index]),
                    lambda: _features(run, domain, index)) if have_numpy else {"papers": 0, "vocab": 0}
    if feat.get("ranges_kept"):
        run.log("features: 这些期刊保留了原有的 ranges.json（依据的论文更多）: " + ", ".join(feat["ranges_kept"]))

    journals: dict = {}
    if p["profile"]:
        journals, w = _profile(run, domain, index, targets, p, name, offline)
        warns += w
    for j in targets:
        k = sum(1 for r in index if r["journal"] == j)
        journals.setdefault(j, {"papers": k, "profile": "skipped"})
        if k < 15 and not offline:
            warns.append(f"期刊 {j} 只有 {k} 篇范文：分位带和画像只是粗略参考，建议补到 {GOOD_PAPERS} 篇后用 reprofile=true 重做")

    from ...artifacts import domain_built
    bad = domain_built.check(domain, run.project) if p["profile"] else []
    if bad:
        raise StepFailed("领域包没有通过检查: " + "；".join(bad))
    features.dump(run.dir / "summary.json", {"journals": journals, "papers": len(index), "new_papers": ing["new"],
                                             "features": feat, "warnings": warns})
    return {"papers": len(index), "new_papers": ing["new"], "journals": journals, "vocab": feat["vocab"],
            "synthetic": offline, "warnings": warns}
