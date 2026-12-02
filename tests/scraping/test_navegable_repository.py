"""Integration tests for NavegableRepository over a warm LiveSession.

Every test drives the real Patchright session in a real browser — the
project's no-mocks rule leaves no substitute for that. What differs is the
page it reads: the ones marked ``network`` assert on the real ENS corpus and
so need the live site, while the rest read fixture pages served by a real
local HTTP server, which is what lets them pin down missing frames, data that
never arrives and malformed data that the live page cannot be made to exhibit
on demand.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from ensmcp.domain.models import CategoryGroup, DimensionLevel, SystemCategory
from ensmcp.scraping.errors import MeasurePageStructureError
from ensmcp.scraping.navegable_repository import NavegableRepository
from ensmcp.scraping.selectors import (
    CONTENT_IFRAME_URL_FRAGMENT,
    DATA_GLOBAL,
    ENS_NAVEGABLE_URL,
)
from tests.support import (
    CONTENT_PAGE_FILENAME,
    HARNESS_GUARD_S,
    MEASURE,
    MEASURE_PAGE_HTML,
    NO_DATA_HTML,
    OUTER_IFRAME_HTML,
    OUTER_PAGE_FILENAME,
    PARTIAL_DATA_HTML,
    REINFORCED_MEASURE,
    Utf8RequestHandler,
    check,
    data_page,
    ens_data,
    late_data_page,
    live_session,
    local_repository,
    local_session,
    local_site,
    require,
    site_files,
    threaded_http_server,
)


@pytest.mark.network
async def test_fetch_corpus_returns_the_three_top_level_groups() -> None:
    async with live_session(timeout_ms=60000) as session:
        repository = NavegableRepository(session)
        categories = (await repository.fetch_corpus())[0]

        check(len(categories) > 0)
        check(all(category.code.split(".")[0] in {"org", "op", "mp"} for category in categories))
        groups = {category.group for category in categories}
        check(groups == set(CategoryGroup))


@pytest.mark.network
async def test_fetch_corpus_returns_real_ens_measures_with_descriptions() -> None:
    async with live_session(timeout_ms=60000) as session:
        repository = NavegableRepository(session)
        measures = (await repository.fetch_corpus())[1]

        check(len(measures) == 73, f"{len(measures)} medidas")
        check(all(measure.dimensions for measure in measures))
        check(all(measure.description for measure in measures))
        check(all(measure.audit_requirements for measure in measures))
        check("org.1" in {measure.code for measure in measures})


@pytest.mark.network
async def test_every_reinforcement_of_the_real_corpus_carries_its_wording() -> None:
    # The one claim only the live corpus can settle: the refuerzos the
    # applicability cells name ("+ R1") and the RD sections the site ships line
    # up by code across all 73 measures. A rebuild that renumbered either side
    # stops the read here instead of serving refuerzos with no wording.
    async with live_session(timeout_ms=60000) as session:
        repository = NavegableRepository(session)
        measures = (await repository.fetch_corpus())[1]

        reinforcements = [r for measure in measures for r in measure.reinforcements]
        check(len(reinforcements) > 100, f"only {len(reinforcements)} reinforcements found")
        check(all(r.text for r in reinforcements))
        # The choice form the RD uses for op.acc.5 has to survive the live
        # read, not just the fixture.
        check(any(r.alternative for r in reinforcements))


@pytest.mark.network
async def test_every_measure_of_the_real_corpus_carries_the_wording_of_the_rd() -> None:
    async with live_session(timeout_ms=60000) as session:
        repository = NavegableRepository(session)
        measures = (await repository.fetch_corpus())[1]

        check(all(measure.norm_text for measure in measures))
        org_4 = next(measure for measure in measures if measure.code == "org.4")
        check(
            org_4.norm_text.startswith("Se establecerá un proceso formal de autorizaciones"),
            f"org.4 empezaba por {org_4.norm_text[:60]!r}",
        )
        # Lo que exige el RD y lo que pregunta la 808 son dos textos distintos.
        check(org_4.description != org_4.norm_text, "description y norm_text coinciden")


async def test_repository_raises_when_the_page_has_no_iframe_at_all() -> None:
    # A local page with no <iframe> at all, so wait_for_selector times out
    # inside LiveSession.start() and its cleanup-and-reraise path runs.
    with local_site({OUTER_PAGE_FILENAME: "<p>no iframe here</p>"}) as base_url:
        async with local_session(base_url, timeout_ms=2000) as session:
            repository = NavegableRepository(session)
            with pytest.raises(MeasurePageStructureError) as excinfo:
                await repository.fetch_corpus()

            check(excinfo.value.selector == "iframe")


async def test_repository_raises_when_no_iframe_matches_the_content_fragment() -> None:
    # A real <iframe>, just not the ENS content one — the shape a rebuild that
    # moves the app elsewhere has, which is exactly what the December 2026 one
    # did. Under a harness guard: the deadline is a hand-written loop, and if it
    # broke nothing else would cut it.
    with local_site(
        {
            OUTER_PAGE_FILENAME: '<iframe src="something-else.html"></iframe>',
            "something-else.html": "<p>not the ENS content frame</p>",
        }
    ) as base_url:
        async with local_session(base_url, timeout_ms=5000) as session:
            repository = NavegableRepository(session)
            with pytest.raises(MeasurePageStructureError) as excinfo:
                await asyncio.wait_for(repository.fetch_corpus(), timeout=HARNESS_GUARD_S)

            check(excinfo.value.selector == CONTENT_IFRAME_URL_FRAGMENT)


async def test_repository_raises_when_the_data_never_appears_in_time() -> None:
    # The frame lookup and the data wait share one deadline, so the timeout
    # leaves room for a cold Chromium to resolve the frame on a loaded Windows
    # runner; 2s was not enough there.
    async with local_repository(site_files(NO_DATA_HTML), timeout_ms=5000) as repository:
        with pytest.raises(MeasurePageStructureError) as excinfo:
            await asyncio.wait_for(repository.fetch_corpus(), timeout=HARNESS_GUARD_S)

        check(excinfo.value.selector == DATA_GLOBAL, f"{excinfo.value}")


async def test_a_half_loaded_data_global_is_not_read_as_an_empty_corpus() -> None:
    # The site fills the global by parts: groups first, measures later. Reading
    # in that window would hand the parser no measures at all, so the session
    # keeps waiting for every part — and here, where they never come, says so.
    async with local_repository(site_files(PARTIAL_DATA_HTML), timeout_ms=5000) as repository:
        with pytest.raises(MeasurePageStructureError) as excinfo:
            await asyncio.wait_for(repository.fetch_corpus(), timeout=HARNESS_GUARD_S)

        check(excinfo.value.selector == DATA_GLOBAL, f"{excinfo.value}")


async def test_data_published_after_load_is_waited_for() -> None:
    # The real scripts publish the global after the frame has loaded. Reading
    # right away would find nothing; the session polls until it is there.
    async with local_repository(site_files(late_data_page(ens_data(MEASURE), 500))) as repository:
        measures = (await repository.fetch_corpus())[1]

    check([measure.code for measure in measures] == ["org.1"])


async def test_a_read_measure_carries_table_wording_and_questionnaire() -> None:
    groups = ({"id": "mp", "title": "Medidas de protección", "parent": None},)
    async with local_repository(
        site_files(data_page(REINFORCED_MEASURE, groups=groups))
    ) as repository:
        categories, measures = await repository.fetch_corpus()

    check(
        [(c.code, c.name, c.group) for c in categories]
        == [("mp", "Medidas de protección", CategoryGroup.MEDIDAS_PROTECCION)]
    )
    measure = require(next(iter(measures), None), "no se leyó ninguna medida")
    check(measure.code == "mp.s.4")
    check(measure.levels == frozenset({DimensionLevel.MEDIO, DimensionLevel.ALTO}))
    check(
        measure.norm_text
        == "\u2013 [mp.s.4.1] Se cumplirá protección frente a denegación de servicio."
    )
    reinforcement = require(next(iter(measure.reinforcements), None), "sin refuerzos")
    check(reinforcement.code == "R1" and reinforcement.level is DimensionLevel.ALTO)
    check(reinforcement.text == "R1-Refuerzo R1.\n\u2013 [mp.s.4.r1.1] Redacción de R1.")
    questions = [
        (r.position, r.code, r.level, r.essential, r.question) for r in measure.audit_requirements
    ]
    check(
        questions
        == [
            (0, "mp.s.4", SystemCategory.MEDIA, True, "¿Se cumple lo básico?"),
            (1, "mp.s.4", SystemCategory.MEDIA, False, "¿Se ha documentado?"),
        ],
        f"{questions}",
    )
    check(measure.description == "¿Se cumple lo básico? ¿Se ha documentado?")


@contextmanager
def _site_whose_measure_changes_after_the_first_load() -> Iterator[str]:
    """org.1 on the first load of the content frame, mp.s.4 on every later one."""
    loads = {"content": 0}

    class _Handler(Utf8RequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler protocol
            path = self.path.lstrip("/")
            if path == OUTER_PAGE_FILENAME:
                self._send(OUTER_IFRAME_HTML, "text/html")
            elif path == CONTENT_PAGE_FILENAME:
                loads["content"] += 1
                first = loads["content"] == 1
                self._send(
                    MEASURE_PAGE_HTML if first else data_page(REINFORCED_MEASURE), "text/html"
                )
            else:
                self.send_error(404)

    with threaded_http_server(_Handler) as base_url:
        yield base_url


async def test_refresh_makes_the_next_read_see_what_the_site_serves_now() -> None:
    with _site_whose_measure_changes_after_the_first_load() as base_url:
        async with local_session(base_url) as session:
            repository = NavegableRepository(session)
            before = [m.code for m in (await repository.fetch_corpus())[1]]
            await repository.refresh()
            after = [m.code for m in (await repository.fetch_corpus())[1]]

    check(before == ["org.1"] and after == ["mp.s.4"], f"{before} -> {after}")


def test_ens_navegable_url_points_at_the_real_site() -> None:
    check(ENS_NAVEGABLE_URL == "https://gobernanza.ccn-cert.cni.es/ens-navegable")


async def test_read_rejects_a_duplicate_category_code() -> None:
    group = {"id": "org", "title": "Marco organizativo", "parent": None}
    async with local_repository(
        site_files(data_page(MEASURE, groups=(group, group)))
    ) as repository:
        with pytest.raises(ValueError, match=r"duplicate category code: org\b"):
            await repository.fetch_corpus()


async def test_read_rejects_73_copies_of_a_measure_code() -> None:
    async with local_repository(site_files(data_page(*([MEASURE] * 73)))) as repository:
        with pytest.raises(ValueError, match=r"duplicate measure code: org\.1\b"):
            await repository.fetch_corpus()


async def test_concurrent_refresh_and_read_keep_state_consistent() -> None:
    # The MCP server dispatches tool calls concurrently against this one
    # repository, and a refresh_live_page reloads the frame a read is using.
    # The repository lock serialises both; the final state is the one measure
    # the fixture serves, intact.
    async with local_repository(site_files(MEASURE_PAGE_HTML)) as repository:
        await repository.fetch_corpus()

        await asyncio.gather(
            repository.refresh(),
            repository.fetch_corpus(),
            repository.fetch_corpus(),
        )

        measures = (await repository.fetch_corpus())[1]
        check([measure.code for measure in measures] == ["org.1"])
