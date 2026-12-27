from dataclasses import dataclass
from datetime import datetime


@dataclass
class Booking:
    id: int
    room: str
    start: datetime
    end: datetime
    cancelled: bool = False


def overlaps(a_start, a_end, b_start, b_end):
    """Whether two periods collide."""
    return a_start <= b_start <= a_end or a_start <= b_end <= a_end
