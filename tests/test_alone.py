"""El panel del móvil sin ordenador (focus/panel/sin-ordenador.js), con lo que de verdad manda el vigilante.

Se le da la copia, se hacen cosas sin conexión, y el diario que sale vuelve al vigilante: lo que se veía
en el móvil tiene que ser lo que queda.
"""

import json
import os
import re
import shutil
import subprocess
import unittest
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from focus import agenda
from focus.phone import COPIED
from tests.test_agenda import FIXTURE
from tests.test_phone import ANKI, CHROME, INSTA, WHATSAPP
from tests.test_phone import Phone as _Phone
from tests.test_sessions import MADRID, START

HERE = Path(__file__).parent
TASK = {"id": "a", "title": "Lijar", "status": "next", "createdAt": "2026-11-20T10:00:00.000Z", "dueDate": "2026-11-25", "minutes": 20}


@unittest.skipUnless(shutil.which("node"), "hace falta node")
class Alone(_Phone):
    def setUp(self) -> None:
        super().setUp()
        self.daemon.tasks.save({"base": 0, "puts": [{"store": "tasks", "value": TASK}]})

    def copy(self, usage: Any = ()) -> dict[str, Any]:
        return self.sync(usage, have=None, diary={})

    def phone(self, *steps: list[Any], answer: dict[str, Any] | None = None) -> list[Any]:
        """Lo que contesta el panel a cada paso, sin ordenador. Guarda el diario para `back`."""
        given = json.dumps({"answer": answer or self.copy(), "steps": steps})
        run = subprocess.run(
            ["node", str(HERE / "movil.mjs")], input=given, capture_output=True, text=True, timeout=30, env={**os.environ, "TZ": "Europe/Madrid"}
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.made = json.loads(run.stdout)
        return list(self.made["out"])

    def back(self) -> dict[str, Any]:
        """Vuelve el ordenador, y el móvil le manda lo que ha hecho."""
        self.clock.advance(self.made["now"] - self.clock.wall)
        return self.sync([(a, b, app) for a, b, app, _ in self.made["use"]], have=None, diary=self.made["diary"])

    def start_here(self, **session: Any) -> list[Any]:
        return ["POST", "/api/action/start", {"action": {"kind": "session_start", "session": {"away": True, **session}}}]

    def act_here(self, **action: Any) -> list[Any]:
        return ["POST", "/api/action/start", {"action": action}]

    def test_just_after_the_copy_it_says_the_same(self) -> None:
        self.clock.advance(3600)
        self.start(name="Tema 4", minutes=50, rigidity="challenge", away=True)
        self.clock.advance(600)
        self.daemon.tick()
        answer = self.copy([(START, START + 1200, INSTA), (START + 1200, START + 1800, ANKI), (START + 1800, START + 2400, WHATSAPP)])
        shown = dict(zip(COPIED, self.phone(*[["GET", path] for path in COPIED], answer=answer), strict=True))
        for path in COPIED:
            here = answer["copy"][path]["answer"]
            there = shown[path]
            if path == "/api/status":
                self.assertIn("since", there.pop("alone"))
                for key in ("activity", "phone", "budget"):  # el ocio del vigilante aún es el de antes de este envío
                    here.pop(key), there.pop(key)
            if path in ("/api/status", "/api/session"):
                for key in ("pc", "ended_at", "end_reason", "pauses", "pause_auto"):  # lo que solo usa él
                    there["session"].pop(key)
            with self.subTest(path):
                self.assertEqual(there, here)

    def test_tasks_go_and_come_back(self) -> None:
        new = {"id": "n", "title": "Comprar pilas", "status": "next", "dueDate": "2026-11-25", "createdAt": "2026-11-25T09:00:00.000Z"}
        saved = {"base": self.daemon.tasks.rev, "puts": [{"store": "tasks", "value": {**TASK, "title": "Lijar todo"}}, {"store": "tasks", "value": new}]}
        out = self.phone(["POST", "/api/tasks/save", saved], ["GET", "/api/tasks"], ["widgets"], ["POST", "/api/tasks/save", {**saved, "base": 0}])
        self.assertEqual((out[0]["ok"], out[3]["conflict"]), (True, True), "con una copia más nueva que lo que se ve, se relee antes")
        self.assertEqual({t["id"]: t["title"] for t in out[1]["data"]["tasks"]}, {"a": "Lijar todo", "n": "Comprar pilas"})
        self.assertEqual([t["title"] for t in out[2]["tasks"]], ["Lijar todo", "Comprar pilas"], "y los widgets, al momento")
        self.daemon.tasks.save({"base": self.daemon.tasks.rev, "puts": [{"store": "tasks", "value": {**TASK, "minutes": 45}}]})
        answer = self.back()
        self.assertEqual(answer["said"], [])
        self.assertEqual([(t["title"], t["minutes"]) for t in answer["today"]["tasks"]], [("Lijar todo", 45), ("Comprar pilas", 30)])

    def test_the_widgets_are_worked_out_the_same(self) -> None:
        now = self.clock.wall
        text = re.sub(r"\{([+-]\d+)\}", lambda m: str(date(2026, 11, 25) + timedelta(days=int(m[1]))), FIXTURE)
        data = {k: v for k, v in json.loads(text).items() if isinstance(v, list)}
        (mine,) = self.phone(["hoy", data, {"normal": 1500, "unica": 1100}, now])
        docs = {**{store: [] for store in ("tasks", "projects", "waitings", "sessions", "meta")}, **data}
        self.assertEqual(mine, json.loads(json.dumps(agenda.pending(docs, {"normal": 1500, "unica": 1100}, now, MADRID))))

    def test_what_repeats_falls_on_the_same_day(self) -> None:
        rules = [{"kind": "daily"}, {"kind": "interval", "n": 3}, {"kind": "weekdays", "days": [1, 4]}, {"kind": "weekdays", "days": [0]}, {"kind": "weekdays"},
                 {"kind": "monthly", "day": 1}, {"kind": "monthly", "day": 15}, {"kind": "monthly", "day": 31}, {"kind": "monthly"}, None]
        docs: dict[str, list[dict[str, Any]]] = {store: [] for store in ("projects", "waitings", "sessions", "meta")}
        docs["tasks"] = [{"id": str(i), "title": "T", "status": "next", "createdAt": str(i), "recurrence": rule} for i, rule in enumerate(rules)]
        days = [self.clock.wall + n * 86400 for n in range(40)]
        mine = self.phone(*(["hoy", docs, {}, now] for now in days))
        self.assertEqual(mine, [agenda.pending(docs, {}, now, MADRID) for now in days])

    def test_a_whole_session(self) -> None:
        out = self.phone(
            self.start_here(name="Papel", minutes=30, rigidity="delay", task_id="a"),
            self.start_here(name="Otra"),
            ["usa", ANKI, 600],
            self.act_here(kind="session_pause", minutes=2),
            ["usa", INSTA, 60],
            ["GET", "/api/session"],
            ["espera", 90],
            ["GET", "/api/session"],
            ["GET", "/api/stats/day"],
            ["espera", 1500],
            ["GET", "/api/session"],
            ["GET", "/api/tasks/hours"],
        )
        self.assertTrue(out[0]["done"], out[0])
        self.assertIn("ya hay una sesión", out[1]["error"])
        self.assertIn("te queda 1", out[3]["message"])
        self.assertEqual((out[5]["session"]["phase"]["kind"], out[5]["session"]["elapsed_s"]), ("paused", 600))
        self.assertEqual((out[7]["session"]["phase"]["kind"], out[7]["session"]["elapsed_s"]), ("work", 630), "a los dos minutos vuelve sola")
        self.assertEqual((out[8]["totals"]["distracting"], out[8]["budget"]["used_s"]), (60, 60))
        self.assertEqual((out[10]["session"], out[10]["last"]["end_reason"]), (None, "completada"))
        self.assertEqual(out[11]["tasks"], {"a": 1800})
        self.back()
        self.back()
        (row,) = self.rows("SELECT * FROM sessions")
        self.assertEqual((row["name"], row["end_reason"], round(row["ended_at"] - row["started_at"]), row["paused_s"]), ("Papel", "completada", 1920, 120))
        self.assertEqual(json.loads(row["summary"]), {"productive": 600}, "lo de la pausa no cuenta")
        self.assertEqual(self.daemon.tasks.hours()["tasks"], {"a": 1800})

    def test_the_same_rigidity(self) -> None:
        refused = self.phone(self.start_here(minutes=30, rigidity="locked"), self.act_here(kind="session_stop"))[1]
        self.assertTrue(refused["refused"])
        self.assertIn("es locked: acaba a las 10:30, no antes", refused["error"])
        out = self.phone(
            self.start_here(mode="stopwatch", min_minutes=10), self.act_here(kind="session_stop"), ["espera", 600], self.act_here(kind="session_stop")
        )
        self.assertEqual((out[1]["refused"], out[3]["done"]), (True, True))
        self.assertIn("Eso ya no te lo quita nadie", out[3]["message"])

    def test_giving_up_costs_the_challenge(self) -> None:
        answer = self.copy()
        text = answer["copy"]["surrender"]["answer"][0][1]["text"]

        def step(given: Any = None) -> list[Any]:
            return ["POST", "/api/action/step", {"id": f"movil-{round(self.clock.wall * 1000)}", "answer": given}]

        beats = [x for _ in range(6) for x in (["espera", 10], step())]
        out = self.phone(
            self.start_here(name="Dura", minutes=30, rigidity="challenge"), self.act_here(kind="session_stop"), *beats,
            step(text), ["espera", 60], step("mal"), step(text), answer=answer,
        )
        self.assertEqual((out[1]["session"]["step"]["kind"], out[1]["session"]["step"]["seconds"], out[1]["session"]["step"]["total"]), ("wait", 60, 2))
        self.assertNotIn("answers", out[1]["session"]["step"])
        self.assertEqual(out[3]["wait_s"], 50)
        self.assertEqual(out[13]["session"]["step"]["kind"], "copy_text")
        self.assertIn("demasiado rápido", out[14]["error"])
        self.assertIn("Te quedan 1 intentos", out[16]["error"])
        self.assertIn("Te has rendido en «Dura»", out[17]["message"])
        self.back()
        self.assertEqual(self.rows("SELECT end_reason FROM sessions")[0]["end_reason"], "parada")
        self.assertEqual(self.daemon.phone.sync({"now": self.clock.wall, "diary": {}})[1]["copy"]["surrender"]["answer"][0][0]["seconds"], 90, "la siguiente, más cara")

    def test_leaving_the_wait_loses_it(self) -> None:
        out = self.phone(
            self.start_here(minutes=30, rigidity="delay", delay_minutes=1), self.act_here(kind="session_stop"), ["espera", 30],
            ["POST", "/api/action/step", {"id": f"movil-{round(self.clock.wall * 1000)}"}], ["GET", "/api/session"],
        )
        self.assertTrue(out[3]["failed"])
        self.assertIsNotNone(out[4]["session"])

    def test_one_from_the_computer_goes_on_and_ends_there(self) -> None:
        self.start(name="Tema 4", minutes=50, rigidity="none", away=True)
        self.clock.advance(300)
        answer = self.copy()
        out = self.phone(["espera", 300], ["GET", "/api/session"], self.act_here(kind="session_extend", minutes=10), self.act_here(kind="session_stop"), ["GET", "/api/stats/day"], answer=answer)
        self.assertEqual((out[1]["session"]["name"], out[1]["session"]["elapsed_s"]), ("Tema 4", 600))
        self.assertIn("alargada 10 min: acaba a las 11:00", out[2]["message"])
        self.assertEqual(len(out[4]["sessions"]), 1, "no sale dos veces")
        self.back()
        self.assertIsNone(self.daemon.status()["session"])
        self.assertEqual([(r["end_reason"], r["ended_at"] - START) for r in self.rows("SELECT * FROM sessions")], [("parada", 600)])

    def test_labels(self) -> None:
        def label(app: str, category: str) -> list[Any]:
            return ["POST", "/api/classify", {"kind": "app", "value": app, "category": category}]

        out = self.phone(
            ["usa", CHROME, 120], ["GET", "/api/unclassified"], label(CHROME, "distracting"), ["GET", "/api/unclassified"], ["usa", CHROME, 60],
            label(CHROME, "neutral"), label(INSTA, "productive"), label(INSTA, "blocked"), ["GET", "/api/config"], ["GET", "/api/stats/day"],
        )
        self.assertEqual([i["value"] for i in out[1]["items"]], [CHROME])
        self.assertEqual((out[2]["pending"], out[3]["count"]), (False, 0))
        self.assertTrue(out[5]["pending"] and out[6]["pending"], "relajar espera al ordenador")
        self.assertFalse(out[7]["pending"])
        self.assertIn(INSTA, out[8]["blocked"]["apps"])
        self.assertEqual(out[9]["totals"], {"neutral": 120, "distracting": 60})
        answer = self.back()
        self.assertEqual((answer["apps"][CHROME], answer["apps"][INSTA]), ("distracting", "blocked"))
        self.assertEqual([(u[0], u[1], u[2], u[3]) for u in self.used()], [(CHROME, "neutral", 0, 120), (CHROME, "distracting", 120, 180)])
        self.assertTrue(answer["said"], "y lo que relajaba, lo cuenta")

    def test_next_morning(self) -> None:
        self.clock.advance(600)
        answer = self.copy([(START, START + 600, INSTA)])
        for key in ("used_s", "productive_s"):
            answer["budget"][key] = 0  # eso lo pone a cero la app al cambiar de día
        day, week, extra, prefs = self.phone(
            ["espera", 86400], ["usa", ANKI, 900], ["GET", "/api/stats/day"], ["GET", "/api/stats/week"], ["GET", "/api/stats/extra"], ["GET", "/api/prefs"], answer=answer
        )[2:]
        self.assertEqual((day["day"], day["totals"], day["start"] - START), ("2026-11-26", {"productive": 900}, 14 * 3600))
        self.assertEqual([(d["day"], d["totals"].get("distracting", 0), d["totals"].get("productive", 0)) for d in week["days"][-2:]], [("2026-11-25", 600, 0), ("2026-11-26", 0, 900)])
        self.assertEqual((extra["day"], extra["productive_s"], prefs["today"]), ("2026-11-26", 900, "2026-11-26"))

    def test_what_needs_the_computer_says_so(self) -> None:
        out = self.phone(
            ["GET", "/api/claude"], ["POST", "/api/claude/start", {"kind": "plan"}], ["POST", "/api/settings/save", {}], ["GET", "/api/tasks/copies"],
            self.act_here(kind="schedule_skip", id=1), ["POST", "/api/prefs", {"prefs": {"accent": "azul"}}], ["GET", "/api/prefs"],
        )
        self.assertFalse(out[0]["ready"])
        for refused in out[1:5]:
            self.assertEqual((refused["ok"], refused["error"]), (False, "Eso solo se puede con el ordenador encendido y conectado."))
        self.assertEqual(out[6]["prefs"]["accent"], "azul")


del _Phone
