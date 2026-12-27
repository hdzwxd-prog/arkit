# lit — 文献库

按领域包里的期刊清单，从 OpenAlex 抓元数据，建成项目的文献库 `library/`（kind `library`）。
可选：让便宜档智能体抽样估计“是否本领域”的误判率；可选：下载开放获取 PDF 并逐篇核对内容。
核心只用标准库；核对 PDF 需要 PyMuPDF（`pip install "arkit[pdf]"`）。不需要任何密钥。

```
{"id": "s1", "cap": "lit", "inputs": {"domain": {"path": "domain"}}, "params": {"year_from": 2016}}
```

## 1. 领域包里读什么

| 文件 | 内容 |
|---|---|
| `domain/journals.json` | 期刊列表（数组，或 `{"journals": [...]}`）。每项：`id`（短名，必填）、`name`、`openalex_source`（如 `S123…`）或 `issn`（二者至少一个）、可选 `kind`：`domain`（默认，领域期刊）/ `general`（综合期刊，只按关键词收）、可选 `tier`：`top` / `second`（选题用） |
| `domain/domain.md` | 其中的 `Keywords: a, b` / `关键词：a、b` 一行（或同名小标题下的列表）作为标题关键词 |
| `domain/lit.json`（可选） | `{"years": [起, 止], "core_topics": [], "broad_topics": [], "keywords": [], "exclude_keywords": [], "keywords_in": "title" 或 "title+abstract"}`；topics 写 OpenAlex 主题编号（`T12345`）或主题名 |

## 2. “是否本领域”的规则

每篇论文记下 `in_domain` 和命中的规则 `rule`：

1. 标题命中 `exclude_keywords` → 不收（`excluded`）；
2. 主题在 `core_topics` → 收（`core_topic`）；
3. 领域期刊且主题在 `broad_topics` → 收（`broad_topic`）；
4. 综合期刊（或根本没配主题时的任何期刊）标题命中关键词 → 收（`keyword`）；
5. 既没配主题也没配关键词的领域期刊 → 全收（`journal`）。

这套规则来自 GNC 的做法；那里 OpenAlex 主题自动标注的误标率约 10–20%，所以结果只适合看整体分布，
不适合逐篇当真。`audit_sample > 0` 时会抽样让便宜档智能体盲判（它看不到规则的结论），
把估计误判率和分歧清单写进 `library/audit.json`——这个估计本身也来自一个会出错的智能体，请人工过目分歧清单。

## 3. 产物

| 文件 | 内容 |
|---|---|
| `library/papers.jsonl` | 一行一篇：`id, title, year, journal, doi, cites, fwci, topic_id, topic, authors, is_oa, oa_url, oa_pdf, abstract, in_domain, rule`，下载了 PDF 的另有 `pdf`。默认只含本领域的（`keep_all` 全留） |
| `library/topics.json` | 本领域论文按主题的篇数、近三年篇数、代表性标题（选题能力按它出方向） |
| `library/yearly.csv` | 各刊各年的总篇数与本领域篇数 |
| `library/summary.json` | 本次的统计、请求数、数据来源（联网 / 录制 / 合成）、没取全的部分（`incomplete`，正常为空） |
| `library/pdf/` | PDF、`manifest.csv`（每篇的状态）、`todo_manual.csv`（没下到的清单） |
| `library/cache/openalex/` | 每页应答一个缓存文件，断点续传靠它 |

被引数是抓取那一刻的快照。想更新某些年份：`refresh_years: [2024, 2025]`。

## 4. 抓取方式

- 按期刊、按年段（`year_span`）分查询，逐页翻；单个查询超过 OpenAlex 的 1 万条上限时自动把年段对半再分；单独一年仍超限时按发表日期继续对半分，直到单日。单日仍超限（极少见）就只能取到前 1 万条：`summary.json` 的 `incomplete` 逐条记下期刊、日期、应有篇数和实取篇数，`notes_zh` 里有一句“取数不全”，续跑时同样会写。
- 联系邮箱从环境变量读（变量名在 `arkit.toml [env] openalex_mailto`，默认 `ARKIT_MAILTO`），带上后走 OpenAlex 的礼貌池；
  没设也能跑，只是慢。邮箱和密钥不进缓存文件名、不进录制文件、不进日志。
- 限速 `rate_per_s`，失败退避重试；每页落盘后才算完成，所以任何时候中断，重跑都从断点接着来。

## 5. PDF

`pdf: "oa"` 时，对本领域里标为开放获取的论文（被引不少于 `pdf_min_cites`，按被引取前 `pdf_max` 篇）依次尝试：
OpenAlex 给的 PDF 链接 → 落地页里的 PDF 链接 → OpenAlex 记录的其他存放处 → arXiv（按标题检索，相似度 ≥ 0.9）→ Semantic Scholar。
每个下载到的文件都要过核对：末页有文字，且前两页出现 DOI 或标题用词命中 ≥ 80%。状态有：
`ok`、`ok(arXiv preprint)`（预印本，可能与刊出版不同）、`ok(alt)`、`ok(manual)`、`unverified(no text layer)`（扫描件，没法核对）、`failed`。

下不到的进 `todo_manual.csv`。人工下载后把 PDF 放进 `library/pdf/inbox/`（文件名随意），再运行一次，
能通过同一核对的会被自动认领并改名。GNC 的经验：OA 链接约一半会失败（出版商反爬），这一步需要人参与。

## 6. 离线

- `offline: "mock"`（默认智能体是 mock 时自动启用）：合成的假数据，只用于自检和演示，`summary.json` 的 `source` 会写明。
- `record: "<目录>"`：联网跑时把应答录下来；以后 `offline: "<目录>"` 原样重放，不联网。

## 7. 没做到 / 没验证的

- 只接了 OpenAlex；Crossref 整刊导出、Zotero 导入、闭源论文压缩包入库没有移植。
- 真实联网只做过很小的冒烟（按期刊号和按 ISSN 各查一次、按 DOI 查存放处）；PDF 下载、arXiv、Semantic Scholar 这几条路径只用假应答测过。
- 误判率抽样没有用真实智能体跑过。
