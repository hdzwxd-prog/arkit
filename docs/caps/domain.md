# domain — 领域包构建

把你放进 `domain/exemplars/` 的范文 PDF 变成写作和评审用得上的东西：带页码的全文和页面图（语料）、逐篇文本特征和各刊分位带、
每本期刊的写法画像。输入是 kind `domain` 的领域包，输出是同一个目录，达到 kind `domain_built`。
需要 PyMuPDF 和 numpy（`pip install "arkit[pdf,sci]"`）。不联网，不替你找论文。

```
{"id": "s1", "cap": "domain", "inputs": {"domain": {"path": "domain"}}, "params": {}}
```

## 1. 你要准备什么

| 路径 | 内容 |
|---|---|
| `domain/domain.md` | 领域说明。第一个标题当作领域名写进给智能体的说明里 |
| `domain/journals.json` | 期刊列表（数组，或 `{"journals": [...]}`）；每项要有 `id`、`name`、`family`。`id` 只能含字母和数字，因为它既是目录名，又是论文编号的第三段 |
| `domain/exemplars/<期刊 id>/*.pdf` | 该刊已发表论文的 PDF，要有文字层（扫描版读不出字，不做 OCR） |
| `domain/exemplars/papers.json`（可选） | 题录：`[{"paper_id" 或 "file", "journal", "year", "title", "doi", "cites"}]`。文件名（去掉 .pdf）等于 `paper_id` 或 `file` 的论文直接采用这里的标题和年份，不再让智能体确认 |

**先把领域包填好。** `arkit init` 放下的是空白骨架：`journals.json` 里是一本占位期刊（id `EXAMPLE`），`domain.md` 是一份没答的问卷。
这样的领域包过不了 `arkit check domain domain`，计划检查和本能力也会拒绝它，并指出是占位期刊没换、还是问卷的哪几节没答
（每个“答：”后面都要有内容，不知道的写“不确定”，没有的写“无”；不用问卷格式、自己写的 `domain.md` 不受这条约束）。

**要多少篇。** 每刊最少 5 篇（少于 5 篇默认不做，`check` 会直接指出是哪本期刊、有几篇）；建议 30–50 篇。
5–15 篇时画像和分位带只是粗略参考：分位带里每项特征都带样本数 `n`，写作检查不采信 `n` 小于 15 的特征，运行结果的 `warnings` 也会写明。
范文挑得偏（只有高被引、只有某几年），画像也偏；`profile.md` 开头会写语料构成。

这些 PDF 受版权保护：`exemplars/` 和 `corpus/` 只留在本机，不要提交到公开仓库，也不要随项目分发。

## 2. 三个阶段

| 阶段 | 谁做 | 产出 |
|---|---|---|
| 入库 ingest | 脚本读 PDF 并猜标题、年份；便宜档角色 `indexer` 对照首页文字确认（一次约 25 篇） | `corpus/index.json`、`corpus/txt/`、`corpus/png/` |
| 测量 features | 只有脚本 | `corpus/vocab.json`、`vocab_counts.json`、`real_feats.json`、`bands.json`、`hardstats.json`、`profiles/<期刊>/ranges.json` |
| 画像 profile | 标准档角色 `profiler`：逐篇通读写卡片（一次约 6 篇），再按刊归纳；脚本复核禁用表达 | `profiles/<期刊>/` 下的 `profile.md`、`blacklist.json`、`lexicon/`、`patterns.json`、`figstyle_index.json`、`cards/`、`hardstats.json` |

规则：

- 期刊以目录为准。`indexer` 认为首页像别的期刊时只给出警告，不改归属。
- 标题或年份读不出来时用文件名和 0 顶替，并写进 `warnings`。打不开的 PDF 跳过并报告。
- 禁用表达由脚本在该刊的真实全文里重新计数后才写入：正则写错的剔除；出现在超过 `blacklist_max_share`（默认 10%）论文里的剔除，
  因为真实论文常用的说法不该禁。剔除的条目和原因在 `profiles/<期刊>/blacklist_dropped.json`。
- 卡片覆盖率要求 95%：没写出合格卡片的论文会再单独要一次；仍不足时照做画像，并在 `warnings` 里写明基于多少篇。
- 已有 `profiles/<期刊>/profile.md` 的期刊默认不重做画像（`reprofile=true` 才重做，会覆盖）。
  已有的 `ranges.json` 如果依据的论文数（`n`）比你现在的语料多，保留不动。
- 画像里不放论文原文：句式只留骨架（内容换成 `[X]`），原文片段不超过 15 个英文词。这是写给智能体的要求，脚本不检查。

## 3. 中断与续跑

每篇论文转换完就写盘（先写页面图，最后写全文，所以有全文就表示这一篇完整）；每张卡片写完就落盘；每次智能体调用按内容编号记账。
额度用完或进程被杀后再跑同一步：已转换的论文、已写的卡片、已完成的调用都不重做。
画像安装到 `profiles/<期刊>/` 时，`profile.md` 最后才写（每个文件都是先写临时文件再改名），离线试跑的 `SYNTHETIC` 标记在它之前写：
有内容的 `profile.md` 就表示这本期刊的画像完整。安装中途被杀，留下的目录没有 `profile.md`，检查通不过，再跑时从工作台重新安装，不再调用智能体；
空的 `profile.md` 一律当作没有画像。
以后往 `exemplars/` 里加论文再跑：只处理新增的，已有论文的编号不变。

## 4. 参数

| 参数 | 默认 | 含义 |
|---|---|---|
| `journals` | `[]` | 只处理这些期刊 id；空 = `exemplars/` 下有 PDF 的全部期刊 |
| `min_papers` | 5 | 每刊最少几篇才做 |
| `png` / `dpi` | true / 105 | 是否生成页面图及其分辨率 |
| `profile` | true | false = 只入库和测量（没有画像的期刊通不过 `domain_built` 检查） |
| `reprofile` | false | 是否重做已有画像 |
| `cards_max` | 0 | 每刊最多给多少篇写卡片，按年份均匀取；0 = 全部 |
| `card_batch` / `confirm_batch` | 6 / 25 | 一次调用读几篇、确认几篇 |
| `max_parallel` | 4 | 同时进行的智能体调用数 |
| `blacklist_max_share` | 0.1 | 禁用表达的剔除阈值 |
| `offline` | `""` | `"mock"` = 没有范文也试跑（见第 7 节）；空 = 自动判断；其他任何值 = 不许试跑 |

花费没有实测值（卡片里 `cost.tokens` 为空）：源系统的画像是人工逐次发起的，没有记录用量。用量主要来自逐篇通读，约与“篇数 × 每篇长度”成正比。

## 5. 语料格式（与写作工具的约定）

写作能力的文本特征、词表和版式参照都按下面的格式读 `domain/corpus/`，改动任何一项都要两边一起改。

**论文编号** `paper_id` = `NNNN_YYYY_<期刊 id>`：四位序号、四位年份、期刊 id（如 `0005_2022_JGCD`）。期刊永远是按 `_` 切开后的第三段。
序号重复时可以带后缀 `_2`。文件名本身就是合法编号且期刊相符时沿用，否则取下一个空号。

**`index.json`**：数组，一行一篇，按 `paper_id` 排序。

| 字段 | 含义 |
|---|---|
| `paper_id` | 见上 |
| `journal` | 期刊 id |
| `year` | 出版年份，读不出为 0 |
| `title` | 标题 |
| `doi` | 首页找到的 DOI，或题录给的，可为空串 |
| `cites` | 被引数，只来自题录，没有为 null |
| `source` | PDF 相对领域包的路径，如 `exemplars/JGCD/x.pdf`；用它判断一篇论文是否已入库 |
| `txt` | 全文相对 `corpus/` 的路径：`txt/<paper_id>.txt` |
| `png` | 页面图目录相对 `corpus/` 的路径：`png/<paper_id>` |
| `chars` | 全文字符数 |
| `pages` | 页数（本工具包加的字段，读的一方可以忽略） |

**全文** `txt/<paper_id>.txt`：UTF-8。每页之前有一行 `===== PAGE n =====`（n 从 1 起），其后是 PyMuPDF 按阅读顺序抽出的该页文字，不做其他清洗。

**页面图** `png/<paper_id>/pNN.png`：每页一张，两位页码从 `p01` 起，105 dpi。

**`vocab.json`**：小写单词的数组（3 个字母以上，全语料出现至少 2 次；语料少于 10 篇时 1 次即可），已排序。
PDF 抽字时连字 fi、fl、ff、ffi、ffl 会丢失（“defined”变成“dened”），词表用来把它们补回来，所以词表里不收这种残缺形式：
一个词补上连字后是另一个更常见的词，就不收。`vocab_counts.json` 是 `{词: [出现次数, 出现的论文数]}`。

**`real_feats.json`**：数组，一行一篇，48 项文本特征加 `id`（论文编号）和 `j`（期刊 id）；测不出的特征为 null。
48 项的名称和顺序见 `arkit/caps/domain/tools/features.py` 的 `FEATURES`，由与写作检查相同的 `textfeats` 计算。

**`bands.json`**：`{期刊 id 或 "_all": {特征: {"n", "p10", "p50", "p90"}}}`。`n` 是该特征测得出的论文数。

**`hardstats.json`**：`{paper_id: {"pages", "words_body", "words_abstract", "n_figs", "n_tables", "n_eqs", "n_sections", "n_refs", "recent5_ref_share"}}`。
图和表按题注计数，参考文献按文末列表计数，都是从抽取文字里数出来的估计。

**`profiles/<期刊>/ranges.json`**：上面各项在该刊的 `[p10, p90]`，另有 `median`、`n`、`_note`。

**`profiles/<期刊>/blacklist.json`**：数组，每项 `{"pattern", "kind", "hint", "corpus_freq"}`。`pattern` 是 Python 正则（不分大小写）；
`kind` 取 `ai_tone`、`limitation`、`hedge`、`non_journal` 之一；
`corpus_freq` = `{"papers", "papers_share", "hits", "per_10k_words", "sample_paper_ids"}`，由脚本对该刊全文计数。

**`profiles/<期刊>/lexicon/`**：十个文件：`tense_voice`、`cohesion`、`skel_intro`、`skel_contrib`、`skel_model_math`、`skel_algorithm`、
`skel_results`、`skel_citation`、`collocations`、`hedge_scale`（`.md`）。

## 6. 智能体的工作目录

`indexer` 在运行目录下的 `ingest/confirm_<编号>/` 里工作：读 `candidates.json`（每篇的猜测和首页文字），写 `confirmed.json`。

`profiler` 的工作目录是 `domain/corpus/`，它自己的文件都在 `_desk/` 下：

    corpus/
      CLAUDE.md  AGENTS.md  GEMINI.md     同一份工作说明
      _desk/roles/profiler.md             角色说明（卡片和画像的格式）
      _desk/tools/count.py                计数工具：python _desk/tools/count.py "<正则>" --journal <期刊>
      _desk/jobs/<任务>.json              每次调用的任务单：mode = cards 或 reduce、期刊、论文清单
      _desk/<期刊>/cards/<paper_id>.json  卡片
      _desk/<期刊>/...                    归纳阶段写出的 profile.md、blacklist.json、lexicon/ 等

只有通过检查的文件才从 `_desk/<期刊>/` 复制到 `domain/profiles/<期刊>/`。`profiler` 要运行计数脚本，所以访问级别是 `full`；说明里要求它不联网、不出这个目录。

## 7. 离线试跑

把角色配成 mock 智能体即可不联网跑通全流程（`mock.py` 写出格式正确但声明自己是模拟的卡片和画像）。
测试 `tests/test_cap_domain.py` 用现场生成的 PDF 跑入库、测量、整条流程和中断续跑。

**没有范文时的试跑。** 一篇 PDF 都没有、且两个角色都配成 mock 时（或显式给 `offline="mock"`），
本工具为 `journals.json` 里的每本期刊各造 5 篇模拟文本入库，只为验证安装和流程是否通；
这些条目的 `source` 以 `synthetic:` 开头，`profiles/<期刊>/` 下留一个 `SYNTHETIC` 标记文件，运行结果里 `synthetic=true`。
模拟语料测出的范围和画像没有任何参考价值，不要拿去写论文。
之后放入真实范文再跑，模拟条目及其画像会被自动清掉，也不计入“每刊至少 5 篇”。
