你在为论文复现写**预注册目标**。只写目标，不复现、不写代码。
任务：完整读懂全文（文本 + 关键图页），按 roles/requirements.md 第 5 节格式写 outputs/target.md（{{LANGUAGE}}、简洁）。
要点：T1–T3 每条写原文图表编号与页码（p.N 形式）、要对上的数值（带原文数值，亲自从页图读数核过）、A/B 级判据；判据必须可量化、可由第三方据结果文件判定；只选主结果。标明论文类型；综述或依赖私有数据/硬件的按第 5 节第 5 条处理。
再写 outputs/meta.json：{"title_zh":"用{{LANGUAGE}}写的标题","paper_type":"{{PAPER_TYPES_INLINE}}","tags":["2–5 个，只能取自 inputs/kbtags.md 的词表，没有合适的写 new:<英文短词>"],"feasibility":"A|B|C|D","needs_gpu":false,"substitute":false,"datasets":[],"targets":["每条一句话"]}
（substitute：目标按"替代复现"写的填 true，这类最高评 B。）
隔离：你看不到知识库的方法卡，只有标签词表 inputs/kbtags.md。
写完即冻结。

目标必须是要独立算出来的数值结果（跑原文算例得到的轨迹、指标、曲线），不能是抄原文表格、读原图像素或核对文献一致性的静态核验；原文条件足够时不得以'超出本次范围'为由缩小算例。条件确实不足的，如实写明缺什么并按缺失程度降低可达等级，而不是改成静态核验。
