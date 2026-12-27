# ideate — 选题

对若干研究方向各出几张**选题卡**，最后停下来由你选哪张往下做。卡片只定义问题、不规定解法。
输出是 `cards/<card_id>.json`（kind `card`）；全部候选在 `cards/pool/<card_id>/`。只用标准库。

```
{"id": "s2", "cap": "ideate", "inputs": {"domain": {"path": "domain"}, "library": {"from": "s1.library"}},
 "params": {"directions": ["一句话描述的方向", "notes/my_material"], "cards_per_direction": 3}}
```

## 1. 流程

1. **方向**：参数 `directions`（每项一句话，或项目内一个文件 / 文件夹的相对路径，会拷给智能体当材料）；
   没给就取文献库 `topics.json` 里最多的 `n_directions` 个主题。
2. **每个方向一个智能体**（角色 scout，强档，需要联网）依次做三件事：
   - 找这个研究问题在 `year_from`–`year_to`（默认最近 3 年）发表于顶刊（`journals.json` 里 `tier` 为 `top` 的；不足 2 篇时才用 `second`）的 2–3 篇论文，逐篇用 DOI 或出版社页面核实；
   - 画“问题维度图”：通用维度（见下）+ 本方向专属维度、文献已覆盖的取值、还没人做的相邻变体；
   - 按配额写卡：约 40% 问题定义延拓（P1）、约 30% 一类问题的统一表述（P2），其余从保证升级（P5）、机理与极限（P6）、评价与基准（P7）里选。
   `stages: "three"` 把三件事分给三次调用（约多一倍 token，中间产物可单独检查）。
3. **脚本检查**每个方向的产出（字段、卡数、范式）；不合格让同一会话改一次，还不合格则这个方向记为失败，其他方向照常。
   失败记在该方向工作目录的 `FAILED.json`，删掉它再运行即可重试。
4. **核对引用**：每篇相关论文标上 `verified` 与 `check`：
   `library`（DOI 在项目文献库里且标题对得上）、`api`（脚本经 OpenAlex / Crossref 按 DOI 查到且标题对得上）、
   `agent`（只有智能体自己说核实过）、`unverified`（没有 DOI/URL 或没说怎么核实的）、`mismatch`（DOI 指向另一篇）、`not_found`（两个库都不认识这个 DOI）、`unchecked`（脚本去核了，但 Crossref 和 OpenAlex 都没有答复，如限流或断网）。
   后四种都算未核实，在一览里加粗标出，不会被悄悄删掉。脚本先问 Crossref 再问 OpenAlex，一个不答就问另一个；
   `unchecked` 时智能体自己的说法不算数，一览里会写有几篇，重跑本步骤时只对这些再试一次（已有答复的存在运行目录的 `verify_cache.json` 里，不重问）。
   `agent` 只出现在没让脚本联网核对的运行（`verify_api: false` 或 mock），以及只有 URL、没有 DOI 的论文。
5. **评审（可选）**：见第 3 节。
6. **闸门 `pick`**：用大白话列出每张卡（编号、范式、标题、核心问题、未核实篇数、评审结果），你选一张；选 `none` 则本步以失败结束。
   `pick_max > 1` 时还会问 `pick2`、`pick3`…（第一项是 `done`），多选的写成 `cards/<card_id>_2.json` 等。

## 2. 领域包里读什么

| 文件 | 内容 |
|---|---|
| `domain/domain.md` | 第一个一级标题当作领域名称；全文拷给智能体 |
| `domain/journals.json` | `tier: "top"`（默认）/ `"second"` 决定“顶刊”范围 |
| `domain/dims.json`（可选） | 通用维度表：`[{"id", "name_zh", "name_en", "meaning", "example_values", "applies_when"}]`。没有就用自带的中性默认表（12 个维度：对象、信息、约束、目标、不确定性、时间尺度、规模、保证等）。`build_dims: true` 会先让智能体为本领域生成一张 |
| `domain/ideate.json`（可选） | `{"domain_name": "", "excluded_topics": [], "swap_examples": "", "reader": ""}`：排除的主题、哪些改动只算“换皮”、卡片写给谁看 |

## 3. 评审：请先看这段

- 只有在 `arkit.toml` 的 `[roles]` 里把 `"ideate.judge"` 指到**另一种**智能体配置时才会评（`judge: "auto"`）；
  `judge: "on"` 强制评（同一智能体也评，结果里会注明不是独立评审）；`"off"` 不评。
  “另一种”按配置实际用的命令行工具和模型判断，不看配置名：两个名字不同、但工具和模型都相同的配置不算独立评审，`auto` 下不评并说明原因。
  有的批次评审失败时，一览里会写“几张卡里只评了几张”；全部失败时写“评审没有做成”，不会写成已评。
- 评审不联网，只看“证据包”（该方向找到的最新论文 + 卡片自己列的相关论文），给出查新等级（1–5，5 = 没有论文研究过）
  和三项分数（问题价值、难点真实、延拓自然），以及 keep / revise / reject。
- **这一步在来源系统的这版流程上从未端到端跑过**：提示词是移植来的，证据包的组装、批量调用和结果回填是新写的，
  只用 mock 智能体测过。分数没有经过人工标定，只适合排序，不要当作结论。

## 4. 卡片格式

必有 `card_id`、`title`、`core`。本能力还会写：`title_local`、`core_local`（项目语言）、`paradigm`、`paradigm_name`、`direction`、
`adjustable`（可放宽的设定）、`extension_axes`、`instances`、`why`、`difficulty`、`closest_diff`、`baseline_route`、`evidence`、`risk`、
`related_papers`（每篇带 `verified` / `check` / `note`）、`warnings`（脚本提示，如标题里出现了方法）、`judge`、`pool_id`、`source`。

**可以手写卡片**：自己建 `cards/<名字>.json`，写上 `{"card_id": "<名字>", "title": "...", "core": "..."}` 就能交给后面的能力，其余字段都可省。

## 5. 中断与继续

每个方向在自己的工作目录里留下 `out.json`；智能体调用、引用核对结果和你的选择都有记录。
中断后重跑同一计划：已做完的方向不重跑，已做的决定不重问。

## 6. 费用与局限

- GNC 实测：单智能体约 14 万 token / 方向；三步流程约 27 万 / 方向。评审没有实测数字。
- 新颖性只做到“没搜到已有工作”。来源系统里出现过“换皮”题（核心问题其实已发表）和把方法写进标题的题；
  本能力用提示词约束加脚本提示来减少，但不能杜绝，选卡前请看一眼“与最接近工作的差别”和未核实标记。
- 智能体不能联网时只能从文献库候选里选论文（`candidates.json`），查新能力明显下降。
- 真实智能体没有跑过本能力的移植版；以上流程只用 mock 智能体在真实引擎上验证过。
