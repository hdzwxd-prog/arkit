# INDI/NDI 增量非线性动态逆飞控

> 出处说明：本卡“证据”“来源”“核验记录”里的 `repro/…`、`claude/…`、`codex/…`、`glm/…`、`grades…/…` 和“源项目收件箱”是源项目内部文件的标识，未随包分发、无法打开，只说明这条经验出自哪里；结论、适用条件和反例可以直接用。“计算节点”指实际跑计算的机器，“本地”指存放交付目录的地方；两者是同一处时，“同步回本地、两端 md5 一致”就是“原始输出留在交付目录里”。
>
> 领域：航空航天 GNC 论文数值复现（飞机/无人机/多旋翼的姿态与角速率内环）。只涉及控制律仿真与分析，不涉及任何模型训练。
> 范围：采样型 INDI 的 z⁻¹ 时序与代数环、操纵效能估计、一阶作动器限幅、离散闭环线性化与频域分析、配对 MC 鲁棒性。
> 来源：b0 批 0214（INDI 稳定性，条带理论 6DOF+紊流）、0569（固定翼 NDI/INDI/PINDI）、0304（四旋翼 INDI 跟踪+线性化闭环）、0405（多旋翼姿态 INDI+在线 LMS）。证据路径相对 源项目的 `repro/` 目录（未随包分发）；评审在 `grades/<ID>.md`、`grades_blind/<方>/<ID>.md`。
> 强度按“论文篇数”计：同一篇三方一致记为“单次观察（1 篇，三方一致）”。

## 1. 适用场景（怎么认出需要本卡）

- 控制律写成 `u = u0 + B̂⁻¹(ν − ẏ0)`（INDI/增量反步/PINDI）或 `u = B̂⁻¹(ν − α̂)`（NDI/动态逆/反馈线性化）。
- 框图出现 z⁻¹、采样保持 Δt、“上一采样时刻测量”、执行器 `A(s)=ωa/(s+ωa)` 加位置/速率限幅。
- 目标含：采样间隔/增益扫描下的发散边界、NDI vs INDI 失配对比、参数扰动 Monte Carlo（失效数、RMS 箱线图）、离散闭环传函/频响/极点、在线辨识操纵效能（LMS/RLS）。
- 常伴随：条带理论或线性导数 6DOF、von Kármán 紊流、替代机型、作者开源固件（Paparazzi/PX4 等）、实飞数据对照。

## 2. 标准做法

### 2.1 仿真骨架（采样控制器 + 连续对象）

**M1 控制器 ZOH、对象高频定步长积分，INDI 的 u0 取作动器实际位置**
- 结论：控制器每 Δt 计算一次并零阶保持；对象用 RK4/显式中点定步长（控制周期整数分之一）。INDI：`u0`=当前作动器位置（不是上一步指令），`ẏ0`=量测（未给滤波时用真实对象 RHS 的理想测量）；NDI：`α̂、B̂` 由估计模型在 u=0、无风处算。ṙ 前馈对两种控制器保持一致。
- 适用条件：ẋ=f+Gu+d、控制力对舵偏仿射或可线性化；执行器为一阶或更快。
- 证据：codex/0214 `code/simulate.py` run_case()（`cmd=u+solve(Bh,v−f)`，f 为真值 RHS；NDI 分支 `dynamics(x,0,Shat,…,z)` 零输入零风）；claude/0214 `code/model.py` simulate()（`u0=xs[12:16]` 作动器状态）；codex/0569 `code/model.py` simulate()（`cmd=delta+…`，delta 为作动器状态）；claude/0569 `README.md` 参数台账“δ0 来源”登记为推测、两版（实际位置/上一步指令）都跑（`code/run_t2_variants.py`）。注意：该方是按“哪版更像原图”选的版本，不能当独立证据；本条依据是 INDI 标准推导 + 三方实现一致。
- 强度：已验证（2 篇）。
- 反例：作动器二阶动态或有已知传感器滤波时，u0 应取与 ẏ0 同步滤波后的舵面量测（见 M6）。

**M2 时序与代数环：u0 只能来自状态或历史缓冲**
- 结论：`cmd` 不能依赖本拍的 `cmd`。u0 取作动器状态（有动态）或历史缓冲中的上一拍量（无作动器动态/直通时，即字面 z⁻¹）。整步测量延迟用环形缓冲按整数步索引；字面一拍延迟版同时缓存 `prev_u0, prev_ẏ0, prev_B̂`，三者同拍。
- 适用条件：所有采样型增量控制律，尤其框图把 z⁻¹ 画在 u0/ẏ0 支路上。
- 证据：codex/0214 `code/simulate.py`（`delay` 分支：`cmd=prevu+solve(prevB, v−prevf)`，三者同时更新）；claude/0214 `code/model.py` 只缓存 `u0_prev, yd_prev`、B̂ 用当前值（两方在 B̂ 是否同拍上不一致）；codex/0569 `code/model.py`（`delay` 只作用于量测：按整数步索引 `states[k−delay]`、`acc[km]`，u0 仍取当前作动器位置——这是论文研究“量测延迟致 u0/ẏ0 失步”的设定，不是三者同拍）。
- 强度：单次观察（“三者同拍”只在 codex/0214 出现；“代数环”本身未被评审单独检验）。
- 反例：无。

**M3 一阶作动器 + 速率 + 位置限幅在积分步内实现**
- 结论：一阶作动器写成 `u̇ = clip(ωa(cmd_lim−u), ±rate)`。位置限幅二选一并登记：(a) 先把指令截到位置范围 `cmd_lim=clip(cmd,±lim)`，一阶状态自然不越界（RK4 各级无需再截）；(b) 不截指令、每个积分级（含中点/RK 中间级）后截状态 `u=clip(u,±lim)`。论文只给速率限幅、没有作动器带宽时，离散纯速率限幅器 `δ += clip(cmd−δ, ±rate·dt)` 是“无限带宽+速率限幅”，不等价于一阶作动器，不能混用。
- 适用条件：带 A(s)=ωa/(s+ωa) 与位置/速率饱和的舵机；论文把高增益/大 Δt 劣化归因于饱和时。
- 证据：codex/0214 `code/simulate.py` run_case() 末段（不截指令、中点法两级都截状态）；claude/0214 `code/model.py` 第 177–179 行（先截指令再速率限幅、RK4 不截状态）；codex/0569 `code/model.py`（截指令后纯速率限幅，无一阶滞后）；claude/0214 `code/diag_act.py` 去速率限幅消融使发散消失，grades_blind/glm/0214.md 肯定该诊断。
- 强度：已验证（2 篇）（“限幅放在对象积分内实现”）；一阶+限幅的具体形式与消融仅 0214。
- 反例：无。（核验更正：原写“只截状态不截指令”与 claude/0214、codex/0569 实现矛盾，已改为二选一。）

**M4 操纵效能 B̂：解析组装 + 有限差分核对；NDI 做抵消误差单元测试**
- 结论：控制力对 u 仿射时，B 由控制条带/导数矩阵直接组装，再用中心差分核对（仿射时只剩舍入误差，codex/0214 约 1e-11；断言阈值可放宽到 1e-5 级，codex/0569）；NDI 标称（估计=真值）下检查 `ẏ(u_NDI) − ν` 达机器精度；陀螺项 `ω×Jω`、体轴升力分量的符号逐项对公式。
- 适用条件：所有手写 6DOF + 模型逆控制器。
- 证据：codex/0214 `README.md` 验证段（效能矩阵 vs 有限差分）；codex/0569 `code/verify.py`（`effectiveness_max_abs_fd_error`、`ndi_acceleration_cancellation_error`）；glm/0569 `code/run.py` 第 193 行 `solve(Gm, J@nu − cross(w,Jw) − Ma)` 符号与公式相反、第 82 行体轴升力分量符号错，grades_blind/codex/0569.md 据此降级（其曲线形状反而最像原图）。
- 强度：已验证（2 篇）。
- 反例：只核数值不读代码的评审抓不到符号错，执行方必须自测。

**M5 作者公开固件时在“效率空间”建对象**
- 结论：论文无物理参数但作者代码给效能矩阵时，直接用 `Ω̇ = G1(u−u_h) + G2·Δu + d`，u 用固件指令单位、矩阵按代码缩放原样搬，不反推惯量/臂长/推力系数；用 pinv 与固件硬编码分配矩阵比对验证单位。控制器、滤波器、LMS 按固件逐语句移植（含更新顺序）。
- 适用条件：多旋翼/冗余执行器姿态内环，作者开源 Paparazzi/PX4 等。
- 证据：claude/0405 `code/sim.py`；codex/0405 `code/model.py` simulate_core；glm/0405 `code/run.py`；grades/0405.md 三方共同点。
- 强度：单次观察（1 篇，三方一致）。
- 反例：效率空间对象无结构振动/ESC/地面效应，依赖这些的实飞失稳与高频振荡复现不出（三方均缺，grades/0405.md）。

**M6 滤波器离散化：精确 ZOH，两条抵消路径逐字同构**
- 结论：(a) 论文只给连续滤波器、无固件时，二阶 Butterworth 等用连续状态空间 `expm` 精确 ZOH 离散，第二状态直接当被滤信号的导数（替代“差分再低通”）；有作者固件时按固件离散式原样移植（见 M5）。(b) 论文结论依赖“u0 与 ẏ0 用同一滤波器而精确抵消”时，两路必须同一离散式、同一更新时序（谁用新/旧采样要与实现的信号流一致），否则频响出现百分级残差并被判实现错误。残差来自两路时序/离散不对偶，不是欧拉式本身：固件的欧拉型状态式只要两路时序对齐同样能精确抵消到机器精度。
- 适用条件：INDI 同步滤波、互补滤波、预测器/Smith 抵消类结论。
- 证据：(a) codex/0304 `code/nonlinear.py`（`expm` 得 Ad、Bd，`filt=Ad@filt+Bd*meas`）。(b) claude/0405 `code/linear.py` 用固件欧拉型状态式 `Mfilt`，注释“gyro filter with old Om, u filter with new u”，频响与闭式传函一致到机器精度；glm/0405 `README.md` 偏差 1 把百分级残差归因于前向欧拉，grades/0405.md 判为“离散不对偶”的实现问题。
- 强度：单次观察（抵消时序仅 0405 检验；ZOH 精确离散仅 0304）。
- 反例：无。（核验更正：原写“用 expm ZOH 即可消除残差”与 claude/0405 证据不符，已拆为 a/b 两点。）

**M7 非线性分配（含转速平方/转子加速度项）用 Newton**
- 结论：以当前量测转速为初值，残差 1e-9、最多 15 次，带正转速步长回溯；不收敛或越出转速上下限时按论文的饱和优先级处理（如先牺牲偏航力矩，在可行区间内截偏航指令后重解），不要直接逐电机裁剪；用“先给转速→算指令→反解”的已知点做单元测试；未触发饱和时要声明饱和分支未验证。
- 适用条件：多旋翼 INDI 力/力矩到转速的非线性逆。
- 证据：codex/0304 `code/nonlinear.py` allocate() 与 `code/verify.py` allocation_speed_error。
- 强度：单次观察。
- 反例：无。

### 2.2 离散闭环线性化与频域分析

**L1 不手推 z 域：对实现的一步更新函数逐基向量探测得到 (A,B,C,D)**
- 结论：离散：`x⁺,y = step(e_i, 0)` 拼 A、C，`step(0,1)` 得 B、D；连续框图：把整个回路写成仿射 `rhs(z,u)`，`A=[rhs(e_i,0)]`、`B=[rhs(0,e_j)]`。再算频响 `C(zI−A)⁻¹B+D`、特征值、主导极点频率/阻尼，并对论文闭式传函逐频点自检（精确消去时相对误差 1e-14～1e-9；带 ZOH 离散的模块组合会有 1e-4 级离散误差，不是模型错）。滤波器、INDI/NDI、前馈、建模误差 Δ 作装配开关，一套代码出全部曲线。
- 适用条件：状态 <50 维、更新对状态和输入线性（或在工作点线性化）。
- 证据：claude/0405 `code/linear.py` ss()；codex/0405 `code/linear_analysis.py` realization()；codex/0304 `code/linear.py` disturbance_system()（np.eye 逐列）；glm/0304 `code/linear_analysis.py` selftest()（assert <1e-9）；三方线性结果互差 <1%（grades/0304.md）。
- 强度：已验证（2 篇）。
- 反例：含饱和、限幅、四元数非线性时只在小信号成立；极限环幅值另用非线性仿真测。带前馈的传函要把参考的 1、2 阶导数作为独立输入注入（glm/0304）。

**L2 只以比值出现的参数用“大倍数不变性”证明，不必找来源**
- 结论：把该参数 ×37 之类重跑，输出差应 ~1e-14，写进 checks.json。
- 适用条件：线性化分析中效能/惯量只以比值出现，或 Δ=1 时相互抵消。
- 证据：claude/0304 `out/checks.json` 与 `README.md` 第 2 节。
- 强度：单次观察。
- 反例：非线性/饱和工况下不再抵消。

**L3 发散/稳定边界扫描用 numba 整段仿真 + 机理消融**
- 结论：Δt×增益网格扫描的每个点跑完整非线性仿真；发散判据为非有限值或状态超阈值；对“增益谷/发散区”做关机制消融（去速率限幅、去前馈、换延迟解释），每个存独立 json。
- 适用条件：采样间隔/增益稳定性图类目标。
- 证据：claude/0214 `code/diag_act.py`、`ffcheck.py`；codex/0214 `delay_sensitivity.json`、`zero_dynamics.json`（有限差分线性化求约束零动态）；grades/0214.md “验证最扎实”。
- 强度：单次观察。
- 反例：无。

### 2.3 Monte Carlo 鲁棒性（配对）

**R1 配对 MC 的实现约定**
- 结论：所有控制器共用同一扰动样本、同一风场/种子；失配只加在一侧、另一侧保持标称，加在哪一侧严格按论文定义（“估计模型有误差、真值标称”或“真值偏离、FCC 用标称”），不能两侧同时扰动；扰动在估计侧时，质量/惯量扰动同时进入 α̂ 与 B̂；“每部件加偏差”时每部件抽一个偏差并共享给其全部条带；发散或超阈值计失效、不填有限数；固定种子并保存逐样本扰动向量与逐样本指标。
- 适用条件：NDI vs INDI（vs PINDI）参数扰动鲁棒性对比。
- 证据：估计侧扰动：codex/0214 `code/simulate.py`（Shat、mhat、Jhat，真值 S 不变）、`code/audit_artifacts.py` 由逐样本数组重算失效掩码。真值侧扰动：codex/0569 `code/run_experiments.py`（`coef` 扰动、`fcc_coef=NOMINAL`）；claude/0569 `code/run_t3.py`（`simulate(c, Pt, P0, …)`）；grades_blind/glm/0569.md“失配只加在真实系统、FCC 用标称模型”。
- 强度：已验证（2 篇）。（核验更正：原文“失配只加在估计模型（FCC 用标称）”自相矛盾，0569 实为真值侧扰动，已改为“按论文定义选一侧”。）
- 反例：无。

**R2 不截断、不剔除；尾部样本如实报告**
- 结论：冻结协议是高斯无截断时，不加 3σ 截断、不对系数设下限；截断版只作附加敏感性并给原始 N 下的数。尾部样本可能使 B̂ 某列反号致两种控制器同时失效，应定位样本号并报告。
- 适用条件：高斯参数扰动 MC、失效计数目标。
- 证据：claude/0214 `README.md` T3（单样本使 B̂ 列反号）与 grades_blind/codex/0214.md（截断不能冒充）；grades_blind/codex/0569.md（claude `code/sim.py` perturb() 对 CD0 设下限未登记）；codex/0569 `code/run_experiments.py` 注释 no clipping/rejection。
- 强度：已验证（2 篇）。
- 反例：无。

**R3 替代机型下以排序/比值为主，绝对值附敏感性**
- 结论：替代对象的 MC 绝对中位数可差数倍而排序、比值稳健；判级以排序/比值为主，另跑“初猜机型”量化敏感性；主结果用冻结的全时间窗，换窗只作附表。
- 适用条件：替代被控对象 + RMS/箱线图/失效数统计。
- 证据：claude/0569 `results/t3_log_guess.txt`、`results/mc_rms_*_guess.npy`（初猜机型 MC）；codex/0569 `README.md` 换窗附表；grades/0214.md（codex 用引文机体，排序达标而横侧绝对值偏离大）。
- 强度：已验证（2 篇）。
- 反例：无。

## 3. 缺参数时的默认值

| 缺项 | 默认 | 理由 / 证据 | 强度 |
|---|---|---|---|
| 参数查找顺序 | 原文 → 引文报告（渲染页图逐表读）→ 作者学位论文 → 作者固件/模拟器配置（记 commit+SHA256，登记“引文/替代”）→ 公开参数库 → 推测 → 调参 | codex/0214 `code/render_source.py`、`strips_base.csv`；codex/0304 `README.md` 来源一节（tuned=0）；codex/0405 `sources/provenance.json` | 逐项登记来源已验证（3 篇）；查找顺序本身为经验约定，单次观察 |
| u0 来源 | 作动器实际位置 | M1 | 已验证（2 篇） |
| ẏ0 测量 | 理想测量（真实 RHS，无噪声无滤波）；论文给滤波器时按 M6 同步滤波 | claude/0214 台账 #24–#27；codex/0214 | 单次观察 |
| 积分步 | 控制周期整数分之一，RK4；必做步长减半/子步减半收敛核对（主指标相对变化 <1%） | codex/0214 `README.md`（2000→4000 Hz）；codex/0569 `code/verify.py`；codex/0304 `raw/verification.json` | 已验证（3 篇） |
| 初值 | 未给时从配平点出发 e(0)=0；冻结场景写“无配平”时照做，配平版只作附加；轨迹跟踪用平坦性把初值放在参考上并预运行 | claude/0214 台账；grades_blind/codex/0569.md（配平偏离被降级）；codex/0304 `code/nonlinear.py` initial_state() | 已验证（2 篇） |
| 配平 | scipy fsolve/root，残差 <1e-12 写入 verification | codex/0214、claude/0214 `code/model.py` trim() | 单次观察 |
| 参考信号 | 图读节点后 sigmoid 平滑，用解析导数作前馈；三角函数高阶导数用 `kⁿ sin(kt+nπ/2)` 生成并做有限差分测试 | claude/0214 台账；grades_blind/codex/0304.md（glm sin 四阶导数写错） | 单次观察 |
| 空气密度 | 引文高度 ISA 值，不作调参量 | codex/0214；grades_blind/claude/0214.md 把密度记为调参 | 单次观察 |
| 小固定翼缺质量/惯量/导数 | 公开参数库（如 Aerosonde）按翼展比缩放 m∝λ³、J∝λ⁵、导数无量纲不变；用配平 C_L≈0.35–0.45 核对质量；注意角速率导数归一化 qc/2V 与 qc/V 差 2 倍 | codex/0569 `code/model.py` 与 `sources/` SHA256；claude/0569 台账 | 单次观察；反例：缩放惯量常偏小，只作初值 |
| 噪声/扰动（原文只有实飞） | MEMS 陀螺白噪声 σ≈0.001–0.003 rad/s，角加速度扰动 ~10 Hz 一阶有色；另跑无噪声基线和换种子复核 | claude/0405、codex/0405 `README.md` | 单次观察 |
| 二维 von Kármán 紊流 | FFT 谱法规则网格，间距 ~2 m（远小于翼展/条带间距），域长覆盖 V·T 加余量，去均值按 σ 归一，条带位置双线性插值；入口点登记为推测并给多入口离散度 | claude/0214 `code/model.py` von_karman_field()；codex/0214 turbulence()、`grid_sensitivity.json`（网格是敏感参数）；glm/0214 粗网格偏差大 | 单次观察 |
| 指标口径 | 上升时间 10–90%（同时报 0–90%）；最终界取初始瞬态后 max|e| 并另存窗口版；振荡幅值=去趋势半峰峰值+FFT 主频，窗口排除指令变化段 | grades/0569.md、grades_blind/codex/0569.md；codex/0214 台账；grades/0405.md | 已验证（3 篇） |
| 辨识激励（LMS/RLS） | 每轴 3 个不可通约频率多正弦，各轴幅值按闭环可行性（姿态不过大、限幅占比低）选取，偏航通常最小，外加集体推力分量激发零空间；同时监视姿态最大值与限幅占比；保留低带宽激励作对照 | codex/0405 `README.md` 方法段与参数表“按闭环可行性选择”；claude/0405 随机阶跃下小行误差大 | 单次观察 |
| 少量缺失对象参数（如执行器时间常数、替代机型惯量倍数） | 只调 1–2 个确实缺失的量，只用标称响应指标做一维拟合或小网格，落盘全部候选，在 MC 前冻结；尽量保留名义值版全套结果，登记 tuned+区间+所用图，其他图作独立检验 | codex/0405 `README.md`（单参数拟合、nominal_* 并留）；codex/0569 `code/calibrate.py`（二维 24 组候选、仅标称、MC 前冻结，grades/0569.md 认可） | 已验证（2 篇） |

## 4. 陷阱

**P1 z⁻¹ 有歧义时主结果用字面解释**
- 结论：框图 z⁻¹ 可读作“额外一拍延迟”或“仅表示上一采样值”时，两版都跑，主结果取字面/冻结协议版；不能挑与原文数值更接近的一版当主结果（评审记作调参）。大采样间隔下两版差异可能很大，必须两版并列报告。
- 适用条件：框图含 z⁻¹、采样保持的离散控制律。
- 证据：claude/0214 `errata.md` A1（主结果取非字面）被 grades_blind/claude/0214.md、grades_blind/codex/0214.md 指为依赖非字面解释；codex/0214 `delay_sensitivity.json` 字面为主、获评更高。同类“歧义两版、主结果按冻结读法”见 claude/0569 `errata.md` E3/E5、codex/0304 `errata.md`。
- 强度：z⁻¹ 本身单次观察；“两版都跑、主结果按冻结读法”已验证（3 篇）。
- 反例：备选读法更像原图时能否作主结果，评审有分歧（grades/0569.md 认可、grades_blind/codex/0569.md 否定）——有争议，稳妥做法是并列、主判据按目标文件。

**P2 调参不得改真值对象，全部目标用同一真值模型**
- 结论：原文或引文已给出的真值参数不得为对齐结果而改动（改了即“换了实验对象”，鲁棒性结论降级）；确实缺失/替代的参数可以校准，校准会同时作用于真值与标称控制器模型，但只用标称响应指标、在 MC 前冻结、落盘全部候选，并且全部目标共用同一真值模型；不能用两架机体分别对齐不同目标。
- 证据：grades_blind/codex/0214.md（对引文报告已给的控制导数 ×1.5 并作用于真值，判“不是只调控制器”）；grades/0214.md（惯量变体 L 只服务 T3、两机体拼接被扣）；codex/0569 `code/calibrate.py`、`raw/calibration.json`（替代机型的惯量/纵向稳定导数在真值与 FCC 同时缩放、仅标称、MC 前冻结）获 grades/0569.md 认可。
- 强度：已验证（2 篇）。
- 反例：标称吻合后鲁棒统计绝对值仍可差数倍，校准不是恢复原机型的证据。扣分轻重评审不一：grades/0214.md 把 codex 的 ×1.5 只计为登记调参，盲评则据此降一级。（核验更正：原写“倍数作用于真值即换对象”与 0569 被认可的做法矛盾，已按“已给参数 vs 缺失参数”区分。）

**P3 用调一个误差源把仿真对齐实飞再自评 A**
- 结论：主结果 tuned=0；未知误差源（有色估计误差、噪声、阻力）做 2–3 档敏感性全部保留；登记的单参数拟合可作附加，但不据此自评 A。
- 证据：claude/0304 `README.md` T3b 被 grades/0304.md 判“校准不是独立复现”；codex/0304 `code/verify.py` 阻力三档；codex/0405 单参数拟合被接受（grades/0405.md）。
- 强度：有争议（grades_blind/glm/0304.md 接受登记校准给 A；共识口径不认）。
- 反例：见上。

**P4 理想对象复现不了的实飞失稳/振荡，不要“凑出来”**
- 结论：如实写未复现，并做排除性实验（时序审计、亚采样延迟扫描、增益放大）；判“持续振荡”的窗口必须在指令结束、过渡衰减之后。
- 证据：codex/0405 `code/firmware_timing_audit.py`；glm/0405 `code/run.py` osc_metrics 窗口含双脉冲/回零瞬态，grades/0405.md 判“声称与图不符、度量无效”，grades_blind/codex/0405.md 同判；codex/0569 `code/verify.py` 去趋势振荡度量 vs glm 含趋势峰峰值（grades_blind/codex/0569.md）。
- 强度：已验证（2 篇）。
- 反例：一份盲评仍因现象缺失全判 C（grades_blind/codex/0405.md），但不判过度声称。

**P5 辨识误差用整矩阵最大值做分母**
- 结论：报行二范数相对误差 + 逐元素最大相对误差；整矩阵 max 做分母会掩盖小行（偏航）数十% 误差。同一理想模型内相关系数=1 只算内部一致，需含噪/换种子复核。
- 证据：glm/0405 `code/run.py` seg_err，grades_blind/codex/0405.md 重算逐元素误差；codex/0405 `README.md`。
- 强度：单次观察。
- 反例：无。

**P6 小数组 numpy 逐步循环导致超时盒**
- 结论：整段 simulate（控制律、RK4、延迟缓冲、阵风插值、滤波）写成 `@njit(cache=True)` 单函数，输出预分配；外层 `multiprocessing.Pool` 按工况/样本并行，import numpy 前设 OMP/OPENBLAS/MKL/NUMBA 线程=1；scipy（expm、butter、Rotation）在外部预算后传入。
- 证据：codex/0214 `runtime.json`；codex/0569 `result.json`（单线程约 1 核·分）vs glm/0569 约 170 核·分；codex/0304 `code/run_all.py` 全流程单核 42 s；codex/0405 `code/run.sh` ~22 s vs glm/0405 墙钟超时；glm/0214 纯 numpy 未交付 T1/T3。
- 强度：已验证（4 篇）。
- 反例：极小任务 numba 编译开销无收益。

**P7 增量四元数半角遗漏**
- 结论：“归一化 [1,0,0,c]” 的转角是 2·atan(c)；姿态指令/误差四元数公式都写几何单元测试，发现倍角则字面/修正两版全流程跑。闭环常把它吸收，只在偏航误差统计上显现。
- 证据：claude/0304、codex/0304、glm/0304 `errata.md` 三方独立发现；codex/0304 `code/verify.py` eq25_geometric_test。
- 强度：单次观察（1 篇，三方一致）。
- 反例：无。

**P8 勘误判定只看标量自洽**
- 结论：候选公式版本的最大速度等标量常几乎相同；要与原图几何定量比对（矢量 PDF 抽曲线 + cKDTree 最近邻距离）再定主结果；多个勘误做全组合表。
- 证据：codex/0304 `errata.md` E1、`code/vector_digitize.py`；claude/0304 errata E2 选错被 grades/0304.md、grades_blind/claude/0304.md 扣分；grades_blind/codex/0304.md 认可 codex 的几何依据。
- 强度：单次观察。
- 反例：原图为位图或无轨迹图时，两版都跑、主结果按字面并标注不确定。

**P9 交付缺件、对比图损坏**
- 结论：产物先落地再写 README 数值；收尾跑审计脚本（引用文件存在、汇总与逐样本数组一致、MC 原始数组随交付）；并排图画布宽=左右之和，逐张目检复现侧完整、左右同一物理量。
- 证据：grades_blind/codex/0214.md（glm 无 result.json→D）；codex/0214 `code/audit_artifacts.py`；glm/0405 `code/run.py` side() 画布宽 bug（grades_blind/codex/0405.md）；grades_blind/codex/0304.md（把“正确区分坐标加速度图与比力指标”列为优点，反面即同名不同量并排会被扣）。
- 强度：已验证（3 篇）。
- 反例：无。

## 5. 评审关注点

- 单一真值模型覆盖全部目标；调参项少，逐项登记来源等级（原文/引文/替代/推测/调参）。（grades/0214.md、grades/0569.md，已验证（2 篇））
- 物理/数值单元检验齐全：效能矩阵有限差分、NDI 抵消误差、配平残差、步长/子步收敛、零动态、线性化频响对闭式传函。（codex/0214、codex/0569、codex/0304、claude/0405；已验证（4 篇））
- 冻结场景逐条遵守：是否配平、初始状态、抽样是否截断、延迟解释、指标口径与窗口；偏离必须登记并另跑遵从版。（grades_blind/codex/0569.md、grades_blind/*/0214.md）
- 自评按冻结判据逐条落地：任一主目标子项未达 A 门槛不自评 A；B 的定义是趋势/排序/稳定性一致、差异可解释，不要把 A 阈值当 B 门槛而自降为 C；保守而证据完整的自评会被上调。（grades/0214.md、grades/0569.md、grades/0304.md、grades/0405.md）
- 机理消融与敏感性（延迟解释、网格、入口点、噪声种子、阻力档位）各存独立 json 视为加分；“声称与图不符”“度量无效”“超时间盒”从 B 落 C。
- 评审口径差异：codex 盲评明显更严，同一产物可差一级；读代码的评审会抓控制律符号错。

## 6. 证据索引

| ID | 主题 | 关键文件 |
|---|---|---|
| 0214 | INDI 稳定性：条带理论 6DOF、z⁻¹、限幅作动器、紊流、配对 MC | codex/0214 `code/simulate.py`、`code/audit_artifacts.py`、`code/zero_dynamics.py`、`delay_sensitivity.json`、`grid_sensitivity.json`；claude/0214 `code/model.py`、`code/diag_act.py`、`errata.md`；grades/0214.md；grades_blind/{claude,codex,glm}/0214.md |
| 0569 | 固定翼 NDI/INDI/PINDI 角速率内环、延迟缓冲、失配 MC、LS 预测器 | codex/0569 `code/model.py`、`code/verify.py`、`code/calibrate.py`、`code/run_experiments.py`；claude/0569 `README.md`、`code/run_t2_variants.py`、`code/run_t3.py`；glm/0569 `code/run.py`；grades/0569.md；grades_blind/codex/0569.md |
| 0304 | 四旋翼 INDI 跟踪：线性化闭环状态空间、Butterworth ZOH、Newton 分配、矢量数字化 | codex/0304 `code/linear.py`、`code/nonlinear.py`、`code/verify.py`、`code/vector_digitize.py`、`code/run_all.py`；glm/0304 `code/linear_analysis.py`；claude/0304 `out/checks.json`；grades/0304.md；grades_blind/{codex,glm}/0304.md |
| 0405 | 多旋翼姿态 INDI 效率空间、离散闭环逐基向量探测、在线 LMS、固件时序审计 | claude/0405 `code/linear.py`、`code/sim.py`、`code/make_compare.py`；codex/0405 `code/linear_analysis.py`、`code/model.py`、`code/firmware_timing_audit.py`、`code/digitize.py`、`sources/provenance.json`；glm/0405 `README.md`、`code/run.py`；grades/0405.md；grades_blind/codex/0405.md |

可复用代码候选（源项目里的参考实现，未随包分发）：codex/0214 `code/simulate.py`、codex/0569 `code/model.py`+`code/verify.py`、claude/0405 `code/linear.py`、codex/0304 `code/linear.py`、codex/0214 `code/audit_artifacts.py`。

## 核验记录

- 2026-11-24 对抗核验（逐条回到 `repro/` 所引代码、README、errata 与评审文件核对）：核对 43 条（M1–M7、L1–L3、R1–R3、§3 表 15 行、P1–P9、§5 6 条）；删除 0；降级 1（§3 参数查找顺序：只有“逐项登记来源”有 3 篇证据，顺序本身改为单次观察）；更正 14（M1 证据表述、M2 证据范围、M3 限幅写法与纯速率限幅器不等价、M4 差分阈值、M6 残差成因、M7 饱和处理、R1 扰动侧别、R3 文件路径、§3 激励幅值、§3 缺失参数校准、P2 已给/缺失参数之分、P4 与 P8 评审出处、P9 证据表述）；隔离修正 1（P1 删除来自单篇结果的效应量“约 2 倍”）。
- 未发现方程符号错误留在卡内；M4 所述 glm/0569 两处符号错已逐行确认（`run.py` 第 82、193 行）。
