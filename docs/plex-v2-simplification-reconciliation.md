# Plex V2 cutover and the two stuck submissions

This is an operator checklist. The agent implementation does not inspect live media,
change a production database, run a migration, or restart a worker.

1. Pause the old Plex V2 worker. Record its state directory's pending journal
   intent, receipts, and any `.rh-tmp-plex-backup-*` files before switching code.
   A pending publication must be resolved against the pooled destination and
   staging source; do not discard an old destination backup just because the
   new worker no longer reads journals.
2. Deploy the backend through RemiHub's normal review and deployment
   process. No schema migration is required. Keep the old state directory for
   audit and rollback.
3. Identify the exact active submission IDs for **Pearl Jam** and **Blues
   Traveler** from the submission registry and their JD2 job IDs. For each,
   review the terminal JD2 link inventory, the isolated staging tree, the
   final pooled media path, `plex_v2_placements` rows ordered by `recorded_at`,
   and `archive_media_paths` if present. Save the before state. Do not match
   on artist name alone.
4. Confirm that the full-length file is the intended final destination and
   that a sample filename matches `.sample.`, `-sample.`, or `_sample.`. The new
   completion logic excludes these sample paths from expected media while
   preserving their historical placement rows. If a full-length placement row
   already exists, let the worker retry normal cleanup and completion. Review
   the result before authorizing JD2 link removal.
5. If the full-length source remains staged and the published destination
   matches it, the worker can recover the publication and record it. If a
   verified destination exists but the source is gone and no full-length
   placement row exists, **stop that submission**. An operator must review
   filesystem and JD2 evidence and authorize a targeted database correction
   with the correct ownership, path, size, hash, and defensible timestamp.
   Never invent a placement timestamp or infer a missing file solely from an
   old sample row. Preserve the sample row.
6. An archive submission without a captured media inventory can be captured
   automatically only if no full-length media placement predates capture.
   Historical sample rows alone do not block capture. If full-length media was
   placed before inventory capture, require targeted operator reconciliation;
   do not derive a supposedly complete extraction inventory from partial
   placements.

The worker scans each library with recorded placements once after startup, so
a placement committed just before a restart still triggers a Plex scan. Failed
scans retry on later cycles. If two source names map to the same final library
path, both staged sources are retained for operator reconciliation; a source
recorded earlier also protects that destination from a later colliding source.

New placement rows use `{"not_recorded": true}` in the legacy
`source_fingerprint` column; no persistent fingerprint is calculated. Historical
rows stay intact. A code rollback still requires pausing processing and
reconciling new placement rows with the old worker's receipt requirements; a
forward fix is usually safer.
