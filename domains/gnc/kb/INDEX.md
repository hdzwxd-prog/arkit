# 复现知识库索引 kb-v1 (2026-11-24)

> 领域：航空航天 GNC（制导、导航、控制）期刊论文的数值复现，不涉及任何模型研发。
> 来源：源项目头两批 50 篇论文复现的经验，经整理与对抗核验。卡片里的证据路径指向源项目的文件，未随包分发（每张卡开头有说明）。
> 隔离：本库只有方法和工程经验，没有任何论文的目标数值。写目标的智能体、评审都不读本库。

## 1. 怎么用（执行方开工前 10 分钟）

1. 读完本页（约 5 分钟）。
2. 按目标文件里的主题标签，在第 2 节查到对应的方法卡，读完；再按第 4 节读必读流程卡（至少 `missing-params-and-defaults`、`time-box-and-triage`、`figure-digitizing-and-compare-plots`）。
3. 本包只有卡片，没有随包的公共代码库：卡片里“值得做成公共模块”的函数要自己写并附最小测试。项目自己有代码库时，任务书会说明它在哪里、怎么 import，那时能用就不重写。
4. 用条目时看“强度”：`已验证` 可直接照做；`单次观察` 当起点，要自行核验；`有争议` 两种做法都跑。
5. `result.json` 里填 `kb_usage = {kb:"kb-v1", cards:[...], lib:[...], helpful:[条目号], wrong:[条目号+理由], missing:"本该有却没有的知识"}`。`cards` 写读过的卡名，`lib` 写用过的代码库函数（没有代码库就留空），条目号写成 `<卡名>#<条目标题或编号>`。
6. 不要改知识库里的任何文件；本篇的新经验由之后的提炼阶段另行整理。

## 2. 主题词表（标签 → 方法卡）

标签只用下表的词；没有合适的写 `new:<词>`。“—”表示 kb-v1 尚无专卡。

| 标签 | 读哪张卡（`kb/cards/`） |
|---|---|
| attitude-kinematics | attitude-kinematics-and-control |
| attitude-control | attitude-kinematics-and-control；nonlinear-robust-adaptive-control |
| sliding-mode-finite-time | nonlinear-robust-adaptive-control |
| adaptive-neural-control | nonlinear-robust-adaptive-control |
| prescribed-performance | nonlinear-robust-adaptive-control |
| fault-tolerant-control | nonlinear-robust-adaptive-control；attitude-kinematics-and-control |
| disturbance-observer | nonlinear-robust-adaptive-control；uav-path-following-standoff |
| incremental-ndi | indi-ndi-flight-control |
| robust-lmi-hinf | relative-motion-robust-lmi |
| hybrid-switching-control | quadrotor-control；uav-path-following-standoff；multi-agent-consensus-formation（混杂实现条目） |
| model-predictive-control | —（借用 collocation-pseudospectral-nlp 的 OCP 模板与滚动时域条目） |
| multi-agent-consensus | multi-agent-consensus-formation |
| formation-flying | multi-agent-consensus-formation；orbit-propagation-and-determination |
| relative-motion-rendezvous | relative-motion-robust-lmi |
| orbit-propagation-perturbation | orbit-propagation-and-determination |
| orbit-determination | orbit-propagation-and-determination |
| space-debris | space-debris-catalog-and-removal |
| low-thrust-trajectory | —（借用 indirect-shooting-homotopy 的对数障碍同伦、MEE 条目） |
| small-body-proximity | small-body-gravity-proximity |
| libration-point-orbit | — |
| convex-trajectory-optimization | convex-trajectory-optimization-scvx |
| pseudospectral-collocation | collocation-pseudospectral-nlp |
| indirect-shooting-homotopy | indirect-shooting-homotopy |
| powered-descent-landing | convex-trajectory-optimization-scvx；indirect-shooting-homotopy；rl-guidance-ppo |
| entry-hypersonic-guidance | —（高超声速纵向模型见 aircraft-flight-dynamics-modeling） |
| learning-based-guidance | rl-guidance-ppo；nn-optimal-control-imitation |
| differential-game-pursuit | differential-game-reachability-safety |
| reachability-safety-filter | differential-game-reachability-safety |
| uav-path-following | uav-path-following-standoff |
| quadrotor-control | quadrotor-control；indi-ndi-flight-control |
| aircraft-flight-dynamics | aircraft-flight-dynamics-modeling |
| kalman-filtering | kalman-filter-design-consistency |
| ins-gnss-navigation | ins-alignment-calibration；kalman-filter-design-consistency |
| gnss-signal-processing | gnss-signal-detection |
| vision-pose-estimation | vision-pose-estimation-metrics |
| system-identification | system-identification-fitting |
| flexible-tethered-dynamics | — |
| survey-claim-audit | vision-pose-estimation-metrics（综述论断核验条目）；playbook/critical-evaluation-and-grading |
| monte-carlo-robustness | playbook/monte-carlo-sensitivity-statistics |

## 3. 方法卡（`kb/cards/`，按领域问题）

| 卡 | 什么时候读 |
|---|---|
| `cards/attitude-kinematics-and-control.md` | 有四元数/MRP/对偶四元数、姿态误差定义、刚体姿态闭环；先核约定（标量前后、Hamilton/Shuster、主动/被动） |
| `cards/nonlinear-robust-adaptive-control.md` | 滑模、有限/固定时间律、预设性能漏斗、执行器饱和与故障、自适应 NN、扰动观测器 |
| `cards/indi-ndi-flight-control.md` | INDI/NDI 角速率内环、采样时序与代数环、作动器限幅、离散闭环频域分析、配对 MC |
| `cards/aircraft-flight-dynamics-modeling.md` | 固定翼/高超声速 6DOF 或纵向模型、条带理论、von Kármán 紊流、风三角、配平与线性化、人-机闭环 |
| `cards/quadrotor-control.md` | 多旋翼 SE(3) 几何控制、微分平坦前馈、旋翼气动、嵌套饱和与滞回混杂跟踪、控制分配 |
| `cards/multi-agent-consensus-formation.md` | 有限时间一致性、分布式观测器、航天器编队/集群、超监督混杂编队、匹配与指派、ZOH 通信采样 |
| `cards/orbit-propagation-and-determination.md` | 根数互换、J2/阻力/三体/高阶重力传播、大气密度、批最小二乘定轨、星历与 TLE |
| `cards/space-debris-catalog-and-removal.md` | SATCAT/GCAT 口径、NASA 解体模型、碎片演化 MC、寿命估算、激光/低推力离轨闭式分析 |
| `cards/relative-motion-robust-lmi.md` | CW/HCW 与 J2 相对运动、交会闭环、LMI/SDP 状态反馈、H∞ 核验、印刷矩阵审计 |
| `cards/convex-trajectory-optimization-scvx.md` | 动力下降无损凸化 SOCP、6-DoF SCvx/PTR、自由终端时间、状态触发约束、Clarabel/ECOS 设置 |
| `cards/collocation-pseudospectral-nlp.md` | LGR/LG 伪谱、HS 配点、多重打靶、CasADi/IPOPT、热启动与多起点、bang-bang 抖振、解的独立验证 |
| `cards/indirect-shooting-homotopy.md` | PMP 状态-协态、单/多重打靶、横截条件、光滑化与对数障碍同伦、批量 Newton |
| `cards/nn-optimal-control-imitation.md` | 用最优轨迹数据训练小 MLP 作反馈控制器；回归修正预报误差；数据集生成与泄漏防护 |
| `cards/rl-guidance-ppo.md` | PPO/元强化学习制导（着陆、小天体接近）；向量化环境、预算、平凡基线 |
| `cards/small-body-gravity-proximity.md` | 椭球/多面体/球谐引力、小天体旋转系动力学、形状模型获取、偏转与 MOID |
| `cards/differential-game-reachability-safety.md` | Apollonius 追逃、HJI 水平集/FMM、可达-规避集、CBF-QP 安全滤波、定理条件数值核验 |
| `cards/uav-path-following-standoff.md` | 向量场/预测型路径跟踪、风扰处理、移动目标对峙跟踪、仅测距环绕、区域切换 |
| `cards/kalman-filter-design-consistency.md` | EKF/误差状态 EKF/四元数 KF、信息滤波、自适应噪声、NEES/NIS 一致性 MC |
| `cards/ins-alignment-calibration.md` | 惯导粗/精对准、SINS 真值与 IMU 误差生成、磁强计-IMU 标定、GNSS/INS 组合、可观性 |
| `cards/gnss-signal-detection.md` | 导航信号盲识别、捕获与多普勒（含时间伸缩）补偿、欺骗检测判决区、实测数据子集 |
| `cards/vision-pose-estimation-metrics.md` | 单目航天器位姿 CNN 管线、相机投影约定、官方评分指标实现、综述/数据集论断核验 |
| `cards/system-identification-fitting.md` | 频域多正弦 MLE、GA 初始化、LMS/RLS/最小二乘辨识、离散更新函数精确线性化 |

## 4. 流程卡（`kb/playbook/`，跨领域，每篇都相关）

| 卡 | 什么时候读 |
|---|---|
| `playbook/missing-params-and-defaults.md` | **每篇必读**：缺参数的查找顺序、来源五级、开跑前冻结、领域默认值 |
| `playbook/time-box-and-triage.md` | **每篇必读**：时间盒（长度以任务书为准）内的先后顺序、偏差定位工具箱、何时停止调参 |
| `playbook/figure-digitizing-and-compare-plots.md` | **有原图对照就读**：矢量/栅格读图、逐曲线 RMS、三栏 compare 图规范 |
| `playbook/errata-and-dual-version.md` | 怀疑原文印刷错误、图表矛盾、公式不可运行时 |
| `playbook/critical-evaluation-and-grading.md` | 写自评与批判性评估前；评审常见扣分点 |
| `playbook/monte-carlo-sensitivity-statistics.md` | 有 MC、多种子、敏感性扫描、成功率/统计量判据时 |
| `playbook/substitute-data-and-reproduction.md` | 原始数据/机型/硬件不可得，要用公开数据或合成数据替代时 |

## 5. 十五条首要规则（只取流程卡中“已验证”的条目）

1. **缺参数按固定顺序查，查到即停，每级留出处**：原文全部位置 → 同文其他版本（含 arXiv 源码）→ 引文/前作 → 作者代码（固定 commit+SHA256）→ 公开标准模型 → 原图反推 → 领域默认 → 调参。（missing-params S1，9 篇）
2. **参数台账一参一行、五级来源**（原文/引文/替代/推测/调参），`param_sources` 计数由脚本统计，与 README 一致。（missing-params S6，7 篇）
3. **看结果前冻结**：主变体、种子、窗口、终止判据、度量定义、调参值写进台账再跑；事后改口径一律记调参。（missing-params S8；critical-evaluation P1，5 篇）
4. **字面版必须交付，主等级按字面版**；调参、反推、勘误版只能并列作诊断，需事后口径才达到的档位只写“勘误假设下可达”。（critical-evaluation P3，9 篇；errata E13）
5. **疑似勘误两版都跑**：字面版 + 最小修正版，开关做成参数字段，结果在表和 compare 图中并列；errata 每条写“疑似 + 数字证据 + 两版文件名”。（errata E1、E15、E16）
6. **印刷公式先独立核对再用**：解析雅可比/梯度/协态用中心差分或 AD 核对；展开式在大量随机点逐分量比对（比值 −1 为符号错）；印刷矩阵先算秩/条件数/正定性。（errata E4–E6）
7. **原图反推只取输入侧和几何不变量**（t=0 值、初始斜率、平台值、圆心关系）；数字化曲线只用于事后核验，不能拿论文输出当输入或拟合目标。（missing-params S4；figure 2.5；critical-evaluation N3）
8. **读图先分流，矢量优先**：`get_drawings` 有彩色路径走矢量；内嵌位图取原始像素；否则 ≥300 dpi 重渲染。只提取能按颜色分离的目标曲线，不写通用多曲线匹配器。（figure 2.1–2.3，7 篇）
9. **对比图三栏、同量程、真的看过**：原图裁图 | 复现 | 按原图标定叠加；复现侧手设与原图相同的 xlim/ylim，超窗部分另开放大窗并给数值；变体名与 README 逐字一致。（figure 3.1–3.5）
10. **时间盒前 1/3 先把全对象、全工况、全时长闭环跑通**，出 compare 图和 result.json 草稿，再做来源严谨化、勘误双版、敏感性和 MC。（time-box 2.3，5 篇）
11. **先量级估算、先平凡基线**：高增益律、力的相对量级先纸面估；“学习/自适应更优”类先跑常数增益/零动作/平凡回归基线，用零模型检验效果是否真来自方法。（time-box 2.1–2.2；critical-evaluation N1）
12. **知道何时停**：敏感性矩阵不改变偏差、没有一组参数能同时对上两个以上原文数、理想条件下界仍劣于原文、对称性锁死、子任务超自设上限——任一成立就停止追数，按字面版定级并写诊断。（time-box 2.6，≥8 篇）
13. **单命令入口**：`code/run.sh`（或等价的一条命令）启用项目的 Python 环境、在 import numpy 前把 OMP/OPENBLAS/MKL/NUMEXPR/NUMBA（及 Clarabel 的 RAYON）线程设 1，`Pool(≤核数上限)`，配置列表 + 按名缓存，重跑即续跑。（time-box 2.8；monte-carlo 2.6）
14. **数字全由脚本生成并可追溯**：README 的每个数字和定性词来自原始输出；汇总/CSV/run.log/manifest 放在交付目录里，放不进去的大文件写明位置和哈希（在别的机器上算的，带回后两端 md5 一致）；status、README、自评三处同一口径，自评取预注册判据各子项的最低档。（critical-evaluation R1、S1、S3，≥10 篇）
15. **MC 不挑选**：不挑种子、变体、场景，不事后剔除样本；均值、中位数、分位数同时报，逐种子达标与均值达标分开说；补充对照也要多种子；不连续点分段积分，捕获判定不只看步末。（critical-evaluation P2，8 篇；monte-carlo T1–T6、T10、T12–T13）

## 6. 版本

- 本版：kb-v1 = 22 张方法卡 + 7 张流程卡，不含代码库。
- 被 ≥2 篇标为 wrong 的条目在下次整理时降为“有争议”或删除。
