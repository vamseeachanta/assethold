# SYNTHETIC locations and records for offline tests.
"""
test_vendor_lookup.py — Unit tests for geographic vendor density lookup.

TDD Red phase: tests written before implementation.
All external HTTP calls are mocked at the boundary.
"""

import pytest
from unittest.mock import patch, MagicMock

from assethold.modules.appliances.vendor_lookup import (
    VendorRecord,
    VendorLookup,
)


# ---------------------------------------------------------------------------
# VendorRecord
# ---------------------------------------------------------------------------

class TestVendorRecord:

    def test_vendor_record_creation(self):
        vendor = VendorRecord(
            name="Demo Repair",
            address="Demo Site A",
            lat=1.0,
            lon=-2.0,
            categories=["refrigerator", "washer", "dryer"],
            phone="DEMO-PHONE-A",
            rating=4.5,
        )
        assert vendor.name == "Demo Repair"
        assert vendor.lat == 1.0
        assert "refrigerator" in vendor.categories
        assert vendor.rating == 4.5

    def test_vendor_record_optional_fields_default_to_none(self):
        vendor = VendorRecord(
            name="Demo Service",
            address="Demo Site B",
            lat=1.0,
            lon=-2.0,
            categories=["hvac"],
        )
        assert vendor.phone is None
        assert vendor.rating is None


# ---------------------------------------------------------------------------
# VendorLookup — distance filtering
# ---------------------------------------------------------------------------

class TestVendorLookupDistanceFiltering:

    def _build_lookup(self):
        return VendorLookup()

    def test_haversine_distance_same_point_is_zero(self):
        lookup = self._build_lookup()
        # Both coordinate differences are zero, so the arc length is zero.
        dist = lookup.haversine_distance_km(1.0, -2.0, 1.0, -2.0)
        assert dist == pytest.approx(0.0, abs=1e-6)

    def test_haversine_distance_known_pair(self):
        # Three degrees along one meridian = 6371 * π / 60 = 333.58478 km.
        lookup = self._build_lookup()
        dist = lookup.haversine_distance_km(1.0, -2.0, 4.0, -2.0)
        assert dist == pytest.approx(333.58478, abs=1e-5)

    def test_filter_vendors_by_radius_returns_only_nearby(self):
        # 0.02 degrees along two axes is at most 2.23 km, versus 333.58 km.
        lookup = self._build_lookup()
        vendors = [
            VendorRecord(
                name="Near Vendor",
                address="Demo Site Near",
                lat=1.01,
                lon=-2.01,
                categories=["hvac"],
            ),
            VendorRecord(
                name="Far Vendor",
                address="Demo Site Far",
                lat=4.0,
                lon=-2.0,
                categories=["hvac"],
            ),
        ]
        nearby = lookup.filter_vendors_by_radius(
            vendors=vendors,
            center_lat=1.0,
            center_lon=-2.0,
            radius_km=50.0,
        )
        names = [v.name for v in nearby]
        assert "Near Vendor" in names
        assert "Far Vendor" not in names

    def test_filter_vendors_by_radius_empty_list_returns_empty(self):
        lookup = self._build_lookup()
        result = lookup.filter_vendors_by_radius([], 0.0, 0.0, 100.0)
        assert result == []

    def test_count_vendors_in_area_matches_filter_length(self):
        lookup = self._build_lookup()
        vendors = [
            VendorRecord(
                name=f"Vendor {i}",
                address=f"Demo Site {i}",
                lat=1.0 + i * 0.001,
                lon=-2.0,
                categories=["hvac"],
            )
            for i in range(5)
        ]
        count = lookup.count_vendors_in_area(
            vendors=vendors,
            center_lat=1.0,
            center_lon=-2.0,
            radius_km=100.0,
        )
        # Five points within 0.004° (under 0.45 km) all fit the search radius.
        assert count == 5


# ---------------------------------------------------------------------------
# VendorLookup — mock-based search tests
# ---------------------------------------------------------------------------

class TestVendorLookupSearch:

    def test_search_vendors_returns_list_of_vendor_records(self):
        """search_vendors wraps an external API; verify it returns VendorRecords."""
        lookup = VendorLookup()
        mock_raw = [
            {
                "name": "Demo HVAC",
                "address": "Demo Site E",
                "lat": 1.0,
                "lon": -2.0,
                "categories": ["hvac"],
                "phone": "DEMO-PHONE-B",
                "rating": 4.3,
            }
        ]
        with patch.object(lookup, "_fetch_vendor_data", return_value=mock_raw):
            results = lookup.search_vendors(
                location="Example Region",
                category="hvac",
                radius_km=40.0,
            )
        assert isinstance(results, list)
        assert len(results) == 1
        assert isinstance(results[0], VendorRecord)
        assert results[0].name == "Demo HVAC"

    def test_search_vendors_empty_fetch_returns_empty_list(self):
        lookup = VendorLookup()
        with patch.object(lookup, "_fetch_vendor_data", return_value=[]):
            results = lookup.search_vendors(
                location="Nowhere, TX",
                category="refrigerator",
                radius_km=50.0,
            )
        assert results == []

    def test_geocode_location_returns_lat_lon_tuple(self):
        lookup = VendorLookup()
        with patch.object(
            lookup, "_geocode_address", return_value=(1.0, -2.0)
        ):
            lat, lon = lookup.geocode_location("Example Region")
        assert lat == pytest.approx(1.0)
        assert lon == pytest.approx(-2.0)

    def test_vendor_count_by_location_returns_int(self):
        lookup = VendorLookup()
        mock_vendors = [
            VendorRecord(
                name=f"Vendor {i}",
                address=f"Demo Site {i}",
                lat=1.0,
                lon=-2.0,
                categories=["hvac"],
            )
            for i in range(3)
        ]
        with patch.object(lookup, "search_vendors", return_value=mock_vendors):
            count = lookup.vendor_count_by_location(
                location="Example Region",
                category="hvac",
                radius_km=40.0,
            )
        assert count == 3

    def test_vendor_count_by_location_returns_zero_on_empty(self):
        lookup = VendorLookup()
        with patch.object(lookup, "search_vendors", return_value=[]):
            count = lookup.vendor_count_by_location(
                location="Remote Place, TX",
                category="hvac",
                radius_km=40.0,
            )
        assert count == 0
