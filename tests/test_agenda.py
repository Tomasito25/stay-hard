"""Las tareas que enseñan los widgets del móvil: las mismas que «Hoy» en el panel."""

import json
import re
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from focus import agenda
from tests.test_phone import Phone

FIXTURE = (Path(__file__).parent / "panel" / "hoy.json").read_text(encoding="utf-8")
MADRID = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 29, 18, 0, tzinfo=MADRID)


def day(n: int) -> str:
    return (NOW.date() + timedelta(days=n)).isoformat()


def ask(tasks: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    tasks = [{"id": f"t{i}", "title": f"T{i}", "status": "next", "createdAt": f"2026-01-{i + 1:02}T10:00:00.000Z", **t} for i, t in enumerate(tasks)]
    return agenda.pending({"tasks": tasks, **more}, {}, NOW.timestamp(), MADRID)


def ids(answer: dict[str, Any]) -> list[str]:
    return [t["id"] for t in answer["tasks"]]


class Agenda(unittest.TestCase):
    def test_today_is_the_same_list_as_the_panel(self) -> None:
        data = json.loads(re.sub(r"\{([+-]\d+)\}", lambda m: day(int(m[1])), FIXTURE))
        answer = agenda.pending(data, data["spent_s"], NOW.timestamp(), MADRID)
        now = [t for t in answer["tasks"] if (t["day"] or day(0)) <= day(0)]
        self.assertEqual([[t["id"], t["minutes"]] for t in now], data["hoy"])
        self.assertEqual([(t["id"], t["day"]) for t in answer["tasks"][len(now):]], [("manana", day(1)), ("diaria-manana", day(1)), ("aplazada", day(2)), ("vence-pronto", day(2)), ("promesa-futura", day(3))], "y detrás, lo que viene")
        self.assertEqual((now[2]["project"], now[2]["guessed"], now[3]["guessed"]), ("Puente", False, True))

    def test_a_reminder_or_a_deadline_gives_the_day_to_what_has_none(self) -> None:
        answer = ask([
            {"status": "inbox", "reminder": f"{day(0)}T19:30"},
            {"deadline": day(0)},
            {"deadline": day(-3)},  # ya pasó y sigue sin hacerse
            {"dueDate": day(4), "deadline": day(0)},  # la planeaste para otro día
            {"reminder": f"{day(2)}T09:00", "deadline": day(5)},
            {"status": "waiting", "reminder": f"{day(0)}T10:00"},
            {"deadline": day(7)},  # más allá de lo que se manda
        ])
        self.assertEqual([(t["id"], t["day"], t["at"]) for t in answer["tasks"]], [
            ("t1", day(0), None), ("t2", day(-3), None), ("t0", day(0), f"{day(0)}T19:30"), ("t4", day(2), f"{day(2)}T09:00"), ("t3", day(4), None),
        ])
        self.assertEqual([t["only"] for t in answer["tasks"]], [False, False, True, True, False], "la del aviso, solo ese día; las demás se arrastran")

    def test_what_repeats_without_a_first_day(self) -> None:  # NOW es martes 29
        def rule(kind: str, **more: Any) -> dict[str, Any]:
            return {"recurrence": {"kind": kind, **more}}

        answer = ask([
            rule("daily"), rule("interval", n=3), rule("weekdays", days=[2]), rule("weekdays", days=[1, 4]), rule("monthly", day=29), rule("monthly", day=1),
            rule("monthly", day=28), rule("weekdays", days=[]), rule("weekdays", days="mar"), rule("nunca"), {"recurrence": "diario"}, {**rule("weekdays", days=[3]), "deadline": day(-1)},
        ])
        self.assertEqual([(t["id"], t["day"], t["only"]) for t in answer["tasks"]], [
            ("t11", day(-1), False), ("t0", None, False), ("t1", None, False), ("t2", day(0), True), ("t3", day(2), True), ("t5", day(3), True),
        ], "el día 29 del mes no existe para el panel: se queda en 28, y el 28 ya pasó")

    def test_yesterdays_plan_and_broken_data_do_not_matter(self) -> None:
        plan = {"id": "plan", "day": day(-1), "items": [{"id": "t1"}]}
        answer = ask([{"dueDate": day(0), "minutes": "mucho", "projectId": "no-existe", "step": "dos"}, {"dueDate": day(0), "createdAt": None}, {"dueDate": "mañana", "deadline": 7, "reminder": "luego"}], meta=[plan], projects=["?"])
        self.assertEqual(sorted(ids(answer)), ["t0", "t1"])
        self.assertEqual({(t["minutes"], t["project"]) for t in answer["tasks"]}, {(30, "")})
        self.assertEqual(agenda.pending({}, {}, NOW.timestamp(), MADRID), {"day": day(0), "done": 0, "tasks": []})

    def test_done_today_by_the_clock_of_the_house(self) -> None:
        done = {"completed": True, "status": "done"}
        answer = ask([{**done, "completedAt": "2026-12-28T23:30:00.000Z"}, {**done, "completedAt": "2026-12-28T22:30:00.000Z"}, {**done, "completedAt": None}])
        self.assertEqual((answer["done"], answer["tasks"]), (1, []), "las 23:30 en UTC ya son de hoy aquí")


class Travels(Phone):
    def test_the_phone_receives_them(self) -> None:
        today = datetime.fromtimestamp(self.clock.wall, UTC).astimezone(self.daemon._tz).date().isoformat()
        doc = {"id": "a", "title": "Física", "status": "next", "dueDate": today, "minutes": 50}
        code, _ = self.daemon.tasks.save({"base": self.daemon.tasks.info()["rev"], "puts": [{"store": "tasks", "value": doc}]})
        self.assertEqual(code, 200)
        self.assertEqual([(t["title"], t["minutes"]) for t in self.sync()["today"]["tasks"]], [("Física", 50)])
        self.start(name="Física", minutes=50, task_id="a", away=True)
        self.clock.advance(1200)
        self.assertEqual(self.sync()["today"]["tasks"][0]["minutes"], 30, "lo que ya llevas de sesión no te queda")


del Phone  # que no se repitan aquí las pruebas de su base


if __name__ == "__main__":
    unittest.main()
