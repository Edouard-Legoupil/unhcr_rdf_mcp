"""
Azure Function App entry point for UNHCR MCP Server.

This is the main entry point for the Azure Function App that runs the UNHCR MCP server.
"""

import os
import sys
from pathlib import Path

# Add src directory to path for imports
src_path = Path(__file__).parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

# Import the Azure Function App
from unhcr_rdf_mcp.azure.host import app

# Set Azure-specific configuration
def configure_azure():
    """Configure Azure-specific settings."""
    # Set default environment to production for Azure
    if "AZURE_FUNCTIONS_ENVIRONMENT" in os.environ:
        os.environ["ENVIRONMENT"] = "production"
    
    # Configure logging for Azure
    os.environ["LOG_LEVEL"] = os.getenv("LOG_LEVEL", "INFO")
    os.environ["LOG_FORMAT"] = os.getenv("LOG_FORMAT", "json")


# Configure Azure settings
configure_azure()

# Export the Function App for Azure Functions
# This is the entry point that Azure Functions will use
if __name__ == "__main__":
    # For local testing
    import uvicorn
    uvicorn.run(app.http_app, host="0.0.0.0", port=8000)
