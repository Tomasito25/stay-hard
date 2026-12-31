import unittest

from focus.models import Activity, Category
from focus.tracker import Tracker

A = Activity(Category.PRODUCTIVE, "org.gnome.Ptyxis", rule="Terminal")
B = Activity(Category.DISTRACTING, "steam", rule="Juegos")


def short_days() -> Tracker:
    """«Días» de 100 segundos para probar los cortes de día sin fechas reales."""
    return Tracker(lambda t: str(int(t // 100)), lambda t: (t // 100 + 1) * 100)


class Tracking(unittest.TestCase):
    def test_same_activity_extends(self) -> None:
        tr = short_days()
        for i in range(4):
            result = tr.update(10.0 + i, 500.0 + i, A)
            self.assertEqual(result.closed, [])
        assert tr.current is not None
        self.assertEqual((tr.current.start, tr.current.end, tr.current.duration), (10.0, 13.0, 3.0))

    def test_change_closes_and_opens(self) -> None:
        tr = short_days()
        for i in range(4):
            tr.update(10.0 + i, 500.0 + i, A)
        result = tr.update(14.0, 504.0, B)
        self.assertEqual(len(result.closed), 1)
        closed = result.closed[0]
        # El segundo entre 13 y 14 se apunta a A (lo que se vio al empezar ese segundo).
        self.assertEqual((closed.activity, closed.start, closed.end), (A, 10.0, 14.0))
        assert result.current is not None
        self.assertEqual((result.current.activity, result.current.start), (B, 14.0))

    def test_split_at_day_boundary(self) -> None:
        tr = short_days()
        tr.update(95.0, 0.0, A)
        result = tr.update(105.0, 10.0, A)
        self.assertEqual(len(result.closed), 1)
        first = result.closed[0]
        self.assertEqual((first.day, first.start, first.end), ("0", 95.0, 100.0))
        assert result.current is not None
        self.assertEqual((result.current.day, result.current.start, result.current.end), ("1", 100.0, 105.0))

    def test_suspend_gap_is_not_counted(self) -> None:
        tr = short_days()
        tr.update(10.0, 500.0, A)
        tr.update(11.0, 501.0, A)
        # Suspensión de una hora: la hora real salta, el reloj monotónico apenas avanza.
        result = tr.update(3611.0, 502.0, A)
        assert result.discontinuity is not None
        self.assertEqual(result.discontinuity.kind, "salto")
        self.assertEqual([(s.start, s.end) for s in result.closed], [(10.0, 11.0)])
        assert result.current is not None
        self.assertEqual((result.current.start, result.current.duration), (3611.0, 0.0))

    def test_clock_going_backwards(self) -> None:
        tr = short_days()
        tr.update(50.0, 500.0, A)
        result = tr.update(20.0, 501.0, A)
        assert result.discontinuity is not None
        self.assertEqual(result.discontinuity.kind, "salto")
        self.assertEqual([(s.start, s.end) for s in result.closed], [(50.0, 50.0)])

    def test_daemon_stalled(self) -> None:
        tr = short_days()
        tr.update(10.0, 500.0, A)
        result = tr.update(70.0, 560.0, A)  # 60 s sin vueltas, ambos relojes iguales
        assert result.discontinuity is not None
        self.assertEqual(result.discontinuity.kind, "parada")
        self.assertEqual([(s.start, s.end) for s in result.closed], [(10.0, 10.0)])

    def test_small_jitter_is_tolerated(self) -> None:
        tr = short_days()
        tr.update(10.0, 500.0, A)
        result = tr.update(12.5, 501.0, A)  # 1,5 s de desfase: dentro de la tolerancia
        self.assertIsNone(result.discontinuity)

    def test_finish_closes_everything(self) -> None:
        tr = short_days()
        tr.update(10.0, 500.0, A)
        result = tr.finish(13.0, 503.0)
        self.assertEqual([(s.start, s.end) for s in result.closed], [(10.0, 13.0)])
        self.assertIsNone(tr.current)
        self.assertEqual(tr.finish(14.0, 504.0).closed, [])


if __name__ == "__main__":
    unittest.main()
