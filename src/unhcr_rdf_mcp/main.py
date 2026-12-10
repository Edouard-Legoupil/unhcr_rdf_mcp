"""
Main entry point for UNHCR Refugee Data Portal MCP Server.

Provides CLI commands for running the server and testing connectivity.
"""

import argparse
import asyncio
import logging
import sys

import uvicorn

from .server import get_server
from .config import settings
from .client import UNHCRClient
from .exceptions import UNHCRBaseException

logger = logging.getLogger(__name__)


def setup_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    """Configure logging for the application."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    
    if log_format == "json":
        try:
            import json_logging

            # json-logging 2.x renamed JSONFormatter to JSONLogFormatter.
            formatter_cls = getattr(
                json_logging,
                "JSONLogFormatter",
                getattr(json_logging, "JSONFormatter", None),
            )
            if formatter_cls is None:
                raise ImportError("json_logging exposes no JSON formatter")
            json_logging.init_non_web()
            handler = logging.StreamHandler()
            handler.setFormatter(formatter_cls())
            logging.getLogger().handlers.clear()
            logging.getLogger().addHandler(handler)
            logging.getLogger().setLevel(level)
        except (ImportError, AttributeError, TypeError):
            # Fall back to text logging if json_logging is missing or has an
            # incompatible API.
            logging.basicConfig(
                level=level,
                format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            )
    else:
        logging.basicConfig(
            level=level,
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        )
    
    # Set specific loggers
    logging.getLogger("uvicorn").setLevel(level)
    logging.getLogger("uvicorn.access").setLevel(level)
    logging.getLogger("aiohttp").setLevel(level)


async def test_connection() -> bool:
    """Test connection to UNHCR API and report the result on stdout."""
    try:
        client = UNHCRClient()
        async with client:
            # Test health endpoint
            health = await client.get_health()
            status = health.get("status", "unknown")
            logger.info(f"Connection test successful: {status}")
            print(f"API connection OK: {status} ({client.base_url})")
            return True
    except UNHCRBaseException as e:
        logger.error(f"Connection test failed: {e}")
        print(f"API connection FAILED: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error during connection test: {e}")
        print(f"API connection FAILED: {type(e).__name__}: {e}")
        return False


async def list_tools() -> None:
    """List all available MCP tools."""
    server = get_server()
    mcp_app = server.create_app()
    
    print("Available UNHCR MCP Tools:")
    print("=" * 50)
    
    tools = await mcp_app.list_tools()
    
    # Sort and display
    for tool_name in sorted(tool.name for tool in tools):
        print(f"  - {tool_name}")
    
    print(f"\nTotal: {len(tools)} tools")


def create_http_app():
    """Build the ASGI app that serves the MCP endpoint over HTTP.

    A FastMCP instance is not itself an ASGI callable, so uvicorn must be
    given the Starlette app produced by ``http_app()``.
    """
    return get_server().create_app().http_app(
        path="/mcp",
        transport="streamable-http",
        stateless_http=True,
        json_response=True,
    )


async def run_server(
    host: str = "0.0.0.0",
    port: int = 8000,
    reload: bool = False,
    log_level: str = "info",
) -> None:
    """Run the MCP server using Uvicorn."""
    setup_logging(log_level.upper(), settings.LOG_FORMAT)
    
    # uvicorn's LOG_LEVELS table is keyed by lowercase names.
    uvicorn_log_level = log_level.lower()
    
    logger.info(f"Starting UNHCR MCP Server on {host}:{port}")
    logger.info(f"API Base URL: {settings.get_api_base_url()}")
    logger.info(f"Environment: {settings.ENVIRONMENT}")
    
    # Configure Uvicorn. Reload mode needs an import string plus a factory,
    # because the ASGI app cannot be pickled for the reloader's subprocess.
    if reload:
        config = uvicorn.Config(
            "unhcr_rdf_mcp.main:create_http_app",
            factory=True,
            host=host,
            port=port,
            reload=True,
            log_level=uvicorn_log_level,
            access_log=True,
        )
    else:
        config = uvicorn.Config(
            create_http_app(),
            host=host,
            port=port,
            log_level=uvicorn_log_level,
            access_log=True,
        )
    
    server = uvicorn.Server(config)
    
    try:
        await server.serve()
    except KeyboardInterrupt:
        logger.info("Server shutdown by user")
    except Exception as e:
        logger.error(f"Server error: {e}")
        sys.exit(1)


def main() -> None:
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        description="UNHCR Refugee Data Portal MCP Server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run the server
  python -m unhcr_mcp.main run
  
  # Run with custom port
  python -m unhcr_mcp.main run --port 8080
  
  # Test connection
  python -m unhcr_mcp.main test-connection
  
  # List available tools
  python -m unhcr_mcp.main list-tools
  
  # Run with hot reload (development)
  python -m unhcr_mcp.main run --reload
        """,
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # Run command
    run_parser = subparsers.add_parser("run", help="Run the MCP server")
    run_parser.add_argument(
        "--host",
        default=settings.MCP_SERVER_HOST,
        help="Host to bind to (default: 0.0.0.0)",
    )
    run_parser.add_argument(
        "--port",
        type=int,
        default=settings.MCP_SERVER_PORT,
        help="Port to listen on (default: 8000)",
    )
    run_parser.add_argument(
        "--reload",
        action="store_true",
        default=settings.MCP_SERVER_DEBUG,
        help="Enable auto-reload for development",
    )
    run_parser.add_argument(
        "--log-level",
        default=settings.LOG_LEVEL,
        choices=["debug", "info", "warning", "error", "critical"],
        help="Logging level (default: info)",
    )
    
    # Test connection command
    subparsers.add_parser("test-connection", help="Test connection to UNHCR API")
    
    # List tools command
    subparsers.add_parser("list-tools", help="List all available MCP tools")
    
    # Info command
    subparsers.add_parser("info", help="Show server information")
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        sys.exit(1)
    
    if args.command == "run":
        asyncio.run(run_server(
            host=args.host,
            port=args.port,
            reload=args.reload,
            log_level=args.log_level,
        ))
    elif args.command == "test-connection":
        success = asyncio.run(test_connection())
        sys.exit(0 if success else 1)
    elif args.command == "list-tools":
        asyncio.run(list_tools())
    elif args.command == "info":
        print(f"UNHCR MCP Server v{settings.MCP_SERVER_VERSION}")
        print(f"Environment: {settings.ENVIRONMENT}")
        print(f"API Base URL: {settings.get_api_base_url()}")
        print(f"Server Host: {settings.MCP_SERVER_HOST}")
        print(f"Server Port: {settings.MCP_SERVER_PORT}")
        print(f"Rate Limit: {settings.RATE_LIMIT_REQUESTS}/{settings.RATE_LIMIT_PERIOD}s")
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
