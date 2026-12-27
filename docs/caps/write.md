# write — 写作工作室

把一题的定稿结果，或一个自备的结果目录，写成一篇目标期刊格式的论文。输入是定稿目录（kind `final`，`runs/<pid>/final/`）**或**结果目录
（kind `results`），外加领域包（`domain/`）；输出是论文目录（kind `paper`，`papers/<name>/`）。编排代码只用标准库。

```
{"id": "s5", "cap": "write",
 "inputs": {"final": {"from": "s4.final"}, "domain": {"path": "domain"}},
 "params": {"name": "p1_paper", "journal": "TJ"}}
```

`name` 必填（输出路径 `papers/{name}` 靠它填）。中断后再次运行同一个计划即可接着写：每次智能体调用和每个确定性步骤都按固定的键记账
（`plan.planner.1`、`r1.review`、`r1.decide`、`p2.reader1`、`fin.editor` …），完成的不重做，已用掉的新增计算次数不会丢。

**先说上限。** 原研究领域做过一次盲评：流水线写出的论文与真实期刊论文混在一起、隐去来源让评审判断，流水线论文被判为“像真实期刊论文”的比例是
35–42 %，真实论文是 78–96 %。这个能力交付的是给通讯作者修改的底稿，不是可以直接投出的成品。实测成本只有一次（内容 2 轮、通读 3 轮、
新增计算 2 项）：3 小时 25 分钟，有效 token 约 846 万。

## 1. 阶段与上限

| 阶段 | 谁做什么 | 上限 |
|---|---|---|
| 素材打包 | 编排器把输入整理成 `papers/_material/<name>/`（见第 3 节） | 缺文件直接报错 |
| 计划 | 规划者写 `plan/`（故事线、大纲、术语、图表、计算请求、参考范文、禁用说法）；大纲审查者审 | 审最多 2 次，规划者最多 3 次 |
| **大纲确认（gate `outline`）** | 用户看 `plan/story.md` 与 `plan/outline.md`：`approve` 或 `revise`（意见写在 `arkit decide <id> revise --note "…"`） | 最多按意见改 5 次 |
| 实质 | 理论推导者写 `theory/`，分析者按请求计算写 `results/`（含 `facts.json`），两者并行 | 结果与计划矛盾时改一次计划并重做；再矛盾只让故事适应结果 |
| 初稿 | 制图者与写作者（前半）并行，写作者再写后半并通读全文；写作者或制图者认为大纲走不通时规划者改一次大纲 | — |
| 内容轮 | 审稿人（独立目录）与核对者并行 → 规划者对每条大中意见决定 `retell / compute / drop / open` → 分析者、理论推导者、制图者、写作者照办 | `content` 轮（默认 2）；无大中意见提前结束；新增计算全篇 `computes` 项（默认 3） |
| 通读轮 | `readers` 位读者各拿三篇真实论文对照通读 → 合并 → 写作者只改文字，多人同指的优先 | `polish` 轮（默认 3）；没有多人同指的地方提前结束 |
| 收尾 | 语言编辑通改 → 核对者重对一遍 → 有问题写作者最小改动 → 排版交付 → 写 `final/trace.md` | — |

规划者要的新增计算超过余量时会被要求改两次，仍超就停下报错，不会悄悄超支。最后一轮内容修改里解决不了的意见进 `reviews/open.md`，
并原样抄进 `final/trace.md`。参数 `pause_decisions` 为真时，每轮的决定做出后多一个确认点（可以直接改 `decisions.json`）。

## 2. 谁能看到什么

| 角色 | 原始素材 `_material/` | 工作目录 |
|---|---|---|
| planner、analyst、theorist、checker | 能看（只读） | `papers/<name>/` |
| plan_reviewer、illustrator、writer、editor | 任务书写明不许打开 | `papers/<name>/` |
| reviewer | 看不到 | `papers/_desk/<name>-r<k>/`：稿件源文件（去掉注释）、PDF 页面图和文字、期刊画像、文风与用词检查结果、上一轮意见 |
| reader | 看不到 | `papers/_desk/<name>-p<j>-<i>/`：只有稿件的页面图和文字，加上分给他的三篇真实论文的编号 |

审稿意见的每条引文、读者指出的每句话都由脚本到稿件（和被引的真实论文）里逐字查对，对不上的整份退回一次，再不过审稿轮停下、该读者本轮作废。
素材打包时，轮次、token、费用、主机、智能体名称、编排器的记账戳这类过程信息从作者能看的素材里滤掉（路线编号留着，由规划者列进 `plan/never.txt`，不得进正文），另存到 `papers/_material/<name>.internal_only.md`
供人查阅。隔离靠任务书和目录分隔，不是沙箱。

过滤的范围：`summary.json`、`handoff.md`、`claims.json`、每个评分文件（去掉编排器的记账戳 `_orch`、自报值）与汇总 `scores.json`、
定稿目录里其余的 JSON / JSON Lines / Markdown / 文本文件（进 `evidence/`）、被采用路线的 `STATE.md`（连同文件头的状态块）和 `claims.json`、
题目包的 `routes.json`（去掉由谁、用什么档位去做）。整份不拷的：`scores/index.json`、`scores/rescoring.jsonl`（逐轮复评流水）、
路线 `best/` 里的 `score.json`（自报）和 `score_orch.json`（记账戳）。原样拷贝、不过滤的：题目包的 `problem.md` / `contract.json` / `lit/`、
评测模型 `model/`、路线 `best/` 里的解和代码、`evidence/` 里的数据表、图和代码。哪些文件被动过记在 `MANIFEST.json` 的 `filtered`，取出的内容和
没拷的文件清单记在 `.internal_only.md`。打包完成前程序用同一套规则把过滤范围内的文件再查一遍，还有过程字段或过程用语就拒绝交付并报错。
过滤按键名和用语判断，会误伤：一个恰好叫 `round`、`tokens`、`cache` 的研究数据字段也会被取走——发现素材缺字段时先看 `.internal_only.md`。

## 3. 两个入口

**`final`（推荐）。** 必须有 `summary.json`、`handoff.md`、`scores/score_t<层>_baseline.json` 和至少一个 `scores/score_t<层>_<路线>.json`，
`summary.json` 里的最优路线必须有自己的评分文件。缺任何一样，`check` 和打包都明确报错——在不完整的素材上写论文比不写更糟。
打包结果：`summary.json`、`handoff.md`（均已滤去过程信息）、`scores/` 与汇总 `scores.json`、`claims.json`（每条结论的核查结论和允许的写法：
已确认的可写成定理或命题，未核查的只能写成猜想或数值观察，被否定的不得出现）、被采用路线的 `STATE.md` / `claims.json` / `best/`、
题目包的 `problem.md` / `contract.json` / `routes.json` / `lit/`、评测模型 `model/`（哪些过滤、哪些原样见第 2 节）。单个文件超过 5 MB、单条路线超过 20 MB 的部分不拷贝，
清单在 `MANIFEST.json` 的 `skipped` 和 `final/trace.md` 里。

**`results`（自备）。** 一个目录，里面有 `README.md`（至少两百字：做了什么、主要结果、各文件是什么、哪些结论已核实）和至少一个 5 MB 以内的
数据、图或代码文件。原样拷贝，不过滤、不复评：数字的可信度由提供者负责，`trace.md` 会写明这一点。计划里这样写：

```
{"id": "w", "cap": "write",
 "inputs": {"results": {"path": "results/mywork"}, "domain": {"path": "domain"}},
 "params": {"name": "mywork", "journal": "TJ"}}
```

`arkit check results results/mywork` 和 `arkit plan check` 用的是打包器自己的那一个检查（README 是否存在、够不够长、有没有可用文件），
所以不合格的目录在批准之前就报错，不会等到运行时。kind `results` 由本能力注册（`arkit kinds` 可见）。

## 4. 领域包里读什么

| 路径 | 有它 | 没有它（降级，写进 `final/trace.md` 和运行日志；`cap.warnings()` 可在开跑前查看） |
|---|---|---|
| `journals.json` | 目标期刊的 id 和全名（参数 `journal`，空 = 第一本） | 报错，不能运行 |
| `corpus/index.json`（及 `txt/`、`png/`） | `tools/corpus.py` 检索真实论文；审稿引文对到真实论文；读者各拿三篇对照；`tools/gap.py` 量文风差距（该刊至少 15 篇才给区间） | 没有语料工具，只凭画像和模型自己的了解 |
| `profiles/<期刊>/profile.md`、`blacklist.json` | 期刊画像和禁用短语进 `guides/` | 放一份说明“没有画像”的占位文件 |
| `profiles/<期刊>/lexicon/*.md`、`patterns.json`（可选） | 按功能整理的句式词库进 `guides/lexicon/`，论文构造方式的归类进 `guides/patterns.json`；工作规则里会各用一句话告诉作者怎么用 | 工作规则里不提 |
| `corpus/real_feats.json`、`vocab.json` | `tools/gap.py` 直接读领域包自己的测量，**从不改写**；语料后来加了论文而测量没跟上时只提示一句 | `gap.py` 按同样的规则自己量一遍，结果存在论文目录的 `tools/gap_cache/` |
| `templates/<期刊>/`（经 `arkit.latex`） | 期刊模板 | 通用 article 模板，版式不是该刊的 |
| `write.json`（可选） | `{"since": 2013, "slots": {...}, "lint": {...}}`：把角色文件里随领域而变的说法换成本领域的；`lint.leak_extra` 追加“正文不得出现”的正则 | 用中性的缺省说法 |

可替换的说法（slot）及缺省值在 `arkit/caps/write/data/slots.json`；`data/slots_example_gnc.json` 是原领域（航空航天 GNC）的填法，可作范例。

## 5. 论文目录

```
papers/<name>/
  CLAUDE.md AGENTS.md GEMINI.md   同一份工作规则（三种 CLI 各读各的）
  roles/<role>.md                 八个角色文件
  plan/ theory/ results/ refs/    计划、推导、计算结果（facts.json = 正文可引用的每个标量）、文献
  paper/                          LaTeX 源
  build/                          排版结果：two_col.pdf、pages/pNN.png、text.txt；没排成时 BUILD_SKIPPED
  reviews/r<k>/                   issues.json  check.json  decisions.json  answers.md
  reviews/p<j>/                   reader<i>.json  readers.json  answers.md
  reviews/final/check.json  reviews/open.md
  tools/                          build cite corpus evidence gap lint textfeats far（各自读 tools/config.json，可从任何目录运行）
  final/paper.pdf  final/source.zip  final/trace.md      （无 LaTeX：final/paper.tex + final/BUILD_SKIPPED）
  state.json                      {"from": plan|substance|write|content|apply|polish|finish|done, "k", "computes", "rewrites", "status": unfinished|done, ...}
                                  每到一个新位置写一次；重跑已完成的部分不会把它改回去，计数只增不减。是否正在运行看 `arkit status`
```

`tools/far.py` 就是 `arkit jobs`（任务目录固定为本篇论文目录），工作规则里的并行计算段落来自 `arkit.compute.rule_text`。
`tools/build.py` 调 `arkit.latex.build`；没有 LaTeX 时从源文件生成 `build/text.txt`（去掉 LaTeX 注释和命令），审稿人和读者看文字，任务书会告诉他们没有版面可看。
能排版时，页面图通过 `run.agent(images=…)` 交给需要看版面的角色。

## 6. `final/trace.md`

由编排器从文件生成，不由智能体写：目标期刊与素材入口、排版情况、轮数与新增计算用量；降级说明；素材里没拷贝的文件；
`results/facts.json` 的每个量（数值、单位、含义与出处、是否在排版后的文字里找到——只是定位用的查找，不是证明）；各轮意见与决定的计数；
`reviews/open.md` 全文；交稿前必须由人完成的事；上面那条盲评上限。

## 7. 离线自检

`arkit.caps.write.mock` 写出一棵最小而合法的论文树：玩具论文里埋了两处毛病（一句夸大的结论、一句空话），所以每个阶段都有事可做。
环境变量 `ARKIT_WRITE_MOCK`（JSON：`{"<键>": {字段: 值}}`）可以改单次回复，用来走到“大纲两次不过”“结果推翻计划”这些分支；
`ARKIT_LATEX_ENGINE=none` 强制走没有 LaTeX 的路径。测试见 `tests/test_cap_write.py`。

## 8. 没有带过来的

盲评流程与读者的盲读模式、评审统计脚本、看板服务、把旧稿继承进新稿的入口、依赖原领域词表的检查项——都没有随能力发布。
`lint.py` 里针对原领域的“泄露词”改成了 `domain/write.json` 的可选项。
