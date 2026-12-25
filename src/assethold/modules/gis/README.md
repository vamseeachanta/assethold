# gis

## Purpose

Lower-level GIS steps for a development timeline around a property: geocoding, historical satellite scenes, NDVI change detection, a dated milestone timeline, a projection of future development, and KMZ and HTML output. `property_timeline` builds on this package. Tool choices are recorded in `docs/gis-tool-research.md`.

Use synthetic or public example locations only; site-specific property material belongs in private storage (see `AGENTS.md`).

## Entry points

| File | Public names |
|---|---|
| `geocoder.py` | `Geocoder.geocode(address)` returns a `PropertyLocation`; `compute_bounding_box` |
| `imagery_fetcher.py` | `ImageryFetcher.fetch_timeline(property_id, bbox, start_year, end_year, sources)`, `ImageryScene`, `generate_timelapse_gif` |
| `change_detector.py` | `compute_ndvi`, `ndvi_difference`, `classify_ndvi_change`, `ChangeDetector.detect_from_arrays` and `detect_from_rasters`, `ChangeEvent`, `ChangeType` |
| `timeline_builder.py` | `TimelineBuilder` (`add_change_events`, `add_permit_data`, `add_osm_building_counts`, `build`), `DevelopmentTimeline`, `DevelopmentMilestone` |
| `projector.py` | `DevelopmentProjector.project_from_history(historical_counts, permit_pipeline, zoning_parcels)`, `ProjectedDevelopment` |
| `kml_exporter.py` | `KMLExporter.export`, `export_milestones_kml_string` |
| `report_generator.py` | `ReportGenerator.generate` and `render` (HTML) |

## Inputs and outputs

- Inputs: an address or a bounding box `(min_lat, max_lat, min_lon, max_lon)`, a year range, and red and near-infrared band arrays or rasters for change detection. Permit and building-count records are lists of dicts.
- Outputs: `PropertyLocation`, lists of `ImageryScene`, `ChangeEvent` and `ProjectedDevelopment`, and a `DevelopmentTimeline`. The KMZ and HTML files go to `output_dir` (default `data/gis`).
- External services are optional imports: `geopy` (Nominatim) for geocoding, `geemap` and `ee` (Google Earth Engine) for imagery, `simplekml` for KMZ and `jinja2` for HTML. Change detection on arrays needs only NumPy.

## Example

Offline, with SYNTHETIC band values:

```python
from datetime import date

import numpy as np
from assethold.modules.gis import ChangeDetector

red = np.full((4, 4), 0.10)
events = ChangeDetector().detect_from_arrays(
    red, np.full((4, 4), 0.50),   # before: vegetated
    red, np.full((4, 4), 0.12),   # after: cleared
    date(2010, 6, 1), date(2020, 6, 1),
)
# events[0].change_type is ChangeType.VEGETATION_LOSS
```
