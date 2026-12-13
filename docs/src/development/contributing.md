# Contributing

Mems is experimental with no official release. Reset disposable development data after incompatible schema changes instead of adding legacy upgrade or backfill workflows. See [database lifecycle](./database.md).

## Local Development

```bash
uv sync
cp .env.example .env
docker compose up -d
uv run python scripts/init_db.py  # required before API/worker startup
uv run python -m mems.main
```

## Quality Checks

```bash
uv run pytest
uv run ruff check src/ tests/ scripts/
uv run mypy src/
npm --prefix docs ci
npm --prefix docs run build
```

## Contribution Flow

1. Create a feature branch
2. Keep changes focused and minimal
3. Add or update tests where needed
4. Ensure lint and tests pass
5. Open a PR that explains the motivation, behavior change, and verification steps

If your change affects integration flow, architecture meaning, or public APIs, update the docs site in the same PR.

SQL tests need dedicated PostgreSQL _test databases; other external dependencies use fakes. For docs, check both languages, internal links, and the actual API contract.
