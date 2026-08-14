"""
Azure Functions host for UNHCR MCP Server.

This module provides a production-ready Azure Function App that exposes
the UNHCR MCP server with Streamable HTTP transport for Copilot Studio integration.

The MCP endpoint is exposed at /mcp (which becomes /api/mcp in Azure Functions v4).
Copilot Studio requires Streamable HTTP transport, which is fully supported.
"""

import logging
import os
from typing import Any, Dict, Optional

import azure.functions as func

from ..server import get_server
from ..config import settings

logger = logging.getLogger(__name__)

# Global server instance
_server = None


def get_mcp_app():
    """Get or create the MCP server instance."""
    global _server
    if _server is None:
        _server = get_server()
    return _server.create_app()


# Create the Azure Function App
# Note: In Azure Functions v4 Python, HTTP functions are automatically prefixed with /api
# So our /mcp route becomes /api/mcp, which is the standard Azure Functions behavior
app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


@app.function_name(name="mcp")
@app.route(route="mcp/{*path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
async def mcp_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Main MCP HTTP handler for Streamable HTTP transport.
    
    This endpoint handles all MCP protocol requests and routes them to the
    FastMCP server. It supports the complete MCP protocol over Streamable HTTP,
    which is required by Copilot Studio.
    
    The endpoint path is /mcp, which Azure Functions v4 automatically exposes as /api/mcp.
    Copilot Studio should be configured to connect to: https://<function-app>.azurewebsites.net/api/mcp
    
    Args:
        req: Azure Functions HTTP request
        context: Azure Functions context
        
    Returns:
        HTTP response from the MCP server
    """
    try:
        # Get the FastMCP app
        mcp_app = get_mcp_app()
        
        # Get the Starlette HTTP app from FastMCP with streamable-http transport
        # FastMCP automatically uses /mcp as the path for streamable-http
        http_app = mcp_app.http_app(
            transport="streamable-http",
            path="/mcp",
            stateless_http=True,
            json_response=True
        )
        
        # Convert Azure Functions request to ASGI scope
        method = req.method
        path = req.route_params.get("path", "")
        query_string = req.params
        headers = dict(req.headers)
        body = req.get_body()
        
        # Convert body to string if present
        body_content = body.decode('utf-8') if body else ""
        
        # Convert headers to ASGI format (lowercase, byte strings)
        asgi_headers = []
        for key, value in headers.items():
            # Filter out Azure Functions specific headers
            if not key.startswith("x-azure-") and key.lower() != "host":
                asgi_headers.append((key.lower().encode('utf-8'), value.encode('utf-8')))
        
        # Create ASGI scope
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": f"/{path}" if path else "/mcp",
            "query_string": query_string.encode('utf-8') if query_string else b"",
            "raw_path": f"/{path}".encode('utf-8') if path else b"/mcp",
            "headers": asgi_headers,
            "server": ("0.0.0.0", 443),
            "client": (req.headers.get("x-forwarded-for", "127.0.0.1"), 0),
            "extensions": {},
        }
        
        # Create ASGI receive and send channels
        import asyncio
        from collections import deque
        
        receive = deque()
        send = deque()
        
        # Add request body to receive channel
        if body_content:
            receive.append({
                "type": "http.request",
                "body": body_content.encode('utf-8'),
                "more_body": False
            })
        else:
            receive.append({
                "type": "http.request",
                "body": b"",
                "more_body": False
            })
        
        # Execute the ASGI app
        async def run_asgi():
            try:
                await http_app(scope, receive, send)
                
                # Get response from send channel
                status = 500
                response_headers = {}
                response_body = b""
                
                while send:
                    message = send.popleft()
                    if message["type"] == "http.response.start":
                        status = message["status"]
                        for key, value in message.get("headers", []):
                            response_headers[key.decode('utf-8')] = value.decode('utf-8')
                        
                        # Continue to get body
                        continue
                    
                    if message["type"] == "http.response.body":
                        response_body += message.get("body", b"")
                        if not message.get("more_body", False):
                            break
                
                # Handle empty response
                if not response_headers.get("content-type"):
                    response_headers["content-type"] = "application/json"
                
                return func.HttpResponse(
                    body=response_body.decode('utf-8') if response_body else "",
                    status_code=status,
                    headers=response_headers,
                    mimetype=response_headers.get("content-type", "application/json")
                )
                
            except Exception as e:
                logger.error(f"ASGI execution error: {e}", exc_info=True)
                return func.HttpResponse(
                    body={"error": "Internal Server Error", "message": str(e)},
                    status_code=500,
                    mimetype="application/json"
                )
        
        return await run_asgi()
        
    except Exception as e:
        logger.error(f"Error in MCP handler: {e}", exc_info=True)
        return func.HttpResponse(
            body={"error": "Internal Server Error", "message": str(e)},
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="health")
@app.route(route="health", methods=["GET"])
async def health_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Health check endpoint.
    
    Returns the health status of the MCP server and UNHCR API.
    Accessible at /api/health
    """
    try:
        from ..client import UNHCRClient
        
        async with UNHCRClient() as client:
            health = await client.get_health()
        
        return func.HttpResponse(
            body={
                "status": "healthy",
                "server": {
                    "name": settings.MCP_SERVER_NAME,
                    "version": settings.MCP_SERVER_VERSION,
                    "environment": settings.ENVIRONMENT
                },
                "api": {
                    "base_url": settings.get_api_base_url(),
                    "status": health.get("status", "unknown")
                },
                "endpoints": {
                    "mcp": "/api/mcp",
                    "health": "/api/health",
                    "info": "/api/info"
                }
            },
            status_code=200,
            mimetype="application/json"
        )
    except Exception as e:
        logger.error(f"Health check failed: {e}", exc_info=True)
        return func.HttpResponse(
            body={"status": "unhealthy", "error": str(e)},
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="info")
@app.route(route="info", methods=["GET"])
async def info_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Server information endpoint.
    
    Returns information about the MCP server and available tools.
    Accessible at /api/info
    """
    try:
        mcp_app = get_mcp_app()
        tools = await mcp_app.list_tools()
        
        return func.HttpResponse(
            body={
                "server": {
                    "name": settings.MCP_SERVER_NAME,
                    "version": settings.MCP_SERVER_VERSION,
                    "environment": settings.ENVIRONMENT
                },
                "api": {
                    "base_url": settings.get_api_base_url(),
                    "version": settings.UNHCR_API_VERSION
                },
                "transport": {
                    "type": "streamable-http",
                    "path": "/mcp",
                    "full_url": f"https://{os.environ.get('WEBSITE_HOSTNAME', 'localhost')}/api/mcp"
                },
                "tools": [tool.name for tool in tools],
                "tool_count": len(tools)
            },
            status_code=200,
            mimetype="application/json"
        )
    except Exception as e:
        logger.error(f"Info endpoint failed: {e}", exc_info=True)
        return func.HttpResponse(
            body={"error": str(e)},
            status_code=500,
            mimetype="application/json"
        )
