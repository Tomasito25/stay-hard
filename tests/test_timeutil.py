import unittest
from datetime import datetime, time
from zoneinfo import ZoneInfo

from focus.timeutil import day_key, day_start_ts, format_duration, next_day_boundary

MADRID = ZoneInfo("Europe/Madrid")
MIDNIGHT = time(0, 0)


def ts(*args: int) -> float:
    """Instante a partir de una hora local de Madrid."""
    return datetime(*args, tzinfo=MADRID).timestamp()


class DayKey(unittest.TestCase):
    def test_midnight_start(self) -> None:
        self.assertEqual(day_key(ts(2026, 11, 24, 23, 59, 59), MADRID, MIDNIGHT), "2026-11-24")
        self.assertEqual(day_key(ts(2026, 11, 25, 0, 0, 0), MADRID, MIDNIGHT), "2026-11-25")

    def test_day_starting_at_four(self) -> None:
        four = time(4, 0)
        self.assertEqual(day_key(ts(2026, 11, 25, 3, 59), MADRID, four), "2026-11-24")
        self.assertEqual(day_key(ts(2026, 11, 25, 4, 0), MADRID, four), "2026-11-25")

    def test_crossing_new_year(self) -> None:
        self.assertEqual(day_key(ts(2027, 1, 1, 0, 30), MADRID, time(4, 0)), "2026-12-31")


class Boundaries(unittest.TestCase):
    def test_next_boundary_normal_day(self) -> None:
        self.assertEqual(next_day_boundary(ts(2026, 11, 24, 15, 0), MADRID, MIDNIGHT), ts(2026, 11, 25, 0, 0))

    def test_boundary_exactly_at_start_goes_to_next_day(self) -> None:
        start = ts(2026, 11, 25, 0, 0)
        self.assertEqual(next_day_boundary(start, MADRID, MIDNIGHT), ts(2026, 11, 26, 0, 0))

    def test_spring_forward_day_has_23_hours(self) -> None:
        # 29-03-2026: en Madrid se pasa de 02:00 a 03:00.
        start = ts(2026, 3, 29, 0, 0)
        end = next_day_boundary(start, MADRID, MIDNIGHT)
        self.assertEqual(end - start, 23 * 3600)

    def test_fall_back_day_has_25_hours(self) -> None:
        # 25-10-2026: en Madrid se vuelve de 03:00 a 02:00.
        start = ts(2026, 10, 25, 0, 0)
        end = next_day_boundary(start, MADRID, MIDNIGHT)
        self.assertEqual(end - start, 25 * 3600)

    def test_day_start_that_does_not_exist(self) -> None:
        # Con el día empezando a las 02:30, el 29-03-2026 esa hora no existe.
        half_past_two = time(2, 30)
        before = ts(2026, 3, 28, 12, 0)
        boundary = next_day_boundary(before, MADRID, half_past_two)
        self.assertGreater(boundary, before)
        self.assertEqual(day_key(boundary - 1, MADRID, half_past_two), "2026-03-28")
        self.assertEqual(day_key(boundary, MADRID, half_past_two), "2026-03-29")

    def test_day_start_in_repeated_hour_never_goes_back(self) -> None:
        # Con el día empezando a las 02:30, el 25-10-2026 esa hora ocurre dos veces.
        # El día empieza la primera vez y no «vuelve» al día anterior en la segunda.
        half_past_two = time(2, 30)
        first = datetime(2026, 10, 25, 2, 30, tzinfo=MADRID, fold=0).timestamp()
        second = datetime(2026, 10, 25, 2, 15, tzinfo=MADRID, fold=1).timestamp()  # ya en horario de invierno
        self.assertLess(first, second)
        self.assertEqual(day_key(first - 1, MADRID, half_past_two), "2026-10-24")
        self.assertEqual(day_key(first, MADRID, half_past_two), "2026-10-25")
        self.assertEqual(day_key(second, MADRID, half_past_two), "2026-10-25")
        self.assertEqual(next_day_boundary(first - 1, MADRID, half_past_two), first)

    def test_days_are_monotonic_around_both_changes(self) -> None:
        for day_start in (MIDNIGHT, time(2, 30), time(4, 0)):
            for start in (ts(2026, 3, 28, 12, 0), ts(2026, 10, 24, 12, 0)):
                keys = [day_key(start + 60 * i, MADRID, day_start) for i in range(48 * 60)]
                self.assertEqual(keys, sorted(keys), f"día no monótono con inicio {day_start}")

    def test_day_start_ts_matches_day_key(self) -> None:
        four = time(4, 0)
        start = day_start_ts(datetime(2026, 11, 24).date(), MADRID, four)
        self.assertEqual(day_key(start, MADRID, four), "2026-11-24")
        self.assertEqual(day_key(start - 1, MADRID, four), "2026-11-23")


class Durations(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(format_duration(40), "40 s")
        self.assertEqual(format_duration(61), "1 min")
        self.assertEqual(format_duration(3700), "1 h 01 min")


if __name__ == "__main__":
    unittest.main()
