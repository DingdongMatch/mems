# Database initialization and reset

Mems is experimental and has no official release. Database schemas may change without a compatibility path. Use a fresh local database after an incompatible change; upgrade, migration, and historical backfill scripts are not provided.

## Initialize an empty database

Start PostgreSQL and review `DATABASE_URL` in `.env`, then run:

```bash
uv run python scripts/init_db.py
```

This creates the current tables, indexes, constraints, distillation schema marker, and ready lexical-index state. It also creates the configured L3 directory. Repeating the command validates a compatible database and preserves its data. An incompatible or incomplete database is rejected.

API and worker startup only validate the schema. They do not create tables, repair markers, or transform existing data.

## Check without changing data

```bash
uv run python scripts/init_db.py --check
```

This validates the schema without creating tables, markers, or storage directories. It does not verify every derived index row or call model providers.

## Reset disposable development state

Stop the API and **all workers**, then preview the configured targets:

```bash
uv run python scripts/reset_dev_state.py
```

Check the addresses and directory, then execute:

```bash
uv run python scripts/reset_dev_state.py --yes
```

The reset checks every target before deleting data. It then performs these steps in order:

| Storage | Deleted | Preserved |
| --- | --- | --- |
| Redis | `mems:*` keys and the configured L0 event stream | Other keys |
| Qdrant | `agent_*` collections | Other collections |
| L3 | Contents of the configured archive directory | The archive directory itself and other directories |
| PostgreSQL | All `mems_`-prefixed tables, including obsolete tables | Other tables |

The PostgreSQL step drops and recreates the current schema in one transaction. The only initial rows are the distillation schema marker and the ready lexical state; memory and pipeline tables are empty. The command creates no demo data, calls no model, and starts no service.

Only `APP_ENV=development` or `test` is accepted. Test environments require a database name ending in `_test`; such databases also require `APP_ENV=test`. The command stops on the first failure and can be rerun after fixing the cause. Deletions across Redis, Qdrant, L3, and PostgreSQL cannot be rolled back together.

## After a reset

Run `init_db.py --check`, then start the API and any standalone workers with the same code and configuration. Use [Quick Start](../quick-start.md) to write new test memories.

[L3 re-distillation](../api/redistill.md) is a knowledge operation: it re-extracts archived sources with the current model. It is not a database upgrade and cannot restore archives deleted by a reset.
