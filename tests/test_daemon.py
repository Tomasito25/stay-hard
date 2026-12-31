"""El demonio entero, con GNOME y reloj falsos (tests/fakes.py)."""

import logging
import os
import signal
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.daemon import Daemon, daemon_running
from focus.models import Category
from focus.paths import Paths
from focus.store import Store
from tests.fakes import STEAM, TERMINAL, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

MADRID = ZoneInfo("Europe/Madrid")
CONFIG = """\
general:
  idle_minutes: 3
  timezone: Europe/Madrid
rules:
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
  - {name: Juegos, app: steam, category: distracting}
"""
DAY = "2026-11-24"
START = datetime(2026, 11, 24, 10, 0, 0, tzinfo=MADRID).timestamp()


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)  # los avisos esperados no ensucian la salida de los tests


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class DaemonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(CONFIG, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.idle = FakeIdleBackend()
        self.notes = RecordingNotifier()
        self.daemon = self.new_daemon()

    def new_daemon(self) -> Daemon:
        daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=self.idle,
            clock=self.clock,
            notifier=self.notes,
            serve=False,
        )
        daemon.start()
        return daemon

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def ticks(self, n: int) -> None:
        for _ in range(n):
            self.daemon.tick()
            self.clock.advance(1)

    def totals(self, day: str = DAY) -> dict[str, float]:
        self.daemon.shutdown()  # cierra el tramo abierto y lo guarda
        store = Store(self.paths.db_file)
        try:
            return store.day_totals(day)
        finally:
            store.close()

    def query(self, sql: str) -> list[tuple]:
        store = Store(self.paths.db_file)
        try:
            return [tuple(r) for r in store.conn.execute(sql).fetchall()]
        finally:
            store.close()

    # -- contar tiempo ---------------------------------------------------------
    def test_counts_productive_seconds(self) -> None:
        self.ticks(10)
        self.assertEqual(self.totals(), {"productive": 10.0})

    def test_switching_apps(self) -> None:
        self.ticks(5)
        self.window.window = STEAM
        self.ticks(3)
        self.assertEqual(self.totals(), {"productive": 5.0, "distracting": 3.0})

    def test_idle_stops_counting(self) -> None:
        self.idle.idle = 3 * 60_000 - 1  # justo por debajo del límite: cuenta
        self.ticks(5)
        self.idle.idle = 3 * 60_000
        self.ticks(4)
        self.assertEqual(self.totals(), {"productive": 5.0, "idle": 4.0})

    def test_locked_screen(self) -> None:
        self.ticks(2)
        self.window.locked = True
        self.ticks(3)
        self.assertEqual(self.totals(), {"productive": 2.0, "locked": 3.0})

    def test_titles_are_not_stored_by_default(self) -> None:
        self.ticks(3)
        self.daemon.shutdown()
        self.assertEqual(self.query("SELECT title FROM intervals"), [(None,)])

    def test_titles_stored_when_enabled(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("general:\n", "general:\n  store_titles: true\n"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks(3)
        self.daemon.shutdown()
        self.assertEqual(self.query("SELECT title FROM intervals"), [("~/stayhard",)])

    # -- GNOME no responde ---------------------------------------------------
    def test_extension_missing(self) -> None:
        self.window.available = False
        self.ticks(4)
        self.assertEqual(len(self.notes.calls), 1, "avisa una vez, no cada segundo")
        self.window.available = True
        self.ticks(2)
        self.assertEqual(self.totals(), {"unknown": 4.0, "productive": 2.0})
        kinds = [k for (k,) in self.query("SELECT kind FROM events ORDER BY id")]
        self.assertIn("aviso", kinds)
        self.assertIn("recuperado", kinds)

    def test_extension_missing_but_screen_locked(self) -> None:
        self.window.available = False
        self.idle.locked = True
        self.ticks(3)
        self.assertEqual(self.totals(), {"locked": 3.0})

    # -- reloj -----------------------------------------------------------------
    def test_suspend_gap_is_not_counted(self) -> None:
        self.ticks(3)  # muestras en +0, +1, +2; el reloj queda en +3
        self.clock.suspend(3600)
        self.ticks(2)
        # Cuentan 0→2 y, tras despertar, 2 s más. Se pierde el segundo en que ocurrió el salto.
        self.assertEqual(self.totals(), {"productive": 4.0})
        kinds = [k for (k,) in self.query("SELECT kind FROM events")]
        self.assertIn("salto", kinds)

    def test_midnight_splits_days(self) -> None:
        self.clock.wall = datetime(2026, 11, 24, 23, 59, 57, tzinfo=MADRID).timestamp()
        self.ticks(6)
        self.daemon.shutdown()
        rows = self.query("SELECT day, end_ts - start_ts FROM intervals ORDER BY start_ts")
        self.assertEqual(rows, [("2026-11-24", 3.0), ("2026-11-25", 3.0)])

    # -- configuración -----------------------------------------------------------
    def test_valid_reload_applies_and_is_logged(self) -> None:
        self.ticks(2)
        self.paths.config_file.write_text(CONFIG.replace("category: productive", "category: distracting"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks(2)
        self.assertEqual(self.daemon.sample().category, Category.DISTRACTING)
        self.assertEqual(self.totals(), {"productive": 2.0, "distracting": 2.0})
        rows = self.query("SELECT status, summary FROM config_changes ORDER BY id")
        self.assertEqual(rows[-1], ("applied", "reglas cambiadas: Terminal"))

    def test_invalid_reload_keeps_previous_config(self) -> None:
        self.paths.config_file.write_text("rules: [\n", encoding="utf-8")
        self.daemon.request_reload()
        self.ticks(3)
        self.daemon.request_reload()  # el mismo archivo roto no vuelve a avisar
        self.ticks(1)
        self.assertEqual(self.daemon.sample().category, Category.PRODUCTIVE)
        self.assertEqual(len(self.notes.calls), 1)
        self.assertIn("errores", self.notes.calls[0][0])
        self.daemon.shutdown()
        statuses = [s for (s,) in self.query("SELECT status FROM config_changes ORDER BY id")]
        self.assertEqual(statuses, ["applied", "rejected"])

    def test_change_made_while_stopped_is_logged(self) -> None:
        self.daemon.shutdown()
        self.paths.config_file.write_text(CONFIG + "blocked: {domains: [reddit.com]}\n", encoding="utf-8")
        self.daemon = self.new_daemon()
        self.daemon.shutdown()
        summary = self.query("SELECT summary FROM config_changes ORDER BY id DESC LIMIT 1")[0][0]
        self.assertEqual(summary, "cambiada con el demonio parado: blocked.domains: añade reddit.com")

    def test_broken_config_at_startup_uses_last_good_one(self) -> None:
        self.daemon.shutdown()
        self.paths.config_file.write_text("general: {idle_minutes: muchos}\n", encoding="utf-8")
        self.daemon = self.new_daemon()
        self.assertEqual(self.daemon.sample().rule, "Terminal")
        self.assertEqual(self.notes.calls[-1][2], "critical")

    def test_only_one_daemon_at_a_time(self) -> None:
        self.paths.ensure()
        self.assertFalse(daemon_running(self.paths))
        first = self.daemon._acquire_lock()
        self.assertIsNotNone(first)
        self.assertTrue(daemon_running(self.paths))
        self.assertIsNone(self.daemon._acquire_lock())
        assert first is not None
        os.close(first)
        self.assertFalse(daemon_running(self.paths))

    # -- señales -----------------------------------------------------------------
    def test_closing_the_terminal_stops_and_usr1_reloads(self) -> None:
        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGUSR1)}
        try:
            self.daemon._install_signal_handlers()
            os.kill(os.getpid(), signal.SIGUSR1)
            self.assertTrue(self.daemon._reload_requested)
            self.assertFalse(self.daemon._stop.is_set())
            os.kill(os.getpid(), signal.SIGHUP)  # lo que recibe al cerrar la ventana de la terminal
            self.assertTrue(self.daemon._stop.is_set())
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


if __name__ == "__main__":
    unittest.main()
