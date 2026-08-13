"""
Tests for UNHCR HTTP client.
"""

import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
import aiohttp

from unhcr_mcp.client import UNHCRClient, get_client, close_client
from unhcr_mcp.exceptions import (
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
        """Create a test client."""
        return UNHCRClient(
            base_url="https://test-api.unhcr.org/api/v0",
            timeout=10,
            max_retries=2,
        )
    
    def test_client_initialization(self, client):
        """Test client initialization."""
        assert client.base_url == "https://test-api.unhcr.org/api/v0"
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
    async def test_context_manager(self, client):
        """Test async context manager."""
        async with client:
            assert client.session is not None
            assert not client.session.closed
        
        # After context, session should be closed
        assert client.session is None or client.session.closed
    
    @pytest.mark.asyncio
    async def test_close(self, client):
        """Test close method."""
        await client._ensure_session()
        assert client.session is not None
        
        await client.close()
        assert client.session is None or client.session.closed
    
    @pytest.mark.asyncio
    async def test_get_request_success(self, client):
        """Test successful GET request."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.headers = {"Content-Type": "application/json"}
        mock_response.json.return_value = {"data": "test"}
        
        with patch.object(client, '_ensure_session', new_callable=AsyncMock) as mock_session:
            mock_session.return_value = MagicMock()
            mock_session.return_value.request = AsyncMock(return_value=mock_response)
            
            result = await client.get("/test")
            assert result == {"data": "test"}
    
    @pytest.mark.asyncio
    async def test_get_request_not_found(self, client):
        """Test GET request with 404 response."""
        mock_response = MagicMock()
        mock_response.status = 404
        mock_response.text.return_value = "Not found"
        
        with patch.object(client, '_ensure_session', new_callable=AsyncMock):
            mock_session = MagicMock()
            mock_session.request = AsyncMock(return_value=mock_response)
            
            with patch.object(client, '_ensure_session', return_value=mock_session):
                with pytest.raises(UNHCRNotFoundError):
                    await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_validation_error(self, client):
        """Test GET request with 422 validation error."""
        mock_response = MagicMock()
        mock_response.status = 422
        mock_response.json.return_value = {"detail": [{"msg": "Invalid input"}]}
        
        with patch.object(client, '_ensure_session', new_callable=AsyncMock):
            mock_session = MagicMock()
            mock_session.request = AsyncMock(return_value=mock_response)
            
            with patch.object(client, '_ensure_session', return_value=mock_session):
                with pytest.raises(UNHCRValidationError):
                    await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_rate_limit(self, client):
        """Test GET request with 429 rate limit."""
        mock_response = MagicMock()
        mock_response.status = 429
        mock_response.text.return_value = "Rate limit exceeded"
        
        with patch.object(client, '_ensure_session', new_callable=AsyncMock):
            mock_session = MagicMock()
            mock_session.request = AsyncMock(return_value=mock_response)
            
            with patch.object(client, '_ensure_session', return_value=mock_session):
                with pytest.raises(UNHCRRateLimitError):
                    await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_get_request_server_error(self, client):
        """Test GET request with 500 server error."""
        mock_response = MagicMock()
        mock_response.status = 500
        mock_response.text.return_value = "Internal server error"
        
        with patch.object(client, '_ensure_session', new_callable=AsyncMock):
            mock_session = MagicMock()
            mock_session.request = AsyncMock(return_value=mock_response)
            
            with patch.object(client, '_ensure_session', return_value=mock_session):
                with pytest.raises(UNHCRAPIError):
                    await client.get("/test")
    
    @pytest.mark.asyncio
    async def test_catalog_method(self, client):
        """Test get_catalog convenience method."""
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
                "/catalog",
                params={
                    "type": "data_series",
                    "page": 1,
                    "page_size": 20,
                    "q": "test",
                    "dataset": "POP"
                }
            )
    
    @pytest.mark.asyncio
    async def test_metadata_method(self, client):
        """Test get_metadata convenience method."""
        mock_response = {
            "query": {"data_series_code": "TEST001"},
            "data": {"code": "TEST001", "label_short": "Test"}
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_metadata("TEST001")
            
            assert result == mock_response
            mock_get.assert_called_once_with("/metadata/TEST001")
    
    @pytest.mark.asyncio
    async def test_data_method(self, client):
        """Test get_data convenience method."""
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
                "/data/TEST001",
                params={
                    "page": 1,
                    "page_size": 50,
                    "footnotes": "false",
                    "sort": "obs_value:desc",
                    "c[REF_AREA_ADM0]": "SYR"
                }
            )
    
    @pytest.mark.asyncio
    async def test_constraints_method(self, client):
        """Test get_constraints convenience method."""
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
            mock_get.assert_called_once_with("/constraints/TEST001")
    
    @pytest.mark.asyncio
    async def test_health_method(self, client):
        """Test get_health convenience method."""
        mock_response = {
            "status": "healthy",
            "version": "1.0.0",
            "database_status": "connected"
        }
        
        with patch.object(client, 'get', new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_response
            
            result = await client.get_health(detail="indicators")
            
            assert result == mock_response
            mock_get.assert_called_once_with("/health", params={"detail": "indicators"})


class TestGlobalClient:
    """Test global client functions."""
    
    @pytest.mark.asyncio
    async def test_get_client(self):
        """Test get_client function."""
        # Reset global client
        import unhcr_mcp.client as client_module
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
        import unhcr_mcp.client as client_module
        client_module._client = None
        
        client = await get_client()
        await close_client()
        
        # Global client should be None after close
        assert client_module._client is None
