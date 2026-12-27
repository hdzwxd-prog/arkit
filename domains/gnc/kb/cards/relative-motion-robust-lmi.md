# 相对运动交会与鲁棒 LMI/H∞ 综合

> 出处说明：本卡“证据”“来源”“核验记录”里的 `repro/…`、`claude/…`、`codex/…`、`glm/…`、`grades…/…` 和“源项目收件箱”是源项目内部文件的标识，未随包分发、无法打开，只说明这条经验出自哪里；结论、适用条件和反例可以直接用。“计算节点”指实际跑计算的机器，“本地”指存放交付目录的地方；两者是同一处时，“同步回本地、两端 md5 一致”就是“原始输出留在交付目录里”。
>
> 领域：航天器 GNC 期刊论文数值复现（CW/HCW 与 J2 相对运动、交会/邻近操作闭环、LMI/SDP 状态反馈综合、H∞ 核验）。纯数值仿真与凸优化，不涉及任何模型训练。
> 来源：源项目收件箱 b0的 0243（三方）、0153_2012_JGCD、0185_2012_AA、0124_2023_AUT、0139_2012_AUT（单方），另引 0283、0113_2008_JGCD、0145_2015_AUT。
> 隔离：本卡只写方法与工程经验，不含任何论文的目标数值；各篇勘误见各自 `repro/<方>/<ID>/errata.md`。
> 强度口径：同一论文多个执行方独立复现时记作“n 次复现/1 篇”；跨论文记作“n 篇”。

## 1. 适用场景（如何认出需要本卡的论文）

- 模型是 CW/HCW（Hill）线性相对运动，或带 J2/阻力的近距离相对运动（编队、集群、交会、伴飞、相位保持）。
- 控制器由 LMI/SDP 给出：鲁棒 H∞、多目标（H∞+输入约束+区域极点）、范数有界不确定性 ‖ΔA‖≤α、S 变量/松弛变量型定理、状态反馈 K=L·S⁻¹。
- 论文印出了决策变量（S、L、P）和增益 K，结果图（极点、位置响应、控制力）没有注明对应哪组增益/工况。
- 邻近操作安全：距离禁区 CBF/QP 安全滤波、脉冲死区保持、差分阻力下的相对漂移估算。
- 识别信号：正文出现 γ_min、“Theorem/LMI (20)–(23)”、ϵi/ρ 等标量未给值、u_max² 或 ρ 进入矩阵块。

## 2. 标准做法

### 2.1 模型（紧凑形式）

- HCW（x 径向、y 沿迹、z 法向，n 为参考轨道平均角速度）：
  ẍ−2nẏ−3n²x=u_x/m，ÿ+2nẋ=u_y/m，z̈+n²z=u_z/m；状态 q=[r;v]，A 的速度块 [[0,2n,0],[−2n,0,0],[0,0,0]]，位置块 diag(3n²,0,−n²)，B=[0;I/m]，B_ω 常取 B，C=[I 0]。
- 轴向/符号约定先核：有的论文 x 取沿迹、或 n̂=ĥ×t̂ 与 t̂×ĥ 相反。用印出增益算闭环极点或用小扰动对非线性传播比对来定约定，不凭文字猜。
- 精确相对动力学：主星 ECI 绝对状态 + 各从星相对 ECI 状态（δr,δv）拼成一个状态，从星加速度写 a(rc+δr)−a(rc)，点质量引力差用抗消去式 1/r1³−1/r0³=−Δr(r1²+r1r0+r0²)/(r1³r0³)，其中 Δr=r1−r0 必须按 (2r0·δr+δr·δr)/(r1+r0) 计算（直接相减就失去抗消去意义）；J2 项差分可直接相减（claude/0283 `dagrav()`）。只做直接相减、靠 DOP853 rtol 1e-11 也可用（claude/0153_2012_JGCD `rhs_factory()`），但应做容差扫描。输出点再用主星实际 r、v 映射到 LVLH。
- LVLH 转动率：ωz=h/r²，ωx=r(a·ẑ)/h（含 J2/阻力面外加速度）；初值公式中所有 ω×ρ 用同一个 ω。
- 鲁棒 H∞ 综合骨架：min γ s.t. 定理 LMI（H∞ 块）+ 输入约束块（[u_max²I, L; Lᵀ, P/ρ]⪰0 及 [ρ, q0ᵀ; q0, ·]⪰0 类）+ 圆盘极点块，K=L·S⁻¹。
- 有界实引理（BRL，给定 K 与 γ 的独立证书）：找 P≻0 使
  [[A_clᵀP+PA_cl, PB_ω, Cᵀ],[B_ωᵀP, −γI, 0],[C, 0, −γI]]≺0。

### 2.2 实现流程

1. **先锁模型（开工第一步）**：用论文印出的增益做确定性计算作“指纹”：闭环极点、t=0 控制量 K·q0、无扰/有扰仿真。三项都能对上，模型与符号才算锁定，再开综合。
2. **转录**：矩阵与 LMI 块逐项对照页面 PNG 录入（文本层常丢负号）；复合矩阵按组成式编程组合，再与印出的展开式逐元素比对。
3. **综合**：未给标量（ϵi、ρ 等）放外层，内层是标准 SDP（min γ）；外层先粗对数网格，再在对数坐标 Nelder–Mead 细化；每个内层解都做事后验证。
4. **数值调理**：量纲差大的块做等价合同变换（diag(1/u_max,I)、diag(1/√ρ,I)、状态平衡 diag(1,1,1,10,10,10)、ε=z/α² 代换）；严格不等式留 1e-7~1e-8·I 裕量。
5. **事后验证（断言式）**：代回未缩放原式求特征值；闭环极点在指定区域；仿真 max‖u‖≤u_max；‖K q0‖≤u_max；P≻0；频扫 ‖T‖∞≤γ；BRL 证书在 1.001×峰值处可行；结构化物理摄动下仍稳定；expm 解与 ODE 解一致。
6. **仿真**：分段外扰在开关时刻分段 solve_ivp；无扰解用 expm(A_cl t)q0 独立核对。
7. **交付**：一条命令重建全部证据与图，矩阵/残差/轨迹存 raw/，run_manifest 记 CPU 秒、壁钟、版本、源码 sha256。

### 2.3 推荐求解器与设置

| 用途 | 设置 |
|---|---|
| LMI/SDP | cvxpy + Clarabel；tol_gap_abs/rel 1e-8、tol_feas 1e-9、max_threads=1；必要时 chordal_decomposition_enable=False；失败再试 SCS/MOSEK 只作对照 |
| H∞ 频扫 | σmax(C(jωI−A_cl)⁻¹B_ω)，含 ω=0，ω 对数取点于 [1e-7,1e3] rad/s（codex/0243 `model.py`，2000 点）或 [1e-6,1e1]（claude/0243 `common.py`，4000 点），峰值附近 minimize_scalar(bounded) 细化 |
| 线性闭环仿真 | solve_ivp rtol≈1e-10、atol 1e-8~1e-11、max_step 0.1–0.2 s、dense_output 统一采样（如 0.05 s） |
| 长时相对漂移（ECI） | DOP853：km 单位 rtol 1e-11、atol 1e-12 km（claude/0153_2012_JGCD）；SI 单位 rtol 1e-12、atol 1e-10 m（claude/0283）；做 rtol 1e-10→1e-12 扫描与输出采样密度对照 |
| 脉冲/按相位触发 | 事件 terminal=True、direction=+1；事件后先无事件短积分越过节点再续积分；脉冲处截断重启 |
| 单约束 CBF-QP + 盒约束 | u=clip(u_nom−λa)，对 λ 指数扩界+二分；多约束才用 cvxpy Clarabel（失败退 OSQP eps 1e-9） |
| 并行 | multiprocessing Pool(≤16)，每进程 OMP/OPENBLAS/MKL/NUMEXPR/RAYON/NUMBA_NUM_THREADS=1 |

### 2.4 可复用代码（源项目里的参考实现，未随包分发）

- 值得做成公共模块的部分：轨道相对运动（HCW 矩阵、ECI 差分相对动力学、LVLH 映射）与鲁棒控制核验（H∞ 频扫、BRL 证书、舍入审计、事后验证）。参考实现：
  - `repro/claude/0243/code/common.py`（HCW A(n)、分段仿真、hinf_norm）、`lmi.py`（合同缩放 + verify()）、`refine.py`（对数 NM 多起点）、`necessary_cond.py`。
  - `repro/codex/0243/code/verify.py`（bounded_real_certificate、expm vs ODE）、`certify.py`（舍入审计、结构化摄动扫描）、`synthesis.py`、`run.py`（绑核+断言+manifest）、`digitize.py`。
  - `repro/claude/0153_2012_JGCD/code/swarm.py`（ECI 差分相对动力学、含 ωx 的 LVLH、节点事件多脉冲）；`repro/claude/0283/code/translation.py`（dagrav 抗消去）。
  - `repro/claude/0185_2012_AA/code/qb50.py`（差分阻力、死区保持闭环）；`repro/claude/0124_2023_AUT/code/ceres.py`（相对阶 2 CBF、QP 二分）。

## 3. 缺参数时的默认值

- **D1 未给的定理标量（ϵi、ρ 等）**
  - 结论：外层对数网格（ϵ 类约 1e-2~1e1；ρ 跨 6 个数量级以上，中心取输入约束块的物理量级）+ 对数 Nelder–Mead（maxfev 约 300、多起点并行）；只固定为 1 再调一个标量时，γ 可能接近而增益矩阵偏离。目标若是“贴近原文 γ/K”，台账标 tuned。
  - 适用条件：S 变量型扩展 LMI，Ξ 块含 ϵi·S、(1/ρ)P 等乘积项。
  - 证据：claude/0243 `code/lmi.py`+`refine.py`（γ 与主对角均接近）；codex/0243 `code/run.py` 固定 e=1、只调 ρ（γ 接近、速度增益偏差约两成）；`grades/0243.md`。
  - 强度：单次观察（同篇两方做法对比）。
  - 反例：解不唯一，主对角对上时交叉项符号仍可能相反，须单独报告，不能宣称复现。
- **D2 标量外扰作用于多列 B_ω**
  - 结论：默认各轴同加同一波形，另跑单轴版做敏感性；仿真默认标称参数（δ=0），另做结构化参数摄动扫描（如 n=n0(1+δ)，数百点）。严格 LMI 裕量 1e-7~1e-8。三项都记入台账“假设”。
  - 适用条件：原文只写 ω(t) 标量，或未说明仿真是否带摄动。
  - 证据：claude/0243、codex/0243、glm/0243 的 README 参数台账。
  - 强度：已验证（3 次复现/1 篇，评审未扣分；三方都默认三轴同加、δ=0，单轴对照只有 claude、结构化扫描只有 codex）。
  - 反例：已有证据中单轴与三轴差别很小（claude/0243 README）；外扰与控制力量级相当时差别可能变大，未验证，两版都报。
- **D3 J2/阻力相对运动缺建模细节**
  - 结论：参考星也受 J2（不要默认 Kepler 圆参考，否则控制器去抵消全部 J2 漂移，力大一个量级以上）；R_E=6378.137 km、J2=1.08262668e-3、μ 优先论文值否则 3.986004418e14；初始纬度幅角 0°，另跑 45°/90°；偏心主星取 t=0 在近地点。两种参考建模都跑，用原图力量级判别（属按图选假设，台账记为假设并两版都报）。
  - 适用条件：编队/交会相对平动带 J2，论文未写参考轨道是否含摄动。
  - 证据：claude/0283 README §3、§5.2（`figs/fig9b_kepler_frame.png` 对 `fig9b_base.png`）；claude/0153_2012_JGCD `swarm.py chief_from_elements()`。
  - 强度：单次观察。
  - 反例：无。
- **D4 阻力未给密度模型/Cd**
  - 结论：Cd=2.2，Vallado 分段指数大气，共转大气 Va=V−ωe×r；做 ρCd×0.25/×4 敏感性；强阻力工况加高度下限终止事件（该建议来自 claude/0153_2012_JGCD ×4 工况主星急降、积分超时无结果，原实现未加）。非 SI 密度单位（g/km³→kg/m³ 乘 1e-12）先手算一遍加速度量级。
  - 适用条件：LEO 差分阻力编队、漂移估算。
  - 证据：claude/0153_2012_JGCD `swarm.py _ATM/density()`；claude/0185_2012_AA README“偏差与原因”（单位换算曾少乘 1000）。
  - 强度：单次观察（两篇各一项）。
  - 反例：指标对阻力强度可非单调，不能外推；阻力量级吻合不宜作强证据。

## 4. 陷阱

- **P1 求解器 optimal ≠ 有效控制器**
  - 结论：每个解代回未缩放原式验证（见 2.2 第 5 步），警惕退化证书：P 不定、γ→0 的扰动解耦解、‖Kq0‖ 远超 u_max。
  - 适用条件：任何 LMI/SDP 综合，尤其接近不可行边界或量纲差大。
  - 证据：claude/0243 `lmi.py verify()`（README：较大不确定性工况 7 个求解器“成功”解事后均失败）；glm/0243 退化证书（P 不定、‖Kq0‖ 远超 u_max，`grades/0243.md`）；codex/0243 `synthesis.py` accepted 判据（只是门槛，不是观察）。注意 glm 的 `th1_valid.json` 为空还混有符号转录错误和校验变量解包错误（`grades_blind/codex/0243.md`），不能单独作证据。
  - 强度：已验证（2 次复现/1 篇：claude、glm）。
  - 反例：有限网格全部失败不等于不可行，写勘误需 P3 的解析证据。
- **P2 不做缩放时 Clarabel 大量数值失败**
  - 结论：位置（百米以上）、速度、u_max²（N² 量级可达 1e6 以上）、n²（LEO 约 1e-6、GEO 约 5e-9 rad²/s²）混在同一块时，先合同变换/正数代换再解，事后代回原式。
  - 适用条件：轨道类 LMI，输入约束以 u_max² 或 ρ 进入矩阵块。
  - 证据：claude/0243 `lmi.py` M21/M22；codex/0243 `synthesis.py`（congruence、balance、z=α²ε）。
  - 强度：已验证（2 次复现/1 篇）。
  - 反例：只能用可逆合同变换或正数代换，不能改动不等式本身。
- **P3 宣称“原文参数下不可行”要有必要条件证据**
  - 结论：取 LMI 某主子阵，用 Schur 补消去自由标量，得到与 ϵ 无关的必要条件 min_e λmax(…)<0；代入原文印出的 S、L 并二分求可容许的最大不确定性界。评审视其为最强证据。
  - 适用条件：原文印出了决策变量，给定的不确定性界看起来过紧。
  - 证据：claude/0243 `code/necessary_cond.py`、`out/necessary_cond.json`；`grades/0243.md`、`grades_blind/glm/0243.md`；codex/0243 `certify.py` 另给零特征值范数界。
  - 强度：单次观察。
  - 反例：只说明印出的解不满足该式，勘误措辞写“不相容/疑似”。
- **P4 印刷矩阵复算差异先做舍入审计**
  - 结论：核对 K=L·S⁻¹ 等恒等式时，求使 K(S+ΔS)=L+ΔL 成立的最小一致扰动 t=max|Δ|（小 SDP/LP），与半舍入单位（四位小数为 5e-5）比较；t≤半舍入单位即判舍入，不记勘误。求逆会把小元素舍入放大到看似显著的差。
  - 适用条件：原文同时印出决策变量与导出增益，复算差在 1e-1 量级以内。
  - 证据：codex/0243 `certify.py audit()`；claude/0243 errata 同结论；`grades/0243.md` 两方一致。
  - 强度：已验证（2 次复现/1 篇）。
  - 反例：t 明显大于半舍入单位才可写“原文不自洽”，且须先排除 P5。
- **P5 PDF 文本层丢负号**
  - 结论：矩阵/LMI 块符号逐项对照页面 PNG；不能凭“可行性论证”重建符号，也不能只试整体正负号翻转。自己转录错写成原文勘误会被判事实错误并降级。
  - 适用条件：从 papers_*_txt 抽数值矩阵，作者稿 PDF，负元素多的矩阵。
  - 证据：glm/0243 `code/gnc0243.py` S_PRINT/L_PRINT 负元素抄成正数、errata E1 伪勘误（`grades/0243.md`、`grades_blind/codex/0243.md`）；同类做法：claude/0113_2008_JGCD `check.py` 用小扰动对非线性传播定符号约定，claude/0153_2012_JGCD `swarm.py eq64_matrix()` 组合式与印出式逐元素比对。
  - 强度：已验证（3 篇，均表明印出矩阵须独立交叉核对后再批量用）。
  - 反例：无。
- **P6 原定理跑不通时换教科书公式不能顶替主目标**
  - 结论：主路径必须是论文定理逐块对照页图实现；标准鲁棒 H∞ 公式等替代结果另列为对照。
  - 适用条件：预注册要求按论文特定定理综合。
  - 证据：glm/0243 `std_result.json`；`grades/0243.md`、`grades_blind/claude/0243.md`。
  - 强度：单次观察（3 份评审一致）。
  - 反例：原定理被证明有实质错误（非转录问题）时，替代公式可作“修正版”，README 明确分开。
- **P7 范数球不确定性 ≠ 物理结构化摄动**
  - 结论：针对 ‖ΔA‖≤α 构造的反例/不可行性不能直接说真实系统失稳；结构化摄动按物理参数区间扫描，两者分开报告。
  - 适用条件：范数有界不确定性 LMI，而摄动实际来自 n 等少数物理参数。
  - 证据：codex/0243 `certify.py`（counterexamples vs delta_ranges）；`grades_blind/codex/0243.md` 认可。
  - 强度：单次观察。
  - 反例：无。
- **P8 图与印出增益不对应时不能拼接**
  - 结论：用印出增益的指纹（极点、K·q0、仿真）判断图对应哪组增益；所有候选增益都跑并在 compare 图分列；不能把不同增益各自最吻合的片段拼成“已吻合”。从图反推的诊断增益要声明不用于评级。
  - 适用条件：论文给多组增益/工况，图未注明。
  - 证据：claude/0243 `figs/compare_T3.png`（多列）；`grades_blind/codex/0243.md`（明确不许拼接）。三方都分列跑了候选增益（做法 3 次复现/1 篇）。
  - 强度：单次观察（“不能拼接”只有 1 份盲评明确；`grades_blind/glm/0243.md` 把“原图可能是两组增益混合”当作洞察肯定）。
  - 反例：“原图疑为两组增益混合”可以作为诊断假设写进勘误，但不能据此宣称吻合。
- **P9 J2 下 LVLH 转动率漏 ωx**
  - 结论：实现中 LVLH 转动率必须含 ωx；能量/周期匹配的无漂移初值对 ωx 极敏感；做一组 ωx=0 对照可暴露论文或实现中的不一致。ωx=0 版只作诊断，用它去对齐原文数值会被评审判为改公式调参（见 G3）。
  - 适用条件：J2 或其他面外摄动、LVLH 定义相对速度。
  - 证据：claude/0153_2012_JGCD `swarm.py lvlh()/apply_burn(ic_wx=…)`、errata E2/E5、`grades_b2/{audit,skeptic}/0153_2012_JGCD.json`（ωx=0 对齐被判调参）；claude/0283 `translation.py frame()` 只是含 ωx 的实现，不是该陷阱的独立观察。
  - 强度：单次观察。
  - 反例：无。
- **P10 恒定差分加速度下“漂移”的两种口径**
  - 结论：沿迹偏差 s=1.5 f t² 二次增长（不是匀速）；首圈位移 1.5fT² 与已积累一圈后的瞬时每圈漂移 3π·Δa=3fT² 差 2 倍，两种都报。死区校验用半窗时间 √(W/(3f))、最优周期 2√(2W/(3f))、总 Δv=∫f dt。
  - 适用条件：近圆 LEO、差分阻力/小推力、沿迹窗口保持。
  - 证据：claude/0185_2012_AA `qb50.py analytic()`、README T1 口径说明、errata E1；两份 grades_b2 独立手算一致。
  - 强度：单次观察。
  - 反例：f 有显著周期项或窗口大到需考虑高度衰减时只是量级。
- **P11 带噪声脉冲保持闭环的漂移率估计**
  - 结论：多圈弧最小二乘，回归基至少 常数+线性+sin(nt)+cos(nt)，先减去已知抛物线项；只用 1 圈弧会被脉冲激发的偏心率振荡带偏，机动数成倍虚增。估计器是复现方自设的，其效应不能归于原文。
  - 适用条件：离散脉冲死区保持、带噪相对位置测量。
  - 证据：claude/0185_2012_AA `qb50.py closed_loop()`（nwin）；`grades_b2/skeptic/0185_2012_AA.json`。
  - 强度：单次观察。
  - 反例：无。
- **P12 邻近操作 CBF：阈值与积分实现**
  - 结论：相对阶 2 距离约束用闭式 H=h+|ḣ|ḣ/(2a_max)，QP 约束 ∇H·(f+gu)≤α(−H)−W。注意符号约定：该式对应 h=ρ−‖r‖、安全集为 H≤0（claude/0124_2023_AUT `ceres.py h_hd()/H1()`）；若论文用 H≥0 为安全，H 的闭式不变，但约束要写成 ∇H·(f+gu)≥−α(H)+W，不能照抄；表中安全半径先与解析临界值（如推力=引力平衡半径）核对，两版都跑；预测型 CBF 用相对备用控制形式 q(u−u*)≤…，主积分拒绝越界步长；扰动若逐分量均匀取值，‖w‖₂ 可达 √3·w_max，超出证明假设。
  - 适用条件：交会/绕飞禁区安全滤波、零阶保持 + 显式积分。
  - 证据：claude/0124_2023_AUT `ceres.py`、errata E2/E4、README“偏差与敏感性实验”；`grades_b2/audit/0124_2023_AUT.json`。
  - 强度：单次观察。
  - 反例：无。
- **P13 线程超订**
  - 结论：线程变量漏设时 cvxpy/Clarabel 单进程仍会多核并行（claude/0243 漏设 OPENBLAS/RAYON 时单进程约 4.8 核；codex/0243 只设 BLAS 变量时 CPU 时间约为壁钟 9 倍），Clarabel 的 Rayon 线程池是可疑来源但未单独隔离；必须同时设 OMP/OPENBLAS/MKL/RAYON 线程=1 与 Clarabel max_threads=1，需要核数上限可核验时 os.sched_setaffinity 绑核并记 manifest。
  - 适用条件：共享 CPU 节点 Pool 并行 cvxpy/Clarabel 或 numba。
  - 证据：claude/0243 README 算力节；codex/0243 README 资源审计、`run.py`。claude/0124_2023_AUT `runall.sh`、claude/0185_2012_AA README 只是设了线程变量，未观察到超订，不计入。
  - 强度：已验证（2 次复现/1 篇）。
  - 反例：无。

## 5. 评审关注点

- **G1 H∞ 报两个量**：LMI 的 γ 是保守上界，实际 ‖T‖∞ 用频扫求，严格结论用 BRL 证书；二者可差一个数量级，都正确，但不能混写。证据：claude/0243 `common.py hinf_norm()`、codex/0243 `verify.py bounded_real_certificate()`、glm/0243 README §3.2。强度：已验证（3 次复现/1 篇）。反例：频扫本身只能写“频扫结果”。
- **G2 只对上 γ 不等于复现**：增益逐元素（含交叉项符号）与曲线逐项比；幅值偏差 >10% 仍标 reproduced 属自评虚高；冻结判据下证据充分时自评过于保守也会被纠正。证据：`grades/0243.md`（GLM 降级、Codex 上调）；`grades_blind/{claude,codex,glm}/0243.md` 在“只对上 γ、交叉项符号或幅值不符不进 A”上一致。强度：已验证（3 次复现/1 篇，3 份盲评一致）。反例：盲评之间总体口径差异大（一份盲评三方全给 C），保守自评是否上调并不一致；按冻结判据逐条写明不满足哪一条。
- **G3 改问题参数得到的“修正版”只算诊断**：降低不确定性界、改工况、改论文明确公式中的项来对齐，都不计入原工况完成，只写“勘误假设下可达”。证据：`grades_blind/codex/0243.md`；`grades_b2/audit|skeptic/0153_2012_JGCD.json`（事后口径致自评降级）。强度：已验证（2 篇）。
- **G4 推翻论文论断要物理推导 + 数值仿真双证据**，评审会独立手算闭式量；论断被推翻仍按预注册判据定级，不因“错在原文”上调。证据：`grades_b2/audit/0185_2012_AA.json`、`grades_b2/skeptic/0185_2012_AA.json`。强度：单次观察。
- **G5 定理/证书类数值核验被评审认可**：顶点条件在更细网格复检、面上随机点检查闭环场符号、证明用矩阵代入增益求 eigvalsh。证据：claude/0139_2012_AUT `run_all.py verify_thm`（`grades_b2/{audit,skeptic}/0139_2012_AUT.json` 把定理核验列为达标依据）；claude/0243 `verify()`（`grades/0243.md` 认可）；claude/0145_2015_AUT `run.py` 条件检查只有做法、无评审文件，不计入。强度：已验证（2 篇）。
- **G6 交付完整性**：README 引用的文件必须在交付目录（含计算节点上后加的敏感性汇总）；compare 图要画出 README 声称吻合的那个变体；npz 不带回时 README 不要声称其存在。证据：`grades_blind/claude/0243.md`（GLM 缺件）、`grades_b2/skeptic/0153_2012_JGCD.json`、`grades_b2/audit/0124_2023_AUT.json`。强度：已验证（3 篇）。
- **G7 偏差基准以原图读数为准**；同时有作者代码输出时两者都报。证据：`grades_b2/audit/0124_2023_AUT.json`。强度：单次观察。
- **G8 时间盒**：先指纹锁模型、再并行扫描综合（单次 SDP 秒级，数百点几分钟）；靠文本重建符号的一方远超时间盒仍无有效解。证据：claude/0243、codex/0243、glm/0243 `result.json` wall_minutes；`grades/0243.md`。强度：单次观察。

## 6. 证据索引

| ID | 方 | 主要文件 | 本卡条目 |
|---|---|---|---|
| 0243 | claude/codex/glm | `repro/{claude,codex,glm}/0243/`（README、errata、code/、out/ 或 raw/）；`repro/grades/0243.md`；`repro/grades_blind/{claude,codex,glm}/0243.md` | 2.1–2.4、D1、D2、P1–P8、P13、G1–G3、G5、G6、G8 |
| 0153_2012_JGCD | claude | `repro/claude/0153_2012_JGCD/code/swarm.py`、`errata.md`；`repro/grades_b2/{audit,skeptic}/0153_2012_JGCD.json` | 2.1、2.3、D3、D4、P5、P9、G3、G6 |
| 0185_2012_AA | claude | `repro/claude/0185_2012_AA/code/qb50.py`、`README.md`、`errata.md`；`repro/grades_b2/{audit,skeptic}/0185_2012_AA.json` | D4、P10、P11、G4 |
| 0124_2023_AUT | claude | `repro/claude/0124_2023_AUT/code/ceres.py`、`errata.md`；`repro/grades_b2/audit/0124_2023_AUT.json` | 2.3、P12、G6、G7 |
| 0139_2012_AUT | claude | `repro/claude/0139_2012_AUT/code/run_all.py`、`formation.py`；`repro/grades_b2/{audit,skeptic}/0139_2012_AUT.json` | G5 |
| 0283 | claude | `repro/claude/0283/code/translation.py`、`README.md` | 2.1、D3、P9 |
| 0113_2008_JGCD | claude | `repro/claude/0113_2008_JGCD/code/check.py` | 2.1、P5 |
| 0145_2015_AUT | claude | `repro/claude/0145_2015_AUT/code/run.py`、`errata.md` | （G5 做法参考，未计入强度） |

相关卡：读图数字化与 compare 图规范见 playbook（像素锚点 ±2 px、颜色掩膜取点，codex/0243 `digitize.py`）；并行与断点续跑见 playbook 的 monte-carlo-sensitivity-statistics 2.6 与 time-box-and-triage。

## 核验记录

- 2026-11-24 对抗核验（逐条回到 `repro/` 与源项目收件箱 b0所引文件核对；评审文件含 `repro/grades/0243.md`、`grades_blind/*/0243.md`、`grades_b2/*`）。
- 核对 29 项（2.1–2.4 四节 + D1–D4 + P1–P13 + G1–G8）；删除整条 0；降级 2（P8 已验证→单次观察：两份盲评对“图为两组增益混合”看法不一；P9 已验证→单次观察：0283 只是实现，不是独立观察，并补“ωx=0 对齐算调参”）；更正 13（2.1 抗消去式补 Δr 的稳定算法；2.2 删无依据的“15 分钟”；2.3 频扫区间与 SI 单位 atol 按代码改正；D1 网格范围按 scan.py 改正；D2 反例无证据改为未验证；D3 标明按图选假设；D4 高度下限事件标明未实施；P1 剔除受污染的 glm 证据，3→2 次；P2 去掉具体论文输入量级、改正 n² 量级；P12 补安全集符号约定；P13 原因与证据收窄，4 次/3 篇→2 次/1 篇；G2 写明盲评分歧；G5 去掉无评审文件的 0145，3→2 篇）。
- 隔离检查：未发现论文目标数值或预期答案；具体输入量级已泛化。
- 技术核对通过：HCW 矩阵与符号、LVLH 转动率 ωx=r(a·ẑ)/h、BRL 块、g/km³→kg/m³ 乘 1e-12、P10 的 1.5fT²/3fT²/√(W/(3f))/2√(2W/(3f))、单约束盒约束 QP 的 clip(u_nom−λa) 闭式。
