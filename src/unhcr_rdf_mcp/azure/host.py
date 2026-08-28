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
from ..client import get_client
from ..server import get_server
from ..exceptions import UNHCRValidationError, UNHCRNotFoundError, UNHCRBaseException
from .rest_api import (
    ALLOWED_ORIGINS,
    DEFAULT_PAGE,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    error_response,
    not_supported_response,
    origin_allowed,
    parse_bool_param,
    parse_int_param,
    shape_catalog,
    shape_catalog_item,
    shape_constraints,
    shape_data,
    shape_metadata,
    validate_code,
)

logger = logging.getLogger(__name__)

# Global server and ASGI middleware instances
_server = None
_http_app = None
_asgi_middleware = None
_startup_lock = asyncio.Lock()
_startup_done = False
# Event loop on which the ASGI lifespan startup last ran. The Functions worker
# can recycle its event loop; when it does, the cached middleware (and the
# aiohttp session bound to the old loop) must be rebuilt on the new loop.
_startup_loop = None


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
            stateless_http=True,
            json_response=True,
        )
        # Add CORSMiddleware so Copilot Studio browser preflights succeed and Mcp-Session-Id is exposed.
        # Origins are restricted to the explicit allow-list; no "*" and no reflection.
        _http_app = CORSMiddleware(
            base_app,
            allow_origins=list(ALLOWED_ORIGINS),
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"],
            allow_headers=["*"],
            expose_headers=["Mcp-Session-Id", "mcp-session-id", "Content-Type", "Content-Length"],
            allow_credentials=False,
            max_age=86400,
        )
        _asgi_middleware = func.AsgiMiddleware(_http_app)
    return _asgi_middleware


def _reset_asgi_state() -> None:
    """Drop cached middleware/server/client state bound to a recycled event loop."""
    global _server, _http_app, _asgi_middleware, _startup_lock, _startup_done, _startup_loop
    logger.warning("Event loop changed; resetting ASGI middleware and client state")
    _server = None
    _http_app = None
    _asgi_middleware = None
    _startup_done = False
    _startup_loop = None
    _startup_lock = asyncio.Lock()
    # The global aiohttp client session is bound to the dead loop; drop it
    # without awaiting close (closing on a dead loop raises RuntimeError).
    import unhcr_rdf_mcp.client as client_module
    client_module._client = None


async def ensure_asgi_startup():
    """Ensure FastMCP ASGI lifespan startup has executed on the current event loop."""
    global _startup_done, _startup_loop
    running_loop = asyncio.get_running_loop()
    if _startup_loop is not None and _startup_loop is not running_loop:
        _reset_asgi_state()
    if not _startup_done:
        async with _startup_lock:
            if _startup_done:
                return
            middleware = get_asgi_middleware()
            logger.info("Initializing FastMCP ASGI lifespan startup...")
            await middleware.notify_startup()
            _startup_done = True
            _startup_loop = running_loop


# Create the Azure Function App
# Note: In Azure Functions v4 Python, HTTP functions are automatically prefixed with /api
# So our /mcp route becomes /api/mcp, which is the standard Azure Functions behavior.
# FUNCTION auth level requires the x-functions-key header (see host.json).
app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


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
        method = req.method.upper()
        url = req.url
        query_string = dict(req.params)
        headers_dict = dict(req.headers)

        # Parse MCP method from JSON-RPC body if POST
        mcp_method = None
        body_bytes = req.get_body()
        if method == "POST" and body_bytes:
            try:
                body_json = json.loads(body_bytes.decode("utf-8"))
                mcp_method = body_json.get("method")
            except Exception:
                pass

        sanitized_headers = {
            k: ("***" if k.lower() in ["authorization", "x-functions-key"] else v)
            for k, v in headers_dict.items()
        }

        logger.info(
            f"[MCP INCOMING] Method={method} URL={url} Query={query_string} "
            f"McpMethod={mcp_method} Headers={json.dumps(sanitized_headers)}"
        )

        # 1. Explicit OPTIONS handling for Copilot Studio probes and CORS preflights.
        # The origin must be on the explicit allow-list; never reflect it.
        if method == "OPTIONS":
            origin = req.headers.get("origin")
            if not origin_allowed(origin):
                logger.info(f"[MCP RESPONSE] Method=OPTIONS URL={url} Status=403 OriginDenied={origin}")
                return func.HttpResponse(
                    body=json.dumps({"error": "Origin not allowed"}),
                    status_code=403,
                    mimetype="application/json",
                )
            ac_req_headers = req.headers.get(
                "access-control-request-headers",
                "content-type, mcp-session-id, accept, authorization, x-requested-with, x-functions-key"
            )
            headers = {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, HEAD",
                "Access-Control-Allow-Headers": ac_req_headers,
                "Access-Control-Expose-Headers": "Mcp-Session-Id, mcp-session-id, Content-Type",
                "Access-Control-Max-Age": "86400",
                "Allow": "GET, POST, PUT, DELETE, OPTIONS, HEAD",
                "Content-Type": "text/plain; charset=utf-8",
            }
            # API-key auth is used instead of cookies; credentials are not allowed.

            logger.info(f"[MCP RESPONSE] Method={method} URL={url} Status=200 Headers={headers}")
            return func.HttpResponse(body="OK", status_code=200, headers=headers)

        # 2. Explicit HEAD handling
        if method == "HEAD":
            head_headers = {
                "Content-Type": "application/json",
                "Allow": "GET, POST, PUT, DELETE, OPTIONS, HEAD"
            }
            logger.info(f"[MCP RESPONSE] Method={method} URL={url} Status=200 Headers={head_headers}")
            return func.HttpResponse(
                body="",
                status_code=200,
                headers=head_headers
            )

        # 3. For GET, POST, DELETE, pass to ASGI middleware
        await ensure_asgi_startup()
        middleware = get_asgi_middleware()
        res = await middleware.handle_async(req, context)

        logger.info(
            f"[MCP RESPONSE] Method={method} URL={url} McpMethod={mcp_method} "
            f"Status={res.status_code} ResponseHeaders={dict(res.headers)}"
        )
        return res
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
        # Reuse the shared client session instead of creating a new
        # TCPConnector + ClientSession on every health check.
        client = await get_client()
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
                "openapi": "/api/openapi.json",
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


@app.function_name(name="openapi")
@app.route(route="openapi.json", methods=["GET"])
async def openapi_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    OpenAPI schema endpoint for Copilot Studio discovery.
    
    This endpoint provides an OpenAPI 3.0 schema that describes all available
    MCP tools, which Copilot Studio uses for server discovery and integration.
    
    Accessible at /api/openapi.json
    """
    try:
        mcp_app = get_mcp_app()
        tools = await mcp_app.list_tools()
        
        # Generate OpenAPI schema dynamically from MCP tools
        openapi_schema = {
            "openapi": "3.0.0",
            "info": {
                "title": settings.MCP_SERVER_NAME,
                "version": settings.MCP_SERVER_VERSION,
                "description": "UNHCR Refugee Data Portal MCP Server - Provides access to UNHCR refugee statistics and indicators",
                "contact": {
                    "name": "UNHCR Data Team",
                    "email": "data@unhcr.org"
                }
            },
            "servers": [
                {
                    "url": f"https://{os.environ.get('WEBSITE_HOSTNAME', 'localhost')}/api",
                    "description": "Production server"
                }
            ],
            "paths": {},
            "components": {
                "schemas": {}
            }
        }
        
        # Add paths for each MCP tool
        for tool in tools:
            tool_name = tool.name
            tool_path = f"/mcp/{tool_name}"
            
            # Get tool parameters from the tool's JSON schema
            tool_params = {}
            required_params = []
            
            if hasattr(tool, 'parameters') and isinstance(tool.parameters, dict):
                # tool.parameters contains the full JSON schema
                properties = tool.parameters.get('properties', {})
                required_params = tool.parameters.get('required', [])
                
                for param_name, param_schema in properties.items():
                    if isinstance(param_schema, dict):
                        tool_params[param_name] = {
                            "description": param_schema.get('description', ''),
                            "type": param_schema.get('type', 'string'),
                            "default": param_schema.get('default')
                        }
            
            openapi_schema["paths"][tool_path] = {
                "post": {
                    "tags": ["MCP Tools"],
                    "summary": tool.description or tool_name,
                    "description": tool.description or f"Execute {tool_name} tool",
                    "operationId": tool_name,
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": tool_params,
                                    "required": required_params
                                }
                            }
                        },
                        "required": True
                    },
                    "responses": {
                        "200": {
                            "description": "Successful response",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object"
                                    }
                                }
                            }
                        }
                    }
                }
            }
        
        # Add MCP-specific endpoints
        openapi_schema["paths"]["/mcp"] = {
            "post": {
                "tags": ["MCP Protocol"],
                "summary": "MCP Protocol Endpoint",
                "description": "Main MCP protocol endpoint for Streamable HTTP transport",
                "operationId": "mcp_protocol",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "jsonrpc": {"type": "string", "enum": ["2.0"]},
                                    "id": {"type": "integer"},
                                    "method": {"type": "string"},
                                    "params": {"type": "object"}
                                },
                                "required": ["jsonrpc", "id", "method"]
                            }
                        }
                    },
                    "required": True
                },
                "responses": {
                    "200": {
                        "description": "MCP protocol response"
                    }
                }
            }
        }
        
        return func.HttpResponse(
            body=json.dumps(openapi_schema, indent=2),
            status_code=200,
            mimetype="application/json",
        )
    except Exception as e:
        logger.error(f"OpenAPI schema generation failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
        )


@app.function_name(name="mcp_schema")
@app.route(route=".well-known/mcp/schema", methods=["GET"])
async def mcp_schema_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    MCP Schema Discovery Endpoint for Copilot Studio.
    
    This endpoint implements the MCP schema discovery protocol as specified in:
    https://github.com/modelcontextprotocol/specification/blob/main/protocol/mcp-schema.md
    
    Returns a JSON schema describing the MCP server capabilities.
    Accessible at /.well-known/mcp/schema
    """
    try:
        mcp_app = get_mcp_app()
        tools = await mcp_app.list_tools()
        
        # Generate MCP-specific schema following the MCP specification
        schema = {
            "name": settings.MCP_SERVER_NAME,
            "version": settings.MCP_SERVER_VERSION,
            "description": "UNHCR Refugee Data Portal MCP Server - Provides access to UNHCR refugee statistics and indicators",
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {},
                "resources": {},
                "prompts": {}
            },
            "serverInfo": {
                "name": settings.MCP_SERVER_NAME,
                "version": settings.MCP_SERVER_VERSION,
                "environment": settings.ENVIRONMENT,
                "baseUrl": f"https://{os.environ.get('WEBSITE_HOSTNAME', 'localhost')}/api"
            },
            "endpoints": {
                "mcp": "/api/mcp",
                "health": "/api/health",
                "info": "/api/info",
                "openapi": "/api/openapi.json",
                "schema": "/.well-known/mcp/schema"
            }
        }
        
        # Add tool capabilities
        for tool in tools:
            tool_schema = {
                "description": tool.description or "",
                "inputSchema": {}
            }
            
            # Extract input schema from tool parameters
            if hasattr(tool, 'parameters') and isinstance(tool.parameters, dict):
                tool_schema["inputSchema"] = tool.parameters
            
            schema["capabilities"]["tools"][tool.name] = tool_schema
        
        return func.HttpResponse(
            body=json.dumps(schema, indent=2),
            status_code=200,
            mimetype="application/json",
            headers={
                "Cache-Control": "public, max-age=3600",
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Max-Age": "86400"
            }
        )
    except Exception as e:
        logger.error(f"MCP schema generation failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
            headers={"Access-Control-Allow-Origin": "*"}
        )


@app.function_name(name="mcp_protocol")
@app.route(route=".well-known/mcp", methods=["GET"])
async def mcp_protocol_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    MCP Protocol Schema Endpoint.
    
    Provides the MCP protocol schema for validation.
    Accessible at /.well-known/mcp
    """
    try:
        protocol_schema = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "title": "MCP Protocol Schema",
            "description": "Model Context Protocol JSON-RPC 2.0 Schema",
            "type": "object",
            "properties": {
                "jsonrpc": {
                    "type": "string",
                    "enum": ["2.0"],
                    "description": "JSON-RPC version"
                },
                "id": {
                    "type": ["integer", "string"],
                    "description": "Request identifier"
                },
                "method": {
                    "type": "string",
                    "description": "MCP method name"
                },
                "params": {
                    "type": "object",
                    "description": "Method parameters",
                    "additionalProperties": True
                }
            },
            "required": ["jsonrpc", "id", "method"],
            "additionalProperties": False,
            "examples": [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "CopilotStudio", "version": "1.0"}
                    }
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/list",
                    "params": {}
                }
            ]
        }
        
        return func.HttpResponse(
            body=json.dumps(protocol_schema, indent=2),
            status_code=200,
            mimetype="application/json",
            headers={
                "Cache-Control": "public, max-age=86400",
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Max-Age": "86400"
            }
        )
    except Exception as e:
        logger.error(f"MCP protocol schema failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
            headers={"Access-Control-Allow-Origin": "*"}
        )


@app.function_name(name="well_known_openapi")
@app.route(route=".well-known/openapi.json", methods=["GET"])
async def well_known_openapi_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Well-known OpenAPI Schema Endpoint.
    
    Redirects to the main OpenAPI schema.
    Accessible at /.well-known/openapi.json
    """
    try:
        # Redirect to the main OpenAPI endpoint
        hostname = os.environ.get('WEBSITE_HOSTNAME', 'localhost')
        redirect_url = f"https://{hostname}/api/openapi.json"
        
        return func.HttpResponse(
            status_code=302,
            headers={
                "Location": redirect_url,
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS"
            }
        )
    except Exception as e:
        logger.error(f"Well-known OpenAPI redirect failed: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
            headers={"Access-Control-Allow-Origin": "*"}
        )


# ==================== REST BRIDGE ROUTES ====================
#
# Plain REST endpoints consumed by the gateway
# (src/unhcr_opendata_gateway/clients/rdf_client.py). Shapes are produced by
# the pure helpers in .rest_api. Errors follow the gateway contract:
#   400 bad params / 404 not found / 501 not supported / 502 upstream failure.


def _json_response(body: Any, status_code: int = 200) -> func.HttpResponse:
    """Build a JSON HttpResponse from a plain dict."""
    return func.HttpResponse(
        body=json.dumps(body),
        status_code=status_code,
        mimetype="application/json",
    )


def _error_response(message: str, status_code: int) -> func.HttpResponse:
    """Build an error HttpResponse per the gateway contract."""
    return _json_response(error_response(message), status_code)


@app.function_name(name="countries")
@app.route(route="countries", methods=["GET"])
async def countries_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    List of countries. The upstream API has no /countries endpoint, so this
    route reports 501 rather than fabricating a list.
    Accessible at /api/countries
    """
    return _json_response(not_supported_response(), 501)


@app.function_name(name="datasets")
@app.route(route="datasets", methods=["GET"])
async def datasets_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    List of datasets. The upstream API has no /datasets endpoint, so this
    route reports 501 rather than fabricating a list.
    Accessible at /api/datasets
    """
    return _json_response(not_supported_response(), 501)


@app.function_name(name="topics")
@app.route(route="topics", methods=["GET"])
async def topics_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    List of topics. The upstream API has no /topics endpoint, so this route
    reports 501 rather than fabricating a list.
    Accessible at /api/topics
    """
    return _json_response(not_supported_response(), 501)


@app.function_name(name="regions")
@app.route(route="regions", methods=["GET"])
async def regions_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    List of regions. The upstream API has no /regions endpoint, so this route
    reports 501 rather than fabricating a list.
    Accessible at /api/regions
    """
    return _json_response(not_supported_response(), 501)


@app.function_name(name="catalog")
@app.route(route="catalog", methods=["GET"])
async def catalog_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Indicator catalog search.
    Accessible at /api/catalog
    """
    try:
        page = parse_int_param(req.params.get("page"), "page", DEFAULT_PAGE)
        page_size = parse_int_param(
            req.params.get("page_size"), "page_size", DEFAULT_PAGE_SIZE, maximum=MAX_PAGE_SIZE
        )
        client = await get_client()
        result = await client.get_catalog(
            q=req.params.get("q"),
            page=page,
            page_size=page_size,
            dataset=req.params.get("dataset"),
            topic=req.params.get("topic"),
            country=req.params.get("country"),
            region=req.params.get("region"),
            pop_type=req.params.get("pop_type"),
            framework=req.params.get("framework"),
        )
        return _json_response(shape_catalog(result, page, page_size))
    except UNHCRValidationError as e:
        return _error_response(str(e), 400)
    except UNHCRBaseException as e:
        logger.error(f"Catalog route failed: {e}", exc_info=True)
        return _error_response(str(e), 502)


@app.function_name(name="catalog_item")
@app.route(route="catalog/{code}", methods=["GET"])
async def catalog_item_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Single catalog item by exact code.
    Accessible at /api/catalog/{code}
    """
    try:
        code = validate_code(req.route_params.get("code"))
        client = await get_client()
        result = await client.get_catalog_item(code)
        return _json_response(shape_catalog_item(result, code))
    except UNHCRValidationError as e:
        return _error_response(str(e), 400)
    except UNHCRBaseException as e:
        logger.error(f"Catalog item route failed: {e}", exc_info=True)
        return _error_response(str(e), 502)


@app.function_name(name="metadata")
@app.route(route="metadata/{code}", methods=["GET"])
async def metadata_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Indicator metadata.
    Accessible at /api/metadata/{code}
    """
    try:
        code = validate_code(req.route_params.get("code"))
        client = await get_client()
        result = await client.get_metadata(code)
        return _json_response(shape_metadata(result, code))
    except UNHCRValidationError as e:
        return _error_response(str(e), 400)
    except UNHCRNotFoundError as e:
        return _error_response(str(e), 404)
    except UNHCRBaseException as e:
        logger.error(f"Metadata route failed: {e}", exc_info=True)
        return _error_response(str(e), 502)


@app.function_name(name="data")
@app.route(route="data/{code}", methods=["GET"])
async def data_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Indicator data rows.
    Accessible at /api/data/{code}
    """
    try:
        code = validate_code(req.route_params.get("code"))
        page = parse_int_param(req.params.get("page"), "page", DEFAULT_PAGE)
        page_size = parse_int_param(
            req.params.get("page_size"), "page_size", DEFAULT_PAGE_SIZE, maximum=MAX_PAGE_SIZE
        )
        footnotes = parse_bool_param(req.params.get("footnotes"), "footnotes", False)
        client = await get_client()
        result = await client.get_data(
            data_series_code=code,
            page=page,
            page_size=page_size,
            sort=req.params.get("sort"),
            time_period=req.params.get("time_period"),
            unit=req.params.get("unit"),
            dimensions=req.params.get("dimensions"),
            footnotes=footnotes,
        )
        return _json_response(shape_data(result))
    except UNHCRValidationError as e:
        return _error_response(str(e), 400)
    except UNHCRNotFoundError as e:
        return _error_response(str(e), 404)
    except UNHCRBaseException as e:
        logger.error(f"Data route failed: {e}", exc_info=True)
        return _error_response(str(e), 502)


@app.function_name(name="constraints")
@app.route(route="constraints/{code}", methods=["GET"])
async def constraints_handler(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """
    Indicator filter constraints.
    Accessible at /api/constraints/{code}
    """
    try:
        code = validate_code(req.route_params.get("code"))
        client = await get_client()
        result = await client.get_constraints(code)
        return _json_response(shape_constraints(result, code))
    except UNHCRValidationError as e:
        return _error_response(str(e), 400)
    except UNHCRNotFoundError as e:
        return _error_response(str(e), 404)
    except UNHCRBaseException as e:
        logger.error(f"Constraints route failed: {e}", exc_info=True)
        return _error_response(str(e), 502)

