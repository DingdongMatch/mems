# Lexical index

The lexical index speeds up keyword recall. It is a derived PostgreSQL projection; source memory and knowledge tables remain authoritative. A new database starts with an empty, ready index. No upgrade or backfill command is needed.

## Normal writes

Repositories update the projection in the same transaction as the source row, including savepoint rollback. Archived L1, inactive profiles/facts, and conflict logs are excluded. Changes to vector-sync status or source references do not retokenize unchanged text; recall hydrates current bodies and provenance from the source tables.

L1 and L2 use separate corpora. ASCII whole words and consecutive CJK bigrams feed exact BM25 scoring (`k1=1.2`, `b=0.75`). Native GIN indexes select candidates. Named subjects from profiles/facts/events and fact objects also support complete entity matching; aliases and relationship traversal are not inferred.

## Readiness and scan fallback

`QUERY_LEXICAL_BACKEND=indexed` is the default. An index that is not ready or has an incompatible tokenizer version falls back to a source-table scan. The fallback uses the same scoring rules. Setting `QUERY_LEXICAL_BACKEND=scan` explicitly is useful when comparing results during development. These are server settings, not request fields.

Do not mark a partial projection as ready or modify source rows with direct SQL while expecting the projection to remain current. After incompatible index changes or manual data experiments, [reset the development state](./database.md#reset-disposable-development-state). API startup never backfills historical data.

## Limits and verification

The current design targets partitions of up to roughly 10,000 records for development experiments. Statistics still inspect the scoped corpus; common terms can score many documents. This is a design target, not a published performance guarantee.

```bash
uv run pytest tests/test_retrieval_core.py tests/test_lexical_index.py
```

These tests compare indexed results with the scan reference and exercise partition isolation, transaction rollback, and fallback. SQL tests require a dedicated `_test` database. See [Recall](../api/query.md) for ranking and output budgets.
