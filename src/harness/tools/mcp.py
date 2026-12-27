# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/mcp.py - Backwards-compatible facade for MCPTool/.

"""Backwards-compatible re-export of `harness.tools.MCPTool`."""

from .MCPTool.tool import (
    connect_mcp_servers,
    list_mcp_resources,
    mount_mcp_tools,
    read_mcp_resource,
)

__all__ = [
    "connect_mcp_servers",
    "list_mcp_resources",
    "mount_mcp_tools",
    "read_mcp_resource",
]
