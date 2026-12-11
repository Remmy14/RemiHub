# Drink Tracker API

The private `/drink-tracker` router requires a Firebase bearer token and the
`drink_tracker` module grant. Administrators have implicit access. All granted
members read and manage the same collection. Creator/editor identifiers are
audit fields, not owner filters. Successful JSON responses use
`{"success":true,"data":...}`; deletes return 204.

## Records

- `GET /drinks?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&timezone=America/New_York&limit=50&offset=0`
- `POST /drinks`, `GET/PATCH/DELETE /drinks/{id}`
- `GET /drinks/remembered?query=...&limit=20` searches names, brands, and
  types across all logged dates. It returns up to 50 newest distinct sets of
  reusable drink details (default 20), with the normal drink response fields.
  Selecting one for a new entry must copy only name, brand, type, ABV, and
  ingredients; saving creates a separate historical record.
- `GET /drinks/{id}/reactions?limit=50&offset=0` lists all linked reactions,
  including ones with onset outside the drink history date range.
- `PUT /drinks/{id}/no-reaction` with `{"no_reaction":true|false}`
- `GET /reactions` with the same date and pagination parameters
- `POST /reactions`, `GET/PATCH/DELETE /reactions/{id}`
- `GET /summary` with the same date and timezone parameters

Dates are inclusive local calendar dates in the supplied IANA time zone. The
default time zone is UTC. Date windows are capped at ten years. Drink history
uses `consumed_at`. Reaction history uses `onset_at`, or `created_at` when onset
is unknown. Responses are ordered newest first and pages contain `items`,
`total`, `limit`, and `offset`. Clients should send timestamp values with an
explicit time zone offset; timestamps without one are rejected.

Minimal drink input is `name` and `consumed_at`. Quantity defaults to one
`serving`; other units are `ml` and `oz`. ABV is a percentage from 0 to 100.
`ingredients` is a list of mixer or ingredient names. A reaction requires a
severity from 0 to 10. It may include `symptoms`, `body_areas`, `treatments`,
`onset_at`, `duration_minutes`, `timing_relative_minutes`, `notes`, and
`drink_ids`. An empty `drink_ids` list means no causal link is asserted. When
several drinks are linked, clients can calculate an exact offset for each from
the stored onset and consumption timestamps; the optional manually entered
relative time is a general observation, not a per-drink attribution.

Each drink returns `reaction_state` and `reaction_count`. State is `reaction`
when one or more reactions are linked, `no_reaction` only following an explicit
assessment, and `not_recorded` otherwise. Linking a reaction clears a previous
no-reaction assessment. A reaction can be recorded days later or left unlinked.
Deleting a drink removes its links but preserves reaction records. Deleting a
reaction also queues its photos for durable cleanup. Summary counts are based
on stored drinks, explicit assessments, and recorded reactions; missing data
never counts as no reaction.

## Photos

- `GET /reactions/{id}/photos` returns metadata and authenticated image URLs.
- `POST /reactions/{id}/photos` accepts one multipart `file` field; repeat for
  multiple images. Supported formats are JPEG, PNG, and WebP, up to 15 MiB
  each. Content is decoded, normalized, and thumbnailed before storage.
- `GET /reactions/{id}/photos/{photo_id}/thumbnail` and `/original` return
  private image bytes. Send the bearer token on these requests as well.
- `DELETE /reactions/{id}/photos/{photo_id}` removes metadata and queues file
  cleanup.

The operator must set `REMIHUB_DRINK_TRACKER_MEDIA_ROOT` to an existing,
persistent, writable directory outside the release and temporary directories.
The service creates private `originals` and `thumbnails` subdirectories and
retries queued cleanup on startup and periodically. The migration must be
applied by RemiHub before enabling the portal. Its down migration destroys
Drink Tracker records and metadata; export data and photos first.
