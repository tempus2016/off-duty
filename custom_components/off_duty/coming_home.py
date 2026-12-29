"""Whether somebody is on the way home: for a holiday that started because everybody was away, and that then ends
a little earlier, so that the devices are ready when they walk in. Off unless somebody chose a distance.

ONLY A POSITION THAT SAYS SOMETHING COUNTS. It is read from the person, and there it has to have coordinates and an
accuracy of `MAX_ACCURACY` metres or better. A device tracker of a router has no coordinates, so it changes nothing.
The same coordinates again are no news. Each device tracker of a person is followed by itself: a phone and a tablet
that take turns do not look like somebody who travels.

SOMEBODY IS ON THE WAY HOME when all of this is true for one device tracker:

- It was outside the distance, in two positions one after the other, while Off Duty followed it in this holiday. Who
  works or stays near home is never on the way by that.
- It came nearer twice, one after the other. Nearer is a difference that is bigger than the accuracy of both positions
  together, and at least `STEP` metres. Smaller ones add up. One real step away starts the count again.
- The last position is within the distance.
- The positions were at most `RECENT` apart, and nobody went faster than `FASTEST` between them. A faster one is a
  jump of the GPS, or somebody in the air.

So one wrong position never ends a holiday, there or on the way back from it. Somebody who drives past can: Home
Assistant cannot know where a car is going. What happens then is in holidays.py.

PRIVATE. The positions, the distances and who it was are only here, in memory, while such a holiday runs. Nothing of
it is stored, logged, sent or shown, and the answer is only yes or no. After a restart or a reload everybody is
followed from the start: who was far away still is, and who was nearly home ends the holiday by arriving.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import ATTR_GPS_ACCURACY, ATTR_LATITUDE, ATTR_LONGITUDE, STATE_HOME
from homeassistant.core import HomeAssistant, State
from homeassistant.util.location import distance

from .rules import UNSEEN

HOME_ZONE = "zone.home"
MAX_ACCURACY = 500
STEP = 300
RECENT = timedelta(minutes=30)
# In metres a second: 216 km/h.
FASTEST = 60

type Place = tuple[float, float]


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _place(attributes: Any) -> Place | None:
    latitude, longitude = _number(attributes.get(ATTR_LATITUDE)), _number(attributes.get(ATTR_LONGITUDE))
    if latitude is None or longitude is None or abs(latitude) > 90 or abs(longitude) > 180:
        return None
    # The middle of nowhere: a home that was never set, or a device that does not know.
    return (latitude, longitude) if latitude or longitude else None


def _metres(one: Place, other: Place) -> float | None:
    return distance(*one, *other)


@dataclass(slots=True, repr=False)
class _Track:
    """Where one device tracker was. Without a `repr`, so that it cannot end up in a log by accident."""

    place: Place
    metres: float
    accuracy: float
    # When it came. None for the first one: it was there before Off Duty looked, nobody knows for how long.
    at: datetime | None = None
    # The newest coordinates, also of a step that was too small to count.
    seen: Place | None = None
    # How many positions in a row were outside the distance, until that is certain. And how many came nearer.
    out: int = 0
    nearer: int = 0


@dataclass(slots=True, repr=False)
class ComingHome:
    """Follows the persons of a holiday, in memory only."""

    _tracks: dict[tuple[str, str], _Track] = field(default_factory=dict)

    def forget(self) -> None:
        self._tracks.clear()

    def look(self, hass: HomeAssistant, people: Iterable[State], within: float) -> bool:
        """Whether one of these persons is on the way home now. `within` is in metres."""
        zone = hass.states.get(HOME_ZONE)
        home = _place(zone.attributes) if zone else None
        if home is None:
            return False
        # Everybody is looked at, also after a yes: the others have to be followed as well.
        return any([self._look_at(person, home, within) for person in people])

    def _look_at(self, person: State, home: Place, within: float) -> bool:
        place, accuracy = _place(person.attributes), _number(person.attributes.get(ATTR_GPS_ACCURACY))
        if person.state == STATE_HOME or person.state in UNSEEN or place is None:
            return False
        if accuracy is None or not 0 <= accuracy <= MAX_ACCURACY or (metres := _metres(place, home)) is None:
            return False
        key = (person.entity_id, str(person.attributes.get("source") or ""))
        outside = metres - accuracy > within
        old = self._tracks.get(key)
        if old is None:
            self._tracks[key] = _Track(place, metres, accuracy, seen=place, out=int(outside))
            return False
        if place == old.seen:
            return False
        old.seen = place
        new = _Track(place, metres, accuracy, person.last_updated, place)
        moved = _metres(place, old.place) or 0.0
        real = max(STEP, accuracy + old.accuracy)
        passed = (new.at - old.at).total_seconds() if new.at and old.at else None
        if passed is not None and moved > real and moved > FASTEST * max(passed, 1):
            # One of the two is wrong, and nobody knows which.
            new.out = old.out if old.out > 1 else int(outside)
            self._tracks[key] = new
            return False
        new.out = old.out if old.out > 1 else old.out + 1 if outside else 0
        if passed is None or passed > RECENT.total_seconds():
            self._tracks[key] = new
            return False
        if abs(old.metres - metres) <= real:
            # Too small to say anything. Later ones are held against the same position, so small steps add up.
            old.out = new.out
            return False
        new.nearer = old.nearer + 1 if metres < old.metres else 0
        self._tracks[key] = new
        return new.out > 1 and new.nearer > 1 and metres <= within
