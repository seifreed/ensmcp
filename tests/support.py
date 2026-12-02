"""Shared test helpers: assertions, fixture pages, and local browser sessions.

``check`` and ``require`` exist because bandit's B101 (assert_used) flags the
``assert`` statement anywhere in the tree, tests included, and the project's
quality gate forbids silencing bandit findings via ``# nosec``, ``skips`` or
``exclude_dirs``. Both raise ``AssertionError`` explicitly instead, so tests
read like normal pytest assertions without tripping B101.

The rest builds fixture sites and the sessions that scrape them:
``site_files``/``data_page`` compose the pages, ``local_site`` and
``threaded_http_server`` serve them over a real socket, and ``local_session``
and ``local_repository`` point a real headless browser at the result. That is
what lets the suite reach 100% coverage with no network and no test doubles.
"""

from __future__ import annotations

import functools
import glob
import http.server
import json
import re
import tempfile
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from os import PathLike
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

import pytest

from ensmcp.domain.models import ApplicabilityLevel, Reinforcement
from ensmcp.scraping.live_session import STEALTH_CHANNEL, STEALTH_HEADLESS, LiveSession
from ensmcp.scraping.navegable_repository import NavegableRepository
from ensmcp.scraping.persistent_context import DEFAULT_TIMEOUT_MS
from ensmcp.scraping.selectors import (
    CONTENT_IFRAME_URL_FRAGMENT,
    DATA_GLOBAL,
    ENS_NAVEGABLE_URL,
)

# El corte del arnés para un `await` que sólo puede colgarse si el código bajo
# prueba está roto. Un test que se cuelga no falla: se come el tiempo del job
# entero y no dice nada, así que todo await cuyo límite lo ponga el propio código
# (un `while True` con fecha límite, un fetch sin timeout) va envuelto en esto.
HARNESS_GUARD_S = 20.0

# El prefijo que ``PersistentBrowserContext.open()`` pasa a ``tempfile.mkdtemp``.
_PROFILE_GLOB = "ensmcp-*"


def leftover_profiles() -> set[Path]:
    """Los perfiles temporales de Chrome que hay ahora mismo en el directorio temporal.

    Compartido porque hay dos dueños de la misma fuga: ``PersistentBrowserContext``,
    que crea el directorio, y ``LiveSession``, que es quien tiene que cerrarlo
    cuando la primera navegación falla. Lo que se comprueba siempre es el disco y
    no los campos internos — esa distinción está explicada en
    ``test_open_cleans_up_after_a_failed_launch``.
    """
    return {Path(path) for path in glob.glob(str(Path(tempfile.gettempdir()) / _PROFILE_GLOB))}


def check(condition: bool, message: str = "") -> None:
    """Raise AssertionError with ``message`` when ``condition`` is false."""
    if not condition:
        raise AssertionError(message)


def require[T](value: T | None, message: str = "") -> T:
    """Return ``value``, raising AssertionError when it is None.

    ``check`` takes a bool, so it cannot narrow a type: every
    ``check(x is not None)`` had to be followed by an ``if x is not None:``
    guard whose false branch can never be reached, since ``check`` would
    already have raised. That guard was dead code kept alive purely to satisfy
    the type checker. Narrowing by return type instead makes it unnecessary.
    """
    if value is None:
        raise AssertionError(message or "expected a value, but it was None")
    return value


def set_json_value(document: dict[str, Any], path: tuple[str | int, ...], value: object) -> None:
    """Set a nested JSON value used by malformed-document tests."""
    target: Any = document
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value


def check_invalid_json_shape(
    load: Callable[[str], object], document: dict[str, object], expected: str
) -> None:
    """Check the shape-error contract shared by both versioned codecs."""
    with pytest.raises(ValueError, match="does not have its shape") as excinfo:
        load(json.dumps(document))
    check(expected in str(excinfo.value), f"el mensaje no localiza el fallo: {excinfo.value}")


FIXTURES_DIR = Path(__file__).parent / "scraping" / "fixtures"
REAL_ENS_DATA_PATH = FIXTURES_DIR / "ens_data.json"


def real_ens_data() -> dict[str, Any]:
    """The real ``window.ENS_DATA_PARTS``, captured by ``scripts/capture_dom.py``.

    Trimmed of what the server does not read (AI summaries, translations, the
    PDF source lines), and nothing else: every field the parser uses is there
    exactly as the site served it.
    """
    return cast("dict[str, Any]", json.loads(REAL_ENS_DATA_PATH.read_text(encoding="utf-8")))


def measure_entry(
    code: str, title: str, dimension: str, cells: tuple[str, str, str]
) -> dict[str, Any]:
    """One measure of ``ENS_DATA_PARTS``, the shape the real site serves.

    El texto es inventado, sólo la forma importa: una sección ``base`` con la
    redacción del RD, una sección ``refuerzo`` por cada refuerzo que nombran las
    celdas —el parser exige redacción para todos los que la fila pide— y una
    comprobación CCN-STIC 808 esencial con una subpregunta.
    """
    named = sorted({part for cell in cells for part in re.findall(r"R\d+", cell)})
    sections: list[dict[str, Any]] = [
        {
            "type": "base",
            "title": "Requisitos",
            "paragraphs": [],
            "items": [{"id": f"{code}.1", "text": f"Se cumplirá {title.lower()}."}],
        }
    ]
    sections.extend(
        {
            "type": "refuerzo",
            "id": name,
            "title": f"Refuerzo {name}",
            "paragraphs": [],
            "items": [{"id": f"{code}.{name.lower()}.1", "text": f"Redacción de {name}."}],
        }
        for name in named
    )
    return {
        "code": code,
        "title": title,
        "group": code.split(".")[0],
        "dimensionMode": dimension,
        "applicability": dict(zip(("bajo", "medio", "alto"), cells, strict=True)),
        "rd": {"introBlocks": [], "requirementSections": sections},
        "ccn808": {
            "checks": [
                {
                    "id": code,
                    "question": "¿Se cumple lo básico?",
                    "essential": True,
                    "subchecks": [{"text": "¿Se ha documentado?", "essential": False}],
                }
            ]
        },
    }


# The real org.1, mp.s.4 and op.acc.5 rows: a plain measure, one whose Alto cell
# carries a refuerzo, and the one where the table asks for a *choice*
# ("+ [R1 o R2 o R3 o R4]") and mixes it with a required refuerzo.
MEASURE = measure_entry("org.1", "Política de seguridad", "Categoría", ("aplica",) * 3)
REINFORCED_MEASURE = measure_entry(
    "mp.s.4", "Protección frente a denegación de servicio", "D", ("n.a.", "aplica", "+ R1")
)
CHOICE_MEASURE = measure_entry(
    "op.acc.5",
    "Mecanismo de autenticación (usuarios externos)",
    "C I T A",
    ("+ [R1 o R2 o R3 o R4]", "+ [R2 o R3 o R4] + R5", "+ [R2 o R3 o R4] + R5"),
)


def ens_data(*measures: dict[str, Any], groups: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """An ``ENS_DATA_PARTS`` holding ``measures``, filed by their group."""
    data: dict[str, Any] = {"groups": list(groups)}
    for part in ("org", "op", "mp"):
        data[f"measures_{part}"] = [m for m in measures if m["group"] == part]
    return data


def data_page_for(data: object) -> str:
    """A content page whose script publishes ``data`` the way the site does."""
    return f"<script>window.{DATA_GLOBAL} = {json.dumps(data)};</script><p>ENS</p>"


def late_data_page(data: object, delay_ms: int) -> str:
    """A content page that publishes ``data`` only ``delay_ms`` after loading.

    The real scripts publish the global after the frame's load event, which is
    the window a read that does not wait would land in.
    """
    return (
        f"<script>setTimeout(() => {{ window.{DATA_GLOBAL} = {json.dumps(data)}; }}, "
        f"{delay_ms});</script><p>ENS</p>"
    )


def data_page(*measures: dict[str, Any], groups: tuple[dict[str, Any], ...] = ()) -> str:
    """A content page publishing ``measures``."""
    return data_page_for(ens_data(*measures, groups=groups))


# Fixture-site paths derived from the production constants rather than
# retyped: LiveSession resolves the content frame by matching
# CONTENT_IFRAME_URL_FRAGMENT against the frame url, so hardcoding it here
# would let a change in selectors.py leave every fixture serving the old path.
OUTER_PAGE_FILENAME = "outer.html"
CONTENT_PAGE_FILENAME = f"{CONTENT_IFRAME_URL_FRAGMENT}.html"

# The outer page every local fixture site serves: a bare iframe pointing at
# the content page, mirroring the real ens-navegable page's shape.
OUTER_IFRAME_HTML = f'<iframe src="{CONTENT_PAGE_FILENAME}"></iframe>'

# A content page that never publishes the data — for tests of what happens
# when it never appears (a refresh gone wrong, a broken page, a rebuild).
NO_DATA_HTML = "<p>no ENS data here</p>"

# The site fills the global by parts. Groups already there and no measure part
# yet is the window a read must not land in.
PARTIAL_DATA_HTML = data_page_for({"groups": []})

# The one-real-measure page every fixture site serves when the test needs a
# read to actually yield a parseable measure.
MEASURE_PAGE_HTML = data_page(MEASURE)

# A local fixture site answers instantly, but the first Chromium launch on a
# cold CI runner (Windows especially) can take well over ten seconds, and this
# timeout has to cover both. Raising it only delays how fast a *real* failure
# is reported; the tests that assert on a timeout pass their own, tighter one.
LOCAL_TIMEOUT_MS = 60000


def site_files(content_html: str) -> dict[str, str]:
    """The file set a local fixture site serves, keyed by the real paths."""
    return {OUTER_PAGE_FILENAME: OUTER_IFRAME_HTML, CONTENT_PAGE_FILENAME: content_html}


@asynccontextmanager
async def live_session(
    url: str = ENS_NAVEGABLE_URL,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    headless: bool = STEALTH_HEADLESS,
    channel: str | None = STEALTH_CHANNEL,
) -> AsyncIterator[LiveSession]:
    """A ``LiveSession`` that always closes, even when the test body raises."""
    session = LiveSession(url=url, timeout_ms=timeout_ms, headless=headless, channel=channel)
    try:
        yield session
    finally:
        await session.close()


@asynccontextmanager
async def local_session(
    base_url: str, timeout_ms: int = LOCAL_TIMEOUT_MS
) -> AsyncIterator[LiveSession]:
    """A ``LiveSession`` over a local fixture site's outer page.

    Headless bundled Chromium (``channel=None``), unlike the headed real
    Chrome the ``STEALTH_*`` defaults select: that one exists only to get past
    the live site's WAF, which a local server obviously does not have.
    """
    async with live_session(
        url=f"{base_url}/{OUTER_PAGE_FILENAME}",
        timeout_ms=timeout_ms,
        headless=True,
        channel=None,
    ) as session:
        yield session


@asynccontextmanager
async def local_repository(
    files: dict[str, str], timeout_ms: int = LOCAL_TIMEOUT_MS
) -> AsyncIterator[NavegableRepository]:
    """A ``NavegableRepository`` scraping a local fixture site.

    The whole ``local_site`` + ``local_session`` + ``NavegableRepository``
    stack, which is what every offline scraper test wants. The two tests that
    also need the ``LiveSession`` itself (to kill its page, or to drive a
    stateful server that ``local_site`` cannot serve) compose the two halves
    by hand instead.
    """
    with local_site(files) as base_url:
        async with local_session(base_url, timeout_ms=timeout_ms) as session:
            yield NavegableRepository(session)


class _Utf8RequestHandler(http.server.SimpleHTTPRequestHandler):
    """``SimpleHTTPRequestHandler``, but text responses always declare UTF-8.

    Fixture files are always written as UTF-8 (see ``local_site()`` below),
    but the base handler's guessed Content-Type never carries a charset —
    without one, a real browser has to sniff the encoding of anything
    outside plain ASCII, and Chromium's guess is not UTF-8. That silently
    scrambled every accented character (real ENS Navegable text: "í", "ó",
    "ñ", ...) in any fixture HTML served this way.
    """

    def guess_type(self, path: str | PathLike[str]) -> str:
        content_type = super().guess_type(path)
        if content_type.startswith("text/") and "charset=" not in content_type:
            return f"{content_type}; charset=utf-8"
        return content_type


class Utf8RequestHandler(http.server.BaseHTTPRequestHandler):
    """Quiet handler for stateful fixture sites with UTF-8 text responses."""

    def _send(self, body: str, content_type: str) -> None:
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


_RequestHandlerFactory = Callable[..., http.server.BaseHTTPRequestHandler]


@contextmanager
def threaded_http_server(handler: _RequestHandlerFactory) -> Iterator[str]:
    """Run ``handler`` on a real ``ThreadingHTTPServer``, yielding its base URL.

    A real socket and a real background thread, not a mock. Factored out of
    ``local_site`` because ``test_live_session.py`` needs the same bootstrap
    for a handler that serves *stateful* responses (not files from disk).
    """
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@contextmanager
def local_site(files: dict[str, str]) -> Iterator[str]:
    """Serve ``files`` (relative path -> content) over a real local HTTP server.

    For scraper-logic edge cases (a missing selector, an empty table row)
    that the live page's own content cannot be relied on to exhibit on
    demand. Yields the server's base URL.
    """
    with TemporaryDirectory() as root:
        for relative_path, content in files.items():
            path = Path(root) / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        handler = functools.partial(_Utf8RequestHandler, directory=root)
        with threaded_http_server(handler) as base_url:
            yield base_url


# Cuántas parejas se prueban antes de rendirse. Cada una vale la mitad de las
# veces, así que agotar cien es un suceso de probabilidad 2**-100: el bucle
# termina siempre, y el límite sólo está para que no pueda no terminar.
_TIE_ATTEMPTS = 100


def a_reinforcement_tie_the_set_iterates_backwards() -> tuple[frozenset[Reinforcement], str, str]:
    """Dos refuerzos que sólo difieren en la redacción y que el conjunto itera al revés.

    Las dos ordenaciones que llevan ``text`` en su clave —la de ``snapshot.codec``
    y la del payload— existen porque un ``Reinforcement`` tiene cuatro campos y
    la clave enumeraba tres: dos que empatan en nivel, código y ``alternative``
    salían en el orden de iteración del frozenset, que es arbitrario **entre
    procesos**. Afirmarlo con una pareja fija de textos no lo comprueba, aunque
    lo diga: el hash de una cadena está aleatorizado por ``PYTHONHASHSEED``, así
    que esa pareja itera ya ordenada en cerca de la mitad de los arranques, y en
    ésos la comprobación pasa igual con la clave rota. Medido sobre ocho
    semillas: tres la dejaban pasar.

    Buscar la pareja en vez de fijarla quita esa moneda al aire. Se prueban
    redacciones hasta dar con unas que el conjunto itere al revés de como se
    ordenan; a partir de ahí, una clave sin ``text`` no puede dar el orden
    ordenado, sea cual sea la semilla — que es lo que aquellas afirmaciones
    prometían y no cumplían.
    """
    for attempt in range(_TIE_ATTEMPTS):
        first, second = f"aaa redacción {attempt}", f"zzz redacción {attempt}"
        tied = frozenset(
            {
                Reinforcement("R1", ApplicabilityLevel.BASICO, True, first),
                Reinforcement("R1", ApplicabilityLevel.BASICO, True, second),
            }
        )
        if [item.text for item in tied] == [second, first]:
            return tied, first, second
    raise AssertionError(f"ninguna de {_TIE_ATTEMPTS} parejas se itera al revés")
