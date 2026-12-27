# 卡尔曼滤波设计与一致性检验

> 出处说明：本卡“证据”“来源”“核验记录”里的 `repro/…`、`claude/…`、`codex/…`、`glm/…`、`grades…/…` 和“源项目收件箱”是源项目内部文件的标识，未随包分发、无法打开，只说明这条经验出自哪里；结论、适用条件和反例可以直接用。“计算节点”指实际跑计算的机器，“本地”指存放交付目录的地方；两者是同一处时，“同步回本地、两端 md5 一致”就是“原始输出留在交付目录里”。
>
> 领域：航空航天 GNC 期刊论文数值复现中的状态估计部分（EKF、误差状态 EKF、四元数 KF/UKF、信息滤波、自适应噪声估计、蒙特卡洛一致性）。纯数值仿真，不涉及任何模型训练。
> 来源：源项目收件箱 b0的 0389（三方）、0234（三方）、0123_2017_TCST、0168_2018_AST、0134_2015_TAES、0102_2020_TAES（单方），另引 0111_2016_TAES、0137_2012_TAES、0229、0405。
> 隔离：只写方法与工程经验，不含任何论文的目标数值或预期曲线；各篇勘误见 `repro/<方>/<ID>/errata.md`。
> 强度口径：同篇多方独立复现记“n 次复现/1 篇”，跨论文记“n 篇”。相关卡：姿态运动学与控制、轨道传播与定轨（BLS 定轨的 Cd 先验等见该卡）。

## 1. 适用场景（如何认出需要本卡的论文）

- 论文核心或对比基线里有 KF/EKF/UKF/信息滤波：姿态确定（星敏/磁强计/太阳敏感器矢量观测 + 陀螺漂移）、惯导对准与标定、GNSS/INS 组合、目标跟踪（距离/方位、Singer 机动）、协同定位。
- 关键词：四元数 KF、伪量测、乘性/误差状态、GRP/USQUE、Joseph、NIS/NEES、“滤波 σ 与 MC σ 一致”、自适应 Q/R、模糊/规则调 R、Allan 参数、Gauss-Markov、Singer。
- 结论形式：“对比方法发散/本文方法收敛”比例、稳态误差表、自适应启动后误差恢复、滤波器自报 σ 与蒙特卡洛 σ 的对照图。
- 典型缺失：P0 单位、过程噪声谱密度、噪声离散方式（每步白噪声还是零阶保持）、滤波结构（F/H/状态定义）、初值误差约定、统计窗口。

## 2. 标准做法

### 2.1 模型骨架（紧凑形式）

- **误差状态 EKF**：名义状态保持原形式（DCM/四元数、矩阵参数），误差状态 δx 拼成一维向量；传播 Φ≈I+FΔt+F²Δt²/2（或 expm(FΔt)），P⁻=ΦPΦᵀ+Q_d；更新后把 δx 回注名义状态（姿态 C←exp([δθ×])C 或 C←exp(−[δθ×])C，左乘/右乘与正负号必须与所选误差定义一致，并由雅可比差分自检兜底；偏置/参数累加），δx 清零，P 对称化。
- **四元数 KF（伪量测型）**：0=H(b,r)q 型线性伪量测，状态 [q;b] 增广；传播 q_{k+1}=exp(½Ω(ω̂Δt))q_k 用闭式；更新后四元数归一化。
- **乘性/局部参数化 UKF（USQUE/MUSQUE 类）**：状态 [GRP 误差(3); 零偏(3)]；σ 点传播 → 加权 qqᵀ 最大特征向量求均值姿态 → GRP 增量算协方差 → 重生 σ 点 → 更新 → GRP 复位为 0。
- **信息形式多传感器融合**：Y=P⁻¹、y=Yx；每个传感器累加 HᵀR⁻¹H 与 HᵀR⁻¹(ν+Hx̂)，角度新息先 wrap 到 (−π,π]；全连通无延迟时分散 EIF 等价于集中式信息相加。
- **噪声离散化**：随机游走/偏置漂移每步增量取 σ·√Δt·N(0,1)（σ 为连续时间谱密度的平方根，单位“量/√s”；若论文给的是离散每步 σ 则不再乘 √Δt）；连续 ODE 中的“平稳高斯噪声”用零阶保持（ZOH，保持时长 h 作为参数）预抽样；Singer 模型用精确离散 F、Q（q=2ασ_m²，状态 [p,v,a]），一般 LTI 噪声用 Van Loan 块指数求 Q_d。
- **一致性指标**：NIS ε_ν=νᵀS⁻¹ν，时间平均 ANIS 应≈量测维数 m；NEES ε_x=δxᵀP⁻¹δx，N 次 MC 平均应≈状态维数 n（双侧 χ² 界：χ²_{Nn}(0.025/0.975)/N）；逐分量看“滤波自报 σ / MC 实测 σ”比值与 z=误差/σ。

### 2.2 实现流程

1. 写约定与恒等式自检（随主程序自动运行，assert 失败即停）：四元数乘法与 A(p⊗q)=A(p)A(q)；Ω(x)y=Ξ(y)x、ΞᵀΞ=I₃ 与 ΞΞᵀ=I₄−qqᵀ（单位 q）等论文用到的恒等式；闭式 exp(½Ω) 与 scipy.linalg.expm 差 <1e-12；A(q) 正交；无噪时伪量测残差为 0。
2. 所有解析雅可比（F、H、G）用中心差分核对（扰动按同一误差定义作用于名义状态，eps≈1e-6），max 误差到 1e-8~1e-9 再跑 MC；印刷版与修正版都保留开关。
3. 印刷公式维数不一致时先原样执行一次，把报错写进 verification 记录，再做最小维数修正（命名 original_*，其余 alternative_*/tuned_*）。
4. 上 MC 前两步自检：(a) 真值初始化 + 无噪声：误差应落到离散化精度量级（此时 NIS 远小于 m 属正常，不能用 ANIS 判）；(b) 真值初始化 + 与滤波器匹配的噪声：ANIS≈m、z 值约为单位方差。（核验更正：原文把 ANIS≈m 写在无噪声工况下，错误；依据 claude/0123_2017_TCST `results/diag_init.log` 的 truth_init 为带噪工况，ANIS 回到量测维数。）
5. MC：配置间用公共随机数（真值 RNG 与量测 RNG 分开，种子在方法间配对）；收敛/发散判据、统计窗口在第一次小样本前写死；全部轨迹进统计。
6. 一致性：报滤波 σ 与 MC σ 叠图、ANIS/ANEES（瞬态段与之后分开）、z 值；自适应类加“无自适应”同条件对照。
7. 交付：配置与指标写 experiment_ledger.csv（含失败组合）、带源码 SHA256 的 metrics JSON；README 引用的汇总文件都拷回本地。

### 2.3 推荐求解器与设置

| 用途 | 设置 |
|---|---|
| 低维（≲20 状态）MC，数万步 | numba @njit(cache=True) 写整条单次仿真（真值+滤波一体），内部全用 SI 单位；multiprocessing.Pool(≤16) 按种子并行 |
| ≲30 状态、≤数百 Hz、数百秒 | 纯 numpy 逐步循环即可，单次秒级；数千秒×多种子×多场景再上 numba |
| 协方差更新 | Joseph 式 (I−KH)P(I−KH)ᵀ+KRKᵀ；增益用 solve 不显式求逆；每步 P=½(P+Pᵀ)；UKF 加 eigvalsh 最小特征值下限 |
| 高角速率姿态传播 | 旋转向量精确指数（Rodrigues / 闭式 exp(½Ω)），真值每步 SVD 正交化或四元数归一 |
| 噪声 ODE 积分 | 定步长 RK4（numba），噪声按 ZOH 区间预抽样传入；dt 减半与 RK45/DOP853 多 rtol 交叉核对 |
| 线程 | OMP/OPENBLAS/MKL/NUMBA_NUM_THREADS=1，nice -n 5；原始 npz/pkl 留计算节点，本地放 summary |

### 2.4 可复用代码（源项目里的参考实现，未随包分发）

- 值得做成公共模块的部分：旋转/四元数与滤波工具（雅可比有限差分自检、一致性统计、MC 驱动）。参考实现：
  - `repro/claude/0389/code/qkf_core.py`（numba 标量在后四元数工具、伪量测 H、子空间更新 pv_mode、自适应）、`test_core.py`（约定恒等式 + 雅可比差分）。
  - `repro/codex/0389/code/verify.py`（assert 式代数/差分/expm/高精度增益核验，记录字面式维数报错）、`simulate.py`（SVD 投影、Joseph、全部替代开关 CLI）。
  - `repro/claude/0123_2017_TCST/code/magcal.py`（误差状态 EKF 联合标定、expm_so3、QR 分解失准）、`smoke.py`（差分模板）、`extra.py`（z 值与分段 ANIS）、`diag_init.py`（真值初始化归因）。
  - `repro/claude/0134_2015_TAES/code/sim.py`（singer_FQ、信息形式 EIF、wrap）；`repro/claude/0111_2016_TAES/code/align.py`（USQUE 类 UKF、quat_avg）；`repro/claude/0137_2012_TAES/code/common.py`（12 状态对准 EKF）；`repro/claude/0234/code/model.py`、`fit_noise.py`（ZOH 噪声 RK4 与 hold×σ 扫描）。

## 3. 缺参数时的默认值

- **D1 矢量观测生成细节缺失**
  - 结论：每量测时刻 1 个参考矢量 r，单位球面均匀（归一化 N(0,I₃)）；b=normalize(A(q)r+σ_b·N(0,I₃))（每轴 σ_b）；姿态误差 δφ=2·arccos(|q̂·q|)（取绝对值消双覆盖）；种子固定并在方法间配对；另跑“每轴 σ_b/√2”敏感性。
  - 适用条件：只写“随机单位参考矢量加高斯噪声后归一化”的星敏/磁强计仿真。
  - 证据：claude/0389 README 参数台账；codex/0389 README（random_r、measurement_noise_axes）；glm/0389 errata E8。
  - 强度：已验证（3 次复现/1 篇，评审未否定）。反例：论文给出每时刻矢量数或总角噪声定义时以论文为准。
- **D2 P0=c·I 混合状态未给单位**
  - 结论：按物理单位多版解释（rad/s 与 deg/hr 等）各跑一版并登记 assumed；不同算例若需不同解释才吻合，写进勘误，不能悄悄各选一个。
  - 证据：claude/0389 errata E5；codex/0389 README（P0_units_main/alternative）；glm/0389 errata E8.3（只选 SI）。
  - 强度：已验证（2 次复现采用多版解释/1 篇；glm 只选 SI，未否定该做法）。反例：P0 远大于真实不确定度且只看稳态时影响小。
- **D3 初值误差约定未给（q̂=q⊗δq 或 δq⊗q、偏置误差符号）**
  - 结论：先用 6–10 次小样本扫全部约定，看结论（如发散比例）是否敏感，再选一个跑满并报敏感区间。
  - 证据：claude/0389 README 参数台账（8 种约定）；glm/0389 errata E7。
  - 强度：已验证（2 次复现/1 篇）。反例：无。
- **D4 量测噪声的时间结构未给（连续时间 ODE）**
  - 结论：把 ZOH 保持时长当未知参数，扫“hold × σ”，同时匹配多个统计量（误差均值/分位数、输出抖动 std/峰峰值、自相关），16–32 种子取均值。
  - 证据：claude/0234 `code/fit_noise.py`（小 hold 无法同时匹配多统计量）；glm/0234 每步白噪声单一 σ 无法同时匹配（README §2）；codex/0234 只按峰值调 σ，抖动偏大。
  - 强度：已验证（3 次复现/1 篇）。反例：原图需要极端噪声样本才能解释的瞬态，作为未解差异披露，不为它调主参数。注意：hold、σ 是对着被评统计量回拟的，必须登记 tuned，且只在预注册允许从图反推时才不算过度调参（grades/0234.md 调参提示）；统计窗口须与冻结判据一致，不一致时两套窗口都报（grades_blind/codex/0234.md）。
- **D5 目标机动 Singer 模型缺 σ_m**
  - 结论：用 Singer 精确离散 F、Q；σ_m 按原文轨迹图定性形态选，×1/3、×3 两档敏感性；滤波器 Q 与真值同模型；P0 取“位置几十米、速度几 m/s”对角阵；只报对 σ_m 稳健的比值/排序。
  - 证据：claude/0134_2015_TAES `code/sim.py singer_FQ`、README 参数台账与 D1 敏感性。
  - 强度：单次观察。反例：论文给 RMS 曲线或 CRLB 时改为按曲线反推 σ_m。
- **D6 只给 Allan 参数的 MEMS IMU**
  - 结论：偏置一阶 Gauss-Markov，τ=100 s；另加开机常值偏置（消费级：加计 0.01 m/s²、陀螺 0.05°/s 量级）并扫 ×0.3/×3；Allan 推不出的“每历元位移误差 q”等量必须作为推测参数扫描。
  - 证据：claude/0168_2018_AST README 参数台账、`code/run.py` 配置。
  - 强度：单次观察。反例：结论对 q 高度敏感时，任何依赖 q 的达标都会被评审标为“依赖自设参数”。
- **D7 UKF 尺度与初始化缺失**
  - 结论：GRP 取 a=1、f=2(a+1)；λ 按原文或 3−n（中心权为负但 n+λ>0 可 Cholesky）；初值用 1–2 s 静态解，零偏初值 0，姿态 P0 约 10°/轴；滤波起步时刻作为显式参数扫描。
  - 证据：claude/0111_2016_TAES README 参数台账、`results/init_summary.json`。
  - 强度：单次观察。反例：起步太早静态解航向初值误差可达数十度。
- **D8 无噪声惯导对准仿真 EKF 参数缺失**
  - 结论：Q=0，R=(0.01 m/s)²（零速伪量测），P0 姿态取粗对准误差 σ（下限 0.1°），速度 0.1 m/s，加计偏置约 100 µg，陀螺偏置 0.1–3°/h 扫描；选中值标 tuned 并同时报未调参结果。
  - 证据：claude/0137_2012_TAES README 参数台账、`code/common.py default_P0`。
  - 强度：单次观察。反例：P0_bg 影响偏航被偏置吸收的程度，靠它刚过阈值的结果裕度不足。
- **D9 对比方法“人工调好的固定 R”未给值**
  - 结论：优先读原文图中 R 曲线/水平线，同时按预注册规则（如训练集误差方差）另跑一组；以预注册为主，偏离要在结论表旁显著标注。
  - 证据：claude/0168_2018_AST `run.py`（ckf 两配置）；grades_b2/skeptic/0168_2018_AST.json issue 1。
  - 强度：单次观察。反例：无。

## 4. 陷阱

- **P1 秩亏伪量测按字面 4 维更新导致协方差塌缩**
  - 结论：H 秩亏（如 4×4 秩 2）而量测协方差在某些方向近奇异时，字面更新会注入虚假信息，滤波 σ ≪ MC σ。改为只在 H 值域更新：SVD 或 HHᵀ 前 r 个特征向量 U，H、残差、R 一起左乘 Uᵀ。字面版与投影版都跑都报，投影版只算“登记替代”。
  - 证据：claude/0389 errata E4、`qkf_core.py` pv_mode；codex/0389 errata“额外诊断”（H 奇异值、60 位精度排除舍入）、`simulate.py` SVD 投影；glm/0389 字面版同样失败；grades/0389.md。
  - 强度：已验证（3 次复现/1 篇）。反例：投影改变条件化，大初始误差算例可能收敛更慢，须逐算例报告，不能全局替换后不报字面版。
- **P2 印刷的解析雅可比不可信**
  - 结论：对比基线的雅可比也要差分核对；印刷版与修正版都跑，结论用修正版，印刷版作勘误证据。PDF 抽取的 F/G/H 常乱码，自行推导后同样差分核对。
  - 证据：claude/0389 errata E1、`test_core.py`；codex/0389 errata 2；claude/0123_2017_TCST `code/smoke.py`、README §2。
  - 强度：已验证（印刷雅可比有误：2 次复现/1 篇，0389；“自行推导后差分核对”另有 0123 单方支持）。反例：差分只校验雅可比本身，不校验 Q 建模。
- **P3 矩阵参数的 vec 顺序不一致**
  - 结论：S 类矩阵状态的雅可比用 kron(v,I₃) 配列优先 vec，回注用 reshape(…, order='F')；两处顺序不一致会静默出错，只有差分校验能抓到。
  - 证据：claude/0123_2017_TCST `magcal.py`（H[:,6:15]、S 回注）。
  - 强度：单次观察。反例：无。
- **P4 姿态一阶传播 C(I+[ω×]Δt)**
  - 结论：一阶近似每步引入 O(θ²) 的非正交误差并累积，单步转角达度量级时改用精确指数（Rodrigues / 闭式 exp(½Ω)），真值另做正交化；若论文结论依赖一阶近似本身，两版都跑。（核验更正：删去无证据的“>1°”阈值。）
  - 证据：claude/0123_2017_TCST README §2（单步转角达数度，故改用 `magcal.py expm_so3`）；claude/0137_2012_TAES `common.py expso3`、claude/0389 闭式 exp(½Ω) 只是采用精确指数，未做一阶对照。
  - 强度：单次观察（做法 3 篇采用，但一阶近似的误差只有 0123 给出理由、无对照实验；由“已验证”降级）。反例：低速率、高采样率下一阶近似足够。
- **P5 为对上原图改真值系统**
  - 结论：只能调滤波器设计参数（登记 tuned），不能改被估计问题本身（真值噪声、故障过程）；改真值系统被判“改问题”，数值再近也不计。
  - 证据：grades/0389.md GLM 节；grades_blind/claude/0389.md 与 grades_blind/codex/0389.md；对照 claude 只调滤波器 σ 被接受。
  - 强度：已验证（3 份评审一致/1 篇）。反例：按图反推真值偏置过程也只算替代证据，须多版本并列。
- **P6 对照组继承了配置默认值**
  - 结论：“正确噪声参照”“匹配滤波器”等对照必须显式写全滤波器参数并 assert 等于真值参数；否则参照线仍是失配滤波器，“恢复到参照水平”的结论失效，还会被误归因为原文不自洽。
  - 证据：claude/0389 `code/run.py`（cfg 默认值、C_ref 未覆盖滤波器参数）；grades_blind/codex/0389.md P3；codex/0389 ideal 分支正确。
  - 强度：单次观察（评审核实）。反例：无。
- **P7 名义初值取首次量测 + 大加性偏置 → 早期过度自信**
  - 结论：结果偏离论文时先做“真值初始化”诊断：若精度与 ANIS 回到理论值，模型与雅可比无误、偏差来自初值瞬态；再做只改初值的对照，二者单列为诊断，不混入主结论；NIS 拆“瞬态段/之后”并报 z 值。
  - 证据：claude/0123_2017_TCST `results/diag_init.log`、`diag_warm.log`、`code/extra.py`；grades_b2/{audit,skeptic}/0123_2017_TCST.json 均列为加分。
  - 强度：单次观察。反例：对照组改动须逐项列全（审计指出描述少写了改动）。
- **P8 把确定性慢漂移写成随机游走谱密度**
  - 结论：用“上界速率”当随机游走 PSD 会按 √t 低估；先用“含/不含该效应 + 真值初值”对照量化，可忽略就只记勘误、不改原文参数。
  - 证据：claude/0123_2017_TCST errata E6、`results/diag_init.log`。
  - 强度：单次观察。反例：无。
- **P9 滤波结构本身未说明**
  - 结论：原文称 F=H=I 却列多维误差状态等不自洽时，同时实现标准闭环误差状态组合与字面结构；结论可能相反，两者都报，并把滤波结构列为决定性未说明参数，每个判据对两种解读都列结果。
  - 证据：claude/0168_2018_AST `code/akf.py run_kf/run_kf_pos`、README §6；grades_b2/audit/0168_2018_AST.json issue 1。
  - 强度：单次观察。反例：紧组合或有速度观测时结论另论。
- **P10 缺失 R 与起步时刻可使表值变化一个量级**
  - 结论：表格“稳态误差”对应曲线末端仍下降时，不为凑表值调参：扫 R 与起步时刻，报区间，勘误标“疑似未收敛的末时刻值”。收敛时间判据按原文定义写 conv_time（最后一次越界之后），设计轨迹优先保证起步段可观性。
  - 证据：claude/0111_2016_TAES errata E1、`results/tune_summary.json`、`analyze.py conv_time()`；grades_b2/{audit,skeptic}/0111_2016_TAES.json。
  - 强度：单次观察。反例：替代轨迹激励弱于实测数据时可能无法达标，如实标 partial。
- **P11 局部不可观 ≠ 全局不可观；错误解吸引域依赖初始化细节**
  - 结论：只出现在二次约束中的分量线性化 Fisher 信息为零，EKF 有限时长几乎估不动；用残余误差与旋转轴夹角余弦诊断。“EKF 收敛到错误解”演示依赖粗对准是否补偿偏置，两种做法都跑并用原文早期曲线反推。
  - 证据：claude/0137_2012_TAES errata E3、README §3、§5；两份 grades_b2 评审未否定。
  - 强度：单次观察。反例：有过程噪声或更长时长时二阶可观分量可能缓慢收敛。
- **P12 故障/偏置注入单位含糊**
  - 结论：先做量级估算（字面解释×步数看累计量），字面/速率/按图反推三版各跑；反推值标 tuned 并注明来源，不声称找回真值；选定后用自己的图核对 README 描述。
  - 证据：codex/0389 errata 5；claude/0389 errata E6；glm/0389 errata E5（选了与原图不符的解释却称形状一致，三份评审扣分）。
  - 强度：已验证（3 次复现/1 篇）。反例：按图反推后评审仍只给替代证据等级。
- **P13 MC 按结果剔轨迹、判据事后定**
  - 结论：不得按末段误差筛掉发散轨迹（除非图上标保留条数）；收敛/发散/未定三类判据在小样本前固定；“某时刻曾超阈”≠稳态发散率，“未收敛”≠“发散”。
  - 证据：grades_blind/codex/0389.md P1、P3（同一份评审）；codex/0389 README 预先固定三类判据被接受。
  - 强度：有争议（由“已验证”降级：只有 1 份评审持此口径，grades_blind/glm/0389.md 把“100 s 后曾超阈”直接按发散率判达标）。稳妥做法仍是预先固定判据、两种口径并报。反例：无。
- **P14 每步白噪声 vs ZOH 噪声混用**
  - 结论：连续 ODE 里每个积分步重抽白噪声时，统计量随 dt 变且各统计量比值固定；必须显式选噪声离散方式（ZOH 区间预抽样）并扫保持时长；随机游走增量要乘 √Δt。
  - 证据：glm/0234 README §2；claude/0234 `code/model.py`（ZOH 预抽样）；claude/0389 `qkf_core.py`（σ·√dt 增量）。
  - 强度：已验证（2 篇）。反例：作者可能在 RHS 内每次调用抽随机数，作为未解差异披露。
- **P15 角度新息与印刷协方差**
  - 结论：方位/航向新息必须 wrap 到 (−π,π]；印刷的协方差公式先构造矩阵查特征值/Cholesky，非正定即疑似公式错误。
  - 证据：claude/0134_2015_TAES `sim.py wrap/TargetEIF.update`；codex/0229 `code/validate.py`、`raw/validation.json`。
  - 强度：单次观察（由“已验证”降级：wrap 仅 0134、协方差正定检查仅 codex/0229，两个子结论各只 1 篇；wrap 本身是标准做法）。反例：理论值要带作者实际用的常数，否则自检误报。
- **P16 离散滤波器的传播/读取顺序**
  - 结论：两路信号经“同一”离散滤波器时，谁先 propagate、谁读新/旧采样要写死并对称核对；顺序不一致会留下非零残差，被误判为结构性结论。
  - 证据：glm/0405 README 偏差 1；claude/0405 `linear.py` 注释；grades/0405.md、grades_blind/codex/0405.md。
  - 强度：单次观察。反例：无。

## 5. 评审关注点

- **G1 一致性要有直接证据**：滤波 σ 与 MC σ 叠图或 ANIS/ANEES；“误差小”不等于“一致”。字面版一致性失败如实报告 + 替代/调参显式标注被一致奖励。证据：grades/0389.md；grades_blind/{claude,codex,glm}/0389.md；claude/0123_2017_TCST `extra.py`。强度：已验证（2 篇）。
- **G2 自适应/恢复类结论配无自适应对照**，窗口（启动前、启动后、峰值）写死，峰值窗口均值与瞬时值分开、变量名与窗口一致。证据：codex/0389 README（control_*noadapt）；grades_blind/codex/0389.md 点出 claude 窗口均值命名。强度：已验证（2 次复现正反例/1 篇）。
- **G3 稳态精度单独出放大图**（纵轴按稳态量级或对数轴），瞬态全图另附；图题标 MC 条数与 TUNED/ALTERNATIVE。证据：glm/0389 `figs/compare_T1a.png` 纵轴过大被三份评审指出；codex/0389 分图被接受；反向也扣分：复现子图照搬原文纵轴裁掉起步瞬态（grades_b2/skeptic/0111_2016_TAES.json issue 1）。强度：已验证（2 篇）。
- **G4 依赖替代或调参才进 A 窗口的结果评审分歧大**，自评取 B 较稳；README 文字与自己的图不符直接降级。证据：grades/0389.md（自评虚高与过保守各一）；grades_blind 三份对同一交付给不同级。强度：已验证（4 份评审/1 篇）。
- **G5 逐种子通过率**：判据只在均值上成立不能写“全部满足”；计数型判据逐种子统计；保留 seed0 全程图并核对其与 MC 中位数一致以示未挑种子。证据：grades_b2/audit/0168_2018_AST.json issue 2；claude/0123_2017_TCST `results/seed0_tables.md`、skeptic evidence。强度：已验证（2 篇）。
- **G6 偏离原文的改进只作诊断**：照原文参数与初始化跑出的较差结果如实报告并定位原因，评审认可不虚高；多子项目标任一测试不达标记 partial。证据：grades_b2/{audit,skeptic}/0123_2017_TCST.json；grades_b2/audit/0137_2012_TAES.json（README 定性词须与原始输出逐项一致）。强度：已验证（2 篇）。
- **G7 交付完整性**：README 引用的 summary/metrics/逐时刻 CSV 必须在本地，原始 npz 可留计算节点并写清路径；带 SHA256 的 ledger 被评为最强可追溯证据。证据：grades_blind/{claude,codex}/0389.md P3；grades_b2/skeptic/0134_2015_TAES.json；codex/0389 `data/experiment_ledger.csv`。强度：已验证（2 篇）。
- **G8 时间盒**：低维滤波 MC 用 numba + Pool 时每组 100 次秒级（claude/codex 0389 两方一致）；纯 numpy 逐步循环的 glm/0389 总算力与墙钟明显更大，但其中混有大量诊断扫描，无法单独归因于“未用 numba”，0123/0137 的纯 numpy 也在时间盒内完成。证据：claude/0389、codex/0389、glm/0389 `result.json` wall_minutes 与 README 算力节。强度：单次观察（由“已验证”降级：速度对比存在混杂，“慢一个数量级”“拉长 2–3 倍”无干净对照）。

## 6. 证据索引

| ID | 方 | 主要文件 | 本卡条目 |
|---|---|---|---|
| 0389 | claude/codex/glm | `repro/{claude,codex,glm}/0389/`（README、errata、code/qkf_core.py、test_core.py、verify.py、simulate.py、run.py、data/experiment_ledger.csv）；`repro/grades/0389.md`；`repro/grades_blind/{claude,codex,glm}/0389.md` | 2.1–2.4、D1–D3、P1、P2、P4–P6、P12–P14、G1–G4、G7、G8 |
| 0234 | claude/codex/glm | `repro/claude/0234/code/model.py`、`fit_noise.py`；`repro/glm/0234/README.md`；`repro/grades/0234.md` | 2.1、2.3、D4、P14 |
| 0123_2017_TCST | claude | `repro/claude/0123_2017_TCST/code/magcal.py`、`smoke.py`、`extra.py`、`diag_init.py`；`results/diag_init.log`、`seed0_tables.md`；`errata.md`；`repro/grades_b2/{audit,skeptic}/0123_2017_TCST.json` | 2.1–2.4、P2–P4、P7、P8、G1、G5、G6 |
| 0168_2018_AST | claude | `repro/claude/0168_2018_AST/code/akf.py`、`run.py`；README §6；`repro/grades_b2/{audit,skeptic}/0168_2018_AST.json` | D6、D9、P9、G5 |
| 0134_2015_TAES | claude | `repro/claude/0134_2015_TAES/code/sim.py`（singer_FQ、TargetEIF、wrap）、`t2_mc.py`；`repro/grades_b2/skeptic/0134_2015_TAES.json` | 2.1、2.2、D5、P15、G7 |
| 0102_2020_TAES | claude | `repro/claude/0102_2020_TAES/code/sim_od.py`（BLS 定轨、先验伪观测） | 相关卡（轨道传播与定轨）；伪观测形式加先验的做法同 2.1 信息形式 |
| 0111_2016_TAES | claude | `repro/claude/0111_2016_TAES/code/align.py`、`analyze.py`；`results/tune_summary.json`、`init_summary.json`；`errata.md` | 2.1、2.3、D7、P10、G3 |
| 0137_2012_TAES | claude | `repro/claude/0137_2012_TAES/code/common.py`；`errata.md`；`repro/grades_b2/audit/0137_2012_TAES.json` | 2.1、D8、P4、P11、G6 |
| 0229 / 0405 | codex / claude,glm | `repro/codex/0229/code/validate.py`；`repro/glm/0405/README.md`、`repro/grades/0405.md` | P15、P16 |

## 核验记录

- 2026-11-24 对抗核验（逐条回到 repro/ 与源项目收件箱 b0证据）：核验 51 条（第 2 节 18 条 + D1–D9、P1–P16、G1–G8 共 33 条）；删除 0；降级 4（P4、P15、G8 → 单次观察；P13 → 有争议，glm 盲评口径相反）；更正 9（2.1 误差状态回注符号须与误差定义一致、随机游走 σ 的谱密度单位、2.2 恒等式 Ξ 维数、2.2 第 4 步“无噪声时 ANIS≈m”错误改为带噪真值初始化工况、D2/P2 强度口径、D4 补 tuned 与统计窗口约束、P4 删去无证据的 1° 阈值、G3 补 0111 证据）；隔离违规 0（全卡未含任何论文目标数值或预期答案）。来源行去掉未被任何条目引用的 0304。
