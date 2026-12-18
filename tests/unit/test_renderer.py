"""Runs real Chromium against the sample site."""

from pathlib import Path

import pytest

from app.errors import RenderError
from app.services.mirror import Mirror
from app.services.renderer import Renderer

SITE = Path(__file__).resolve().parents[2] / "sample_site"

EXPECTED = {
    "index.html": [
        "Content rendered by JavaScript.",
        "Every change is reviewed, tested and released in small steps.",
        "Week 4: monitoring and alerting enabled.",
        "You reached the end of the home page.",
    ],
    "about.html": ["We are a small team"],
    "products.html": ["PageLens: Extracts text from rendered web pages."],
    "services.html": ["We design storage, queues and deployment pipelines."],
    "contact.html": ["Monday to Friday, 9 AM to 6 PM."],
}


async def test_extracts_dynamic_modal_scroll_and_toggle_content():
    renderer = Renderer()
    try:
        for page, phrases in EXPECTED.items():
            result = await renderer.render(Mirror(SITE), page)
            for phrase in phrases:
                assert phrase in result.content, f"{page}: missing {phrase!r}\n{result.content}"
            assert "Home About Products" not in result.content  # navigation removed
            assert "sample site" not in result.content  # footer removed
            assert "css/style.css" in result.requested
            assert result.title.endswith("Northwind Labs")
    finally:
        await renderer.close()


async def test_missing_page_raises(tmp_path):
    renderer = Renderer()
    with pytest.raises(RenderError):
        await renderer.render(Mirror(tmp_path), "nope.html")


async def test_waits_for_content_inserted_after_fetch(tmp_path):
    mirror = Mirror(tmp_path)
    mirror.write("data.json", b'["late item"]')
    mirror.write(
        "p.html",
        b"<title>T</title><ul id='l'></ul><script>"
        b"fetch('data.json').then(r => r.json()).then(items =>"
        b" setTimeout(() => items.forEach(i => { const li = document.createElement('li');"
        b" li.textContent = i; document.getElementById('l').appendChild(li); }), 150));"
        b"</script>",
    )
    renderer = Renderer()
    try:
        result = await renderer.render(mirror, "p.html")
    finally:
        await renderer.close()
    assert "late item" in result.content