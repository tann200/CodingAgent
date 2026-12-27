from datetime import date, datetime

import pytest

from booking import Calendar, Conflict, hours_per_day


def at(hour, day=1):
    return datetime(2026, 3, day, hour)


def test_overlap_is_refused():
    calendar = Calendar()
    calendar.book("blue", at(10), at(12))
    with pytest.raises(Conflict):
        calendar.book("blue", at(11), at(13))


def test_other_room_is_free():
    calendar = Calendar()
    calendar.book("blue", at(10), at(12))
    assert calendar.book("red", at(10), at(12)).id == 2


def test_hours():
    calendar = Calendar()
    calendar.book("blue", at(10), at(12))
    assert hours_per_day(calendar, "blue") == {date(2026, 3, 1): 2.0}
