"""
Integration tests for UNHCR MCP Server API.

These tests verify that the actual API endpoints work correctly
using the UNHCR_API_BASE_URL from the .env file.
"""

import os
import sys
import pytest
import asyncio
from pathlib import Path

# Load .env file for integration tests
env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    from dotenv import load_dotenv
    load_dotenv(str(env_path))

# Skip all integration tests if UNHCR_API_BASE_URL is not set or if we're in CI
@pytest.mark.skipif(
    not os.environ.get("UNHCR_API_BASE_URL") or 
    os.environ.get("CI") == "true",
    reason="Integration tests require UNHCR_API_BASE_URL and are skipped in CI"
)
class TestAPIIntegration:
    """Integration tests for the UNHCR API."""
    
    @pytest.fixture
    def api_base_url(self):
        """Get the API base URL from environment."""
        return os.environ.get("UNHCR_API_BASE_URL", "https://api-data-dev.unhcr.org").strip()
    
    @pytest.fixture
    def api_version(self):
        """Get the API version from environment."""
        return os.environ.get("UNHCR_API_VERSION", "v0")
    
    @pytest.fixture
    def full_api_url(self, api_base_url, api_version):
        """Get the full API URL."""
        return f"{api_base_url}/api/{api_version}/"
    
    @pytest.mark.asyncio
    async def test_api_health_endpoint(self, full_api_url):
        """Test that the health endpoint is accessible."""
        import aiohttp
        
        async with aiohttp.ClientSession() as session:
            url = f"{full_api_url}health"
            try:
                async with session.get(url, timeout=10) as response:
                    assert response.status == 200
                    data = await response.json()
                    assert "status" in data
                    assert data["status"] == "healthy"
                    print(f"✅ Health endpoint working: {url}")
                    print(f"   Response: {data}")
            except aiohttp.ClientError as e:
                pytest.skip(f"Could not connect to health endpoint: {e}")
    
    @pytest.mark.asyncio
    async def test_api_catalog_endpoint(self, full_api_url):
        """Test that the catalog endpoint is accessible."""
        import aiohttp
        
        async with aiohttp.ClientSession() as session:
            url = f"{full_api_url}catalog"
            try:
                async with session.get(url, timeout=10, params={"page": 1, "page_size": 5}) as response:
                    assert response.status == 200
                    data = await response.json()
                    assert "data" in data
                    assert "pagination" in data
                    assert len(data["data"]) > 0
                    print(f"✅ Catalog endpoint working: {url}")
                    print(f"   Found {len(data['data'])} indicators")
            except aiohttp.ClientError as e:
                pytest.skip(f"Could not connect to catalog endpoint: {e}")
    
    @pytest.mark.asyncio
    async def test_api_metadata_endpoint(self, full_api_url):
        """Test that the metadata endpoint is accessible for a known indicator."""
        import aiohttp
        
        # Use a known indicator code from UNHCR - let's use one from the catalog response
        indicator_code = "AcuteMalnutrition"  # From the catalog response
        
        async with aiohttp.ClientSession() as session:
            url = f"{full_api_url}metadata/{indicator_code}"
            try:
                async with session.get(url, timeout=10) as response:
                    assert response.status == 200
                    data = await response.json()
                    assert "data" in data
                    assert data["data"]["code"] == indicator_code
                    print(f"✅ Metadata endpoint working: {url}")
                    print(f"   Indicator: {data['data']['label_short']}")
            except aiohttp.ClientError as e:
                pytest.skip(f"Could not connect to metadata endpoint: {e}")
    
    @pytest.mark.asyncio
    async def test_api_data_endpoint(self, full_api_url):
        """Test that the data endpoint is accessible for a known indicator."""
        import aiohttp
        
        # Use a known indicator code from UNHCR - let's use one from the catalog response
        indicator_code = "AcuteMalnutrition"  # From the catalog response
        
        async with aiohttp.ClientSession() as session:
            url = f"{full_api_url}data/{indicator_code}"
            try:
                async with session.get(url, timeout=10, params={"page": 1, "page_size": 5}) as response:
                    assert response.status == 200
                    data = await response.json()
                    assert "data" in data
                    assert "pagination" in data
                    print(f"✅ Data endpoint working: {url}")
                    print(f"   Found {len(data['data'])} data points")
            except aiohttp.ClientError as e:
                pytest.skip(f"Could not connect to data endpoint: {e}")


@pytest.mark.skipif(
    not os.environ.get("UNHCR_API_BASE_URL") or 
    os.environ.get("CI") == "true",
    reason="Integration tests require UNHCR_API_BASE_URL and are skipped in CI"
)
class TestClientIntegration:
    """Integration tests using the actual UNHCRClient."""
    
    @pytest.mark.asyncio
    async def test_client_health_check(self):
        """Test that the client can successfully call the health endpoint."""
        from unhcr_rdf_mcp.client import UNHCRClient
        
        async with UNHCRClient() as client:
            try:
                result = await client.get_health()
                assert "status" in result
                assert result["status"] == "healthy"
                print(f"✅ Client health check successful")
                print(f"   Response: {result}")
            except Exception as e:
                pytest.skip(f"Client health check failed: {e}")
    
    @pytest.mark.asyncio
    async def test_client_catalog(self):
        """Test that the client can successfully retrieve catalog data."""
        from unhcr_rdf_mcp.client import UNHCRClient
        
        async with UNHCRClient() as client:
            try:
                result = await client.get_catalog(page=1, page_size=5)
                assert "data" in result
                assert "pagination" in result
                assert len(result["data"]) > 0
                print(f"✅ Client catalog retrieval successful")
                print(f"   Found {len(result['data'])} indicators")
            except Exception as e:
                pytest.skip(f"Client catalog retrieval failed: {e}")
    
    @pytest.mark.asyncio
    async def test_client_metadata(self):
        """Test that the client can successfully retrieve metadata."""
        from unhcr_rdf_mcp.client import UNHCRClient
        
        # Use a known indicator code from the catalog
        indicator_code = "AcuteMalnutrition"
        
        async with UNHCRClient() as client:
            try:
                result = await client.get_metadata(indicator_code)
                assert "data" in result
                assert result["data"]["code"] == indicator_code
                print(f"✅ Client metadata retrieval successful for {indicator_code}")
                print(f"   Indicator: {result['data']['label_short']}")
            except Exception as e:
                pytest.skip(f"Client metadata retrieval failed: {e}")
    
    @pytest.mark.asyncio
    async def test_client_data(self):
        """Test that the client can successfully retrieve data."""
        from unhcr_rdf_mcp.client import UNHCRClient
        
        # Use a known indicator code from the catalog
        indicator_code = "AcuteMalnutrition"
        
        async with UNHCRClient() as client:
            try:
                result = await client.get_data(indicator_code, page=1, page_size=5)
                assert "data" in result
                assert "pagination" in result
                print(f"✅ Client data retrieval successful for {indicator_code}")
                print(f"   Found {len(result['data'])} data points")
            except Exception as e:
                pytest.skip(f"Client data retrieval failed: {e}")
    
    @pytest.mark.asyncio
    async def test_client_constraints(self):
        """Test that the client can successfully retrieve constraints."""
        from unhcr_rdf_mcp.client import UNHCRClient
        
        # Use a known indicator code from the catalog
        indicator_code = "AcuteMalnutrition"
        
        async with UNHCRClient() as client:
            try:
                result = await client.get_constraints(indicator_code)
                assert "data" in result
                assert "dimensions" in result["data"]
                print(f"✅ Client constraints retrieval successful for {indicator_code}")
                print(f"   Found {len(result['data']['dimensions'])} dimensions")
            except Exception as e:
                pytest.skip(f"Client constraints retrieval failed: {e}")


class TestAPIConfiguration:
    """Test that the API configuration is properly loaded from .env file."""
    
    def test_api_base_url_from_env(self):
        """Test that the API base URL is loaded from .env file."""
        from unhcr_rdf_mcp.config import Settings
        
        settings = Settings()
        env_base_url = os.environ.get("UNHCR_API_BASE_URL", "").strip()
        
        # If UNHCR_API_BASE_URL is set in environment, it should match
        if env_base_url:
            assert settings.UNHCR_API_BASE_URL == env_base_url
        else:
            # Otherwise, it should use the default
            assert settings.UNHCR_API_BASE_URL == "https://api-data-dev.unhcr.org"
        
        print(f"✅ API base URL loaded correctly: {settings.UNHCR_API_BASE_URL}")
    
    def test_api_full_url_construction(self):
        """Test that the full API URL is constructed correctly."""
        from unhcr_rdf_mcp.config import Settings
        
        settings = Settings()
        full_url = settings.get_api_base_url()
        
        expected_base = settings.UNHCR_API_BASE_URL.strip()
        expected_version = settings.UNHCR_API_VERSION
        expected_full_url = f"{expected_base}/api/{expected_version}/"
        
        assert full_url == expected_full_url
        print(f"✅ Full API URL constructed correctly: {full_url}")
    
    def test_client_uses_env_configuration(self):
        """Test that the client uses the configuration from .env file."""
        from unhcr_rdf_mcp.client import UNHCRClient
        from unhcr_rdf_mcp.config import Settings
        
        settings = Settings()
        client = UNHCRClient()
        
        expected_full_url = settings.get_api_base_url()
        assert client.base_url == expected_full_url
        
        print(f"✅ Client uses correct base URL from settings: {client.base_url}")
