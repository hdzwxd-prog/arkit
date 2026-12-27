# examples — 玩具项目、离线自检与真实演示 (`arkit selftest`, `arkit demo`)

本模块回答两个问题：装好之后整条链路通不通（`selftest`，不联网、不登录、不要 LaTeX，两分钟内）；
换上真实智能体跑一次最小的要花多少 token 和时间（`demo`）。两条命令用的是同一个自带的玩具项目。只用标准库。

## 玩具题

在单位正方形 [0,1]×[0,1] 里放 12 个点，使任意两点间的最小距离尽量大。与任何专业领域无关，评分是纯算术，毫秒级，完全确定。

| tier | 点数 | 基线（网格摆放） | 参考值（不构成约束） |
|---|---|---|---|
| 0（主） | 12 | 1/3 ≈ 0.3333 | √34/15 ≈ 0.3887 |
| 1 | 7 | 0.5 | 4−2√3 ≈ 0.5359 |

基线故意留了余量：错排三行的摆法就能到参考值，高出基线约 17%，远大于噪声（1e-6）。分数只在同一 tier 内比较。

答案格式：解目录下一个 `points.json`，内容 `{"points": [[x, y], ...]}`，点数必须恰好等于该 tier 的点数，
坐标是 [0,1] 内的有限数。文件缺失、点数不对、越界、非数值一律记惩罚分 0，原因写进 `input_errors`。

项目布局（`src/arkit/examples/toy/`）：

```
domain/domain.md           领域简介（无范文）
domain/journals.json       一个虚构期刊 TOYJ，用通用模板
cards/toy.json             题目卡片
problems/toy/
  contract.json            合同：指标、tier、基线、预算（2 轮、每轮 8 分钟、各角色用 cheap 档）、包哈希
  routes.json              两条路线：R0 数值优化，R1 错排构造
  problem.md               题面
  eval/score.py            评分器（带哈希闸）
  eval/HASHES.json         评分代码与基线的哈希
  eval/baseline_t0|t1/     各 tier 的基线解；baseline/solution/ 是 tier 0 基线的副本
  eval/make_baseline.py make_hashes.py verify_package.py   维护用
  lit/                     简短调研与卡片副本
sources/toy_note.txt       一篇自写的两页短文（带页码标记），离线自检里当作 repro 要复现的“论文”
```

合同里的 `mock.solutions` 只给 mock 智能体用：每轮一份真实可评分的答案（第二轮比第一轮好），所以离线竞赛的分数是评分器实算的，
能看到超过基线的改进；真实智能体不读这个字段。

评分命令（合同里的 `objective.score_cmd` 就是这一条）：

```
python -I problems/toy/eval/score.py --tier 0 --solution <解目录> --out <结果.json>
```

评分器的几条规矩，都有测试：

- 先核对 `HASHES.json`。评分代码或基线被改过，输出 `hash_ok: false`、`primary.value: null`，退出码 2，不给分。
  哈希按 LF 行尾计算，Windows 检出成 CRLF 不会误报。
- 只从源码导入自己的模块，不认 `__pycache__` 里的字节码。
- 只有用 `python -I` 运行时 `isolation` 才是 `"I"`，否则是 `"E"`，下游据此判断这次评分是否可信。
- 同样的输入给出逐字节相同的输出。

改了包里任何文件之后运行 `python eval/make_hashes.py` 重算哈希；`python eval/verify_package.py --pkg . --contract contract.json`
检查包是否与合同一致。

## `arkit selftest`

```
arkit selftest [--keep] [--interrupt] [--timeout 秒]
```

做的事：

1. 在系统临时目录建一个项目，拷入玩具项目，`arkit.toml` 里所有角色都指向 mock 命令行。
2. 核对玩具题：哈希闸通过，各 tier 基线复评后与合同一致；项目里已有的输入逐个过 `arkit.artifacts.check`。
3. 生成计划 build → solve → finalize → write（各步的输入按卡片声明的产物类型接到上一步的输出），所有闸门写进 `auto_gates`；
   依次 `arkit plan check`、`arkit plan approve --allow-auto-gates`、`arkit run <计划> --foreground`。
   （`auto_gates` 让运行不问人就取第一个选项，所以批准时必须带这个开关；自检用的是模拟智能体，没有东西可问。）
4. 每一步的每个输出都过 `arkit.artifacts.check`。
5. 已安装的其余能力（domain、lit、ideate、repro）各自单独成一个计划，同样走一遍；所需输入玩具项目提供不了的打印 `skip`，不算失败。

自检不编译 PDF：它给子进程设 `ARKIT_LATEX_ENGINE=none`（你自己设了这个变量就用你的），所以有没有装 LaTeX 结论都一样，
write 步交付的是 `final/paper.tex` 和 `final/BUILD_SKIPPED`。要验证 LaTeX 用 `arkit latex selftest`。

每一步打印一行，最后一行是 `selftest: ok` 或 `selftest: FAILED <哪一步>`，退出码 0 或 1。

- `--keep`：成功后也保留临时项目。失败时总是保留，并打印路径。
- `--interrupt`：额外验证断点续跑。先启动运行，等第二步开始后杀掉整棵进程树，再重新运行同一个计划，必须跑到结束、全部产物通过检查。
- `--timeout`：总时限，默认 120 秒；超时会杀掉进程树并报 `FAILED run <计划>`。

build 步骤写到 `problems/toyb`，不覆盖自带的 `problems/toy`。闸门名在 `auto_gates` 里同时写了 `<闸门>`、`<步骤>.<闸门>`、
`<能力>.<闸门>` 三种写法，另加 `budget` 和 `*`。

## `arkit demo`

```
arkit demo [--agent 配置名] [--full] [--dir 目录] [--routes 1|2] [--rounds N] [--timeout-min 分钟] [--tokens-max N]
```

用真实智能体跑玩具题，规模压到最小：默认只跑 solve，一条路线、两轮。`--full` 再加 finalize 和 write
（内容轮、润色轮各 1 轮；出 PDF 需要本机有 LaTeX）。结束时打印各 tier 分数、实测 token（输入、输出、缓存读写）和用时。

- `--agent`：当前项目 `arkit.toml` 里的智能体配置名，或直接写 `claude`、`codex`、`agy` 用内置默认。
  不论配置里怎么写，strong、standard、cheap 三档一律换成该配置的 cheap 档，所以花费有上限。`--agent mock` 可以不花钱先走一遍流程。
- `--dir`：演示项目放在哪个空目录；缺省是系统临时目录。演示项目不会自动删除，结果都在里面。
- `--timeout-min`：默认 60 分钟，`--full` 时 240 分钟。
- `--tokens-max`：写进计划的 `budget.tokens_max`。缺省是 300 万，`--full` 时 2000 万；用到这个数运行就停下来等你决定
  （演示里能力自己的闸门自动取第一个选项，token 上限这一道不自动）。0 表示不设上限，这时 `arkit plan check` 会因为
  “花费没有实测数字又没有上限”而不放行，只对 `--agent mock` 有意义。

需要先自己登录好对应的命令行；`arkit doctor` 可以检查。

## 不经过 `arkit` 入口直接运行

```
python -m arkit.examples.cli selftest
python -m arkit.examples.cli demo --agent mock
```

## 测试

`tests/test_selftest.py`：评分器（基线分、余量、确定性、畸形答案、四种篡改、CRLF、伪造字节码、清单不过期）；
用一个假的 `arkit` 命令驱动 selftest 和 demo（通过、打断后续跑、运行失败、产物检查失败、缺能力、超时）；
整套能力都装好时再对真实的 kit 跑一遍 selftest（缺任何一块就跳过）。
