"""
Tests for UNHCR HTTP client.
"""

import os
import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
import aiohttp

from unhcr_rdf_mcp.client import UNHCRClient, get_client, close_client
from unhcr_rdf_mcp.config import settings
from unhcr_rdf_mcp.exceptions import (
    UNHCRAPIError,
    UNHCRTimeoutError,
    UNHCRRateLimitError,
    UNHCRNotFoundError,
    UNHCRValidationError,
)


class TestUNHCRClient:
    """Test UNHCRClient class."""
    
    @pytest.fixture
    def client(self):
        """Create a test client using base URL from settings (loaded from .env file)."""
        # Don't specify base_url, let it use settings which loads from .env
        return UNHCRClient(
            timeout=10,
            max_retries=2,
        )
    
    def test_client_initialization(self, client):
        """Test client initialization."""
        # The base_url should be from settings which loads from .env
        expected_full_url = settings.get_api_base_url()
        assert client.base_url == expected_full_url
        assert client.timeout.total == 10
        assert client.max_retries == 2
        assert client.session is None
    
    def test_get_default_headers(self, client):
        """Test default headers generation."""
        headers = client._get_default_headers()
        
        assert "Accept" in headers
        assert headers["Accept"] == "application/json"
        assert "User-Agent" in headers
        assert "unhcr-mcp-server/1.0.0" in headers["User-Agent"]
        assert "Content-Type" in headers
    
    def test_get_default_headers_with_api_key(self):
        """Test headers with API key."""
        client = UNHCRClient(api_key="test-key")
        headers = client._get_default_headers()
        
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test-key"
    
    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test async context manager."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        async with client:
            assert client.session is not None
            assert not client.session.closed
        
        # After context, session should be closed
        assert client.session is None or client.session.closed
    
    @pytest.mark.asyncio
    async def test_close(self):
        """Test close method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        await client._ensure_session()
        assert client.session is not None
        
        await client.close()
        assert client.session is None or client.session.closed
    
    @pytest.mark.asyncio
    async def test_get_request_success(self):
        """Test successful GET request."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        # Mock the _make_request method directly to avoid session mocking issues
        with patch.object(client, '_make_request', new_callable=AsyncMock) as mock_make_request:
            mock_make_request.return_value = {"data": "test"}
            
            result = await client.get("/test")
            assert result == {"data": "test"}
            mock_make_request.assert_called_once_with("GET", "/test", params=None, headers=None)
    
    @pytest.mark.asyncio
    async def test_get_request_not_found(self):
        """Test GET request with 404 response."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        # Mock the _make_request method to raise the expected exception
        with patch.object(client, '_make_request', new_callable=AsyncMock) as mock_make_request:
            mock_make_request.side_effect = UNHCRNotFoundError("Resource not found")
            
            with pytest.raises(UNHCRNotFoundError):
                await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_validation_error(self):
        """Test GET request with 422 validation error."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        # Mock the _make_request method to raise the expected exception
        with patch.object(client, '_make_request', new_callable=AsyncMock) as mock_make_request:
            mock_make_request.side_effect = UNHCRValidationError("Validation error")
            
            with pytest.raises(UNHCRValidationError):
                await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_rate_limit(self):
        """Test GET request with 429 rate limit."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        # Mock the _make_request method to raise the expected exception
        with patch.object(client, '_make_request', new_callable=AsyncMock) as mock_make_request:
            mock_make_request.side_effect = UNHCRRateLimitError("Rate limit exceeded")
            
            with pytest.raises(UNHCRRateLimitError):
                await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_server_error(self):
        """Test GET request with 500 server error."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        # Mock the _make_request method to raise the expected exception
        with patch.object(client, '_make_request', new_callable=AsyncMock) as mock_make_request:
            mock_make_request.side_effect = UNHCRAPIError("Internal server error")
            
            with pytest.raises(UNHCRAPIError):
                await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_catalog_method(self):
        """Test get_catalog convenience method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        mock_response = {
            "query": {"type": "data_series", "page": 1, "page_size": 20},
            "data": [{"code": "TEST001", "label_short": "Test"}],
            "total": 1
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_catalog(
                q="test",
                page=1,
                page_size=20,
                dataset="POP"
            )
            
            assert result == mock_response
            mock_get.assert_called_once_with(
                "catalog",
                params={
                    "type": "data_series",
                    "page": 1,
                    "page_size": 20,
                    "q": "test",
                    "dataset": "POP"
                }
            )
    
    @pytest.mark.asyncio
    async def test_metadata_method(self):
        """Test get_metadata convenience method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        mock_response = {
            "query": {"data_series_code": "TEST001"},
            "data": {"code": "TEST001", "label_short": "Test"}
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_metadata("TEST001")
            
            assert result == mock_response
            mock_get.assert_called_once_with("metadata/TEST001")
    
    @pytest.mark.asyncio
    async def test_data_method(self):
        """Test get_data convenience method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        mock_response = {
            "query": {"data_series_code": "TEST001"},
            "data": [{"obs_value": 100, "time_period": "2023"}],
            "total": 1
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_data(
                data_series_code="TEST001",
                page=1,
                page_size=50,
                sort="obs_value:desc",
                c={"REF_AREA_ADM0": "SYR"}
            )
            
            assert result == mock_response
            mock_get.assert_called_once_with(
                "data/TEST001",
                params={
                    "page": 1,
                    "page_size": 50,
                    "footnotes": "false",
                    "dimensions": "default",
                    "sort": "obs_value:desc",
                    "c[REF_AREA_ADM0]": "SYR"
                }
            )
    
    @pytest.mark.asyncio
    async def test_constraints_method(self):
        """Test get_constraints convenience method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        mock_response = {
            "query": {"data_series_code": "TEST001"},
            "data": {
                "dimensions": [
                    {
                        "dimension": "REF_AREA_ADM0",
                        "values": [{"code": "SYR", "label": "Syria"}]
                    }
                ]
            }
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_constraints("TEST001")
            
            assert result == mock_response
            mock_get.assert_called_once_with("constraints/TEST001")
    
    @pytest.mark.asyncio
    async def test_health_method(self):
        """Test get_health convenience method."""
        client = UNHCRClient(
            timeout=10,
            max_retries=2,
        )
        mock_response = {
            "status": "healthy",
            "version": "1.0.0",
            "database_status": "connected"
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_health(detail="indicators")
            
            assert result == mock_response
            mock_get.assert_called_once_with("health", params={"detail": "indicators"})


class TestGlobalClient:
    """Test global client functions."""
    
    @pytest.mark.asyncio
    async def test_get_client(self):
        """Test get_client function."""
        # Reset global client
        import unhcr_rdf_mcp.client as client_module
        client_module._client = None
        
        client = await get_client()
        assert isinstance(client, UNHCRClient)
        
        # Should return the same instance
        client2 = await get_client()
        assert client is client2
    
    @pytest.mark.asyncio
    async def test_close_client(self):
        """Test close_client function."""
        # Reset global client
        import unhcr_rdf_mcp.client as client_module
        client_module._client = None
        
        client = await get_client()
        await close_client()
        
        # Global client should be None after close
        assert client_module._client is None
