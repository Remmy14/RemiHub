# Drink Tracker V2 API and rollout

All `/drink-tracker` routes require a Firebase bearer token and the existing `drink_tracker` module grant. Administrators have implicit access. All granted users share one catalog and journal. JSON responses use `{ "success": true, "data": ... }`; deletion returns 204. Timestamps require offsets. Date windows use inclusive local dates and a supplied IANA `timezone` (UTC by default); listings are paginated with `items`, `total`, `limit`, and `offset`.

## Contract

- `GET /drinks?query=&limit=50&offset=0`: active saved drinks ordered by name. `POST /drinks`, `GET/PATCH/DELETE /drinks/{id}` create, read, edit, and archive. A drink has `name`, optional `brand`, `drink_type`, `abv` (0–100), `ingredients[]`, `mixers[]`, and `notes`. Archive hides a definition from selection and preserves all historical records.
- `GET /consumptions?start_date=&end_date=&timezone=&limit=&offset=`, `POST /consumptions`, and `GET/PATCH/DELETE /consumptions/{id}`. Create with `drink_id`, `consumed_at`, quantity (default 1), unit (`serving`, `ml`, `oz`), and optional notes. Each entry captures `drink_snapshot` at creation. Editing a definition never changes this snapshot. A consumption linked to a reaction must be unlinked before deletion. The reaction form uses the date-filtered, paginated listing to find any earlier record; existing links can also be fetched by ID.
- `PUT /consumptions/{id}/no-reaction` with `{ "no_reaction": true|false }` records or clears an explicit assessment. Consumption responses distinguish `reaction`, `no_reaction`, and `not_recorded`; linking a reaction clears an assessment. No assessment is inferred from silence.
- `GET /symptoms` and `POST /symptoms` with `{ "name": "..." }`. A symptom contains only ID and name. Names are unique without regard to case or surrounding space. `DELETE /symptoms/{id}` is allowed only when unreferenced.
- `GET /reactions?start_date=&end_date=&timezone=&limit=&offset=`, `POST /reactions`, and `GET/PATCH/DELETE /reactions/{id}`. A reaction requires `occurred_at` and severity 0–10. Optional fields are `onset_at`, `duration_minutes`, `body_areas[]`, `treatment`, `notes`, `symptom_ids[]`, and `consumption_ids[]`. Associations may include records from previous days or be empty. `occurred_at` determines the journal day, including days without consumption.
- `GET /summary?start_date=&end_date=&timezone=` returns consumption and reaction counts, drinking days, drinks with reactions, explicit no-reaction and unrecorded counts, average severity, and maximum severity.

Reaction photo routes remain private: list, upload one multipart file per request, view original or thumbnail, and delete under `/reactions/{id}/photos`. JPEG, PNG, and WebP are accepted up to 15 MiB each. `REMIHUB_DRINK_TRACKER_MEDIA_ROOT` must refer to the existing private persistent media directory. V2 photo metadata and cleanup use separate tables and the established retry loop.

## Migration and operator cleanup

The repository's documented automatic deployment validator forbids data-changing `up` migrations (see `docs/AUTOGRAPHS_V2.md`). Migration `0045_drink_tracker_v2` therefore only creates empty V2 tables. It does not copy or delete V1 data, alter module grants, or modify migration `0044`. Deploy the migration before the V2 backend and portal. They read only V2 tables, so V2 starts empty and exposes no V1 interfaces. Android has no current Drink Tracker feature and is not part of this deployment.

RemiHub performs the following separately; none of these steps is an automatic card deployment action:

1. Verify database and private-media backups and a restore path. Rehearse `0045`, the V2 API and portal, and the cleanup on QA. Inventory V1 drink, reaction, photo, and cleanup-key counts; stop V1 writes before cleanup.
2. Promote the reviewed V2 backend and portal after the additive migration. Verify empty V2 catalogs/history, protected access, logging, reaction associations, photos, and reporting.
3. After accepting V2, run `python -m backend.scripts.drink_tracker_v1_cleanup --config <operator-config> --media-root <private-media-root> --expected-drinks N --expected-reactions N --expected-photos N` for a dry run. Review the exact counts and media-key inventory. Run the same command with `--execute` only under separate explicit destructive-cleanup approval. The script locks only the six V1 tables, deletes indexed V1 test photo files, syncs media directories, and drops only those tables. It aborts on count changes or V1/V2 photo-key overlap. It does not change `schema_migrations` or V2 data. Repeating it after success reports that V1 tables are already removed.

Before cleanup, the old application can be restored while the additive V2 schema remains. After cleanup, rollback requires the verified database and media backups; neither `0045.down.sql` nor migration history can recover deleted V1 records or files. RemiHub owns all migration, cleanup, deployment, and rollback operations.
