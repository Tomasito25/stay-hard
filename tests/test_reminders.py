"""Los avisos de tareas y hábitos: cuándo tocan y cuándo no."""

import unittest
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from focus.reminders import due

MADRID = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 11, 25, 10, 0, 20, tzinfo=MADRID)  # miércoles (3 en JavaScript)


def run(tasks: list[dict[str, Any]] = [], projects: list[dict[str, Any]] = [], habits: list[Any] = [], sent: set[str] = set(), now: datetime = NOW) -> list[Any]:  # noqa: B006
    data = {"tasks": tasks, "projects": projects, "meta": [{"id": "settings", "habits": habits}]}
    return due(data, sent, now.timestamp(), MADRID)


def task(**extra: Any) -> dict[str, Any]:
    return {"id": "a", "title": "Llamar", "status": "next", "reminder": "2026-11-25T10:00", **extra}


def habit(**extra: Any) -> dict[str, Any]:
    return {"id": "h", "title": "Correr", "time": "10:00", "days": [3], "kind": "check", **extra}


class Tasks(unittest.TestCase):
    def test_on_time(self) -> None:
        [notice] = run([task(projectId="p", deadline="2026-11-30")], [{"id": "p", "name": "Casa", "code": "P02"}])
        self.assertEqual((notice.key, notice.title, notice.urgent, notice.stale), ("a|2026-11-25T10:00", "STAY HARD: aviso", False, False))
        self.assertEqual(notice.body, "Llamar\nP02 Casa\nFecha tope: 30/11/2026")
        self.assertEqual(run([task(reminder="2026-11-25T10:01")]), [], "todavía no")
        self.assertEqual(run([task()], sent={"a|2026-11-25T10:00"}), [], "ya se avisó")

    def test_urgent(self) -> None:
        self.assertEqual([(n.title, n.urgent) for n in run([task(isOneThing=True)])], [("STAY HARD: lo único", True)])
        self.assertTrue(run([task(deadline="2026-11-25")])[0].urgent)

    def test_late(self) -> None:
        self.assertIn("(debía sonar a las 09:00)", run([task(reminder="2026-11-25T09:00")])[0].body)
        self.assertTrue(run([task(reminder="2026-11-23T09:00")])[0].stale, "más de un día tarde: se apunta y no se avisa")

    def test_not_for_these(self) -> None:
        paused = [{"id": "p", "name": "Casa", "status": "paused"}]
        for bad in (task(completed=True), task(status="someday"), task(status="reference"), task(reminder="mañana"), task(reminder="2026-13-45T10:00"), task(reminder=None)):
            self.assertEqual(run([bad]), [], bad)
        self.assertEqual(run([task(projectId="p")], paused), [])


class Deadlines(unittest.TestCase):
    EVE = datetime(2026, 11, 25, 18, 0, 5, tzinfo=MADRID)

    def test_the_evening_before(self) -> None:
        casa = {"id": "p", "name": "Casa", "deadline": "2026-11-26", "createdAt": "2026-11-01T10:00:00.000Z"}
        tasks = [task(reminder=None, deadline="2026-11-26", projectId="p"), task(id="b", title="Ensayo", reminder=None, deadline="2026-11-26"), task(id="c", reminder=None, deadline="2026-11-27")]
        self.assertEqual(run(tasks, [casa]), [], "por la mañana, todavía no")
        [notice] = run(tasks, [casa], now=self.EVE)
        self.assertEqual((notice.key, notice.title, notice.urgent, notice.stale), ("tope|2026-11-26", "STAY HARD: vence mañana", False, False))
        self.assertEqual(notice.body, "Entrega de Casa: queda 1 tarea\nLlamar (Casa)\nEnsayo")
        self.assertEqual(run(tasks, [casa], sent={"tope|2026-11-26"}, now=self.EVE), [], "una vez")

    def test_if_the_computer_was_off(self) -> None:
        [notice] = run([task(reminder=None, deadline="2026-11-25")])
        self.assertEqual((notice.key, notice.title, notice.urgent), ("tope|2026-11-25", "STAY HARD: vence hoy", True))
        self.assertEqual(run([task(reminder=None, deadline="2026-11-25", createdAt="2026-11-25T08:00:00.000Z")]), [], "la acabas de escribir: ya lo sabes")
        self.assertEqual(run([task(reminder=None, deadline="2026-11-24")]), [], "pasado el día ya no avisa: sigue en Hoy")

    def test_not_for_these(self) -> None:
        def eve(tasks: list[Any], projects: list[Any] = []) -> list[str]:  # noqa: B006
            return [n.body for n in run(tasks, projects, now=self.EVE)]

        day = {"reminder": None, "deadline": "2026-11-26"}
        for bad in (task(**day, completed=True), task(**day, status="someday"), task(**day, status="reference"), task(reminder=None, deadline="mañana")):
            self.assertEqual(eve([bad]), [], bad)
        for status in ("paused", "done"):
            self.assertEqual(eve([], [{"id": "p", "name": "Casa", "deadline": "2026-11-26", "status": status}]), [])
        self.assertEqual(eve([task(**day, projectId="p")], [{"id": "p", "name": "Casa", "status": "paused"}]), [])
        self.assertEqual(eve([], [{"id": "p", "name": "Casa", "deadline": "2026-11-26"}]), ["Entrega de Casa: todo hecho"])
        self.assertEqual(eve([task(**day, id=str(i), title=f"T{i}") for i in range(7)]), ["T0\nT1\nT2\nT3\nT4\ny 2 más"])


class Habits(unittest.TestCase):
    def test_kinds(self) -> None:
        self.assertEqual([(n.key, n.title, n.body) for n in run(habits=[habit()])], [("habito|h|2026-11-25T10:00", "STAY HARD: hábito", "Correr")])
        self.assertEqual(run(habits=[habit(log={"2026-11-25": 1})]), [], "ya hecho")
        self.assertEqual(run(habits=[habit(done=["2026-11-25"])]), [], "ya hecho (formato antiguo)")
        [amount] = run(habits=[habit(kind="amount", target=8, unit="vasos", log={"2026-11-25": 3})])
        self.assertEqual(amount.body, "Correr\nLlevas 3 de 8 vasos")
        self.assertEqual(run(habits=[habit(kind="amount", target=8, log={"2026-11-25": 8})]), [])
        [limit] = run(habits=[habit(kind="limit", target=2, unit="cafés", log={"2026-11-25": 1}, cue="Tras comer")])
        self.assertEqual(limit.body, "Correr\nComo mucho 2 cafés · llevas 1\nTras comer")
        self.assertEqual(run(habits=[habit(kind="limit", target=2, log={"2026-11-25": 3})]), [], "ya caído")
        self.assertEqual(run(habits=[habit(kind="quit")])[0].body, "Hoy no: Correr")
        self.assertEqual(run(habits=[habit(kind="quit", log={"2026-11-25": 1})]), [])

    def test_when(self) -> None:
        for bad in (
            habit(days=[2]), habit(days=None), habit(time=""), habit(time="10:30"), habit(start="2026-12-01"),
            habit(pauses=[{"from": "2026-11-20", "to": None}]), habit(id=""), None,
        ):
            self.assertEqual(run(habits=[bad]), [], bad)
        self.assertEqual(len(run(habits=[habit(pauses=[{"from": "2026-11-01", "to": "2026-11-10"}])])), 1)
        self.assertIn("(tocaba a las 10:00)", run(habits=[habit()], now=NOW + timedelta(hours=1))[0].body)

    def test_garbage(self) -> None:
        self.assertEqual(due({}, set(), NOW.timestamp(), MADRID), [])
        self.assertEqual(due({"tasks": [None, {}], "meta": [None]}, set(), NOW.timestamp(), MADRID), [])


if __name__ == "__main__":
    unittest.main()
