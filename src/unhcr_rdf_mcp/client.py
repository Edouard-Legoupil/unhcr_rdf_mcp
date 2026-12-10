"""
HTTP client for UNHCR Refugee Data Portal API.

Provides a robust, retry-enabled client for making requests to the UNHCR API
with proper error handling, rate limiting, and caching.
"""

import asyncio
import json
import logging
import csv
import re
from io import StringIO
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlencode, urljoin

import aiohttp
from aiohttp import ClientSession, ClientTimeout, TCPConnector
from tenacity import (
    AsyncRetrying,
    RetryError,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from .config import settings
from .exceptions import (
    UNHCRAPIError,
    UNHCRRateLimitError,
    UNHCRTimeoutError,
    UNHCRNotFoundError,
    UNHCRValidationError,
    UNHCRServerError,
    UNHCRDataUnavailableError,
)

logger = logging.getLogger(__name__)

# Safe pattern for indicator codes interpolated into URL paths.
_CODE_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
# Sane upper bound for page sizes across the public API.
MAX_PAGE_SIZE_LIMIT = 1000


def _validate_code(code: str) -> str:
    """Validate an indicator code before it is interpolated into a URL path."""
    if not isinstance(code, str) or not _CODE_PATTERN.match(code):
        raise UNHCRValidationError(
            f"Invalid indicator code: {code!r}. "
            "Codes may only contain letters, digits, dots, underscores and dashes."
        )
    return code


class UNHCRClient:
    """Async HTTP client for UNHCR Refugee Data Portal API."""
    
    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: int = 30,
        max_retries: int = 3,
        api_key: Optional[str] = None,
    ):
        """
        Initialize the UNHCR client.
        
        Args:
            base_url: Base URL for the API (defaults to settings)
            timeout: Request timeout in seconds
            max_retries: Maximum number of retry attempts
            api_key: Optional API key for authentication
        """
        self.base_url = base_url or settings.get_api_base_url()
        self.timeout = ClientTimeout(total=timeout)
        self.max_retries = max_retries
        self.api_key = api_key or settings.API_KEY
        self.require_api_key = settings.REQUIRE_API_KEY
        
        # Store connector settings for lazy creation
        self._connector_settings = {
            "limit": settings.HTTP_MAX_CONNECTIONS,
            "limit_per_host": settings.HTTP_POOL_SIZE,
            "keepalive_timeout": 30 if settings.HTTP_KEEP_ALIVE else None,
        }
        
        self.session: Optional[ClientSession] = None
        self._connector: Optional[TCPConnector] = None
        
        # Rate limiting state
        self._last_request_time: float = 0
        self._request_count: int = 0
        
    async def __aenter__(self) -> "UNHCRClient":
        """Async context manager entry."""
        await self._ensure_session()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        await self.close()
    
    async def _ensure_session(self) -> ClientSession:
        """Ensure we have an active session."""
        if self.session is None or self.session.closed:
            # Create connector lazily to avoid async context issues in __init__
            if self._connector is None:
                self._connector = TCPConnector(
                    limit=self._connector_settings["limit"],
                    limit_per_host=self._connector_settings["limit_per_host"],
                    keepalive_timeout=self._connector_settings["keepalive_timeout"],
                )
            self.session = ClientSession(
                base_url=self.base_url,
                timeout=self.timeout,
                connector=self._connector,
                headers=self._get_default_headers(),
            )
        return self.session
    
    def _get_default_headers(self) -> Dict[str, str]:
        """Get default headers for requests."""
        headers = {
            "Accept": "application/json",
            "User-Agent": f"unhcr-mcp-server/{settings.MCP_SERVER_VERSION}",
            "Content-Type": "application/json",
        }
        
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
            
        return headers
    
    async def close(self) -> None:
        """Close the client session and connector."""
        if self.session and not self.session.closed:
            await self.session.close()
        self.session = None
        if self._connector is not None and not self._connector.closed:
            await self._connector.close()
        self._connector = None
    
    @staticmethod
    def _validate_pagination(page: int, page_size: int) -> tuple:
        """Validate page/page_size parameters, raising UNHCRValidationError."""
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise UNHCRValidationError(f"page must be an integer >= 1, got {page!r}")
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or page_size < 1
            or page_size > MAX_PAGE_SIZE_LIMIT
        ):
            raise UNHCRValidationError(
                f"page_size must be an integer between 1 and {MAX_PAGE_SIZE_LIMIT}, "
                f"got {page_size!r}"
            )
        return page, page_size

    async def _check_rate_limit(self) -> None:
        """Check and enforce rate limiting."""
        import time
        
        current_time = time.time()
        
        # Reset counter if period has passed
        if current_time - self._last_request_time > settings.RATE_LIMIT_PERIOD:
            self._request_count = 0
            self._last_request_time = current_time
        
        # Check if we've exceeded the limit
        if self._request_count >= settings.RATE_LIMIT_REQUESTS:
            wait_time = settings.RATE_LIMIT_PERIOD - (current_time - self._last_request_time)
            if wait_time > 0:
                logger.warning(f"Rate limit reached, waiting {wait_time:.2f}s")
                await asyncio.sleep(wait_time)
                self._request_count = 0
                self._last_request_time = time.time()
        
        self._request_count += 1
    
    async def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Make an HTTP request with retry logic.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            params: Query parameters
            data: Form data
            json_data: JSON data
            headers: Additional headers
            
        Returns:
            Parsed JSON response
            
        Raises:
            UNHCRAPIError: For API errors
            UNHCRTimeoutError: For timeout errors
            UNHCRRateLimitError: For rate limit errors
        """
        import time

        # Fail fast when an API key is required but none is configured.
        if self.require_api_key and not self.api_key:
            raise UNHCRAPIError("API key required but not configured")

        url = urljoin(self.base_url, endpoint)
        
        # Merge headers
        request_headers = {**self._get_default_headers()}
        if headers:
            request_headers.update(headers)
        
        # Build retry strategy. Retry transient transport failures as well as
        # the custom exceptions raised for rate limits, server errors and timeouts.
        retry_strategy = AsyncRetrying(
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            retry=retry_if_exception_type((
                aiohttp.ClientError,
                asyncio.TimeoutError,
                UNHCRRateLimitError,
                UNHCRServerError,
                UNHCRTimeoutError,
            )),
            reraise=True,
        )
        
        try:
            # Rate limiting
            await self._check_rate_limit()
            
            async def make_request():
                session = await self._ensure_session()
                
                logger.debug(f"Making {method} request to {url}")
                
                try:
                    async with session.request(
                        method=method,
                        url=url,
                        params=params,
                        data=data,
                        json=json_data,
                        headers=request_headers,
                    ) as response:
                        # Check for rate limiting
                        if response.status == 429:
                            raise UNHCRRateLimitError(
                                f"Rate limit exceeded: {await response.text()}"
                            )
                        
                        # Check for authentication errors
                        if response.status == 401:
                            raise UNHCRAPIError(
                                "Authentication failed. Check your API key.",
                                status_code=401,
                            )
                        
                        # Check for not found
                        if response.status == 404:
                            raise UNHCRNotFoundError(
                                f"Resource not found: {url}",
                                status_code=404,
                            )
                        
                        # Check for rejected parameters. The upstream API
                        # returns 400 with an error body; parsing that as a
                        # success payload would surface as silent empty results.
                        if response.status == 400:
                            error_text = await response.text()
                            raise UNHCRValidationError(
                                f"API rejected the request: {error_text}",
                                status_code=400,
                            )

                        # Check for validation errors
                        if response.status == 422:
                            error_data = await response.json()
                            raise UNHCRValidationError(
                                f"Validation error: {json.dumps(error_data, indent=2)}",
                                status_code=422,
                                details=error_data,
                            )
                        
                        # Check for server errors
                        if response.status >= 500:
                            error_text = await response.text()
                            # Special handling for data endpoints that might be temporarily unavailable
                            if "/data/" in url and "INTERNAL_ERROR" in error_text:
                                raise UNHCRDataUnavailableError(
                                    f"Data endpoint temporarily unavailable: {error_text}",
                                    status_code=response.status,
                                )
                            raise UNHCRServerError(
                                f"Server error {response.status}: {error_text}",
                                status_code=response.status,
                            )
                        
                        # Parse response
                        if response.status == 204:
                            return {}
                        
                        content_type = response.headers.get("Content-Type", "")
                        if "application/json" in content_type:
                            return await response.json()
                        elif "text/csv" in content_type:
                            return {"data": await response.text()}
                        else:
                            return {"data": await response.text()}
                        
                except asyncio.TimeoutError as e:
                    raise UNHCRTimeoutError(f"Request timeout: {e}")
                    
            # Execute with retry. reraise=True makes the final attempt's
            # exception propagate directly; RetryError is only a safety net.
            try:
                result = await retry_strategy(make_request)
                return result
            except RetryError as e:
                last_exc = e.last_attempt.exception() if e.last_attempt else None
                if last_exc is not None:
                    raise last_exc
                raise UNHCRTimeoutError(f"Request failed after retries: {e}") from e
                
        except aiohttp.ClientError as e:
            raise UNHCRAPIError(f"HTTP client error: {e}")
    
    async def get(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Make a GET request."""
        return await self._make_request("GET", endpoint, params=params, headers=headers)
    
    async def post(
        self,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Make a POST request."""
        return await self._make_request(
            "POST", endpoint, data=data, json_data=json_data, headers=headers
        )
    
    # Convenience methods for UNHCR API endpoints
    async def get_catalog(
        self,
        q: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        dataset: Optional[str] = None,
        topic: Optional[str] = None,
        country: Optional[str] = None,
        region: Optional[str] = None,
        pop_type: Optional[str] = None,
        framework: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Get catalog of indicators."""
        page, page_size = self._validate_pagination(page, page_size)
        params = {
            "type": "data_series",
            "page": page,
            "page_size": page_size,
        }
        
        if q:
            params["q"] = q
        if dataset:
            params["dataset"] = dataset
        if topic:
            params["topic"] = topic
        if country:
            params["country"] = country
        if region:
            params["region"] = region
        if pop_type:
            params["pop_type"] = pop_type
        if framework:
            params["framework"] = framework
        
        return await self.get("catalog", params=params)
    
    async def get_metadata(self, data_series_code: str) -> Dict[str, Any]:
        """Get metadata for a specific indicator."""
        return await self.get(f"metadata/{_validate_code(data_series_code)}")
    
    async def get_metadata_export(self, data_series_code: str, format: str = "csv") -> str:
        """Export metadata as CSV."""
        result = await self.get(
            f"metadata/export/{_validate_code(data_series_code)}", params={"format": format}
        )
        return result.get("data", "")
    
    async def get_data(
        self,
        data_series_code: str,
        page: int = 1,
        page_size: int = 20,
        sort: Optional[str] = None,
        time_period: Optional[str] = None,
        unit: Optional[str] = None,
        dimensions: Optional[str] = None,
        footnotes: bool = False,
        c: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Get data for a specific indicator."""
        page, page_size = self._validate_pagination(page, page_size)
        params: Dict[str, Any] = {
            "page": page,
            "page_size": page_size,
            "footnotes": str(footnotes).lower(),
            # API requires dimensions parameter to be set to 'default' or 'required'
            "dimensions": dimensions or "default",
        }
        
        if sort:
            params["sort"] = sort
        if time_period:
            params["time_period"] = time_period
        if unit:
            params["unit"] = unit
        if c:
            # Convert dict to SDMX format
            for key, value in c.items():
                params[f"c[{key}]"] = value
        
        return await self.get(f"data/{_validate_code(data_series_code)}", params=params)
    
    async def get_data_export(self, data_series_code: str) -> str:
        """Export data as CSV."""
        result = await self.get(f"data/export/{_validate_code(data_series_code)}")
        return result.get("data", "")
    
    def _parse_csv_to_dicts(
        self, csv_data: str, limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Parse CSV data into a list of dictionaries.

        Parses the complete CSV so callers can paginate correctly.
        ``limit`` caps the number of returned rows (None = all rows).
        """
        if not csv_data or not csv_data.strip():
            return []
        
        try:
            # Use StringIO to read CSV data
            csv_file = StringIO(csv_data)
            reader = csv.DictReader(csv_file)
            
            rows = []
            for i, row in enumerate(reader):
                if limit is not None and i >= limit:
                    break
                # Convert empty strings to None for cleaner output
                clean_row = {k: v if v != '' else None for k, v in row.items()}
                rows.append(clean_row)
            
            return rows
        except Exception as e:
            logger.warning(f"Failed to parse CSV data: {e}")
            return []
    
    async def get_data_with_fallback(
        self,
        data_series_code: str,
        page: int = 1,
        page_size: int = 20,
        sort: Optional[str] = None,
        time_period: Optional[str] = None,
        unit: Optional[str] = None,
        dimensions: Optional[str] = None,
        footnotes: bool = False,
        c: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Get data for a specific indicator with fallback to CSV export.
        
        This method first tries the standard data endpoint, and if it fails
        with a server error, it falls back to the export endpoint and parses
        the CSV data into a structured format.
        """
        page, page_size = self._validate_pagination(page, page_size)
        code = _validate_code(data_series_code)
        try:
            # Try the standard data endpoint first
            return await self.get_data(
                data_series_code=code,
                page=page,
                page_size=page_size,
                sort=sort,
                time_period=time_period,
                unit=unit,
                dimensions=dimensions,
                footnotes=footnotes,
                c=c,
            )
        except UNHCRDataUnavailableError:
            # The CSV export contains ALL rows, so client-side pagination is
            # exact for any page. Sorting and filters (sort/time_period/unit/c)
            # cannot be applied to the export — refuse those rather than
            # silently returning rows that ignore the caller's parameters.
            if any([sort, time_period, unit, c]):
                raise UNHCRDataUnavailableError(
                    f"Data endpoint unavailable for {code} and CSV fallback does not "
                    "support sort/time_period/unit/c filters. "
                    "Retry without filters or use the CSV export directly."
                )
            # Fall back to CSV export (page 1, no filters only)
            logger.info(f"Falling back to CSV export for {code}")
            try:
                csv_data = await self.get_data_export(code)
                if csv_data:
                    # Parse the full CSV so totals and pagination are correct
                    all_rows = self._parse_csv_to_dicts(csv_data)
                    total_rows = len(all_rows)
                    rows = all_rows[(page - 1) * page_size : page * page_size]
                    return {
                        "query": {
                            "data_series_code": code,
                            "page": page,
                            "page_size": page_size,
                            "fallback": True,
                            "source": "csv_export"
                        },
                        "data": rows,
                        "total": total_rows,
                        "pagination": {
                            "page": page,
                            "page_size": page_size,
                            "total_rows": total_rows,
                            "total_pages": max(1, -(-total_rows // page_size)),
                        },
                        "fallback_used": True,
                        "warning": "Data retrieved from CSV export as fallback. "
                                   "Sorting and filters were not applied."
                    }
                else:
                    return {
                        "query": {"data_series_code": code},
                        "data": [],
                        "total": 0,
                        "error": "No data available",
                        "fallback_used": True
                    }
            except Exception as e:
                logger.error(f"Fallback to CSV export failed for {code}: {e}")
                return {
                    "query": {"data_series_code": code},
                    "data": [],
                    "total": 0,
                    "error": f"Data endpoint and fallback both failed: {e}",
                    "fallback_used": True,
                    "fallback_failed": True
                }
    
    async def get_catalog_item(self, code: str) -> Dict[str, Any]:
        """
        Look up a single catalog item by exact code.
        
        The upstream API has no catalog/{code} endpoint, so this searches the
        catalog with q=<code> and returns the exact match, or
        {"data": None, "found": False} when no item matches.
        """
        code = _validate_code(code)
        result = await self.get_catalog(q=code, page=1, page_size=100)
        for item in result.get("data", []):
            if item.get("code") == code:
                return {"data": item, "found": True, "code": code}
        return {"data": None, "found": False, "code": code}
    
    async def get_constraints(self, data_series_code: str) -> Dict[str, Any]:
        """Get available constraints for an indicator."""
        return await self.get(f"constraints/{_validate_code(data_series_code)}")
    
    async def get_health(self, detail: Optional[str] = None) -> Dict[str, Any]:
        """Get health status of the API."""
        params = {}
        if detail:
            params["detail"] = detail
        return await self.get("health", params=params)


# Global client instance
_client: Optional[UNHCRClient] = None


async def get_client() -> UNHCRClient:
    """Get or create global client instance."""
    global _client
    if _client is None:
        _client = UNHCRClient()
    return _client


async def close_client() -> None:
    """Close global client instance."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None
