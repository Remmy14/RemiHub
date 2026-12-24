# Humidor shared API

Humidor is private to the signed-in user. Every request uses `Authorization: Bearer <Firebase ID token>` and requires the `humidor` module grant. Administrators have implicit module access but still see only their own inventory. The web entry is `/portal/humidor`, headed **Humidor**. Responses use `{"success":true,"data":…}`. Lists use `{items,total,limit,offset}`; limits are at most 200. The JSON examples below use illustrative UUIDs.

## Catalog and provider picker

`GET /humidor/catalog/search?q=Padron%201964` returns local variants and concurrent provider matches:

```json
{"success":true,"data":{"local":[],"matches":[{"provider":"cigar_shelf","source_id":"padron-1964","label":"Padrón 1964 Anniversary Torpedo Maduro","source_url":"https://www.thecigarshelf.com/api/v1/cigars/padron-1964","simulated":false}],"errors":[],"more":{"cigar_shelf":{"more":false,"total":1,"returned":1}}}}
```

The picker merges the first 20 `local` matches into saved choices. **Load more saved variants** pages through `GET /humidor/cigars?q=Padron%201964&limit=200&offset=20` until `total` is reached; a newly saved record is also selectable immediately, even if providers fail or the record is beyond the first page. The Cigar Shelf adapter requests `/api/v1/cigars?q=…&limit=200`, displays all returned matches, and reports `more.cigar_shelf` when `total` exceeds the returned count. `GET /humidor/catalog/provider/cigar_shelf/padron-1964` fetches selected details by URL-encoded slug and verifies the response slug. Rich leaf, country, shade, dimension, strength, and flavour metadata is retained. The linked source is credited as **The Cigar Shelf** with a [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/); corrections set `source_edited=true`. No provider photos are imported.

The Elite adapter is functional only in offline tests and isolated QA until automated reuse rights are verified. Search parses every `results[{id,text}]` from `/api/dropdown-options/?term=…`; `source_id` is the dropdown ID and `display_text` is its separate exact text. `GET /humidor/catalog/provider/elite/{encoded-dropdown-id}?display_text={encoded-text}` in isolated QA returns `{"variants":[...]}`. The adapter parses `/search/?cigar={encoded-id}` HTML using `Cigar` and `Wrapper` headers, exact display text, equal-width rows, and numeric `/cigars/{n}/` links. Each variant has a distinct selected source ID from that link and complete available blend details. The portal requires explicit selection when multiple exact variants exist. A missing or mismatched row is rejected. Both adapters can run concurrently in offline tests; live search permits The Cigar Shelf alone. QA search uses bundled simulations and makes no live provider calls. No Cigar Sense or Cigar Aficionado scraping occurs.

Create or correct a reusable variant independently of inventory:

```http
POST /humidor/cigars
Content-Type: application/json

{"brand":"Padrón","line":"1964 Anniversary","name":"Torpedo","vitola":"Torpedo","length":"6 in","ring":52,"wrapper":"Habano Nicaragua Maduro","binder":"Nicaragua","filler":"Nicaragua, Honduras","origin":"Nicaragua","strength":"Full","flavors":["cocoa","cedar"],"provider":"cigar_shelf","source_id":"padron-1964","source_url":"https://www.thecigarshelf.com/api/v1/cigars/padron-1964","source_edited":false}
```

Manual variants use `provider`, `source_id`, and `source_url` as `null`. Use `PATCH /humidor/cigars/{id}` with the full variant shape for correction. Equivalent variant identity fields are unique per owner, so repeated acquisitions group under one catalog record; duplicate creations return `409`. Search folds accents, so `Padron 1964` finds `Padrón 1964`. `GET /humidor/cigars?q=Padron` returns catalog variants with grouped `total` stock and a `display_label` containing available vitola, dimensions, wrapper and other distinguishing details. `GET /humidor/cigars/{id}` returns one owner-scoped variant with its current total, including a newly saved variant beyond the first catalog page. A saved Torpedo (6 × 52) and Robusto (5 × 50) under the same name keep distinct IDs, labels and totals. Inventory, history, ratings and smoke responses also include that label; smoke labels derive from the historical snapshot. `GET /humidor/cigars/{id}/batches` returns original and remaining counts even after depletion. `GET /humidor/batches/{id}/placements` returns every dated location placement, including closed ones.

## Humidors, acquisitions, and placements

```http
POST /humidor/locations
Content-Type: application/json

{"name":"Travel case","travel":true,"notes":null}
```

`GET /humidor/locations` returns each active humidor with its total; `PATCH /humidor/locations/{id}` updates its name, travel flag, and notes. `DELETE /humidor/locations/{id}` archives only an empty humidor, retaining its placement history. A new acquisition makes one immutable original-count batch and one dated placement:

```http
POST /humidor/inventory/add
Content-Type: application/json

{"cigar_id":"11111111-1111-4111-8111-111111111111","location_id":"22222222-2222-4222-8222-222222222222","quantity":5,"acquired_on":"2025-10-01","placed_at":"2025-10-01T12:00:00Z","notes":null}
```

Response `data` contains `batch` and `placement`. `GET /humidor/inventory?cigar_id=…&location_id=…&limit=200&offset=0` returns current positive placements with age from `acquired_on`, rest from `placed_at`, batch original count, and `variant_total` across matching placements. Use `total` and successive offsets to load every page; the portal groups loaded placements by `cigar_id` and shows `variant_total` even before all pages load. Optional `q`, `wrapper`, `strength`, `min_age_days`, and `min_rest_days` filters support browsing. `POST /humidor/inventory/remove` accepts `{placement_id,quantity,occurred_at,notes}`. `POST /humidor/inventory/adjust` accepts `{placement_id,delta,occurred_at,notes}` and requires a reason. Positive and negative adjustments are recorded without rewriting the original acquisition count. `GET /humidor/history?limit=200&offset=200` reaches older events, including exhausted placements; `GET /humidor/smokes?limit=200&offset=200` reaches older experiences.

Partial and full transfers use:

```http
POST /humidor/inventory/transfer
Content-Type: application/json

{"placement_id":"33333333-3333-4333-8333-333333333333","destination_id":"44444444-4444-4444-8444-444444444444","quantity":2,"occurred_at":"2026-12-20T12:00:00Z","notes":"Weekend trip"}
```

The source loses two, a new destination placement gains two with its own rest start, and both remain tied to the original batch. Events cannot predate the latest event on their placement; stock cannot become negative.

## Smoking journal and photos

Before submitting a smoke, the portal stores the UUID idempotency key and complete request body in browser storage under the authenticated user's ID. Navigation, close/reopen, and reload restore that exact pending request. Retry sends the stored body unchanged; the portal blocks another submission until the request is confirmed or the user explicitly chooses **Start new smoke**. A lost response can therefore be replayed: the same body returns the same smoke without another decrement, while different content with the same key returns `409`. Clearing a pending request to start a new smoke is an explicit choice, since the prior request may already have committed. Photos are uploaded separately after confirmation and can be added later from Experiences.

```http
POST /humidor/smokes
Content-Type: application/json

{"idempotency_key":"55555555-5555-4555-8555-555555555555","placement_id":"33333333-3333-4333-8333-333333333333","smoked_at":"2026-12-20T19:00:00Z","appearance":8.5,"construction":8,"draw":9,"burn":7.5,"flavor":9,"overall_experience":8.5,"tasting_notes":"Cocoa and cedar","flavors":["cocoa","cedar"],"other_notes":null}
```

```json
{"success":true,"data":{"id":"66666666-6666-4666-8666-666666666666","cigar_id":"11111111-1111-4111-8111-111111111111","batch_id":"77777777-7777-4777-8777-777777777777","placement_id":"33333333-3333-4333-8333-333333333333","smoked_at":"2026-12-20T19:00:00Z","age_days_at_smoking":445,"score":85.25,"appearance":8.5,"construction":8,"draw":9,"burn":7.5,"flavor":9,"overall_experience":8.5,"tasting_notes":"Cocoa and cedar","flavors":["cocoa","cedar"],"other_notes":null,"remaining_in_placement":2}}
```

All six category values are required explicitly, including a deliberate zero. Each accepts 0 through 10 in increments of 0.5; missing, null, out-of-range, other increments, and the former `rating` input are rejected with `422`. Weights in order are Appearance 10, Construction 10, Draw 15, Burn 15, Flavor 30, and Overall Experience 20. The server computes `score = sum(category × weight / 10)` as exact decimal arithmetic without rounding contributions. The response and subsequent journal reads return this authoritative `score` on a 0–100 scale with six category fields. Historical rows retain their original 0–10 storage value and return `score = rating × 10` with all six category fields `null`; no historical breakdown is inferred. Dashboard `personal_rating` and highest-rated `score` are also on 0–100. Clients should display `/100` throughout.

Storage keeps the original `rating` column unchanged for legacy rows. New rows write the exact `score_100` and six categories, plus a rounded 0–10 projection in `rating` so the prior application can still read new entries after an application-only rollback. Migration `0050` adds nullable columns without backfilling or rewriting history. Application rollback retains these columns and all precision; deploying the older application merely displays the projection for new rows. The `0050` down migration takes an exclusive table lock and validates `score_100 IS NULL` before dropping weighted fields, so it refuses to discard any weighted entry. Run it only when no weighted entries exist, after a separate retention decision. Do not treat schema downgrade as the routine rollback path.

The batch decrement, smoke, and event commit together. Age uses the chosen smoking date and acquisition date. The server rejects future dates, dates before acquisition, and dates before the placement's latest event. `GET /humidor/smokes?cigar_id=…` includes experiences after stock is depleted, with a catalog snapshot.

Upload up to five optional photos per smoke with `POST /humidor/smokes/{smoke_id}/photos` as multipart field `file`. JPEG, PNG, and WebP inputs are bounded at 5 MiB and 12 megapixels, re-encoded as JPEG with metadata stripped, and stored with thumbnails in the owner-scoped database. `GET /humidor/smokes/{smoke_id}/photos` lists metadata. Fetch bytes through `GET /humidor/smokes/{smoke_id}/photos/{photo_id}/thumbnail` or `/original` using the Bearer token; `DELETE /humidor/smokes/{smoke_id}/photos/{photo_id}` removes a photo. The upload is separate from the atomic smoke operation. Database backups therefore include journal images; no new media directory or service setting is needed.

`GET /humidor/dashboard` returns total stock, stock resting at least 180 days, per-humidor totals, recent adds and smokes, personal average, and highest-rated cigars. Invalid requests return `400` or validation `422`, missing or foreign IDs `404`, stock/idempotency conflicts `409`, missing authentication `401`, and missing module grants `403`.

## Synthetic QA and release prerequisites

Isolated QA uses its existing separate Firebase project and synthetic PostgreSQL database. When `REMIHUB_QA_ISOLATED` is active, provider results are bundled simulations: `Padron 1964` yields labeled Cigar Shelf and Elite samples; `shelf failure`, `elite failure`, and `provider failure` simulate partial or total outage. No live provider request runs in isolated QA. A QA administrator must enroll the synthetic reviewer identity and assign `humidor` using the existing administrator-only user management flow; application code never grants access. The granted user can then create a regular and travel humidor, save both simulated variants and a manual variant, add multiple acquisitions, split-transfer, adjust, smoke, and upload a synthetic photo using `/portal/humidor`.

RemiHub applies migration `0049` and then `0050` separately to QA and production after review and supplies the existing QA credentials. The QA service needs table privileges for the Humidor tables; a reported lack of those privileges is an operator prerequisite, not an application grant. An independent reviewer must inspect populated Humidor itself at 1440 px desktop and 390 × 844 narrow mobile, using synthetic empty and populated states. In Log a smoke, enter 0 in one category, leave another blank, then set a fractional value in Burn, Flavor, and Overall Experience. Check that the compact live score and completion status remain visible while scrolling to the sixth input and Save, that focused inputs and the Save action remain clear with the phone keyboard, and that the completed `/100` total and weighted contributions agree with the server result. Check long variant names, retry after a lost response, a completed journal breakdown, a legacy entry without categories, dashboard averages and rankings, and exactly one inventory decrement. Use the existing QA reviewer environment and `tests/qualification/humidor_browser_proof.py`, plus `QA_REVIEW_EVIDENCE_DIR`, after the PM updates its obsolete `/10` assertion. A review that only visits `/portal` does not satisfy this requirement. Fresh trusted validation, isolated synthetic QA, and that independent populated Humidor review are required before release. Live Elite remains disabled pending confirmed automated reuse rights. Application rollback keeps data and the additive `0050` schema. Reverting `0049` would delete Humidor records and photos and needs a separate retention decision.
