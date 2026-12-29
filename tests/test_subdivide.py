"""SYNTHETIC subdivision with an encroached south side.

A 144 by 70 ft rectangle loses 14, 8 and 0 ft of depth at three stations.
The average depth hides the frontage shortfall at the west road.
"""

from __future__ import annotations

import pytest

from assethold.property.subdivide import Parcel


@pytest.fixture
def parcel() -> Parcel:
    return Parcel(stations=[0, 72, 144], depths=[56.0, 62.0, 70.0])


class TestArea:
    def test_trapezoidal_area_matches_hand_calculation(self, parcel):
        # 72 * (56 + 62)/2 = 4,248 and 72 * (62 + 70)/2 = 4,752.
        # Together 9,000 ft² / 9 = 1,000 yd².
        assert parcel.area_between(0, 72) == pytest.approx(4248)
        assert parcel.area_between(72, 144) == pytest.approx(4752)
        assert parcel.area_sqft == pytest.approx(9000)
        assert parcel.area_sqyd == pytest.approx(1000)

    def test_a_rectangle_is_the_degenerate_case(self):
        p = Parcel([0, 144], [70.0, 70.0])
        assert p.area_sqft == pytest.approx(144 * 70)  # constant depth

    def test_deficit_against_a_deed_area(self, parcel):
        # Rectangle 144 * 70 / 9 = 1,120 yd², less 1,000 yd² inside the fence.
        assert parcel.deficit_sqyd(1120) == pytest.approx(120)

    def test_deficit_as_a_depth_reads_better_than_an_area(self, parcel):
        # Lost area / width = 120 * 9 / 144 = 7.5 ft.
        assert parcel.mean_depth_lost(1120) == pytest.approx(7.5)

    def test_area_is_additive_across_an_arbitrary_cut(self, parcel):
        # Any cut must recover both trapezoids, 4,248 + 4,752 = 9,000.
        cut = 83.5
        assert parcel.area_between(0, cut) + parcel.area_between(cut, 144) == pytest.approx(9000)


class TestFrontageRule:
    def test_three_lots_fail_on_the_shallow_edge(self, parcel):
        # 56 / 3 * 0.3048 = 5.6896 m, short by 6 - 5.6896 = 0.3104 m.
        c = parcel.check_frontage(3, "west", minimum_m=6.0)
        assert not c.passes
        assert c.frontage_ft == pytest.approx(56 / 3)
        assert c.frontage_m == pytest.approx(5.6896)
        assert c.shortfall_m == pytest.approx(0.3104)

    def test_the_same_three_lots_pass_on_the_deep_edge(self, parcel):
        # 70 / 3 * 0.3048 = 7.112 m.
        c = parcel.check_frontage(3, "east", minimum_m=6.0)
        assert c.frontage_m == pytest.approx(7.112)
        assert c.passes

    def test_average_depth_would_have_passed_and_that_is_the_trap(self, parcel):
        # 9,000 / 144 = 62.5 ft. Three equal frontages would each be 6.35 m.
        mean_depth = parcel.area_sqft / parcel.width_ft
        assert mean_depth / 3 * 0.3048 == pytest.approx(6.35)
        assert not parcel.check_frontage(3, "west").passes

    def test_two_lots_clear_the_shallow_edge(self, parcel):
        # 56 / 2 = 28 ft, or 8.5344 m.
        c = parcel.check_frontage(2, "west", minimum_m=6.0)
        assert c.passes
        assert c.frontage_ft == pytest.approx(28)

    def test_edge_needed_says_how_short_the_survey_is(self, parcel):
        # 3 * 6 / 0.3048 = 59.0551 ft. Subtract 56 ft for the shortfall.
        c = parcel.check_frontage(3, "west", minimum_m=6.0)
        assert c.edge_needed_ft == pytest.approx(59.0551, abs=1e-4)
        assert c.edge_needed_ft - 56 == pytest.approx(3.0551, abs=1e-4)

    def test_max_lots_differs_between_the_two_edges(self, parcel):
        # Floor 56 * 0.3048 / 6 and 70 * 0.3048 / 6 independently.
        assert parcel.max_lots_on_edge("west") == 2
        assert parcel.max_lots_on_edge("east") == 3

    def test_a_looser_rule_restores_the_third_lot(self, parcel):
        # 56 / 3 * 0.3048 = 5.6896 m exceeds 5.5 m.
        assert parcel.check_frontage(3, "west", minimum_m=5.5).passes

    def test_zero_lots_is_rejected(self, parcel):
        with pytest.raises(ValueError):
            parcel.check_frontage(0, "west")


class TestDivision:
    def test_equal_area_line_is_not_the_proportional_midpoint(self, parcel):
        # West depth at x is 56 + x/12, so 56x + x²/24 = 2 * 9,000/5.
        # Completing the square gives x = sqrt(537984) - 672 = 61.473926.
        offset = parcel.equal_area_offset(2, 3)
        assert offset == pytest.approx(61.473926, abs=1e-5)
        assert offset != pytest.approx(144 * 2 / 5, abs=0.5)

    def test_equal_area_division_gives_five_matching_lots(self, parcel):
        # Each of 2 + 3 lots gets 1,000 / 5 = 200 yd².
        lots = parcel.divide(2, 3)
        assert len(lots) == 5
        areas = [lot.area_sqyd for lot in lots]
        assert all(a == pytest.approx(200, abs=1e-3) for a in areas)
        assert sum(areas) == pytest.approx(1000)

    def test_equal_areas_do_not_mean_equal_frontages(self, parcel):
        # Divide each road edge by its own count, 56/2 and 70/3.
        lots = parcel.divide(2, 3)
        west = [lot for lot in lots if lot.edge == "west"]
        east = [lot for lot in lots if lot.edge == "east"]
        assert west[0].frontage_ft == pytest.approx(28)
        assert east[0].frontage_ft == pytest.approx(70 / 3)
        assert west[0].area_sqyd == pytest.approx(east[0].area_sqyd)

    def test_every_lot_clears_the_rule_in_the_chosen_layout(self, parcel):
        for lot in parcel.divide(2, 3):
            assert lot.frontage_m >= 6.0

    def test_holding_the_line_on_a_title_boundary_gives_unequal_lots(self, parcel):
        # 4,248 / (9 * 2) = 236 yd² west and 4,752 / (9 * 3) = 176 yd² east.
        lots = parcel.divide(2, 3, equal_area=False, offset=72.0)
        assert [lot.area_sqyd for lot in lots] == pytest.approx([236, 236, 176, 176, 176])
        assert sum(lot.area_sqft for lot in lots) == pytest.approx(9000)

    def test_a_dividing_line_outside_the_parcel_is_rejected(self, parcel):
        with pytest.raises(ValueError):
            parcel.divide(2, 3, equal_area=False, offset=150.0)

    def test_lot_depth_reflects_which_side_of_the_line_it_is(self, parcel):
        # West x = sqrt(537984) - 672, east depth = 144 - x.
        lots = parcel.divide(2, 3)
        assert lots[0].depth_ft == pytest.approx(61.473926, abs=1e-5)
        assert lots[-1].depth_ft == pytest.approx(82.526074, abs=1e-5)
        assert lots[0].depth_ft + lots[-1].depth_ft == pytest.approx(144)


class TestCorners:
    def test_shared_corners_are_counted_once(self, parcel):
        """5 lots x 4 corners is 20; a surveyor sets 12."""
        assert parcel.corner_count(2, 3) == 12

    def test_a_single_lot_has_only_the_outer_corners(self, parcel):
        assert parcel.corner_count(1, 1) == 6


class TestConstruction:
    def test_mismatched_inputs_are_rejected(self):
        with pytest.raises(ValueError):
            Parcel([0, 72, 144], [56.0, 70.0])

    def test_unsorted_stations_are_rejected(self):
        with pytest.raises(ValueError):
            Parcel([0, 144, 72], [56.0, 62.0, 70.0])

    def test_a_negative_depth_is_rejected(self):
        with pytest.raises(ValueError):
            Parcel([0, 144], [56.0, -1.0])

    def test_depth_outside_the_parcel_is_rejected(self, parcel):
        with pytest.raises(ValueError):
            parcel.depth_at(200.0)

    def test_interpolation_is_linear_between_stations(self, parcel):
        # The first slope is 6/72, the second is 8/72.
        assert parcel.depth_at(36) == pytest.approx(59)
        assert parcel.depth_at(90) == pytest.approx(64)
