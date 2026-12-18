"""Static dependency discovery for HTML, CSS and JavaScript.

The result is merged with the requests observed while rendering. References
to missing files are kept on purpose: creating that file later must trigger
reprocessing of the page that asked for it.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlsplit

_HOST = "site.internal"
_TEXT_TYPES = (".html", ".htm", ".css", ".js", ".mjs")
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_URL = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE)
_CSS_IMPORT = re.compile(r"""@import\s+(['"])(.*?)\1""", re.IGNORECASE)
_JS_IMPORT = re.compile(r"""(?:\bfrom|\bimport)\s*\(?\s*(['"])(\.{0,2}/[^'"]+)\1""")
_JS_ASSET = re.compile(
    r"""(['"`])([^'"`\s<>]+\.(?:json|js|mjs|css|png|jpe?g|gif|svg|webp|woff2?|ttf))\1""",
    re.IGNORECASE,
)
_SOURCE_ATTRS = {
    "script": ("src",), "img": ("src",), "source": ("src",), "video": ("src", "poster"),
    "audio": ("src",), "iframe": ("src",), "embed": ("src",), "object": ("data",),
    "input": ("src",), "use": ("href",),
}
_LINK_RELS = {"stylesheet", "icon", "preload", "modulepreload", "manifest"}


def resolve(reference: str, base_key: str) -> str | None:
    """Turn a relative URL into a bucket key, or None if it is external."""
    reference = reference.strip()
    if not reference or reference.startswith("#"):
        return None
    try:
        url = urlsplit(urljoin(f"http://{_HOST}/{quote(base_key)}", reference))
    except ValueError:
        return None
    if url.scheme != "http" or url.netloc != _HOST:
        return None
    return unquote(url.path).lstrip("/") or None


def css_references(text: str) -> list[str]:
    text = _CSS_COMMENT.sub("", text)
    return [m[1] for m in _CSS_URL.findall(text)] + [m[1] for m in _CSS_IMPORT.findall(text)]


class _HtmlReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.assets: list[str] = []
        self.inline_scripts: list[str] = []
        self._tag = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._tag = tag
        values = {name: value or "" for name, value in attrs}
        # <a href> is navigation, not a rendering dependency.
        if tag == "link" and set(values.get("rel", "").lower().split()) & _LINK_RELS:
            self.assets.append(values.get("href", ""))
        for name in _SOURCE_ATTRS.get(tag, ()):
            self.assets.append(values.get(name, ""))
        for candidate in values.get("srcset", "").split(","):
            self.assets.extend(candidate.split()[:1])
        self.assets.extend(css_references(values.get("style", "")))

    def handle_endtag(self, tag: str) -> None:
        self._tag = ""

    def handle_data(self, data: str) -> None:
        if self._tag == "style":
            self.assets.extend(css_references(data))
        elif self._tag == "script":
            self.inline_scripts.append(data)


def collect_dependencies(page_key: str, read_text: Callable[[str], str | None]) -> set[str]:
    """Return every asset the page references, following CSS/JS transitively."""
    found: set[str] = set()
    queue = [page_key]
    visited: set[str] = set()

    def add(references: Iterable[str], base: str) -> None:
        for reference in references:
            key = resolve(reference, base)
            if key and key != page_key:
                found.add(key)
                queue.append(key)

    while queue:
        key = queue.pop()
        if key in visited:
            continue
        visited.add(key)
        lowered = key.lower()
        text = read_text(key) if lowered.endswith(_TEXT_TYPES) else None
        if text is None:
            continue
        if lowered.endswith(".css"):
            add(css_references(text), key)
        elif lowered.endswith((".js", ".mjs")):
            add((m[1] for m in _JS_IMPORT.findall(text)), key)
            # fetch() and element.src resolve against the document, not the script.
            add((m[1] for m in _JS_ASSET.findall(text)), page_key)
        else:
            parser = _HtmlReferences()
            parser.feed(text)
            add(parser.assets, key)
            for script in parser.inline_scripts:
                add((m[1] for m in _JS_ASSET.findall(script)), key)
    return found


def affected_pages(
    changed_keys: set[str], page_dependencies: Mapping[str, set[str]]
) -> set[str]:
    """Pages that changed themselves or depend on something that changed."""
    return {
        page
        for page, dependencies in page_dependencies.items()
        if page in changed_keys or dependencies & changed_keys
    }
