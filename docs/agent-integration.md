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
