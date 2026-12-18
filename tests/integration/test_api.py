"""Full flow: Moto S3 server, migrated SQLite, real Chromium, HTTP API."""

import asyncio
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from moto.server import ThreadedMotoServer

from app.config import Settings
from app.main import create_app
from scripts import seed_s3

ROOT = Path(__file__).resolve().parents[2]
PAGES = ["about.html", "contact.html", "index.html", "products.html", "services.html"]


@pytest.fixture(scope="module")
def s3_url():
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
async def context(tmp_path, s3_url):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        s3_endpoint_url=s3_url,
        s3_bucket=f"test-{uuid.uuid4().hex[:12]}",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        workspace_dir=tmp_path / "site",
    )
    alembic = Config(str(ROOT / "alembic.ini"))
    alembic.set_main_option("sqlalchemy.url", settings.database_url)
    await asyncio.to_thread(command.upgrade, alembic, "head")
    await seed_s3.seed(settings)

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, settings


async def ingest(client: AsyncClient) -> dict:
    response = await client.post("/ingestion/run")
    assert response.status_code == 200, response.text
    assert response.json()["errors"] == []
    return response.json()


async def test_ingestion_is_idempotent_and_extracts_content(context):
    client, _ = context
    first = await ingest(client)
    assert sorted(first["pages_processed"]) == PAGES

    second = await ingest(client)
    assert second["created"] == second["updated"] == second["deleted"] == []
    assert second["pages_processed"] == []

    files = (await client.get("/files")).json()
    assert len(files) == len({f["s3_key"] for f in files}) == len(first["created"])

    pages = (await client.get("/pages")).json()
    index = next(p for p in pages if p["path"] == "index.html")
    detail = (await client.get(f"/pages/{index['id']}")).json()
    assert "Every change is reviewed" in detail["content"]
    assert "css/style.css" in detail["dependencies"]


async def test_only_affected_pages_are_reprocessed_and_deletes_are_detected(context):
    client, settings = context
    await ingest(client)

    await seed_s3.append(settings, "css/products.css", "/* v2 */")
    result = await ingest(client)
    assert result["updated"] == ["css/products.css"]
    assert result["pages_processed"] == ["products.html"]

    await seed_s3.delete(settings, "about.html")
    result = await ingest(client)
    assert result["deleted"] == ["about.html"]
    assert result["pages_removed"] == ["about.html"]
    assert result["pages_processed"] == []

    deleted = (await client.get("/files", params={"operation": "deleted", "recent_only": True})).json()
    assert [f["s3_key"] for f in deleted] == ["about.html"]


async def test_reprocess_and_not_found(context):
    client, _ = context
    await ingest(client)
    page = (await client.get("/pages")).json()[0]
    response = await client.post(f"/pages/{page['id']}/reprocess")
    assert response.status_code == 200
    assert response.json()["content_version"] == 1  # same content, same version

    missing = await client.get("/pages/99999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


async def test_unreachable_bucket_returns_502_and_changes_nothing(context):
    client, settings = context
    await ingest(client)
    settings.s3_bucket = "does-not-exist"
    response = await client.post("/ingestion/run")
    assert response.status_code == 502
    assert len((await client.get("/pages")).json()) == 5
