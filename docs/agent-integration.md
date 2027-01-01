# RemiHub Agent integration

RemiHub remains the public-facing application. Its React application, including
`AgentScreen`, `AgentBacklog`, review controls, Codex usage views, and the
Agent-specific API client, stays in `frontend-web/` and is built by the normal
RemiHub frontend release.

The Agent's server-side implementation is owned by the private
[`Remmy14/RemiHub-Agent`](https://github.com/Remmy14/RemiHub-Agent) repository.
That repository owns the Agent API, card/backlog/history services, planning and
implementation workers, review and validation, Codex usage collection,
deployment orchestration, Android deployment tooling, Agent service units, and
Agent schema migrations. RemiHub releases do not install, replace, or roll back
those services or source files.

## Request boundary

- The portal sends its existing `/agent/*` requests to RemiHub.
- RemiHub validates the Firebase identity and administrator role using its
  normal public API authentication.
- `backend/routers/agent_proxy.py` removes the bearer token and signs the
  authenticated identity and request details with the private proxy key.
- The independent Agent API accepts only a recent, valid signed administrator
  context. Its service listens on loopback, so the Agent API is not a public
  authentication entry point.
- The browser API contract and portal routes stay unchanged. Portal UI changes
  follow the RemiHub web release; Agent backend and infrastructure changes
  follow the independent Agent release lifecycle.

The proxy target and signing key path are delivered to RemiHub through its
systemd service configuration and credential mechanism. Secret values do not
belong in this repository or in frontend configuration.

## Health and database ownership

The Agent API `/health` response reports service health and whether an Agent
backend deployment is active. RemiHub's Health Monitor reads that response over
loopback; it does not query Agent card or run tables directly.

Agent tables remain in the existing PostgreSQL `agent` schema. The Agent
repository owns their migration source and `public.agent_schema_migrations`
ledger. The one-time legacy history transfer is performed by the Agent
migration runner. RemiHub's application migration runner owns only application
migrations after that transfer. No Agent or application records are copied or
reset during the handoff.

## Operational ownership

Use `RemiHub-Agent` for Agent backend, worker, service, deployment, migration,
validation, review, and release changes. Use `RemiHub` for the portal, public
API/authentication, and other application features. The established application
promotion procedure remains documented and operated from the Agent repository;
its deployment workers continue to manage RemiHub application releases without
making the Agent runtime part of an application release.
# Codex weekly pace preference (backend and portal)

The existing authenticated `GET /portal/preferences/quick-access?include_pace=true` response adds
`pace_tolerance_points` (integer, effective default `2`) and
`pace_tolerance_is_set` (boolean). Its existing `shortcuts` field and ordered
shortcut behavior are unchanged. GET without that query keeps the exact legacy
response and does not touch pace storage. `PUT` to the same route accepts exactly one of
`shortcuts` or `pace_tolerance_points`. Tolerance values must be whole integers
from 0 through 100; booleans, strings and fractions are invalid. A tolerance-only
request never creates or updates a Quick Access row.

`PUT {"pace_tolerance_points": 4}` explicitly saves the current authenticated
user's value. `PUT {"pace_tolerance_points": 4, "import_if_unset": true}` imports
only when that user's server preference is absent; it atomically returns the
stored winner if another request saved first. The client does not send a user ID.
This route retains the existing authenticated per-user boundary. Agent quota
data remains administrator-only. Native clients may read these additive fields;
older clients may continue sending only `shortcuts`.

The server stores tolerance in `public.codex_pace_preferences`, independent of
`public.portal_quick_access` so an unset shortcut list stays unset. Ordered
migration `0052_codex_pace_preferences` creates the table with the current
`remihub_users.id` UUID as its cascading primary/foreign key, a required whole
0–100 tolerance, and an `updated_at` timestamp. RemiHub must apply this
application migration before deploying code that reads the table; the portal
does not migrate at runtime. Its down migration drops the table and permanently
discards saved tolerances, so RemiHub must retire the reading code and verify a
backup before any authorized downgrade.

The legacy browser key `codex-usage-pace-tolerance-v1` has no account identity.
The portal offers a one-time account-confirmed import only when the server is
unset. It uses the conditional PUT, then removes the unscoped key. A server value
always wins. In isolated QA web builds the same UI uses account-keyed local
synthetic preferences to render the flow without changing QA route policy; that
does not prove server persistence.

For rendered isolated QA, sign in as a synthetic administrator and open the
actual `/portal` home. The home remains a launcher for authorized modules and
does not request quota. Follow its Agent link and select Synthetic Codex Usage
in the authenticated read-only reviewer. An administrator can also open the
existing `/agent?tab=usage` synthetic detail route. Both render the shared
Account quota panel. The detail state selector has populated (Under pace), over
(Over pace), repeated reported limits with long
names, unavailable, stale, failed, expired, and loading examples. At the default
±2 tolerance, populated shows 87% remaining above its 73.75% target; over shows
70% remaining below that target. The reviewer also offers an empty-window
example. Open `/portal/settings`, save a
tolerance, and reload detail. Select populated after stale or failed to inspect
recovery. Review desktop, Galaxy Tab, and S20 Ultra browser widths, including
keyboard focus, card order and narrow wrapping. The QA build uses account-keyed
local synthetic preferences and local quota fixtures; its screens do not establish
database persistence or a live Agent quota read. Those contracts require separate
backend tests and RemiHub's authorized QA validation after the schema step.

The weekly pace model consumes the existing `/agent/usage/quota` response. Only
a valid 10,080-minute window is weekly. The response has no explicit start, so
the portal infers start as `reset_at − 7 days` for that supported window, and
recalculates after a confirmed new reset timestamp. It does not advance an
expired reading. Snapshot status, collection age, window status, and percentage
must all be valid before classification. Target remaining is interpolated by
elapsed duration between day knots `100, 75, 50, 30, 20, 15, 10, 0` percent.
The unrounded deviation is target minus actual remaining, in percentage points:
above positive tolerance means Over pace (faster), below negative tolerance
means Under pace (slower), and both boundaries are On pace. Five-hour allowance
behavior, token analytics, credits, and reset alerts are unchanged.
