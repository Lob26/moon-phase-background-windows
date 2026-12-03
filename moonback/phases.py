"""The name of the Moon's phase: New Moon, Waxing Crescent, First Quarter, ...

Pure, like moondata and events, and derived entirely from the ephemeris. The
four principal phases are instants, so each is found in the table rather than
inferred from illumination bands:

* **New Moon** is where NASA's age column resets to zero. That is the
  definition of age, so the instant is exact to the hour and needs no
  threshold.
* **Full Moon** is the illumination peak ``events.full_moons`` already finds,
  so "Full Moon" and "Supermoon" always label the same hours.
* **First and Last Quarter** are where illumination crosses 50%, rising or
  falling.

Between them the name follows from which side of 50% the Moon is on and which
way illumination is moving. Fixed illumination bands (a "quarter" being
anything from 35% to 66%, as some tools do) name a whole week "First Quarter";
the instants above keep it to the night it happens.
"""

from __future__ import annotations

from datetime import datetime

from .events import EVENT_WINDOW, full_moons
from .moondata import MoonHour

NEW_MOON = "New Moon"
WAXING_CRESCENT = "Waxing Crescent"
FIRST_QUARTER = "First Quarter"
WAXING_GIBBOUS = "Waxing Gibbous"
FULL_MOON = "Full Moon"
WANING_GIBBOUS = "Waning Gibbous"
LAST_QUARTER = "Last Quarter"
WANING_CRESCENT = "Waning Crescent"

_HALF_LIT = 50.0

#: The ephemeris is hourly, so an instant is nearer the later row when it is
#: no more than half an hour before it.
_HALF_ROW_HOURS = 0.5


def principal_phases(rows: tuple[MoonHour, ...]) -> tuple[tuple[datetime, str], ...]:
    """Every New Moon, First Quarter, Full Moon and Last Quarter in ``rows``, in order.

    Each instant is snapped to the row nearest it, so it is at most half an
    hour out. One at the very edge of the table can be missed, the same edge
    effect as ``events.full_moons``.
    """
    found: list[tuple[datetime, str]] = [(peak.at, FULL_MOON) for peak in full_moons(rows)]

    for before, after in zip(rows, rows[1:], strict=False):
        if after.cycle_age_days < before.cycle_age_days:
            # Age is days since the new moon, so ``after`` is that long past it.
            # Whichever row is nearer the reset is the new-moon hour.
            hours_past = after.cycle_age_days * 24
            nearer = after if hours_past <= _HALF_ROW_HOURS else before
            found.append((nearer.at, NEW_MOON))

        rising = after.illumination_pct > before.illumination_pct
        below, above = (before, after) if rising else (after, before)
        if below.illumination_pct < _HALF_LIT <= above.illumination_pct:
            nearer = min(
                (before, after), key=lambda row: abs(row.illumination_pct - _HALF_LIT)
            )
            found.append((nearer.at, FIRST_QUARTER if rising else LAST_QUARTER))

    return tuple(sorted(found))


def phase_name(rows: tuple[MoonHour, ...], index: int) -> str:
    """The phase name for ``rows[index]``.

    A principal phase names every hour within ``events.EVENT_WINDOW`` of its
    instant, the same "tonight" window the supermoon label uses. Every other
    hour is a crescent or a gibbous, waxing or waning.
    """
    hour = rows[index]
    for instant, name in principal_phases(rows):
        if abs(instant - hour.at) <= EVENT_WINDOW:
            return name

    # Compare the neighbours rather than the age: age measures from the last
    # new moon, but the synodic month varies by up to 13 hours, so no fixed
    # age marks the full moon.
    previous = rows[max(index - 1, 0)]
    following = rows[min(index + 1, len(rows) - 1)]
    waxing = following.illumination_pct > previous.illumination_pct
    if hour.illumination_pct < _HALF_LIT:
        return WAXING_CRESCENT if waxing else WANING_CRESCENT
    return WAXING_GIBBOUS if waxing else WANING_GIBBOUS
