"""Tests for assethold.modules.gis.imagery_fetcher (#14): stub backend, offline."""

from __future__ import annotations

from datetime import date

import pytest

from assethold.modules.gis.imagery_fetcher import ImageryFetcher, ImageryScene

BBOX = (10.0, 10.1, 20.0, 20.1)  # SYNTHETIC area of interest


def test_scene_year_and_cloud_threshold():
    scene = ImageryScene("s1", "stub", date(2005, 7, 1), cloud_cover_pct=20.0, resolution_m=30.0)
    assert scene.year == 2005
    assert scene.is_usable(20.0) is True
    assert scene.is_usable(19.9) is False


def test_stub_timeline_samples_every_step_and_the_end_year():
    scenes = ImageryFetcher(year_step=5).fetch_timeline(
        "synthetic-lot", BBOX, start_year=2000, end_year=2012, sources=["stub"]
    )
    assert [s.year for s in scenes] == [2000, 2005, 2010, 2012]
    assert all(s.bbox == BBOX and s.source == "stub" for s in scenes)
    assert scenes[0].scene_id == "stub-synthetic-lot-2000"


def test_unimplemented_and_unknown_sources_give_no_scene():
    fetcher = ImageryFetcher()
    for source in ("landsat-c2", "sentinel-2", "no-such-source"):
        assert fetcher.fetch_timeline("p", BBOX, 2000, 2010, sources=[source]) == []


def test_cloud_filter_drops_stub_scenes_above_threshold():
    # Stub scenes carry 5 % cloud cover.
    assert ImageryFetcher(max_cloud_pct=4.9).fetch_timeline("p", BBOX, 2000, 2010, ["stub"]) == []


def test_inverted_year_range_is_refused():
    with pytest.raises(ValueError, match="start_year"):
        ImageryFetcher().fetch_timeline("p", BBOX, start_year=2020, end_year=2010, sources=["stub"])


@pytest.mark.parametrize("step", [0, -5])
def test_non_positive_year_step_is_refused(step):
    with pytest.raises(ValueError, match="year_step"):
        ImageryFetcher(year_step=step).fetch_timeline("p", BBOX, 2000, 2010, ["stub"])


def test_build_property_dir_creates_the_imagery_folder(tmp_path):
    path = ImageryFetcher(output_dir=str(tmp_path)).build_property_dir("synthetic-lot")
    assert path == str(tmp_path / "synthetic-lot" / "imagery")
    assert (tmp_path / "synthetic-lot" / "imagery").is_dir()
