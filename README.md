# UNHCR Refugee Data Portal MCP Server

A production-ready [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for accessing UNHCR Refugee Data Portal API data through LLM applications.

This server provides a FastMCP-based interface that exposes UNHCR refugee indicator data, metadata, and catalog search capabilities to AI agents and applications.

## Features

- **Catalog Search**: Search and filter refugee indicators by dataset, topic, country, region, population type, and framework
- **Indicator Metadata**: Access full metadata including definitions, rationales, frameworks, and data sources
- **Data Query**: Query indicator data rows with SDMX 3.0 filter syntax
- **CSV Export**: Export metadata and data as CSV files
- **Constraints**: Get available filter dimensions and valid values for each indicator
- **Health Monitoring**: Check API health status and connectivity
- **Rate Limiting**: Built-in rate limiting to prevent API abuse
- **Retry Logic**: Automatic retry for failed requests
- **Error Handling**: Comprehensive error handling with custom exceptions

## Quick Start

### Installation

```bash
# Clone the repository
git clone https://github.com/edouard-legoupil/unhcr-rdf-mcp-server.git
cd unhcr-mcp-server

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -e .

# Or install with development dependencies
pip install -e ".[dev]"
```

### Configuration

Copy the example environment file and customize as needed:

```bash
cp .env.example .env
```

Edit `.env` to configure:
- API base URL
- Server host and port
- Rate limiting
- Logging format
- Environment (development/production)

### Running the Server

```bash
# Run the server
python -m unhcr_rdf_mcp.main run

# Run with custom port
python -m unhcr_rdf_mcp.main run --port 8080

# Run with hot reload (development)
python -m unhcr_rdf_mcp.main run --reload

# Test connection to UNHCR API
python -m unhcr_rdf_mcp.main test-connection

# List available tools
python -m unhcr_rdf_mcp.main list-tools

# Show server information
python -m unhcr_rdf_mcp.main info
```

### Using with MCP Client

The server exposes the following MCP tools:

#### Catalog Tools
- `search_catalog`: Search indicators with filters
- `get_catalog_item`: Get specific indicator by code
- `list_datasets`: List all available datasets
- `list_topics`: List all available topics
- `list_countries`: List all countries with data
- `list_regions`: List all regions with data

#### Metadata Tools
- `get_indicator_metadata`: Get full metadata for an indicator
- `export_indicator_metadata`: Export metadata as CSV

#### Data Tools
- `get_indicator_data`: Get paginated data rows
- `export_indicator_data`: Export complete dataset as CSV
- `query_indicator`: Query with SDMX filters

#### Constraints Tools
- `get_indicator_constraints`: Get available dimensions and values
- `list_dimension_values`: List values for a specific dimension

#### Health & Info Tools
- `health_check`: Check API health status
- `get_api_info`: Get server and API information

#### Resource Tools
- `get_catalog_resource`: Get catalog as readable resource
- `get_indicator_resource`: Get indicator as readable resource

## API Endpoints Coverage

The MCP server provides access to all UNHCR Refugee Data Portal API endpoints:

| API Endpoint | MCP Tool | Description |
|-------------|----------|-------------|
| `GET /api/v0/catalog` | `search_catalog` | List and search indicators |
| `GET /api/v0/metadata/{code}` | `get_indicator_metadata` | Get indicator metadata |
| `GET /api/v0/metadata/export/{code}` | `export_indicator_metadata` | Export metadata as CSV |
| `GET /api/v0/data/{code}` | `get_indicator_data` | Query indicator data |
| `GET /api/v0/data/export/{code}` | `export_indicator_data` | Export data as CSV |
| `GET /api/v0/constraints/{code}` | `get_indicator_constraints` | Get filter constraints |
| `GET /api/v0/health` | `health_check` | Health check |

## Usage Examples

### Python Client Usage

```python
from unhcr_rdf_mcp import app, settings
from unhcr_rdf_mcp.client import UNHCRClient

# Use the MCP server
async def example_usage():
    # Search for indicators
    result = await app.search_catalog(
        query="refugee population",
        dataset="POP",
        page_size=10
    )
    
    # Get metadata for a specific indicator
    metadata = await app.get_indicator_metadata("SSDs004467")
    
    # Get data for an indicator
    data = await app.get_indicator_data(
        code="SSDs004467",
        page_size=50,
        sort="obs_value:desc"
    )
    
    # Query with SDMX filters
    filtered_data = await app.query_indicator(
        code="SSDs004467",
        filters={"REF_AREA_ADM0": "SYR,TUR", "POP_TYPE": "_T"},
        page_size=100
    )
```

### Direct Client Usage

```python
import asyncio
from unhcr_rdf_mcp.client import UNHCRClient

async def direct_client_example():
    async with UNHCRClient() as client:
        # Search catalog
        catalog = await client.get_catalog(
            q="refugee",
            dataset="POP",
            page_size=10
        )
        
        # Get metadata
        metadata = await client.get_metadata("SSDs004467")
        
        # Get data with filters
        data = await client.get_data(
            data_series_code="SSDs004467",
            page_size=50,
            c={"REF_AREA_ADM0": "SYR"}
        )
        
        # Get constraints
        constraints = await client.get_constraints("SSDs004467")
        
        # Check health
        health = await client.get_health()

asyncio.run(direct_client_example())
```

## Configuration Options

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `UNHCR_API_BASE_URL` | `https://api-data-dev.unhcr.org` | Base URL for UNHCR API |
| `UNHCR_API_VERSION` | `v0` | API version |
| `API_TIMEOUT` | `30` | Request timeout in seconds |
| `API_MAX_RETRIES` | `3` | Maximum retry attempts |
| `MCP_SERVER_HOST` | `0.0.0.0` | Server host |
| `MCP_SERVER_PORT` | `8000` | Server port |
| `MCP_SERVER_DEBUG` | `false` | Debug mode |
| `RATE_LIMIT_REQUESTS` | `100` | Requests per period |
| `RATE_LIMIT_PERIOD` | `60` | Rate limit period in seconds |
| `CACHE_ENABLED` | `true` | Enable caching |
| `CACHE_TTL` | `300` | Cache TTL in seconds |
| `LOG_LEVEL` | `INFO` | Logging level |
| `LOG_FORMAT` | `json` | Logging format (json/text) |
| `ENVIRONMENT` | `development` | Environment name |

### Rate Limiting

The server implements client-side rate limiting to prevent overwhelming the UNHCR API:

- Default: 100 requests per 60 seconds
- Configurable via `RATE_LIMIT_REQUESTS` and `RATE_LIMIT_PERIOD`
- Automatic waiting when limit is reached

### Retry Logic

- Automatic retry for failed requests (configurable via `API_MAX_RETRIES`)
- Exponential backoff between retries
- Retries on connection errors and timeouts

## Error Handling

The server provides comprehensive error handling with custom exceptions:

- `UNHCRAPIError`: General API errors
- `UNHCRTimeoutError`: Request timeout errors
- `UNHCRRateLimitError`: Rate limit exceeded
- `UNHCRNotFoundError`: Resource not found
- `UNHCRValidationError`: Validation errors
- `UNHCRAuthenticationError`: Authentication errors
- `UNHCRServerError`: Server-side errors

## Development

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src/unhcr_rdf_mcp --cov-report=html

# Run specific test file
pytest tests/test_config.py

# Run with verbose output
pytest -v
```

### Code Quality

```bash
# Format code with black
black src/unhcr_rdf_mcp tests

# Lint with ruff
ruff check src/unhcr_rdf_mcp tests

# Type checking with mypy
mypy src/unhcr_rdf_mcp
```

### Project Structure

```
unhcr-redf-mcp-server/
├── src/
│   └── unhcr_rdf_mcp/
│       ├── __init__.py
│       ├── config.py         # Configuration management
│       ├── models.py          # Data models
│       ├── client.py          # HTTP client
│       ├── exceptions.py      # Custom exceptions
│       ├── server.py          # MCP server
│       └── main.py            # CLI entry point
├── tests/
│   ├── __init__.py
│   ├── test_config.py
│   ├── test_models.py
│   ├── test_exceptions.py
│   └── test_client.py
├── pyproject.toml             # Project configuration
├── requirements.txt           # Dependencies
├── requirements-dev.txt       # Development dependencies
├── README.md                  # Documentation
└── .env.example               # Example environment file
```

## Deployment

### Docker

Create a `Dockerfile`:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "-m", "unhcr_rdf_mcp.main", "run", "--host", "0.0.0.0", "--port", "8000"]
```

Build and run:

```bash
docker build -t unhcr-rdf-mcp-server .
docker run -p 8000:8000 unhcr-rdf-mcp-server
```

### Production Configuration

For production, set the following environment variables:

```bash
ENVIRONMENT=production
LOG_LEVEL=INFO
LOG_FORMAT=json
RATE_LIMIT_REQUESTS=1000
RATE_LIMIT_PERIOD=60
```

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/your-feature`)
3. Commit your changes (`git commit -am 'Add some feature'`)
4. Push to the branch (`git push origin feature/your-feature`)
5. Open a Pull Request

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Acknowledgments

- [Model Context Protocol](https://modelcontextprotocol.io/)
- [FastMCP](https://github.com/modelcontextprotocol/fastmcp)

## Support

For issues or questions, please open a GitHub issue or contact the maintainers.
