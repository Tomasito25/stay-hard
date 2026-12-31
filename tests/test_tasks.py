"""Tareas y proyectos dentro de STAY HARD: almacén con revisión, copias, lo traído de
GSD, horas reales por tarea y lo que cabe hoy. Todos los datos son inventados."""

import contextlib
import http.client
import io
import json
import logging
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

from focus import cli
from focus import tasks as task_rules
from focus.config import example_config_text
from focus.daemon import Daemon
from focus.paths import Paths
from focus.store import DocsConflict, Store
from tests.fakes import TERMINAL, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

MADRID = ZoneInfo("Europe/Madrid")
START = datetime(2026, 11, 25, 10, 0, tzinfo=MADRID).timestamp()  # miércoles


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


def task(task_id: str, title: str = "Lijar la mesa", **extra: Any) -> dict[str, Any]:
    return {"id": task_id, "title": title, "status": "next", **extra}


def put(value: dict[str, Any], store: str = "tasks") -> dict[str, Any]:
    return {"store": store, "value": value}


class Base(unittest.TestCase):
    serve = False

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(example_config_text(), encoding="utf-8")
        self.clock = FakeClock(START)
        self.notifier = RecordingNotifier()
        window = FakeWindowBackend()
        window.window = TERMINAL
        self.idle = FakeIdleBackend()
        self.daemon = Daemon(
            self.paths,
            window_backend=window,
            idle_backend=self.idle,
            clock=self.clock,
            notifier=self.notifier,
            player=lambda name: None,
            serve=self.serve,
            server_port=0,
        )
        self.daemon.start()
        self.daemon.tick()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def save(self, base: int, *puts: dict[str, Any], dels: list[dict[str, str]] | None = None) -> tuple[int, dict[str, Any]]:
        return self.daemon.tasks.save({"base": base, "puts": list(puts), "dels": dels or []})

    def run_for(self, seconds: float, step: float = 10) -> None:
        end = self.clock.wall + seconds
        while self.clock.wall < end:
            self.daemon.tick()
            self.clock.advance(min(step, end - self.clock.wall))
        self.daemon.tick()

    def add_productive(self, day: str, start: float, seconds: float) -> None:
        with self.daemon.api_store() as store:
            store.conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source)"
                " VALUES (?, ?, ?, 'productive', 'org.gnome.Ptyxis', NULL, 'x', 'window')",
                (start, start + seconds, day),
            )


class Documents(Base):
    def test_save_and_read(self) -> None:
        self.assertEqual(self.daemon.tasks.info()["data"], {s: [] for s in task_rules.STORES})
        status, answer = self.save(0, put(task("a", nuevo=[1, {"x": None}])), put({"id": "p1", "name": "Taller"}, "projects"))
        self.assertEqual((status, answer), (200, {"ok": True, "rev": 1, "stale": False}))
        info = self.daemon.tasks.info()
        self.assertEqual(info["rev"], 1)
        self.assertEqual(info["data"]["tasks"], [task("a", nuevo=[1, {"x": None}])], "se guarda tal cual, también lo que no conoce")
        self.assertEqual(info["data"]["projects"], [{"id": "p1", "name": "Taller"}])
        self.assertEqual(self.daemon.status()["tasks_rev"], 1)

    def test_old_tab_never_overwrites(self) -> None:
        self.save(0, put(task("a", "Primera")), put(task("b")))
        self.save(1, put(task("a", "La buena")))
        status, answer = self.save(1, put(task("a", "La vieja")), put(task("c")))
        self.assertEqual((status, answer["conflict"], answer["rev"]), (409, True, 2))
        titles = {t["id"]: t["title"] for t in self.daemon.tasks.info()["data"]["tasks"]}
        self.assertEqual(titles, {"a": "La buena", "b": "Lijar la mesa"}, "si algo choca no se guarda nada de ese envío")
        status, answer = self.save(1, put(task("b", "Otra cosa")))
        self.assertEqual((status, answer), (200, {"ok": True, "rev": 3, "stale": True}), "otro documento sí, y avisa de que hay novedades")

    def test_same_thing_from_two_tabs_is_not_a_conflict(self) -> None:
        self.save(0, put(task("a")))
        self.save(1, put(task("a", "Nueva")), put(task("b")))
        self.assertEqual(self.save(1, put(task("a", "Nueva"))), (200, {"ok": True, "rev": 2, "stale": True}), "y avisa de que hay más")
        self.assertEqual(self.save(2, put(task("a", "Nueva"))), (200, {"ok": True, "rev": 2, "stale": False}))

    def test_delete_raises_the_revision(self) -> None:
        self.save(0, put(task("a")))
        self.assertEqual(self.save(1, dels=[{"store": "tasks", "id": "a"}])[1]["rev"], 2)
        self.assertEqual(self.daemon.tasks.info()["data"]["tasks"], [])
        self.assertEqual(self.daemon.tasks.info()["rev"], 2)
        self.assertEqual(self.save(1, put(task("a", "Resucitada")))[0], 409, "una pestaña vieja no devuelve lo borrado")
        self.assertEqual(self.save(2, put(task("a", "Deshacer")))[0], 200, "deshacer sí")

    def test_bad_requests(self) -> None:
        for body in (
            {},
            {"base": "1", "puts": []},
            {"base": 0, "puts": [{"store": "otra", "value": {"id": "x"}}]},
            {"base": 0, "puts": [{"store": "tasks", "value": {"title": "sin id"}}]},
            {"base": 0, "puts": [{"store": "tasks", "value": {"id": ""}}]},
            {"base": 0, "puts": [], "dels": [{"store": "tasks"}]},
            {"base": 0, "puts": "no"},
        ):
            self.assertEqual(self.daemon.tasks.save(body)[0], 400, body)
        self.assertEqual(self.daemon.tasks.info()["rev"], 0)

    def test_replace_keeps_a_copy(self) -> None:
        self.save(0, put(task("a")), put(task("b")))
        status, answer = self.daemon.tasks.replace({"base": 1, "reason": "importar", "data": {"tasks": [task("c")]}})
        self.assertEqual((status, answer["rev"]), (200, 2))
        self.assertEqual([t["id"] for t in self.daemon.tasks.info()["data"]["tasks"]], ["c"])
        copies = self.daemon.tasks.copies()["backups"]
        self.assertEqual([(c["name"][:20], c["tasks"]) for c in copies], [("antes-de-importar_20", 2)])
        status, saved = self.daemon.tasks.copy({"name": copies[0]["name"]})
        self.assertEqual((status, sorted(t["id"] for t in saved["data"]["tasks"])), (200, ["a", "b"]))
        self.assertEqual(self.daemon.tasks.replace({"base": 1, "data": {"tasks": []}})[0], 409, "ni reemplazar todo desde una pestaña vieja")
        self.assertEqual(self.daemon.tasks.replace({"base": 2, "data": {"tasks": [{"title": "x"}]}})[0], 400)
        self.assertEqual(self.daemon.tasks.replace({"base": 2, "data": "nada"})[0], 400)

    def test_daily_copy(self) -> None:
        self.save(0, put(task("a")))
        self.assertEqual(self.daemon.tasks.copies()["backups"], [], "no hay nada que copiar antes de la primera")
        self.save(1, put(task("a", "Segunda")))
        self.save(2, put(task("a", "Tercera")))
        folder = self.paths.data_dir / "copias" / "tareas"
        self.assertEqual([p.name for p in folder.iterdir()], ["2026-11-25.json"], "una al día: como estaba antes del segundo cambio")
        self.assertEqual(json.loads((folder / "2026-11-25.json").read_text())["tasks"][0]["title"], "Lijar la mesa")
        self.assertEqual((folder / "2026-11-25.json").stat().st_mode & 0o777, 0o600)
        self.clock.advance(86400)
        self.save(3, put(task("a", "Cuarta")))
        self.assertEqual(json.loads((folder / "2026-11-26.json").read_text())["tasks"][0]["title"], "Tercera")

    def test_copies_are_limited_and_safe(self) -> None:
        folder = self.paths.data_dir / "copias" / "tareas"
        data = {s: [] for s in task_rules.STORES} | {"tasks": [task("a")]}
        for day in range(1, 32):
            task_rules.write_copy(folder, f"2026-10-{day:02d}", data, START)
        for n in range(25):
            task_rules.write_copy(folder, f"antes-de-borrar_2026-10-01_1200{n:02d}", data, START)
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(len([n for n in names if n.startswith("2026")]), task_rules.KEEP_DAYS)
        self.assertNotIn("2026-10-01.json", names, "se va la más vieja")
        self.assertEqual(len([n for n in names if n.startswith("antes")]), task_rules.KEEP_BEFORE)
        for bad in ("../../config/token", "../focus.db", "2026-10-05.json/..", "", "no-existe.json"):
            self.assertEqual(self.daemon.tasks.copy({"name": bad})[0], 404, bad)

    def test_store_conflict_is_atomic(self) -> None:
        with self.daemon.api_store() as store:
            store.docs_save(0, [("tasks", task("a"))], [])
            with self.assertRaises(DocsConflict):
                store.docs_save(0, [("tasks", task("z")), ("tasks", task("a", "Otra"))], [])
            self.assertEqual([t["id"] for t in store.docs()["tasks"]], ["a"])


class OverHttp(Base):
    serve = True

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        assert self.daemon.server is not None
        conn = http.client.HTTPConnection("127.0.0.1", self.daemon.server.port, timeout=10)
        try:
            token = self.paths.token_file.read_text(encoding="utf-8").strip()
            conn.request(method, path, json.dumps(body) if body is not None else None, {"Authorization": f"Bearer {token}"})
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_routes_and_body_limit(self) -> None:
        big = "x" * (1024 * 1024)
        self.assertEqual(self.call("POST", "/api/tasks/save", {"base": 0, "puts": [put(task("a", notes=big))]})[0], 200)
        self.assertEqual(self.call("GET", "/api/tasks")[1]["data"]["tasks"][0]["notes"], big)
        self.assertEqual(self.call("POST", "/api/tasks/save", {"base": 0, "puts": [put(task("a"))]})[0], 409)
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):  # corta sin leerlo entero
            self.assertEqual(self.call("POST", "/api/tasks/save", {"base": 1, "puts": [put(task("b", notes=big * 5))]})[0], 413)
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.assertEqual(self.call("POST", "/api/prefs", {"intention": big})[0], 413, "las demás rutas siguen con su límite de siempre")
        self.assertEqual(self.call("GET", "/api/tasks/copies")[0], 200)
        self.assertEqual(self.call("GET", "/api/tasks/copy?name=nada.json")[0], 404)
        self.assertIn("capacity", self.call("GET", "/api/tasks/hours")[1])

    def test_half_an_emoji_does_not_break_reading(self) -> None:
        self.assertEqual(self.call("POST", "/api/tasks/save", {"base": 0, "puts": [put(task("a", "corta \ud83d"))]})[0], 200)
        self.assertEqual(self.call("GET", "/api/tasks")[0], 200)


class FromGsd(unittest.TestCase):
    DATA = {
        "app": "gsd",
        "savedAt": "2026-11-25T09:00:00.000Z",
        "tasks": [task("a", raro={"b": 1}), task("b", status="done", completed=True)],
        "projects": [{"id": "p1", "name": "Taller", "code": "P01"}],
        "waitings": [],
        "sessions": [],
        "meta": [{"id": "settings", "contexts": ["@casa"]}],
    }

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.gsd = base / "gsd"
        self.gsd.mkdir()
        self.write(self.DATA)
        (self.gsd / "avisos-enviados.json").write_text(json.dumps({"a|2026-11-24T09:00": "2026-11-24T09:00:10.000Z"}))
        self.env = {"FOCUS_CONFIG_DIR": str(base / "c"), "FOCUS_DATA_DIR": str(base / "d"), "FOCUS_RUNTIME_DIR": str(base / "r")}
        self.db = base / "d" / "focus.db"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, data: Any) -> None:
        (self.gsd / "gsd-data.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def focus(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["gsd", str(self.gsd), *args])
        return code, out.getvalue()

    def docs(self) -> dict[str, list[dict[str, Any]]]:
        store = Store(self.db)
        try:
            return store.docs()
        finally:
            store.close()

    def test_brings_everything(self) -> None:
        code, out = self.focus()
        self.assertEqual(code, 0, out)
        self.assertIn("2 tareas (1 hecha)", out)
        self.assertEqual(self.docs(), {s: self.DATA[s] for s in task_rules.STORES})
        store = Store(self.db)
        self.assertEqual(set(store.reminders_sent()), {"a|2026-11-24T09:00"})
        store.close()

    def test_never_on_top_without_asking(self) -> None:
        self.focus()
        self.write({**self.DATA, "tasks": [task("z")]})
        code, out = self.focus()
        self.assertEqual(code, 1)
        self.assertIn("--reemplazar", out)
        self.assertEqual(len(self.docs()["tasks"]), 2)
        self.assertEqual(self.focus("--reemplazar")[0], 0)
        self.assertEqual([t["id"] for t in self.docs()["tasks"]], ["z"])
        copies = list((self.db.parent / "copias" / "tareas").glob("antes-de-importar_*.json"))
        self.assertEqual(len(json.loads(copies[0].read_text())["tasks"]), 2)

    def test_bad_files_change_nothing(self) -> None:
        for bad in ("{", "[]", {"projects": []}, {"tasks": [{"title": "sin id"}]}, {"tasks": [task("a"), task("a")]}):
            self.write(bad)
            self.assertEqual(self.focus()[0], 1, bad)
        (self.gsd / "gsd-data.json").unlink()
        self.assertEqual(self.focus()[0], 1)
        self.assertFalse(self.db.exists() and any(self.docs().values()))


class Hours(Base):
    def start_session(self, **extra: Any) -> None:
        answer = self.daemon.action_start({"action": {"kind": "session_start", "session": {"mode": "timer", "minutes": 30, "rigidity": "none", **extra}}})
        self.assertTrue(answer["ok"], answer)

    def test_session_time_goes_to_its_task(self) -> None:
        self.start_session(name="Lijar", task_id="a")
        self.run_for(600)
        self.assertEqual(self.daemon.session_info()["session"]["task_id"], "a")
        self.assertAlmostEqual(self.daemon.tasks.hours()["tasks"]["a"], 600, delta=2, msg="también la que está en marcha")
        self.daemon.action_start({"action": {"kind": "session_pause", "minutes": 5}})
        self.run_for(300)
        self.daemon.tick()
        self.run_for(1200)
        info = self.daemon.session_info()
        self.assertIsNone(info["session"])
        self.assertEqual((info["last"]["task_id"], info["last"]["end_reason"]), ("a", "completada"))
        hours = self.daemon.tasks.hours()
        self.assertAlmostEqual(hours["tasks"]["a"], 1800, delta=15, msg="sin la pausa")
        self.assertAlmostEqual(hours["days"]["2026-11-25"], 1800, delta=15)
        self.start_session(name="Suelta")
        self.run_for(60)
        hours = self.daemon.tasks.hours()
        self.assertEqual(set(hours["tasks"]), {"a"}, "una sesión sin tarea no se apunta a ninguna")
        self.assertAlmostEqual(hours["days"]["2026-11-25"], 1860, delta=20)

    def test_survives_a_restart(self) -> None:
        self.start_session(task_id="a")
        with self.daemon.api_store() as store:
            session = store.active_session()
        assert session is not None
        self.assertEqual(session.task_id, "a")

    def test_capacity(self) -> None:
        capacity = self.daemon.tasks.hours()["capacity"]
        self.assertEqual((capacity["days"], capacity["avg_s"]), (0, 4 * 3600), "sin historial, tu objetivo")
        self.add_productive("2026-11-24", START - 86400, 3 * 3600)
        self.add_productive("2026-11-23", START - 2 * 86400, 1 * 3600)
        self.add_productive("2026-10-01", START - 55 * 86400, 9 * 3600)
        self.add_productive("2026-11-25", START - 3600, 1800)
        capacity = self.daemon.tasks.hours()["capacity"]
        self.assertEqual((capacity["days"], capacity["avg_s"]), (2, 2 * 3600), "solo los últimos 14 días, y hoy no entra en la media")
        self.assertAlmostEqual(capacity["left_s"], 5400, delta=2)
        self.add_productive("2026-11-25", START - 7200, 3 * 3600)
        self.assertEqual(self.daemon.tasks.hours()["capacity"]["left_s"], 0, "nunca menos de cero")

    def test_capacity_before_midnight(self) -> None:
        self.add_productive("2026-11-24", START - 86400, 5 * 3600)
        boundary = self.daemon._next_boundary(START)
        self.clock.advance(boundary - START - 1200)
        self.assertAlmostEqual(self.daemon.tasks.hours()["capacity"]["left_s"], 1200, delta=2, msg="lo que queda de día manda")


class RemindersInDaemon(Base):
    def test_sends_once(self) -> None:
        self.notifier.calls.clear()
        self.save(0, put(task("a", "Llamar al fontanero", reminder="2026-11-25T10:05")))
        self.run_for(280)
        self.assertEqual([c for c in self.notifier.calls if "fontanero" in c[1]], [])
        self.run_for(120)
        self.run_for(300)
        self.assertEqual([c[0] for c in self.notifier.calls if "fontanero" in c[1]], ["STAY HARD: aviso"])


if __name__ == "__main__":
    unittest.main()
