"""El móvil ha estado solo un rato: al volver, lo de los dos lados se junta sin perder nada."""

import io
import json
import unittest
import zipfile
from pathlib import Path
from typing import Any

from focus import panelzip, reunite
from focus.daemon import PANEL_DIR
from tests.test_phone import ANKI, CHROME, INSTA, WHATSAPP, Phone as _Phone
from tests.test_sessions import START

BASE = {"id": "a", "title": "Lijar", "status": "next", "notes": "", "dueDate": None, "subtasks": [{"id": "s1", "title": "uno", "done": False}], "contexts": ["@casa"]}


class Documents(unittest.TestCase):
    def both(self, mine: dict[str, Any], theirs: dict[str, Any], base: dict[str, Any] = BASE) -> tuple[Any, Any]:
        return reunite.document(base, {**base, **mine}, {**base, **theirs})

    def test_each_side_changes_something_else(self) -> None:
        doc, said = self.both({"dueDate": "2026-12-31", "contexts": ["@casa", "@taller"]}, {"title": "Lijar y pintar", "contexts": ["@casa", "@tarde"]})
        self.assertEqual((doc["title"], doc["dueDate"], doc["contexts"]), ("Lijar y pintar", "2026-12-31", ["@casa", "@tarde", "@taller"]))
        self.assertIsNone(said)

    def test_the_same_field_on_both_sides_keeps_ours_and_tells(self) -> None:
        doc, said = self.both({"title": "Lijar piezas"}, {"title": "Lijar todo"})
        self.assertEqual(doc["title"], "Lijar todo")
        self.assertIn("«Lijar piezas»", str(said))

    def test_notes_on_both_sides_are_kept_whole(self) -> None:
        doc, said = self.both({"notes": "grano 120"}, {"notes": "con mascarilla"})
        self.assertEqual((doc["notes"], said), ("con mascarilla\n\ngrano 120", None))

    def test_what_the_panel_fills_in_is_not_a_change(self) -> None:
        base = {"id": "a", "title": "Lijar"}
        doc, said = reunite.document(base, {**base, "notes": "", "completed": False, "projectId": "p"}, {**base, "notes": "del PC"})
        self.assertEqual((doc["notes"], doc["projectId"], said), ("del PC", "p", None))

    def test_things_inside_a_list_are_joined_one_by_one(self) -> None:
        doc, _ = self.both(
            {"subtasks": [{"id": "s1", "title": "uno", "done": True}, {"id": "s2", "title": "dos", "done": False}]},
            {"subtasks": [{"id": "s1", "title": "UNO", "done": False}, {"id": "s3", "title": "tres", "done": False}]},
        )
        self.assertEqual([(s["id"], s["title"], s["done"]) for s in doc["subtasks"]], [("s1", "UNO", True), ("s3", "tres", False), ("s2", "dos", False)])

    def test_habits_ticked_on_both_sides(self) -> None:
        base = {"id": "settings", "habits": [{"id": "h", "title": "Leer", "log": {"2026-12-29": 1}}]}
        doc, said = reunite.document(
            base,
            {**base, "habits": [{"id": "h", "title": "Leer", "log": {"2026-12-29": 1, "2026-12-30": 1}}]},
            {**base, "habits": [{"id": "h", "title": "Leer", "log": {"2026-12-29": 1, "2026-12-31": 1}}]},
        )
        self.assertEqual((sorted(doc["habits"][0]["log"]), said), (["2026-12-29", "2026-12-30", "2026-12-31"], None))

    def test_done_is_done(self) -> None:
        done = {"completed": True, "status": "done", "completedAt": "2026-12-31T10:00:00.000Z"}
        doc, said = self.both(done, {"status": "waiting"})
        self.assertEqual((doc["completed"], doc["status"], said), (True, "done", None))
        doc, said = self.both({**done, "completedAt": "2026-12-31T11:00:00.000Z"}, done)
        self.assertEqual((doc["completed"], said), (True, None), "hecha en los dos sitios no es un conflicto")

    def test_deleting(self) -> None:
        self.assertEqual(reunite.document(BASE, None, BASE), (None, None), "borrada en el móvil")
        doc, said = reunite.document(BASE, None, {**BASE, "title": "Otra"})
        self.assertEqual((doc["title"], bool(said)), ("Otra", True), "lo que cambió aquí no se borra a ciegas")
        doc, said = reunite.document(BASE, {**BASE, "title": "Otra"}, None)
        self.assertEqual((doc, bool(said)), (None, True))
        self.assertEqual(reunite.document(BASE, {**BASE, "status": "scheduled"}, None), (None, None), "lo que cambia solo no se cuenta")
        self.assertEqual(reunite.document(None, BASE, None), (BASE, None), "nueva")


class Alone(_Phone):
    def back(self, usage: Any = (), **diary: Any) -> dict[str, Any]:
        return self.sync(usage, have=None, diary=diary)

    def docs(self, name: str = "tasks") -> dict[str, Any]:
        return {d["id"]: d for d in self.daemon.tasks.info()["data"][name]}

    def save(self, *docs: dict[str, Any]) -> None:
        self.daemon.tasks.save({"base": self.daemon.tasks.rev, "puts": [{"store": "tasks", "value": d} for d in docs]})

    def test_the_old_app_gets_what_it_knew(self) -> None:
        answer = self.sync()
        self.assertFalse({"tasks", "copy", "said", "panel"} & set(answer))

    def test_a_copy_to_go_on_alone(self) -> None:
        self.save(BASE)
        answer = self.sync(have=None, diary={})
        self.assertEqual((answer["tasks"]["data"]["tasks"], answer["tasks"]["rev"]), ([BASE], self.daemon.tasks.rev))
        self.assertTrue(all(answer["copy"][path]["answer"]["ok"] for path in ("/api/status", "/api/stats/week", "/api/config", "/api/prefs")))
        self.clock.advance(5)
        held = {path: copy["which"] for path, copy in answer["copy"].items()}
        again = self.sync(have=self.daemon.tasks.rev, copy=held, diary={})
        self.assertNotIn("tasks", again, "si no ha cambiado nada, no viaja otra vez")
        self.assertFalse({"/api/config", "/api/settings", "/api/prefs", "surrender"} & set(again["copy"]))
        self.assertIn("/api/status", again["copy"], "la hora sí ha cambiado")
        first, *_, last = answer["copy"]["surrender"]["answer"]
        self.assertEqual([s["kind"] for s in first], ["wait", "copy_text"])
        self.assertEqual((first[0]["seconds"], last[0]["seconds"]), (60, 240), "rendirse otra vez cuesta más, hasta ×4")

    def test_tasks_from_both_sides(self) -> None:
        self.save(BASE)
        self.save({**BASE, "title": "Lijar todo"})
        new = {"id": "n", "title": "Comprar pilas", "status": "inbox"}
        diary = {"docs": [["tasks", "a", {**BASE, "dueDate": "2026-12-31"}, BASE], ["tasks", "n", new, None]]}
        answer = self.back(**diary)
        self.assertEqual((self.docs()["a"]["title"], self.docs()["a"]["dueDate"], self.docs()["n"]), ("Lijar todo", "2026-12-31", new))
        self.assertEqual({d["id"] for d in answer["tasks"]["data"]["tasks"]}, {"a", "n"}, "y vuelve ya junto")
        rev = self.daemon.tasks.rev
        self.back(**diary)
        self.assertEqual(self.daemon.tasks.rev, rev, "si la respuesta se pierde, repetirlo no cambia nada")
        self.assertTrue(list(self.daemon.tasks.folder.glob("*.json")), "y antes de tocar nada hay copia del día")

    def test_one_bad_thing_does_not_stop_the_rest(self) -> None:
        answer = self.back(docs=[["tasks", "x", {"id": "otro"}, None]], sessions=[{"mode": "raro"}], posts=[{"path": "/api/quit/start", "body": {}, "at": START}])
        self.assertEqual(len(answer["said"]), 3)
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM events WHERE kind = 'movil_sin_juntar'")[0]["n"], 3, "queda apuntado entero")
        self.assertEqual(self.daemon.phone.sync({"now": self.clock.wall, "diary": [1]})[0], 400)

    def test_a_label_counts_from_when_you_put_it(self) -> None:
        self.clock.advance(900)
        post = {"path": "/api/classify", "body": {"kind": "app", "value": WHATSAPP, "category": "distracting"}, "at": START + 600}
        answer = self.back([(START, START + 900, WHATSAPP)], posts=[post])
        self.assertEqual([u[1:4] for u in self.used()], [("neutral", 0, 600), ("distracting", 600, 900)])
        self.assertEqual((answer["apps"][WHATSAPP], answer["said"]), ("distracting", []))

    def test_what_was_asked_there_is_done_once(self) -> None:
        post = {"id": "p1", "path": "/api/block/add", "body": {"domain": "tiktok.com"}, "at": START}
        self.assertEqual(self.back(posts=[post])["said"], [])
        self.assertEqual(self.back(posts=[post])["said"], [], "la respuesta se perdió y lo manda otra vez")
        self.assertIn("tiktok.com", self.daemon.config_info()["blocked"]["domains"])

    def test_relaxing_costs_the_same(self) -> None:
        answer = self.back(posts=[{"path": "/api/classify", "body": {"kind": "app", "value": INSTA, "category": "neutral"}, "at": START}])
        self.assertEqual(answer["apps"][INSTA], "distracting")
        self.assertIn("Cuarentena", answer["said"][0])

    def session(self, **more: Any) -> dict[str, Any]:
        return {"mode": "timer", "name": "Tema 4", "profile": "estudio", "rigidity": "locked", "started_at": START + 60, "planned_s": 1800, "away": True, "task_id": "a", **more}

    def test_a_session_done_there(self) -> None:
        self.clock.advance(7200)
        done = self.session(ended_at=START + 1980, end_reason="completada", paused_s=120, pauses_used=1, pauses=[[START + 600, START + 720, 2]])
        for _ in range(2):
            self.back([(START + 60, START + 660, ANKI), (START + 660, START + 700, INSTA)], sessions=[done])
        (row,) = self.rows("SELECT * FROM sessions")
        self.assertEqual((row["end_reason"], row["ended_at"] - START, row["paused_s"]), ("completada", 1980, 120))
        self.assertEqual(json.loads(row["summary"]), {"productive": 540.0}, "sin lo de la pausa")
        self.assertEqual(self.daemon.tasks.hours()["tasks"], {"a": 1800})
        self.assertIsNone(self.daemon.status()["session"])

    def test_a_session_still_going_goes_on_here(self) -> None:
        self.clock.advance(600)
        answer = self.back(sessions=[self.session()])
        session = self.daemon.status()["session"]
        self.assertEqual((session["name"], session["elapsed_s"], answer["windows"][0]["label"]), ("Tema 4", 540, "tu sesión «Tema 4»"))
        self.clock.advance(1500)
        self.daemon.tick()
        self.daemon.tick()
        self.assertEqual(self.rows("SELECT end_reason FROM sessions")[0]["end_reason"], "completada")

    def test_one_on_each_side(self) -> None:
        self.clock.advance(300)
        self.start(name="Teclado", minutes=50, rigidity="none")
        self.back(sessions=[self.session()])
        self.assertEqual(self.daemon.status()["session"]["name"], "Teclado")
        self.assertEqual([(r["name"], r["end_reason"]) for r in self.rows("SELECT * FROM sessions ORDER BY started_at")], [("Tema 4", "juntada"), ("Teclado", None)])

    def test_one_from_here_finished_there(self) -> None:
        self.start(mode="stopwatch", min_minutes=10, name="Crono", away=True)
        self.clock.advance(3600)
        raw = {**self.session(mode="stopwatch", planned_s=None, name="Crono", min_s=600, started_at=START), "pc": self.daemon.status()["session"]["id"]}
        self.back(sessions=[{**raw, "ended_at": START + 1500, "end_reason": "completada"}])
        self.assertIsNone(self.daemon.status()["session"])
        self.assertEqual([(r["ended_at"] - START, r["end_reason"]) for r in self.rows("SELECT * FROM sessions")], [(1500, "completada")])
        self.back(sessions=[raw])
        self.assertIsNone(self.daemon.status()["session"], "lo terminado no resucita")

    def test_giving_up_there_makes_the_next_one_dearer(self) -> None:
        self.clock.advance(600)
        self.back(sessions=[self.session(rigidity="challenge", ended_at=START + 300, end_reason="parada", challenged=True)])
        with self.daemon.api_store() as store:
            self.assertEqual(store.challenges_passed(self.daemon.today()), 1)

    def test_with_the_phone_clock_wrong(self) -> None:
        self.clock.advance(600)
        wrong = self.clock.wall - 3600
        self.sync(now=wrong, diary={"now": wrong, "sessions": [self.session(started_at=START - 3600, ended_at=START - 3600 + 300, end_reason="parada")]})
        self.assertEqual([r["started_at"] - START for r in self.rows("SELECT * FROM sessions")], [0])

    def test_what_a_profile_blocks(self) -> None:
        answer = self.sync(diary={})
        self.assertEqual(answer["profiles"]["duro"], {"apps": [], "categories": ["distracting"], "only_productive": True})
        self.assertEqual(answer["unruled"], [CHROME, WHATSAPP])

    def test_the_phone_decides_with_the_profile_like_here(self) -> None:
        for profile in ("estudio", "extra", "duro"):
            self.start(profile=profile, rigidity="none")
            old, new = self.sync(), self.sync(diary={})
            rules = new["profiles"][new["windows"][0]["profile"]]
            blocked = [a for a, what in new["apps"].items() if a in rules["apps"] or what in rules["categories"] or (rules["only_productive"] and what != "productive")]
            self.assertEqual(blocked, old["windows"][0]["apps"], profile)
            self.act({"kind": "session_stop"})


class Pack(unittest.TestCase):
    def test_the_whole_panel_in_one_file(self) -> None:
        with zipfile.ZipFile(io.BytesIO(panelzip.pack(PANEL_DIR))) as pack:
            names = set(pack.namelist())
        self.assertLessEqual({"index.html", "panel.js", "panel.css", "tareas/app.js", "tareas/views/hoy.js"}, names)
        self.assertEqual(panelzip.stamp(PANEL_DIR), panelzip.stamp(Path(PANEL_DIR)))


del _Phone
