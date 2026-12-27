<p align="center">
  <a href="https://hdzwxd-prog.github.io/arkit/"><img src="docs/assets/banner.svg" alt="arkit：把能打分的研究问题，交给智能体做到论文初稿" width="100%"></a>
</p>

<p align="center">
  <a href="https://hdzwxd-prog.github.io/arkit/"><b>项目主页</b></a> ·
  <a href="docs/GUIDE_FOR_USERS.md"><b>用户指南</b></a> ·
  <a href="INSTALL.md"><b>安装</b></a> ·
  <a href="docs/caps/"><b>能力说明</b></a> ·
  <a href="docs/SPEC.md"><b>接口规范</b></a>
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-2440d6">
  <img alt="核心零依赖" src="https://img.shields.io/badge/核心依赖-0-2440d6">
  <img alt="支持 Claude Code、Codex、Antigravity" src="https://img.shields.io/badge/智能体-Claude%20Code%20·%20Codex%20·%20Antigravity-ff5338">
  <a href="LICENSE.md"><img alt="许可：非商用" src="https://img.shields.io/badge/许可-PolyForm%20非商用-ffc533"></a>
</p>

# arkit 自动科研工具包（AutoResearch Kit）

arkit 让你已经在用的智能体命令行工具（Claude Code、Codex、Antigravity）替你跑完一段很长的科研流程：
选题、把题目做成可以程序打分的"题目包"、多条技术路线并行求解、定稿核查、按目标期刊的格式写成论文，
以及复现已有论文、建文献库。你用自然语言和智能体对话；智能体负责问清需求、排计划、报预算、
在关键处停下来让你决定；真正干活的是 arkit 在后台启动的一批"工作智能体"。

> **In English.** arkit lets the agent CLI you already use run a long research workflow in the background: pick a topic,
> turn it into a program-scored problem, race several solution routes, verify, and draft a paper. Every score comes from
> an independent re-run, and nothing that costs money starts without your approval. So far it has been tested in one
> field only (aerospace guidance and control). The documentation is in Chinese; noncommercial use only.

## 一句话安装

在你的智能体 CLI 里说：

```text
把 https://github.com/hdzwxd-prog/arkit 克隆下来，按里面的 INSTALL.md 装好，然后带我开始。
```

已经下载好的话，在这个目录里打开智能体，说"请按 INSTALL.md 把这个工具包装好，然后带我开始"。
之后的事都通过对话完成，你不需要记任何命令。对话大概是什么样，见 [docs/GUIDE_FOR_USERS.md](docs/GUIDE_FOR_USERS.md)。

## 它怎么跑

```mermaid
flowchart LR
  D["建领域包<br/>domain"] --> I["选题<br/>ideate"] -->|你挑一张| B["建题目包<br/>build"] -->|你确认合同| S["多路线求解<br/>solve"] --> F["定稿核查<br/>finalize"] --> W["论文写作<br/>write<br/>（你确认大纲）"]
  L["文献库<br/>lit"] -.-> I
  D -.期刊写法.-> W
  R["论文复现<br/>repro"] -.经验.-> K[("领域知识库")]
  classDef you fill:#ffc533,stroke:#ffc533,color:#12162b
  classDef run fill:#2440d6,stroke:#2440d6,color:#ffffff
  classDef side fill:#8fe0cf,stroke:#8fe0cf,color:#12162b
  class I,B,W you
  class D,S,F run
  class L,R,K side
```

- **路线不写死。** 图里只是最长的一种走法。智能体读完能力说明，和你商量出一份计划，你同意了才开跑。
- **成绩不由做题的人报。** 求解分数只认编排器用可信副本独立复评的结果，评分文件被改过就作废。
- **断了能接着跑。** 流程在后台运行，关掉窗口也不影响；做完的步骤不会再花一遍钱。

## 它能做什么

装好后以 `arkit caps` 的输出为准（那是从代码里读出来的，不会过时）。当前自带八项能力：

| 能力 | 做什么 | 你要提供什么 |
|---|---|---|
| 领域包构建 `domain` | 从你给的范文 PDF 里量出目标期刊的写作特征 | 每本期刊至少 5 篇、建议 30–50 篇已发表论文的 PDF |
| 文献库 `lit` | 按期刊抓取开放的论文元数据与摘要，标出本领域论文 | 期刊清单 |
| 选题 `ideate` | 对一个方向查近年顶刊工作，给出若干张选题卡 | 研究方向 |
| 建题目包 `build` | 把选题卡变成"问题合同 + 程序评分器 + 基线" | 一张选题卡（可以自己写） |
| 多路线求解 `solve` | 多条路线并行求解，只认独立复评的分数 | 题目包 |
| 定稿核查 `finalize` | 程序重评、核对数字，给出可引用的结果 | 求解结果 |
| 写作工作室 `write` | 按目标期刊格式写成论文（LaTeX） | 结果目录、领域包 |
| 论文复现 `repro` | 预注册目标后在时间盒内复现一篇论文的数值结果 | 论文 PDF |

能力可以单独用，也可以串起来。每项能力的输入、产出、做不到的事、实测成本，都写在它的卡片里。

## 老实话：它的局限

请在决定用之前读完这一节。

- **只在一个领域验证过。** 全部实测都来自航空航天的制导、导航与控制（GNC）。其他领域能不能用、效果如何，
  没有证据。领域知识不在核心代码里，而在你项目里的"领域包"中，这部分需要你自己花时间填。
- **写出来的论文，盲评分数低于已发表论文。** 在上述领域里，把系统产出的论文和同刊已发表论文混在一起
  盲评，系统产出的排在已发表论文之下。它是一个能把完整初稿和可复核的数值结果做出来的助手，
  不是能替你发表论文的作者。
- **只适合"结果能用程序打分"的问题。** 求解环节靠一个冻结的评分程序决定谁更好。需要做实验、
  需要人来判断好坏、或者拿不到数据的课题，它不适合；智能体应当直接告诉你不适合，而不是硬做。
- **它会出错。** 文献可能引错、推导可能有漏洞、"创新点"可能已经有人做过。系统内有交叉审查和程序复评，
  能挡住一部分，挡不住全部。所有结论在使用前都要由你这个内行核对。
- **花费不小，而且估不准。** 一次完整的"求解 + 写作"是几百万到上千万 token、数小时到一两天的量级。
  计划检查会给出一个范围，这个范围来自一个领域里很少几次实测，只能当参考。你可以设 token 上限，
  到了上限系统会停下来问你。
- **没有 LaTeX 就没有 PDF。** 只会得到 `.tex` 源文件和图表。
- **智能体 CLI 会变。** 这些工具的命令行参数、登录方式和额度规则由各自的厂商决定，升级后可能需要
  重新运行 `arkit doctor` 检查。无人值守地使用它们是否符合你的订阅条款，请自己确认。

## 隐私与安全

- 运行期间，工作智能体会在**你的项目目录里无人值守地执行 shell 命令、读写文件、访问网络**，
  用的是**你本机已经登录的智能体 CLI 账号和额度**。请只在一个专门的、你愿意整个交给它的目录里运行，
  不要把密钥、病人数据、未公开的合同等放进去。
- arkit 自己没有密钥，也不向你要密钥，不上传任何东西。但你项目里的内容（题目、笔记、你放进去的 PDF
  的文字）会随提示词发给你所用的智能体服务商，受你和他们之间的条款约束。
- 文献库只访问公开的学术元数据服务。
- 没有你的明确同意，任何花钱的步骤都不会开始：计划要先通过检查，再由你确认，确认的原话会被记录下来；
  计划改过之后必须重新确认。
- 想停就停：对智能体说"停下"，或者运行 `arkit stop`。已经完成的部分保留，之后可以从断点继续。

## 需要什么

- Python 3.11 或更新；Windows、macOS、Linux 都可以。核心只用标准库。
- 至少一个已经登录的智能体 CLI：Claude Code、Codex 或 Antigravity。
- 可选：LaTeX（要 PDF 时）；`pymupdf`、`numpy`、`matplotlib`（读 PDF、画图时，安装时自动带上）。

## 自己动手装（不通过智能体）

```
python -m venv .venv
.venv/bin/python -m pip install ".[all]"      # Windows: .venv\Scripts\python.exe
.venv/bin/python -m arkit doctor              # 检查环境
.venv/bin/python -m arkit selftest            # 离线自检，约一分钟，不花钱
.venv/bin/python -m arkit init 我的项目        # 建项目，然后在该目录里打开你的智能体 CLI
```

细节和各种装不上的情况见 [INSTALL.md](INSTALL.md)。

## 目录里有什么

| 位置 | 内容 |
|---|---|
| `INSTALL.md` | 给负责安装的智能体看的步骤 |
| `docs/GUIDE_FOR_USERS.md` | 给你看的：对话会怎么进行，一个完整例子 |
| `docs/FORMATS.md` | 所有文件格式的索引 |
| `docs/SPEC.md`、`docs/caps/` | 接口规范与各项能力的说明（改代码的人看） |
| `src/arkit/` | 代码；`src/arkit/project/guide.md` 是每个项目里那份"智能体指南"的原文 |
| `domains/` | 现成的领域包示例（目前只有 GNC），可用 `arkit init --domain` 带入 |
| `tests/` | 测试，全部离线 |
| `LICENSE.md` | 许可证：PolyForm Noncommercial 1.0.0 |
| `LICENSE-NOTE.md` | 许可说明与第三方内容 |

## 许可

[PolyForm Noncommercial 1.0.0](LICENSE.md)：可以自由使用、修改和再分发，用于科研、教学等非商业目的；**禁止商用**，商用请联系作者另行授权。
