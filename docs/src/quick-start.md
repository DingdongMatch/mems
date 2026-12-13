# Quick Start

Run one memory through startup, remember, and recall. Mems is experimental with no official release; use disposable local development data.

## Requirements

- Python 3.12+ and uv
- Docker Compose for PostgreSQL, Redis, and Qdrant
- Node.js only for the optional console or documentation site

## 1. Install and configure

From the repository root:

```bash
uv sync
cp .env.example .env
```

Review local database, Redis, and Qdrant addresses in `.env`. The default sentence-transformers embedding provider may download a model on first use; alternatively configure an OpenAI-compatible service with `OPENAI_EMBEDDING_*`.

Leave `LLM_PROVIDER` empty to start without L2 distillation. To enable distillation, set `LLM_PROVIDER=openai` and the independent `OPENAI_LLM_*` settings. Embedding settings and distillation settings do not replace each other.

## 2. Start dependencies and initialize

```bash
docker compose up -d
uv run python scripts/init_db.py
```

Wait for dependencies to be ready before initialization. The first run creates the current empty schema; repeated runs preserve compatible data. API and worker startup only validate the schema, without creating tables or upgrading older databases.

## 3. Start and check the API

```bash
uv run python -m mems.main
```

Leave the server running. In another terminal:

```bash
curl http://localhost:8210/v1/mems/health
curl http://localhost:8210/v1/mems/status
```

Health returns 200 when the process is up. Status reports database, Redis, Qdrant, and pipeline health. Open `http://localhost:8210/docs` for interactive API docs. Status does not call models or validate extraction quality.

## 4. Remember the first memory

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
```

Expect HTTP 201 with `id`, `l1_id`, and `persisted_to_l1=true`. If L0 is unavailable, persistence can still succeed with `hot_cache_written=false`. Vectors and L2 knowledge are produced asynchronously.

## 5. Recall

```bash
curl -X POST http://localhost:8210/v1/memories/search \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "acme",
    "user_id": "user-42",
    "agent_id": "demo-agent",
    "query": "What do I like?"
  }'
```

Expect HTTP 200 with `results`. Write and recall use the same identity. Both omit namespace and select the default partition. Results are candidates; the caller chooses which ones to include in a prompt.

The optional `uv run python scripts/demo.py` writes sample data and demonstrates status and manual re-distillation. Re-distillation requires an enabled LLM and only processes data when archived sources exist.

## Reset local development data (destructive)

After an incompatible schema change, stop the API and every worker, then preview and execute:

```bash
uv run python scripts/reset_dev_state.py
uv run python scripts/reset_dev_state.py --yes
```

This clears the configured Mems SQL tables, Redis keys, vector collections, and L3 archive, then creates an empty schema. See [database initialization and reset](./development/database.md). There are no legacy upgrade or backfill scripts.

## Next steps

- Integrate an application: [Integration](./integration/overview.md) and [Identity](./integration/identity-model.md)
- Browse profiles and summaries: [Read L2 Knowledge](./api/knowledge-read.md)
- Inspect system data: [Read-only Console](./api/console.md)
- Develop Mems: [Contributing](./development/contributing.md)
