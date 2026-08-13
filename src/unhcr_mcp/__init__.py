"""
UNHCR Refugee Data Portal MCP Server

A production-ready Model Context Protocol (MCP) server for accessing
UNHCR Refugee Data Portal API data through LLM applications.

This package provides a FastMCP-based server that exposes UNHCR refugee
indicator data, metadata, and catalog search capabilities to AI agents
and applications.
"""

__version__ = "1.0.0"
__author__ = "Edouard"
__description__ = "UNHCR Refugee Data Portal MCP Server"

from .server import app
from .config import settings
from .models import (
    CatalogItem,
    IndicatorMetadata,
    DataRow,
    HealthStatus,
)

__all__ = [
    "app",
    "settings",
    "CatalogItem",
    "IndicatorMetadata",
    "DataRow",
    "HealthStatus",
]
