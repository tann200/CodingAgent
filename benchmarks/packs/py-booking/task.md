People complain about our room booking (package `booking`):

1. A meeting from 10:00 to 11:00 and another one from 11:00 to 12:00 in the same room: the second one is refused as a conflict. It must be accepted. Real overlaps must still be refused, also when one meeting lies completely inside the other.
2. When a booking is cancelled, its room stays blocked for that time.
3. The report of hours per day is wrong for meetings that run past midnight: all hours land on the first day. Each day must get only its own hours. Cancelled bookings do not count in the report, and days without hours are not listed.
4. Moving a booking to a new time fails with a conflict when the new time overlaps the old time of the same booking. If moving is refused because of another booking, the booking must keep its old time.

Find and fix the causes. Keep the public functions as they are.
