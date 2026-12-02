"""Compose the MCP server from its capability registrars."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult

from ensmcp.domain.crosswalk import DataPack
from ensmcp.domain.dda import DDAStore
from ensmcp.domain.models import Guia808
from ensmcp.domain.repository import MeasureRepository
from ensmcp.mcp_server.audit import register_audit_tools
from ensmcp.mcp_server.contracts import Clock, ExportHandler, RefreshHandler, StatusHandler
from ensmcp.mcp_server.crosswalks import register_crosswalk_tools
from ensmcp.mcp_server.declarations import register_dda_tools
from ensmcp.mcp_server.measures import register_measure_tools
from ensmcp.mcp_server.profiles import register_profile_tools
from ensmcp.mcp_server.resources import register_resources
from ensmcp.mcp_server.runtime import register_runtime_tools

SCHEMA_VERSION = "1.0.0"


class ENSServer(MCPServer):
    """An ``MCPServer`` that reports a rejected argument as the model's mistake.

    The tools and the domain signal a bad argument with ``ValueError`` and a
    message naming the argument and what would have worked. Since mcp 2.3 the
    SDK treats any exception other than ``ToolError`` as a crash and withholds
    its text, so the model would only read ``Error executing tool <name>``.
    Translating here keeps the domain free of the SDK's exception types.
    """

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except UnexpectedToolError as exc:
            if isinstance(exc.__cause__, ValueError):
                raise ToolError(f"Error executing tool {name}: {exc.__cause__}") from exc.__cause__
            raise


def build_server(
    repository: MeasureRepository,
    *,
    refresh: RefreshHandler | None = None,
    status: StatusHandler | None = None,
    guia: Guia808 | None = None,
    dda_store: DDAStore | None = None,
    export_handler: ExportHandler | None = None,
    data_packs: Sequence[DataPack] = (),
    clock: Clock = lambda: datetime.now(UTC),
) -> MCPServer:
    """Build the MCP server with the configured domain and adapter capabilities."""
    server: MCPServer = ENSServer(
        name="ensmcp",
        instructions="Consulta las medidas de seguridad del ENS Navegable (CCN-CERT).",
    )
    register_resources(server, repository, status, guia)
    register_measure_tools(server, repository)
    register_profile_tools(server, repository)
    register_audit_tools(server, repository, guia)
    register_crosswalk_tools(server, repository, data_packs)
    register_dda_tools(server, repository, dda_store, export_handler, clock)
    register_runtime_tools(server, refresh, status, guia)
    return server
