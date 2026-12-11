# Fitness Challenges: distance, weekly workouts, weight, and steps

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

## Opt-in percentage weight challenges

The third predefined type is `percentage_weight_loss`. Administrators choose
the name, optional description, inclusive dates, participants, a Monday=0 to
Sunday=6 weekly check-in day, and an optional percentage goal. Administrator
selection allows a person to see the challenge; it does not create a weigh-in
or enroll that person in the ranking. RemiHub administrators select appropriate
adult participants. There is no age or attestation data collection.

Participants enter pounds manually at `/fitness-challenges/{id}/weighins`.
One check-in is allowed per local date, including a starting check-in. Dates
must be within the challenge and cannot be in the future in the configured
Fitness timezone. The earliest eligible check-in is the starting weight, and
the latest eligible check-in is the current weight. Percentage lost is
`(starting - current) / starting * 100`; a gain is negative. The optional
goal does not change that calculation. Weekly check-in day is a reminder,
not a restriction on when a participant may record a measurement. The weekly
status distinguishes an upcoming check-in day, a recorded check-in, and a
past period without a check-in. The owner sees their own history, chart, and
weekly status. Completed results use
measurements through the deadline; corrections update those results.

Weight records are kept in separate tables and are never returned by the
shared `/entries` feed. The owner-only weigh-in endpoint requires both module
access and current challenge membership, including for an administrator who
is also a participant. Challenge administrators can manage participants but
cannot read someone else's private weigh-ins. The challenge list and detail
return only the requesting member's roster identity, while administrators get
the roster needed to manage membership. Rankings are returned only to current
challenge members; a nonmember administrator sees an empty ranking. Shared
rankings contain only current
members with `share_percentage=true` and a valid starting weight. They return
percentage progress and display name by default. Current weight and absolute
change require separate choices. Email, starting weight, and history are never
included. Each weigh-in photo requires its own sharing choice. Both photo
variants require viewer membership, including for administrators, and recheck
sharing when requested; the media directory
stays private and responses use `Cache-Control: private, no-store`.

Turning competition sharing off clears extra-field choices and all photo
sharing flags. Removing a member deletes consent and clears photo sharing but
retains private records, inaccessible until membership is restored. Rejoining
does not restore sharing. Photo sharing locks the competition consent row so
a concurrent opt-out clears the photo choice before either request completes.
The same live consent rules apply after completion.
The private photo cleanup reconciler covers both activity and weigh-in photos.

Migration `0035_fitness_weight_challenges` is additive and must follow the
deployed distance and weekly challenge foundation. Run focused challenge tests,
backend compilation, and portal build/lint. Independent Reviewer and QA should
check cross-participant record access, photo originals and thumbnails, opt-out,
membership removal and re-addition, completed rankings, and both older types.
After QA and separate production approval, RemiHub applies the migration and
deploys. Keep database and media backups together. Once weight challenges
exist, old application code cannot represent them; prefer a reviewed forward
fix. The down migration discards private records and photos and needs a
separately approved backup and recovery plan. No Android release is involved.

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

## Cumulative steps challenges

The fourth type is `cumulative_steps`. Administrators set the standard name,
description, inclusive start and deadline dates, and participants.
`competition_mode` is `most_steps` or `first_to_goal`. `target_steps` is an
optional positive whole number for most steps and required for first to goal.
The maximum goal and daily entry is 2,147,483,647 steps. Legacy challenge
columns use internal `Steps` and `1` sentinels; the API exposes null `activity`
and `target_distance_miles` for this type.

Participants use the shared `/fitness-challenges/{id}/entries` endpoints with
`activity_date`, `step_count`, and optional `notes`. Step count is a whole number
from zero through 2,147,483,647. Shared activity photo endpoints retain their
membership, ownership, and private-media rules. Steps entries expose null
`distance_miles`. Dates use the configured Fitness local timezone, must be
within the inclusive challenge window, and cannot be in the future. A partial
unique database index enforces one entry per participant per local date.
Historical entries, including the final day after the deadline, remain editable
and deletable after completion or goal achievement. A recorded zero is an
entry; an unreported day has no entry.

List and detail responses order participants by descending `total_steps`, with
tied `rank` values. Participants also expose `daily_average_steps`,
`steps_behind_leader`, `recorded_days`, `zero_step_days`, and
`unreported_elapsed_days`. Daily average divides cumulative steps by inclusive
eligible challenge days from start through `min(today, deadline)` and rounds
to a whole step; it is zero before start. Unreported days contribute zero to
the average. Optional goal fields are `goal_percent_complete` (capped at 100),
`steps_to_goal`, and `goal_reached_on`; they are null without a goal.

`competition_result` has `status` (`pending`, `decided`, or `no_winner`),
`winner_ids`, `winning_date`, and `leading_steps`. Most steps is decided after
the deadline by the highest cumulative total; equal totals tie. First to goal
uses the earliest recorded activity date on which each participant's
chronological cumulative sum reaches the target. Everyone reaching it on the
earliest such date ties, regardless of submission time. If no one reaches it,
the result becomes `no_winner` after the deadline. Historical corrections
recompute standings and results, including a previously decided winner. If
every participant finishes with zero, most steps reports a tie.

Migration `0046_fitness_steps_challenges` is additive. RemiHub applies it in
QA before deploying backend and portal and tests all four challenge types,
authorization, photos, and responsive layouts. Older Android clients use an
unknown-type fallback that can misdisplay Steps as weight or workouts. Do not
represent Steps as another type. Avoid creating or exposing Steps challenges
until a compatible Android client or approved client-aware API strategy exists;
Android changes are outside this card. Application rollback can retain the
schema, but older backend code cannot interpret Steps records. Prefer a
reviewed forward fix. The down migration fails transactionally if Steps
challenges exist; data removal requires separate approval and verified
database and private-media backups.
