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

## Measure L2 contributions on frozen candidates

Run `uv run python scripts/evaluate_l2.py candidates.jsonl.gz --top-k 8` from the repository root. The script reads plain or gzipped JSONL locally. It does not log document content or call any service. Keep the input private because it contains original text.

Use one row per evidence question from one exact partition, before fusion, with L0 expired. `id` must be unique across conversations. `evidence` holds gold L1 IDs. The five arrays list document keys in rank order. Keys combine the internal kind (`l1`, `summaries`, `events`, `facts`, `profiles`) and a zero-padded 12-digit ID. Supply the original content, current SQL source IDs and the precomputed entity weights used by `source_hybrid`. A final search response alone cannot reconstruct these lists.

```json
{"id":"example/0","evidence":[1],"documents":{"l1:000000000001":{"kind":"l1","id":1,"content":"Twice a week.","source_l1_ids":[1]},"events:000000000002":{"kind":"events","id":2,"content":"Ann runs twice a week.","source_l1_ids":[1]}},"l1_vector":["l1:000000000001"],"l1_bm25":[],"l2_bm25":[],"l2_vector":["events:000000000002"],"entities":["events:000000000002"],"entity_weights":{"events:000000000002":0.5}}
```

`only_*` adds one type to L1. `without_*` removes one type from all three L2 routes before reranking. `marginal_recall` is full recall minus recall without that type. `direct` counts returned slots, questions with a matching source and questions with at least one matched source absent from every other type, including L1. Frozen candidates are never replenished and entity weights stay fixed. Marginal contributions can overlap. This measures retrieval. Assess answer quality separately with identical questions, prompts and models.

For a controlled comparison add `--mode protected_hybrid` or `--mode subject_hybrid`. The latter requires the original `query` and a normalized `named_subject` on every profile, event and fact. Supply JSON `null` for an unattributed record. Use the hydrated document's value, never the speaker or the fact object.

## Compare adversarial questions

Run `uv run python scripts/evaluate_adversarial.py locomo10.json baseline/scored_answers.json candidate/scored_answers.json` locally. Use complete, identically scored runs. The script pairs each distractor with an answer and evidence set in the same conversation. It reports refusal accuracy, gains, losses and original-question F1 per pair. `person_swap` and `same_person` require one speaker name per question. `condition_swap` excludes unchanged question text. Ambiguous matches remain in `unclassified`. The action, time and medium slices use changed English tokens and may overlap. These diagnostics never participate in ranking.
