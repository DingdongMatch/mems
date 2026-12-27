# Mems

[![Tests](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/tests.yml)
[![Lint](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/lint.yml)
[![Type Check](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml/badge.svg)](https://github.com/DingdongMatch/mems/actions/workflows/typecheck.yml)

> Layered memory infrastructure for AI agents.

Mems stores memories, recalls relevant evidence, and distills source material into profiles, facts, events, and summaries. The caller manages conversation context, prompts, task state, and final decisions.

**Status: experimental development; no official release.** APIs, configuration, and database schemas may change. Development data is disposable: use a clean database when the schema changes. There are no database upgrade, migration, or historical backfill scripts. The package version identifies development builds, not a stable release.

**Alpha deployment boundary:** the public memory APIs do not provide built-in authentication or authorization. Do not expose them directly to untrusted networks. Put them behind an authenticated gateway and authorize identity and namespace values in the calling application. Console access-token settings protect only the console. The documented setup targets local, single-node experiments; production operations and multi-replica behavior have not been validated.

[中文](README_zh.md) · [Documentation](https://dingdongmatch.github.io/mems/)

## How it works

| Layer | What it keeps | Storage |
| --- | --- | --- |
| L0: hot cache | Recent memory snapshots with a TTL | Redis |
| L1: episodic ledger | Original memory text and structured source messages | PostgreSQL, with Qdrant vector replicas |
| L2: distilled knowledge | Profiles, facts, events, summaries, and source references | PostgreSQL, with Qdrant vector replicas |
| L3: archive | Original records for long-term reading and manual re-distillation | JSONL files |

A write commits L1 and its Outbox events in one transaction, then attempts the L0 cache update. A worker synchronizes vectors, distills knowledge when enabled, and archives older records. Recall combines L0/L1/L2 candidates using lexical and vector retrieval. SQL is the authority for persistent records.

Recall uses one fixed hybrid ranking: L2 vector matches support their L1 sources; a useful L2 result can be protected from omission; and clearly conflicting named subjects are discounted. L0/L1/L2 lexical and vector candidates remain in the same exact identity partition. LoCoMo regression selected this algorithm over the prior source-only hybrid, but is not independent evidence of universal optimality.

Tenant, user, agent, and optional namespace paths select an exact memory partition. The caller must authorize that identity and business context before calling Mems.

## Run locally

Requirements: Python 3.12+, uv, and Docker Compose. Node.js is needed only for the optional console or documentation site.

```bash
uv sync
cp .env.example .env
# Review local storage and model settings in .env.
docker compose up -d
uv run python scripts/init_db.py
uv run python -m mems.main
```

In another terminal:

```bash
curl http://localhost:8210/v1/mems/health
curl http://localhost:8210/v1/mems/status
```

Open `http://localhost:8210/docs`. Health checks process liveness; status reports storage health and pipeline metrics.

The default embedding provider uses sentence-transformers and may download a model on first use. For OpenAI-compatible embeddings, configure the independent `OPENAI_EMBEDDING_*` settings. Distillation is disabled when `LLM_PROVIDER` is empty; enable it with `LLM_PROVIDER=openai` and `OPENAI_LLM_*` settings. Recall and writes also work without L2 distillation.

The default setup targets local, single-node experiments. Outbox workers can run separately with `uv run python -m mems.worker`; multi-replica deployment and production operations still need validation.

## Remember and recall

```bash
curl -X POST http://localhost:8210/v1/memories \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "session_id": "demo-session",
    "content": "I like Rust and prefer concise answers."
  }'

curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "query": "What do I like?"
  }'
```

Remember returns HTTP 201 with a resource Location. Recall returns ranked candidates; the caller decides which ones to use. Both requests must use the same identity and namespace. With no namespace, only that identity's default partition is selected.

For an end-to-end script, run `uv run python scripts/demo.py`. It writes sample data; manual re-distillation requires an enabled LLM and archived sources.

## Other capabilities

| Need | Entry point |
| --- | --- |
| Read one original memory, including archived records | `GET /v1/memories/{id}` |
| Browse stored profiles and source summaries without an LLM call | [GET /v1/knowledge](docs/src/api/knowledge-read.md) |
| Re-extract archived sources using the current model | [POST /v1/redistillation-runs](docs/src/api/redistill.md) |
| Consume best-effort L0 write events | [Optional Redis Stream output](docs/src/integration/l0-pipeline.md) |
| Inspect system health and pipeline progress | [Read-only console](console/README.md) |

Changing the model does not schedule re-distillation. Trigger it manually; deduplication uses content, model, pipeline, and context fingerprints. Re-distillation updates L2 knowledge and is separate from database schema changes.

To build the optional console, run `npm ci` and `npm run build` in `console/`, then restart the API and open [the console](http://localhost:8210/console/). See its guide for tenant scope and access tokens.

## Development database lifecycle

Initialize once with `uv run python scripts/init_db.py`. Repeating it checks the current schema and preserves compatible data. The `--check` option is read-only. API and worker startup only validate the schema.

After an incompatible schema change, stop the API and every worker, preview the reset targets, then clear the local development state:

```bash
uv run python scripts/reset_dev_state.py
uv run python scripts/reset_dev_state.py --yes
```

Reset deletes all `mems_`-prefixed SQL tables, including obsolete tables, then creates the current empty schema. It also clears Redis `mems:*` keys and the configured event stream, Qdrant `agent_*` collections, and the configured L3 directory contents. Other tables, keys, and collections are preserved. It accepts only development/test environments and stops at the first failure; deletions across stores cannot be rolled back together.

Details: [database initialization and reset](docs/src/development/database.md).

## Development and documentation

```bash
uv run pytest
uv run ruff check src/ tests/ scripts/
uv run mypy src/
npm --prefix docs ci
npm --prefix docs run build
```

SQL tests require a dedicated PostgreSQL database ending in `_test`. Redis, Qdrant, embedding, and LLM use fakes. These tests verify behavior, isolation, and transactions; they do not establish real-model extraction quality or production performance. A full OmniMemEval LoCoMo User Memory run completed all 1,540 questions with a 70.97% LLM-as-Judge score. Single-hop QA scored 90.73%, while temporal reasoning scored 32.09%. This result applies only to the tested model and configuration and is not a quality or performance guarantee. See [benchmark results and limits](docs/src/quality/benchmarks.md).

Start with [Quick Start](docs/src/quick-start.md), then [Integration](docs/src/integration/overview.md) and the API guides. Internal design and draft protocol ideas live under the documentation site's design section.

## License

[Apache License 2.0](LICENSE).
