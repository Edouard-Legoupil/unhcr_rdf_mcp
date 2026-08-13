"""
Pytest configuration and fixtures for UNHCR MCP Server tests.
"""

import os
import sys
from pathlib import Path

import pytest

# Add src directory to Python path for imports
src_path = Path(__file__).parent.parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

# Ensure .env file is available for tests
# The Settings class will automatically load from .env file in the project root


@pytest.fixture
def test_env_file():
    """Fixture to provide the test .env file path."""
    return str(Path(__file__).parent.parent / ".env")


@pytest.fixture
def settings():
    """Fixture to provide Settings instance loaded from .env file."""
    from unhcr_rdf_mcp.config import Settings
    return Settings(_env_file=str(Path(__file__).parent.parent / ".env"))
