# SYNTHETIC locations and records for offline tests.
"""
Tests for property_model.py — Property dataclass and validation.
TDD: red → green → refactor
"""
import pytest
from dataclasses import FrozenInstanceError

from assethold.property.property_model import Property, PropertyType, ZoningClass


class TestPropertyCreation:
    """Tests for Property dataclass instantiation."""

    def test_property_created_with_required_fields(self):
        prop = Property(
            address="Demo Site A",
            lat=1.0,
            lon=-2.0,
        )
        assert prop.address == "Demo Site A"
        assert prop.lat == pytest.approx(1.0)
        assert prop.lon == pytest.approx(-2.0)

    def test_property_defaults_are_none_or_expected(self):
        prop = Property(
            address="Demo Site B",
            lat=3.0,
            lon=-4.0,
        )
        assert prop.parcel_id is None
        assert prop.zoning is None
        assert prop.lot_size_sqft is None
        assert prop.building_sqft is None
        assert prop.property_type == PropertyType.RESIDENTIAL
        assert prop.year_built is None
        assert prop.assessed_value is None
        assert prop.county is None
        assert prop.state is None

    def test_property_full_fields(self):
        prop = Property(
            address="Demo Site C",
            lat=2.0,
            lon=-3.0,
            parcel_id="DEMO-PARCEL-C",
            zoning=ZoningClass.RESIDENTIAL_SINGLE,
            lot_size_sqft=6000,
            building_sqft=1800,
            property_type=PropertyType.RESIDENTIAL,
            year_built=1990,
            assessed_value=450000.0,
            county="Example",
            state="CA",
        )
        assert prop.parcel_id == "DEMO-PARCEL-C"
        assert prop.zoning == ZoningClass.RESIDENTIAL_SINGLE
        assert prop.lot_size_sqft == 6000
        assert prop.building_sqft == 1800
        assert prop.year_built == 1990
        assert prop.assessed_value == pytest.approx(450000.0)
        assert prop.county == "Example"
        assert prop.state == "CA"

    def test_property_repr_contains_address(self):
        prop = Property(
            address="Demo Site D",
            lat=4.0,
            lon=-2.0,
        )
        assert "Demo Site D" in repr(prop)


class TestPropertyValidation:
    """Tests for coordinate and field validation on Property."""

    def test_invalid_lat_too_high_raises(self):
        with pytest.raises(ValueError, match="lat"):
            Property(address="Bad Lat", lat=95.0, lon=0.0)

    def test_invalid_lat_too_low_raises(self):
        with pytest.raises(ValueError, match="lat"):
            Property(address="Bad Lat", lat=-95.0, lon=0.0)

    def test_invalid_lon_too_high_raises(self):
        with pytest.raises(ValueError, match="lon"):
            Property(address="Bad Lon", lat=0.0, lon=185.0)

    def test_invalid_lon_too_low_raises(self):
        with pytest.raises(ValueError, match="lon"):
            Property(address="Bad Lon", lat=0.0, lon=-185.0)

    def test_empty_address_raises(self):
        with pytest.raises(ValueError, match="address"):
            Property(address="", lat=1.0, lon=-2.0)

    def test_negative_building_sqft_raises(self):
        with pytest.raises(ValueError, match="building_sqft"):
            Property(
                address="Demo Site X",
                lat=1.0,
                lon=-2.0,
                building_sqft=-500,
            )

    def test_negative_assessed_value_raises(self):
        with pytest.raises(ValueError, match="assessed_value"):
            Property(
                address="Demo Site X",
                lat=1.0,
                lon=-2.0,
                assessed_value=-1.0,
            )


class TestPropertyTypeEnum:
    def test_residential_enum_value(self):
        assert PropertyType.RESIDENTIAL.value == "residential"

    def test_commercial_enum_value(self):
        assert PropertyType.COMMERCIAL.value == "commercial"

    def test_industrial_enum_value(self):
        assert PropertyType.INDUSTRIAL.value == "industrial"

    def test_land_enum_value(self):
        assert PropertyType.LAND.value == "land"


class TestZoningClassEnum:
    def test_residential_single_enum_value(self):
        assert ZoningClass.RESIDENTIAL_SINGLE.value == "R1"

    def test_residential_multi_enum_value(self):
        assert ZoningClass.RESIDENTIAL_MULTI.value == "R2"

    def test_commercial_enum_value(self):
        assert ZoningClass.COMMERCIAL.value == "C"

    def test_industrial_enum_value(self):
        assert ZoningClass.INDUSTRIAL.value == "I"

    def test_mixed_use_enum_value(self):
        assert ZoningClass.MIXED_USE.value == "MU"
