"""
Azure Functions host for UNHCR MCP Server.

This module provides a simpler approach to run the UNHCR MCP server
as an Azure Function App using the FastMCP HTTP protocol.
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
app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


@app.function_name(name="mcp")
@app.route(route="mcp/{*path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
async def mcp_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Main MCP HTTP handler.
    
    This endpoint handles all MCP protocol requests and routes them to the
    FastMCP server. It supports the complete MCP HTTP protocol.
    
    Args:
        req: Azure Functions HTTP request
        context: Azure Functions context
        
    Returns:
        HTTP response from the MCP server
    """
    try:
        mcp_app = get_mcp_app()
        
        # Get request details
        method = req.method
        path = req.route_params.get("path", "")
        query_string = req.params
        headers = dict(req.headers)
        body = req.get_body()
        
        # Convert body to string if present
        body_content = body.decode('utf-8') if body else None
        
        # Convert headers to lowercase with underscores (ASGI format)
        asgi_headers = []
        for key, value in headers.items():
            asgi_headers.append((key.lower().encode('utf-8'), value.encode('utf-8')))
        
        # Create ASGI scope
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": f"/{path}" if path else "/",
            "query_string": query_string.encode('utf-8') if query_string else b"",
            "raw_path": f"/{path}".encode('utf-8') if path else b"/",
            "headers": asgi_headers,
            "server": ("localhost", 8000),
            "client": ("127.0.0.1", 12345),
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
                await mcp_app.http_app(scope, receive, send)
                
                # Get response from send channel
                while send:
                    message = send.popleft()
                    if message["type"] == "http.response.start":
                        status = message["status"]
                        response_headers = {}
                        for key, value in message.get("headers", []):
                            response_headers[key.decode('utf-8')] = value.decode('utf-8')
                        
                        response_body = b""
                        more_body = True
                        
                        while more_body and send:
                            body_message = send.popleft()
                            if body_message["type"] == "http.response.body":
                                response_body += body_message.get("body", b"")
                                more_body = body_message.get("more_body", False)
                        
                        return func.HttpResponse(
                            body=response_body.decode('utf-8') if response_body else "",
                            status_code=status,
                            headers=response_headers,
                            mimetype=response_headers.get("content-type", "application/json")
                        )
                
                return func.HttpResponse(
                    body="No response from MCP server",
                    status_code=500,
                    mimetype="text/plain"
                )
                
            except Exception as e:
                logger.error(f"ASGI execution error: {e}")
                return func.HttpResponse(
                    body=str(e),
                    status_code=500,
                    mimetype="text/plain"
                )
        
        return await run_asgi()
        
    except Exception as e:
        logger.error(f"Error in MCP handler: {e}")
        return func.HttpResponse(
            body=str(e),
            status_code=500,
            mimetype="text/plain"
        )


@app.function_name(name="health")
@app.route(route="health", methods=["GET"])
async def health_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Health check endpoint.
    
    Returns the health status of the MCP server and UNHCR API.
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
                }
            },
            status_code=200,
            mimetype="application/json"
        )
    except Exception as e:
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
                "tools": [tool.name for tool in tools],
                "tool_count": len(tools)
            },
            status_code=200,
            mimetype="application/json"
        )
    except Exception as e:
        return func.HttpResponse(
            body={"error": str(e)},
            status_code=500,
            mimetype="application/json"
        )
