# 架构总览

Mems 用 PostgreSQL 保存在线权威数据，Redis 保存近期缓存，Qdrant 保存向量副本，JSONL 保存归档。本页描述当前实现；项目仍处于实验阶段。

## 存储分层

| 层级 | 数据 | 保存与读取规则 |
| --- | --- | --- |
| L0 / Redis | 按分区和 session 组织的快照 | TTL 过期；有界读取活跃快照 |
| L1 / PostgreSQL | 原文、消息、来源 identity、处理状态 | 每次写入新增；归档后仍可按 ID 读取 |
| L2 / PostgreSQL | 画像、事实、事件、摘要、证据和冲突日志 | 事务内对账，保留来源与适用的版本链 |
| Qdrant | L1 与有效 L2 向量 | 派生副本；查询命中须回查 SQL |
| L3 / JSONL | 归档原始记录 | 不参与在线搜索，可手动再蒸馏 |

身份与 namespace 精确选择分区，规则在各存储一致。业务授权由调用方完成，详见[身份模型](../integration/identity-model.md)。

## 写入与后台处理

```mermaid
sequenceDiagram
    participant C as 调用方
    participant A as 写入 API
    participant DB as SQL + Outbox
    participant R as Redis
    participant W as Outbox worker
    participant V as Qdrant
    C->>A: POST /v1/memories
    A->>DB: 同事务提交 L1 + Outbox
    DB-->>A: 已持久化
    A->>R: 尽力更新 L0
    A-->>C: HTTP 201 + Location
    W->>DB: claim 并读取当前记录
    W->>V: Embedding 后同步向量
    W->>DB: 启用 LLM 时提取、对账并提交 L2
```

L0 故障不会回滚已提交的 L1。Outbox worker 使用 claim、owner、租约续期和失败退避处理事件，API 默认在进程内启动它，也可独立运行。L2 更新在事务中入队向量事件，worker 同步时锁定并读取当前 SQL 行。

蒸馏通过写入触发，不依赖 cron：普通记录入队全局阈值检查，高重要度记录直接入队定向批次。LLM_PROVIDER 留空时不生成新蒸馏任务。详细提取约束见[蒸馏契约](../development/distillation.md)。

## 召回

```mermaid
flowchart LR
    Q[问题与精确分区] --> L1V[L1 向量]
    Q --> L1B[L1 BM25]
    Q --> L0[L0 BM25]
    Q --> L2[L2 BM25 + 向量 + 完整实体]
    L2 --> L2R[L2 内部 RRF]
    L1V --> R[全局 RRF]
    L1B --> R
    L0 --> R
    L2R --> R
    R --> B[来源加分与 L2 直返排序]
    B --> S[去重 + 来源重叠惩罚 + 整条字符预算]
    S --> C[返回记忆候选]
```

每路候选数不低于 top_k，默认 64。每请求最多生成一次查询 Embedding，供 L1/L2 两路复用。SQL 原文与精确分区过滤是权威；已归档 L1 和失效 L2 不参与召回。置信度、重要度、意图、新鲜度与验证衰减不额外加分。

词法投影在来源变更的同一事务维护；未就绪或版本不匹配时回退扫描。Redis、Embedding 或向量检索故障时可跳过相应候选，SQL 故障返回通用 500。完整排序和预算说明见[召回 API](../api/query.md)。

## 归档与手动再蒸馏

归档调度器默认每日 03:00 入队 archive_agent。worker 将符合 ARCHIVE_DAYS 的 L1 原子写入 JSONL，标记 SQL 已归档，并在同一 SQL 事务入队 vector_delete。同步与删除配合行锁，减少旧向量复活的竞态。

手动再蒸馏读取同分区 L3 原文，复用提取与确定性对账。内容、模型、流程和上下文四项指纹决定去重；成功来源独立提交，运行状态与计数保存到 SQL。更换模型不自动启动任务。详见[再蒸馏 API](../api/redistill.md)。

## 代码层次

| 目录 | 职责 | 依赖约束 |
| --- | --- | --- |
| domain | 实体、值对象、纯规则和端口 | 不依赖基础设施 |
| application | 写入、召回、蒸馏、归档等用例编排 | 通过注入的领域端口工作 |
| infrastructure | SQL、Redis、Qdrant、模型与文件适配器 | 实现领域端口 |
| interfaces | API、依赖注入和后台装配 | 组合具体实现与应用服务 |

## 数据表与开发生命周期

| 分组 | 主要表 |
| --- | --- |
| L1 | mems_l1_episodic |
| L2 | mems_l2_profile / fact / event / summary / evidence / conflict_log |
| L3 | mems_l3_archive |
| 检索投影 | mems_lexical_document、mems_lexical_state |
| 异步与再蒸馏 | mems_outbox、mems_redistill_progress、mems_redistillation_run |
| 结构标记 | mems_distillation_schema |

source_l1_ids 与 supersedes_id 为逻辑引用，不能据此假设数据库外键完整性。API/worker 只校验当前结构；空库显式初始化，不兼容开发库显式清空。见[数据库生命周期](../development/database.md)。

默认部署面向单机实验。SQL 测试需要专用 PostgreSQL _test 库，其他外部服务使用 Fake；测试不衡量真实模型质量或生产规模性能。
