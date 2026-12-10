"""
UNHCR Refugee Data Portal MCP Server.

Main FastMCP server implementation that exposes UNHCR API functionality
as MCP tools for LLM applications.
"""

import csv
import json
import logging
from contextlib import asynccontextmanager
from io import StringIO
from typing import Any, Dict, List, Optional, Tuple

from fastmcp import FastMCP, Context

from .config import settings
from .client import UNHCRClient, get_client
from .exceptions import (
    UNHCRBaseException,
    UNHCRNotFoundError,
    UNHCRValidationError,
    UNHCRDataUnavailableError,
)

logger = logging.getLogger(__name__)

# The upstream catalog API rejects page_size > 100 with HTTP 400, so bulk
# catalog scans must page at that cap instead of asking for one huge page.
CATALOG_PAGE_SIZE = 100

# The complete CSV for a single indicator can exceed 800 KB, which is unusable
# as a tool result for an LLM. Exports are capped unless the caller opts out.
EXPORT_MAX_ROWS = 250


def _limit_csv_rows(csv_text: str, max_rows: int) -> Tuple[str, int, int]:
    """Trim a CSV to ``max_rows`` data rows, keeping the header intact.

    Returns ``(limited_csv, kept_rows, total_rows)``. Rows are re-serialised
    through the csv module rather than split on newlines, so quoted fields
    containing newlines survive the round trip.
    """
    reader = csv.reader(StringIO(csv_text))
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")

    kept = 0
    total = 0
    header_pending = True

    for row in reader:
        if header_pending:
            writer.writerow(row)
            header_pending = False
            continue
        total += 1
        if kept < max_rows:
            writer.writerow(row)
            kept += 1

    return buffer.getvalue(), kept, total


class UNHCRServer:
    """UNHCR Refugee Data Portal MCP Server."""
    
    def __init__(self):
        """Initialize the server."""
        self.client: Optional[UNHCRClient] = None
        self.app: Optional[FastMCP] = None
    
    @asynccontextmanager
    async def lifespan(self, app: FastMCP):
        """Application lifespan manager."""
        # Startup
        logger.info("Starting UNHCR MCP Server")
        self.client = UNHCRClient()
        yield
        # Shutdown
        logger.info("Shutting down UNHCR MCP Server")
        if self.client:
            await self.client.close()
    
    def create_app(self) -> FastMCP:
        """Create and configure the FastMCP application."""
        if self.app is not None:
            return self.app
        
        # Create FastMCP app
        self.app = FastMCP(
            name=settings.MCP_SERVER_NAME,
            version=settings.MCP_SERVER_VERSION,
            lifespan=self.lifespan,
        )
        
        # Register tools
        self._register_tools()
        
        return self.app
    
    def _register_tools(self) -> None:
        """Register all MCP tools."""
        if self.app is None:
            return
        
        # Catalog tools
        self.app.add_tool(self.search_catalog)
        self.app.add_tool(self.get_catalog_item)
        self.app.add_tool(self.list_datasets)
        self.app.add_tool(self.list_topics)
        self.app.add_tool(self.list_countries)
        self.app.add_tool(self.list_regions)
        
        # Metadata tools
        self.app.add_tool(self.get_indicator_metadata)
        self.app.add_tool(self.export_indicator_metadata)
        
        # Data tools
        self.app.add_tool(self.get_indicator_data)
        self.app.add_tool(self.export_indicator_data)
        self.app.add_tool(self.query_indicator)
        
        # Constraints tools
        self.app.add_tool(self.get_indicator_constraints)
        self.app.add_tool(self.list_dimension_values)
        
        # Health and info tools
        self.app.add_tool(self.health_check)
        self.app.add_tool(self.get_api_info)
        
        # Resource tools (exposed as regular tools for simplicity)
        self.app.add_tool(self.get_catalog_resource)
        self.app.add_tool(self.get_indicator_resource)
    
    async def _catalog_snapshot(self) -> Dict[str, Any]:
        """
        Fetch the whole indicator catalog, paging at the API's page-size cap.

        The catalog endpoint rejects page_size over 100, so a single oversized
        request would come back as an error body with no ``data``. This walks
        the pagination instead and merges the rows, keeping the first page's
        facets (which describe the whole result set, not the page).
        """
        if self.client is None:
            self.client = await get_client()

        first = await self.client.get_catalog(page=1, page_size=CATALOG_PAGE_SIZE)
        items: List[Dict[str, Any]] = list(first.get("data") or [])
        pagination = first.get("pagination") or {}
        total_pages = pagination.get("total_pages")

        if isinstance(total_pages, int) and total_pages > 1:
            for page in range(2, total_pages + 1):
                nxt = await self.client.get_catalog(
                    page=page, page_size=CATALOG_PAGE_SIZE
                )
                items.extend(nxt.get("data") or [])

        return {
            "data": items,
            "facets": first.get("facets") or [],
            "pagination": pagination,
        }

    # ==================== CATALOG TOOLS ====================
    
    async def search_catalog(
        self,
        ctx: Context,
        query: Optional[str] = None,
        dataset: Optional[str] = None,
        topic: Optional[str] = None,
        country: Optional[str] = None,
        region: Optional[str] = None,
        pop_type: Optional[str] = None,
        framework: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        Search the UNHCR indicator catalog.
        
        This tool allows you to search for refugee indicators by various criteria
        including free-text search, dataset, topic, country, region, population type,
        and framework membership.
        
        Args:
            query: Free-text search over code, labels, definition, aliases
            dataset: Filter by dataset code(s), comma-separated (e.g., "POP,FLO")
            topic: Filter by topic/theme, comma-separated
            country: Filter by country coverage, comma-separated
            region: Filter by region coverage, comma-separated
            pop_type: Filter by population type, comma-separated
            framework: Filter by framework membership (SDG, RBM, GCR), comma-separated
            page: Page number (1-indexed)
            page_size: Items per page (max 100)
            
        Returns:
            Paginated list of catalog items with facets for filtering
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self.client.get_catalog(
                q=query,
                page=page,
                page_size=page_size,
                dataset=dataset,
                topic=topic,
                country=country,
                region=region,
                pop_type=pop_type,
                framework=framework,
            )
            
            logger.info(f"Catalog search returned {len(result.get('data', []))} items")
            return result
            
        except UNHCRBaseException as e:
            logger.error(f"Catalog search failed: {e}")
            raise
    
    async def get_catalog_item(self, ctx: Context, code: str) -> Dict[str, Any]:
        """
        Get a specific catalog item by its code.
        
        Args:
            code: The indicator code (e.g., "SSDs004467")
            
        Returns:
            Detailed information about the specific indicator
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            # Search for the specific code (the upstream API has no
            # catalog/{code} endpoint; the client searches and matches exactly)
            return await self.client.get_catalog_item(code)
            
        except UNHCRBaseException as e:
            logger.error(f"Get catalog item failed: {e}")
            raise
    
    async def list_datasets(self, ctx: Context) -> List[str]:
        """
        List all available datasets.
        
        Returns:
            List of dataset codes
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self._catalog_snapshot()
            datasets = set()
            
            for item in result.get("data", []):
                if item.get("dataset"):
                    datasets.add(item["dataset"])
            
            return sorted(list(datasets))
            
        except UNHCRBaseException as e:
            logger.error(f"List datasets failed: {e}")
            raise
    
    async def list_topics(self, ctx: Context) -> List[Dict[str, str]]:
        """
        List all available topics.
        
        Returns:
            List of topic codes and labels
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self._catalog_snapshot()
            topics = set()
            
            for item in result.get("data", []):
                for topic in item.get("topics", []):
                    topic_key = f"{topic.get('code')}:{topic.get('label')}"
                    if topic_key not in topics:
                        topics.add(topic_key)
            
            # Convert back to list of dicts
            return [
                {"code": tk.split(":")[0], "label": tk.split(":")[1]}
                for tk in sorted(topics)
            ]
            
        except UNHCRBaseException as e:
            logger.error(f"List topics failed: {e}")
            raise
    
    async def list_countries(self, ctx: Context) -> List[str]:
        """
        List all countries with available data.
        
        Returns:
            List of country codes
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self._catalog_snapshot()
            countries = set()
            
            # Extract countries from facets if available
            facets = result.get("facets", [])
            for facet in facets:
                if facet.get("key") == "country":
                    for value in facet.get("values", []):
                        countries.add(value.get("code"))
            
            return sorted(list(countries))
            
        except UNHCRBaseException as e:
            logger.error(f"List countries failed: {e}")
            raise
    
    async def list_regions(self, ctx: Context) -> List[str]:
        """
        List all regions with available data.
        
        Returns:
            List of region codes
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self._catalog_snapshot()
            regions = set()
            
            # Extract regions from facets if available
            facets = result.get("facets", [])
            for facet in facets:
                if facet.get("key") == "region":
                    for value in facet.get("values", []):
                        regions.add(value.get("code"))
            
            return sorted(list(regions))
            
        except UNHCRBaseException as e:
            logger.error(f"List regions failed: {e}")
            raise
    
    # ==================== METADATA TOOLS ====================
    
    async def get_indicator_metadata(self, ctx: Context, code: str) -> Dict[str, Any]:
        """
        Get full metadata for a specific indicator.
        
        This includes definition, rationale, frameworks, data sources,
        and precomputed coverage statistics.
        
        Args:
            code: The indicator data series code (e.g., "SSDs004467")
            
        Returns:
            Complete metadata for the indicator
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self.client.get_metadata(code)
            return result
            
        except UNHCRNotFoundError:
            return {
                "error": "Not Found",
                "message": f"Indicator {code} not found",
                "code": code
            }
        except UNHCRBaseException as e:
            logger.error(f"Get indicator metadata failed: {e}")
            raise
    
    async def export_indicator_metadata(self, ctx: Context, code: str, format: str = "csv") -> str:
        """
        Export indicator metadata as CSV.
        
        Args:
            code: The indicator data series code
            format: Export format (currently only 'csv' supported)
            
        Returns:
            CSV content as string
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            csv_data = await self.client.get_metadata_export(code, format)
            return csv_data
            
        except UNHCRNotFoundError:
            return f"Indicator {code} not found"
        except UNHCRBaseException as e:
            logger.error(f"Export indicator metadata failed: {e}")
            raise
    
    # ==================== DATA TOOLS ====================
    
    async def get_indicator_data(
        self,
        ctx: Context,
        code: str,
        page: int = 1,
        page_size: int = 20,
        sort: Optional[str] = None,
        time_period: Optional[str] = None,
        unit: Optional[str] = None,
        dimensions: Optional[str] = None,
        footnotes: bool = False,
        use_fallback: bool = True,
    ) -> Dict[str, Any]:
        """
        Get data rows for a specific indicator.
        
        Returns paginated data from the indicator's fact table with
        support for filtering and sorting.
        
        Args:
            code: The indicator data series code
            page: Page number (1-indexed)
            page_size: Rows per page (max 100)
            sort: Sort fields (e.g., "obs_value:desc,time_period:asc")
            time_period: Time period filter (e.g., "ge:2015" or "le:2022")
            unit: Unit key (e.g., "IND.1.TOT")
            dimensions: Dimension projection ("default", "required", or comma-separated list)
            footnotes: Include attribute/annotation columns
            use_fallback: Whether to use CSV export fallback when data endpoint fails
            
        Returns:
            Paginated data rows with metadata
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            sort_val = sort
            tp_val = time_period
            unit_val = unit
            dims_val = dimensions

            # Use fallback method if enabled
            if use_fallback:
                result = await self.client.get_data_with_fallback(
                    data_series_code=code,
                    page=page,
                    page_size=page_size,
                    sort=sort_val,
                    time_period=tp_val,
                    unit=unit_val,
                    dimensions=dims_val,
                    footnotes=footnotes,
                )
            else:
                result = await self.client.get_data(
                    data_series_code=code,
                    page=page,
                    page_size=page_size,
                    sort=sort_val,
                    time_period=tp_val,
                    unit=unit_val,
                    dimensions=dims_val,
                    footnotes=footnotes,
                )
            
            logger.info(f"Retrieved {len(result.get('data', []))} data rows for {code}")
            return result
            
        except UNHCRNotFoundError:
            return {
                "error": "Not Found",
                "message": f"Indicator {code} not found or no data available",
                "code": code
            }
        except UNHCRDataUnavailableError as e:
            logger.warning(f"Data endpoint unavailable for {code}: {e}")
            return {
                "error": "Data Unavailable",
                "message": f"Data endpoint is temporarily unavailable for indicator {code}. Try using export_indicator_data instead.",
                "code": code,
                "suggestion": "Use export_indicator_data to get CSV data as a fallback"
            }
        except UNHCRBaseException as e:
            logger.error(f"Get indicator data failed: {e}")
            raise
    
    async def export_indicator_data(
        self,
        ctx: Context,
        code: str,
        max_rows: int = EXPORT_MAX_ROWS,
    ) -> str:
        """
        Export indicator data as CSV.

        The result is capped at ``max_rows`` data rows (default 250) so it stays
        usable as a tool result. When the dataset is larger the CSV is truncated
        and a trailing ``# truncated: ...`` comment reports how many rows were
        withheld. Pass ``max_rows=0`` for the complete dataset.

        Args:
            code: The indicator data series code
            max_rows: Maximum data rows to return; 0 returns everything

        Returns:
            CSV content as string
        """
        if max_rows < 0:
            raise UNHCRValidationError(
                f"max_rows must be 0 or greater, got {max_rows!r}"
            )

        try:
            if self.client is None:
                self.client = await get_client()

            csv_data = await self.client.get_data_export(code)
            if not isinstance(csv_data, str):
                csv_data = str(csv_data)

            if not max_rows:
                return csv_data

            limited, kept, total = _limit_csv_rows(csv_data, max_rows)
            if kept < total:
                limited += (
                    f"# truncated: returned {kept} of {total} data rows. "
                    "Use get_indicator_data for paginated access, or pass "
                    "max_rows=0 to export the complete dataset.\n"
                )
            return limited

        except UNHCRNotFoundError:
            return f"Indicator {code} not found"
        except UNHCRBaseException as e:
            logger.error(f"Export indicator data failed: {e}")
            raise
    
    async def query_indicator(
        self,
        ctx: Context,
        code: str,
        filters_json: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort: Optional[str] = None,
        use_fallback: bool = True,
    ) -> Dict[str, Any]:
        """
        Query indicator data with SDMX filters.
        
        This is a more advanced query method that uses SDMX 3.0 filter syntax.
        Multiple dimensions are ANDed; multiple values per dimension are ORed.
        
        Args:
            code: The indicator data series code
            filters_json: SDMX filters as a JSON object mapping dimension ->
                comma-separated values, e.g. '{"ref_area_adm0": "KEN,PAK"}'.
                Valid dimensions and values come from list_dimension_values;
                the API rejects values that do not exist for the indicator.
            page: Page number (1-indexed)
            page_size: Rows per page (max 100)
            sort: Sort fields
            use_fallback: Whether to use CSV export fallback when data endpoint fails
            
        Returns:
            Filtered data rows
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            parsed_filters = None
            if filters_json:
                try:
                    parsed_filters = json.loads(filters_json)
                except json.JSONDecodeError as e:
                    raise UNHCRValidationError(
                        f"Invalid filters_json (not valid JSON): {e}"
                    ) from e
                if not isinstance(parsed_filters, dict):
                    raise UNHCRValidationError(
                        "Invalid filters_json: must be a JSON object of "
                        "dimension -> value mappings"
                    )
            sort_val = sort

            # Use fallback method if enabled
            if use_fallback:
                result = await self.client.get_data_with_fallback(
                    data_series_code=code,
                    page=page,
                    page_size=page_size,
                    sort=sort_val,
                    c=parsed_filters,
                )
            else:
                result = await self.client.get_data(
                    data_series_code=code,
                    page=page,
                    page_size=page_size,
                    sort=sort_val,
                    c=parsed_filters,
                )
            
            return result
            
        except UNHCRNotFoundError:
            return {
                "error": "Not Found",
                "message": f"Indicator {code} not found",
                "code": code
            }
        except UNHCRDataUnavailableError as e:
            logger.warning(f"Data endpoint unavailable for {code}: {e}")
            return {
                "error": "Data Unavailable",
                "message": f"Data endpoint is temporarily unavailable for indicator {code}. Try using export_indicator_data instead.",
                "code": code,
                "suggestion": "Use export_indicator_data to get CSV data as a fallback"
            }
        except UNHCRBaseException as e:
            logger.error(f"Query indicator failed: {e}")
            raise
    
    # ==================== CONSTRAINTS TOOLS ====================
    
    async def get_indicator_constraints(self, ctx: Context, code: str) -> Dict[str, Any]:
        """
        Get available filter dimensions and valid values for an indicator.
        
        This returns the precomputed dimension constraints including:
        - Available dimensions and their metadata
        - Valid values for each dimension
        - Hierarchy information for geographic dimensions
        - Special values (_T for Total, _X for Unspecified)
        
        Args:
            code: The indicator data series code
            
        Returns:
            Dimension constraints with values
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self.client.get_constraints(code)
            return result
            
        except UNHCRNotFoundError:
            return {
                "error": "Not Found",
                "message": f"Indicator {code} not found",
                "code": code
            }
        except UNHCRBaseException as e:
            logger.error(f"Get indicator constraints failed: {e}")
            raise
    
    async def list_dimension_values(
        self,
        ctx: Context,
        code: str,
        dimension: str,
    ) -> List[Dict[str, Any]]:
        """
        List valid values for a specific dimension of an indicator.

        Dimension names are the snake_case keys the API uses, for example
        "ref_area_adm0", "pop_type", "age" or "setting". Matching is
        case-insensitive.

        Args:
            code: The indicator data series code
            dimension: The dimension name (e.g., "ref_area_adm0", "pop_type")

        Returns:
            List of valid values with labels and hierarchy information

        Raises:
            UNHCRValidationError: if the indicator has no such dimension; the
                message lists the valid ones rather than returning an empty
                list that looks like "no data".
        """
        if self.client is None:
            self.client = await get_client()

        result = await self.client.get_constraints(code)
        dimensions = result.get("data", {}).get("dimensions", [])

        wanted = str(dimension).strip().lower()
        for dim in dimensions:
            if str(dim.get("dimension", "")).lower() == wanted:
                return dim.get("values", [])

        available = sorted(
            str(dim.get("dimension")) for dim in dimensions if dim.get("dimension")
        )
        raise UNHCRValidationError(
            f"Unknown dimension {dimension!r} for indicator {code!r}. "
            f"Valid dimensions: {', '.join(available) or 'none reported'}."
        )
    
    # ==================== HEALTH & INFO TOOLS ====================
    
    async def health_check(self, ctx: Context, detail: Optional[str] = None) -> Dict[str, Any]:
        """
        Check the health status of the UNHCR API.
        
        Returns information about:
        - API service status
        - Database connectivity
        - Precomputed store state
        - Per-indicator detail (if requested)
        
        Args:
            detail: Pass 'indicators' for per-indicator detail
            
        Returns:
            Health status information
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self.client.get_health(detail=detail)
            return result
            
        except UNHCRBaseException as e:
            logger.error(f"Health check failed: {e}")
            return {
                "status": "error",
                "message": str(e),
                "api_available": False
            }
    
    async def get_api_info(self, ctx: Context) -> Dict[str, Any]:
        """
        Get information about the UNHCR API and this MCP server.
        
        Returns:
            API and server information
        """
        return {
            "server": {
                "name": settings.MCP_SERVER_NAME,
                "version": settings.MCP_SERVER_VERSION,
                "environment": settings.ENVIRONMENT,
            },
            "api": {
                "base_url": settings.get_api_base_url(),
                "version": settings.UNHCR_API_VERSION,
                "timeout": settings.API_TIMEOUT,
                "max_retries": settings.API_MAX_RETRIES,
            },
            "features": {
                "catalog_search": True,
                "indicator_metadata": True,
                "data_query": True,
                "csv_export": True,
                "constraints": True,
                "health_check": True,
            },
            "limits": {
                "rate_limit_requests": settings.RATE_LIMIT_REQUESTS,
                "rate_limit_period": settings.RATE_LIMIT_PERIOD,
                "max_page_size": settings.MAX_PAGE_SIZE,
            }
        }
    
    # ==================== RESOURCE TOOLS ====================
    
    async def get_catalog_resource(self, ctx: Context) -> str:
        """
        Get the catalog as a readable resource.
        
        Returns:
            JSON string of the catalog
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            result = await self.client.get_catalog(page_size=100)
            return json.dumps(result, indent=2)
            
        except UNHCRBaseException as e:
            logger.error(f"Get catalog resource failed: {e}")
            return json.dumps({"error": str(e)})
    
    async def get_indicator_resource(self, ctx: Context, code: str) -> str:
        """
        Get a specific indicator as a readable resource.
        
        Args:
            code: The indicator data series code
            
        Returns:
            JSON string of the indicator metadata and data
        """
        try:
            if self.client is None:
                self.client = await get_client()
            
            # Get metadata
            metadata = await self.client.get_metadata(code)
            
            # Get first page of data
            data = await self.client.get_data(code, page_size=10)
            
            result = {
                "metadata": metadata.get("data", {}),
                "data_sample": data.get("data", []),
                "total_rows": data.get("total", 0),
            }
            
            return json.dumps(result, indent=2)
            
        except UNHCRNotFoundError:
            return json.dumps({
                "error": "Not Found",
                "message": f"Indicator {code} not found"
            })
        except UNHCRDataUnavailableError as e:
            logger.warning(f"Data endpoint unavailable for {code}: {e}")
            return json.dumps({
                "error": "Data Unavailable",
                "message": f"Data endpoint is temporarily unavailable for indicator {code}. Try using export_indicator_data instead.",
                "suggestion": "Use export_indicator_data to get CSV data as a fallback"
            })
        except UNHCRBaseException as e:
            logger.error(f"Get indicator resource failed: {e}")
            return json.dumps({"error": str(e)})


# Global server instance
_server: Optional[UNHCRServer] = None


def get_server() -> UNHCRServer:
    """Get or create global server instance."""
    global _server
    if _server is None:
        _server = UNHCRServer()
    return _server


# Create the FastMCP app
app = get_server().create_app()
