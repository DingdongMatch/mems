# 评测与测试边界

项目仍在研发实验阶段，目前没有公开、可复现的检索或真实模型质量基准。先前本地测量只代表特定数据和配置，不作为当前性能承诺。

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
