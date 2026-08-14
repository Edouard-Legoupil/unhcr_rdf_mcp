"""
Azure Functions host for UNHCR MCP Server.

This module provides a production-ready Azure Function App that exposes
the UNHCR MCP server with Streamable HTTP transport for Copilot Studio integration.

The MCP endpoint is exposed at /mcp (which becomes /api/mcp in Azure Functions v4).
Copilot Studio requires Streamable HTTP transport, which is fully supported.
"""

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional

import azure.functions as func

from starlette.middleware.cors import CORSMiddleware

from ..config import settings
from ..client import UNHCRClient
from ..server import get_server

logger = logging.getLogger(__name__)

# Global server and ASGI middleware instances
_server = None
_http_app = None
_asgi_middleware = None
_startup_lock = asyncio.Lock()
_startup_done = False


def get_mcp_app():
    """Get or create the FastMCP server instance."""
    global _server
    if _server is None:
        _server = get_server()
    return _server.create_app()


def get_asgi_middleware():
    """Get or create the AsgiMiddleware instance for FastMCP."""
    global _http_app, _asgi_middleware
    if _asgi_middleware is None:
        mcp_app = get_mcp_app()
        # FastMCP Starlette app route path must match the Azure Functions route prefix (/api/mcp)
        base_app = mcp_app.http_app(
            transport="streamable-http",
            path="/api/mcp",
        )
        # Add CORSMiddleware so Copilot Studio browser preflights succeed and Mcp-Session-Id is exposed
        _http_app = CORSMiddleware(
            base_app,
            allow_origins=["*"],
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["Mcp-Session-Id", "mcp-session-id", "Content-Type"],
            allow_credentials=True,
        )
        _asgi_middleware = func.AsgiMiddleware(_http_app)
    return _asgi_middleware


async def ensure_asgi_startup():
    """Ensure FastMCP ASGI lifespan startup has executed on the current event loop."""
    global _startup_done
    if not _startup_done:
        async with _startup_lock:
            if not _startup_done:
                middleware = get_asgi_middleware()
                logger.info("Initializing FastMCP ASGI lifespan startup...")
                await middleware.notify_startup()
                _startup_done = True


# Create the Azure Function App
# Note: In Azure Functions v4 Python, HTTP functions are automatically prefixed with /api
# So our /mcp route becomes /api/mcp, which is the standard Azure Functions behavior
app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


@app.function_name(name="mcp")
@app.route(route="mcp/{*path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"])
async def mcp_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Main MCP HTTP handler for Streamable HTTP transport.
    
    This endpoint handles all MCP protocol requests and routes them to the
    FastMCP server via Azure Functions AsgiMiddleware.
    
    The endpoint path is /mcp, which Azure Functions v4 automatically exposes as /api/mcp.
    Copilot Studio should be configured to connect to: https://<function-app>.azurewebsites.net/api/mcp
    
    Args:
        req: Azure Functions HTTP request
        context: Azure Functions context
        
    Returns:
        HTTP response from the MCP server
    """
    try:
        # 1. Explicit OPTIONS handling for Copilot Studio probes and CORS preflights
        if req.method.upper() == "OPTIONS":
            origin = req.headers.get("origin", "*")
            ac_req_headers = req.headers.get(
                "access-control-request-headers",
                "content-type, mcp-session-id, accept, authorization, x-requested-with"
            )
            headers = {
                "Access-Control-Allow-Origin": origin if origin != "*" else "*",
                "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, HEAD",
                "Access-Control-Allow-Headers": ac_req_headers,
                "Access-Control-Expose-Headers": "Mcp-Session-Id, mcp-session-id, Content-Type",
                "Access-Control-Max-Age": "86400",
                "Allow": "GET, POST, PUT, DELETE, OPTIONS, HEAD",
                "Content-Type": "text/plain; charset=utf-8",
            }
            if origin != "*":
                headers["Vary"] = "Origin"
                headers["Access-Control-Allow-Credentials"] = "true"
            return func.HttpResponse(body="OK", status_code=200, headers=headers)

        # 2. Explicit HEAD handling
        if req.method.upper() == "HEAD":
            return func.HttpResponse(
                body="",
                status_code=200,
                headers={"Content-Type": "application/json", "Allow": "GET, POST, PUT, DELETE, OPTIONS, HEAD"}
            )

        # 3. For GET, POST, DELETE, pass to ASGI middleware
        await ensure_asgi_startup()
        middleware = get_asgi_middleware()
        return await middleware.handle_async(req, context)
    except Exception as e:
        logger.error(f"Error in MCP handler: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": "Internal Server Error", "message": str(e)}),
            status_code=500,
            mimetype="application/json",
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
        async with UNHCRClient() as client:
            health = await client.get_health()
        
        body = {
            "status": "healthy",
            "server": {
                "name": settings.MCP_SERVER_NAME,
                "version": settings.MCP_SERVER_VERSION,
                "environment": settings.ENVIRONMENT,
            },
            "api": {
                "base_url": settings.get_api_base_url(),
                "status": health.get("status", "unknown"),
            },
            "endpoints": {
                "mcp": "/api/mcp",
                "health": "/api/health",
                "info": "/api/info",
            },
        }
        
        return func.HttpResponse(
            body=json.dumps(body),
            status_code=200,
            mimetype="application/json",
        )
    except Exception as e:
        logger.error(f"Health check failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"status": "unhealthy", "error": str(e)}),
            status_code=500,
            mimetype="application/json",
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
        
        body = {
            "server": {
                "name": settings.MCP_SERVER_NAME,
                "version": settings.MCP_SERVER_VERSION,
                "environment": settings.ENVIRONMENT,
            },
            "api": {
                "base_url": settings.get_api_base_url(),
                "version": settings.UNHCR_API_VERSION,
            },
            "transport": {
                "type": "streamable-http",
                "path": "/mcp",
                "full_url": f"https://{os.environ.get('WEBSITE_HOSTNAME', 'localhost')}/api/mcp",
            },
            "tools": [tool.name for tool in tools],
            "tool_count": len(tools),
        }
        
        return func.HttpResponse(
            body=json.dumps(body),
            status_code=200,
            mimetype="application/json",
        )
    except Exception as e:
        logger.error(f"Info endpoint failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
        )

