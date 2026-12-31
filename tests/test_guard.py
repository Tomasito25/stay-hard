"""Fase 7: vigilar la vigilancia. Zen sin la extensión, la extensión de GNOME
desactivada o borrada, config.yaml borrado, la unidad de systemd tocada y el
«sigo vivo» del watchdog. Todo con dobles: no se toca nada de tu sistema."""

import logging
import os
import socket
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

from focus import service
from focus.daemon import Daemon
from focus.models import WindowInfo
from focus.paths import Paths
from focus.sdnotify import notify as sd_notify
from focus.store import Store
from tests.fakes import TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

START = datetime(2026, 11, 25, 10, 0, tzinfo=ZoneInfo("Europe/Madrid")).timestamp()
CONFIG = """\
general: {timezone: Europe/Madrid}
budget: {daily_minutes: 45, earn_every_productive_minutes: 0}
browsers: [app.zen_browser.zen]
rules:
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
challenges:
  rapida: {type: wait, minutes: 1}
friction: {config: challenge, config_challenge: rapida}
"""


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class FakeExtensionControl:
    """La extensión de GNOME, de mentira: se puede «desactivar», «borrar» o apagar todas."""

    def __init__(self) -> None:
        self.state: dict[str, Any] | None = {"enabled": True, "state": 1.0, "error": ""}
        self.global_on = True
        self.enable_calls = 0

    def info(self) -> dict[str, Any]:
        return dict(self.state) if self.state is not None else {}

    def enable(self) -> bool:
        self.enable_calls += 1
        self.state = {"enabled": True, "state": 1.0, "error": ""}
        return True

    def user_extensions_enabled(self) -> bool:
        return self.global_on

    def set_user_extensions_enabled(self, value: bool) -> None:
        self.global_on = value


class GuardTest(unittest.TestCase):
    CONFIG = CONFIG

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(self.CONFIG, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.idle = FakeIdleBackend()
        self.notes = RecordingNotifier()
        self.control = FakeExtensionControl()
        self.gnome_dir = base / "gnome-extensions"
        self.daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=self.idle,
            clock=self.clock,
            notifier=self.notes,
            serve=False,
            extension_control=self.control,
            gnome_extensions_dir=self.gnome_dir,
            guard=True,
        )
        self.daemon.start()
        self.daemon.tick()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def run_for(self, seconds: float, step: float = 1, report: dict[str, Any] | None = None) -> None:
        end = self.clock.wall + seconds
        while self.clock.wall < end:
            if report is not None:
                self.daemon.handle_report(report)
            self.daemon.tick()
            self.clock.advance(step)
        self.daemon.tick()

    def start(self, rigidity: str) -> None:
        answer = self.daemon.action_start({"action": {"kind": "session_start", "session": {"rigidity": rigidity, "minutes": 60}}})
        self.assertTrue(answer.get("done"), answer)
        self.daemon.tick()

    def events(self) -> list[str]:
        store = Store(self.paths.db_file)
        try:
            return [r["kind"] for r in store.conn.execute("SELECT kind FROM events ORDER BY id")]
        finally:
            store.close()

    def titles(self) -> list[str]:
        return [c[0] for c in self.notes.calls]


class ZenWithoutExtension(GuardTest):
    REPORT = {"v": "0.4.0", "focused": True, "tab": {"url": "https://docs.google.com/x", "title": "Apuntes"}}

    def test_warn_then_minimize_then_close_during_a_strict_session(self) -> None:
        self.start("challenge")
        self.window.window = ZEN
        self.run_for(25)
        self.assertTrue(any("Zen sin vigilancia" in t for t in self.titles()))
        self.assertEqual(self.window.minimized, [])
        self.run_for(40)
        self.assertEqual(self.window.minimized, ["app.zen_browser.zen"], "al minuto, minimizado")
        self.assertEqual(self.window.closed, [])
        self.run_for(60)
        self.assertEqual(self.window.closed, ["app.zen_browser.zen"], "a los 2 min, cerrado")
        for kind in ("zen_sin_extension", "zen_minimizado", "zen_cerrado"):
            self.assertIn(kind, self.events())

    def test_the_clock_only_runs_with_zen_in_front(self) -> None:
        self.start("challenge")
        self.window.window = ZEN
        self.run_for(15)
        self.window.window = TERMINAL
        self.run_for(120)
        self.window.window = ZEN
        self.run_for(10)
        self.assertTrue(any("Zen sin vigilancia" in t for t in self.titles()), "15 + 10 s con Zen delante")
        self.assertEqual(self.window.minimized, [])

    def test_a_working_extension_is_left_alone(self) -> None:
        self.start("locked")
        self.window.window = ZEN
        self.run_for(150, report=self.REPORT)
        self.assertEqual((self.window.minimized, self.window.closed), ([], []))
        self.assertFalse(any("Zen sin vigilancia" in t for t in self.titles()))

    def test_private_window_without_permission(self) -> None:
        self.start("challenge")
        self.window.window = ZEN
        self.run_for(70, report={**self.REPORT, "focused": False})  # la extensión no ve la ventana privada
        self.assertEqual(self.window.minimized, ["app.zen_browser.zen"])

    def test_nothing_without_something_strict(self) -> None:
        self.start("none")
        self.window.window = ZEN
        self.run_for(150)
        self.assertEqual((self.window.minimized, self.window.closed), ([], []))


class OtherBrowser(GuardTest):
    """Firefox (snap) está en la lista de navegadores pero no tiene extensión: no es un atajo."""

    CONFIG = CONFIG.replace("browsers: [app.zen_browser.zen]", "browsers: [app.zen_browser.zen, firefox]")

    def test_another_browser_is_named_as_itself(self) -> None:
        self.start("challenge")
        self.window.window = WindowInfo(app_id="firefox_firefox", app_name="Firefox", wm_class="firefox", sandboxed_app_id="firefox")
        self.run_for(65)
        self.assertTrue(any("Firefox sin vigilancia" in t for t in self.titles()), self.titles())
        self.assertFalse(any("Zen" in t for t in self.titles()))
        self.assertEqual(self.window.minimized, ["firefox_firefox"])


class GnomeExtension(GuardTest):
    def test_disabled_is_enabled_again(self) -> None:
        self.control.state = {"enabled": False, "state": 2.0, "error": ""}
        self.run_for(12)
        self.assertEqual(self.control.enable_calls, 1)
        self.assertIn("extension_gnome_reparada", self.events())
        self.assertTrue(any("extensión de GNOME" in t for t in self.titles()))

    def test_all_extensions_switched_off(self) -> None:
        self.control.global_on = False
        self.run_for(12)
        self.assertTrue(self.control.global_on)

    def test_deleted_is_copied_back(self) -> None:
        self.control.state = None
        self.run_for(12)
        self.assertTrue((self.gnome_dir / "stayhard@focus.local" / "extension.js").exists())
        self.assertTrue((self.gnome_dir / "stayhard@focus.local" / "metadata.json").exists())

    def test_locked_and_blind_locks_the_screen(self) -> None:
        self.start("locked")
        self.window.available = False  # no responde: el vigilante no ve las ventanas
        self.run_for(75, step=5)
        self.assertEqual(self.idle.lock_requests, 1)
        self.assertIn("pantalla_bloqueada", self.events())
        self.run_for(120, step=5)
        self.assertEqual(self.idle.lock_requests, 1, "como mucho cada 5 min")

    def test_blind_but_not_locked_only_warns(self) -> None:
        self.start("challenge")
        self.window.available = False
        self.run_for(120, step=5)
        self.assertEqual(self.idle.lock_requests, 0)


class ConfigFile(GuardTest):
    def test_deleted_config_is_written_back(self) -> None:
        applied = self.daemon.config.text
        self.paths.config_file.unlink()
        self.daemon.request_reload()
        self.daemon.tick()
        self.assertEqual(self.paths.config_file.read_text(encoding="utf-8"), applied)
        self.assertEqual(oct(self.paths.config_file.stat().st_mode & 0o777), "0o600")
        self.assertIn("config_restaurada", self.events())
        self.daemon.tick()
        self.assertIsNone(self.daemon._pending)


class Service(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.units = Path(self.tmp.name)
        self.calls: list[tuple[str, ...]] = []
        self.enabled = {service.UNIT_NAME: True, service.TRAY_UNIT: True}

        def fake_systemctl(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
            self.calls.append(args)
            code = 0
            if args[0] == "is-enabled":
                code = 0 if self.enabled[args[-1]] else 1
            elif args[0] == "enable":
                self.enabled[args[-1]] = True
            return subprocess.CompletedProcess(args, code, "", "")

        self.patches = [mock.patch.object(service, "unit_dir", lambda: self.units), mock.patch.object(service, "systemctl", fake_systemctl)]
        for patch in self.patches:
            patch.start()
        self.root = Path("/x/stayhard")
        service.repair(self.root)  # deja todo en su sitio
        self.calls.clear()

    def tearDown(self) -> None:
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_all_good_does_nothing(self) -> None:
        self.assertEqual(service.repair(self.root), [])
        self.assertNotIn(("daemon-reload",), self.calls)

    def test_deleted_changed_masked_and_disabled(self) -> None:
        unit = self.units / service.UNIT_NAME
        unit.unlink()
        self.assertIn("borrada: restaurada", "; ".join(service.repair(self.root)))
        self.assertEqual(unit.read_text(encoding="utf-8"), service.unit_text(self.root))
        unit.write_text(service.unit_text(self.root).replace("Restart=always", "Restart=no"), encoding="utf-8")
        self.assertIn("cambiada", "; ".join(service.repair(self.root)))
        self.assertIn("Restart=always", unit.read_text(encoding="utf-8"))
        unit.unlink()
        unit.symlink_to("/dev/null")
        self.assertIn("enmascarada", "; ".join(service.repair(self.root)))
        self.assertFalse(unit.is_symlink())
        self.enabled[service.UNIT_NAME] = False
        self.assertIn("activada otra vez", "; ".join(service.repair(self.root)))
        self.assertIn(("enable", service.UNIT_NAME), self.calls)

    def test_unit_has_the_watchdog(self) -> None:
        text = service.unit_text(self.root)
        for line in ("Type=notify", "NotifyAccess=main", "WatchdogSec=60", "Restart=always", "RefuseManualStop=yes", "Environment=FOCUS_SERVICE=1"):
            self.assertIn(line, text)


class OnlyTheRealService(unittest.TestCase):
    """Un vigilante de prueba (sin FOCUS_SERVICE=1) nunca toca systemd, GNOME ni Zen, aunque herede INVOCATION_ID."""

    def test_test_daemons_never_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = Paths(base / "config", base / "data", base / "run")
            paths.config_dir.mkdir(parents=True)
            paths.config_file.write_text(CONFIG, encoding="utf-8")
            window = FakeWindowBackend()
            window.window = ZEN
            control = FakeExtensionControl()
            control.state = {"enabled": False, "state": 2.0, "error": ""}
            env = {k: v for k, v in os.environ.items() if k != "FOCUS_SERVICE"}
            env["INVOCATION_ID"] = "heredado-de-una-terminal"
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(service, "repair") as repair:
                daemon = Daemon(paths, window_backend=window, idle_backend=FakeIdleBackend(), clock=FakeClock(START),
                                notifier=RecordingNotifier(), serve=True, server_port=0, extension_control=control,
                                gnome_extensions_dir=base / "ext")
                daemon.start()
                try:
                    self.assertFalse(daemon.guard)
                    for _ in range(130):
                        daemon.tick()
                        daemon.clock.advance(1)  # type: ignore[attr-defined]
                finally:
                    daemon.shutdown()
            repair.assert_not_called()
            self.assertEqual(control.enable_calls, 0)
            self.assertEqual((window.minimized, window.closed), ([], []))


class Watchdog(unittest.TestCase):
    def test_sd_notify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "notify")
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
                server.bind(path)
                with mock.patch.dict(os.environ, {"NOTIFY_SOCKET": path}):
                    self.assertTrue(sd_notify("WATCHDOG=1"))
                self.assertEqual(server.recv(64), b"WATCHDOG=1")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(sd_notify("READY=1"), "fuera de systemd no hace nada")


if __name__ == "__main__":
    unittest.main()
