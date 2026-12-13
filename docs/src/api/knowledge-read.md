# Read L2 Knowledge

`GET /v1/knowledge` returns stored, structured user profiles and
source-derived summaries. It reads SQL directly and does not call LLM, embedding,
Redis, or vector services or trigger distillation. Use
[Query](/api/query) for ranked semantic recall.

## Request

All inputs are query parameters; no request body is used. Repeat `namespace` for each ordered segment and `include` for each section. Omit optional values instead of sending the string `null`.

```bash
curl -G http://localhost:8210/v1/knowledge \
  --data-urlencode 'tenant_id=tenant_demo' \
  --data-urlencode 'user_id=user_alice' \
  --data-urlencode 'agent_id=support_agent' \
  --data-urlencode 'include=profiles' \
  --data-urlencode 'include=summaries' \
  --data-urlencode 'profiles_limit=100' \
  --data-urlencode 'summaries_limit=10'
```

| Field | Required | Default | Meaning |
| --- | --- | --- | --- |
| `user_id` | yes | — | Non-blank user identity, 1–128 characters |
| `agent_id` | yes | — | Non-blank agent identity, 1–128 characters |
| `tenant_id` | no | `null` | Exact tenant identity, 1–128 non-blank characters if supplied; omitted matches only NULL tenant |
| `namespace` | no | `[]` | Exact path, up to 16 non-blank segments of at most 128 characters |
| `include` | no | `["profiles", "summaries"]` | Non-empty list with no duplicates; supported sections only |
| `profiles_limit` / `profiles_cursor` | no | `100` / omitted | Independent profile page |
| `summaries_limit` / `summaries_cursor` | no | `10` / omitted | Independent summary page |

Each section accepts `limit` from 1 to 100 and an optional opaque `cursor`
(up to 4096 characters). Unknown fields, including `session_id`, are rejected.
The canonical identity + namespace key must fit within 512 UTF-8 bytes.
Identity strings are matched as supplied, without whitespace trimming.

The caller must authorize identity and business context before making the request.
This public API uses the memory identity model, independently of console tenant
scope and console authentication. It never searches other agents or descendant
namespaces. An omitted namespace selects only the default partition.

## Response

```json
{
  "tenant_id": "tenant_demo",
  "user_id": "user_alice",
  "agent_id": "support_agent",
  "namespace": [],
  "profiles": {
    "items": [{
      "id": 21,
      "subject_kind": "owner",
      "subject": null,
      "category": "preference",
      "key": "response_style",
      "value": "Concise answers",
      "confidence": 0.95,
      "version": 2,
      "first_seen_at": "2026-11-20T08:00:00Z",
      "last_verified_at": "2026-11-26T09:00:00Z",
      "source_l1_ids": [101, 138]
    }],
    "has_more": false,
    "next_cursor": null
  },
  "summaries": {
    "items": [{
      "id": 35,
      "summary_type": "long_term",
      "content": "The user is developing memory infrastructure.",
      "created_at": "2026-11-26T09:10:00Z",
      "last_verified_at": "2026-11-26T09:10:00Z",
      "source_l1_ids": [138]
    }],
    "has_more": false,
    "next_cursor": null
  }
}
```

Only requested sections are present. Every returned section has `items`,
`has_more`, and `next_cursor` (null at the end). No global total is computed.
An empty partition returns HTTP 200 with empty item arrays. Reading cannot
trigger distillation; recently written sources may not have L2 knowledge yet.

Profiles contain only active assertions, ordered by `category ASC, key ASC, id ASC`.
Superseded history is excluded. Profile version is the assertion's stored version.
Summaries are ordered by `created_at DESC, id DESC`. Their timestamps describe
summary generation, not necessarily source-event order. Summary has no version
field. Existing entries are summaries of source material, **not a complete user
overview or guaranteed revisions of one summary**. Source IDs provide provenance;
the endpoint does not return original L1 bodies/messages, L3 paths, vector IDs,
sync errors, or fact/event/conflict details. Times use timezone-aware ISO 8601.
Responses use `Cache-Control: no-store`.

### Profile subjects

`subject_kind` is owner, named, or legacy_unknown; `subject` is nullable display text. Owner belongs to the exact identity/namespace; named denotes explicit attribution; legacy_unknown never implies inferred ownership. Ordering remains category/key/id.

## Pagination

Copy the corresponding `next_cursor` to `profiles_cursor` or `summaries_cursor`.
The two sections paginate independently. To continue just one, select only that
section in `include`. A cursor for a section excluded from `include` is rejected.
Cursors are bound to tenant/user/agent, namespace and section; changing those
conditions requires starting a new page sequence. The page limit may change.

Keyset pagination provides deterministic ordering for unchanged data. These are
live reads, not an export snapshot: concurrent distillation may add summaries or
replace active profile versions. Restart pagination to refresh the full view.
Cursors are pagination positions, not authorization credentials; every SQL read
reapplies the exact identity and namespace filters.

## Errors

- `422`: missing/invalid identity, oversized namespace, unsupported fields or
  sections, invalid page limit, or malformed/mismatched cursor.
- `500`: SQL read failed; response contains a generic `detail` and `request_id`.
  Failures are never represented as successful empty pages.
