# solve — 多路线求解（路线竞赛）

对一个题目包并行跑若干条研究路线。每条路线每一轮是一个全新的智能体会话；编排器在每轮之后检查交付物、独立复评、按规则决定这条路线是否继续。
输入是题目包（kind `problem`，`problems/<pid>/`），输出是竞赛目录（kind `race`，`runs/<pid>/`）。只用标准库。

```
arkit run <plan>          # 计划里的一步：{"id": "s2", "cap": "solve", "inputs": {"problem": {"from": "s1.problem"}}}
```

中断（Ctrl-C、断电、额度用尽、暂停）后再次运行同一个计划即可接着跑：完成的轮不重跑，正在跑的那一轮按同一个键重新要结果。

## 1. 题目包里读什么

| 文件 | 用途 |
|---|---|
| `contract.json` | `objective.better`（`lower` / `higher`）、`objective.noise`、`tiers`、`baseline.per_tier`、`budget`、可选 `paradigm`（`P1` / `P2`）、`second_axis`、`prompt_slots`、`pkg_include` |
| `routes.json` | `{"routes": [{"rid", "title_zh", "kind", "guidance", "card_zh", "engine"?}]}` |
| `problem.md` | 题面，原样放进提示词；可以用路径记号 `__PY__` `__PKG__` `__ROUTE__` `__PID__` |
| `eval/score.py`、`eval/HASHES.json` | 冻结评测器及其指纹表 |
| `eval/bound_check.py` | 可选，第二轴（下界 / 证明核对），只对已被接受的最好解运行 |
| 基线解 | 可选。每一层用自己的基线解：`contract.baseline.solution`（`{"层": "包内相对路径"}`）指定的目录，否则 `baseline/solution/`（只属于第一层）、`baseline/solution_t<k>/`、`eval/baseline_t<k>/`，与题目包检查（`arkit.artifacts.problem.baseline_solutions`）同一套规则。有就重新评分；这一层没有自己的基线解，就抄合同里 `baseline.per_tier` 的值并注明，不会拿别的层的解来评 |

路线字段：`kind` 为 `cross` 或 `new` 的路线多得 `budget.new_route_bonus_rounds` 轮；`guidance` 取 `strong` / `weak` / `none`（缺省 `none`）；
`engine` 是 `arkit.toml` 里的智能体配置名，不写就用 `[roles]` 里 `solve.route` 的配置。同一题里给两条路线写不同的 `engine`，就是“引擎对照”。

评测器约定：`score.py --tier <k> --solution <目录> --out <文件>`，输出 JSON 至少有 `primary.value`（有限数）、`hash_ok`（布尔，评测器自检指纹）和 `isolation`（在 `python -I` 下运行时为 `"I"`）。

预算（`contract.budget`，缺省值）：`rounds_max` 6、`new_route_bonus_rounds` 2、`round_minutes` 35、`tokens_per_round` 400000、
`tokens_per_problem` 8000000、`checkpoint_every` 2、`stall_rounds` 2、`max_parallel` 4。计划参数非 0 时盖过合同（见第 6 节）。

## 2. 每一轮做什么

1. **同步题目包拷贝**。路线读的是 `runs/<pid>/_pkg/`（只读拷贝），不是 `problems/<pid>/`。每轮开始前和每次复评前都把它和可信源逐文件比对，
   被改过的还原并记进 `tamper.jsonl`。
2. **拼提示词**，稳定的在前、变化的在后（命中提示词缓存）：通用规则 → 引导方式（P1 / P2 题再加范式段）→ `problem.md` → 路线卡 → 本轮动态信息
   （第几轮、时间盒、编排器复评的当前最好分、上一轮交付缺什么、检查点反馈在哪）。原文存 `prompts/<rid>_r<n>.md`。
3. **开一个新会话**（`run.agent`，角色 `route`，键 `<rid>.r<n>`，工作目录 `routes/<rid>/`，时间盒 `round_minutes` + 10 分钟）。
   会话记忆不跨轮，接续全靠路线目录里的文件。
4. **检查交付**：`STATE.md` 本轮有改动；`journal.jsonl` 有本轮记录且 `status` 合法；`claims.json`、`patches.json` 是数组；
   `best/solution/` 非空。强引导路线另查：有结构卡 `work/structure_r<n>.md`；新增补丁时 `STATE.md` 里有“失败机制”一节
   （英文项目写 “Failure mechanism”，两种写法都认）。缺的项在下一轮提示词里点名。
5. **独立复评**（第 3 节），写分数文件。
6. **检查点评审**（只对 `guidance: strong`，每 `checkpoint_every` 轮）：角色 `reviewer`、只读，回复一段意见，由编排器存成
   `routes/<rid>/review_r<n>.md`，下一轮提示词指给路线看。评审花的 token 计入整题预算。
7. **判停**（第 4 节）。

会话失败（超时、被杀、报错）不等于这一轮作废：交付照查、解照评。连续两轮会话失败的路线停止（原因写在 `state.json`）。
额度用尽时引擎抛出暂停，这一轮不计数，恢复后重跑同一轮。

不是路线的错、也不是终局的失败，本步立即失败、这一轮不计数，排除原因后再运行同一个计划从同一轮接着跑：
CLI 没登录或登录过期（`auth`）、工具权限被拒（`denied`）、CLI 自身的花费上限（`budget`）、连续的网络或服务端错误（`transient`）。
模型拒绝任务（`refused`）是终局：这条路线立即停止，不重试、不换模型，其他路线照常。

所有路线都停了却没有任何一条拿到复评分时，本步失败而不是完成（下游没有东西可定稿）；因会话失败而停的路线会被重新打开，
再次运行同一个计划就是它们的第二次机会。

## 3. 分数只认编排器复评的

路线自己报的分数从不采用，只用来对比：自报和复评相差超过噪声时记 `self_report_mismatch`。复评的做法：

- 开赛时给可信源（`problems/<pid>/` 里评测要用的文件）记一次指纹，存在本次运行的步骤结果里。之后可信源变了，立即停赛报错，等人处理。
- 开赛时把合同（`contract.json` 里除 `budget` 以外的全部内容）和每条路线在 `routes.json` 里的整条记录封存到步骤目录
  `.arkit/plans/<计划>/steps/<步骤>/solve_seal.json`。竞赛全程用封存的那一份，不用文件里现在写的：目标方向、噪声、分层、基线、
  别的路线的路线卡在赛中被改，改动不生效，记 `DRIFT` 并停赛（`control.json` 写 `pause`）；不恢复原样就续跑会被拒绝。
  赛中只允许改 `contract.budget`（立即生效）和增删整条路线（下次启动生效），每次都记一行 `ACCEPT`。`design.md`、`lit/` 是阅读材料，改动只记日志。
- 每次复评新建一个临时目录，从可信源解包评测器，再把路线的 `best/solution/` 拷进去；路线正在用的目录不参与。
- 用参数列表（不经 shell）启动 `python -I -B -X utf8 eval/score.py ...`，只给最小环境变量，有时限，超时杀整个进程树。
- 只有输出里 `hash_ok` 严格为 `true`、`isolation` 为 `"I"`、`primary.value` 是有限数（不是 NaN、不是无穷）才接受；
  规则只有一份（`arkit.artifacts.race.accepted`），与题目包检查用的相同。
- 题目包带 `eval/bound_check.py` 时，对新的最好解再跑一次，结果存 `scores/bc_t<k>_<rid>.json`。

写出的文件：

```
runs/<pid>/scores/score_t<k>_<rid>.json       这条路线在第 k 层被接受的最好一次复评（评测器输出原样 + "_orch" 说明）
runs/<pid>/scores/score_t<k>_baseline.json    基线："_orch.source" 为 "rescored"（重新评过）或 "contract"（抄合同，未重评）
runs/<pid>/scores/solutions/t<k>_<rid>/       被接受的那份解的快照
runs/<pid>/scores/rescoring.jsonl             每一次复评一行，含被拒绝的和原因
runs/<pid>/scores/index.json                  各路线各层最好分一览
runs/<pid>/routes/<rid>/best/score_orch.json  给路线看的“编排器认的当前最好分”
```

`scores/` 下每个 `score_t*` / `bc_t*` 文件写出时，编排器在步骤目录里留一份副本并把 sha256 记进 `solve_seal.json`。每次启动和收尾时
对一遍：被改或被删的从副本还原，不是编排器写的评分文件移到 `scores/_foreign/`，都记 `TAMPER` 和 `tamper.jsonl`。

**这层保护的边界**：路线智能体和编排器是同一台机器上的同一个用户，路线有完整读写权限。这里做到的是“每次从可信源新解包 + 检出改动 + 不信自报”，
不是沙箱。被发现并停赛的改动：`problems/<pid>/` 里评测要用的文件、合同里除预算外的内容、已有路线的记录；被发现并还原的：`_pkg/` 拷贝、
`scores/` 下的评分文件。**没有防住的**：`contract.budget`（谁改都生效，只留日志）、`state.json`、`control.json`、`scores/solutions/` 快照
（改了会让竞赛产物检查不通过，但不会被还原），以及步骤目录里的封存本身——它和路线同属一个用户，只是不在路线该去的地方。
需要更强隔离时把 `problems/` 和 `.arkit/` 放到路线用户写不到的位置。

复评设施自己坏了（评测器超时、起不来）和“解不合格”分开处理：前者在 `control.json` 里写 `pause` 并停开新轮，不把路线记成失败。

## 4. 停止规则

每条路线：

- 路线在 `journal.jsonl` 里把本轮 `status` 写成 `done`；
- 到达轮数上限（`rounds_max`，`cross` / `new` 路线加奖励轮）；
- 连续 `stall_rounds` 轮没有超过噪声 `objective.noise` 的改进。合同写了 `second_axis.counts_as_progress` 时，第二轴有进展也算改进。

整题：

- 有效 token（输入 + 写缓存 + 0.1 × 读缓存 + 输出，含评审）达到 `tokens_per_problem`。这是轮后判断的软上限：正在跑的轮会跑完；
- `budget.good_enough`（`{"rel_improvement", "plateau_route_rounds"}`）：第 0 层最好复评分相对基线的改进达到 `rel_improvement`，且最近 `plateau_route_rounds` 个已完成的路线轮没有再把它提高超过噪声。

不淘汰路线，也不在路线之间调预算。

## 5. 运行中控制：`runs/<pid>/control.json`

随时手改，下一个检查间隔生效：

```json
{"pause": true, "pause_why": "...", "hold": {"B": true}, "hold_engine": {"second": true}, "max_parallel": 2}
```

`pause` 不再开新轮（在跑的跑完），本步以“暂停”退出；`hold` 暂停单条路线；`hold_engine` 暂停用某个智能体配置的全部路线；`max_parallel` 改并发。
去掉 `pause` 后重新 `arkit run` 即继续。`hold` 和 `hold_engine` 也可以写成名字列表（`"hold": ["B"]`）。
写错类型的键被忽略并在 `race.log` 里记一行 `CONTROL`，整个文件不是合法 JSON 对象时同样只记一行，竞赛不会因此中断。

## 6. 参数

| 参数 | 缺省 | 含义 |
|---|---|---|
| `rounds_max` / `max_parallel` / `tokens_max` / `round_minutes` | 0 | 0 = 用合同里的值 |
| `python` | 空 | 路线和复评用的解释器；空 = 运行 arkit 的那个 |
| `score_timeout_s` | 1800 | 一次复评的时限 |
| `bound_timeout_s` | 3600 | `bound_check.py` 的时限 |
| `judge_parallel` | 2 | 同时进行的复评数 |
| `tick_s` | 5 | 等空位和读 `control.json` 的间隔 |

## 7. 竞赛目录

```
runs/<pid>/
  state.json            每条路线的状态、轮数、历史分、停止原因；整题是否结束
  control.json          第 5 节
  race.log              编排器日志
  tokens.jsonl          每个会话一行：四类 token、分钟数、轨迹大小
  tokens_summary.json   按路线汇总
  tamper.jsonl          只在检出改动时出现
  prompts/<rid>_r<n>.md         每轮提示词原文
  traj/<rid>/r<n>.jsonl         每个会话的事件日志拷贝（评审是 rev<n>.jsonl）
  routes/<rid>/                 路线工作目录：STATE.md journal.jsonl claims.json patches.json best/ review_r<n>.md
  _pkg/                         题目包只读拷贝
  scores/                       第 3 节
```

`arkit.artifacts.race.check(path)` 核对：

- `state.json` 里每条路线都是 `done`，各路线交付文件齐全；
- `state.json` 的 `_baseline` 里每一层都有 `score_t<k>_baseline.json`，分数与之相同；重新评过的基线必须是有效复评结果；
- 每个 `score_t<k>_<rid>.json` 都对应本场竞赛的一条路线和 `state.json` 里的一条复评记录（分数相同、`hash_ok` 为真、`isolation` 为 `I`、
  `scores/solutions/t<k>_<rid>/` 的内容摘要与记录相同）；多出来的评分文件不合格；至少有一条路线有分数；
- 在项目的步骤目录里找得到封存（`solve_seal.json`）时：`scores/` 下的评分文件必须逐个与封存的 sha256 相同，且题目包的合同
  （除预算）和各路线记录仍是开赛时的样子。`arkit.artifacts.race.contract_changes(path)` 单独返回后一项的差异，给之后还要读合同的步骤用。

竞赛目录被拷出项目后找不到封存，只做前三项。

## 8. 提示词里的领域信息

提示词模板在 `src/arkit/caps/solve/prompts/`，本身不含任何领域内容。领域信息从三处取，后者盖过前者：

1. `domain/domain.md` 的第一段正文 → “领域：……”一行；
2. `domain/slots.json`；
3. `contract.json` 的 `prompt_slots`。

可填的键：`domain_line`、`packages`（可用的软件包）、`metric_examples`、`proof_examples`（后两个只在 P1 范式段用到）。都不填也能跑。
并行计算那一段来自 `arkit.compute.rule_text(project)`，不要在模板里手写。回复语言取项目配置的 `language`。

每个路线目录里还会写 `CLAUDE.md` / `AGENTS.md` / `GEMINI.md`，告诉路线智能体：项目根目录那份给驾驶员看的说明不适用于它。

## 9. 离线跑通

`[roles] default = "mock"` 时不起任何进程、不联网：`mock.py` 替路线写出最小但合法的交付，并让玩具分数逐轮变好
（缺省从 5 每轮减 1；可在路线或合同的 `"mock"` 里指定 `values`、`lie`（谎报分数）、`tamper`（改评测器拷贝）、`done_at` 等）。
`tests/test_cap_solve.py` 和 `tests/test_cap_solve_engine.py` 用它验证：完整竞赛、中途中断后续跑、谎报分数不被采用、改评测器被检出并还原、
停滞停止、预算停止；伪造或改动评分文件被检出并还原、赛中改合同或别人的路线卡不生效并停赛、各层基线各用各的解、无穷大分数不被接受、
登录过期时本步失败且可续跑、没有任何分数的竞赛不算完成。

## 10. 没有做的

- 不验证证明：`claims.json` 只是待核清单，核查在 finalize。
- 没有跨题的总预算；没有路线淘汰和仲裁。
- 复评只在本机进行，不派到别的机器。
- 运行中新加进 `routes.json` 的路线，下次启动才开跑。
- 成本估计里的小时数是按轮数和时间盒推算的，不是逐题实测；token 数来自两道实测题。
