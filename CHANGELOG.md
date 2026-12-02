# Changelog

## Unreleased

## 0.2.0 - 2026-12-02

- Dependencias bloqueadas actualizadas por avisos de seguridad: `urllib3` 2.8.0, `pyjwt` 2.15.1, `filelock` 4.3.2, `certifi` 2026.11.20, `msgpack` 1.2.4, `opentelemetry-api` 1.45.3 y `black` 26.10.1.
- CI en Windows: la instalación desde `pylock.toml` usa `python -m pip`, porque el lock fija también `pip` y Windows no deja que `pip.exe` se sustituya a sí mismo.
- Adaptación al ENS Navegable reconstruido (diciembre de 2026): la página ya no sirve `#tablaResumen`, `requisitos.js` ni `norms/ens.js` (todos devuelven 404) y publica cada medida como datos estructurados en `window.ENS_DATA_PARTS` dentro de `/ens-navegable-app/index.html`. `--check-updates`, `--live` y `scripts/capture_dom.py` vuelven a funcionar leyendo ese global desde la propia página.
- Snapshot regenerado desde la web nueva. Las 73 medidas, las 18 categorías, sus títulos, dimensiones y celdas de aplicabilidad no cambian; el texto del RD sólo cambia en saltos de línea.
- El cuestionario CCN-STIC 808 pasa a la edición que sirve el sitio: una comprobación por medida o refuerzo con sus subpreguntas (638 preguntas, 204 esenciales). Cada pregunta se exige desde el nivel en que la tabla del RD pide lo que comprueba, y `code` es ahora esa comprobación (`op.acc.5.r1`) en vez de la etiqueta "1.1". La edición nueva no trae notas aclaratorias, así que `note` llega vacío.
- Compatibilidad con `mcp` 2.3: los argumentos rechazados vuelven a llegar al cliente con su mensaje en vez de un genérico `Error executing tool`. El mínimo pasa a `mcp>=2.3.0`.

## 0.1.2 - 2026-09-11

- Publicación oficial de metadatos en MCP Registry mediante GitHub OIDC, con validación previa, publisher fijado e idempotencia.
- Transporte MCP Streamable HTTP autenticado, limitado a loopback y protegido frente a cabeceras Host y Origin no autorizadas.
- Dependencias HTTP actualizadas a `httpcore2` y `httpx2` 2.12.0 para corregir vulnerabilidades conocidas.
- Separación de las capacidades MCP de registro, presentación y validación, con schemas públicos versionados y errores homogéneos.
- Data packs independientes y versionados para ISO 27001 y DORA, crosswalks parciales y retirada explícita de la fuente NIS2 anterior.
- Declaraciones de aplicabilidad persistentes con responsables, evidencias, excepciones, medidas compensatorias, vigilancia y fechas.
- Exportación de declaraciones en JSON, CSV, Markdown, XLSX, ODS y DOCX, incluyendo neutralización de fórmulas en hojas de cálculo.
- Perfiles completos de sistema y subsistemas heredables, con resolución y explicación de aplicabilidad.
- Validaciones más estrictas para perfiles contradictorios, rutas de packs, declaraciones, referencias de crosswalk, evidencias y cabeceras duplicadas.
- Arquitectura reforzada mediante límites explícitos entre dominio, aplicación, infraestructura y presentación.
- Releases condicionadas a CI verde y tags anotados con firma verificada por GitHub.
- SBOM CycloneDX, paquetes Python, hashes y data packs adjuntos automáticamente a cada release de GitHub.
- CI para Python 3.12, 3.13 y 3.14 en Linux, macOS y Windows, con cancelación de ejecuciones obsoletas y arranque robusto del navegador.
- Snapshot ENS offline por defecto, modos `--offline`, `--check-updates` y `--live`, y documentación de procedencia e independencia del proyecto.

## 0.1.1 - 2026-08-24

- Soporte probado para Python 3.12, 3.13 y 3.14.
- Resources MCP, schemas de salida, paginación y respuestas compactas.
- Diff estructurado del snapshot y SBOM CycloneDX en releases.
