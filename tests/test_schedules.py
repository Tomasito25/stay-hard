"""Horarios: días, medianoche, cambios de hora y qué cuenta como relajar."""

import unittest
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from focus.config import parse_config
from focus.schedules import (
    Schedule,
    ScheduleError,
    format_days,
    parse_clock,
    parse_days,
    schedule_reductions,
    with_changes,
)

MADRID = ZoneInfo("Europe/Madrid")


def ts(*args: int) -> float:
    return datetime(*args, tzinfo=MADRID).timestamp()


def make(days: str = "lun-vie", start: str = "16:00", end: str = "19:00", **kw: object) -> Schedule:
    values = {"profile": "estudio", "rigidity": "none", **kw}
    return Schedule(1, "Estudio", parse_days(days), parse_clock(start), parse_clock(end), **values)  # type: ignore[arg-type]


class Days(unittest.TestCase):
    def test_parse(self) -> None:
        self.assertEqual(parse_days("lun-vie"), (0, 1, 2, 3, 4))
        self.assertEqual(parse_days("Miércoles, sáb"), (2, 5))
        self.assertEqual(parse_days("fin de semana"), (5, 6))
        self.assertEqual(parse_days("todos"), tuple(range(7)))
        self.assertEqual(parse_days("vie-lun"), (0, 4, 5, 6))  # rangos que dan la vuelta
        self.assertEqual(parse_days("mon,wed"), (0, 2))
        with self.assertRaises(ScheduleError):
            parse_days("lunes-noviembre")
        with self.assertRaises(ScheduleError):
            parse_days("")

    def test_format(self) -> None:
        self.assertEqual(format_days((0, 1, 2, 3, 4)), "lun-vie")
        self.assertEqual(format_days((5, 6)), "sab-dom")
        self.assertEqual(format_days((0, 2, 4)), "lun,mie,vie")
        self.assertEqual(format_days(range(7)), "todos")

    def test_clock(self) -> None:
        self.assertEqual(parse_clock("7:05"), time(7, 5))
        with self.assertRaises(ScheduleError):
            parse_clock("25:00")


class Windows(unittest.TestCase):
    def test_simple_window(self) -> None:
        s = make()
        self.assertIsNotNone(s.active(ts(2026, 11, 25, 16, 0), MADRID))  # miércoles
        self.assertIsNone(s.active(ts(2026, 11, 25, 19, 0), MADRID))  # el fin no se incluye
        self.assertIsNone(s.active(ts(2026, 11, 28, 17, 0), MADRID))  # sábado

    def test_overnight_belongs_to_the_start_day(self) -> None:
        night = make("vie", "22:00", "06:00")
        self.assertIsNotNone(night.active(ts(2026, 11, 28, 3, 0), MADRID))  # sábado de madrugada
        self.assertIsNone(night.active(ts(2026, 11, 26, 3, 0), MADRID))  # jueves: no empezó el miércoles
        start, end = night.active(ts(2026, 11, 27, 23, 0), MADRID)  # type: ignore[misc]
        self.assertEqual((start, end), (ts(2026, 11, 27, 22, 0), ts(2026, 11, 28, 6, 0)))

    def test_dst_changes(self) -> None:
        late = make("dom", "01:00", "04:00")
        a, b = late.window(date(2026, 10, 25), MADRID)
        self.assertEqual(b - a, 4 * 3600)  # en octubre esa noche tiene una hora más
        a, b = late.window(date(2026, 3, 29), MADRID)
        self.assertEqual(b - a, 2 * 3600)  # en marzo, una menos
        gap = make("dom", "02:30", "05:00")  # 02:30 no existe el 29 de marzo
        a, _ = gap.window(date(2026, 3, 29), MADRID)
        self.assertEqual(datetime.fromtimestamp(a, MADRID).strftime("%H:%M"), "03:00")

    def test_skipped_until_the_end(self) -> None:
        s = make(skipped_until=ts(2026, 11, 25, 19, 0))
        self.assertIsNone(s.active(ts(2026, 11, 25, 17, 0), MADRID))
        self.assertIsNotNone(s.current(ts(2026, 11, 25, 17, 0), MADRID))
        self.assertIsNotNone(s.active(ts(2026, 11, 26, 17, 0), MADRID), "al día siguiente vuelve")

    def test_next_start(self) -> None:
        s = make("lun", "09:00", "10:00")
        self.assertEqual(s.next_start(ts(2026, 11, 25, 12, 0), MADRID), ts(2026, 11, 30, 9, 0))


class Reductions(unittest.TestCase):
    def setUp(self) -> None:
        self.config = parse_config("")

    def test_longer_or_stricter_is_free(self) -> None:
        old = make(rigidity="delay", delay_minutes=10)
        for changes in (
            {"start": "15:00"},
            {"end": "20:00"},
            {"days": "todos"},
            {"rigidity": "locked"},
            {"delay_minutes": 20},
            {"profile": "solo_productivo"},
        ):
            self.assertEqual(schedule_reductions(old, with_changes(old, changes), self.config), [], changes)

    def test_shorter_or_softer_costs(self) -> None:
        old = make(rigidity="challenge", profile="solo_productivo")
        for changes, fragment in (
            ({"end": "18:00"}, "acorta"),
            ({"days": "lun-jue"}, "acorta"),
            ({"rigidity": "delay"}, "rigidez"),
            ({"profile": "estudio"}, "productivo"),
            ({"challenge": "cuentas"}, "desafío"),
        ):
            joined = "; ".join(schedule_reductions(old, with_changes(old, changes), self.config))
            self.assertIn(fragment, joined, changes)

    def test_moving_is_shortening(self) -> None:
        old = make(start="16:00", end="19:00")
        moved = with_changes(old, {"start": "17:00", "end": "20:00"})
        self.assertTrue(schedule_reductions(old, moved, self.config), "quitar 16:00–17:00 relaja aunque se añada otra hora")

    def test_validation(self) -> None:
        with self.assertRaises(ScheduleError):
            make(profile="no-existe").validate(self.config)
        with self.assertRaises(ScheduleError):
            make(start="10:00", end="10:00").validate(self.config)
        make().validate(self.config)


if __name__ == "__main__":
    unittest.main()
