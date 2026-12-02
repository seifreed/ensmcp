"""Live MeasureRepository backed by a warm Patchright session over ENS Navegable.

A ``LiveSession`` owns the headed Chrome and the content iframe for the whole
server lifetime; this repository asks it for the frame's ``ENS_DATA_PARTS`` and
hands them to the pure parser in ``ens_data``. Everything a measure carries —
the table row, the RD wording and the CCN-STIC 808 questionnaire — comes out of
that one read.
"""

from __future__ import annotations

import asyncio

from ensmcp.domain.models import Category, SecurityMeasure
from ensmcp.scraping.ens_data import parse_ens_data
from ensmcp.scraping.live_session import LiveSession


class NavegableRepository:
    """Reads categories and measures from the live ENS Navegable page.

    Reuses the warm frame of an injected ``LiveSession`` instead of opening a
    fresh browser per call, so repeated MCP queries no longer relaunch Chrome.

    A single ``asyncio.Lock`` serialises reads against ``refresh()``: the MCP
    server dispatches tool calls concurrently against this one shared
    repository, and a read must not interleave with the reload that replaces
    the frame it is reading from.
    """

    def __init__(self, session: LiveSession) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    async def fetch_corpus(self) -> tuple[list[Category], list[SecurityMeasure]]:
        """Return both halves from one read of the page's data."""
        async with self._lock:
            return parse_ens_data(await self._session.read_data())

    async def refresh(self) -> None:
        """Reload the live page so the next read sees what the site serves now."""
        async with self._lock:
            await self._session.refresh()
