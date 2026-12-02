# Fitness Challenges: distance and weekly workouts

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

## Weekly workout goals

The second predefined type is `weekly_workouts`. An administrator supplies a
positive integer `required_workouts_per_week` (at most 1000), name, inclusive
`start_date` and `deadline`, participants, and optional `description` and
`activity_description`. The distance-only `activity` and
`target_distance_miles` fields are null in weekly API responses. The legacy
database columns remain NOT NULL: weekly challenges store internal `Workout`
and `1` values, and weekly entries store zero miles. These values are not
distance measurements and do not enter distance progress. Challenge type
cannot be changed. The same `/fitness-challenges` challenge, membership,
`/entries`, and photo endpoints apply. Weekly entries require `activity_date`
and allow optional `workout_details`, `duration_seconds`, `notes`, and photos.
They expose null `distance_miles` in API responses. Future-dated workouts are rejected; dates must
also be inside the challenge window. Each entry counts as one workout, including
multiple entries on one date. Editing a date or deleting an entry recomputes
results. The existing member and author restrictions apply to these entries and
photos as well.

Weeks run Monday through Sunday in the Fitness timezone configured by
`REMIHUB_FITNESS_TIMEZONE` (default `America/New_York`). Entries store local
calendar dates; the server uses that timezone to determine the current date.
The first and last weeks include only dates inside the inclusive challenge
window. Their goal is `max(1, ceil(required_workouts_per_week * eligible_days / 7))`.
Every week has a separate goal; surplus workouts do not carry to another week.
The API returns actual `workout_count` and a display `percent_complete` capped
at 100. `current_week` is null when today is outside the challenge window.

The detail response provides each participant's `weekly_results`, ordered
oldest first, for all completed weeks, including weeks with zero workouts.
A week completes on the day after its last eligible challenge date. Current
week progress is separate and never counted as successful until completion.
`success_percentage` is successful completed weeks divided by all completed
weeks (0 when there are none). `current_success_streak` counts consecutive
successful completed weeks ending at the latest completed week; a failure
sets it to zero. `longest_success_streak` is the largest such run.
`total_workouts` counts all recorded challenge workouts. List responses include
the summary and current week but omit `weekly_results`.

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

For weekly workouts, RemiHub applies additive migration
`0034_fitness_weekly_workouts` in QA before deploying the new backend and web
portal, then verifies both challenge types, weekly boundaries, access controls,
and mobile layouts. Reviewer approval and QA success precede separate production
approval. Before any weekly challenge is created, application rollback can
keep the additive schema. Once weekly records exist, the old distance-only
application cannot calculate or list them safely; RemiHub should prefer a
reviewed forward fix or a separately approved data-preserving quarantine and
recovery procedure before rolling application code back. Keep the private
media and database backup together. The `0034` down migration's restored CHECK
constraints fail transactionally while weekly challenges or zero-mile entries
exist. Removing that data or its private photos
requires a separately approved verified backup and recovery plan. No Android
release is involved.
