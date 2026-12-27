# 评测与测试边界

项目仍处于研发实验阶段。以下结果记录了一套具体配置下的评测，不代表普遍的质量或性能保证，也没有验证生产运维、多副本行为或与模型无关的质量。

## OmniMemEval LoCoMo User Memory

2026 年 12 月 27 日，Mems 通过 OmniMemEval 完成 LoCoMo User Memory 全量评测。共 1,540 道题，search、answer、eval 三个阶段均全部成功，没有失败或跳过记录。

| 类别 | LLM-as-Judge | 题数 |
| --- | ---: | ---: |
| 单跳 | 90.73% | 841 |
| 多跳 | 58.51% | 282 |
| 开放域 | 64.58% | 96 |
| 时间推理 | 32.09% | 321 |
| 总体 | 70.97% | 1,540 |

其他回答指标为 F1 33.84%、ROUGE-1 38.02%、ROUGE-2 22.16%、ROUGE-L 36.33%、BLEU-1 24.84%、BLEU-4 11.07%、METEOR 40.35%。未报告 BERTScore 和语义相似度。搜索延迟均值为 288.7 ms，P95 为 389.9 ms；写入延迟均值为 54.3 ms，P95 为 92.2 ms。

本次配置的 top-k 为 20，答案生成和评审均使用 `workbuddy-ai/deepseek-v4.1-flash`。由于同一模型同时生成和评审答案，评分受模型与提示词配置影响。评审只运行一次，因此标准差为零不代表重复评测稳定。OmniMemEval checkout 含本地 Mems adapter 和评审解析器改动。应将结果视为 Alpha 阶段基线，若要与榜单结果直接比较，需要匹配完整配置。

实验报告给出的回答上下文 token 均值为 15,219，而详细 grades 文件聚合值约为 14,491。该统计差异尚待核实，在解决前不宜把上下文长度用于精确对比。

类别结果显示，直接事实问答较强，时间推理较弱。抽查的时间推理错误中，有些回答保留了“昨天”“下个月”等相对时间，而标准答案要求日历日期或月份。这是样本中观察到的错误模式，尚不能据此确定根因。多跳回答也有提升空间。建议结合每题检索证据检查，以区分检索遗漏和答案整合错误。

开发工作区中的逐题结果位于 `benchmark_reports/OmniMemEval/results/locomo/mems-omnimemeval_full_20261227/`，包括实验报告、逐题回答、评审结果与搜索上下文。搜索上下文包含基准原文，应按数据集材料妥善处理。

## 已有自动化验证

- 领域规则、提取 schema 与证据格式校验
- SQL 事务、savepoint 回滚、Outbox 重试与向量同步
- identity/namespace 隔离、分页与接口错误行为
- 词法索引与扫描参考的一致性、融合排序与完整记录预算

数据库测试需要专用 PostgreSQL _test 库；Redis、Qdrant、Embedding 与 LLM 使用 Fake。

## 尚需真实数据验证

Fake 响应不能衡量真实模型是否提取正确、召回是否满足业务问题，也不能证明生产并发性能。后续公开评测应同时提供数据集、模型与参数、运行步骤和结果，才能进行有意义的比较。

运行项目检查见[贡献指南](../development/contributing.md)。

## 固定候选评估 L2 贡献

在仓库根目录运行 `uv run python scripts/evaluate_l2.py candidates.jsonl.gz --top-k 8`。脚本只在本地读取 JSONL 或 gzip 压缩的 JSONL，不调用模型或存储服务。输入包含原文，请保存在私有目录。

每行是一道带标注的问题，使用同一精确分区、L0 过期后、融合前的候选。`id` 跨对话唯一，`evidence` 为标注的 L1 ID。五个数组按原始名次给出文档键。键由内部类型（`l1`、`summaries`、`events`、`facts`、`profiles`）与补零到 12 位的 ID 组成。记录需保留原正文、当前 SQL 来源以及 `source_hybrid` 使用的实体权重。仅凭最终检索响应无法还原这些候选。

```json
{"id":"example/0","evidence":[1],"documents":{"l1:000000000001":{"kind":"l1","id":1,"content":"每周两次。","source_l1_ids":[1]},"events:000000000002":{"kind":"events","id":2,"content":"小安每周跑步两次。","source_l1_ids":[1]}},"l1_vector":["l1:000000000001"],"l1_bm25":[],"l2_bm25":[],"l2_vector":["events:000000000002"],"entities":["events:000000000002"],"entity_weights":{"events:000000000002":0.5}}
```

`only_*` 在 L1 上只加入一种知识。`without_*` 从三路 L2 中移除一种知识后重排。`marginal_recall` 为完整召回率减去移除该类后的召回率。`direct` 统计直返位置、命中来源的题数和至少有一个正确来源未被其他类型（含 L1）覆盖的题数。过滤后不补候选，固定原有实体权重。不同类型的贡献会重叠，不能直接相加。问答质量另用相同题目、提示词和模型对照验证。

可指定 `--mode protected_hybrid` 或 `--mode subject_hybrid` 对照。后者需要原查询 `query`，以及每条画像、事件、事实从 SQL 实时读取并规范化后的 `named_subject`，无明确具名主体时填 JSON `null`。不要用说话人或事实对象代替。

## 对抗题独立评测

在本地运行 `uv run python scripts/evaluate_adversarial.py locomo10.json baseline/scored_answers.json candidate/scored_answers.json`。两轮须覆盖完整题集并使用相同评分规则。脚本在同一对话内以干扰选项、答案和证据集合配对，报告拒答准确率、改善与退步题数以及按配对加权的正常题 F1。`person_swap` 和 `same_person` 要求两题各只出现一位对话人姓名。`condition_swap` 排除问题文本未变的样本。无法归类的题保留在 `unclassified`。动作、时间、媒介按替换的英文词近似标注，允许重叠，仅用于分析。
