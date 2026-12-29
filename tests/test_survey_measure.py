"""Unit tests for parcel measurement from deed calls and survey drawings.

SYNTHETIC fixtures. The area follows from a rectangle, a triangle and a sector.
All distances are in feet. Rotation leaves the closure and area unchanged.

No fixture files: the PNG reader is exercised against rasters this test encodes
itself, so there is nothing to keep in sync.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

import pytest

from assethold.property.survey_measure import (
    Canvas,
    GrayImage,
    RasterFrame,
    acres,
    circular_segment_area,
    closure_error,
    fit_line_robust,
    inset_polygon,
    parse_bearing,
    polygon_area,
    read_png_gray,
    segment_intersection,
    to_baseline_frame,
    traverse,
    widest_dark_run,
)


# ---------------------------------------------------------------------------
# Bearings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        # D + M/60 + S/3600, reflected about 180 or 360 for each quadrant.
        ("N 12-15-36 E", 12.26),
        ("S 37-30-18 E", 142.495),
        ("S 20-06-36 W", 200.11),
        ("N 00-12-18 E", 0.205),
        ("N 45-29-42 W", 314.505),
        # Formatting the module has to tolerate, same angle each time.
        ("N45E", 45.0),
        ("n 45 00 00 e", 45.0),
        ("N45°00'00\"E", 45.0),
    ],
)
def test_parse_bearing_quadrants(text, expected):
    assert parse_bearing(text) == pytest.approx(expected, abs=1e-4)


def test_parse_bearing_covers_all_four_quadrants():
    """A 45 degree call must land in the right quadrant, not merely 45 off north."""
    assert parse_bearing("N 45 E") == pytest.approx(45.0)
    assert parse_bearing("S 45 E") == pytest.approx(135.0)
    assert parse_bearing("S 45 W") == pytest.approx(225.0)
    assert parse_bearing("N 45 W") == pytest.approx(315.0)


@pytest.mark.parametrize("bad", ["", "E 10 N", "N 91-00-00 E", "N 12-15-36", "north"])
def test_parse_bearing_rejects_nonsense(bad):
    with pytest.raises(ValueError):
        parse_bearing(bad)


# ---------------------------------------------------------------------------
# SYNTHETIC traverse. Rotate a 200 by 150 rectangle 30 degrees anticlockwise.
# Starting just past the cut-back, walk clockwise. The west side includes the
# chord of an inward 60 degree arc. Its chord equals its radius (48 ft).
# ---------------------------------------------------------------------------

CALLS = [
    ("N 60 E", 190),
    ("S 30 E", 150),
    ("S 60 W", 200),
    ("N 30 W", 48),
    ("N 30 W", 92),
    ("N 15 E", 10 * math.sqrt(2)),
]


def test_cut_back_traverse_closes():
    # In the unrotated frame, x = 190 - 200 + 10, y = -150 + 48 + 92 + 10.
    # The first leg projects to (190 cos 30°, 190 sin 30°).
    points = traverse(CALLS)
    assert points[1] == pytest.approx((95 * math.sqrt(3), 95))
    assert closure_error(points) == pytest.approx(0, abs=1e-9)


def test_area_with_inward_arc_and_cut_back():
    # Chord polygon = 200 * 150 - 10 * 10 / 2 = 29,950.
    # Subtract a sixth of a circle less an equilateral triangle of side 48.
    # 29,950 - (384π - 576√3) = 29,741.289686 ft². Divide by 43,560 for acres.
    chord_area = polygon_area(traverse(CALLS))
    assert chord_area == pytest.approx(29950, abs=1e-8)
    area = chord_area - circular_segment_area(48, 16 * math.pi)
    assert area == pytest.approx(29741.289686, abs=1e-6)
    assert acres(area) == pytest.approx(0.682766063, abs=1e-9)


def test_curve_correction_is_not_negligible_but_is_small():
    # Arc = 2π * 48 / 6. Reversing the sign adds 2 * (384π - 576√3).
    segment = circular_segment_area(48, 16 * math.pi)
    assert segment == pytest.approx(208.710314, abs=1e-6)
    wrong_sign = polygon_area(traverse(CALLS)) + segment
    assert wrong_sign - 29741.289686 == pytest.approx(417.420628, abs=1e-6)


def test_transcription_error_is_caught_by_closure():
    # Transposing two digits shortens just one leg by 150 - 105 = 45 ft.
    corrupted = list(CALLS)
    corrupted[1] = ("S 30 E", 105)
    assert closure_error(traverse(corrupted)) == pytest.approx(45, abs=1e-9)


def test_polygon_area_ignores_a_repeated_closing_vertex():
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert polygon_area(square) == pytest.approx(100.0)
    assert polygon_area(square + [(0.0, 0.0)]) == pytest.approx(100.0)


def test_polygon_area_is_orientation_independent():
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert polygon_area(square) == pytest.approx(polygon_area(square[::-1]))


def test_acres_conversion():
    assert acres(43560.0) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Baseline frame
# ---------------------------------------------------------------------------


def test_to_baseline_frame_puts_the_baseline_on_the_u_axis():
    points = traverse(CALLS)
    pob, ne, se = points[0], points[1], points[2]
    uv = to_baseline_frame([pob, ne, se], origin=ne, along=se, interior=pob)
    ne_uv, se_uv = uv[1], uv[2]
    assert ne_uv == pytest.approx((0.0, 0.0), abs=1e-6)
    assert se_uv[0] == pytest.approx(150, abs=1e-6)
    assert se_uv[1] == pytest.approx(0.0, abs=1e-6)
    # The first side runs perpendicular to the 150 ft baseline for 200 - 10 ft.
    assert uv[0] == pytest.approx((0, 190), abs=1e-6)


def test_baseline_frame_preserves_area():
    """A rotation and translation must not change the acreage."""
    points = traverse(CALLS)[:-1]
    uv = to_baseline_frame(points, origin=points[1], along=points[2], interior=points[0])
    # 200 * 150 - 10² / 2, unchanged by the change of frame.
    assert polygon_area(uv) == pytest.approx(29950, rel=1e-9)


# ---------------------------------------------------------------------------
# Raster registration
# ---------------------------------------------------------------------------


def _frame(origin=(100.0, 100.0), end=(100.0, 600.0), baseline=250.0, interior=(0.0, 350.0)):
    return RasterFrame(
        origin_px=origin, end_px=end, baseline_ft=baseline, interior_px=interior
    )


def test_raster_frame_scale_and_roundtrip():
    frame = _frame()
    assert frame.scale_px_per_ft == pytest.approx(2.0)
    for u, v in [(0.0, 0.0), (250.0, 0.0), (125.0, 40.0), (10.0, -5.0)]:
        x, y = frame.to_px(u, v)
        assert frame.to_uv(x, y) == pytest.approx((u, v), abs=1e-9)


def test_raster_frame_v_axis_points_at_the_interior():
    """The perpendicular is flipped to face the parcel, not away from it."""
    frame = _frame(interior=(0.0, 350.0))
    x, y = frame.to_px(125.0, 50.0)
    assert x < 100.0  # interior lies to the left of a baseline running down-screen
    flipped = _frame(interior=(500.0, 350.0))
    x2, _ = flipped.to_px(125.0, 50.0)
    assert x2 > 100.0


def test_raster_frame_bearing_check_accepts_a_good_registration():
    """A baseline drawn due south reads as a S00E bearing with north up."""
    frame = _frame()
    assert frame.bearing_deg() == pytest.approx(180.0)
    assert frame.check_bearing("S 00-00-00 E") == pytest.approx(0.0, abs=1e-9)


def test_raster_frame_bearing_check_rejects_a_bad_registration():
    """Mis-picked corners are the failure mode this guard exists for."""
    frame = _frame(end=(160.0, 600.0))  # corner off by 60 px, ~7 degrees
    with pytest.raises(ValueError, match="differs from recorded"):
        frame.check_bearing("S 00-00-00 E")
    assert frame.residuals["S 00-00-00 E"] > 5.0


def test_raster_frame_rejects_a_degenerate_baseline():
    with pytest.raises(ValueError):
        RasterFrame((0.0, 0.0), (0.0, 0.0), 100.0, (1.0, 1.0))
    with pytest.raises(ValueError):
        RasterFrame((0.0, 0.0), (0.0, 10.0), 0.0, (1.0, 1.0))


# ---------------------------------------------------------------------------
# PNG reading and line finding
# ---------------------------------------------------------------------------


def _write_png(path: Path, width: int, height: int, pixels, filter_type: int = 0) -> None:
    """Encode an 8-bit greyscale PNG, optionally exercising a row filter."""
    rows = []
    prev = bytearray(width)
    for y in range(height):
        line = bytearray(pixels[y * width : (y + 1) * width])
        if filter_type == 0:
            encoded = bytes(line)
        elif filter_type == 1:
            encoded = bytes(
                [(line[i] - (line[i - 1] if i else 0)) & 0xFF for i in range(width)]
            )
        elif filter_type == 2:
            encoded = bytes([(line[i] - prev[i]) & 0xFF for i in range(width)])
        else:
            raise ValueError(filter_type)
        rows.append(bytes([filter_type]) + encoded)
        prev = line
    raw = b"".join(rows)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


@pytest.mark.parametrize("filter_type", [0, 1, 2])
def test_read_png_gray_roundtrip_across_filters(tmp_path, filter_type):
    width, height = 9, 5
    pixels = bytearray((x * 20 + y * 3) % 256 for y in range(height) for x in range(width))
    path = tmp_path / f"f{filter_type}.png"
    _write_png(path, width, height, pixels, filter_type)
    img = read_png_gray(path)
    assert (img.width, img.height) == (width, height)
    assert img.data == pixels


def test_read_png_gray_rejects_a_non_png(tmp_path):
    path = tmp_path / "not.png"
    path.write_bytes(b"just some bytes")
    with pytest.raises(ValueError, match="not a PNG"):
        read_png_gray(path)


def test_gray_image_sampling_outside_the_raster_reads_as_background():
    img = GrayImage(2, 2, bytearray([0, 0, 0, 0]))
    assert img.at(0, 0) == 0
    assert img.at(-1, 0) == 255
    assert img.at(0, 99) == 255


def test_widest_dark_run_prefers_the_heavy_line():
    """Boundary line work is plotted heavier than dimension leaders beside it."""
    width, height = 40, 1
    row = bytearray([255] * width)
    for x in range(5, 7):  # thin leader, 2 px
        row[x] = 0
    for x in range(20, 27):  # boundary, 7 px
        row[x] = 0
    img = GrayImage(width, height, row)
    centre, thickness = widest_dark_run(img, fixed=0, lo=0, hi=width)
    assert thickness == 7
    assert centre == pytest.approx(23.0)


def test_widest_dark_run_returns_none_when_nothing_qualifies():
    img = GrayImage(10, 1, bytearray([255] * 10))
    assert widest_dark_run(img, fixed=0, lo=0, hi=10) is None


def test_fit_line_robust_recovers_a_line_despite_outliers():
    clean = [(t, 3.0 * t + 7.0) for t in range(60)]
    noise = [(5.0, 900.0), (17.0, -400.0), (44.0, 1200.0)]  # stray text in the window
    m, c, kept = fit_line_robust(clean + noise)
    assert m == pytest.approx(3.0, abs=1e-6)
    assert c == pytest.approx(7.0, abs=1e-6)
    assert kept == len(clean)


def test_fit_line_robust_needs_two_points():
    with pytest.raises(ValueError):
        fit_line_robust([(0.0, 0.0)])


def test_scan_profile_reports_wall_stations_in_feet():
    """A wall drawn across the sheet must be found at its true station."""
    width = height = 200
    pixels = bytearray([255] * (width * height))
    for y in range(height):  # a vertical dark line at x = 150 px
        for x in (149, 150, 151):
            pixels[y * width + x] = 0
    img = GrayImage(width, height, pixels)
    # Baseline runs left to right along the top: 100 px == 50 ft, so 2 px/ft.
    frame = RasterFrame(
        origin_px=(50.0, 10.0), end_px=(150.0, 10.0), baseline_ft=50.0,
        interior_px=(100.0, 100.0),
    )
    hits = frame.scan_profile(img, fixed=20.0, axis="u", lo=0.0, hi=60.0)
    assert len(hits) == 1
    start, end = hits[0]
    assert (start + end) / 2 == pytest.approx(50.0, abs=0.5)  # (150-50)/2 px per ft


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


def test_segment_intersection_and_parallel_case():
    hit = segment_intersection((0.0, 0.0), (10.0, 0.0), (5.0, -5.0), (5.0, 5.0))
    assert hit == pytest.approx((5.0, 0.0))
    assert segment_intersection((0.0, 0.0), (10.0, 0.0), (0.0, 1.0), (10.0, 1.0)) is None


def test_inset_polygon_shrinks_a_square_by_the_setback():
    square = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    inner = inset_polygon(square, 10.0)
    assert polygon_area(inner) == pytest.approx(80.0 * 80.0, abs=1e-6)


def test_inset_polygon_is_orientation_independent():
    square = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert polygon_area(inset_polygon(square, 10.0)) == pytest.approx(
        polygon_area(inset_polygon(square[::-1], 10.0)), rel=1e-9
    )


def test_inset_polygon_needs_a_polygon():
    with pytest.raises(ValueError):
        inset_polygon([(0.0, 0.0), (1.0, 1.0)], 1.0)


# ---------------------------------------------------------------------------
# Overlay rendering
# ---------------------------------------------------------------------------

RED = (255, 0, 0)


def _blank_canvas(size: int = 40) -> Canvas:
    return Canvas.from_gray(GrayImage(size, size, bytearray([255] * (size * size))))


def _pixel(canvas: Canvas, x: int, y: int):
    i = 3 * (y * canvas.width + x)
    return tuple(canvas.data[i : i + 3])


def test_canvas_from_gray_expands_to_rgb():
    canvas = Canvas.from_gray(GrayImage(2, 1, bytearray([0, 128])))
    assert _pixel(canvas, 0, 0) == (0, 0, 0)
    assert _pixel(canvas, 1, 0) == (128, 128, 128)


def test_canvas_line_and_clipping_off_canvas():
    canvas = _blank_canvas()
    canvas.line((5.0, 5.0), (5.0, 15.0), RED)
    assert _pixel(canvas, 5, 10) == RED
    assert _pixel(canvas, 6, 10) == (255, 255, 255)
    canvas.line((-50.0, -50.0), (-40.0, -40.0), RED)  # must not raise


def test_canvas_dashed_line_leaves_gaps():
    canvas = _blank_canvas()
    canvas.line((0.0, 3.0), (39.0, 3.0), RED, dash=4)
    painted = [x for x in range(40) if _pixel(canvas, x, 3) == RED]
    assert painted, "dashed line painted nothing"
    assert len(painted) < 40, "dashed line painted every pixel"


def test_canvas_polygon_closes_the_figure():
    canvas = _blank_canvas()
    square = [(5.0, 5.0), (15.0, 5.0), (15.0, 15.0), (5.0, 15.0)]
    canvas.polygon(square, RED)
    for x, y in [(10, 5), (15, 10), (10, 15), (5, 10)]:  # all four edges drawn
        assert _pixel(canvas, x, y) == RED
    assert _pixel(canvas, 10, 10) == (255, 255, 255)  # outline only, not filled


def test_canvas_shade_fills_inside_only_and_blends():
    canvas = _blank_canvas()
    square = [(10.0, 10.0), (30.0, 10.0), (30.0, 30.0), (10.0, 30.0)]
    canvas.shade(square, (0, 0, 255), alpha=0.5)
    inside = _pixel(canvas, 20, 20)
    assert inside[2] == 255 and inside[0] < 200  # tinted blue, not opaque
    assert _pixel(canvas, 5, 20) == (255, 255, 255)  # outside untouched
    assert _pixel(canvas, 35, 20) == (255, 255, 255)


def test_canvas_shade_rejects_bad_arguments():
    canvas = _blank_canvas()
    with pytest.raises(ValueError):
        canvas.shade([(0.0, 0.0), (1.0, 1.0)], RED)
    with pytest.raises(ValueError):
        canvas.shade([(0.0, 0.0), (5.0, 0.0), (5.0, 5.0)], RED, alpha=1.5)


def test_canvas_save_png_roundtrips_through_the_reader(tmp_path):
    """The writer and the reader must agree, or an overlay cannot be re-opened."""
    canvas = _blank_canvas(12)
    canvas.line((0.0, 6.0), (11.0, 6.0), (0, 0, 0))
    path = tmp_path / "overlay.png"
    canvas.save_png(path)
    reopened = read_png_gray(path)
    assert (reopened.width, reopened.height) == (12, 12)
    assert reopened.at(5, 6) == 0
    assert reopened.at(5, 2) == 255
