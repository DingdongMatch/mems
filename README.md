# Mems

[![Tests](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml)
[![Lint](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml)
[![Type Check](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml)

> A layered, self-distilling, century-scale memory system for AI agents.

Mems is an industrial-grade memory infrastructure for AI agents. Through a four-layer hot/cold-decoupled architecture, it provides a memory foundation with personality consistency, low-cost retrieval, and structured evolution.

[中文](README_zh.md)

Docs: https://dingdongmatch.github.io/mems/

## Core Design Philosophy: Why Mems

Unlike a single-layer vector database or basic RAG stack, Mems is designed to control memory entropy in long-running agents:

- **⚡ Instant working memory (L0)**: Redis-based high-speed context cache that ensures millisecond-level response within the current session.
- **🧠 Asynchronous knowledge distillation (L2)**: An automated LLM pipeline that extracts stable semantic facts from raw L1 narratives, enabling evolution from experience to cognition.
- **🔍 Evidence grounding**: L2 distilled outputs stay strongly linked to the original L1 source material, avoiding black-box knowledge and keeping every inference traceable.
- **📜 Century-scale archive (L3)**: A text-first strategy that turns ultra-long-term memory into persistent JSONL files, resisting hardware turnover and format obsolescence.
- **🛡️ Consistent memory partitioning**: Tenant/User/Agent identity and optional caller-provided namespace paths are applied across storage adapters; business authorization stays in the caller application.
- **🔌 Atomic integration**: An extremely compact API design centered on `Remember -> Recall`.

## Architecture Snapshot

```text
Third-party Agent
  |-- POST /v1/mems/write --> L1 SQL + Outbox (durable master record)
  |                           |-- L0 Redis (best-effort hot cache + optional output stream)
  |                           |-- L2 distilled knowledge (profiles/facts/events/summaries)
  |                           `-- L3 JSONL archive
  |-- POST /v1/mems/query --> L0 + L1 + L2 hybrid recall
  `-- GET /v1/mems/status | /v1/mems/health --> health and pipeline metrics
```

## Quick Start

```bash
uv sync
cp .env.example .env
docker compose up -d
python scripts/init_db.py
uv run python -m mems.main
curl http://localhost:8210/v1/mems/health
```

Application startup initializes the schema but never clears existing data. To
rebuild a local development environment, stop the app and explicitly run:

```bash
uv run python scripts/reset_dev_state.py --yes
```

This destructive command drops the configured database tables, clears the
configured Redis database, removes L3 files and all Qdrant collections, then
recreates the schema. It is for development only.

## Operations Console

The global, read-only Ant Design console includes overview, Agent profiles, pipeline,
archives, and service health. Build it before starting or restarting the API:

```bash
cd console
npm ci
npm run build
cd ..
uv run python -m mems.main
```

Open http://127.0.0.1:8210/console/. For frontend development, run
`npm run dev` in `console/` and open http://127.0.0.1:8219/console/; Vite proxies
API requests to port 8210. Real data is the default.

Leave `CONSOLE_TENANT_ID` unset to observe all tenants, including SQL NULL-tenant
records; set it to restrict the console to one tenant. Configure `CONSOLE_ACCESS_TOKEN`
for shared Bearer authentication; production refuses console access without it.
V1 has no write actions or manual distillation, and profile details show L2
summaries and source IDs. See [Console setup](console/README.md) and the
[Console API guide](docs/src/api/console.md) for access and observation limits.

## 5-Minute Demo

With the API running (see Quick Start), try the memory loop end to end:

```bash
uv run python scripts/demo.py
```

The demo writes a memory, recalls it, shows the pipeline status, and triggers a
re-distillation (a no-op until records are archived).

## Current Status

Mems is at **v0.1 (early stage)**. The core pipeline — write, recall, distill,
archive, and re-distill — works and is covered by unit tests, but the project is
**single-node oriented**:

- default storage is PostgreSQL
- the archive scheduler is in-process; the outbox worker runs in-process by
  default but can be split out with `python -m mems.worker`; multi-replica
  deployments are not fully supported yet
- benchmark numbers come from our self-designed scenarios, not public benchmarks

Feedback, issues, and contributions are welcome.

Docs site local dev:

```bash
cd docs
npm install
npm run dev
```

## Write And Memory Query Example

```bash
curl -X POST http://localhost:8210/v1/mems/write \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "session_id": "demo-session",
    "messages": [
      {"role": "user", "content": "Remember that I like Rust"},
      {"role": "assistant", "content": "Got it."}
    ]
  }'
```

```bash
curl -X POST http://localhost:8210/v1/mems/query \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "query": "What do I like?"
  }'
```

## L0 Memory Output Pipeline

Mems can publish every L0 memory write as an event to a Redis Stream, so you can
consume memories with your own code (mirroring, dashboards, downstream
workflows). The pipeline is **disabled by default**:

```bash
L0_PIPELINE_ENABLED=true        # default: false
L0_PIPELINE_STREAM=mems:l0:events
L0_PIPELINE_MAXLEN=10000
```

Consume with any Redis client:

```bash
redis-cli XREAD COUNT 10 STREAMS mems:l0:events 0
```

Each event carries `event_type` (`write`/`append`), the identity fields, the
`content` snapshot, and a JSON-encoded `messages` buffer. Publication is
best-effort: a stream failure never blocks `POST /v1/mems/write`. See
[L0 Output Pipeline](docs/src/integration/l0-pipeline.md) for the full format
and consumer-group examples.

## L3 → L2 Re-Distillation: Memory That Evolves With The Model

Mems' highlight: the **archive is not a dead end**. When the underlying LLM gets
stronger, you can re-distill archived memories so long-term knowledge upgrades
to what the current model can extract:

```bash
curl -X POST http://localhost:8210/v1/mems/redistill \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent"
  }'
```

`tenant_id`, `user_id`, and `agent_id` are required. An optional `namespace`
selects an exact partition; omitting it selects that identity's default
partition, not all child paths. An empty JSON object (`{}`) returns HTTP 422.

Canonical identity + namespace keys are limited to 512 UTF-8 bytes (HTTP 422 above the limit). Re-distillation requires LLM_PROVIDER=openai; failed sources consume the batch budget and return success=false with attempted and failed counts.

Archived JSONL keeps the full raw memory, so re-distillation reads from L3,
re-runs extraction + reconciliation with the current `OPENAI_MODEL`, and upgrades
L2 non-destructively through the version chain (`supersedes` + conflict log).
Records are deduplicated by content fingerprint + model, so a model upgrade
automatically queues old data for re-distillation. See
[What Is Mems](docs/src/introduction/what-is-mems.md) for the closed-loop story.

## Core KPIs & Benchmark

Mems measures its own quality with **retrieval-layer KPIs** — memories must be
found accurately, quickly, and safely. RAGAS end-to-end scores are reference
only: they depend on the external answer model and are not used to grade Mems
itself.

### Core KPIs (Mems itself, 2026-08-06)

| KPI | Value | Meaning |
| :--- | :--- | :--- |
| L1 recall@k | 1.0000 (43/43) | expected episodic evidence is always recalled |
| L2 recall@k | 1.0000 (43/43) | distilled knowledge is always recalled |
| MRR (L1/L2) | ≈0.72 | evidence ranks ~1.4 on average |
| Query latency | 20–50 ms | online recall stays millisecond-level |
| Hygiene gates | all pass | L0 hit / archive exclusion / identity isolation |

### End-to-End Reference (RAGAS, 2026-08-06)

| Metric | Score |
| :--- | :--- |
| **Context Recall** | **1.0000** |
| **Faithfulness** | **0.7188 ± 0.3184** |
| **Answer Relevance** | **0.6495 ± 0.1851** |

43/43 cases passed. Faithfulness / answer relevance vary with the external
answer model and judge model; they are tracked as regression references, not
core KPIs.

## License

Licensed under the Apache License, Version 2.0. See `LICENSE` for details.
