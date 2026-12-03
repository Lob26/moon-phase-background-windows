"""Phase names: the principal phases are instants found in the data, not bands."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import groupby

import pytest

from moonback.events import full_moons
from moonback.moondata import format_caption, parse_mooninfo
from moonback.phases import (
    FIRST_QUARTER,
    FULL_MOON,
    LAST_QUARTER,
    NEW_MOON,
    WANING_CRESCENT,
    WANING_GIBBOUS,
    WAXING_CRESCENT,
    WAXING_GIBBOUS,
    phase_name,
    principal_phases,
)

from .conftest import REPO_ROOT, make_hour

START = datetime(2026, 1, 1, tzinfo=UTC)
CYCLE = (NEW_MOON, FIRST_QUARTER, FULL_MOON, LAST_QUARTER)


@pytest.fixture(scope="module")
def rows_2026():
    return parse_mooninfo((REPO_ROOT / "data" / "mooninfo_2026.txt").read_text(encoding="utf-8"))


def index_of(rows, at: datetime) -> int:
    return next(i for i, row in enumerate(rows) if row.at == at)


def table(illumination: list[float], ages: list[float] | None = None):
    ages = ages or [7.0] * len(illumination)
    return tuple(
        make_hour(START + timedelta(hours=i), pct, age)
        for i, (pct, age) in enumerate(zip(illumination, ages, strict=True))
    )


class TestPrincipalPhases2026:
    def test_they_follow_the_cycle_without_a_gap_or_a_repeat(self, rows_2026) -> None:
        # One missed or doubled crossing anywhere in the year breaks this, and
        # a doubled crossing is exactly what noise around 50% would cause.
        names = [name for _, name in principal_phases(rows_2026)]
        start = CYCLE.index(names[0])
        expected = [CYCLE[(start + i) % 4] for i in range(len(names))]
        assert names == expected

    def test_a_year_has_a_lunation_of_each(self, rows_2026) -> None:
        names = [name for _, name in principal_phases(rows_2026)]
        for name in CYCLE:
            assert 12 <= names.count(name) <= 13, name

    @pytest.mark.parametrize(
        ("published", "name"),
        [
            # USNO, January 2026, UTC.
            (datetime(2026, 1, 10, 15, 48, tzinfo=UTC), LAST_QUARTER),
            (datetime(2026, 1, 18, 19, 52, tzinfo=UTC), NEW_MOON),
            (datetime(2026, 1, 26, 4, 47, tzinfo=UTC), FIRST_QUARTER),
        ],
    )
    def test_instants_land_on_the_published_hour(self, rows_2026, published, name) -> None:
        instants = [at for at, found in principal_phases(rows_2026) if found == name]
        assert min(abs(at - published) for at in instants) <= timedelta(minutes=30)

    def test_the_full_moon_is_the_same_hour_the_supermoon_label_uses(self, rows_2026) -> None:
        fulls = [at for at, name in principal_phases(rows_2026) if name == FULL_MOON]
        assert fulls == [peak.at for peak in full_moons(rows_2026)]


class TestPhaseName2026:
    def test_a_principal_name_covers_one_night_not_a_week(self, rows_2026) -> None:
        names = [phase_name(rows_2026, i) for i in range(24 * 40)]
        for name in CYCLE:
            runs = [len(list(hours)) for found, hours in groupby(names) if found == name]
            assert runs, name
            assert max(runs) <= 25, f"{name} held for {max(runs)} hours"

    def test_the_window_closes_after_twelve_hours(self, rows_2026) -> None:
        first_quarter = datetime(2026, 1, 26, 5, tzinfo=UTC)
        at = index_of(rows_2026, first_quarter)

        assert phase_name(rows_2026, at + 12) == FIRST_QUARTER
        assert phase_name(rows_2026, at - 12) == FIRST_QUARTER
        assert phase_name(rows_2026, at + 13) == WAXING_GIBBOUS
        assert phase_name(rows_2026, at - 13) == WAXING_CRESCENT

    @pytest.mark.parametrize(
        ("moment", "name"),
        [
            (datetime(2026, 1, 6, tzinfo=UTC), WANING_GIBBOUS),
            (datetime(2026, 1, 14, tzinfo=UTC), WANING_CRESCENT),
            (datetime(2026, 1, 22, tzinfo=UTC), WAXING_CRESCENT),
            (datetime(2026, 1, 29, tzinfo=UTC), WAXING_GIBBOUS),
        ],
    )
    def test_the_intermediate_phases(self, rows_2026, moment, name) -> None:
        assert phase_name(rows_2026, index_of(rows_2026, moment)) == name

    def test_the_first_and_last_hours_of_the_year_have_a_name(self, rows_2026) -> None:
        # One-sided neighbours at the edges: must not index out of range.
        assert phase_name(rows_2026, 0) in {WAXING_GIBBOUS, FULL_MOON}
        assert phase_name(rows_2026, len(rows_2026) - 1)


class TestEdgeCases:
    def test_a_value_of_exactly_fifty_is_one_crossing_not_two(self) -> None:
        rows = table([49.9, 50.0, 50.1])
        assert [name for _, name in principal_phases(rows)] == [FIRST_QUARTER]

    def test_a_plateau_at_fifty_is_not_a_crossing(self) -> None:
        rows = table([50.0, 50.0, 50.0])
        assert principal_phases(rows) == ()

    def test_falling_through_fifty_is_last_quarter(self) -> None:
        rows = table([50.4, 49.9, 49.4])
        assert principal_phases(rows) == ((rows[1].at, LAST_QUARTER),)

    @pytest.mark.parametrize(
        ("age_after", "expected_row"),
        [
            (0.01, 1),  # 14 minutes past: the later row is nearer
            (0.03, 0),  # 43 minutes past: the earlier row is nearer
        ],
    )
    def test_the_new_moon_snaps_to_the_nearer_row(self, age_after, expected_row) -> None:
        rows = table([0.1, 0.1], ages=[29.5, age_after])
        assert principal_phases(rows) == ((rows[expected_row].at, NEW_MOON),)

    def test_a_single_row_table_still_has_a_name(self) -> None:
        assert phase_name(table([30.0]), 0) in {WAXING_CRESCENT, WANING_CRESCENT}


class TestCaption:
    def test_the_phase_name_leads(self) -> None:
        hour = make_hour(START, 99.81, 15.0)
        assert format_caption(hour, "Micromoon", phase=FULL_MOON) == (
            "Full Moon - Phase: 99.81% Days: 15.000 - Micromoon"
        )

    def test_no_phase_name_leaves_the_caption_unchanged(self) -> None:
        hour = make_hour(START, 91.4, 11.928)
        assert format_caption(hour, None, phase=None) == "Phase: 91.40% Days: 11.928"
