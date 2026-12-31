# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/__init__.py - Modular HTTP/WebSocket route handlers for SSEServer.

"""Modular route handlers for `SSEServer`."""

from __future__ import annotations

from .browser import handle_browser_routes
from .connectors import handle_connector_routes
from .files import handle_file_routes
from .providers import handle_provider_routes
from .sessions import handle_session_routes
from .static import handle_static_routes, resolve_web_dist_dir
from .update import handle_update_routes

__all__ = [
    "handle_browser_routes",
    "handle_connector_routes",
    "handle_file_routes",
    "handle_provider_routes",
    "handle_session_routes",
    "handle_static_routes",
    "handle_update_routes",
    "resolve_web_dist_dir",
]
