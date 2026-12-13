# What Is Mems

Mems is experimental memory infrastructure for AI agents. It stores useful material, returns relevant candidates, and optionally uses an LLM to extract structured knowledge. There is no official release or backward-compatibility promise for APIs and database schemas yet.

## The problem it addresses

Long-running agents accumulate conversations, preferences, project history, and events. Putting everything into a prompt becomes costly and makes conclusions hard to trace. Mems stores originals, recent caches, extracted knowledge, and archives separately, then recalls relevant records for a question.

For example, a user says “I like Rust and prefer concise answers”:

1. Remember persists the original in L1 and attempts an L0 cache write.
2. When an enabled LLM and a distillation trigger are available, L2 can retain preferences with source references.
3. Recall returns candidates for “Which language does this user prefer?”
4. The caller selects candidates, constructs a prompt, and generates an answer.

## Four layers

| Layer | Meaning | Purpose |
| --- | --- | --- |
| L0 hot cache | Recent snapshots with TTL | Fast access to recent memories |
| L1 episodic ledger | Original text and structured messages | Retrieval, audit, and evidence tracing |
| L2 distilled knowledge | Profiles, facts, events, and summaries | Reusable extracted information |
| L3 archive | Original records in JSONL | File reading and manual re-distillation |

“Episodic memory” names concrete experiences; “semantic knowledge” names assertions extracted from them. These are design analogies, not a claim to simulate biological memory. Plain-text archives support long-term readability and portability; actual retention still depends on backups and storage operations.

## Re-distillation

When L3 sources exist, manually call `POST /v1/redistillation-runs` to extract and reconcile them with the current model. A model change does not schedule a run. Deduplication considers content, model, pipeline, and context fingerprints; originals remain the basis for later extraction.

This is a knowledge operation, not a database upgrade. After an incompatible development schema change, use the [reset workflow](../development/database.md).

## Responsibility boundary

Mems stores and recalls memories. The caller owns authorization, conversation context, active plans, temporary variables, prompts, and final decisions. Recall scores indicate ranking rather than factual certainty; source references support verification.

Start with [Quick Start](../quick-start.md), continue to [Integration](../integration/overview.md), or inspect the [Architecture](./architecture.md).
