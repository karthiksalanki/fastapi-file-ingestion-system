# File Ingestion & HTML Content Extraction System

FastAPI service that ingests a website from S3-compatible storage, detects
created, updated and deleted files, renders the affected pages in headless
Chromium and stores their text in SQL.

Stack: Python 3.11+ (developed for 3.12), FastAPI, Pydantic, SQLAlchemy 2 (async, SQLite), Alembic,
aioboto3, Playwright, Moto Server (local S3).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and trade-offs.

## Run with Docker

```bash
docker compose up --build
```

This starts local S3, uploads `sample_site/`, applies migrations and starts the
API. Swagger UI: http://localhost:8000/docs

Demo (use a second terminal):

```bash
curl -X POST http://localhost:8000/ingestion/run      # 5 pages processed
curl -X POST http://localhost:8000/ingestion/run      # nothing to do
docker compose run --rm seed python -m scripts.seed_s3 append css/products.css "/* v2 */"
curl -X POST http://localhost:8000/ingestion/run      # only products.html
docker compose run --rm seed python -m scripts.seed_s3 delete about.html
curl -X POST http://localhost:8000/ingestion/run      # about.html removed
curl "http://localhost:8000/files?recent_only=true"
curl http://localhost:8000/pages
```

In Windows PowerShell use `curl.exe`. The local S3 keeps data in memory: after
restarting it, run `docker compose down -v` and start again.

## Run without Docker

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
playwright install chromium          # Linux: playwright install --with-deps chromium
cp .env.example .env                 # Windows: copy .env.example .env

moto_server -p 5000                  # terminal 1: local S3
python -m scripts.seed_s3            # terminal 2
alembic upgrade head
uvicorn app.main:app
```

On Windows do not add `--reload`: it uses an event loop that cannot start the
browser. If port 5000 is busy (macOS AirPlay), pick another port and update
`S3_ENDPOINT_URL`.

## Tests

```bash
pytest -v
```

Unit tests cover change detection, the dependency graph, path safety and
rendering. Integration tests run the API against an in-process Moto S3 server,
a migrated SQLite database and real Chromium.

## API

| Method | Path | Description |
|---|---|---|
| POST | `/ingestion/run` | Sync S3 and process affected pages |
| GET | `/files` | File metadata (`operation`, `recent_only`, `limit`, `offset`) |
| GET | `/pages` | List extracted pages |
| GET | `/pages/{page_id}` | Content and dependencies |
| POST | `/pages/{page_id}/reprocess` | Render one page again |
| GET | `/health` | Database health check |

Errors use `{"error": {"code": "...", "message": "..."}}`. A second ingestion
while one is running returns 409; storage failures return 502.
