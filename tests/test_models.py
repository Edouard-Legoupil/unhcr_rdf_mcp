"""
Tests for data models.
"""

import pytest
from datetime import datetime

from unhcr_rdf_mcp.models import (
    CatalogItem,
    CatalogRequest,
    DataQueryRequest,
    IndicatorMetadata,
    Topic,
    DimensionValue,
    DimensionInfo,
    DataRow,
    HealthStatus,
    CatalogItemType,
    SortDirection,
    RoleType,
    DimensionType,
)


class TestEnums:
    """Test enum values."""
    
    def test_catalog_item_type(self):
        """Test CatalogItemType enum."""
        assert CatalogItemType.DATA_SERIES.value == "data_series"
    
    def test_sort_direction(self):
        """Test SortDirection enum."""
        assert SortDirection.ASC.value == "asc"
        assert SortDirection.DESC.value == "desc"
    
    def test_role_type(self):
        """Test RoleType enum."""
        assert RoleType.MANDATORY.value == "mandatory"
        assert RoleType.REQUIRED.value == "required"
        assert RoleType.DEFAULT.value == "default"
        assert RoleType.OPTIONAL.value == "optional"
    
    def test_dimension_type(self):
        """Test DimensionType enum."""
        assert DimensionType.STRING.value == "string"
        assert DimensionType.NUMERIC.value == "numeric"
        assert DimensionType.DATE.value == "date"
        assert DimensionType.BOOLEAN.value == "boolean"


class TestRequestModels:
    """Test request models."""
    
    def test_catalog_request_defaults(self):
        """Test CatalogRequest with default values."""
        request = CatalogRequest()
        assert request.type == CatalogItemType.DATA_SERIES
        assert request.page == 1
        assert request.page_size == 20
        assert request.q is None
        assert request.dataset is None
    
    def test_catalog_request_custom_values(self):
        """Test CatalogRequest with custom values."""
        request = CatalogRequest(
            q="refugee population",
            dataset="POP",
            topic="demographics",
            page=2,
            page_size=50,
        )
        assert request.q == "refugee population"
        assert request.dataset == "POP"
        assert request.topic == "demographics"
        assert request.page == 2
        assert request.page_size == 50
    
    def test_catalog_request_validation(self):
        """Test CatalogRequest validation."""
        # Test invalid page
        with pytest.raises(ValueError):
            CatalogRequest(page=0)
        
        # Test invalid page_size
        with pytest.raises(ValueError):
            CatalogRequest(page_size=0)
        
        # Test page_size too large
        with pytest.raises(ValueError):
            CatalogRequest(page_size=101)
    
    def test_data_query_request_defaults(self):
        """Test DataQueryRequest with default values."""
        request = DataQueryRequest(data_series_code="SSDs004467")
        assert request.data_series_code == "SSDs004467"
        assert request.page == 1
        assert request.page_size == 20
        assert request.footnotes is False
    
    def test_data_query_request_custom_values(self):
        """Test DataQueryRequest with custom values."""
        request = DataQueryRequest(
            data_series_code="SSDs004467",
            sort="obs_value:desc",
            page=3,
            page_size=100,
            time_period="ge:2020",
            footnotes=True,
            c={"REF_AREA_ADM0": "SYR,TUR"},
        )
        assert request.sort == "obs_value:desc"
        assert request.page == 3
        assert request.page_size == 100
        assert request.time_period == "ge:2020"
        assert request.footnotes is True
        assert request.c == {"REF_AREA_ADM0": "SYR,TUR"}


class TestResponseModels:
    """Test response models."""
    
    def test_topic_model(self):
        """Test Topic model."""
        topic = Topic(code="DEM", label="Demographics")
        assert topic.code == "DEM"
        assert topic.label == "Demographics"
    
    def test_catalog_item_model(self):
        """Test CatalogItem model."""
        item = CatalogItem(
            code="SSDs004467",
            label_short="Refugee Population",
            label_long="Total Refugee Population by Country",
            definition="Total number of refugees",
            dataset="POP",
            coverage_start="2000",
            coverage_end="2023",
            countries_covered_count=50,
            topics=[Topic(code="DEM", label="Demographics")],
        )
        
        assert item.code == "SSDs004467"
        assert item.label_short == "Refugee Population"
        assert item.dataset == "POP"
        assert len(item.topics) == 1
        assert item.countries_covered_count == 50
    
    def test_indicator_metadata_model(self):
        """Test IndicatorMetadata model."""
        metadata = IndicatorMetadata(
            code="SSDs004467",
            label_short="Refugee Population",
            label_long="Total Refugee Population",
            dataset="POP",
            definition="Total number of refugees",
            rationale="To track refugee populations",
            method_of_computation="Sum of individual counts",
            aliases=["refugees", "population"],
            topics=[Topic(code="DEM", label="Demographics")],
        )
        
        assert metadata.code == "SSDs004467"
        assert metadata.definition == "Total number of refugees"
        assert len(metadata.aliases) == 2
        assert len(metadata.topics) == 1
    
    def test_dimension_value_model(self):
        """Test DimensionValue model."""
        value = DimensionValue(
            code="SYR",
            label="Syria",
            parents=["MENA"],
        )
        
        assert value.code == "SYR"
        assert value.label == "Syria"
        assert value.parents == ["MENA"]
    
    def test_dimension_info_model(self):
        """Test DimensionInfo model."""
        dimension = DimensionInfo(
            dimension="REF_AREA_ADM0",
            label="Country",
            description="Country of origin or asylum",
            role="mandatory",
            type="string",
            has_aggregate=True,
            default_sort="code",
            values=[
                DimensionValue(code="SYR", label="Syria"),
                DimensionValue(code="TUR", label="Turkey"),
            ],
        )
        
        assert dimension.dimension == "REF_AREA_ADM0"
        assert dimension.label == "Country"
        assert dimension.role == "mandatory"
        assert len(dimension.values) == 2
    
    def test_data_row_model(self):
        """Test DataRow model with extra fields."""
        row = DataRow(
            obs_value=1000000,
            time_period="2023",
            ref_area_adm0="SYR",
            pop_type="_T",
            custom_field="custom_value",  # Extra field should be allowed
        )
        
        assert row.obs_value == 1000000
        assert row.time_period == "2023"
        assert row.custom_field == "custom_value"
    
    def test_health_status_model(self):
        """Test HealthStatus model."""
        health = HealthStatus(
            status="healthy",
            version="1.0.0",
            database_status="connected",
            store_status="populated",
        )
        
        assert health.status == "healthy"
        assert health.database_status == "connected"
