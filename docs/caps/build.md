# build — 建题目包

把一张选题卡片变成能开赛的题目包。智能体写包里的内容；编排器（`cap.py`）负责竞赛必须能信的那部分：编号、预算、模型档位、哈希表，
以及用 `python -I` 在新拷贝里对基线解的独立复评。
输入是卡片（kind `card`，`cards/<card_id>.json`）和可选的领域包（kind `domain`），输出是题目包（kind `problem`，`problems/<pid>/`）。只用标准库。

```
arkit run <plan>          # 计划里的一步：{"id": "s1", "cap": "build", "inputs": {"card": "cards/x.json"}, "params": {"pid": "x1"}}
```

中断后再次运行同一个计划即可接着做：每个智能体调用和每次编排器检查的结果都已落盘，不重跑。

## 1. 流程

| 步 | 谁做 | 做什么 | 留下什么 |
|---|---|---|---|
| prepare | 编排器 | 建目录，把卡片拷到 `lit/card.json`，把评测器模板和题目包规范放进 `work/kit/` | `work/kit/eval_template/`、`work/kit/package_guide.md` |
| check | 智能体（角色 `check`） | 核对卡片里的疑点（数值疑点用小原型算）、读种子论文、查重、选至少 3 个有出处的算例；结论为 `go` / `go_with_changes` / `stop` | `design.md`、`lit/survey.md` |
| build | 智能体（角色 `build`） | 建评测器、算例、基线、合同、路线卡、题面 | `contract.json`、`routes.json`、`problem.md`、`eval/`、`baseline/solution/` |
| attack | 智能体（角色 `attack`，没参与建题） | 核模型、核基线、提交钻空子的解、看指标是否真在度量贡献、看基线之上有没有超过噪声的空间；有问题直接修 | `design.md` 追加一节 |
| audit | 编排器 | 写入自己负责的字段，重算 `eval/HASHES.json`，按 kind `problem` 检查，给基线解评分并与合同比对；不过就让建题智能体修一次，再不过即失败 | — |
| gate `contract` | 用户 | 看白话合同后选 `approve` / `revise` / `stop` | `.arkit/gates/…` |
| freeze | 编排器 | 删掉智能体的回复文件和字节码，重算哈希表，把全包哈希写进 `contract.json` 的 `package_sha256` | 冻结的题目包 |

开工检查的结论是 `stop` 时，本步以 `stopped` 结束，依据在 `problems/<pid>/design.md`。

## 2. 合同确认（关口 `contract`）

关口 `contract`、`contract.r1` 都写在能力卡片里，计划检查时会列出。`arkit next` 会用白话列出：问题本质、主指标与方向、基线各层的值与失败方式、放宽层级、预算、路线、攻击者结论与遗留问题、风险。

- `arkit decide <gate> approve`：冻结，下一步可以开赛。
- `arkit decide <gate> revise --note "要改什么"`：建题智能体按意见修改，攻击者再攻击一遍，编排器再检查一遍，然后再确认一次
  （关口 `contract.r1`，只有 `approve` / `stop`）。修改只回环这一次。没写 `--note` 会停下来提示补写。
- `arkit decide <gate> stop`：放弃；题目包留在原处，没有冻结。

攻击者认为还不能开赛时，关口里没有 `approve` 选项。自动确认（`gates.auto`）只会选同意：攻击者说不能开赛时，自动模式把攻击者的遗留问题当作修改意见走一次修改回环；
修改后攻击者仍说不能开赛，本步以 `not_ready` 失败。

## 3. 编排器负责的字段

智能体写了也会被覆盖：

- `contract.pid`、`contract.quest_id`（= 参数 `pid`）；`card_id`、`title` 缺省取卡片的。
- `contract.budget`：除 `good_enough` 外全部来自本步参数（`rounds_max` 等 8 项），并写入 `models.route.tier`、`models.reviewer.tier` 和 token 折算口径。
  其中 `tokens_per_problem` 是竞赛那一步（`solve`）的有效 token 上限：取本步参数 `tokens_per_problem`（缺省 8,000,000），
  但不超过计划的总预算（计划文件的 `budget.tokens_max`，或 `arkit.toml [budget] tokens_max`）；`tokens_per_round` 同样不超过它。
  两个数的来历记在 `budget.tokens_per_problem_basis`，合同确认关口的【预算】一行会写明这个上限来自哪里、有没有被计划总预算封顶。
  计划总预算管的是整个计划所有步骤的合计，两个上限谁先到谁先生效。
  智能体没给 `good_enough.rel_improvement` 时用参数 `good_enough_rel`。
- `contract.baseline.solution`：各层基线解目录（由实际存在的 `baseline/solution/`、`baseline/solution_t<k>/` 得出）。
- `routes.json`：删掉任何 `model` 字段（包里只有档位，没有模型名），缺档位的路线用参数 `route_tier`。
- `eval/HASHES.json` 和 `contract.package_sha256`：都由编排器重算，智能体写的不算数。

## 4. 题目包里有什么

完整规范是 `src/arkit/caps/build/data/package_guide.md`（建题时拷给智能体看的同一份）。要点：

| 文件 | 内容 |
|---|---|
| `contract.json` | `essence_zh`（不可改的问题本质）、`objective`（`metric`、`better`、`noise`、`score_cmd`、可选 `finalize_check`）、`tiers`、`baseline`（`route`、`per_tier`、`failure_mode`）、`budget`、`risk`、`package_sha256` |
| `routes.json` | 至少 3 条方向确实不同的路线：改进基线（`baseline`）、领域内方法（`domain`）、跨领域方法（`cross`）；参数 `twin_route` 另加一条与 R0 同卡、只换档位的对照路线 |
| `problem.md` | 题面，不超过 6 KB（路线每轮都读）；可用路径记号 `__PY__` `__PKG__` `__ROUTE__` |
| `eval/score.py` | 冻结评测器：`score.py --tier <k> --solution <目录> --out <文件>`，先核哈希，只读数据文件，自己重算，输出 `primary.value` 和 `hash_ok` |
| `baseline/solution/` | 基线解，与路线提交的格式相同；编排器靠它复评基线 |
| `design.md`、`lit/` | 设计说明（含建题和攻击后各改了什么）、文献综述 |
| `work/` | 草稿区，不进哈希，不发给路线 |

检查一个题目包：`arkit check problem problems/<pid>`。

## 5. 领域相关的句子

提示词里与领域有关的几句话（模型怎么核、算例之间应有何差别、文献检索范围、评测器可用的库）有通用缺省值；领域包可以在 `domain/slots.json`
里用同名键覆盖（键见 `cap.py` 的 `SLOT_DEFAULTS`）。`domain/domain.md` 的第一行正文用作领域的一句话说明，`domain/journals.json` 的期刊名写进提示词。

## 6. 做不到的

- 不保证题目有新意：查重靠智能体联网检索，可能漏掉没有公开全文的论文。
- 只能给能用程序打分的问题建题。
- 基线“按原文实现”由智能体完成，攻击者只复核一遍。
- 通过攻击不等于评测器没有漏洞；竞赛里仍靠编排器独立复评把关（见 [solve.md](solve.md) 第 3 节）。
- token 花费没有实测数字；时间 3–6 小时来自源系统一道题的文件时间戳。

## 7. 离线运行

`mock.py` 不联网、不起进程：按同样的步骤写出一个完整的小题目包（直线拟合，两个算例层），评测器是真的，基线是真算出来的，
并在合同的 `mock.solutions` 里放两份逐轮变好的答案，供 mock 竞赛使用。`arkit selftest` 用它跑通 build → solve → finalize → write。
