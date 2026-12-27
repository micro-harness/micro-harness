# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/MCPTool/__init__.py - MCPTool package.

from .resources import make_mcp_resource_tools
from .tool import (
    connect_mcp_servers,
    list_mcp_resources,
    mount_mcp_tools,
    read_mcp_resource,
)

__all__ = [
    "connect_mcp_servers",
    "list_mcp_resources",
    "make_mcp_resource_tools",
    "mount_mcp_tools",
    "read_mcp_resource",
]
