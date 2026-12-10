"""
Tests for Azure Function App integration.
"""

import os
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock
import json

# Test if azure-functions is available
try:
    import azure.functions as func
    AZURE_AVAILABLE = True
except ImportError:
    AZURE_AVAILABLE = False


@pytest.mark.skipif(not AZURE_AVAILABLE, reason="azure-functions not installed")
class TestAzureIntegration:
    """Test Azure Function App integration."""
    
    def test_azure_imports(self):
        """Test that Azure imports work."""
        from unhcr_rdf_mcp.azure.host import app, mcp_handler, health_handler, info_handler
        assert app is not None
        assert callable(mcp_handler)
        assert callable(health_handler)
        assert callable(info_handler)
    
    def test_function_app_creation(self):
        """Test that the Function App is created correctly."""
        from unhcr_rdf_mcp.azure.host import app
        assert hasattr(app, 'route')
        assert hasattr(app, 'function_name')
    
    @pytest.mark.asyncio
    async def test_health_handler(self):
        """Test the health handler."""
        from unhcr_rdf_mcp.azure.host import health_handler
        
        # Create a mock request
        mock_req = MagicMock(spec=func.HttpRequest)
        mock_req.method = "GET"
        mock_req.headers = {}
        mock_req.params = {}
        mock_req.route_params = {}
        
        mock_context = MagicMock(spec=func.Context)
        
        # Mock the shared UNHCR client (health checks reuse the global session)
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_client = AsyncMock()
            mock_client.get_health.return_value = {"status": "healthy"}
            mock_get_client.return_value = mock_client
            
            # Mock settings
            with patch('unhcr_rdf_mcp.azure.host.settings') as mock_settings:
                mock_settings.MCP_SERVER_NAME = "test-server"
                mock_settings.MCP_SERVER_VERSION = "1.0.0"
                mock_settings.ENVIRONMENT = "test"
                # Use the actual base URL from .env file
                base_url = os.environ.get("UNHCR_API_BASE_URL", "https://api-data-dev.unhcr.org").strip()
                mock_settings.get_api_base_url.return_value = f"{base_url}/api/v0"
                
                result = await health_handler(mock_req, mock_context)
                
                assert result.status_code == 200
                assert result.mimetype == "application/json"
                
                # Parse the response body
                body = json.loads(result.get_body())
                assert body["status"] == "healthy"
                assert body["server"]["name"] == "test-server"
    
    @pytest.mark.asyncio
    async def test_info_handler(self):
        """Test the info handler."""
        from unhcr_rdf_mcp.azure.host import info_handler
        
        # Create a mock request
        mock_req = MagicMock(spec=func.HttpRequest)
        mock_req.method = "GET"
        mock_req.headers = {}
        mock_req.params = {}
        mock_req.route_params = {}
        
        mock_context = MagicMock(spec=func.Context)
        
        # Mock the server and tools
        with patch('unhcr_rdf_mcp.azure.host.get_mcp_app') as mock_get_app:
            mock_app = AsyncMock()
            mock_app.list_tools.return_value = []
            mock_get_app.return_value = mock_app
            
            # Mock settings
            with patch('unhcr_rdf_mcp.azure.host.settings') as mock_settings:
                mock_settings.MCP_SERVER_NAME = "test-server"
                mock_settings.MCP_SERVER_VERSION = "1.0.0"
                mock_settings.ENVIRONMENT = "test"
                # Use the actual base URL from .env file
                base_url = os.environ.get("UNHCR_API_BASE_URL", "https://api-data-dev.unhcr.org").strip()
                mock_settings.get_api_base_url.return_value = f"{base_url}/api/v0"
                mock_settings.UNHCR_API_VERSION = os.environ.get("UNHCR_API_VERSION", "v0")
                
                result = await info_handler(mock_req, mock_context)
                
                assert result.status_code == 200
                assert result.mimetype == "application/json"
                
                # Parse the response body
                body = json.loads(result.get_body())
                assert body["server"]["name"] == "test-server"
                assert body["api"]["version"] == "v0"
                assert "tools" in body

    @pytest.mark.asyncio
    async def test_mcp_handler_tools_list(self):
        """Test the main mcp_handler for initialize and listing tools via Streamable HTTP."""
        from unhcr_rdf_mcp.azure.host import mcp_handler

        # 1. Test OPTIONS preflight
        mock_options_req = func.HttpRequest(
            method="OPTIONS",
            url="http://localhost/api/mcp",
            headers={"origin": "https://copilotstudio.microsoft.com", "access-control-request-method": "POST"},
            body=b"",
        )
        mock_context = MagicMock(spec=func.Context)
        options_res = await mcp_handler(mock_options_req, mock_context)
        assert options_res.status_code == 200
        assert "access-control-allow-origin" in options_res.headers

        # 2. Test initialize
        init_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "CopilotStudio", "version": "1.0"}
            }
        }).encode("utf-8")

        mock_init_req = func.HttpRequest(
            method="POST",
            url="http://localhost/api/mcp",
            headers={"content-type": "application/json", "accept": "application/json, text/event-stream"},
            body=init_body,
        )
        init_res = await mcp_handler(mock_init_req, mock_context)
        assert init_res.status_code == 200
        # The host runs stateless_http=True (Azure worker model): FastMCP does
        # not issue session ids, and clients must not require one.
        session_id = init_res.headers.get("mcp-session-id")

        # 3. Test tools/list
        tools_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {}
        }).encode("utf-8")

        tools_headers = {
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        }
        if session_id:
            tools_headers["mcp-session-id"] = session_id

        mock_tools_req = func.HttpRequest(
            method="POST",
            url="http://localhost/api/mcp",
            headers=tools_headers,
            body=tools_body,
        )
        tools_res = await mcp_handler(mock_tools_req, mock_context)
        assert tools_res.status_code == 200
    
    def test_function_app_routes(self):
        """Test that all routes are registered."""
        from unhcr_rdf_mcp.azure.host import app
        
        func_names = [f.get_function_name() for f in app.get_functions()]
        assert "mcp" in func_names
        assert "health" in func_names
        assert "info" in func_names
        assert "catalog" in func_names
        assert "catalog_item" in func_names
        assert "metadata" in func_names
        assert "data" in func_names
        assert "constraints" in func_names
        assert "countries" in func_names
        assert "datasets" in func_names
        assert "topics" in func_names
        assert "regions" in func_names


@pytest.mark.skipif(not AZURE_AVAILABLE, reason="azure-functions not installed")
class TestAzureConfiguration:
    """Test Azure-specific configuration."""
    
    def test_azure_environment_detection(self):
        """Test Azure environment detection."""
        import os
        import sys
        # Add project root to path for function_app import
        project_root = Path(__file__).parent.parent
        sys.path.insert(0, str(project_root))
        from function_app import configure_azure
        
        # Set Azure environment variable
        os.environ["AZURE_FUNCTIONS_ENVIRONMENT"] = "Development"
        
        configure_azure()
        
        # Check that environment is set to production
        assert os.environ.get("ENVIRONMENT") == "production"
        # The effective setting must change too, not just os.environ
        from unhcr_rdf_mcp.config import settings
        assert settings.ENVIRONMENT == "production"
        
        # Clean up
        del os.environ["AZURE_FUNCTIONS_ENVIRONMENT"]
        if "ENVIRONMENT" in os.environ:
            del os.environ["ENVIRONMENT"]
    
    def test_azure_logging_configuration(self):
        """Test Azure logging configuration."""
        import os
        import sys
        # Add project root to path for function_app import
        project_root = Path(__file__).parent.parent
        sys.path.insert(0, str(project_root))
        from function_app import configure_azure
        
        # Set custom log settings
        os.environ["LOG_LEVEL"] = "DEBUG"
        os.environ["LOG_FORMAT"] = "text"
        
        configure_azure()
        
        # Check that settings are preserved
        assert os.environ.get("LOG_LEVEL") == "DEBUG"
        assert os.environ.get("LOG_FORMAT") == "text"
        
        # Clean up
        del os.environ["LOG_LEVEL"]
        del os.environ["LOG_FORMAT"]


@pytest.mark.skipif(not AZURE_AVAILABLE, reason="azure-functions not installed")
class TestAzureDependencies:
    """Test Azure-specific dependencies."""
    
    def test_azure_requirements_file(self):
        """Test that Azure requirements file exists and has correct content."""
        from pathlib import Path
        
        req_file = Path(__file__).parent.parent / "requirements-azure.txt"
        
        assert req_file.exists()
        
        with open(req_file, 'r') as f:
            content = f.read()
        
        # Check for key dependencies
        assert "azure-functions" in content
        assert "fastmcp" in content
        assert "aiohttp" in content
    
    def test_azure_dockerfile(self):
        """Test that Azure Dockerfile exists."""
        from pathlib import Path
        
        dockerfile = Path(__file__).parent.parent / "Dockerfile.azure"
        
        assert dockerfile.exists()
        
        with open(dockerfile, 'r') as f:
            content = f.read()
        
        # Check for Azure-specific configuration
        assert "azure-functions/python" in content
        assert "PYTHONPATH" in content
    
    def test_azure_host_json(self):
        """Test that host.json exists."""
        from pathlib import Path
        
        host_json = Path(__file__).parent.parent / "host.json"
        
        assert host_json.exists()
        
        with open(host_json, 'r') as f:
            content = f.read()
        
        # Check for JSON structure
        import json
        host_config = json.loads(content)
        
        assert "version" in host_config
        assert "logging" in host_config
        assert "extensionBundle" in host_config
    
    def test_http_functions_require_function_key(self):
        """Every HTTP function must stay behind function-key auth.

        Azure Functions does not read API-key settings from host.json (keys are
        managed through ARM / the portal), so the guarantee lives in the auth
        level the FunctionApp is constructed with. This asserts that level is
        FUNCTION and that no HTTP trigger overrides it to something weaker.

        Triggers are inspected through the registered builders rather than
        ``get_functions()``: that call builds the functions and is not
        idempotent on azure-functions >= 1.21 (a second call raises a duplicate
        name error), which makes it unusable from a test suite.
        """
        from unhcr_rdf_mcp.azure.host import app

        assert app.auth_level == func.AuthLevel.FUNCTION

        builders = getattr(app, "_function_builders", [])
        assert builders, "expected the app to register HTTP functions"

        http_triggers = [
            fb._function.get_trigger()
            for fb in builders
            if type(fb._function.get_trigger()).__name__ == "HttpTrigger"
        ]
        assert http_triggers, "expected the app to register HTTP triggers"

        for trigger in http_triggers:
            # None means "inherit the app default", which is FUNCTION above.
            assert trigger.auth_level in (None, func.AuthLevel.FUNCTION), (
                f"a route widens auth to {trigger.auth_level}"
            )


@pytest.mark.skipif(not AZURE_AVAILABLE, reason="azure-functions not installed")
class TestRESTBridgeRoutes:
    """Tests for the REST bridge routes consumed by the gateway."""
    
    def _make_req(self, **kwargs):
        req = MagicMock(spec=func.HttpRequest)
        req.method = kwargs.get("method", "GET")
        req.headers = kwargs.get("headers", {})
        req.params = kwargs.get("params", {})
        req.route_params = kwargs.get("route_params", {})
        req.get_body.return_value = b""
        return req
    
    @pytest.mark.asyncio
    async def test_unsupported_routes_return_501(self):
        """countries/datasets/topics/regions have no upstream endpoint -> 501."""
        from unhcr_rdf_mcp.azure.host import (
            countries_handler, datasets_handler, topics_handler, regions_handler
        )
        context = MagicMock(spec=func.Context)
        for handler in (countries_handler, datasets_handler, topics_handler, regions_handler):
            res = await handler(self._make_req(), context)
            assert res.status_code == 501
            assert json.loads(res.get_body()) == {"error": "not supported"}
    
    @pytest.mark.asyncio
    async def test_catalog_route_shapes_response(self):
        """Catalog route returns {data, total, page, page_size}."""
        from unhcr_rdf_mcp.azure.host import catalog_handler
        
        mock_client = AsyncMock()
        mock_client.get_catalog.return_value = {
            "data": [{"code": "A"}],
            "pagination": {"total_rows": 23},
        }
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req(params={"page": "2", "page_size": "50", "q": "nut"})
            res = await catalog_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 200
        body = json.loads(res.get_body())
        assert body == {"data": [{"code": "A"}], "total": 23, "page": 2, "page_size": 50}
        mock_client.get_catalog.assert_awaited_once()
        kwargs = mock_client.get_catalog.await_args.kwargs
        assert kwargs["q"] == "nut"
        assert kwargs["page"] == 2
        assert kwargs["page_size"] == 50
    
    @pytest.mark.asyncio
    async def test_catalog_route_bad_page_returns_400(self):
        """Invalid page parameters must produce a 400, not a silent clamp."""
        from unhcr_rdf_mcp.azure.host import catalog_handler
        
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock):
            req = self._make_req(params={"page": "0"})
            res = await catalog_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 400
        body = json.loads(res.get_body())
        assert "error" in body
    
    @pytest.mark.asyncio
    async def test_catalog_item_route_invalid_code_returns_400(self):
        """Path codes must be validated before being used in URLs."""
        from unhcr_rdf_mcp.azure.host import catalog_item_handler
        
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock):
            req = self._make_req(route_params={"code": "bad code"})
            res = await catalog_item_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 400
        assert "error" in json.loads(res.get_body())
    
    @pytest.mark.asyncio
    async def test_metadata_route_shapes_response(self):
        """Metadata route returns a dict with data and code."""
        from unhcr_rdf_mcp.azure.host import metadata_handler
        
        mock_client = AsyncMock()
        mock_client.get_metadata.return_value = {
            "data": {"code": "AcuteMalnutrition", "label_short": "GAM"}
        }
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req(route_params={"code": "AcuteMalnutrition"})
            res = await metadata_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 200
        body = json.loads(res.get_body())
        assert body["code"] == "AcuteMalnutrition"
        assert body["data"]["code"] == "AcuteMalnutrition"
    
    @pytest.mark.asyncio
    async def test_metadata_route_not_found_returns_404(self):
        """Upstream 404 must map to a 404 response."""
        from unhcr_rdf_mcp.azure.host import metadata_handler
        from unhcr_rdf_mcp.exceptions import UNHCRNotFoundError
        
        mock_client = AsyncMock()
        mock_client.get_metadata.side_effect = UNHCRNotFoundError("nope", status_code=404)
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req(route_params={"code": "Unknown"})
            res = await metadata_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 404
        assert "error" in json.loads(res.get_body())
    
    @pytest.mark.asyncio
    async def test_data_route_shapes_response(self):
        """Data route returns {data, total}."""
        from unhcr_rdf_mcp.azure.host import data_handler
        
        mock_client = AsyncMock()
        mock_client.get_data.return_value = {
            "data": [{"time_period": "2023"}],
            "pagination": {"total_rows": 150},
        }
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req(
                route_params={"code": "AcuteMalnutrition"},
                params={"page": "1", "page_size": "100", "footnotes": "true"},
            )
            res = await data_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 200
        body = json.loads(res.get_body())
        assert body == {"data": [{"time_period": "2023"}], "total": 150}
        kwargs = mock_client.get_data.await_args.kwargs
        assert kwargs["footnotes"] is True
        assert kwargs["page_size"] == 100
    
    @pytest.mark.asyncio
    async def test_constraints_route_shapes_response(self):
        """Constraints route returns a dict with data and code."""
        from unhcr_rdf_mcp.azure.host import constraints_handler
        
        mock_client = AsyncMock()
        mock_client.get_constraints.return_value = {"data": {"dimensions": []}}
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req(route_params={"code": "AcuteMalnutrition"})
            res = await constraints_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 200
        body = json.loads(res.get_body())
        assert body == {"data": {"dimensions": []}, "code": "AcuteMalnutrition"}
    
    @pytest.mark.asyncio
    async def test_upstream_failure_returns_502(self):
        """Upstream server errors must map to a 502 response."""
        from unhcr_rdf_mcp.azure.host import catalog_handler
        from unhcr_rdf_mcp.exceptions import UNHCRServerError
        
        mock_client = AsyncMock()
        mock_client.get_catalog.side_effect = UNHCRServerError("upstream down", status_code=500)
        with patch('unhcr_rdf_mcp.azure.host.get_client', new_callable=AsyncMock) as mock_get_client:
            mock_get_client.return_value = mock_client
            req = self._make_req()
            res = await catalog_handler(req, MagicMock(spec=func.Context))
        
        assert res.status_code == 502
        assert "error" in json.loads(res.get_body())
