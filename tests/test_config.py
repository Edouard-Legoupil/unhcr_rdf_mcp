"""
Tests for configuration management.
"""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from unhcr_rdf_mcp.config import Settings, get_settings, settings as global_settings


class TestSettings:
    """Test configuration settings."""
    
    def test_default_settings(self):
        """Test default settings values."""
        settings = Settings()
        
        # API Configuration - should use value from .env file
        expected_base_url = os.environ.get("UNHCR_API_BASE_URL", "https://api-data-dev.unhcr.org").strip()
        assert settings.UNHCR_API_BASE_URL == expected_base_url
        assert settings.UNHCR_API_VERSION == "v0"
        assert settings.API_TIMEOUT == 30
        assert settings.API_MAX_RETRIES == 3
        
        # MCP Server Configuration
        assert settings.MCP_SERVER_NAME == "unhcr-refugee-data"
        assert settings.MCP_SERVER_VERSION == "1.0.0"
        assert settings.MCP_SERVER_HOST == "0.0.0.0"
        assert settings.MCP_SERVER_PORT == 8000
        assert settings.MCP_SERVER_DEBUG is False
        
        # Rate Limiting
        assert settings.RATE_LIMIT_REQUESTS == 100
        assert settings.RATE_LIMIT_PERIOD == 60
        
        # Caching
        assert settings.CACHE_ENABLED is True
        assert settings.CACHE_TTL == 300
        assert settings.CACHE_MAX_SIZE == 1000
        
        # Logging
        assert settings.LOG_LEVEL == "INFO"
        assert settings.LOG_FORMAT == "json"
        
        # Pagination
        assert settings.DEFAULT_PAGE == 1
        assert settings.DEFAULT_PAGE_SIZE == 20
        assert settings.MAX_PAGE_SIZE == 100
        
        # Environment
        assert settings.ENVIRONMENT == "development"
    
    def test_get_api_base_url(self):
        """Test API base URL construction."""
        settings = Settings()
        base_url = settings.get_api_base_url()
        expected_base_url = os.environ.get("UNHCR_API_BASE_URL", "https://api-data-dev.unhcr.org").strip()
        expected_full_url = f"{expected_base_url}/api/{settings.UNHCR_API_VERSION}/"
        assert base_url == expected_full_url
    
    def test_environment_properties(self):
        """Test environment property methods."""
        # Test development environment
        settings = Settings(ENVIRONMENT="development")
        assert settings.is_development is True
        assert settings.is_production is False
        
        # Test production environment
        settings = Settings(ENVIRONMENT="production")
        assert settings.is_development is False
        assert settings.is_production is True
    
    def test_custom_settings(self):
        """Test custom settings override."""
        settings = Settings(
            UNHCR_API_BASE_URL="https://custom-api.unhcr.org",
            MCP_SERVER_PORT=9000,
            ENVIRONMENT="production",
        )
        
        assert settings.UNHCR_API_BASE_URL == "https://custom-api.unhcr.org"
        assert settings.MCP_SERVER_PORT == 9000
        assert settings.ENVIRONMENT == "production"
    
    def test_settings_from_env_file(self):
        """Test settings loaded from .env file."""
        env_content = """
UNHCR_API_BASE_URL=https://test-api.unhcr.org
MCP_SERVER_PORT=8080
ENVIRONMENT=test
        """
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.env', delete=False) as f:
            f.write(env_content)
            env_path = f.name
        
        try:
            # Create settings with custom env file while clearing system os.environ
            with patch.dict(os.environ, {}, clear=True):
                settings = Settings(_env_file=env_path)
                assert settings.UNHCR_API_BASE_URL == "https://test-api.unhcr.org"
                assert settings.MCP_SERVER_PORT == 8080
                assert settings.ENVIRONMENT == "test"
        finally:
            os.unlink(env_path)


class TestGetSettings:
    """Test get_settings function."""
    
    def test_singleton_behavior(self):
        """Test that get_settings returns the same instance."""
        settings1 = get_settings()
        settings2 = get_settings()
        
        # Should be the same instance (cached)
        assert settings1 is settings2
    
    def test_settings_values(self):
        """Test that cached settings have correct values."""
        settings = get_settings()
        assert settings.MCP_SERVER_NAME == "unhcr-refugee-data"
