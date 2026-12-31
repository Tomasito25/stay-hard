import tempfile
import unittest
from pathlib import Path

from focus.models import Activity, Category
from focus.store import MIGRATIONS, Store
from focus.tracker import Segment


def seg(start: float, end: float, category: Category, app: str, day: str = "2026-11-24") -> Segment:
    return Segment(start, end, day, Activity(category, app, rule="test"))


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "datos" / "focus.db"
        self.store = Store(self.path)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_schema_and_permissions(self) -> None:
        self.assertEqual(self.store.schema_version, len(MIGRATIONS))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        tables = {r[0] for r in self.store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"intervals", "events", "config_changes"} <= tables)

    def test_reopen_does_not_migrate_twice(self) -> None:
        self.store.save_segment(seg(0, 10, Category.PRODUCTIVE, "a"))
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.day_totals("2026-11-24"), {"productive": 10.0})

    def test_insert_then_update(self) -> None:
        s = seg(100, 101, Category.PRODUCTIVE, "org.gnome.Ptyxis")
        self.store.save_segment(s)
        self.assertIsNotNone(s.db_id)
        first_id = s.db_id
        s.end = 160
        self.store.save_segment(s)
        self.assertEqual(s.db_id, first_id)
        self.assertEqual(self.store.day_totals("2026-11-24"), {"productive": 60.0})

    def test_totals_and_top(self) -> None:
        for s in (
            seg(0, 600, Category.PRODUCTIVE, "org.gnome.Ptyxis"),
            seg(600, 900, Category.DISTRACTING, "steam"),
            seg(900, 1000, Category.PRODUCTIVE, "org.gnome.Ptyxis"),
            seg(1000, 5000, Category.IDLE, "(inactivo)"),
            seg(0, 50, Category.PRODUCTIVE, "otro-dia", day="2026-11-23"),
        ):
            self.store.save_segment(s)
        totals = self.store.day_totals("2026-11-24")
        self.assertEqual(totals, {"productive": 700.0, "distracting": 300.0, "idle": 4000.0})
        top = self.store.top_apps("2026-11-24")
        self.assertEqual(top, [("org.gnome.Ptyxis", "productive", 700.0), ("steam", "distracting", 300.0)])

    def test_unruled_shows_domain_in_the_browser(self) -> None:
        def with_rule(start: float, end: float, app: str, rule: str, source: str = "window", domain: str | None = None) -> Segment:
            activity = Activity(Category.NEUTRAL, app, domain=domain, rule=rule, source=source)
            return Segment(start, end, "2026-11-24", activity)

        for s in (
            with_rule(0, 100, "com.anthropic.Claude", "por defecto"),
            with_rule(100, 130, "com.rastersoft.ding", "por defecto"),
            with_rule(130, 200, "org.gnome.Ptyxis", "Terminal"),
            with_rule(200, 900, "(escritorio)", "por defecto", source="system"),
            with_rule(900, 1060, "app.zen_browser.zen", "por defecto", source="browser", domain="wikipedia.org"),
            with_rule(1060, 1100, "app.zen_browser.zen", "YouTube", source="browser", domain="youtube.com"),
        ):
            self.store.save_segment(s)
        self.assertEqual(
            self.store.unruled("2026-11-24", "por defecto"),
            [("wikipedia.org", 160.0), ("com.anthropic.Claude", 100.0), ("com.rastersoft.ding", 30.0)],
        )
        self.assertEqual(
            self.store.top_domains("2026-11-24"),
            [("wikipedia.org", "neutral", 160.0), ("youtube.com", "neutral", 40.0)],
        )

    def test_last_applied_config_skips_rejected(self) -> None:
        self.assertIsNone(self.store.last_applied_config())
        self.store.log_config_change(1.0, "a" * 64, "applied", "primera", "uno")
        self.store.log_config_change(2.0, "b" * 64, "rejected", "mala", "dos")
        self.assertEqual(self.store.last_applied_config(), "uno")

    def test_events(self) -> None:
        self.store.log_event(5.0, "daemon_start", {"version": "x"})
        row = self.store.recent_events(1)[0]
        self.assertEqual((row["kind"], row["detail"]), ("daemon_start", '{"version": "x"}'))


if __name__ == "__main__":
    unittest.main()
