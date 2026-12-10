"""
Pure request-shaping and response-normalization helpers for the REST bridge.

This module intentionally has no ``azure.functions`` dependency so it can be
unit-tested without the Azure Functions SDK. ``host.py`` imports these helpers
and wraps their results in ``func.HttpResponse``.

The gateway (``src/unhcr_opendata_gateway/clients/rdf_client.py``) calls these
routes and expects the response shapes produced here.
"""

import fnmatch
import re
from typing import Any, Dict, List, Optional, Tuple

from ..exceptions import UNHCRValidationError

# Safe pattern for indicator codes interpolated into URL paths.
CODE_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")

DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 20
# The upstream RDF API rejects page_size > 100, so accepting more here would
# only produce an upstream 400 (or silently empty data on older clients).
MAX_PAGE_SIZE = 100

# Explicit allow-list for browser CORS. No wildcard "*", no origin reflection.
ALLOWED_ORIGINS: Tuple[str, ...] = (
    # Microsoft Copilot Studio and related domains
    "https://copilotstudio.microsoft.com",
    "https://*.copilotstudio.microsoft.com",
    "https://copilot.microsoft.com",
    "https://*.copilot.microsoft.com",
    "https://m365.cloud.microsoft",
    "https://*.m365.cloud.microsoft",
    # Claude AI domains
    "https://claude.ai",
    "https://*.claude.ai",
    # Local development
    "http://localhost",
    "http://localhost:*",
    "http://127.0.0.1",
    "http://127.0.0.1:*",
)


def origin_allowed(origin: Optional[str]) -> bool:
    """Return True when the request origin is on the explicit allow-list."""
    if not origin:
        return False
    return any(fnmatch.fnmatchcase(origin, pattern) for pattern in ALLOWED_ORIGINS)


def validate_code(code: Optional[str]) -> str:
    """Validate an indicator code before it is interpolated into a URL path."""
    if not isinstance(code, str) or not CODE_PATTERN.match(code):
        raise UNHCRValidationError(
            f"Invalid indicator code: {code!r}. "
            "Codes may only contain letters, digits, dots, underscores and dashes."
        )
    return code


def parse_int_param(
    raw: Optional[str],
    name: str,
    default: int,
    minimum: int = 1,
    maximum: Optional[int] = None,
) -> int:
    """Parse and validate an integer query parameter.

    Raises UNHCRValidationError for malformed or out-of-range values so the
    caller can map them to a 400 response.
    """
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise UNHCRValidationError(f"Invalid {name}: {raw!r} is not an integer") from None
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is not None:
            raise UNHCRValidationError(
                f"Invalid {name}: {value} is outside the allowed range {minimum}..{maximum}"
            )
        raise UNHCRValidationError(f"Invalid {name}: {value} must be >= {minimum}")
    return value


def parse_bool_param(raw: Optional[str], name: str, default: bool) -> bool:
    """Parse a boolean query parameter (true/false/1/0, case-insensitive)."""
    if raw is None or raw == "":
        return default
    normalized = raw.strip().lower()
    if normalized in ("true", "1", "yes"):
        return True
    if normalized in ("false", "0", "no"):
        return False
    raise UNHCRValidationError(f"Invalid {name}: {raw!r} is not a boolean")


def error_response(message: str) -> Dict[str, str]:
    """Shape an error body per the gateway contract: {\"error\": \"...\"}."""
    return {"error": message}


def not_supported_response() -> Dict[str, str]:
    """Body used when the upstream API has no endpoint for a route (HTTP 501)."""
    return {"error": "not supported"}


def _extract_total(result: Dict[str, Any], data: List[Any]) -> int:
    """Extract a total row count from an upstream response."""
    total = result.get("total")
    if total is not None:
        return int(total)
    pagination = result.get("pagination") or {}
    for key in ("total_rows", "total"):
        if pagination.get(key) is not None:
            return int(pagination[key])
    return len(data)


def shape_catalog(result: Dict[str, Any], page: int, page_size: int) -> Dict[str, Any]:
    """Normalize a catalog response to {\"data\", \"total\", \"page\", \"page_size\"}."""
    data = result.get("data") or []
    return {
        "data": data,
        "total": _extract_total(result, data),
        "page": page,
        "page_size": page_size,
    }


def shape_data(result: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a data response to {\"data\", \"total\"}."""
    data = result.get("data") or []
    return {"data": data, "total": _extract_total(result, data)}


def shape_metadata(result: Dict[str, Any], code: str) -> Dict[str, Any]:
    """Normalize a metadata response to a dict with \"data\" and \"code\"."""
    return {"data": result.get("data"), "code": code}


def shape_constraints(result: Dict[str, Any], code: str) -> Dict[str, Any]:
    """Normalize a constraints response to a dict with \"data\" and \"code\"."""
    return {"data": result.get("data"), "code": code}


def shape_catalog_item(result: Dict[str, Any], code: str) -> Dict[str, Any]:
    """Normalize a single catalog item lookup.

    Returns {\"data\": item, \"found\": true, \"code\": code} on a hit and
    {\"data\": null, \"found\": false, \"code\": code} on a miss.
    """
    if result.get("found"):
        return {"data": result.get("data"), "found": True, "code": code}
    return {"data": None, "found": False, "code": code}
