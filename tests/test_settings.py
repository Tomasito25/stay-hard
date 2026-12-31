"""El menú de Ajustes: editar valores de config.yaml sin estropear el archivo, y que
lo que relaja siga costando."""

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.config import example_config_text, parse_config
from focus.daemon import Daemon
from focus.paths import Paths
from focus.settings import BY_KEY, SETTINGS, SettingsError, coerce, describe, options, read, same_except, set_value
from tests.fakes import TERMINAL, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

START = datetime(2026, 11, 25, 10, 0, tzinfo=ZoneInfo("Europe/Madrid")).timestamp()


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class Editing(unittest.TestCase):
    def test_every_setting_on_the_example(self) -> None:
        text = example_config_text()
        old = parse_config(text)
        for setting in SETTINGS:
            current = read(old, setting.path)
            if setting.kind == "bool":
                value = not current
            elif setting.kind == "choice":
                choices = [c for c in options(setting, old) if c != current]
                value = choices[0]
            else:
                value = int(current) + 1 if setting.integer else float(current) + 1
            new_text = set_value(text, setting.path, value)
            new = parse_config(new_text)
            self.assertTrue(same_except(old, new, {setting.path: value}), setting.key)
            self.assertEqual(len(new_text.splitlines()), len(text.splitlines()), f"{setting.key}: misma longitud")

    def test_comments_flow_and_missing_parts(self) -> None:
        self.assertEqual(set_value("budget:\n  daily_minutes: 45  # minutos\n", ("budget", "daily_minutes"), 0), "budget:\n  daily_minutes: 0  # minutos\n")
        self.assertEqual(set_value("server: {port: 47474}\n", ("server", "port"), 47475), "server: {port: 47475}\n")
        self.assertEqual(set_value("rules: []\n", ("budget", "when_exhausted", "block"), False), "rules: []\n\nbudget:\n  when_exhausted:\n    block: false\n")
        self.assertEqual(set_value("budget:\n  warn_at: [50]\n", ("budget", "max_earned_minutes"), 10), "budget:\n  max_earned_minutes: 10\n  warn_at: [50]\n")
        self.assertEqual(
            set_value("sessions:\n  pomodoro:\n    cycles: 4\n", ("sessions", "pomodoro", "work_minutes"), 30),
            "sessions:\n  pomodoro:\n    work_minutes: 30\n    cycles: 4\n",
        )
        # Una clave igual en otra sección no se confunde.
        text = "friction:\n  config: challenge\nsessions:\n  default_rigidity: challenge\n"
        self.assertIn("  config: delay\n", set_value(text, ("friction", "config"), "delay"))
        self.assertIn("default_rigidity: challenge", set_value(text, ("friction", "config"), "delay"))
        with self.assertRaises(SettingsError):
            set_value("budget: 5\n", ("budget", "daily_minutes"), 1)

    def test_values_are_checked(self) -> None:
        config = parse_config(example_config_text())
        self.assertEqual(coerce(BY_KEY["budget.daily_minutes"], "12,5", config), 12.5)
        self.assertEqual(coerce(BY_KEY["sessions.max_pauses"], 3, config), 3)
        for key, raw in (
            ("budget.daily_minutes", -1),
            ("budget.daily_minutes", "mucho"),
            ("sessions.max_pauses", 2.5),
            ("general.idle_minutes", 0),
            ("budget.when_exhausted.block", "sí"),
            ("sessions.default_profile", "nada"),
            ("friction.config_challenge", "nada"),
            ("blocking.app_action", "matar"),
        ):
            with self.assertRaises(SettingsError, msg=key):
                coerce(BY_KEY[key], raw, config)
        self.assertEqual(coerce(BY_KEY["sessions.default_profile"], "solo_productivo", config), "solo_productivo")

    def test_describe(self) -> None:
        groups = describe(parse_config(example_config_text()))
        names = [g["name"] for g in groups]
        self.assertEqual(names[:3], ["Ocio", "Inactividad", "Sesiones"])
        ocio = {s["key"]: s for s in groups[0]["settings"]}
        self.assertEqual(ocio["budget.daily_minutes"]["value"], 0, "el ocio empieza en 0")
        idle = {s["key"] for s in groups[1]["settings"]}
        self.assertEqual(idle, {"general.idle_minutes", "sessions.idle_alert_minutes", "sessions.idle_pause_minutes"})


class Saving(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(example_config_text(), encoding="utf-8")
        window = FakeWindowBackend()
        window.window = TERMINAL
        self.daemon = Daemon(
            self.paths,
            window_backend=window,
            idle_backend=FakeIdleBackend(),
            clock=FakeClock(START),
            notifier=RecordingNotifier(),
            serve=False,
        )
        self.daemon.start()
        self.daemon.tick()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def save(self, **changes: object) -> dict:
        answer = self.daemon.settings_save({"changes": {k.replace("__", "."): v for k, v in changes.items()}})
        self.daemon.tick()
        return answer

    def test_tightening_applies_now_and_keeps_the_file(self) -> None:
        answer = self.save(budget__max_earned_minutes=20, sessions__max_pauses=1)
        self.assertTrue(answer["ok"])
        self.assertNotIn("pending", answer)
        self.assertEqual(self.daemon.config.budget.max_earned_minutes, 20)
        self.assertEqual(self.daemon.config.sessions.max_pauses, 1)
        text = self.paths.config_file.read_text(encoding="utf-8")
        self.assertIn("  max_earned_minutes: 20\n", text)
        self.assertIn("# Ganar minutos trabajando", text, "los comentarios se quedan")
        self.assertEqual(len(text.splitlines()), len(example_config_text().splitlines()))

    def test_relaxing_stays_pending(self) -> None:
        answer = self.save(budget__daily_minutes=30)
        self.assertTrue(answer["ok"])
        self.assertIn("sube los minutos", "; ".join(answer["pending"]))
        self.assertEqual(self.daemon.config.budget.daily_minutes, 0, "hasta superar el desafío, nada")
        self.assertTrue(self.daemon.settings_info()["pending"])

    def test_errors_and_nothing_changed(self) -> None:
        self.assertIn("No has cambiado nada", self.save(budget__daily_minutes=0)["message"])
        self.assertFalse(self.save(budget__daily_minutes=-3)["ok"])
        self.assertFalse(self.daemon.settings_save({"changes": {"general.timezone": "UTC"}})["ok"])
        self.assertFalse(self.daemon.settings_save({"changes": {}})["ok"])
        self.paths.config_file.write_text("budget: [\n", encoding="utf-8")
        self.assertIn("errores", self.save(budget__max_earned_minutes=5)["error"])


if __name__ == "__main__":
    unittest.main()
