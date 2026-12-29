# property_timeline

## Purpose

The integration layer for a property development timeline (WRK-023): development changes from imagery or filed permits, an ordered timeline per property, horizon projections, and KMZ and HTML output. The NDVI and imagery primitives it builds on are in `assethold.modules.gis`.

Use synthetic or public example records only; site-specific property material belongs in private storage (see `AGENTS.md`).

## Entry points

| File | Public names |
|---|---|
| `models.py` | `DevelopmentChange`, `PropertyTimeline` (`add_change`, `changes_in_range`, `type_summary`, `to_dict`) |
| `imagery_sources.py` | `ImagerySource` (abstract `fetch(bbox, start_year, end_year, year_step)`), `StubImagerySource` (synthetic scenes, no API), `GoogleEarthEngineSource`, `USGSEarthExplorerSource`, `ImageryScene` |
| `change_detector.py` | `DevelopmentChangeDetector.detect` (two scenes of red and near-infrared bands) and `detect_from_historical_records` |
| `permit_data.py` | `PermitDataLoader.load_from_records(records)`: permit dicts to `DevelopmentChange`; records without a date are skipped |
| `projection.py` | `DevelopmentProjection.from_history(historical_counts, base_year, horizon_years, aoi_area_sqkm, permit_pipeline, zoning_parcels)` |
| `kml_exporter.py` | `KMLExporter.to_kml_string`, `export_kmz` |
| `timeline_report.py` | `TimelineReport.render` and `save` (HTML) |

## Inputs and outputs

- Inputs: a bounding box `(min_lat, max_lat, min_lon, max_lon)` and a year range for imagery; band arrays for change detection; lists of dicts for permits, historical building counts, permit pipeline and zoning parcels.
- Outputs: `DevelopmentChange` lists collected in a `PropertyTimeline`, `DevelopmentProjection` per horizon year, a KML string or KMZ file, and an HTML report under `output_dir` (default `data/gis`).
- `StubImagerySource` runs offline. `GoogleEarthEngineSource` needs `geemap` and `ee`, and `USGSEarthExplorerSource` needs `landsatxplore` and credentials (it returns an empty list without them); `TimelineReport` needs `jinja2`.

## Example

```python
from assethold.modules.property_timeline.imagery_sources import StubImagerySource

bbox = (1.0, 1.05, -2.03, -1.98)  # SYNTHETIC area: (min_lat, max_lat, min_lon, max_lon)
scenes = StubImagerySource().fetch(bbox, start_year=2000, end_year=2020, year_step=5)
# five synthetic scenes, 2000 to 2020
```

## Continual improvement

Use invented coordinates in examples and keep site records in private storage.
