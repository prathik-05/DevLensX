"""DevLensX Model Context Protocol (MCP) IDE Integration (Phase P4-D)"""

from devlensx.mcp.server import MCPServer
from devlensx.mcp.tools import MCP_TOOL_DEFINITIONS, TOOL_HANDLERS
from devlensx.mcp.gitnexus_client import GitNexusClient

__all__ = [
    "MCPServer",
    "MCP_TOOL_DEFINITIONS",
    "TOOL_HANDLERS",
    "GitNexusClient",
]
