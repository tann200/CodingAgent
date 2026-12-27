from .model import Booking, overlaps


class Conflict(Exception):
    """The room is taken."""


class Calendar:
    def __init__(self):
        self._bookings = {}
        self._next_id = 1

    def all(self):
        return list(self._bookings.values())

    def get(self, booking_id):
        return self._bookings[booking_id]

    def book(self, room, start, end):
        if end <= start:
            raise ValueError("a booking must end after it starts")
        self._check_free(room, start, end)
        booking = Booking(self._next_id, room, start, end)
        self._bookings[booking.id] = booking
        self._next_id += 1
        return booking

    def cancel(self, booking_id):
        self._bookings[booking_id].cancelled = True

    def move(self, booking_id, start, end):
        booking = self._bookings[booking_id]
        if end <= start:
            raise ValueError("a booking must end after it starts")
        self._check_free(booking.room, start, end, ignore=booking_id)
        booking.start, booking.end = start, end
        return booking

    def _check_free(self, room, start, end, ignore=None):
        for other in self._bookings.values():
            if other.cancelled or other.id == ignore:
                continue
            if other.room == room and overlaps(start, end, other.start, other.end):
                raise Conflict(f"{room} is taken by booking {other.id}")
