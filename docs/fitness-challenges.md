# Fitness Challenges: cumulative distance

This module is independent of Fitness workout data and Android. Its private API
prefix is `/fitness-challenges`. The module key is `fitness_challenges`.
Administrators receive implicit module access and can create or update
challenges and replace participant sets. Members require the module grant **and**
membership in each challenge they read. Only an entry's author can edit or
delete it or add or remove its photos. Removing a participant revokes access;
existing activities remain in the shared history. No challenge, account, or
module grant is created by the migration.

The first predefined challenge type is `cumulative_distance`, with an activity
label such as Walking. Each challenge has inclusive start and deadline dates,
and one target distance in miles per participant. Dated entries within that
window contribute to totals. The existing Fitness timezone determines the
current local date for active/upcoming/completed status and the daily distance
needed calculation. The API returns `{"success":true,"data":...}` for JSON
responses; photo bytes are separate authenticated responses.

## Private media

Set `REMIHUB_FITNESS_CHALLENGES_MEDIA_ROOT` to an existing, writable, absolute
directory outside the repository, release tree, and temporary directories.
Keep it off static web mounts and include it in backups with the database.
The service creates private `originals/` and `thumbnails/` children. Optional
`REMIHUB_FITNESS_CHALLENGES_MAX_PHOTO_BYTES` defaults to 15 MiB. Uploads accept
JPEG, PNG, or WebP, normalize orientation, resize the larger image to at most
2560 pixels on either side, and create a JPEG thumbnail. Each photo request
needs a Firebase bearer token and challenge membership (or administrator role).
The portal fetches image blobs with that token, then revokes temporary object
URLs when unmounted. Direct photo URLs are not public.

Photo publication and deletion use durable cleanup intents and a periodic
reconciler. A session advisory lock prevents cleanup from racing an active
upload. Keep media backups across application rollback windows.

## Validation and rollout

Run `python -m unittest tests.test_fitness_challenges -v`, backend compilation,
and web build/lint in a dependency-provisioned environment. Independent review
should check challenge and photo object access, upload bounds, and migration
safety. RemiHub applies migration `0033_fitness_challenges` in QA, provisions a
disposable private media root, and verifies admin creation, one- and
many-participant challenges, membership denial, own-entry edits, shared feed,
mobile and desktop uploads, and direct-photo denial. After QA and separate
production approval, RemiHub performs the same media, migration, deployment,
and smoke-check steps in production.

For application rollback, retain the additive tables and private media. The
down migration drops challenge data and cannot restore deleted photos; use it
only under a separately approved backup and recovery plan.
