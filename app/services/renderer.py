"""Headless Chromium rendering and text extraction.

The site is served to the browser straight from the local mirror through
request interception, so no web server is needed and no external host is
ever contacted.
"""

import asyncio
import contextlib
import mimetypes
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

from playwright.async_api import Browser, Dialog, Page, Playwright, Route, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.errors import RenderError
from app.services.mirror import Mirror

ORIGIN = "http://site.internal"
_CONTENT_TYPES = {
    ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
    ".json": "application/json", ".svg": "image/svg+xml", ".woff": "font/woff",
    ".woff2": "font/woff2", ".ttf": "font/ttf", ".html": "text/html; charset=utf-8",
}

# Visible text, one line per block element, without scripts and UI chrome.
_EXTRACT_JS = """
() => {
  const skip = 'script,style,noscript,template,svg,nav,footer,button,select,input,' +
               'textarea,[data-extract="ignore"],[aria-hidden="true"]';
  const blocks = new Map();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const parent = node.parentElement;
    if (!node.textContent.trim() || parent.closest(skip)) continue;
    if (!parent.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    let block = parent;
    while (block !== document.body && getComputedStyle(block).display.startsWith('inline')) {
      block = block.parentElement;
    }
    blocks.set(block, (blocks.get(block) || '') + node.textContent);
  }
  return [...blocks.values()].map(t => t.replace(/\\s+/g, ' ').trim()).filter(Boolean);
}
"""

# Scroll the window and every scrollable container to trigger lazy loading.
_SCROLL_JS = """
async () => {
  const pause = () => new Promise(r => setTimeout(r, 100));
  const scrollable = [document.scrollingElement, ...document.querySelectorAll('body *')]
    .filter(e => e.scrollHeight > e.clientHeight + 5 &&
      (e === document.scrollingElement || /(auto|scroll)/.test(getComputedStyle(e).overflowY)));
  for (const element of scrollable) {
    for (let step = 0; step < 20; step++) {
      const before = [element.scrollTop, element.scrollHeight].join();
      element.scrollTop += Math.max(element.clientHeight, 100);
      await pause();
      if (before === [element.scrollTop, element.scrollHeight].join()) break;
    }
  }
}
"""

# Resolves once the DOM has not changed for 300 ms (hard cap: 3 s).
_DOM_QUIET_JS = """
() => new Promise(resolve => {
  let timer;
  const finish = () => { observer.disconnect(); resolve(); };
  const observer = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(finish, 300); });
  observer.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  timer = setTimeout(finish, 300);
  setTimeout(finish, 3000);
})
"""

# Controls that reveal content. Links and form controls are never clicked.
_MARK_TRIGGERS_JS = """
(limit) => {
  const selector = 'button:not([type="submit"]):not([type="reset"]),[role="button"],' +
    '[role="tab"],summary,[aria-haspopup="dialog"],[data-modal-target],' +
    '[data-toggle="modal"],[data-bs-toggle="modal"],[aria-expanded="false"]';
  const found = [...document.querySelectorAll(selector)]
    .filter(e => !e.closest('a[href],form')).slice(0, limit);
  found.forEach((e, i) => e.setAttribute('data-render-trigger', i));
  return found.length;
}
"""


@dataclass(frozen=True)
class RenderResult:
    title: str
    content: str
    requested: set[str]


class Renderer:
    def __init__(self, timeout_ms: int = 15_000, max_interactions: int = 25) -> None:
        self._timeout_ms = timeout_ms
        self._max_interactions = max_interactions
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._start_lock = asyncio.Lock()

    async def _get_browser(self) -> Browser:
        async with self._start_lock:
            if self._browser is None or not self._browser.is_connected():
                await self.close()
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(headless=True)
            return self._browser

    async def close(self) -> None:
        if self._browser is not None:
            with contextlib.suppress(PlaywrightError):
                await self._browser.close()
        if self._playwright is not None:
            await self._playwright.stop()
        self._browser = self._playwright = None

    async def render(self, mirror: Mirror, page_key: str) -> RenderResult:
        if not mirror.exists(page_key):
            raise RenderError(f"Page file is not available locally: {page_key}")
        try:
            # Overall deadline so a runaway script cannot block ingestion.
            return await asyncio.wait_for(
                self._render(mirror, page_key), timeout=self._timeout_ms * 4 / 1000
            )
        except TimeoutError as exc:
            raise RenderError(f"Rendering timed out: {page_key}") from exc
        except PlaywrightError as exc:
            raise RenderError(f"Rendering failed for {page_key}: {exc.message}") from exc

    async def _render(self, mirror: Mirror, page_key: str) -> RenderResult:
        browser = await self._get_browser()
        context = await browser.new_context(service_workers="block")
        requested: set[str] = set()
        alerts: list[str] = []
        loaded = False
        pending = 0  # requests currently being answered by us
        try:
            page = await context.new_page()
            page.set_default_timeout(self._timeout_ms)

            async def serve(route: Route) -> None:
                nonlocal pending
                pending += 1
                try:
                    await answer(route)
                finally:
                    pending -= 1

            async def answer(route: Route) -> None:
                request = route.request
                url = urlsplit(request.url)
                if f"{url.scheme}://{url.netloc}" != ORIGIN:
                    await route.abort()
                    return
                # Do not let a clicked button navigate away from the page.
                if loaded and request.is_navigation_request() and request.frame == page.main_frame:
                    await route.abort("aborted")
                    return
                key = unquote(url.path).lstrip("/") or "index.html"
                requested.add(key)
                if not mirror.exists(key):
                    await route.fulfill(status=404, body="Not found")
                    return
                path = mirror.path(key)
                content_type = _CONTENT_TYPES.get(path.suffix.lower()) or (
                    mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                )
                await route.fulfill(path=path, content_type=content_type)

            async def on_dialog(dialog: Dialog) -> None:
                alerts.append(dialog.message)
                await dialog.dismiss()

            await context.route("**/*", serve)
            page.on("dialog", on_dialog)

            await page.goto(f"{ORIGIN}/{quote(page_key)}", wait_until="load")
            loaded = True
            def busy() -> bool:
                return pending > 0

            await self._settle(page, busy)
            await page.evaluate(_SCROLL_JS)
            await self._settle(page, busy)

            lines = await self._stable_lines(page, busy)
            seen = set(lines)
            title = await page.title()

            count = await page.evaluate(_MARK_TRIGGERS_JS, self._max_interactions)
            for index in range(count):
                # A DOM click works even when an open modal covers the element.
                await page.evaluate(
                    "i => document.querySelector(`[data-render-trigger=\"${i}\"]`)?.click()",
                    index,
                )
                await self._settle(page, busy)
                for line in await page.evaluate(_EXTRACT_JS):
                    if line not in seen:
                        seen.add(line)
                        lines.append(line)

            lines.extend(message for message in dict.fromkeys(alerts) if message not in seen)
            requested.discard(page_key)
            return RenderResult(title=title.strip(), content="\n".join(lines), requested=requested)
        finally:
            await context.close()

    async def _settle(self, page: Page, busy: Callable[[], bool]) -> None:
        """Wait until no request is in flight and the DOM has stopped changing."""
        for _ in range(4):
            deadline = time.monotonic() + 5
            while busy() and time.monotonic() < deadline:
                await page.wait_for_timeout(50)
            await page.evaluate(_DOM_QUIET_JS)
            if not busy():
                return

    async def _stable_lines(self, page: Page, busy: Callable[[], bool]) -> list[str]:
        """Read the text until two consecutive reads match."""
        previous: list[str] = await page.evaluate(_EXTRACT_JS)
        for _ in range(5):
            await self._settle(page, busy)
            current: list[str] = await page.evaluate(_EXTRACT_JS)
            if current == previous:
                return current
            previous = current
        return previous