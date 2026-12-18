# Architecture

```mermaid
flowchart TD
  S3[S3-compatible storage] --> D[Change detection]
  D --> M[(files / file_changes)]
  D --> W[Local mirror]
  D --> I[Mark affected pages pending]
  W --> R[Headless Chromium]
  I --> R
  R --> X[Text extraction and dependencies]
  X --> P[(pages / page_dependencies)]
  P --> API[FastAPI]
  M --> API
```

| Module | Responsibility |
|---|---|
| `services/s3.py` | Async listing, download, delete markers |
| `services/changes.py` | Pure created/updated/deleted classification |
| `services/mirror.py` | Safe, atomic local copy of the bucket |
| `services/dependencies.py` | Dependency discovery and affected-page selection |
| `services/renderer.py` | Rendering, interactions, text extraction |
| `services/pipeline.py` | Orchestration and transactions |

## Database
`files` holds the current state of each key. `file_changes` is append-only
history. `pages` holds extracted content, hash, version and status.
`page_dependencies` maps each page to the asset keys it needs. The schema is in
`migrations/versions/0001_initial.py`.

## Ingestion and idempotency
The whole bucket is listed (paginated) and compared with `files` by key and
ETag. Same ETag means unchanged: no rows are written. Unique constraints on
`files.s3_key` and `pages.path` prevent duplicates.

## The 24 hour window
Every change stores `changed_at` (S3 `LastModified`, or the delete marker time).
`GET /files?recent_only=true` returns changes inside the window. Ingestion
deliberately does not skip older unseen changes: the first run needs every asset
to rebuild the site, and a missed schedule must not lose changes.

## Deletion detection
Persisted inventory: an active key missing from a complete listing was deleted.
If listing fails, nothing is marked deleted. With bucket versioning on, the
delete marker supplies the real deletion time; otherwise detection time is used.

| Option | Trade-off |
|---|---|
| Persisted inventory (chosen) | Works on any S3-compatible store; costs a full LIST per run; detection waits for the next run |
| Event notifications | Near real time; needs queues, deduplication and a reconciliation job |
| Versioning only | Exact history; must be enabled and version listings grow |
| S3 Inventory | Cheap at very large scale; reports are daily or weekly and AWS specific |

## Rendering and extraction
Chromium loads pages from a virtual origin. Requests are answered from the
mirror; external hosts are blocked. The renderer waits for scripts, scrolls the
page and scrollable containers, collects visible text, then clicks non-link,
non-submit controls (modals, tabs, accordions) and adds newly revealed lines.
`alert()` messages are captured. Scripts, styles, navigation, footer and form
controls are excluded. Mark anything else with `data-extract="ignore"`.

## Dependency tracking
Dependencies are the union of static parsing (HTML, CSS `url()`/`@import`, JS
imports and asset strings) and the requests seen while rendering. Missing files
are tracked too, so adding one later reprocesses the page. `<a href>` links are
navigation and are not dependencies.

## Failure handling
* A failed download is not recorded and is retried on the next run.
* Changes and "pending" flags are committed together, before rendering.
* A failed page keeps its previous content, is marked `failed` and is retried.
* A wiped workspace is restored from S3.
* Unsafe object keys are rejected and file size is limited.

## Limitations and next steps
* One API process: the run lock is in memory. Scaling needs a database or Redis
  lock and a task queue.
* Ingestion runs inside the request. A large site should return a job id.
* No authentication or scheduler (not requested).
* Interactions that need typing, hover or login are not performed.
* SQLite is used; PostgreSQL would need a driver and a migration check.
* A re-upload with identical content (same ETag) is treated as unchanged.
