"""
Custom exceptions for UNHCR MCP Server.

Defines a hierarchy of exceptions for different error scenarios
when interacting with the UNHCR API.
"""

from typing import Any, Dict, Optional


class UNHCRBaseException(Exception):
    """Base exception for all UNHCR-related errors."""
    
    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}
    
    def __str__(self) -> str:
        return f"{self.__class__.__name__}: {self.message}"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to dictionary."""
        return {
            "error": self.__class__.__name__,
            "message": self.message,
            "status_code": self.status_code,
            "details": self.details,
        }


class UNHCRAPIError(UNHCRBaseException):
    """General API error."""
    pass


class UNHCRTimeoutError(UNHCRBaseException):
    """Request timeout error."""
    pass


class UNHCRRateLimitError(UNHCRBaseException):
    """Rate limit exceeded error."""
    pass


class UNHCRNotFoundError(UNHCRBaseException):
    """Resource not found error."""
    pass


class UNHCRValidationError(UNHCRBaseException):
    """Validation error from API."""
    pass


class UNHCRConnectionError(UNHCRBaseException):
    """Connection error."""
    pass


class UNHCRAuthenticationError(UNHCRBaseException):
    """Authentication error."""
    pass


class UNHCRServerError(UNHCRBaseException):
    """Server-side error."""
    pass


class MCPConfigurationError(UNHCRBaseException):
    """MCP server configuration error."""
    pass


class MCPInitializationError(UNHCRBaseException):
    """MCP server initialization error."""
    pass


class CacheError(UNHCRBaseException):
    """Cache-related error."""
    pass


class DataProcessingError(UNHCRBaseException):
    """Data processing error."""
    pass


class UNHCRDataUnavailableError(UNHCRBaseException):
    """Data endpoint is temporarily unavailable, but metadata and exports may still work."""
    pass


# HTTP status code to exception mapping
HTTP_EXCEPTIONS = {
    400: UNHCRValidationError,
    401: UNHCRAuthenticationError,
    403: UNHCRAPIError,
    404: UNHCRNotFoundError,
    422: UNHCRValidationError,
    429: UNHCRRateLimitError,
    500: UNHCRServerError,
    502: UNHCRServerError,
    503: UNHCRServerError,
    504: UNHCRTimeoutError,
}


def get_exception_for_status(status_code: int, message: str) -> UNHCRBaseException:
    """Get appropriate exception class for HTTP status code."""
    exception_class = HTTP_EXCEPTIONS.get(status_code, UNHCRAPIError)
    return exception_class(message, status_code=status_code)
