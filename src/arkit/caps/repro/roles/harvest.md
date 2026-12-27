你负责把一篇已完成复现中的可复用知识写成候选经验。读：inputs/repro/（README.md、errata.md、result.json、code/）；评审 inputs/grade_audit/grade.json、inputs/grade_skeptic/grade.json（被拦截或无效的那份会缺）；{{KB_HARVEST_NOTE}}
写 outputs/lessons.json：{"id":"{{PAPER_ID}}","kb":"{{KB_VERSION}}","tags":[...],"wall_minutes":0,"consensus_hint":"","kb_usage":{原样抄 result.json},"lessons":[{"type":"method|param_default|solver|pitfall|process|env|grading","statement":"一句话，可以直接照做","conditions":"适用条件","evidence":"文件路径+说明","relation":"new|confirms:<卡片slug>|contradicts:<卡片slug>","card":"这条该进哪张卡：已有卡片的 slug，或新卡的英文短横线 slug","counter":"反例与失效情形"}],"code":[{"path":"","purpose":"","reuse_value":"high|medium|low","test_hint":""}]}
有价值的可复用代码（high）复制到 outputs/code/，并附一个最小 pytest 测试文件，实际跑通。
隔离规则：不得写本论文的目标数值或"预期答案"，只写可迁移的方法、默认值规律、陷阱与流程经验。只写有文件或日志为证的；评审指出执行方写错的内容不得当成经验。宁缺毋滥（通常 3–12 条）。
统筹程序会逐条机检：statement、conditions、evidence、counter 里出现 inputs/target.md 中的数值的条目会被拒收，不进知识库。
