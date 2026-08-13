"""
Tests for custom exceptions.
"""

import pytest

from unhcr_rdf_mcp.exceptions import (
    UNHCRBaseException,
    UNHCRAPIError,
    UNHCRTimeoutError,
    UNHCRRateLimitError,
    UNHCRNotFoundError,
    UNHCRValidationError,
    UNHCRConnectionError,
    UNHCRAuthenticationError,
    UNHCRServerError,
    MCPConfigurationError,
    MCPInitializationError,
    CacheError,
    DataProcessingError,
    get_exception_for_status,
    HTTP_EXCEPTIONS,
)


class TestUNHCRBaseException:
    """Test base exception class."""
    
    def test_base_exception_creation(self):
        """Test base exception creation."""
        error = UNHCRBaseException("Test error message")
        assert str(error) == "UNHCRBaseException: Test error message"
        assert error.message == "Test error message"
        assert error.status_code is None
        assert error.details == {}
    
    def test_base_exception_with_status_code(self):
        """Test base exception with status code."""
        error = UNHCRBaseException("Test error", status_code=404)
        assert error.status_code == 404
    
    def test_base_exception_with_details(self):
        """Test base exception with details."""
        error = UNHCRBaseException(
            "Test error",
            status_code=500,
            details={"field": "value"}
        )
        assert error.details == {"field": "value"}
    
    def test_base_exception_to_dict(self):
        """Test base exception to_dict method."""
        error = UNHCRBaseException(
            "Test error",
            status_code=404,
            details={"field": "value"}
        )
        
        result = error.to_dict()
        assert result["error"] == "UNHCRBaseException"
        assert result["message"] == "Test error"
        assert result["status_code"] == 404
        assert result["details"] == {"field": "value"}


class TestSpecificExceptions:
    """Test specific exception classes."""
    
    def test_api_error(self):
        """Test UNHCRAPIError."""
        error = UNHCRAPIError("API error occurred", status_code=500)
        assert isinstance(error, UNHCRBaseException)
        assert str(error) == "UNHCRAPIError: API error occurred"
    
    def test_timeout_error(self):
        """Test UNHCRTimeoutError."""
        error = UNHCRTimeoutError("Request timed out")
        assert isinstance(error, UNHCRBaseException)
        assert str(error) == "UNHCRTimeoutError: Request timed out"
    
    def test_rate_limit_error(self):
        """Test UNHCRRateLimitError."""
        error = UNHCRRateLimitError("Rate limit exceeded")
        assert isinstance(error, UNHCRBaseException)
        assert str(error) == "UNHCRRateLimitError: Rate limit exceeded"
    
    def test_not_found_error(self):
        """Test UNHCRNotFoundError."""
        error = UNHCRNotFoundError("Resource not found", status_code=404)
        assert isinstance(error, UNHCRBaseException)
        assert str(error) == "UNHCRNotFoundError: Resource not found"
    
    def test_validation_error(self):
        """Test UNHCRValidationError."""
        error = UNHCRValidationError("Invalid input", status_code=422)
        assert isinstance(error, UNHCRBaseException)
        assert str(error) == "UNHCRValidationError: Invalid input"
    
    def test_connection_error(self):
        """Test UNHCRConnectionError."""
        error = UNHCRConnectionError("Connection failed")
        assert isinstance(error, UNHCRBaseException)
    
    def test_authentication_error(self):
        """Test UNHCRAuthenticationError."""
        error = UNHCRAuthenticationError("Invalid credentials", status_code=401)
        assert isinstance(error, UNHCRBaseException)
    
    def test_server_error(self):
        """Test UNHCRServerError."""
        error = UNHCRServerError("Internal server error", status_code=500)
        assert isinstance(error, UNHCRBaseException)
    
    def test_mcp_configuration_error(self):
        """Test MCPConfigurationError."""
        error = MCPConfigurationError("Invalid configuration")
        assert isinstance(error, UNHCRBaseException)
    
    def test_mcp_initialization_error(self):
        """Test MCPInitializationError."""
        error = MCPInitializationError("Initialization failed")
        assert isinstance(error, UNHCRBaseException)
    
    def test_cache_error(self):
        """Test CacheError."""
        error = CacheError("Cache operation failed")
        assert isinstance(error, UNHCRBaseException)
    
    def test_data_processing_error(self):
        """Test DataProcessingError."""
        error = DataProcessingError("Data processing failed")
        assert isinstance(error, UNHCRBaseException)


class TestHTTPExceptions:
    """Test HTTP status code to exception mapping."""
    
    def test_http_exceptions_mapping(self):
        """Test HTTP_EXCEPTIONS dictionary."""
        assert 400 in HTTP_EXCEPTIONS
        assert 401 in HTTP_EXCEPTIONS
        assert 403 in HTTP_EXCEPTIONS
        assert 404 in HTTP_EXCEPTIONS
        assert 422 in HTTP_EXCEPTIONS
        assert 429 in HTTP_EXCEPTIONS
        assert 500 in HTTP_EXCEPTIONS
        assert 502 in HTTP_EXCEPTIONS
        assert 503 in HTTP_EXCEPTIONS
        assert 504 in HTTP_EXCEPTIONS
    
    def test_get_exception_for_status_404(self):
        """Test get_exception_for_status for 404."""
        error = get_exception_for_status(404, "Not found")
        assert isinstance(error, UNHCRNotFoundError)
        assert error.message == "Not found"
        assert error.status_code == 404
    
    def test_get_exception_for_status_422(self):
        """Test get_exception_for_status for 422."""
        error = get_exception_for_status(422, "Validation error")
        assert isinstance(error, UNHCRValidationError)
        assert error.message == "Validation error"
        assert error.status_code == 422
    
    def test_get_exception_for_status_429(self):
        """Test get_exception_for_status for 429."""
        error = get_exception_for_status(429, "Rate limit exceeded")
        assert isinstance(error, UNHCRRateLimitError)
        assert error.message == "Rate limit exceeded"
        assert error.status_code == 429
    
    def test_get_exception_for_status_500(self):
        """Test get_exception_for_status for 500."""
        error = get_exception_for_status(500, "Internal server error")
        assert isinstance(error, UNHCRServerError)
        assert error.message == "Internal server error"
        assert error.status_code == 500
    
    def test_get_exception_for_status_unknown(self):
        """Test get_exception_for_status for unknown status code."""
        error = get_exception_for_status(418, "I'm a teapot")
        assert isinstance(error, UNHCRAPIError)
        assert error.message == "I'm a teapot"
        assert error.status_code == 418
