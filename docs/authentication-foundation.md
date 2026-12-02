# Authentication foundation rollout

This patch is the backward-compatible first phase of RemiHub authentication.
It adds Firebase ID-token verification and database migration support, but it
does not switch the current Android app to authenticated requests.

## Safety model

`REMIHUB_AUTH_MODE` controls the API boundary:

| Mode | Missing bearer token | Valid bearer token | Invalid bearer token |
| --- | --- | --- | --- |
| `disabled` | Allowed | Ignored | Ignored |
| `transition` | Allowed | Authenticated | Rejected |
| `required` | Rejected | Authenticated | Rejected |

The default is `transition`. Keep that setting throughout this patch. The
`/auth/me` endpoint is intentionally strict in every mode so it can be used to
test authentication without enforcing it across the rest of the API.

The completed cutover uses an explicit route policy. `/race/*` remains public for
family Race Day clients. `/agent/*` remains administrator-only. Every other
application API router requires a valid Firebase identity when
`REMIHUB_AUTH_MODE=required`. Static web assets, `/favicon.ico`, and the
OpenAPI documentation remain public.

## Configuration

Add these values to the permission-restricted systemd environment file. The
production path used in this rollout is
`/opt/remihub-agent/config/remihub.env`:

```dotenv
REMIHUB_CONFIG_FILE=/opt/remihub-agent/config/application.ini
REMIHUB_DATABASE_CONFIG=/opt/remihub-agent/config/prod-app.ini
REMIHUB_ENV_FILE=/opt/remihub-agent/config/remihub.env
REMIHUB_AUTH_MODE=required
REMIHUB_ADMIN_EMAILS=your-google-account@example.com
FIREBASE_SERVICE_ACCOUNT_FILE=/opt/remihub-agent/config/firebase-service-account.json
FIREBASE_CHECK_REVOKED=true
```

`REMIHUB_CONFIG_FILE` points legacy application components at their protected
non-database INI configuration. The protected copy must not contain a
`[Database]` section. `REMIHUB_ENV_FILE` gives API entry points and manual
scripts the same protected dotenv path used by systemd.

`REMIHUB_DATABASE_CONFIG` lets the running service use a permission-restricted
application credential outside the source checkout. It does not affect the
migration runner when that command is given its separate `--config` path.
`FIREBASE_SERVICE_ACCOUNT_FILE` is shared by authentication and the push
notification worker, so neither subsystem depends on a credential in the
source checkout.

`REMIHUB_ADMIN_EMAILS` is a comma-separated bootstrap allowlist. A verified
Firebase identity on that list is enrolled as the first RemiHub administrator.
Other valid Firebase identities receive `403` until they have an active row in
`public.remihub_users`. Do not put service-account JSON or bearer tokens in the
repository.

## QA checklist

Use a QA database restored from a recent production backup. Store its
credentials in a separate, permission-restricted INI file with the same
`[Database]` structure as the production configuration.

From a clean source checkout on the server:

```bash
cd /opt/remihub
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m compileall -q backend tests
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m backend.database.migration_runner status --config /path/to/config.qa.ini
.venv/bin/python -m backend.database.migration_runner upgrade --config /path/to/config.qa.ini
.venv/bin/python -m backend.database.migration_runner status --config /path/to/config.qa.ini
```

Verify in QA:

1. `0001_auth_foundation` and `0002_remove_uv_alert_prototype` report
   `applied`. Migration `0002` intentionally removes the abandoned UV alert
   proof-of-concept tables and their data.
2. Existing API calls without an `Authorization` header still work in
   `transition` mode.
3. `/auth/me` returns `401` without a bearer token.
4. A valid Firebase ID token for the allowlisted email returns the new user
   record from `/auth/me`.
5. A malformed, expired, or unenrolled token is rejected.
6. Device registration without a bearer token remains compatible and leaves
   `user_id` null. Authenticated registration associates the device with its
   user.

## Production deployment gate

Do not make migration execution part of service startup yet. Keep it as an
explicit approved deployment step:

1. Back up the production database and verify the backup completed.
2. Install the added dependency in `/opt/remihub/.venv`.
3. Deploy the reviewed source with `REMIHUB_AUTH_MODE=transition`.
4. Run `status`, `upgrade`, and `status` against the production configuration.
5. Restart with `sudo systemctl restart remihub`.
6. Check `sudo systemctl status remihub --no-pager` and recent journal logs.
7. Call `GET /app-update/latest?platform=android` without a bearer token. A
   normal application response (`200` or `404`) confirms transition mode did
   not turn the request into `401`.
8. Confirm `/auth/me` still returns `401` without a bearer token.

Do not set `REMIHUB_AUTH_MODE=required` until the Android and web clients send
Firebase bearer tokens and their authenticated release has been verified.

## Rollback

The safest application rollback is to restore the previous source and
dependencies, restart RemiHub, and leave both database migrations applied.
The old application will ignore the additive authentication schema, and the UV
alert prototype was unused.

Only downgrade if there is a specific reason to recreate the removed UV table
structures. Stop RemiHub first, retain a verified backup, restore the old
application code, and then run:

```bash
.venv/bin/python -m backend.database.migration_runner downgrade --steps 1
```

This reverses only migration `0002`. It recreates empty UV alert tables; it
cannot restore the prototype data deleted by the upgrade. Reversing migration
`0001` as well would remove user associations and notification data introduced
by the authentication foundation and should not be part of a routine rollback.


## Completed client cutover policy

Before switching production to `required`:

1. Deploy the backward-compatible route-policy source while still in `transition`.
2. Install and verify an Android release that signs in with Firebase email/password, attaches ID tokens through the shared OkHttp client, refreshes once after a `401`, and no longer sends `X-RemiHub-Key`.
3. Confirm `/auth/me`, application update checks/downloads, and notification registration succeed from the authenticated app.
4. Set `REMIHUB_AUTH_MODE=required` and restart RemiHub.
5. Verify unauthenticated non-Race API requests return `401`, `/race/*` remains usable without credentials, and `/agent/*` still requires an administrator.

The legacy static API key is not a fallback after this cutover.

## Module authorization

Migration `0032_module_authorization` adds `public.remihub_user_modules`, a
per-user set of module grants. Existing administrators retain access to every
module without grant rows. Members receive no module access until an
administrator grants it. Inactive users are rejected during Firebase identity
resolution before module checks run.

Backend routers use `require_module_access("module_key")`, registered in
`module_protected_routers` in `backend/main.py`. The current private router keys are `pool`, `plex`,
`fieldwatch`, `auto_logins`, `speedtest`, `autographs`, `weather`,
`rh_storage`, `fitness`, `finance`, `kids_investing`, `mead`, `weightlifting`,
`spotify`, `vehicles`, `blue_jackets`, and `adventures`. `/app-update` and
`/notifications` require authentication but remain cross-cutting APIs for
authenticated clients. Race remains public where explicitly classified;
Agent and Health administration remain administrator-only.

`GET /auth/me` includes effective `modules`: administrators receive `["*"]`
and members receive their sorted grant keys. The admin-only `/auth/users` API
supports listing enrolled identities, enrolling an existing Firebase UID as a
member with no initial grants, and patching `is_active` and/or the complete
`modules` set. Pass an empty array to revoke all module grants. This foundation
does not create Firebase accounts or allow self-registration.

Future private modules should choose a stable lowercase key, register the
router in `module_protected_routers` in `backend/main.py` with `require_module_access(key)`, add a portal entry
using the same `moduleKey`, and document any module-specific administrator
operations. Backend checks remain mandatory even when portal navigation hides
the module.
