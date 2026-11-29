# Console API

The Ant Design console is a global, read-only operations tool. It reads existing PostgreSQL projections and dependency health. It exposes no manual distillation, edit, delete, replay, raw-memory or archive-download action.

## Run

Start the Mems API on 8210. For frontend development, run cd console && npm ci && npm run dev and open http://127.0.0.1:8219/console/. Vite proxies /v1 to the API, without enabling CORS.

Build with cd console && npm ci && npm run build before starting/restarting the API to serve the static console at http://127.0.0.1:8210/console/ including page deep links. CONSOLE_STATIC_PATH defaults to console/dist and accepts an absolute deployment path. Live data is the default; VITE_USE_MOCK=true explicitly enables isolated demo mode.

## Access boundary

Unset CONSOLE_TENANT_ID enables global observation across all tenants, including SQL NULL-tenant records. Setting it restricts console access to that exact tenant. Do not set an empty string. In global mode, tenant_id narrows the query to one tenant; tenant_is_null=true selects only NULL-tenant data. Supplying both returns 422. When a tenant is configured, requests outside that boundary return 403.

CONSOLE_ACCESS_TOKEN enables shared Bearer authentication for every console endpoint. Production refuses console access with 503 until a token is configured. Development without a token allows local access. CONSOLE_ENABLED=false returns 404. The browser requests a token at runtime and stores it only in sessionStorage; do not put it in VITE_* variables or URLs. This does not change authentication for the public memory API. Replace get_console_principal to integrate enterprise SSO and per-operator audit identity; shared-token access uses internal-operator.

Unfiltered directory and aggregate views cover all tenants/users/partitions within the access boundary. In global mode, selecting agent_id requires tenant_id or tenant_is_null=true; the frontend supplies the selected identity’s tenant automatically. user_id binds exactly (omitted means NULL), as does namespace (omitted means default partition). Repeated namespace parameters pass path segments, require an agent, and never include descendants. The canonical identity/namespace limit is 512 UTF-8 bytes.

## GET endpoints

All paths use the /v1/console prefix.

| Path | Filters | Result |
| --- | --- | --- |
| /overview | window=24h/7d/30d, identity | Rolling-window L1 writes, committed archive batches, memory/knowledge counts, organization-owned Outbox distribution, recent L1 states and Agent previews |
| /agents | query, user_id, agent_id, namespace, limit, cursor | Full identity/partition directory, L1/L2 counts, distinct evidence count, latest summary and highest active Profile version |
| /agents/{agent_id}/knowledge | user_id, namespace, type=summary/profile, limit, cursor | Defaults to long-term summaries and source L1 IDs; explicit profile projects active profile values and versions |
| /pipeline | identity | Layer counts, pending/failed counts, oldest pending timestamp, Outbox distribution and 20 recent L1 state snapshots |
| /outbox-events | status, event_type, identity, limit, cursor | Safe event metadata; no payload, raw owner or exception |
| /outbox-events/{event_id} | identity | Safe detail plus lease_until; 404 when absent or outside scope |
| /archives | identity, start_date, end_date, limit, cursor | Committed archive metadata in [start_date,end_date), without server paths or source text |
| /services | current observation scope | Dependency health, current-process worker/scheduler observations and non-secret configuration |

Global distill_due triggers appear in global event lists and counts, but are excluded from tenant-scoped queries. aggregate_id is an irreversible ref digest, not the internal aggregate key.

Collections/aggregates include generated_at (UTC ISO 8601), organization_id, all_tenants, status and checks. all_tenants=true means global scope; organization_id=null with all_tenants=false means only NULL-tenant data. Collections also return items, next_cursor and has_more. limit defaults to 20 and is bounded to 1–100. Opaque cursors bind the endpoint, organization, identity and filters; reset them when filters change.

## Metric semantics and limits

l1_new counts committed L1 records, not HTTP calls. pending_vector/failed_vector count non-archived L1 rows by vector_status. pending_distill counts undistilled, non-archived L1 rows, including when LLM distillation is disabled. pending_archive counts age-eligible L1 rows, not archive batches. archive_records sums committed L3 batch record_count; archive_batches_new counts committed batches in the window. No unmeasured completion percentage is invented.

L2 totals include active Profile/Fact, Event and Summary. Agent source_count counts distinct evidence IDs across current L2 records. recent_failures counts entries becoming dead within the window.

L0 count is null: Redis health is checked without scanning sessions. Independent worker heartbeat/count is not collected; only the current API process task is observed. Embedding/LLM checks show configuration and never perform inference or billable requests. Traces are latest durable states, not per-attempt histories. Summary has no version column (version=null); the Agent directory version is the highest active Profile version. Archive source_pointer_complete=null means unverified, not 100% complete.

## Errors and privacy

Database failure returns 200 with degraded status, null unknown metrics, empty lists and checks.database. Other dependency failures preserve available SQL metrics. Event detail returns 503 if its database cannot be read, rather than pretending the event is absent.

401 requires authentication; 403 denies expansion beyond a configured tenant; 404 is absent/invisible/disabled; 422 covers invalid scope, date range or cursor. Unexpected 500 errors contain a generic message and request_id. Console responses never include raw L1/messages, arbitrary payloads, original errors, canonical namespace keys or archive paths, and their bodies are excluded from HTTP debug logging. Read audits record principal, identity, a namespace digest and request ID.
