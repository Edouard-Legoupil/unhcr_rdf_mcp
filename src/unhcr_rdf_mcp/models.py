"""
Data models for UNHCR Refugee Data Portal API.

Defines Pydantic models for request/response data structures
to ensure type safety and validation.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Union
from enum import Enum

from pydantic import BaseModel, Field, ConfigDict
from typing_extensions import TypedDict


class CatalogItemType(str, Enum):
    """Types of catalog items."""
    DATA_SERIES = "data_series"


class SortDirection(str, Enum):
    """Sort direction for data queries."""
    ASC = "asc"
    DESC = "desc"


class RoleType(str, Enum):
    """Dimension role types."""
    MANDATORY = "mandatory"
    REQUIRED = "required"
    DEFAULT = "default"
    OPTIONAL = "optional"


class DimensionType(str, Enum):
    """Dimension data types."""
    STRING = "string"
    NUMERIC = "numeric"
    DATE = "date"
    BOOLEAN = "boolean"


# Request Models
class CatalogRequest(BaseModel):
    """Request model for catalog search."""
    type: CatalogItemType = CatalogItemType.DATA_SERIES
    q: Optional[str] = None
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=100)
    dataset: Optional[str] = None
    topic: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    pop_type: Optional[str] = None
    framework: Optional[str] = None


class DataQueryRequest(BaseModel):
    """Request model for data queries."""
    data_series_code: str
    sort: Optional[str] = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    time_period: Optional[str] = None
    unit: Optional[str] = None
    dimensions: Optional[str] = None
    footnotes: bool = False
    c: Optional[Dict[str, str]] = None  # SDMX filters


class MetadataExportRequest(BaseModel):
    """Request model for metadata export."""
    data_series_code: str
    format: str = "csv"


class DataExportRequest(BaseModel):
    """Request model for data export."""
    data_series_code: str


# Response Models
class Topic(BaseModel):
    """Topic information."""
    code: str
    label: str


class CatalogItem(BaseModel):
    """Catalog item model."""
    code: str
    label_short: str
    label_long: str
    definition: Optional[str] = None
    last_updated: Optional[str] = None
    topics: List[Topic] = Field(default_factory=list)
    dataset: str
    coverage_start: Optional[str] = None
    coverage_end: Optional[str] = None
    countries_covered_count: int = 0
    
    model_config = ConfigDict(from_attributes=True)


class CatalogResponse(BaseModel):
    """Catalog search response."""
    query: Dict[str, Any]
    data: List[CatalogItem]
    facets: Optional[Dict[str, Any]] = None
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 1


class IndicatorMetadata(BaseModel):
    """Full indicator metadata."""
    code: str
    label_short: str
    label_long: str
    aliases: List[str] = Field(default_factory=list)
    topics: List[Topic] = Field(default_factory=list)
    dataset: str
    definition: Optional[str] = None
    rationale: Optional[str] = None
    method_of_computation: Optional[str] = None
    comparability: Optional[Dict[str, str]] = None
    reporting_frequency: Optional[Dict[str, str]] = None
    coverage_start: Optional[str] = None
    coverage_end: Optional[str] = None
    last_updated: Optional[str] = None
    data_source: Optional[str] = None
    data_collection_method: Optional[str] = None
    
    model_config = ConfigDict(from_attributes=True)


class MetadataResponse(BaseModel):
    """Metadata response."""
    query: Dict[str, str]
    data: IndicatorMetadata


class DimensionValue(BaseModel):
    """Dimension value with hierarchy information."""
    code: str
    label: str
    parents: List[str] = Field(default_factory=list)


class DimensionInfo(BaseModel):
    """Dimension information."""
    dimension: str
    label: str
    description: Optional[str] = None
    role: str = "optional"
    type: str = "string"
    has_aggregate: bool = False
    siblings: Optional[Dict[str, str]] = None
    default_sort: Optional[str] = None
    parent_dimension: Optional[str] = None
    values: List[DimensionValue] = Field(default_factory=list)


class ConstraintsResponse(BaseModel):
    """Constraints response."""
    query: Dict[str, str]
    data: Dict[str, DimensionInfo] = Field(default_factory=dict)


class DataRow(BaseModel):
    """Single data row from indicator fact table."""
    # Dynamic fields based on dimensions
    obs_value: Optional[Union[float, int, str]] = None
    time_period: Optional[str] = None
    ref_area_adm0: Optional[str] = None
    pop_type: Optional[str] = None
    unit_measure: Optional[str] = None
    
    # Allow extra fields for dynamic dimensions
    model_config = ConfigDict(extra="allow")


class DataResponse(BaseModel):
    """Data query response."""
    query: Dict[str, Any]
    data: List[Dict[str, Any]] = Field(default_factory=list)  # Flexible for various dimensions
    column_metadata: Optional[Dict[str, Any]] = None
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 1
    applied_sort: List[Dict[str, str]] = Field(default_factory=list)


class HealthStatus(BaseModel):
    """Health check response."""
    status: str
    version: str
    database_status: str
    store_status: str
    detail: Optional[Dict[str, Any]] = None


class HealthResponse(BaseModel):
    """Health check response wrapper."""
    status: str
    data: HealthStatus


# Error Models
class ErrorDetail(BaseModel):
    """Error detail model."""
    loc: List[str]
    msg: str
    type: str
    input: Optional[Any] = None
    ctx: Dict[str, Any] = Field(default_factory=dict)


class ValidationErrorResponse(BaseModel):
    """Validation error response."""
    detail: List[ErrorDetail]


class APIErrorResponse(BaseModel):
    """Generic API error response."""
    error: str
    message: str
    status_code: int
    details: Optional[Dict[str, Any]] = None


# Export Models
class ExportMetadata(BaseModel):
    """Export metadata."""
    data_series_code: str
    format: str
    generated_at: str
    row_count: int


class ExportResponse(BaseModel):
    """Export response."""
    query: Dict[str, str]
    data: str  # CSV content or URL
    metadata: ExportMetadata


# Facet Models
class FacetValue(BaseModel):
    """Facet value model."""
    code: str
    label: str
    count: int
    parents: List[str] = Field(default_factory=list)


class FacetGroup(BaseModel):
    """Facet group model."""
    label: str
    key: str
    values: List[FacetValue]
    parent_key: Optional[str] = None


class FacetsResponse(BaseModel):
    """Facets response."""
    facets: List[FacetGroup] = Field(default_factory=list)
