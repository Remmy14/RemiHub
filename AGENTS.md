# RemiHub agent guidance

## Repository map

- `backend/`: FastAPI application, routers, services, tasks, and database code.
- `backend/database/migrations/`: ordered reversible PostgreSQL migrations.
- `tests/`: Python `unittest` suite.
- `frontend-web/`: web frontend when present in the checkout.
- Android source and signing may live in a separate checkout. Do not assume it
  is available unless the task explicitly provides it.

Read the nearest more-specific `AGENTS.md` if a subdirectory adds one.

## Safety boundaries

- During planning, inspect only. Do not modify files or run state-changing
  commands.
- Work only in the agent's assigned Git checkout or worktree. Never edit the
  live `/opt/remihub` production checkout.
- Never read or expose secrets from `/opt/remihub-agent/config`, systemd
  environment files, Firebase credentials, signing material, or database
  passwords.
- Never connect to or mutate the production database. QA database work must be
  explicitly requested and use the supplied QA configuration.
- RemiHub, not Codex, owns migrations, builds, signing, releases, service
  restarts, deployment, and rollback.
- Do not use destructive Git commands. Preserve unrelated user changes.
- Use LF line endings for repository text files.

## Authentication route policy

- `/auth/*` owns strict session verification endpoints.
- `/agent/*` is always administrator-only through `require_admin_principal`.
- `/race/*` is the only intentionally public API surface so family Race Day clients can operate without individual Firebase accounts.
- Every other application router must be registered through the protected router list in `backend/main.py` and uses `get_current_principal`.
- Authentication defaults to `REMIHUB_AUTH_MODE=required`; `transition` is permitted only during an explicitly staged client cutover.
- Do not restore the legacy static Android API key as an authentication mechanism.

## Private module authorization

- `require_module_access("module_key")` is the reusable backend dependency for
  private module routers. Register each private router in
  `module_protected_routers` in `backend/main.py` with its stable module key.
  Only cross-cutting authenticated APIs belong in
  `authenticated_shared_routers`. Keep public Race routes out of both lists,
  and keep Agent and infrastructure administration on their administrator-only
  dependencies.
- Ordinary members are denied by default when a router's module is missing a
  grant. Administrators receive every module implicitly. Do not make a module
  public by omitting a grant check; public APIs require an explicit route-policy
  decision.
- `/auth/me` returns effective `modules` (`["*"]` for administrators). Add a
  portal navigation entry with the same `moduleKey`; navigation visibility is
  presentation only, so keep backend enforcement in place.
- The administrator-only `/auth/users` APIs enroll existing Firebase identities
  by Firebase UID and email, list enrolled users, and update a member's active
  state and complete module grant set. Empty `modules` revokes all grants. Do
  not add public self-registration or elevate accounts through this API.

## Validation

The primary backend checks are:

```bash
.venv/bin/python -m compileall -q backend tests
.venv/bin/python -m unittest discover -s tests -v
```

If the assigned environment uses a different virtual environment, use its
Python executable without changing dependency files merely to make imports
work. Add focused tests for changed behavior and report checks that could not
be run.

## Planning output

A plan should identify affected files or components, schema and API effects,
test strategy, security implications, rollout order, and rollback concerns.
Ask only questions that materially change implementation. Do not claim that a
build, migration, restart, deployment, or live validation occurred unless the
corresponding RemiHub-controlled step actually reports success.
