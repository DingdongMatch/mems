# Evaluation and Test Limits

Mems is experimental. The result below is a published run record for one configuration, not a general quality or performance guarantee. It does not validate production operations, multi-replica behavior, or model-independent quality.

## OmniMemEval LoCoMo User Memory

On December 27, 2026, Mems completed the full LoCoMo User Memory set through OmniMemEval. All 1,540 questions completed search, answer, and evaluation without failed or skipped records.

| Category | LLM-as-Judge | Questions |
| --- | ---: | ---: |
| Single-hop | 90.73% | 841 |
| Multi-hop | 58.51% | 282 |
| Open-domain | 64.58% | 96 |
| Temporal reasoning | 32.09% | 321 |
| Overall | 70.97% | 1,540 |

Additional answer metrics were F1 33.84%, ROUGE-1 38.02%, ROUGE-2 22.16%, ROUGE-L 36.33%, BLEU-1 24.84%, BLEU-4 11.07%, and METEOR 40.35%. BERTScore and semantic similarity were not reported. Mean search latency was 288.7 ms, with P95 at 389.9 ms. Mean write latency was 54.3 ms, with P95 at 92.2 ms.

The run used top-k 20 and `workbuddy-ai/deepseek-v4.1-flash` for both answer generation and judging. Because the same model produced and judged answers, the score is model- and prompt-dependent. There was one judge run, so the reported zero standard deviation is not a repeatability estimate. The benchmark checkout also contained local Mems adapter and judge-parser changes. Treat the result as an initial Alpha baseline, not as a directly comparable leaderboard result without matching the full setup.

The experiment report lists mean answer context tokens as 15,219, while the detailed grades file aggregates to about 14,491. This reporting discrepancy should be resolved before using context size as a precise comparison metric.

The category split points to strong direct fact answering and weaker temporal reasoning. A review of failed temporal examples found answers that retained relative phrases such as “yesterday” or “next month” when the gold answer expected a calendar date or month. This is an error pattern in sampled answers, not a confirmed root cause. Multi-hop answers also leave room for improvement. Inspect retrieved evidence alongside each answer to separate retrieval misses from answer synthesis errors.

The detailed local run artifacts are under `benchmark_reports/OmniMemEval/results/locomo/mems-omnimemeval_full_20261227/` in the development workspace. They include the experiment report, per-question answers, judge outputs, and search contexts. Search contexts contain benchmark source text and should be handled as dataset material.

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
