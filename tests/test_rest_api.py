"""
Tests for the pure REST bridge helpers (no azure.functions dependency).
"""

import pytest

from unhcr_rdf_mcp.azure.rest_api import (
    ALLOWED_ORIGINS,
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
from unhcr_rdf_mcp.exceptions import UNHCRValidationError


class TestOriginAllowList:
    """Test explicit origin allow-listing."""

    def test_wildcard_not_in_allow_list(self):
        """A bare '*' must never be an allowed origin."""
        assert "*" not in ALLOWED_ORIGINS

    @pytest.mark.parametrize(
        "origin",
        [
            "https://copilotstudio.microsoft.com",
            "https://sub.copilotstudio.microsoft.com",
            "https://copilot.microsoft.com",
            "https://m365.cloud.microsoft",
            "https://claude.ai",
            "http://localhost",
            "http://localhost:8000",
            "http://127.0.0.1:7071",
        ],
    )
    def test_allowed_origins(self, origin):
        assert origin_allowed(origin) is True

    @pytest.mark.parametrize(
        "origin",
        [
            None,
            "",
            "https://evil.example.com",
            "http://localhost.evil.example.com",
            "https://copilotstudio.microsoft.com.evil.example.com",
            "*",
        ],
    )
    def test_denied_origins(self, origin):
        assert origin_allowed(origin) is False


class TestCodeValidation:
    """Test indicator code validation before path interpolation."""

    @pytest.mark.parametrize("code", ["AcuteMalnutrition", "SSDs004467", "a.b-c_d"])
    def test_valid_codes(self, code):
        assert validate_code(code) == code

    @pytest.mark.parametrize(
        "code",
        [
            None,
            123,
            "",
            "bad code",
            "bad/code",
            "..%2F..%2Fetc",
            "code?query=1",
            "code#frag",
        ],
    )
    def test_invalid_codes(self, code):
        with pytest.raises(UNHCRValidationError):
            validate_code(code)


class TestParamParsing:
    """Test query parameter coercion."""

    def test_parse_int_defaults(self):
        assert parse_int_param(None, "page", 1) == 1
        assert parse_int_param("", "page", 1) == 1
        assert parse_int_param("3", "page", 1) == 3

    def test_parse_int_invalid(self):
        with pytest.raises(UNHCRValidationError):
            parse_int_param("abc", "page", 1)
        with pytest.raises(UNHCRValidationError):
            parse_int_param("1.5", "page", 1)

    def test_parse_int_range(self):
        with pytest.raises(UNHCRValidationError):
            parse_int_param("0", "page", 1)
        with pytest.raises(UNHCRValidationError):
            parse_int_param("-2", "page", 1)
        with pytest.raises(UNHCRValidationError):
            parse_int_param("1001", "page_size", 20, maximum=1000)
        assert parse_int_param("1000", "page_size", 20, maximum=1000) == 1000

    def test_parse_bool(self):
        assert parse_bool_param(None, "footnotes", False) is False
        assert parse_bool_param("true", "footnotes", False) is True
        assert parse_bool_param("FALSE", "footnotes", True) is False
        assert parse_bool_param("1", "footnotes", False) is True
        with pytest.raises(UNHCRValidationError):
            parse_bool_param("maybe", "footnotes", False)


class TestResponseShaping:
    """Test gateway-contract response normalization."""

    def test_shape_catalog_with_pagination_key(self):
        """Upstream catalog reports totals under the 'pagination' key."""
        result = {
            "data": [{"code": "A"}, {"code": "B"}],
            "pagination": {"page": 1, "page_size": 20, "total_rows": 23},
        }
        shaped = shape_catalog(result, 1, 20)
        assert shaped == {"data": result["data"], "total": 23, "page": 1, "page_size": 20}

    def test_shape_catalog_with_total_key(self):
        result = {"data": [{"code": "A"}], "total": 7}
        shaped = shape_catalog(result, 2, 50)
        assert shaped == {"data": result["data"], "total": 7, "page": 2, "page_size": 50}

    def test_shape_catalog_missing_everything(self):
        shaped = shape_catalog({}, 1, 20)
        assert shaped == {"data": [], "total": 0, "page": 1, "page_size": 20}

    def test_shape_data(self):
        result = {
            "data": [{"time_period": "2023"}],
            "pagination": {"total_rows": 150},
        }
        shaped = shape_data(result)
        assert shaped == {"data": result["data"], "total": 150}

    def test_shape_metadata(self):
        shaped = shape_metadata({"data": {"code": "X"}}, "X")
        assert shaped == {"data": {"code": "X"}, "code": "X"}

    def test_shape_constraints(self):
        shaped = shape_constraints({"data": {"dimensions": []}}, "X")
        assert shaped == {"data": {"dimensions": []}, "code": "X"}

    def test_shape_catalog_item_hit(self):
        shaped = shape_catalog_item({"data": {"code": "X"}, "found": True}, "X")
        assert shaped == {"data": {"code": "X"}, "found": True, "code": "X"}

    def test_shape_catalog_item_miss(self):
        shaped = shape_catalog_item({"data": None, "found": False}, "X")
        assert shaped == {"data": None, "found": False, "code": "X"}

    def test_error_shapes(self):
        assert error_response("boom") == {"error": "boom"}
        assert not_supported_response() == {"error": "not supported"}
