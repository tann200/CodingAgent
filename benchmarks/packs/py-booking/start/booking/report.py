from collections import defaultdict


def hours_per_day(calendar, room):
    """Booked hours of *room* as ``{date: hours}``."""
    days = defaultdict(float)
    for booking in calendar.all():
        if booking.room == room:
            days[booking.start.date()] += (booking.end - booking.start).total_seconds() / 3600
    return dict(days)
