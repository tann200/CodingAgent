from datetime import date, datetime

from booking import Calendar, Conflict, hours_per_day


def at(hour, day=1, minute=0):
    return datetime(2026, 3, day, hour, minute)


def refused(action):
    try:
        action()
    except Conflict:
        return True
    return False


def touching():
    c = Calendar()
    c.book("blue", at(10), at(11))
    c.book("blue", at(11), at(12))
    c.book("blue", at(9), at(10))
    return len(c.all()) == 3


def overlap():
    c = Calendar()
    c.book("blue", at(10), at(12))
    return refused(lambda: c.book("blue", at(11), at(13))) and refused(lambda: c.book("blue", at(9), at(11)))


def inside():
    c = Calendar()
    c.book("blue", at(10), at(11))
    d = Calendar()
    d.book("blue", at(9), at(12))
    return refused(lambda: c.book("blue", at(9), at(12))) and refused(lambda: d.book("blue", at(10), at(11)))


def cancelled():
    c = Calendar()
    c.cancel(c.book("blue", at(10), at(11)).id)
    c.book("blue", at(10), at(11))
    return refused(lambda: c.book("blue", at(10), at(11)))


def midnight():
    c = Calendar()
    c.book("blue", at(22), at(1, 2, 30))
    return hours_per_day(c, "blue") == {date(2026, 3, 1): 2.0, date(2026, 3, 2): 1.5}


def three_days():
    c = Calendar()
    c.book("blue", at(20), at(6, 3))
    return hours_per_day(c, "blue") == {date(2026, 3, 1): 4.0, date(2026, 3, 2): 24.0, date(2026, 3, 3): 6.0}


def ends_at_midnight():
    c = Calendar()
    c.book("blue", at(22), at(0, 2))
    return hours_per_day(c, "blue") == {date(2026, 3, 1): 2.0}


def report_without_cancelled():
    c = Calendar()
    c.cancel(c.book("blue", at(10), at(11)).id)
    c.book("red", at(10), at(11))
    return hours_per_day(c, "blue") == {}


def move_over_itself():
    c = Calendar()
    b = c.book("blue", at(10), at(12))
    c.move(b.id, at(11), at(13))
    return (c.get(b.id).start, c.get(b.id).end) == (at(11), at(13))


def refused_move_changes_nothing():
    c = Calendar()
    b = c.book("blue", at(10), at(12))
    c.book("blue", at(14), at(16))
    return refused(lambda: c.move(b.id, at(13), at(15))) and (c.get(b.id).start, c.get(b.id).end) == (at(10), at(12))


for check in (touching, overlap, inside, cancelled, midnight, three_days, ends_at_midnight, report_without_cancelled,
              move_over_itself, refused_move_changes_nothing):
    try:
        good = check()
    except Exception:
        good = False
    print("CHECK", check.__name__, "ok" if good else "fail")
