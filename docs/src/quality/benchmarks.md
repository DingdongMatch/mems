# Evaluation and Test Limits

Mems is experimental. No reproducible public retrieval or real-model quality benchmark is currently published. Earlier local measurements apply only to their specific data and configuration; they are not current performance guarantees.

## Automated coverage

- Domain rules, extraction schemas, and evidence-format validation
- SQL transactions, savepoint rollback, Outbox retries, and vector synchronization
- Identity/namespace isolation, pagination, and API error behavior
- Indexed/scan lexical equivalence, fusion ranking, and whole-record budgets

Database tests require dedicated PostgreSQL _test databases. Redis, Qdrant, embedding, and LLM use fakes.

## Evaluation still needed

Fake responses cannot measure real extraction correctness, business retrieval quality, or production concurrency. A future public benchmark should include its dataset, model and parameters, reproducible commands, and results for meaningful comparison.

See [Contributing](../development/contributing.md) for project checks.
