# QA authentication and interactive review

## Environments

Disposable qualification uses the Firebase Auth Emulator with the demo project ID `demo-remihub-qa-poc`, synthetic identities, and a disposable PostgreSQL database. The web app connects to the emulator only in the explicit `qa-emulator` Vite mode. Do not point emulator settings at live QA or production.

Permanent human QA uses the dedicated Firebase project `remihub-qa` and its registered web app. Email/password and Google providers are enabled and `qa.remillard.xyz` is an authorized domain. Firebase Hosting and Analytics are disabled. Build with `npm run build -- --mode qa` and the six `VITE_FIREBASE_*` settings. The build accepts the exact `remihub-qa` project ID and rejects production IDs. The Firebase browser configuration is public; Admin credentials are secrets and must never enter source, prompts, screenshots, or review evidence.

Backend token verification is bound to its Firebase Admin app project. Set `FIREBASE_EXPECTED_PROJECT_ID=remihub-qa` for QA and the production project ID for production. The candidate fails closed if the credential's Firebase project does not match this setting. Firebase ID tokens carry an audience and issuer bound to the issuing Firebase project, so using separately scoped Admin apps rejects tokens issued by the other project.

## Provisioning and release preparation

The Firebase project and browser app are already provisioned. Before offering permanent QA access, an operator must:

1. Create a dedicated QA backend service identity, grant only Firebase Authentication Admin (`roles/firebaseauth.admin`) in `remihub-qa`, and place its credential in the QA host's secret store. Set `FIREBASE_SERVICE_ACCOUNT_FILE` and `FIREBASE_EXPECTED_PROJECT_ID=remihub-qa` in the QA service environment. Never reuse a production credential.
2. Create a named QA-only reviewer account in Firebase Authentication using a securely stored random password (or a named Google identity for human-only access). Mark its email verified. Keep the password in the QA secret store for the isolated reviewer process, not in source or evidence.
3. Enroll that Firebase UID in the QA application database as an active non-admin member and grant only the `fitness` module needed for this browser workflow. Do not add the reviewer to `REMIHUB_ADMIN_EMAILS`; that allowlist promotes first sign-in to administrator.
4. Configure the QA backend to use only QA databases and QA integration credentials; disable production integrations and deployment authorization. Set the browser reviewer origin allowlist to the QA portal plus Firebase Auth endpoints only.
5. Prepare a Cloudflare `qa` DNS record to the approved server origin (not production), a named-user Cloudflare Access allow policy for external access, Full (strict) TLS to Caddy, and origin firewall rules that prevent direct-origin bypass. Add a Pi-hole split-DNS override for `qa.remillard.xyz` to Caddy's LAN address. Add a Caddy host block with HTTPS and reverse proxy only to the loopback QA portal port. Confirm the public/LAN origin addresses, Access identities, and QA service port during release preparation. Keep external access closed until independent review and production authorization.
6. Verify sign-in, module authorization, disabled-user rejection, logout, persistence, token rejection across QA/production, and the browser request-origin boundary before enabling human access.

This project does not modify live QA or production services, databases, DNS, Caddy, or credentials. A QA Admin service credential is not present in the isolated development environment, and the current authorization forbids touching the live QA database, so the permanent Firebase reviewer account and database enrollment remain release-preparation actions. No additional Firebase Console project or provider configuration is required based on the supplied project details; the named Auth user is the remaining Console action if account creation is performed there.

## Playwright review runner

`frontend-web/scripts/qa_emulator_browser_proof.py` signs in, opens Fitness > Workout Templates, creates a uniquely named synthetic workout template, reloads the portal, verifies persistence, and captures a full-page screenshot. It records console/page errors, failed requests, viewport dimensions, screenshot path, and request origins. It aborts requests outside `QA_REVIEW_ALLOWED_ORIGINS`.

Run it only in an isolated reviewer environment with Playwright and its matching Chromium installed. Use synthetic-only credentials. For a permanent QA review, allow only `https://qa.remillard.xyz` and the required Firebase Auth endpoints; do not include arbitrary wildcards. The runner must not receive candidate source or review-control write permissions. Store screenshot and report outputs in the independent review evidence store.

## Schema and first sign-in

The application migration set is not a clean-install bootstrap: early migrations alter legacy base tables. Isolated qualification uses a synthetic base schema and only the migration subset needed for this workflow; no live QA records are copied. The first Auth Emulator browser pass exposed concurrent first sign-in requests. User enrollment now uses a conflict-safe insert keyed by Firebase UID, preserving email verification and authorization checks.


## Human acceptance and production authorization

For a web portal release, QA deployment completes before independent review. After the independent reviewer approves, the release waits for the existing separate production authorization. While it waits, the shared release slot stays held so a second candidate cannot overwrite the version under human review. The portal release page shows the candidate commit and an **Open QA Portal** link to `https://qa.remillard.xyz`. Desktop and phone acceptance testing is optional; it does not add another approval state.

A source correction to a manual release is submitted as a new immutable candidate with its own commit, tree, and digest. Agent cards use the existing same-card correction action after approved review; the action requires written instructions, binds to the exact review candidate, returns the card to implementation, and supersedes the prior approval evidence.
