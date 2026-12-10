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


class TestCatalogSnapshotPaging:
    """Bulk catalog tools must page at the API cap instead of asking for 1000."""

    @pytest.mark.asyncio
    async def test_list_datasets_pages_at_cap(self):
        server = UNHCRServer()
        pages = {
            1: {"data": [{"code": "A", "dataset": "POP"}], "pagination": {"total_pages": 2}},
            2: {"data": [{"code": "B", "dataset": "SUR"}], "pagination": {"total_pages": 2}},
        }
        client = MagicMock()
        client.get_catalog = AsyncMock(side_effect=lambda page, page_size: pages[page])
        server.client = client

        result = await server.list_datasets(ctx=None)

        assert result == ["POP", "SUR"]
        assert [c.kwargs["page_size"] for c in client.get_catalog.await_args_list] == [100, 100]
        assert [c.kwargs["page"] for c in client.get_catalog.await_args_list] == [1, 2]

    @pytest.mark.asyncio
    async def test_never_requests_oversized_page(self):
        """page_size above the upstream cap would return an error body, not data."""
        server = UNHCRServer()
        calls = []

        async def fake_get_catalog(page, page_size):
            calls.append(page_size)
            return {"data": [], "facets": [], "pagination": {"total_pages": 1}}

        client = MagicMock()
        client.get_catalog = AsyncMock(side_effect=fake_get_catalog)
        server.client = client

        for method in (
            server.list_datasets,
            server.list_topics,
            server.list_countries,
            server.list_regions,
        ):
            await method(ctx=None)

        assert calls, "expected at least one catalog request"
        assert all(size <= 100 for size in calls), calls

    @pytest.mark.asyncio
    async def test_facets_survive_snapshot(self):
        """Countries/regions come from facets, which must reach the tools intact."""
        server = UNHCRServer()
        client = MagicMock()
        client.get_catalog = AsyncMock(
            return_value={
                "data": [],
                "facets": [
                    {"key": "country", "values": [{"code": "SYR"}, {"code": "AFG"}]},
                    {"key": "region", "values": [{"code": "RBMENA"}]},
                ],
                "pagination": {"total_pages": 1},
            }
        )
        server.client = client

        assert await server.list_countries(ctx=None) == ["AFG", "SYR"]
        assert await server.list_regions(ctx=None) == ["RBMENA"]


class TestUpstream400Mapping:
    """A 400 from the upstream API must raise, not masquerade as empty data."""

    @pytest.mark.asyncio
    async def test_400_raises_validation_error(self):
        client = make_client()
        response = MagicMock()
        response.status = 400
        response.text = AsyncMock(
            return_value='{"error":{"message":"query.page_size: Input should be less than or equal to 100"}}'
        )
        response.headers = {"Content-Type": "application/json"}
        response.json = AsyncMock(return_value={"error": {"status": 400}})
        response.__aenter__ = AsyncMock(return_value=response)
        response.__aexit__ = AsyncMock(return_value=False)

        session = MagicMock()
        session.request = MagicMock(return_value=response)
        with patch.object(
            client, "_ensure_session", new_callable=AsyncMock, return_value=session
        ), patch.object(client, "_check_rate_limit", new_callable=AsyncMock):
            with pytest.raises(UNHCRValidationError) as exc:
                await client.get("catalog", params={"page_size": 1000})

        assert "page_size" in str(exc.value)


class TestExportRowCap:
    """export_indicator_data must stay LLM-sized unless the caller opts out."""

    @staticmethod
    def _csv(rows: int) -> str:
        body = "".join(f"{2000 + i},{i}\n" for i in range(rows))
        return "time_period,obs_value\n" + body

    @pytest.mark.asyncio
    async def test_default_cap_truncates_with_footer(self):
        server = UNHCRServer()
        client = MagicMock()
        client.get_data_export = AsyncMock(return_value=self._csv(300))
        server.client = client

        result = await server.export_indicator_data(ctx=None, code="TEST001")

        lines = result.rstrip("\n").split("\n")
        assert lines[0] == "time_period,obs_value"
        assert sum(1 for ln in lines if ln and not ln.startswith("#")) == 251  # header + 250
        assert "# truncated: returned 250 of 300 data rows" in result
        assert "max_rows=0" in result

    @pytest.mark.asyncio
    async def test_zero_returns_complete_dataset(self):
        server = UNHCRServer()
        full = self._csv(300)
        client = MagicMock()
        client.get_data_export = AsyncMock(return_value=full)
        server.client = client

        assert await server.export_indicator_data(ctx=None, code="TEST001", max_rows=0) == full

    @pytest.mark.asyncio
    async def test_small_dataset_has_no_footer(self):
        server = UNHCRServer()
        client = MagicMock()
        client.get_data_export = AsyncMock(return_value=self._csv(3))
        server.client = client

        result = await server.export_indicator_data(ctx=None, code="TEST001")

        assert "# truncated" not in result
        assert sum(1 for ln in result.rstrip("\n").split("\n") if ln) == 4

    @pytest.mark.asyncio
    async def test_negative_max_rows_rejected(self):
        server = UNHCRServer()
        with pytest.raises(UNHCRValidationError):
            await server.export_indicator_data(ctx=None, code="TEST001", max_rows=-1)

    def test_quoted_newlines_survive_truncation(self):
        from unhcr_rdf_mcp.server import _limit_csv_rows

        text = 'label,value\n"line one\nline two",1\nplain,2\n'
        limited, kept, total = _limit_csv_rows(text, 1)

        assert (kept, total) == (1, 2)
        assert '"line one\nline two",1' in limited


class TestListDimensionValues:
    """Dimension lookups must not fail silently."""

    CONSTRAINTS = {
        "data": {
            "dimensions": [
                {"dimension": "pop_type", "values": [{"code": "REF"}]},
                {"dimension": "ref_area_adm0", "values": [{"code": "SYR"}]},
            ]
        }
    }

    @staticmethod
    def _server() -> UNHCRServer:
        server = UNHCRServer()
        client = MagicMock()
        client.get_constraints = AsyncMock(return_value=TestListDimensionValues.CONSTRAINTS)
        server.client = client
        return server

    @pytest.mark.asyncio
    async def test_matches_case_insensitively(self):
        server = self._server()

        assert await server.list_dimension_values(
            ctx=None, code="AcuteMalnutrition", dimension="REF_AREA_ADM0"
        ) == [{"code": "SYR"}]
        assert await server.list_dimension_values(
            ctx=None, code="AcuteMalnutrition", dimension="Pop_Type"
        ) == [{"code": "REF"}]

    @pytest.mark.asyncio
    async def test_unknown_dimension_names_the_valid_ones(self):
        server = self._server()

        with pytest.raises(UNHCRValidationError) as exc:
            await server.list_dimension_values(
                ctx=None, code="AcuteMalnutrition", dimension="ref_area"
            )

        message = str(exc.value)
        assert "ref_area" in message
        assert "pop_type" in message and "ref_area_adm0" in message

    @pytest.mark.asyncio
    async def test_missing_indicator_propagates(self):
        server = UNHCRServer()
        client = MagicMock()
        client.get_constraints = AsyncMock(side_effect=UNHCRNotFoundError("nope", status_code=404))
        server.client = client

        with pytest.raises(UNHCRNotFoundError):
            await server.list_dimension_values(
                ctx=None, code="NoSuchIndicator", dimension="pop_type"
            )
