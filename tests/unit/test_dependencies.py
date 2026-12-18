from pathlib import Path

from app.services.dependencies import affected_pages, collect_dependencies, resolve
from app.services.mirror import Mirror

SITE = Path(__file__).resolve().parents[2] / "sample_site"
PAGES = ["index.html", "about.html", "products.html", "services.html", "contact.html"]


def sample_graph() -> dict[str, set[str]]:
    mirror = Mirror(SITE)
    return {page: collect_dependencies(page, mirror.read_text) for page in PAGES}


def test_relative_and_external_references():
    assert resolve("../fonts/a.ttf?v=2", "css/style.css") == "fonts/a.ttf"
    assert resolve("https://cdn.example.com/x.js", "index.html") is None
    assert resolve("data:image/png;base64,AA", "index.html") is None
    assert resolve("#top", "index.html") is None


def test_shared_stylesheet_and_its_font_affect_every_page():
    graph = sample_graph()
    assert affected_pages({"css/style.css"}, graph) == set(PAGES)
    assert affected_pages({"fonts/site.ttf"}, graph) == set(PAGES)


def test_page_specific_assets_affect_only_their_page():
    graph = sample_graph()
    assert affected_pages({"data/products.json"}, graph) == {"products.html"}
    assert affected_pages({"css/products.css"}, graph) == {"products.html"}
    assert affected_pages({"images/team.svg"}, graph) == {"about.html"}


def test_navigation_links_are_not_dependencies():
    assert affected_pages({"about.html"}, sample_graph()) == {"about.html"}


def test_missing_reference_is_tracked():
    files = {"p.html": '<img src="later.png">'}
    assert collect_dependencies("p.html", files.get) == {"later.png"}
