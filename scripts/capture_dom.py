"""One-off helper: dump everything ENS Navegable serves, for offline study.

Run this from a network where the site is actually reachable. It saves what the
live page renders and loads, so parsers can be written against a captured
artifact instead of guessed ones — that is where ``src/ensmcp/scraping/
selectors.py`` and ``tests/scraping/fixtures/ens_data.json`` came from.

Since the December 2026 rebuild the content iframe is
``/ens-navegable-app/index.html`` and every measure arrives as structured data
in ``window.ENS_DATA_PARTS``: the summary row, the RD wording of the measure
and of each refuerzo, and the CCN-STIC 808 checks. The old frame
(``/ens-navegable-contenido``), its ``#tablaResumen`` and the
``requisitos.js``/``norms/ens.js`` assets all answer 404. The capture writes:

1. ``responses.txt`` — every URL the page fetched, with its status.
2. ``outer.html`` and ``content-frame.html`` — both DOMs as rendered.
3. ``ens-data.json`` — ``window.ENS_DATA_PARTS``, serialised in the page's
   main world, which is exactly what ``NavegableRepository`` parses.

The data also carries parts the server does not use: ``articles`` (the RD's
articulado, with AI-written summaries), per-measure ``aiSummary``/
``aiSummaryV2``/``operationalSummary`` (AI-generated, explicitly not binding)
and ``i18n`` translations. The CCN-STIC 808 articles and evidence keep coming
from the guide's PDF (``scripts/build_guia_808.py``).

Uses the same ``PersistentBrowserContext`` as the main scraper
(``src/ensmcp/scraping/live_session.py``) so the site's WAF does not detect
the browser as automation. The WAF blocks headless browsers, so this
launches a headed real Chrome (``channel="chrome"``), which requires Google
Chrome installed and a display.

Usage:
    python scripts/capture_dom.py [output_dir]
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from patchright.async_api import Frame, Page

from ensmcp.scraping.ens_data import REQUIRED_PARTS
from ensmcp.scraping.errors import MeasurePageStructureError
from ensmcp.scraping.live_session import (
    DATA_READY_JS,
    READ_DATA_JS,
    STEALTH_CHANNEL,
    STEALTH_HEADLESS,
)
from ensmcp.scraping.persistent_context import PersistentBrowserContext
from ensmcp.scraping.selectors import (
    CONTENT_IFRAME_URL_FRAGMENT,
    DATA_GLOBAL,
    ENS_NAVEGABLE_URL,
)

DEFAULT_OUTPUT_DIR = Path("captura_ens_navegable")

NAVIGATION_TIMEOUT_MS = 45000
# The frame's scripts fill the data global after load; a settle window lets
# the response log catch what they fetch on the way.
SETTLE_MS = 3000
POLL_INTERVAL_S = 0.1


async def _content_frame(page: Page, timeout_ms: int = NAVIGATION_TIMEOUT_MS) -> Frame:
    """Return the content iframe once its ENS data is loaded.

    ``timeout_ms`` is a parameter for the same reason ``LiveSession`` takes one:
    a fixture site answers instantly and a test of the *timeout* should not sit
    out the 45 s a live capture is willing to wait.

    El fallo tiene que decir qué faltó —el frame o sus datos—, como hace
    ``LiveSession`` en producción: ante una interstitial del WAF o un rediseño
    es lo único que esta herramienta tiene que contar.
    """
    frame = next((f for f in page.frames if CONTENT_IFRAME_URL_FRAGMENT in f.url), None)
    if frame is None:
        raise MeasurePageStructureError(page.url, CONTENT_IFRAME_URL_FRAGMENT, timeout_ms)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while not await frame.evaluate(DATA_READY_JS, list(REQUIRED_PARTS), isolated_context=False):
        if loop.time() >= deadline:
            raise MeasurePageStructureError(frame.url, DATA_GLOBAL, timeout_ms)
        await asyncio.sleep(POLL_INTERVAL_S)
    return frame


async def capture(
    output_dir: Path,
    url: str = ENS_NAVEGABLE_URL,
    *,
    headless: bool = STEALTH_HEADLESS,
    channel: str | None = STEALTH_CHANNEL,
) -> None:
    """Render ``url`` in a real browser and dump it to output_dir.

    The three keyword defaults are the live capture; they are parameters so the
    teardown below — the ``finally`` that must close the browser even when
    writing the URL log fails — can be exercised against a local site.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    browser = PersistentBrowserContext(headless=headless, channel=channel)
    page = await browser.open()
    responses: list[str] = []
    page.on("response", lambda response: responses.append(f"{response.status} {response.url}"))
    try:
        await page.goto(url, wait_until="networkidle", timeout=NAVIGATION_TIMEOUT_MS)
        await page.wait_for_timeout(SETTLE_MS)
        (output_dir / "outer.html").write_text(await page.content(), encoding="utf-8")
        frame = await _content_frame(page)
        (output_dir / "content-frame.html").write_text(await frame.content(), encoding="utf-8")
        data = json.loads(await frame.evaluate(READ_DATA_JS, isolated_context=False))
        (output_dir / "ens-data.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    finally:
        # Written in the finally so a failure mid-capture still leaves the URL
        # log behind — the cheapest answer, and the one most likely to show a
        # rebuild. Wrapped in its own ``try`` so a write that fails (a read-only
        # or full output directory) cannot leak the Chrome and its profile.
        try:
            (output_dir / "responses.txt").write_text("\n".join(responses), encoding="utf-8")
        finally:
            await browser.close()


def main() -> None:
    """Entry point: resolve the output directory and run the capture."""
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT_DIR
    asyncio.run(capture(output_dir))
    print(f"Saved capture to {output_dir}/")
    for name in sorted(p.name for p in output_dir.iterdir()):
        print(f"  {name}")


if __name__ == "__main__":
    main()
