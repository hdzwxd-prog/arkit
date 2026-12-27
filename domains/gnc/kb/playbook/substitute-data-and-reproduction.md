# 替代复现：私有数据/硬件的替代方案

> 出处说明：本卡“证据”“来源”“核验记录”里的 `repro/…`、`claude/…`、`codex/…`、`glm/…`、`grades…/…` 和“源项目收件箱”是源项目内部文件的标识，未随包分发、无法打开，只说明这条经验出自哪里；结论、适用条件和反例可以直接用。“计算节点”指实际跑计算的机器，“本地”指存放交付目录的地方；两者是同一处时，“同步回本地、两端 md5 一致”就是“原始输出留在交付目录里”。
>
> 航天 GNC 论文数值复现流程卡（轨道/姿态/制导/导航/飞控仿真与估计），不涉及任何模型训练。
> 范围：公开数据替代与下载快照冻结（日期+sha256）、合成数据替代真实实验、替代链路下结论的措辞边界、作者代码交叉核验但不加载成品结果。
> 来源：b0 收件箱 0101_2008_AA、0102_2017_TAES、0102_2020_TAES、0103_2020_TCST、0110_2015_AA、0111_2016_TAES、0113_2008_JGCD、0117_2020_AA、0121_2009_JGCD、0123_2017_TCST、0124_2023_AUT、0127_2021_AA、0130_2022_AUT、0134_2020_JGCD、0139_2012_AUT、0152_2020_AA、0154_2016_TAC、0159_2023_AA、0168_2018_AST、0204、0214、0229、0246、0270、0276、0304、0357、0389、0405、0569（kb-v0 首版）。
> 本卡只记方法，不含任何论文的目标数值。证据路径相对 源项目的 `repro/` 目录（未随包分发）。

## 1. 适用场景（怎么认出需要本卡的论文）

- 结果来自**飞行试验/实车/HIL/人在环/实验台**（Table 含"flight test""experimental""real data"），或依赖**私有遥测、SSN 雷达、历史目录、闭源演化模型、商用伪谱/自研求解器**。
- 依赖**公开但会变的在线数据**：CelesTrak SATCAT/GP、GCAT、SW-All、ILRS CPF、ICGEM 重力场、PDS 形状模型、figshare/Zenodo/机构仓库数据集。
- 有**作者公开代码/固件/模拟器/预训练权重**（GitHub、Paparazzi/PX4/ArduPilot 分支、竞赛基线），可做参数来源和交叉核验。
- 预注册目标里写了"替代复现最高 B""可能 failed"——仍要先探索可得性（§2.1），不能沿用悲观假设。

## 2. 标准做法

### 2.1 先判定可得性，并留证据

- **结论**：开工最早阶段完成全部下载；每次尝试（URL、返回码、时间、文件头）写进 `results/` 或 `sources/` 下的日志，README 只引用日志，不口述"403 拿不到"。
  适用：所有因数据/代码不可得而降级的论文。证据：claude/0123_2017_TCST（grades_b2/skeptic/0123_2017_TCST.json issues：未见原始访问日志）；codex/0204 README"公开资料"第 2 条保留失败记录；glm/0229 因"不可行理由与事实不符"被降级（grades/0229.md）。强度：已验证（3 篇）。反例：无。
- **结论**：计算节点下载返回 403/WAF 挑战/限速时，先换一个网络出口（例如自己的电脑）用普通请求试；成功则从那里下载、分段传到计算节点（中转处不留数据、不做计算，临时文件传完即删），落盘后核对 md5/大小。换了出口也被拦才判不可得。不得绕过 CAPTCHA/bot 检测（WAF challenge 属此类，直接判不可得并留日志）。
  适用：MB–GB 级公开数据集。证据：grades_b2/audit/0103_2020_TCST.json issues[0]（评审换一个网络出口就拿到 302 跳转并下载成功，判执行方未尽力）；claude/0357 README"数据与可复现性边界"（4 段并行管道、md5 通过）；claude/0127_2021_AA code/fetch.sh（临时分片、传后即删）。强度：已验证（2 篇）。反例：换了出口也限速时换官方镜像。
- **结论**：原始数据巨大时先查官网有无 processed/中间产物目录，能做子集就做子集，并写清子集边界。
  适用：射频录制、飞行日志、遥测等大型实测数据集。证据：claude/0229 code/fetch_texbat_processed.sh、codex/0229 raw/data_manifest.json（两方用官方 processed 产物做子集）。强度：单次观察（1 篇 2 方）。反例：确实未公开的子集如实记 failed，评审不扣。
- **结论**：只需大文件的一部分时按字节区间取：连续存储 HDF5 读头定偏移、只抓所需样本段写稀疏文件；单流慢用 `curl -r` 分段并行再拼接校验长度。
  适用：GB 级单文件、固定子集评估。证据：claude/0127_2021_AA code/inject.py；claude/0229 code/fetch_texbat_processed.sh（NP=6）；claude/0357 分段管道。强度：已验证（3 篇）。反例：chunked/压缩 HDF5 不能按偏移抓，改远程读或整文件下载。
- **结论**：计算节点取引文 PDF 常得到 HTML 拦截页，校验文件头 `%PDF` 后再用；一手来源付费墙取不到时改官方替代一手源（arXiv 版、竞赛官方榜单），台账标"引文（替代来源）"并写明哪句论断未逐字核实。
  证据：codex/0204 README；claude/0159_2023_AA README 参数台账与"未完成"段（评审接受但记为偏离）。强度：已验证（2 篇）。

### 2.2 公开数据替代与快照冻结

- **结论**：会更新的公开数据下载后立即冻结：放 `<工作目录>/data/<源>_<YYYYMMDD>/`，记录下载日期、命令/URL、字节数、sha256（写 `data_manifest.json`），后续所有脚本只读这份快照；复用前校验 sha256，缺失才下载。
  适用：SATCAT/GP/GCAT/SW-All/CPF/数据集/作者参数文件。证据：claude/0101_2008_AA README §0、§7（审计用同一 sha256 重算一致，grades_b2/audit/0101_2008_AA.json evidence 第 1 条）；codex/0246 sources/retrieval_final.json；codex/0229 raw/data_manifest.json 与 code/fetch_data.py；codex/0569 sources/aerosonde_parameters.py + README SHA256。强度：已验证（4 篇）。反例：无。
- **结论**：被引文献/作者仓库的源文件（参数 yaml、固件 .c/.xml、气动报告）复制进 `sources/`，记 commit、下载日期、sha256（`provenance.json`）；矢量 PDF 数字化同时记 PDF 的 sha256 与 path 索引。
  证据：codex/0405 sources/provenance.json（commit+日期+sha256 齐全）；codex/0569 README（作者参数文件快照 SHA256）；codex/0304 code/vector_digitize.py（结果 metrics 内写 `pdf_sha256`，README 未记）。强度：已验证（2 篇：0405、0569 记源文件来源；PDF 哈希仅 0304）。反例：codex/0214 只把引文 PDF 复制进 sources/、未记 sha256/日期，属不完整做法。
- **结论**：真值/参考的原始来源不可得时用公开的同源镜像或低一档替代，并量化其误差：用 ILRS CPF 作轨道真值时逐日拼接（10 点 Lagrange 插到统一网格），统计日界跳变与缺天，跳变/缺天异常的对象单独标注或剔除；形状模型 403 用同源公开网格，台账写分辨率差异，评级按预注册的替代上限。注意 CPF 是**预报星历**而非精密定轨产品，README 不要称"精密星历"。
  适用：定轨/预报真值、小天体形状、重力场。证据：claude/0102_2020_TAES code/prep_truth.py（`lagr(k=10)`、jumps 统计；grades_b2/audit 与 skeptic/0102_2020_TAES.json 均指出异常星应剔除或单独标注，skeptic 指出 CPF 为预报星历）；claude/0152_2020_AA README 参数台账第一行。强度：单次观察（各 1 篇，模式相同）。反例：CPF 只到米–数十米级，对厘米级问题不够；原文本就用 CPF 时，换镜像只是数据源替代，不算真值降档。
- **匿名可得的轨道类数据源**（单次观察，claude/0102_2020_TAES code/fetch_data.sh、prep_truth.py）：EDC `pub/slr/cpf_predicts/<年>/<星>/`（CPF）、ICGEM（EGM96 .gfc）。pymsis 的 `geomagnetic_activity=-1` 用真实 Ap/F10.7，空间天气文件由 pymsis 首次使用时联网下载缓存（非随包自带），计算节点离线时须预先放置并按 §2.2 快照冻结。CDDIS 需 Earthdata、space-track 需账户，默认视为不可用。
- **结论**：用"当前/最终根数"检验多年前事件时，长期漂移会混杂结论；同时报相对当前母体、线性漂移校正、短寿命子样本三种口径及对参考值的敏感性曲线，只当形态核对。
  证据：claude/0101_2008_AA code/extra_spread.py、results/extra_spread.json（两份评审认定只按原文参考值的判据只是形式满足）。强度：单次观察。反例：有事件时刻历史 TLE 时直接用。
- **结论**：公开数据集测试集无标签时，从带标签训练集按固定种子留出同规模测试集，划分文件落盘并检查无交集；任何辅助拟合（统计量、几何模型）只用训练划分。做一次完整数据审计：压缩包 md5 对发布页、逐张解码计数与分辨率、标签范数。
  证据：claude/0270 code/prep.py、codex/0270 README；codex/0357 raw/data_audit.json、split_filenames.json；grades_blind/codex/0270.md 点名 glm 辅助拟合用了全集。强度：已验证（2 篇）。

### 2.3 合成数据替代真实实验

- **标准模板**（已验证（3 篇）：claude/0111_2016_TAES、claude/0121_2009_JGCD、claude/0123_2017_TCST；claude/0168_2018_AST 偏离第 1、2 步——状态降为平面 8 维、PX4 误差包络取自原文输出图，两份评审均判"构造所致"，作反例）：
  1. 问题本身（状态、量测方程、滤波/估计结构、噪声模型、初始化规则）一律照原文，不改。
  2. 真值参数取论文表/报告的估计值；运动时序、机动段、转弯时刻按原文图数字化，台账标"数字化反推"；无图可依的工况标"假设"并预期偏差最大。
  3. 合成数据由论文量测方程生成；仅允许一个场景量（如非重力加速度幅值）对齐论文报告的**可观测统计量**（如门限接受率），标 tuned 并说明。
  4. 结论分层：估计器在合成数据上的性质 = 可复现；依赖真实数据的统计（命中率、实测 RMS）= "在该替代设定下未复现/未验证"，不是证伪。
  反例：合成运动谱与真实不同，瞬态与曲线形态不可比，README 须明说（grades_b2/audit/0123_2017_TCST.json）；合成数据只含线性高斯成分，真实非线性/时变可能正是现象来源（0121）。
- **结论**：合成捷联 IMU 时真值放 1 kHz，100 Hz 角增量取相邻真值姿态间的精确旋转矢量，Δv 在细网格上（变换到区间起点体系后）梯形积分，误差按 `bias·dt + ARW·√dt·N(0,1)` 叠加（ARW 先换成 rad/√s：°/√h × π/180 ÷ 60；VRW µg/√Hz × 9.8e-6 得 m/s/√s）。这样数据本身无圆锥/划桨误差，算法误差可分离。GNSS 按 1 Hz 生成白噪声；量测更新默认在 1 Hz 原始时刻做，只有原文明确把 GNSS 插值到 IMU 频率时才照做，并在台账注明插值后噪声时间相关、滤波 R 不再是白噪声假设。
  证据：claude/0111_2016_TAES code/sim.py truth()/imu_errors()/gps()（README 台账：GPS 线性插值到 100 Hz 为"原文 p.22"要求）。强度：单次观察。
- **结论**：做误差源归因时加"只换一个因素"的对照（如有色噪声换白噪声、同方差同闭环），直接支持或否定论文的归因；oracle 口径（从真值起跑取较优）只作诊断附图，主图用论文方法口径。
  证据：claude/0121_2009_JGCD README §3；grades_b2/audit 与 skeptic/0121_2009_JGCD.json 均点名 oracle 主图。强度：单次观察。
- **硬件/飞行试验的仿真替代**（各子条强度不同）：
  - 未给的环境/硬件量（内环滞后、阵风带宽与强度、传感器延迟、阻力系数）做小网格 × 多种子（或 2–3 档敏感性全保留），报告每条排序/比值结论在多少网格点成立（k/N），区分"稳健支持"与"不稳健"；加 1–2 个关键变体（去延迟、换阵风模型）。证据：claude/0103_2020_TCST code/t3_grid.sh（27 格 × 8 种子 + 3 个变体，README 报 k/27）；codex/0304 code/verify.py（阻力 3 档敏感性）。强度：已验证（2 篇）。
  - 外环近似 `ẋ=u` 与带一阶滞后内环 `v̇=(u−v)/τ` 两版都跑，报告结论是否保持。证据：claude/0139_2012_AUT code/formation.py simulate(tau)。强度：单次观察。
  - 人手/外力实验：仿真分"强制运动学段（控制器照常运行并检测跳变）+ 释放后闭环段"；若判据因此被重新解读，必须明确报告。证据：claude/0154_2016_TAC；grades_b2/skeptic/0154_2016_TAC.json 判"判据被弱化"。强度：单次观察（且被评审扣分，只作诊断，不作通过依据）。
  - 主结果 tuned=0；绝对数值只作量级，只认排序/比值类判据。证据：grades/0304.md（codex 不调参获评最佳）；反面 grades_b2/{audit,skeptic}/0154_2016_TAC.json、0139_2012_AUT.json（对缺失初速/速度调参对齐原图被列为问题）。强度：已验证（3 篇）。
- **结论**：作者实验对比的开源自驾仪基线按开源代码实现核心律并用固件默认参数，README 写明省略的分支（capture、积分器）。
  证据：claude/0103_2020_TCST code/t3_sim.py law_l1()。强度：单次观察。反例：真实自驾仪还有内环/限幅/调校，比值对内环滞后很敏感，只作定性。
- **结论**：效率空间建模：增量控制（INDI 等）作者公开固件含控制效率矩阵时，直接以 `角加速度 = G1(u−u_h) + G2(u_k−u_{k−1}) + 扰动` 建对象（u_h 为悬停指令；G2 乘的是相邻控制步的指令增量，代表转子惯量引起的偏航反扭，只进偏航行），矩阵与指令单位照代码缩放（如 /1000）原样搬，不反推物理参数。
  证据：claude/codex/glm 三方 0405 均如此（grades/0405.md）。强度：单次观察（1 篇 3 方）。反例：无结构振动/ESC 非线性/地面效应，依赖高阶动态的实飞失稳现象复现不出。
- **结论**：不公开的 MC 初值采样器/场景生成器用"盒内均匀拒绝采样 + 低维可行性判定"替代，至少跑宽盒、窄盒两版；随机场景对齐原文计数时，以候选分布（k/N 命中）为主结果，挑出的单例只作展示。
  证据：claude/0134_2020_JGCD code/run_mc.py；grades_b2/{audit,skeptic}/0130_2022_AUT.json issues 第 2 条。强度：已验证（2 篇）。反例：盒边界按原文输出散点图范围选取时，成功率受盒宽主导（grades_b2/audit/0134_2020_JGCD.json 第 2 条），盒宽来源必须登记、宽盒结果必须同时报。

### 2.4 作者代码与引文资料：交叉核验，但不加载成品结果

- **缺参数查找顺序**：原文 → 引文报告（PyMuPDF 渲染页图逐表读，英制换 SI）→ 作者学位论文 → 作者公开代码/固件/模拟器配置（固定 commit 存副本）→ 公开参数库/器件典型值 → 推测 → 调参。来自作者代码/后续开源仓库的值登记为"引文"，不是"原文"或"实测"。
  证据：codex/0304 README 来源与独立性节（tuned=0 获认可）；codex/0405 sources/；codex/0270 README（cited 项）；codex/0214 code/read_source.py（grades/0214.md：引文机体、调参最少者最佳）。强度：已验证（4 篇）。反例：代码某一提交未必是论文实验所用版本；作者模拟器平台未必是实机。
- **结论**：逐项比对正文与作者代码，差异（分布参数、硬编码伪逆比例、导数滤波 vs 差分、copula 输入 vs 输出相关系数）写进 errata，**两版都跑**并在 README 写明主结果依赖哪一版。
  证据：claude/codex/glm 0229 README 变体表；codex/0405 errata.md"解释审计"；claude/0124_2023_AUT errata.md E1/E3。强度：已验证（3 篇）。
- **主版本取哪一个：有争议**。正文只给范围或含糊时，有复现以代码参数为主、正文参数作对照并获评审接受（grades/0229.md、grades_blind/codex/0229.md）；正文明确给值而与代码冲突时，审计要求以正文为主、代码为对照，只在代码值下成立的目标记为非按原文复现（grades_b2/audit/0124_2023_AUT.json issues 第 2、3 条）。暂定：正文含糊/缺失时代码为主（台账"引文"），正文明确而与代码冲突时正文为主；无论哪种都不能宣称"原文一定由代码生成"（grades_blind/codex/0229.md）。
- **结论**：独立重写仿真与评估链路，**不加载作者的成品结果**（判决矩阵、结果 .mat/.npz、预测文件、曲线数据）作为自己的结果或中间输入；作者代码只作参数来源和核验对照。偏差同时对"原文图读数"和"作者代码输出"报告，**以原图为评分基准**。
  证据：grades_blind/codex/0229.md、grades_blind/glm/0229.md（"未直接载入/未用作者成品判决矩阵"被列为核查通过项）；grades_b2/audit/0124_2023_AUT.json issues 第 1 条（只对代码输出比被判低报偏差）。强度：已验证（2 篇）。反例：目标本身就是"复算作者已发布模型"（如核验综述中被引结果）时可加载作者权重，但只替换前向推理、后处理照作者原脚本 import，并按预注册判断这是否落入 B 级情形（claude/0127_2021_AA code/t2_postcnn.py；grades_b2/skeptic/0127_2021_AA.json issues 第 2 条）。
- **结论**：同理，不把原文**输出**图（结果曲线）数字化当模型初值或输入；原文表格/文字明确给出的初值属于输入可用。原文图只做事后对比，构造性吻合（输入取自原文图）不算独立证据。
  证据：glm/0246 README 第 1 节（grades/0246.md 扣分"部分取自原文输出"）；claude/0168_2018_AST code/akf.py gnss_error（两方评审：基线吻合是构造所致）；grades_b2/skeptic/0117_2020_AA.json issues 第 1 条（把原文学得的终端时间冻结为输入，被判"拿论文输出当输入"）。强度：已验证（3 篇）。
- **结论**：作者 Keras h5 权重在只装了 torch 的环境里可用 h5py 读拓扑与权重转 PyTorch（Conv2D 核 `(kh,kw,in,out)` → `transpose(3,2,0,1)`；same 填充取 k//2 仅对奇数核、stride 1 成立），预处理照作者函数逐行搬。证据：claude/0127_2021_AA code/t2_postcnn.py。强度：单次观察。反例：含 BatchNorm/自定义层需额外处理；Flatten 后接 Dense 时 NHWC 与 NCHW 展平顺序不同，须重排 Dense 权重。

### 2.5 替代链路下的措辞与状态

- **状态**：用了替代数据/替代采样/替代求解器/替代硬件的目标，`result.json` status 写 `substitute` 或 `partial`，不写 `reproduced`；evidence 写清主设定下等级。原文核心结论被实测否定时记 `partial/refuted`（可单列 `refuted_by_data`）。
  证据：grades_b2/skeptic/0130_2022_AUT.json；grades_b2/{audit,skeptic}/0134_2020_JGCD.json issues 1–2；grades_b2/skeptic/0101_2008_AA.json（self_grade_inflated）。强度：已验证（3 篇）。反例：0101 审计方接受 B，评审口径有分歧，自评取较低者并写两种口径。
- **措辞模板**（已验证（3 篇）：grades_b2/skeptic/0102_2020_TAES.json issues[0]、grades_b2/audit/0121_2009_JGCD.json 第 5 条、grades_b2/audit/0168_2018_AST.json）：
  - 未复现出效果："在本替代链路（列出替代项）下未复现/不成立"，并列出可能削弱效果的自定设定；不写"论文结论不成立"。
  - 复现成功："在替代数据上支持排序/机理"；绝对数值"只可定性/量级对比"。
  - 用来解释差距的关键假设若未做对照，评审会单列问题——时间允许先跑这个对照。
  - 勘误、疑似表/图不一致在低分辨率数字化下只写"疑似"。
- **批判性评估三问**：结论是否被支持（区分"相对原始解改善"与"新模块相对上一级方法的增益"）；对未说明参数的敏感性（列决定性参数、扫描区间、效果范围，声明区间是否单侧）；换种子是否成立（逐种子通过率）。
  证据：claude/0168_2018_AST README 第 6 节；claude/0110_2015_AA README §5.2（数千样本随机扰动，评审列为"已披露"）。强度：已验证（2 篇）。

## 3. 缺参数时的默认值

| 缺什么 | 默认 | 理由/证据 | 强度 |
|---|---|---|---|
| IMU 噪声谱（只给零偏） | 导航级 ARW≈0.003°/√h、VRW≈10 µg/√Hz；MEMS ARW≈0.5°/√h、VRW≈100 µg/√Hz | 器件等级通用值；claude/0111_2016_TAES README 台账（标"假设"） | 单次观察 |
| GNSS 噪声（车载/机载替代） | 速度 0.05 m/s、位置 0.5 m，1 Hz；速度噪声必做 0.02/0.15 m/s 两档 | 对导航级对准终值影响大；claude/0111_2016_TAES results/sens.json | 单次观察 |
| 未公开内环 | 一阶滞后变体与 `ẋ=u` 并跑；τ 无通用默认，按平台和回路取 2–3 档（0139 直升机速度环用 2 s；0103 固定翼滚转环扫 0.05–0.5 s） | 论文声明时标分离；claude/0139_2012_AUT formation.py tau、claude/0103_2020_TCST t3_grid.sh tau_phi | 单次观察 |
| 硬件/环境量（滞后、阵风、延迟、阻力） | 3 档网格 × 每格 ≥8 种子；或 2–3 档敏感性全保留 | 只认排序/比值；claude/0103_2020_TCST t3_grid.sh、codex/0304 verify.py | 已验证（2 篇） |
| 开源自驾仪基线 | 固件默认参数（L1 周期、阻尼按固件默认） | 论文只引用不给参数；claude/0103_2020_TCST | 单次观察 |
| 小型固定翼质量/惯量/导数 | 公开参数库（BYU mavsim Aerosonde）按翼展比 λ 缩放：m∝λ³、J∝λ⁵，导数保持无量纲；配平 C_L≈0.35–0.45 核质量 | codex/0569 code/model.py + sources SHA256；注意 q 导数 qc/2V 与 qc/V 差 2 倍 | 单次观察（反例：缩放惯量常偏小，只作初值） |
| 随机种子（原代码未设） | ≥3（理想 5）种子，全部列出报均值±标准差 | claude/0357 results/summary.json（grades/0357.md 评最好） | 单次观察 |
| MC 次数用于下结论 | 每组至少几十次，或报二项置信区间 | grades_b2/audit/0121_2009_JGCD.json 第 4 条（n=16 不确定度大） | 单次观察 |
| 定轨样本筛选 | 只用观测量（残差 RMS ≤ 1.5×噪声），不用与真值误差筛；阈值登记为推测/调参并报不筛的对照 | 真实处理可实施；claude/0102_2020_TAES code/ml.py（RESLIM=150、噪声 100）；grades_b2/audit/0102_2020_TAES.json 第 4 条把它记为调参项 | 单次观察 |
| 弹道系数（无 TLE BC） | 文献/物理面质比，并跑一版有偏面质比对照 | 评审认为缺对照是缺口；claude/0102_2020_TAES README §3 | 单次观察 |
| 测试划分（测试集无标签） | 固定种子从训练集留出原文同规模，划分文件落盘 | claude/0270 code/prep.py、codex/0357 raw/split_filenames.json | 已验证（2 篇） |

## 4. 陷阱

- **沿用"不可得"的悲观假设**：未换网络出口试下载、未查 processed 目录就改替代 → 降级。来自 0103_2020_TCST、0229。
- **只口述不可得**：无访问日志，评审只能凭陈述。来自 0123_2017_TCST。
- **临场下载挤占时间盒**：GCAT 等单流仅数十 KB/s，临场下载导致只能用粗糙替代表。来自 0246。
- **替代状态写成 reproduced**：替代采样/替代求解器/挑种子仍标 reproduced → 判虚高。来自 0130_2022_AUT、0134_2020_JGCD、0101_2008_AA。
- **校准后的"预测"**：调一个误差源对齐实测一工况再"预测"另一工况，或用基准终点做锚点，都不算独立复现。允许登记的单参数拟合（只用一张图、写搜索区间、名义值结果并留、其余图作独立检验），并主动报出被牵连的量。来自 0304、0246、0405（0304 的 glm 盲评接受单参数校准，评审间有分歧）。
- **输入取自原文输出**：原文结果图数字化作初值/误差包络 → 构造性吻合，不算证据。来自 0246、0168_2018_AST。
- **只对作者代码输出报偏差**：被判低报偏差；以原图为基准。来自 0124_2023_AUT。
- **"收敛时间"类子判据最易挂**：终值对上但收敛时间取决于自拟轨迹激励与初值；开工就按判据原文定义写 `conv_time`（最后一次越界之后），优先保证起步段可观性。来自 0111_2016_TAES。
- **均值达标写成"全部满足"**：须同时给逐种子通过率，整数计数判据尤甚。来自 0168_2018_AST。
- **时程形态不可比却被列为目标**：替代运动谱/简化内环下曲线形状、节奏对不上，不要列为通过项，README 主动说明。来自 0123_2017_TCST、0139_2012_AUT。
- **自拟替代源项造伪特征**：如聚合爆炸源在单一高度壳造伪主峰；自拟机制先做消融。来自 0246。
- **脚本默认参数与 README 名义工况不一致**：靠命令行 JSON 覆盖时 README/result.json 写实际值。来自 0103_2020_TCST。
- **替代求解器改变定性行为**：硬约束代替障碍松弛会改变贴边行为；非凸下界只保证局部最优，需凸化对照。来自 0102_2017_TAES、0117_2020_AA。
- **多进程线程超订**：只设 BLAS 线程时内部库仍并行（claude 记录单进程约 4.8 核，归因 OPENBLAS/RAYON 漏设；codex 记录 CPU/壁钟约 9 倍），设全部 `OMP/OPENBLAS/MKL/RAYON_NUM_THREADS=1` 并抽查实际核数。来自 0243（两方都踩到）。

## 5. 评审关注点

- 数字能否在原始输出里找到：评审会核计算节点与本地 out/*.json、metrics.json 的 md5（0113_2008_JGCD、0154_2016_TAC、0168_2018_AST）。交付前用脚本从原始记录重算摘要、对 figs/ 做 sha256 去重、回传小体积逐样本文件（0270）。
- 参数台账来源分级并计数：原文 / 引文（含作者代码）/ 替代 / 推测 / 调参，tuned 计数；替代项必须在台账出现（0113_2008_JGCD、0154_2016_TAC、0229、0304）。
- 交付可复跑：单命令入口（run.sh → run_all.py）带环境守卫（解释器不是项目指定的环境即退出）、线程=1、`run_metadata.json`（主机、affinity、版本、耗时）与输入/代码/产物 sha256 manifest；README 列出的每个文件都要在交付里（0229、0276、0304、0389）。
- 偏离原文的配置命名：最小修正版 `original_*`，其余 `alternative_*/tuned_*`，含失败组合写进 experiment_ledger（0389）。
- compare 图：原文页图裁剪与复现图并排，标题写"替代复现/真值来源"，不裁掉不利结果；印刷参数、修正参数、预注册初值多版并画不挑图（0123_2017_TCST、0139_2012_AUT、0154_2016_TAC）。
- 自评逐条对照预注册判据原文：执行路径落在写明的 B 情形（替代分布、改写推理框架）就不自评 A（0127_2021_AA、0154_2016_TAC、0304）。
- 评审奖励：独立重写不加载作者成品、正文/代码两版都跑、多种子全列、数据 md5 与划分审计、零模型/单因素对照；惩罚：缺目标自评 A、与事实不符的不可行论证、评估对象错用（0229、0357、0121_2009_JGCD）。

## 6. 证据索引

| ID | 方/文件 | 支撑条目 |
|---|---|---|
| 0101_2008_AA | claude README §0/§7、code/extra_spread.py；grades_b2/audit、skeptic | 快照冻结；当前根数漂移；refuted 状态 |
| 0102_2017_TAES | claude code/model.py | 替代求解器陷阱 |
| 0102_2020_TAES | claude code/fetch_data.sh、prep_truth.py、ml.py；grades_b2/skeptic issues[0] | CPF 真值替代；匿名数据源；措辞边界；观测量筛选 |
| 0103_2020_TCST | claude README §1/§5、code/t3_grid.sh、t3_sim.py；grades_b2/audit issues[0] | 换网络出口下载；网格×种子；自驾仪基线；默认参数不一致 |
| 0110_2015_AA | claude code/run.py、README §5.2 | 敏感性批判 |
| 0111_2016_TAES | claude code/sim.py、analyze.py、results/sens.json、README 台账 | 合成 IMU；噪声默认；收敛时间陷阱 |
| 0117_2020_AA | claude code/fuel_opt.py；grades_b2/audit、skeptic | 替代求解器局部最优；输出当输入 |
| 0121_2009_JGCD | claude README §0/§3/§5；grades_b2/audit、skeptic | 合成数据模板；单因素对照；oracle 口径；不证伪 |
| 0123_2017_TCST | claude README §0/§3、magcal.py；grades_b2/skeptic | 合成数据模板；访问日志；形态不可比 |
| 0124_2023_AUT | claude README 参数台账、errata.md；grades_b2/audit issues 1–3 | 正文/代码主版本之争；以原图为基准 |
| 0127_2021_AA | claude code/inject.py、t2_postcnn.py；grades_b2/skeptic | 字节区间下载；作者权重的例外 |
| 0130_2022_AUT | grades_b2/audit、skeptic issues 第 2 条 | 候选分布为主结果 |
| 0134_2020_JGCD | claude code/run_mc.py；grades_b2/audit、skeptic | 替代采样；状态 partial |
| 0139_2012_AUT | claude formation.py、code/plot.py；grades_b2 | 内环滞后变体；替代复现评审口径 |
| 0152_2020_AA | claude README 参数台账 | 替代网格上限 B |
| 0154_2016_TAC | claude vtol.py、code/analyze.py；grades_b2 | 人手实验分段仿真；自评按判据 |
| 0159_2023_AA | claude README；grades_b2 | 一手来源替代 |
| 0168_2018_AST | claude code/akf.py、digitize.py、README §6；grades_b2 | 构造性吻合；逐种子；三问 |
| 0204 | codex README、run.py | PDF 拦截页；环境守卫 |
| 0214 | codex code/render_source.py、read_source.py、sources/；grades/0214.md | 引文报告取参 |
| 0229 | claude/codex/glm README；codex raw/data_manifest.json、code/fetch_data.py、run_all.py；grades/0229.md；grades_blind/{codex,glm}/0229.md | processed 子集；快照清单；两版并跑；不加载成品 |
| 0243 | claude/codex README 算力节 | 线程超订 |
| 0246 | claude code/prep.py、README；codex sources/retrieval_final.json；glm README §1；grades/0246.md | 快照；锚点非证据；不用输出作输入；自拟源项 |
| 0270 | claude code/prep.py；codex README；grades/0270.md、grades_blind/codex/0270.md | 留出划分；引文参数；交付去重 |
| 0276 | codex code/run.sh、reproduce.py | run_metadata 与 sha256 |
| 0304 | codex code/vector_digitize.py、verify.py、run_all.py、README；grades/0304.md | 查找顺序；不调参主结果；校准争议 |
| 0357 | claude README、results/summary.json；codex raw/data_audit.json；grades/0357.md | 管道下载；数据审计；多种子 |
| 0389 | codex data/experiment_ledger.csv、manifest.json | 偏离命名与台账 |
| 0405 | codex sources/provenance.json、README；claude code/author_ref/、errata.md；grades/0405.md | 作者固件取参；效率空间；单参数拟合 |
| 0569 | codex code/model.py、sources/aerosonde_parameters.py | 公开参数库缩放与快照 |

## 核验记录

- 2026-11-24 对抗核验（逐条回到 `repro/` 与源项目收件箱 b0所引文件核对）：核验 59 条（§2 共 27 条、§3 表 11 行、§4 陷阱 14 条、§5 7 条）；删除 0；降级 3（§2.3 合成数据模板 4→3 篇，0168 改作反例；硬件替代中"内环滞后变体""人手实验分段"拆为单次观察）；更正 13（本地中转可落临时文件须即删；源文件快照证据改为 0405/0569、0214 记为不完整；CPF 是预报星历、原文已用 CPF 时只算换镜像；pymsis 空间天气需联网下载并冻结；GNSS 默认 1 Hz 原始时刻更新、插值仅照原文并注明噪声相关；IMU 噪声单位换算；INDI G2 项为相邻步指令增量；Keras 转换 same 填充与展平顺序限制；未公开内环 τ 改为按平台扫描；定轨筛选阈值登记为调参；线程超订核数按两方记录；MC 采样盒取自输出图的反例；输出当输入新增 0117 证据升为 3 篇）；隔离违规 1（§2.4 主版本条删去某篇"代码版才能同时对上图和表"的答案性提示，改为抽象表述）。
