from collections import defaultdict
from datetime import datetime, time, timedelta


def hours_per_day(calendar, room):
    """Booked hours of *room* as ``{date: hours}``."""
    days = defaultdict(float)
    for booking in calendar.all():
        if booking.room != room or booking.cancelled:
            continue
        start = booking.start
        while start < booking.end:
            midnight = datetime.combine(start.date() + timedelta(days=1), time(), start.tzinfo)
            end = min(midnight, booking.end)
            days[start.date()] += (end - start).total_seconds() / 3600
            start = end
    return dict(days)
