"""
Tests for the security/correctness fixes in UNHCRClient and UNHCRServer:

- CSV fallback pagination correctness and refusal with filters
- invalid filters_json raising UNHCRValidationError
- retry coverage for the custom exceptions (not wrapped into UNHCRTimeoutError)
- page/page_size validation
- exact-code catalog lookup
- API key enforcement and path interpolation validation
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from tenacity import wait_none

from unhcr_rdf_mcp.client import UNHCRClient
from unhcr_rdf_mcp.server import UNHCRServer
from unhcr_rdf_mcp.exceptions import (
    UNHCRAPIError,
    UNHCRDataUnavailableError,
    UNHCRNotFoundError,
    UNHCRRateLimitError,
    UNHCRServerError,
    UNHCRTimeoutError,
    UNHCRValidationError,
)

CSV_DATA = (
    "time_period,obs_value\n"
    "2020,1\n"
    "2021,2\n"
    "2022,3\n"
    "2023,4\n"
    "2024,5\n"
)


def make_client(**kwargs) -> UNHCRClient:
    kwargs.setdefault("timeout", 10)
    kwargs.setdefault("max_retries", 3)
    return UNHCRClient(**kwargs)


class TestCSVFallback:
    """CSV fallback must paginate correctly and refuse unsupported filters."""

    @pytest.mark.asyncio
    async def test_fallback_page1_correct_totals_and_warning(self):
        client = make_client()
        with patch.object(
            client, "get_data", new_callable=AsyncMock, side_effect=UNHCRDataUnavailableError("down")
        ), patch.object(
            client, "get_data_export", new_callable=AsyncMock, return_value=CSV_DATA
        ) as export:
            result = await client.get_data_with_fallback("TEST001", page=1, page_size=2)

        assert export.await_count == 1
        assert result["data"] == [
            {"time_period": "2020", "obs_value": "1"},
            {"time_period": "2021", "obs_value": "2"},
        ]
        assert result["total"] == 5
        assert result["pagination"]["total_rows"] == 5
        assert result["pagination"]["total_pages"] == 3
        assert "warning" in result

    @pytest.mark.asyncio
    async def test_fallback_page2_slices_correctly_without_warning(self):
        client = make_client()
        with patch.object(
            client, "get_data", new_callable=AsyncMock, side_effect=UNHCRDataUnavailableError("down")
        ), patch.object(
            client, "get_data_export", new_callable=AsyncMock, return_value=CSV_DATA
        ):
            result = await client.get_data_with_fallback("TEST001", page=2, page_size=2)

        assert result["data"] == [
            {"time_period": "2022", "obs_value": "3"},
            {"time_period": "2023", "obs_value": "4"},
        ]
        assert result["total"] == 5
        assert result["pagination"]["total_pages"] == 3
        # The fallback flag must be set so consumers know filters were not applied
        assert result["fallback_used"] is True

    @pytest.mark.asyncio
    async def test_fallback_last_page_slice(self):
        client = make_client()
        with patch.object(
            client, "get_data", new_callable=AsyncMock, side_effect=UNHCRDataUnavailableError("down")
        ), patch.object(
            client, "get_data_export", new_callable=AsyncMock, return_value=CSV_DATA
        ):
            result = await client.get_data_with_fallback("TEST001", page=3, page_size=2)

        assert result["data"] == [{"time_period": "2024", "obs_value": "5"}]
        assert result["total"] == 5

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"sort": "obs_value:desc"},
            {"time_period": "ge:2020"},
            {"unit": "IND.1.TOT"},
            {"c": {"REF_AREA_ADM0": "SYR"}},
        ],
    )
    async def test_fallback_refuses_filters(self, kwargs):
        """Fallback must raise when filters are requested (CSV cannot apply them).

        Pagination alone is supported: the CSV export contains all rows and
        slicing is exact (covered by the page 2/3 tests above).
        """
        client = make_client()
        with patch.object(
            client, "get_data", new_callable=AsyncMock, side_effect=UNHCRDataUnavailableError("down")
        ), patch.object(
            client, "get_data_export", new_callable=AsyncMock, return_value=CSV_DATA
        ) as export:
            with pytest.raises(UNHCRDataUnavailableError) as exc_info:
                await client.get_data_with_fallback("TEST001", **kwargs)

        assert "CSV fallback" in str(exc_info.value)
        export.assert_not_awaited()


class TestFiltersJSONValidation:
    """query_indicator must surface invalid filters_json instead of ignoring it."""

    def _server_with_client(self):
        server = UNHCRServer()
        server.client = MagicMock()
        return server

    @pytest.mark.asyncio
    async def test_invalid_json_raises(self):
        server = self._server_with_client()
        with pytest.raises(UNHCRValidationError):
            await server.query_indicator(ctx=None, code="TEST001", filters_json="{not json")

        server.client.get_data_with_fallback.assert_not_called()

    @pytest.mark.asyncio
    async def test_non_dict_json_raises(self):
        server = self._server_with_client()
        with pytest.raises(UNHCRValidationError):
            await server.query_indicator(ctx=None, code="TEST001", filters_json='["REF_AREA_ADM0"]')

        server.client.get_data_with_fallback.assert_not_called()

    @pytest.mark.asyncio
    async def test_valid_json_passes_filters(self):
        server = self._server_with_client()
        mock = AsyncMock(return_value={"data": []})
        server.client.get_data_with_fallback = mock
        await server.query_indicator(
            ctx=None, code="TEST001", filters_json='{"REF_AREA_ADM0": "SYR"}'
        )
        assert mock.await_count == 1
        assert mock.await_args.kwargs["c"] == {"REF_AREA_ADM0": "SYR"}


class _FakeResponse:
    """Minimal async context manager mimicking an aiohttp response."""

    def __init__(self, status, body=""):
        self.status = status
        self._body = body
        self.headers = {"Content-Type": "application/json"}

    async def text(self):
        return self._body

    async def json(self):
        return {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeSession:
    """Session stub whose request() returns queued responses and counts calls."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def request(self, **kwargs):
        self.calls += 1
        return self._responses[min(self.calls, len(self._responses)) - 1]


def _patch_retry_wait():
    """Replace the exponential wait with no wait so tests run instantly."""
    return patch(
        "unhcr_rdf_mcp.client.wait_exponential",
        side_effect=lambda **kwargs: wait_none(),
    )


class TestRetryBehavior:
    """Custom exceptions must be retried and their types preserved."""

    @pytest.mark.asyncio
    async def test_server_error_retried_and_type_preserved(self):
        client = make_client(max_retries=3)
        fake = _FakeSession([_FakeResponse(500, "boom") for _ in range(3)])
        with _patch_retry_wait(), patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=fake
        ):
            with pytest.raises(UNHCRServerError):
                await client.get("catalog")
        assert fake.calls == 3

    @pytest.mark.asyncio
    async def test_rate_limit_retried_and_type_preserved(self):
        client = make_client(max_retries=3)
        fake = _FakeSession([_FakeResponse(429, "slow down") for _ in range(3)])
        with _patch_retry_wait(), patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=fake
        ):
            with pytest.raises(UNHCRRateLimitError):
                await client.get("catalog")
        assert fake.calls == 3

    @pytest.mark.asyncio
    async def test_timeout_error_retried(self):
        client = make_client(max_retries=3)
        fake = _FakeSession([])
        fake.request = MagicMock(side_effect=asyncio.TimeoutError("t"))
        with _patch_retry_wait(), patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=fake
        ):
            with pytest.raises(UNHCRTimeoutError):
                await client.get("catalog")
        assert fake.request.call_count == 3

    @pytest.mark.asyncio
    async def test_not_found_not_retried(self):
        client = make_client(max_retries=3)
        fake = _FakeSession([_FakeResponse(404, "nope")])
        with _patch_retry_wait(), patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=fake
        ):
            with pytest.raises(UNHCRNotFoundError):
                await client.get("metadata/TEST001")
        assert fake.calls == 1

    @pytest.mark.asyncio
    async def test_api_key_enforced_when_required(self):
        client = make_client()
        client.require_api_key = True
        client.api_key = None
        with pytest.raises(UNHCRAPIError) as exc_info:
            await client.get("health")
        assert "API key required" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_api_key_present_allows_request(self):
        client = make_client(api_key="secret")
        client.require_api_key = True
        fake = _FakeSession([_FakeResponse(200)])
        with _patch_retry_wait(), patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=fake
        ):
            # 200 with JSON content type returns parsed JSON body
            result = await client.get("health")
        assert result == {}


class TestPaginationValidation:
    """page/page_size must be validated in the public methods."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method, kwargs",
        [
            ("get_catalog", {"page": 0}),
            ("get_catalog", {"page_size": 0}),
            ("get_catalog", {"page_size": 1001}),
            ("get_catalog", {"page": "1"}),
            ("get_data", {"data_series_code": "TEST001", "page": -1}),
            ("get_data", {"data_series_code": "TEST001", "page_size": 1001}),
            ("get_data_with_fallback", {"data_series_code": "TEST001", "page_size": 5000}),
            ("get_data_with_fallback", {"data_series_code": "TEST001", "page": 0}),
        ],
    )
    async def test_invalid_pagination_raises(self, method, kwargs):
        client = make_client()
        with pytest.raises(UNHCRValidationError):
            await getattr(client, method)(**kwargs)

    @pytest.mark.asyncio
    async def test_valid_pagination_passes_through(self):
        client = make_client()
        with patch.object(client, "get", new_callable=AsyncMock, return_value={"data": []}):
            await client.get_catalog(page=5, page_size=1000)
            await client.get_data("TEST001", page=1, page_size=1000)


class TestCodeValidation:
    """Indicator codes must be validated before URL path interpolation."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method, args",
        [
            ("get_metadata", ("bad code",)),
            ("get_metadata_export", ("bad code",)),
            ("get_data_export", ("bad/code",)),
            ("get_constraints", ("../etc",)),
            ("get_catalog_item", ("bad?code",)),
            ("get_data_with_fallback", ("bad code",)),
        ],
    )
    async def test_invalid_code_raises_before_request(self, method, args):
        client = make_client()
        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            with pytest.raises(UNHCRValidationError):
                await getattr(client, method)(*args)
        mock_get.assert_not_awaited()


class TestExactCodeLookup:
    """get_catalog_item must match the exact code, not just the first row."""

    @pytest.mark.asyncio
    async def test_exact_match_not_first_row(self):
        client = make_client()
        catalog = {
            "data": [
                {"code": "AcuteMalnutritionOther"},
                {"code": "AcuteMalnutrition", "label_short": "GAM"},
            ]
        }
        with patch.object(client, "get_catalog", new_callable=AsyncMock, return_value=catalog) as gc:
            result = await client.get_catalog_item("AcuteMalnutrition")

        assert result["found"] is True
        assert result["data"]["code"] == "AcuteMalnutrition"
        gc.assert_awaited_once_with(q="AcuteMalnutrition", page=1, page_size=100)

    @pytest.mark.asyncio
    async def test_no_match_returns_found_false(self):
        client = make_client()
        catalog = {"data": [{"code": "Other"}]}
        with patch.object(client, "get_catalog", new_callable=AsyncMock, return_value=catalog):
            result = await client.get_catalog_item("AcuteMalnutrition")

        assert result["found"] is False
        assert result["data"] is None

    @pytest.mark.asyncio
    async def test_partial_match_only_is_a_miss(self):
        """A fuzzy hit that is not an exact code match must not be returned."""
        client = make_client()
        catalog = {"data": [{"code": "AcuteMalnutritionXYZ"}]}
        with patch.object(client, "get_catalog", new_callable=AsyncMock, return_value=catalog):
            result = await client.get_catalog_item("AcuteMalnutrition")

        assert result["found"] is False
