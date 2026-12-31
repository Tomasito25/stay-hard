"""Presupuesto de distracción: cuentas, avisos y bloqueo de apps (con GNOME y reloj falsos)."""

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.budget import compute, crossed_thresholds
from focus.config import BudgetConfig, parse_config
from focus.daemon import Daemon
from focus.models import WindowInfo
from focus.paths import Paths
from focus.store import Store
from tests.fakes import STEAM, TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

MADRID = ZoneInfo("Europe/Madrid")
START = datetime(2026, 11, 24, 10, 0, 0, tzinfo=MADRID).timestamp()
DIALOG = WindowInfo(app_id=None, wm_class="zenity", process="zenity", title="Aviso")


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class Arithmetic(unittest.TestCase):
    def test_earned_minutes_with_cap(self) -> None:
        config = BudgetConfig(daily_minutes=45, earn_every_productive_minutes=10, max_earned_minutes=30)
        state = compute(config, "d", {"productive": 25 * 60 + 59, "distracting": 600})
        self.assertEqual((state.earned_s, state.total_s, state.remaining_s), (120, 47 * 60, 47 * 60 - 600))
        capped = compute(config, "d", {"productive": 10 * 3600})
        self.assertEqual(capped.earned_s, 30 * 60)

    def test_earning_disabled(self) -> None:
        state = compute(BudgetConfig(earn_every_productive_minutes=0), "d", {"productive": 10 * 3600})
        self.assertEqual(state.earned_s, 0)

    def test_exhausted_and_percent(self) -> None:
        config = BudgetConfig(daily_minutes=10, earn_every_productive_minutes=0)
        self.assertFalse(compute(config, "d", {"distracting": 599}).exhausted)
        full = compute(config, "d", {"distracting": 600})
        self.assertTrue(full.exhausted)
        self.assertEqual((full.percent, full.remaining_s), (100, 0))
        over = compute(config, "d", {"distracting": 900})
        self.assertEqual(over.percent, 150)

    def test_zero_minutes_blocks_but_does_not_warn(self) -> None:
        config = BudgetConfig(daily_minutes=0, earn_every_productive_minutes=0)
        state = compute(config, "d", {})
        self.assertTrue(state.exhausted, "sin minutos, la distracción se bloquea")
        self.assertTrue(state.nothing_yet)
        self.assertEqual(state.percent, 0, "pero no se avisa de lo que aún no has tenido")
        self.assertEqual(crossed_thresholds(config, state, set()), [])
        tried = compute(config, "d", {"distracting": 10})
        self.assertEqual(tried.percent, 100)
        self.assertFalse(tried.nothing_yet)
        self.assertEqual(crossed_thresholds(config, tried, set()), [50, 80, 100])

    def test_starting_at_zero_and_earning(self) -> None:
        config = BudgetConfig(daily_minutes=0, earn_every_productive_minutes=10, max_earned_minutes=30)
        state = compute(config, "d", {"productive": 25 * 60})
        self.assertEqual(state.total_s, 2 * 60, "25 min productivos dan 2 de ocio")
        self.assertFalse(state.exhausted)
        self.assertEqual(state.as_json()["nothing_yet"], False)

    def test_thresholds_once(self) -> None:
        config = BudgetConfig(daily_minutes=10, earn_every_productive_minutes=0)
        state = compute(config, "d", {"distracting": 9 * 60})  # 90 %
        self.assertEqual(crossed_thresholds(config, state, set()), [50, 80])
        self.assertEqual(crossed_thresholds(config, state, {50, 80}), [])


CONFIG = """\
general:
  timezone: Europe/Madrid
friction:
  config: none  # estos tests cambian la config a menudo; la fricción se prueba en test_friction.py
budget:
  daily_minutes: 1
  earn_every_productive_minutes: 0
  warn_at: [50, 80, 100]
browsers: [app.zen_browser.zen]
blocked:
  apps: [discord]
rules:
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
  - {name: Juegos, app: [steam, zenity], category: distracting}
"""


class DaemonBudget(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.write_config(CONFIG)
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.idle = FakeIdleBackend()
        self.notes = RecordingNotifier()
        self.daemon = self.new_daemon()

    def write_config(self, text: str) -> None:
        self.paths.config_file.write_text(text, encoding="utf-8")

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

    def events(self, kind: str) -> list[str]:
        store = Store(self.paths.db_file)
        try:
            return [r["detail"] for r in store.conn.execute("SELECT detail FROM events WHERE kind = ? ORDER BY id", (kind,))]
        finally:
            store.close()

    def test_warnings_at_50_80_100_only_once(self) -> None:
        self.window.window = STEAM
        self.window.minimize_result = 1
        self.ticks(29)
        self.assertEqual(self.notes.calls, [])
        self.ticks(2)  # 30 s de 60: 50 %
        self.assertIn("50 %", self.notes.calls[-1][0])
        self.ticks(18)  # 48 s: 80 %
        self.assertIn("80 %", self.notes.calls[-1][0])
        self.ticks(13)  # 60 s: agotado
        exhausted = [c for c in self.notes.calls if "AGOTADO" in c[0]]
        self.assertEqual(len(exhausted), 1)
        self.assertEqual(exhausted[0][2], "critical", "el aviso del 100 % no se va solo")
        warned_before_restart = len([c for c in self.notes.calls if "presupuesto" in c[0].lower() or "AGOTADO" in c[0]])
        # Reiniciar el demonio no repite los avisos de hoy.
        self.daemon.shutdown()
        self.daemon = self.new_daemon()
        self.ticks(3)
        warned_after = len([c for c in self.notes.calls if "presupuesto" in c[0].lower() or "AGOTADO" in c[0]])
        self.assertEqual(warned_after, warned_before_restart)
        self.assertEqual(len(self.events("aviso_presupuesto")), 3)

    def test_distracting_app_is_minimized_only_when_exhausted(self) -> None:
        self.window.window = STEAM
        self.ticks(59)
        self.assertEqual(self.window.minimized, [], "con presupuesto, nada")
        self.ticks(3)
        self.assertEqual(self.window.minimized, ["steam"])
        self.assertTrue(any("steam bloqueada" in c[0] for c in self.notes.calls))
        self.assertIn('"accion": "minimize"', self.events("app_bloqueada")[0])

    def test_insisting_escalates_to_close(self) -> None:
        self.write_config(CONFIG.replace("daily_minutes: 1", "daily_minutes: 0"))
        self.daemon.request_reload()
        self.window.window = STEAM
        for _ in range(12):  # la vuelves a poner delante una y otra vez durante 12 s
            self.ticks(1)
        self.assertEqual(len(self.window.minimized), 3, "minimiza las primeras veces (cada 3 s como mucho)")
        self.assertEqual(self.window.closed, ["steam"], "a la cuarta en un minuto, la cierra")

    def test_dialog_that_cannot_be_minimized_is_closed(self) -> None:
        self.write_config(CONFIG.replace("daily_minutes: 1", "daily_minutes: 0"))
        self.daemon.request_reload()
        self.window.window = DIALOG
        self.window.minimize_result = 0
        self.ticks(1)
        self.assertEqual((self.window.minimized, self.window.closed), (["zenity"], ["zenity"]))

    def test_blocked_list_applies_even_with_budget_left(self) -> None:
        self.window.window = WindowInfo(app_id="discord", wm_class="discord", title="Discord")
        self.ticks(1)
        self.assertEqual(self.window.minimized, ["discord"])
        self.assertIn('"motivo": "prohibido"', self.events("app_bloqueada")[0])

    def test_productive_and_browser_windows_are_left_alone(self) -> None:
        self.write_config(CONFIG.replace("daily_minutes: 1", "daily_minutes: 0"))
        self.daemon.request_reload()
        self.ticks(3)  # terminal: productiva
        self.window.window = ZEN  # en el navegador decide la extensión, no el demonio
        self.ticks(3)
        self.assertEqual((self.window.minimized, self.window.closed), ([], []))

    def test_close_action_from_config(self) -> None:
        self.write_config(CONFIG.replace("daily_minutes: 1", "daily_minutes: 0") + "blocking: {app_action: close}\n")
        self.daemon.request_reload()
        self.window.window = STEAM
        self.ticks(1)
        self.assertEqual((self.window.minimized, self.window.closed), ([], ["steam"]))

    def test_earning_minutes_lifts_the_block(self) -> None:
        self.write_config(CONFIG.replace("earn_every_productive_minutes: 0", "earn_every_productive_minutes: 1"))
        self.daemon.request_reload()
        self.window.window = STEAM
        self.ticks(61)
        self.assertTrue(self.daemon.status()["budget"]["exhausted"])
        self.window.window = TERMINAL
        self.ticks(61)  # el primer tick abre el tramo; 60 s después, un minuto productivo = un minuto más
        budget = self.daemon.status()["budget"]
        self.assertFalse(budget["exhausted"])
        self.assertEqual(budget["earned_s"], 60)

    def test_lock_screen_option(self) -> None:
        self.write_config(
            CONFIG.replace("daily_minutes: 1", "daily_minutes: 0").replace(
                "  warn_at: [50, 80, 100]\n", "  warn_at: [50, 80, 100]\n  when_exhausted: {block: false, lock_screen: true}\n"
            )
        )
        self.daemon.request_reload()
        self.window.window = STEAM
        self.ticks(30)
        self.assertEqual(self.idle.lock_requests, 0)
        self.ticks(2)
        self.assertEqual(self.idle.lock_requests, 1)
        self.assertEqual(self.window.minimized, [], "con block: false no se minimiza")

    def test_new_day_resets_the_budget(self) -> None:
        self.window.window = STEAM
        self.ticks(61)
        self.assertTrue(self.daemon.status()["budget"]["exhausted"])
        self.clock.wall = datetime(2026, 11, 25, 9, 0, tzinfo=MADRID).timestamp()  # al día siguiente…
        self.clock.mono += 3600 * 23  # … sin suspender: el reloj monotónico también avanza
        self.window.window = TERMINAL
        self.ticks(2)
        budget = self.daemon.status()["budget"]
        self.assertEqual((budget["day"], budget["exhausted"]), ("2026-11-25", False))


class ConfigSections(unittest.TestCase):
    def test_defaults_and_errors(self) -> None:
        config = parse_config("")
        self.assertEqual((config.budget.daily_minutes, config.blocking.app_action), (0, "minimize"))
        from focus.config import ConfigError

        with self.assertRaises(ConfigError) as ctx:
            parse_config("budget: {daily_minutes: -5, warn_at: [0, 120], colour: rojo}\nblocking: {app_action: matar}\n")
        joined = "\n".join(ctx.exception.problems)
        for fragment in ("daily_minutes", "warn_at", "colour", "app_action"):
            self.assertIn(fragment, joined)


if __name__ == "__main__":
    unittest.main()
