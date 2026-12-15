# QA authentication and interactive review

## Environments

Disposable qualification uses the Firebase Auth Emulator with the demo project ID `demo-remihub-qa-poc`, synthetic identities, and a disposable PostgreSQL database. The web app connects to the emulator only in the explicit `qa-emulator` Vite mode. Do not point emulator settings at live QA or production.

Permanent human QA uses the dedicated Firebase project `remihub-qa` and its registered web app. Email/password and Google providers are enabled and `qa.remillard.xyz` is an authorized domain. Firebase Hosting and Analytics are disabled. Build with `npm run build -- --mode qa` and the six `VITE_FIREBASE_*` settings. The build accepts the exact `remihub-qa` project ID and rejects production IDs. The Firebase browser configuration is public; Admin credentials are secrets and must never enter source, prompts, screenshots, or review evidence.

Backend token verification is bound to its Firebase Admin app project. Set `FIREBASE_EXPECTED_PROJECT_ID=remihub-qa` for QA and the production project ID for production. The candidate fails closed if the credential's Firebase project does not match this setting. Firebase ID tokens carry an audience and issuer bound to the issuing Firebase project, so using separately scoped Admin apps rejects tokens issued by the other project.

## Permanent setup (prepare only)

The project and providers are already provisioned. Use a separate QA service
identity with the predefined Firebase Authentication Viewer role
`roles/firebaseauth.viewer` on `remihub-qa`. Token verification with revocation
checking reads the user record; do not grant account creation or administration
to the runtime. Provision the reviewer separately through the QA Firebase
Console or a temporary operator identity with user creation permissions.
Create a QA-only email/password user, verify the email, and keep the password
in the reviewer secret store. Never paste credentials into a prompt or log.

Set the QA service environment to:

```ini
REMIHUB_QA_ISOLATED=true
REMIHUB_QA_EXPECTED_DATABASE=remihub_qa_synthetic
REMIHUB_AUTH_MODE=required
REMIHUB_ENABLE_BACKGROUND_TASKS=false
FIREBASE_EXPECTED_PROJECT_ID=remihub-qa
FIREBASE_SERVICE_ACCOUNT_FILE=/protected/qa/firebase-service-account.json
FIREBASE_CHECK_REVOKED=true
```

The database must be the named synthetic database on loopback. Supply its
separate QA-only database role through a protected configuration file. Do not
set `FIREBASE_AUTH_EMULATOR_HOST` or `REMIHUB_ALLOW_AUTH_EMULATOR` for permanent
QA or production. Never copy production data or integration credentials.
The runtime checks the project, database name and host, required authentication,
and disabled background tasks at startup. QA permits local synthetic operations
for Fitness, Weightlifting, Fitness Challenges, Adventures including Meal Planner,
Drink Tracker, Christmas Planner and Finance. Account module grants still apply.
The qualification reviewer starts with Fitness and Weightlifting grants. A QA
administrator can grant other modules to QA accounts as needed. Finance manual
accounts retain their administrator requirement.

The boundary denies integration and control routes, including Finance verification,
Garmin, Plex, RH-Storage and Agent deployment controls. Background workers and
notifications remain disabled. Finance snapshots need synthetic seed data for
history and summary screens. Manual account edits do not publish snapshots.
Other modules remain unavailable until their routes and side effects are
reviewed. Use OS network restrictions as a second boundary and allow only QA
Firebase Auth traffic and local services.

Provision private, QA-owned media directories under
/opt/remihub-agent/deployment/qa/media for adventures, drink-tracker and
fitness-challenges before starting the service. Their paths are fixed in the QA
unit and checked at startup. Do not point them at production media.

Enroll the verified Firebase UID as an active non-admin QA member, with
`fitness` and `weightlifting` module grants for the existing form. Do not add
it to `REMIHUB_ADMIN_EMAILS`. The latter promotes users to administrator.
Reviewer credentials belong in a protected service environment file readable
only by the reviewer service, never in the repository or evidence. Configure
`QA_REVIEW_URL=https://qa.remillard.xyz`, the QA-only email/password, and
`QA_REVIEW_ALLOWED_ORIGINS=https://qa.remillard.xyz,https://identitytoolkit.googleapis.com,https://securetoken.googleapis.com,https://remihub-qa.firebaseapp.com`.
Set `REMIHUB_AGENT_QA_REVIEWER_PYTHON` and
`REMIHUB_AGENT_QA_REVIEWER_BROWSERS` to the verified isolated browser release.
Keep the disposable reviewer flag unset.

Prepare Cloudflare DNS-only `qa` CNAME to `home.remillard.xyz`, the Pi-hole
local override `qa.remillard.xyz -> 192.168.1.106`, and a Caddy HTTPS host
that proxies only to the dedicated loopback QA service. Confirm the hostname,
certificate issuance and public/LAN reachability at authorized activation.
Existing authentication provides access control; no Cloudflare Access service
is assumed. Prepare firewall rules and do not activate DNS, Caddy, or services
until authorized. QA must have no production database, integration credentials,
deployment controls, or external notification access.

After authorized setup, verify real QA sign-in, disabled-user rejection,
module authorization, logout, persistence, and rejection of tokens from the
other Firebase project in both directions. Real credentials are required for
that final permanent-environment check. No live configuration is changed here.

## Playwright review runner

`frontend-web/scripts/qa_emulator_browser_proof.py` signs in, opens Fitness > Workout Templates, creates a uniquely named synthetic workout template, reloads the portal, verifies persistence, and captures a full-page screenshot. It records console/page errors, failed requests, viewport dimensions, screenshot path, and request origins. It aborts requests outside `QA_REVIEW_ALLOWED_ORIGINS`.

Run it only in an isolated reviewer environment with Playwright and its matching Chromium installed. Use synthetic-only credentials. For a permanent QA review, allow only `https://qa.remillard.xyz` and the required Firebase Auth endpoints; do not include arbitrary wildcards. The runner must not receive candidate source or review-control write permissions. Store screenshot and report outputs in the independent review evidence store.

## Schema and first sign-in

The application migration set is not a clean-install bootstrap: early migrations alter legacy base tables. Isolated qualification uses a synthetic base schema and only the migration subset needed for this workflow; no live QA records are copied. The first Auth Emulator browser pass exposed concurrent first sign-in requests. User enrollment now uses a conflict-safe insert keyed by Firebase UID, preserving email verification and authorization checks.


## Human acceptance and production authorization

For a web portal release, QA deployment completes before independent review. After the independent reviewer approves, the release waits for the existing separate production authorization. While it waits, the shared release slot stays held so a second candidate cannot overwrite the version under human review. The portal release page shows the candidate commit and an **Open QA Portal** link to `https://qa.remillard.xyz`. Desktop and phone acceptance testing is optional; it does not add another approval state.

A source correction to a manual release is submitted as a new immutable candidate with its own commit, tree, and digest. Agent cards use the existing same-card correction action after approved review; the action requires written instructions, binds to the exact review candidate, returns the card to implementation, and supersedes the prior approval evidence.
