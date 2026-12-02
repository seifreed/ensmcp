"""URL, frame and data-global constants for the live ENS Navegable site.

Taken from a real capture of gobernanza.ccn-cert.cni.es (see
scripts/capture_dom.py), not guessed: since the December 2026 rebuild
/ens-navegable embeds ``<iframe src="/ens-navegable-app/index.html">``, and
that frame's own scripts load every measure into ``window.ENS_DATA_PARTS``.
The old ``/ens-navegable-contenido`` frame, its ``#tablaResumen`` and the
``requisitos.js``/``norms/ens.js`` assets all answer 404 now.
"""

ENS_NAVEGABLE_URL = "https://gobernanza.ccn-cert.cni.es/ens-navegable"
CONTENT_IFRAME_URL_FRAGMENT = "ens-navegable-app"
CONTENT_IFRAME_SELECTOR = "iframe"

DATA_GLOBAL = "ENS_DATA_PARTS"
