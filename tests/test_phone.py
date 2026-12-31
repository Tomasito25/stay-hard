"""La app del móvil: lo que cuenta de su uso y lo que el ordenador le dice que bloquee."""

import json
import unittest
from datetime import time
from typing import Any

from focus.models import WindowInfo
from focus.schedules import Schedule
from focus.suggest import suggest_app
from tests.fakes import TERMINAL
from tests.test_sessions import CONFIG, START, SessionTest as _SessionTest

INSTA, ANKI, CHROME, WHATSAPP = "com.instagram.android", "com.ichi2.anki", "com.android.chrome", "com.whatsapp"
APPS = [[INSTA, "Instagram"], [ANKI, "AnkiDroid"], [CHROME, "Chrome"], [WHATSAPP, "WhatsApp"]]
PHONE_CONFIG = CONFIG.replace(
    "profiles:",
    "  - {name: Insta, app: com.instagram.android, category: distracting}\n"
    "  - {name: Anki, app: com.ichi2.anki, category: productive}\nprofiles:\n  duro: {only_productive: true}",
)


class Phone(_SessionTest):
    def setUp(self) -> None:
        super().setUp()
        self.paths.config_file.write_text(PHONE_CONFIG, encoding="utf-8")
        self.daemon.shutdown()
        # Es otro config.yaml desde el principio, no un cambio de su dueño: sin historial que comparar.
        self.paths.db_file.unlink()
        self.daemon = self.new_daemon()
        self.window.window = None
        self.daemon.tick()

    def sync(self, usage: Any = (), **more: Any) -> dict[str, Any]:
        body = {"now": self.clock.wall, "name": "Mi móvil", "apps": APPS, "usage": [list(u) for u in usage], **more}
        code, answer = self.daemon.phone.sync(json.loads(json.dumps(body)))
        self.assertEqual(code, 200, answer)
        return answer

    def used(self) -> list[tuple[Any, ...]]:
        rows = self.rows("SELECT app, category, start_ts, end_ts, rule FROM intervals WHERE source = 'phone' ORDER BY start_ts")
        return [(r["app"], r["category"], r["start_ts"] - START, r["end_ts"] - START, r["rule"]) for r in rows]


class Usage(Phone):
    def test_phone_time_spends_the_same_budget(self) -> None:
        self.clock.advance(3600)
        answer = self.sync([(START, START + 1200, INSTA), (START + 1200, START + 1800, ANKI)])
        self.assertEqual((answer["budget"]["used_s"], answer["budget"]["total_s"]), (1200, 2700))
        self.assertEqual(answer["budget"]["productive_s"], 600)
        self.daemon.tick()
        self.assertEqual(self.daemon.status()["budget"]["used_s"], 1200, "y en el ordenador, lo mismo")
        self.sync([(START + 1800, START + 3400, INSTA)])
        self.daemon.tick()
        self.assertTrue(self.daemon.status()["budget"]["exhausted"], "gastado en el móvil, bloqueado en los dos")

    def test_sending_it_again_never_counts_twice(self) -> None:
        self.clock.advance(3600)
        self.sync([(START, START + 100, INSTA)])
        self.sync([(START, START + 100, INSTA)])
        self.sync([(START, START + 160, INSTA), (START + 160, START + 200, CHROME)])
        self.sync([(START, START + 90, INSTA)])
        self.assertEqual(
            self.used(), [(INSTA, "distracting", 0, 160, "Insta"), (CHROME, "neutral", 160, 200, "por defecto")]
        )

    def test_a_new_label_counts_from_now_on(self) -> None:
        self.clock.advance(600)
        self.sync([(START, START + 600, CHROME)])
        self.daemon.classify({"kind": "app", "value": CHROME, "category": "distracting"})
        self.clock.advance(300)
        self.sync([(START, START + 900, CHROME)])
        self.assertEqual([u[1:4] for u in self.used()], [("neutral", 0, 600), ("distracting", 600, 900)])

    def test_splits_at_midnight(self) -> None:
        self.clock.advance(15 * 3600)  # la 1:00 del jueves
        answer = self.sync([(START + 13.5 * 3600, START + 14.5 * 3600, INSTA)])
        self.assertEqual(answer["budget"]["used_s"], 1800, "de lo de antes de medianoche no sabe nada el día nuevo")
        self.assertEqual([u[2:4] for u in self.used()], [(48600, 50400), (50400, 52200)])

    def test_a_clock_that_is_wrong_is_corrected(self) -> None:
        self.clock.advance(600)
        wrong = self.clock.wall + 86400
        self.sync([(wrong - 300, wrong, INSTA)], now=wrong)
        self.assertEqual([u[2:4] for u in self.used()], [(300, 600)])

    def test_nonsense_is_refused_or_ignored(self) -> None:
        self.clock.advance(600)
        for bad in (
            {}, {"now": "ayer"}, {"now": self.clock.wall, "apps": 3}, {"now": self.clock.wall, "usage": [[1, 2]]},
            {"now": self.clock.wall, "usage": [[START, "x", INSTA]]}, {"now": float("nan")}, {"now": self.clock.wall, "notes": ["a"]},
        ):
            self.assertEqual(self.daemon.phone.sync(bad)[0], 400, bad)
        self.sync([(START + 50, START + 10, INSTA), (START - 9 * 86400, START - 9 * 86400 + 60, INSTA), (START, START + 9999, INSTA)])
        self.assertEqual([u[2:4] for u in self.used()], [(0, 600)], "ni al revés, ni de hace días, ni del futuro")

    def test_it_can_be_labelled_with_its_name(self) -> None:
        self.clock.advance(600)
        self.sync([(START, START + 600, CHROME)])
        item = self.daemon.unclassified({})["items"][0]
        self.assertEqual((item["value"], item["label"]), (CHROME, "Chrome (móvil)"))
        self.assertTrue(self.daemon.classify({"kind": "app", "value": CHROME, "category": "distracting"})["ok"])
        self.assertEqual(self.sync()["apps"][CHROME], "distracting")
        self.assertEqual(self.daemon.stats_day({})["top_apps"][0]["label"], "Chrome (móvil)")
        self.sync(apps=[["com.anthropic.claude", "Claude"]])
        self.assertNotIn("móvil", self.daemon._label("com.anthropic.Claude"), "la del ordenador no es la del móvil")


class Suggestions(unittest.TestCase):
    def test_well_known_phone_apps(self) -> None:
        for app, category in {
            INSTA: "distracting", "com.zhiliaoapp.musically": "distracting", "com.google.android.youtube": "distracting",
            "com.google.android.apps.youtube.music": "neutral", ANKI: "productive", WHATSAPP: "neutral", CHROME: "neutral",
            "com.google.android.apps.docs.editors.docs": "productive", "org.telegram.messenger": "neutral",
        }.items():
            self.assertEqual(suggest_app(app), category, app)


class Rules(Phone):
    def test_what_each_app_is(self) -> None:
        answer = self.sync()
        self.assertEqual(answer["apps"], {INSTA: "distracting", ANKI: "productive", CHROME: "neutral", WHATSAPP: "neutral"})
        self.assertEqual((answer["forbidden"], answer["windows"]), ({}, []))
        self.daemon.classify({"kind": "app", "value": WHATSAPP, "category": "blocked"})
        self.assertEqual(self.sync()["forbidden"], {WHATSAPP: "está en tu lista prohibida"})

    def test_the_budget_travels_with_its_rules(self) -> None:
        budget = self.sync()["budget"]
        self.assertEqual((budget["daily_s"], budget["earn_every_s"], budget["max_earned_s"]), (2700, 0, 1800))
        self.assertEqual(budget["ends"], START + 14 * 3600, "a medianoche empieza otro día")
        self.assertTrue(budget["block"])

    def test_a_session_blocks_the_phone_too(self) -> None:
        self.start(name="Tema 4", minutes=30, rigidity="locked")
        window = self.sync()["windows"][0]
        self.assertEqual((window["label"], window["end"] - START), ("tu sesión «Tema 4»", 1800))
        self.assertLessEqual(window["start"], self.clock.wall)
        self.assertEqual(window["apps"], [INSTA])
        self.act({"kind": "session_pause", "minutes": 5})
        window = self.sync()["windows"][0]
        self.assertEqual((window["start"] - START, window["end"] - START), (300, 2100), "en pausa deja, y vuelve sola")

    def test_only_productive(self) -> None:
        self.start(profile="duro", rigidity="none")
        self.assertEqual(self.sync()["windows"][0]["apps"], [INSTA, CHROME, WHATSAPP])

    def test_a_stopwatch_ends_some_day(self) -> None:
        self.start(mode="stopwatch", rigidity="none")
        self.assertEqual(self.sync()["windows"][0]["end"] - START, 12 * 3600, "si el ordenador muere, no bloquea para siempre")

    def test_schedules_of_the_week_arrive_in_advance(self) -> None:
        with self.daemon.api_store() as store:
            store.add_schedule(Schedule(0, "Tarde", (2, 4), time(9, 0), time(12, 0), "extra", "locked"), START)
            store.add_schedule(Schedule(0, "Noche", (2,), time(23, 0), time(1, 0), "extra", "none"), START)
            self.daemon._reload_schedules(store)
        got = [(w["label"], (w["start"] - START) / 3600, (w["end"] - START) / 3600) for w in self.sync()["windows"]]
        self.assertEqual(len(got), 12, "cuatro semanas: lo que aguanta sin ver el ordenador")
        self.assertEqual(got[:3], [("el horario «Tarde»", -1, 2), ("el horario «Noche»", 13, 15), ("el horario «Tarde»", 47, 50)])
        with self.daemon.api_store() as store:
            store.skip_schedule(1, START + 2 * 3600, START)
            self.daemon._reload_schedules(store)
        self.assertEqual([w["label"] for w in self.sync()["windows"]][:2], ["el horario «Noche»", "el horario «Tarde»"], "lo saltado, saltado")

    def test_same_decision_as_the_computer(self) -> None:
        self.start(profile="duro", rigidity="none")
        blocked = self.sync()["windows"][0]["apps"]
        for pkg, _ in APPS:
            activity = self.daemon.config.classifier().classify(WindowInfo(app_id=pkg))
            self.assertEqual(self.block(activity) is not None, pkg in blocked, pkg)


class Notes(Phone):
    def test_notes_go_to_the_inbox_once(self) -> None:
        note = {"id": "movil-1", "text": "  Comprar   pilas ", "at": START}
        self.assertEqual(self.sync(notes=[note])["notes"], ["movil-1"])
        self.sync(notes=[note])
        tasks = self.daemon.tasks.info()["data"]["tasks"]
        self.assertEqual([(t["id"], t["title"], t["status"]) for t in tasks], [("movil-1", "Comprar pilas", "inbox")])
        self.daemon.tasks.save({"base": self.daemon.tasks.rev, "dels": [{"store": "tasks", "id": "movil-1"}]})
        self.sync(notes=[note])
        self.assertEqual(self.daemon.tasks.info()["data"]["tasks"], [], "lo borrado no vuelve")


class Presence(Phone):
    def test_the_computer_notices_a_silent_phone(self) -> None:
        self.assertIsNone(self.daemon.status()["phone"], "sin app, nada que decir")
        self.sync(lost=["overlay"])
        phone = self.daemon.status()["phone"]
        self.assertEqual((phone["name"], phone["silent"], phone["lost"]), ("Mi móvil", False, ["overlay"]))
        self.daemon.shutdown()
        self.clock.advance(13 * 3600)
        self.daemon = self.new_daemon()
        self.assertFalse(self.daemon.status()["phone"]["silent"], "recién encendido no se sabe")
        self.clock.advance(3700)
        self.assertTrue(self.daemon.status()["phone"]["silent"])
        self.assertEqual(self.daemon._label(CHROME), "Chrome (móvil)", "los nombres se recuerdan")
        self.sync()
        self.assertFalse(self.daemon.status()["phone"]["silent"])


class Away(Phone):
    def idle_for(self, seconds: float) -> None:
        self.window.window = TERMINAL
        for _ in range(int(seconds // 10)):
            self.idle.idle += 10_000
            self.clock.advance(10)
            self.daemon.tick()

    def test_a_session_away_from_the_computer_does_not_freeze(self) -> None:
        self.start(name="Papel", minutes=60, rigidity="none", away=True)
        self.idle_for(1800)
        session = self.daemon.status()["session"]
        self.assertTrue(session["away"])
        self.assertIsNone(session["frozen_since"])
        self.assertAlmostEqual(session["elapsed_s"], 1800, delta=15)
        self.daemon.shutdown()
        self.daemon = self.new_daemon()
        self.daemon.tick()
        self.assertTrue(self.daemon.status()["session"]["away"], "también tras reiniciar")

    def test_a_normal_one_does(self) -> None:
        self.start(name="Teclado", minutes=60, rigidity="none")
        self.idle_for(1800)
        self.assertIsNotNone(self.daemon.status()["session"]["frozen_since"])


del _SessionTest
