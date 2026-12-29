# Measuring a parcel from its deed and its survey drawing

This SYNTHETIC example checks whether a sequence of bearings and distances
closes and whether its area agrees with a hand calculation. The drawing
coordinates below are invented too. These checks cannot establish site
identity, legal boundaries or permission to build.

Module: [`assethold.property.survey_measure`](../api/survey_measure.md).
Pure standard library — no Pillow, no numpy.

---

## The short version

```python
import math
from assethold.property.survey_measure import (
    acres, circular_segment_area, closure_error, polygon_area, traverse,
)

CALLS = [
    ("N 60 E", 190),
    ("S 30 E", 150),
    ("S 60 W", 200),
    ("N 30 W", 48),             # chord of the inward arc
    ("N 30 W", 92),
    ("N 15 E", 10 * math.sqrt(2)),  # cut-back corner
]

pts = traverse(CALLS)
if not CALLS or closure_error(pts) > 1e-9:
    raise ValueError("not available (missing calls or open traverse)")
area = polygon_area(pts) - circular_segment_area(48, 16 * math.pi)
print(round(area, 3), round(acres(area), 6))  # 29741.29 0.682766
```

Start with a 200 × 150 ft rectangle. Trim a right triangle with two 10 ft
legs from the northwest corner, then rotate the figure 30° anticlockwise.
In the original frame the eastward steps sum to 190 − 200 + 10 = 0 ft
and the northward steps to −150 + 48 + 92 + 10 = 0 ft. The cut-back
diagonal is 10√2 ft. Rotation preserves closure and area.

The polygon covers 200 × 150 − 10 × 10 / 2 = 29,950 ft². A 60° arc of
radius 48 ft has length 16π ft. Its chord and the two radii form an
equilateral triangle. Subtract the triangle from the sector to get
384π − 576√3 ≈ 208.710 ft². The arc bends inward, leaving **29,741.290 ft²**.
Divide by 43,560 to get **0.682766 acres**.

---

## Step 1 — close the traverse

Walk the calls. A correctly transcribed description returns to its point of beginning.

Choose a closure tolerance consistent with the precision of the input.
The tiny tolerance above is for exact constructed dimensions. Swapping
150 ft for 105 ft on one course leaves a 45 ft gap. Stop if the traverse
does not close within tolerance. Check the calls before computing area.

### Curves

For a circular boundary, use the arc length and radius in the same units. Walk the **chord**, then correct with
`circular_segment_area(radius, arc_length)`:

- arc bulges **into** the parcel (the usual case for a road curving inward) → **subtract**
- arc bulges **away** → **add**

Getting the sign wrong changes the result by twice the segment, about 417.421 ft² here.

---

## Step 2 — register the drawing

Render the survey sheet to PNG (`pdftoppm -r 200 -png survey.pdf out`), then find the
boundary line work. Boundary lines are plotted **heavier** than dimension lines, leaders
and text, so the widest dark run inside a narrow search band is almost always the boundary:

```python
from assethold.property.survey_measure import fit_line_robust, widest_dark_run

# For a supplied image img with the invented baseline below, sample near
# the line through (400, 100) with pixel slope sqrt(3).
samples = []
for y in range(110, 610, 4):
    x_guess = round(400 + (y - 100) / math.sqrt(3))
    hit = widest_dark_run(img, y, x_guess - 20, x_guess + 20, min_width=4)
    if hit:
        samples.append((y, hit[0]))
if len(samples) < 2:
    raise ValueError("not available (too few boundary samples)")
m, c, kept = fit_line_robust(samples)
```

Intersect two fitted boundary lines to get a corner. Here the invented
150 ft baseline runs 300 pixels right and 300√3 down. Its pixel length
is 600, giving four pixels per foot.

```python
from assethold.property.survey_measure import RasterFrame

frame = RasterFrame(
    origin_px=(400, 100), end_px=(700, 100 + 300 * math.sqrt(3)),
    baseline_ft=150, interior_px=(300, 300),
)
frame.check_bearing("S 30 E", tolerance_deg=0.5)
```

### Why (u, v) and not pixels

`RasterFrame` measures along the baseline (`u`) and perpendicular to it (`v`). Site
improvements are almost always laid out square to a property line, so in this frame a
building wall or a pavement edge becomes a **constant-`u` or constant-`v` line** — which
is what makes it findable by scanning rather than by clicking.

---

## Step 3 — verify before measuring anything

Three checks, in increasing order of how much they tell you:

| Check | What it catches |
|---|---|
| `check_bearing()` against the recorded bearing | Corner pixels picked from the wrong line. Agreement to ~0.05° is normal; approaching 1° means every downstream number is suspect. |
| Scan for a **dimension you did not use to build the frame** | Systematic scale error. For example, a 12 ft offset should span 48 pixels at this scale. |
| Draw the closed traverse back onto the drawing with `Canvas` | Everything else. A frame that is off is obvious at a glance in a way a residual in degrees is not. |

**Do the third one every time.** It costs one function call and it is the check most
likely to catch the mistake you did not anticipate.

---

## Step 4 — measure the thing you actually care about

Scan along `u` or `v` to locate walls and pavement edges:

```python
hits = frame.scan_profile(img, fixed=25, axis="u", lo=10, hi=140)
if not hits:
    raise ValueError("not available (no walls found in this band)")
```

Digitised polygons are then just `polygon_area`. `inset_polygon` applies a uniform
setback for a building line — reliable for convex-ish parcels and modest insets; a deep
inset on a sharp wedge will self-intersect and needs a real straight-skeleton.

### Judge your own precision honestly

The precision of a computed area depends on the input distances and bearings.
For an edge read off a drawing, repeat the measurement at several points,
check the scatter and report the tolerance. If the source drawing is missing
or out of date, report “not available” and explain why.

---

## Failure modes worth knowing

| Symptom | Cause |
|---|---|
| Closure error of tens of feet | Transposed digit in a distance, or a bearing quadrant flipped |
| Area off by a few hundred sq ft, closure fine | Curve segment added instead of subtracted |
| Bearing residual approaching 1° | Corner picked off a dimension line rather than the boundary |
| `widest_dark_run` returns `None` | Search band missed the line, or `min_width` set above the line weight |
| `fit_line_robust` fits nonsense | Search band caught a text block; narrow it, or raise `min_width` |
| Overlay looks right, areas are wrong | Baseline length wrong — check you used the recorded distance, not a scaled one |

## Rendering the source drawing

`pdftoppm` crops **in pixels at the requested dpi**, which is the clean way to zoom into
one corner of a large sheet:

```
pdftoppm -r 300 -x 2500 -y 3000 -W 3000 -H 2700 -png survey.pdf crop
```

Raising `-r` on a **vector** drawing recovers real detail. On a PDF that merely wraps a
**scan**, resolution is capped by the embedded raster — check with `pdfimages -list`
before rendering at 1000 dpi and wondering why the text is still illegible.

## Continual improvement

Keep examples reproducible from invented dimensions and check the curve sign
independently. Keep deeds, locations, owners and drawings in private storage.
