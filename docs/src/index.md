---
layout: home

hero:
  name: "Mems"
  text: "Layered memory for AI agents"
  tagline: "Experimental development, no official release. Store originals, recall evidence, and extract knowledge."
  actions:
    - theme: brand
      text: Quick Start
      link: /quick-start
    - theme: alt
      text: 中文文档
      link: /zh/

features:
  - title: "L0 Hot Memory Cache"
    details: "Redis-backed snapshots of recent sessions provide fast access to recent memories; the caller manages conversation context."
  - title: "L1 Episodic Memory Ledger"
    details: "SQL persists raw narratives and structured messages, with Qdrant vector copies; replayable and auditable, it is the source of truth for online memory."
  - title: "L2 Knowledge Distillation"
    details: "When an LLM provider is configured, a background pipeline extracts profiles, facts, events, and summaries from raw narratives."
  - title: "L3 Text Archive"
    details: "JSONL files keep archived source records readable and available for explicit re-distillation; retention depends on the configured storage and backups."
  - title: "Evidence Traceability & Versioning"
    details: "L2 knowledge retains source references; profiles and facts keep applicable version chains for inspecting the basis of a claim."
  - title: "L3 → L2 Re-Distillation"
    details: "After a model or pipeline change, manually re-extract archived sources to update L2 knowledge."
  - title: "Exact Memory Partitions"
    details: "Server-generated memory namespaces keep tenant, user, and agent partitions consistent across storage adapters; the caller application controls business authorization."
  - title: "Remember and Recall"
    details: "Third-party agents plug in with just Remember and Recall — no storage plumbing to manage."
---
