"""
Tests for Azure Function App integration.
"""

import os
import sys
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
        
        # Mock the UNHCR client
        with patch('unhcr_rdf_mcp.azure.host.UNHCRClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get_health.return_value = {"status": "healthy"}
            mock_client_class.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client_class.return_value.__aexit__ = AsyncMock(return_value=None)
            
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
        assert "mcp-session-id" in init_res.headers
        session_id = init_res.headers["mcp-session-id"]

        # 3. Test tools/list
        tools_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {}
        }).encode("utf-8")

        mock_tools_req = func.HttpRequest(
            method="POST",
            url="http://localhost/api/mcp",
            headers={
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
                "mcp-session-id": session_id,
            },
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
        import os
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
        import os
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
        import os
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
