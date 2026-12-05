"""A personal client for the official TradingView MCP server.

We *consume* an MCP; the protocol work is the MCP SDK's. This package adds a
keyring-backed OAuth login and a small CLI over the server's read-only tools.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
