# UNHCR Refugee Data Portal MCP Server

A production-ready [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for accessing UNHCR Refugee Data Portal API data through LLM applications.

This server provides a FastMCP-based interface that exposes UNHCR refugee indicator data, metadata, and catalog search capabilities to AI agents and applications.

## Features

- **Catalog Search**: Search and filter refugee indicators by dataset, topic, country, region, population type, and framework
- **Indicator Metadata**: Access full metadata including definitions, rationales, frameworks, and data sources
- **Data Query**: Query indicator data rows with SDMX 3.0 filter syntax
- **CSV Export**: Export metadata and data as CSV files (row-capped so results stay LLM-sized)
- **Constraints**: Get available filter dimensions and valid values for each indicator
- **Health Monitoring**: Check API health status and connectivity
- **Rate Limiting**: Built-in rate limiting to prevent API abuse
- **Retry Logic**: Automatic retry for failed requests
- **Error Handling**: Comprehensive error handling with custom exceptions
- **Runs anywhere**: stdio for desktop clients, Streamable HTTP, Docker, and Azure Functions
- **Works with local models**: included Ollama bridge for offline/private use (no cloud LLM needed)

## Quick Start

### Installation

```bash
# Clone the repository
git clone https://github.com/edouard-legoupil/unhcr_rdf_mcp.git
cd unhcr_rdf_mcp

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies + the package itself
pip install -e .

# Or install with development dependencies
pip install -e ".[dev]"
```

### Configuration

```bash
cp .env.example .env
```

`.env` controls the API host, rate limiting, logging and caching. The example
file points at the production API (`https://api-data.unhcr.org`); set
`UNHCR_API_BASE_URL=https://api-data-dev.unhcr.org` for the development API,
which carries a larger indicator catalogue. Put the **host only** in that
variable — the client appends `/api/{UNHCR_API_VERSION}/` itself.

```bash
# Check the API is reachable, then list the tools the server exposes
python -m unhcr_rdf_mcp.main test-connection
python -m unhcr_rdf_mcp.main list-tools
```

## Ways to run it

Pick the row that matches your setup. All five serve the same 17 tools.

| Scenario | What you run | Endpoint | Best for |
|----------|--------------|----------|----------|
| **stdio** (local) | `python mcp_server.py` | none — stdio pipes | Claude Desktop, VS Code, Cursor, Claude Code |
| **HTTP** (local) | `python -m unhcr_rdf_mcp.main run` | `http://localhost:8000/mcp` | Testing, remote clients, multiple users |
| **Docker** | `docker run -p 8000:8000 ...` | `http://localhost:8000/mcp` | Reproducible/containerised use |
| **Ollama** (local LLM) | `examples/ollama_mcp_bridge.py` | talk to Ollama, not the server | Offline/private models |
| **Azure Functions** | `func start` / deployed app | `/api/mcp` | Copilot Studio, hosted scenarios |

---

### 1. Local stdio (no server process)

This is the simplest path: your MCP client starts the Python process itself and
talks to it over stdin/stdout. Nothing listens on a port.

Both of these work from **any** working directory — `mcp_server.py` resolves
its own project root and `src/` path:

```bash
python /absolute/path/to/unhcr_rdf_mcp/mcp_server.py       # stdio transport
python /absolute/path/to/unhcr_rdf_mcp/examples/ollama_mcp_bridge.py --show-tools
```

Use **absolute paths** in the client configs below; desktop clients do not
launch from your shell's current directory.

#### Claude Desktop

Edit the MCP config file (quit and reopen Claude afterwards):

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "unhcr": {
      "command": "/absolute/path/to/venv/bin/python",
      "args": ["/absolute/path/to/unhcr_rdf_mcp/mcp_server.py"]
    }
  }
}
```

If you installed into a venv, point `command` at that venv's `python`, because
Claude does not inherit your shell environment. You should then see an MCP
connector with 17 tools (hammer icon) in the chat box.

#### VS Code (GitHub Copilot agent mode)

Create `.vscode/mcp.json` in your workspace (or run *MCP: Add Server*):

```json
{
  "servers": {
    "unhcr": {
      "type": "stdio",
      "command": "/absolute/path/to/venv/bin/python",
      "args": ["/absolute/path/to/unhcr_rdf_mcp/mcp_server.py"]
    }
  }
}
```

#### Cursor

Add to `~/.cursor/mcp.json` (or `.cursor/mcp.json` per project):

```json
{
  "mcpServers": {
    "unhcr": {
      "command": "/absolute/path/to/venv/bin/python",
      "args": ["/absolute/path/to/unhcr_rdf_mcp/mcp_server.py"]
    }
  }
}
```

#### Claude Code

```bash
claude mcp add --transport stdio unhcr -- \
  /absolute/path/to/venv/bin/python /absolute/path/to/unhcr_rdf_mcp/mcp_server.py
claude mcp list   # should show unhcr: connected
```

> Client config file locations and keys change between releases. The shapes
> above are the current convention; if a client does not pick the server up,
> check that version's docs for the exact path and key names.

### 2. Local HTTP server

Use this to hit the server with `curl`, share it between clients, or attach a
client that speaks Streamable HTTP instead of stdio.

```bash
pip install -e .                       # once, so the module is importable
python -m unhcr_rdf_mcp.main run       # serves http://localhost:8000/mcp

# helpful variants
python -m unhcr_rdf_mcp.main run --port 8080
python -m unhcr_rdf_mcp.main run --reload --log-level debug
```

Smoke-test it without any MCP client:

```bash
curl -sS http://localhost:8000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize",
       "params":{"protocolVersion":"2025-06-18","capabilities":{},
                 "clientInfo":{"name":"curl","version":"0"}}}'
```

Expect HTTP 200 with `"serverInfo": {"name": "unhcr-refugee-data" ...}`.
Then call a tool:

```bash
curl -sS http://localhost:8000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call",
       "params":{"name":"list_datasets","arguments":{}}}'
```

From Python (FastMCP client, HTTP transport):

```python
import asyncio
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

async def main():
    async with Client(StreamableHttpTransport("http://localhost:8000/mcp")) as c:
        print([t.name for t in await c.list_tools()])
        print((await c.call_tool("list_datasets", {})).data)

asyncio.run(main())
```

### 3. Docker

The repository ships a working `Dockerfile` (it installs the package, so
`python -m unhcr_rdf_mcp` resolves inside the image).

```bash
docker build -t unhcr-rdf-mcp .
docker run --rm -p 8000:8000 --env-file .env unhcr-rdf-mcp

# MCP endpoint: http://localhost:8000/mcp
```

`--env-file .env` is optional; without it the image falls back to the built-in
defaults. The container healthcheck probes the port, so `docker ps` should show
`(healthy)` after a few seconds.

### 4. Ollama (local models)

**Ollama has no native MCP support** as of 0.15.x — `ollama --help` exposes no
MCP command, so `ollama run` cannot attach `mcp_server.py` on its own. You need
a small bridge that connects the two sides. One is included:

```
examples/ollama_mcp_bridge.py
```

It launches the MCP server over stdio, hands the 17 tools to Ollama's
`/api/chat` endpoint, executes whatever the model asks for, feeds results back,
and prints a final answer.

```bash
ollama serve                          # in one terminal (if not already running)
ollama pull llama3.2                  # a model that supports tool calling

# 1. Sanity-check the bridge (no model needed)
python examples/ollama_mcp_bridge.py --show-tools

# 2. Ask a question
python examples/ollama_mcp_bridge.py \
  --model llama3.2 "Which UNHCR datasets exist? Use a tool."

# 3. Point at a different Ollama host or model
python examples/ollama_mcp_bridge.py --model qwen2.5-coder:7b \
  --ollama http://127.0.0.1:11434 "How many asylum-seekers were in Kenya?"
```

Before blaming the bridge, check the model can call tools at all:

```bash
ollama show llama3.2 | grep -A2 Capabilities   # expect: tools
```

Only models listing the `tools` capability will produce tool calls. In testing,
`llama3.2` and `qwen2.5-coder` handled the handshake, but small models were
unreliable: `llama3.2:1b` answered with malformed JSON instead of a tool call,
while a 3B model produced a correct call shape with an invented argument. The
bridge tolerates those failures: it recovers tool calls emitted as JSON in
`content`, drops arguments the schema does not declare, and unwraps values
nested one level too deep (a model sending `{"object": "Kenya"}` for a plain
string). If answers still look wrong, try a larger model.

**Do not trust a small model's prose about the data.** In one test a 3B model
called `list_datasets`, got `["FLO","ODA","POP","RSD","SUR"]`, and then
invented expansions — it labelled ODA as "Office for the Coordination of
Humanitarian Affairs". ODA is *Overseas development assistance*. Pin the facts by
asking the server directly (`get_indicator_metadata`, `search_catalog`) or by
reading the tool output yourself.

### 5. Azure Functions (Copilot Studio)

The Function App in `src/unhcr_rdf_mcp/azure/host.py` exposes the same server
over Streamable HTTP at `/api/mcp`, plus a REST bridge (`/api/catalog`,
`/api/metadata/{code}`, `/api/data/{code}`, `/api/constraints/{code}`,
`/api/health`, `/api/info`).

```bash
pip install -r requirements-azure.txt   # azure-functions>=1.21 is required
func start                              # local host on http://localhost:7071
```

```bash
curl -sS http://localhost:7071/api/health
```

Point Copilot Studio at `https://<function-app-name>.azurewebsites.net/api/mcp`.
See `AZURE_DEPLOYMENT.md` for the deployment walkthrough.

Notes:

- `azure-functions>=1.21.0` is a hard floor. Older releases fail at
  `/api/mcp` (`AsgiMiddleware` has no `notify_startup`).
- Routes are protected with `AuthLevel.FUNCTION`, so Azure requires an
  `x-functions-key` header. Keys are managed in the portal/ARM, not `host.json`.
  The local `func start` host does not enforce the key, so "works locally" does
  not prove the auth path.

## Available Tools

The server exposes 17 MCP tools:

#### Catalog Tools
- `search_catalog`: Search indicators with filters (query, dataset, topic, country, region, pop_type, framework)
- `get_catalog_item`: Get specific indicator by code
- `list_datasets`: List all available datasets (codes only)
- `list_topics`: List all available topics
- `list_countries`: List all countries with data
- `list_regions`: List all regions with data

#### Metadata Tools
- `get_indicator_metadata`: Get full metadata for an indicator
- `export_indicator_metadata`: Export metadata as CSV

#### Data Tools
- `get_indicator_data`: Get paginated data rows (paging/sorting only — no filters)
- `export_indicator_data`: Export data as CSV (capped to `max_rows`, default
  250, so results stay LLM-sized; pass `max_rows=0` for the full dataset)
- `query_indicator`: Query with SDMX filters as a `filters_json` string

#### Constraints Tools
- `get_indicator_constraints`: Get available dimensions and values
- `list_dimension_values`: List values for a specific dimension (e.g. `ref_area_adm0`)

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
| `GET /api/v0/data/export/{code}` | `export_indicator_data` | Export data as CSV (row-capped) |
| `GET /api/v0/constraints/{code}` | `get_indicator_constraints` | Get filter constraints |
| `GET /api/v0/health` | `health_check` | Health check |

## Usage Examples

Everything below was run against the development API and returns the values
shown. Indicator codes are real catalogue entries — start from
`search_catalog` or `list_datasets` rather than inventing codes.

### What you can actually ask

Once the server is attached to a chat client, these are the kinds of prompts
that work, and the tools the assistant reaches for:

| You ask | Tool calls behind it |
|---------|----------------------|
| "Which UNHCR datasets exist?" | `list_datasets` |
| "What indicators cover nutrition?" | `search_catalog(query="nutrition")` |
| "What does AcuteMalnutrition measure?" | `get_indicator_metadata(code="AcuteMalnutrition")` |
| "How many asylum-seekers were in Kenya?" | `get_indicator_data(code="PopStatsOfficial", filters…)` |
| "What can I filter on for this indicator?" | `get_indicator_constraints`, `list_dimension_values` |
| "Which countries does this cover?" | `list_dimension_values(code=…, dimension="ref_area_adm0")` |
| "Give me the whole series as CSV" | `export_indicator_data` |
| "Is the API up?" | `health_check` |

### 1. Discover what is available

```text
list_datasets   -> ["FLO", "ODA", "POP", "RSD", "SUR"]
list_regions    -> ["RBA", "RBAP", "RBE", "RBESA", "RBMENA", "RBWCA", "STA", "_T", "_X"]
list_countries  -> 201 codes (ABW, AFG, AGO, ALB, …)
```

`list_datasets` returns codes only. To get the human-readable labels, search the
catalogue and read the facets:

```text
search_catalog(query="nutrition")
  -> data[0]: AcuteMalnutrition / "Acute malnutrition among children under 5"
```

**Free-text search does not cover countries.** `query` matches codes, labels,
definitions and aliases only, so `search_catalog(query="Kenya")` returns zero
rows. Use the structured filters instead, which work:

```text
search_catalog(query="Kenya")        -> 0 results
search_catalog(country="KEN")        -> 14 indicators
search_catalog(region="RBESA")       -> 36 indicators
search_catalog(topic="HEA_NUT")      -> 5 indicators
```

Filter values are the codes from `list_countries` / `list_regions` /
`list_topics`, not display names.

### 2. Inspect an indicator

```text
get_catalog_item(code="AcuteMalnutrition")
  -> found: true
     label_short: "Acute malnutrition among children under 5"
     aliases: ["Wasting", "GAM", "SAM", "MAM"]
     dataset: SUR

get_indicator_metadata(code="AcuteMalnutrition")
  -> full definition, topics (HEA_NUT), rationale, sources
```

### 3. Pull real numbers

The MCP tool `get_indicator_data` pages through an indicator but does **not**
take filters; filtering lives in `query_indicator`, which accepts a
`filters_json` string. `PopStatsOfficial` is the official population-statistics
indicator, and `ref_area_adm0` + `pop_type` both work on it:

```text
query_indicator(
    code="PopStatsOfficial",
    filters_json='{"ref_area_adm0": "KEN", "pop_type": "ASY"}',
    page_size=3,
)
  -> 2026-06  Kenya  pop_type=ASY  226,106
     2025-12  Kenya  pop_type=ASY   84,773
```

Without filters, `get_indicator_data` returns the series for you to page through:

```text
get_indicator_data(code="PopStatsOfficial", page=1, page_size=3)
  -> query.applied_sort: time_period desc, ref_area_region_unhcr asc, …
     data: rows across all countries and population types
```

Multiple values per dimension are ORed:

```text
query_indicator(code="AcuteMalnutrition", filters_json='{"ref_area_adm0": "KEN,PAK"}')
  -> pagination.total_rows: 38
```

### 4. Find out what is filterable *before* guessing

Every indicator has its own valid dimensions and values, and the API rejects
unknown ones with a 400. Ask first:

```text
get_indicator_constraints(code="AcuteMalnutrition")
  -> dimension_groups: ref_area, area_ori, …
     dimensions: ref_area_region_unhcr, ref_area_adm0, pop_type,
                 data_series_breakdown1L1, age, nationality, setting, …

list_dimension_values(code="AcuteMalnutrition", dimension="ref_area_adm0")
  -> 28 values: DZA Algeria, …
```

Dimension names are the lowercase snake_case keys from those two tools. The
lookup is case-insensitive, and asking for a dimension that does not exist
raises an error listing the valid ones instead of silently returning `[]`.

### 5. Export to CSV

```text
export_indicator_data(code="AcuteMalnutrition")
  -> 252 lines, ~149 KB, ends with:
     # truncated: returned 250 of 1493 data rows. Use get_indicator_data for
     paginated access, or pass max_rows=0 to export the complete dataset.
```

The cap is deliberate: the uncapped export is ~884 KB, which is more than most
chat contexts can absorb. Use `max_rows=0` when you really want the full file,
or `get_indicator_data` for paginated access.

### Calling the tools from Python

Use the server object directly (this is what the MCP tools are bound to) —
note the `ctx` argument and `filters_json`, not `filters`:

```python
import asyncio
from unhcr_rdf_mcp.server import get_server

async def main():
    server = get_server()

    print(await server.list_datasets(ctx=None))

    item = await server.get_catalog_item(ctx=None, code="AcuteMalnutrition")
    print(item["data"]["label_short"])

    data = await server.get_indicator_data(
        ctx=None, code="PopStatsOfficial", page=1, page_size=3
    )
    print(data["data"][0]["obs_value"])

    filtered = await server.query_indicator(
        ctx=None,
        code="PopStatsOfficial",
        filters_json='{"ref_area_adm0": "KEN", "pop_type": "ASY"}',
    )
    print(filtered["pagination"]["total_rows"])

asyncio.run(main())
```

Or skip the server layer and use the HTTP client:

```python
import asyncio
from unhcr_rdf_mcp.client import UNHCRClient

async def main():
    async with UNHCRClient() as client:
        catalog = await client.get_catalog(q="refugee", page_size=10)
        metadata = await client.get_metadata("AcuteMalnutrition")
        data = await client.get_data(
            "PopStatsOfficial", page_size=5, c={"ref_area_adm0": "KEN"}
        )
        constraints = await client.get_constraints("AcuteMalnutrition")

        print(catalog["pagination"]["total_rows"], "catalogue matches")
        print(metadata["data"]["label_short"])
        print(len(data["data"]), "rows; first:", data["data"][0]["obs_value"])
        print(len(constraints["data"]["dimensions"]), "dimensions")

asyncio.run(main())
```

The client takes `c={dimension: value}`, whereas the MCP tools take
`filters_json`. That mismatch is a common source of confusion — the client is
lower-level and its `c` dictionary maps straight onto the API's `c[dimension]`
query parameters.

## Known limitations

- **Group filters are not exposed.** The API wants group filters as top-level
  parameters (`ref_area=KEN`), and its error message says so outright. The MCP
  tools only send per-dimension filters, so on indicators where a dimension is
  dropped from the default selection the API answers
  `Dimension 'ref_area_adm0' cannot be both filtered and dropped.`
  `PopStatsOfficial` accepts `ref_area_adm0`; `AsylumApplications` does not.
  Workaround: filter on a dimension the indicator does not drop (for example
  `ref_area_region_unhcr`, or `pop_type` where it applies), or read the
  unfiltered series.
- **Indicator contents differ by host.** The development API carries a larger
  catalogue (40 indicators at time of writing) than production (23), so row
  counts and availability differ between `UNHCR_API_BASE_URL` values.
- **Some indicators lack data for a filter even when the dimension is valid.**
  `AsylumApplications` accepts `pop_type=REF` and returns zero rows rather than
  an error, so validate coverage with `get_indicator_constraints`.
- **`max_rows` counts rows, not bytes.** Wide indicators can still produce large
  results; lower `max_rows` for those.
- **Small local models invent glosses.** See the Ollama section — verify codes
  and labels against the server's own metadata.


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

All exceptions derive from `UNHCRBaseException`, so a single `except` catches
the whole family:

| Exception | Raised when |
|-----------|-------------|
| `UNHCRAPIError` | General API failure, including 401 auth failures |
| `UNHCRTimeoutError` | Request exceeded `API_TIMEOUT` (after retries) |
| `UNHCRRateLimitError` | Upstream returned 429 |
| `UNHCRNotFoundError` | Upstream returned 404 (unknown indicator) |
| `UNHCRValidationError` | Bad arguments, unknown dimension/value, or upstream 400/422 |
| `UNHCRServerError` | Upstream 5xx |
| `UNHCRDataUnavailableError` | A data endpoint reported `INTERNAL_ERROR` |
| `UNHCRConnectionError` | Transport-level connection failure |
| `UNHCRAuthenticationError` | API key missing or rejected |
| `MCPConfigurationError`, `MCPInitializationError` | MCP wiring problems |
| `CacheError`, `DataProcessingError` | Cache and CSV post-processing failures |

Upstream 400s are surfaced as `UNHCRValidationError` carrying the API's own
message (for example `Dimension 'ref_area_adm0' cannot be both filtered and
dropped.`) rather than being parsed as an empty successful result.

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
unhcr_rdf_mcp/
├── src/
│   └── unhcr_rdf_mcp/
│       ├── __init__.py
│       ├── config.py         # Configuration management
│       ├── models.py         # Data models
│       ├── client.py         # HTTP client for the UNHCR API
│       ├── exceptions.py     # Custom exceptions
│       ├── server.py         # MCP server + tool implementations
│       ├── main.py           # CLI + HTTP entry point
│       └── azure/
│           ├── host.py       # Azure Functions app (/api/mcp + REST bridge)
│           └── rest_api.py   # Request shaping / response normalisation
├── examples/
│   └── ollama_mcp_bridge.py  # Ollama <-> MCP bridge
├── tests/
│   ├── test_client.py
│   ├── test_client_behavior.py
│   ├── test_config.py
│   ├── test_models.py
│   ├── test_exceptions.py
│   ├── test_rest_api.py
│   ├── test_azure.py
│   └── test_integration.py
├── mcp_server.py             # stdio entry point (used by client configs)
├── function_app.py           # Azure Functions entry point
├── Dockerfile                # Container image
├── Dockerfile.azure          # Azure variant
├── pyproject.toml            # Project metadata and tool config
├── requirements.txt          # Runtime dependencies
├── requirements-dev.txt      # Development dependencies
├── requirements-azure.txt    # Azure Functions dependencies
├── README.md                 # This file
└── .env.example              # Example environment file
```

## Deployment

### Docker

The repository ships a working multi-stage `Dockerfile`; there is no need to
write one. It installs both the dependencies and the package itself, runs as a
non-root user, and healthchecks the port.

```bash
docker build -t unhcr-rdf-mcp .
docker run --rm -p 8000:8000 --env-file .env unhcr-rdf-mcp
```

Then point any HTTP-capable MCP client at `http://localhost:8000/mcp`. For a
hosted variant built on Azure Functions, see `Dockerfile.azure` and
`AZURE_DEPLOYMENT.md`.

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
