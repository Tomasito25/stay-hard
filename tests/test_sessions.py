"""Sesiones de focus (temporizador, pomodoro, cronómetro), su rigidez, las pausas y la lista sin PC."""

import json
import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from focus.config import PomodoroConfig, parse_config
from focus.daemon import Daemon
from focus.models import Activity, Category
from focus.paths import Paths
from focus.sessions import STOPWATCH_MAX_S, SessionError, build_session, pomodoro_blocks, session_summary_text
from focus.store import Store
from tests.fakes import STEAM, TERMINAL, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

MADRID = ZoneInfo("Europe/Madrid")
# Miércoles 25-11-2026 a las 10:00.
START = datetime(2026, 11, 25, 10, 0, tzinfo=MADRID).timestamp()

CONFIG = """\
general: {timezone: Europe/Madrid}
budget: {daily_minutes: 45, earn_every_productive_minutes: 0}
browsers: [app.zen_browser.zen]
rules:
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
  - {name: Juegos, app: steam, category: distracting}
  - {name: Reddit, domain: reddit.com, category: distracting}
  - {name: Docs, domain: docs.google.com, category: productive}
profiles:
  extra: {block_categories: [distracting], block_domains: [wikipedia.org]}
challenges:
  rapida: {type: wait, minutes: 1}
  copiar: {type: copy_text, words: 12}
  mixto: {type: combo, steps: [rapida, copiar]}
friction: {config: challenge, config_challenge: mixto}
sessions:
  default_mode: timer
  default_minutes: 30
  default_profile: estudio
  default_rigidity: challenge
  delay_minutes: 1
  stopwatch_min_minutes: 10
  max_pauses: 2
  max_pause_minutes: 5
  pomodoro: {work_minutes: 25, short_break_minutes: 5, long_break_minutes: 15, long_break_every: 4, cycles: 4}
"""

REDDIT = Activity(Category.DISTRACTING, "app.zen_browser.zen", domain="reddit.com", rule="Reddit", source="browser")
DOCS = Activity(Category.PRODUCTIVE, "app.zen_browser.zen", domain="docs.google.com", rule="Docs", source="browser")


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


# -- el modelo, sin demonio ----------------------------------------------------------------
class Model(unittest.TestCase):
    def setUp(self) -> None:
        self.config = parse_config(CONFIG)

    def test_timer_and_pause_moves_the_end(self) -> None:
        session = build_session({"name": "Tema 4", "minutes": 30}, self.config, START)
        self.assertEqual((session.mode, session.planned_s, session.rigidity), ("timer", 1800, "challenge"))
        phase = session.phase(START + 600)
        self.assertEqual((phase.kind, phase.left_s), ("work", 1200))
        self.assertEqual(session.ends_at(START + 600), START + 1800)
        session.start_pause(START + 600, 5)
        self.assertEqual(session.phase(START + 700).kind, "paused")
        self.assertEqual(session.ends_at(START + 900), START + 2100, "la pausa en curso retrasa el final")
        self.assertEqual(session.active_seconds(START + 900), 600, "el reloj de la sesión se congela en la pausa")
        self.assertEqual(session.end_pause(START + 900), 300)
        self.assertFalse(session.finished(START + 2099))
        self.assertTrue(session.finished(START + 2100))

    def test_pomodoro_blocks_and_phases(self) -> None:
        blocks = pomodoro_blocks(PomodoroConfig(25, 5, 15, 4, 4))
        self.assertEqual([b.kind for b in blocks], ["work", "break"] * 3 + ["work"])
        self.assertEqual(sum(b.seconds for b in blocks), 115 * 60, "tras el último pomodoro no hay descanso")
        five = pomodoro_blocks(PomodoroConfig(25, 5, 15, 4, 5))
        self.assertEqual([b.seconds / 60 for b in five if b.kind == "break"], [5, 5, 5, 15])
        session = build_session({"mode": "pomodoro"}, self.config, START)
        self.assertEqual(session.planned_s, 115 * 60)
        at = lambda minutes: session.phase(START + minutes * 60)  # noqa: E731
        self.assertEqual((at(10).kind, at(10).number, at(10).total), ("work", 1, 4))
        self.assertEqual((at(26).kind, at(26).number, at(26).left_s), ("break", 1, 4 * 60))
        self.assertEqual((at(31).kind, at(31).number), ("work", 2))
        self.assertEqual((at(114).kind, at(114).number), ("work", 4))
        self.assertTrue(session.finished(START + 115 * 60))

    def test_stopwatch_has_a_minimum_and_a_cap(self) -> None:
        session = build_session({"mode": "stopwatch"}, self.config, START)
        self.assertIsNone(session.planned_s)
        self.assertIsNone(session.ends_at(START + 60))
        self.assertEqual(session.min_s, 600)
        self.assertEqual(session.rigidity, "challenge")
        self.assertFalse(session.finished(START + 11 * 3600))
        self.assertTrue(session.finished(START + STOPWATCH_MAX_S), "un cronómetro olvidado se para a las 12 h")
        self.assertEqual(session.natural_end(START + 13 * 3600), START + STOPWATCH_MAX_S)
        self.assertEqual(build_session({"mode": "stopwatch", "min_minutes": 0}, self.config, START).min_s, 0)

    def test_locked_is_valid_in_every_mode(self) -> None:
        # En el cronómetro el compromiso es su mínimo; locked dice lo estricta que es mientras dura.
        for mode in ("timer", "pomodoro", "stopwatch"):
            self.assertEqual(build_session({"mode": mode, "rigidity": "locked"}, self.config, START).rigidity, "locked")
        strict = parse_config(CONFIG.replace("default_rigidity: challenge", "default_rigidity: locked"))
        self.assertEqual(build_session({"mode": "stopwatch"}, strict, START).rigidity, "locked")

    def test_bad_requests_explain_themselves(self) -> None:
        for params, fragment in (
            ({"minutes": 0}, "entre 1 y 720"),
            ({"minutes": 721}, "entre 1 y 720"),
            ({"profile": "nada"}, "no existe el perfil"),
            ({"challenge": "nada"}, "no existe el desafío"),
            ({"mode": "carrera"}, "el modo debe ser"),
            ({"rigidity": "blanda"}, "la rigidez debe ser"),
            ({"mode": "pomodoro", "cycles": 21}, "de 1 a 20 ciclos"),
            ({"mode": "pomodoro", "cycles": 2.5}, "entero"),
            ({"minutes": "mucho"}, "no es un número"),
            ({"rigidity": "delay", "delay_minutes": 0}, "la espera"),
        ):
            with self.assertRaises(SessionError, msg=params) as caught:
                build_session(params, self.config, START)
            self.assertIn(fragment, str(caught.exception))

    def test_summary_text(self) -> None:
        text = session_summary_text({"productive": 2400, "distracting": 120, "idle": 300})
        self.assertEqual(text, "42 min de uso · productivo 95 % (40 min) · distracción 2 min · fuera del ordenador 5 min")
        self.assertEqual(session_summary_text({"productive": 600}), "10 min de uso · productivo 100 % (10 min) · distracción 0 s")
        self.assertEqual(session_summary_text({}), "0 s de uso · productivo 0 % (0 s) · distracción 0 s")


# -- en el demonio -----------------------------------------------------------------------------
class SessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(CONFIG, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.notes = RecordingNotifier()
        self.idle = FakeIdleBackend()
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

    # -- ayudas ---------------------------------------------------------------------
    def run_for(self, seconds: float, step: float = 10) -> None:
        """Deja pasar el tiempo con el vigilante funcionando (un tick cada `step` s)."""
        end = self.clock.wall + seconds
        while self.clock.wall < end:
            self.daemon.tick()
            self.clock.advance(min(step, end - self.clock.wall))
        self.daemon.tick()

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        return self.daemon.action_start({"action": action})

    def start(self, **params: Any) -> dict[str, Any]:
        answer = self.act({"kind": "session_start", "session": params})
        self.assertTrue(answer.get("done"), answer)
        self.daemon.tick()
        return answer

    def complete(self, answer: dict[str, Any]) -> dict[str, Any]:
        """Supera todos los pasos del desafío como lo haría alguien honrado."""
        while "session" in answer:
            session = answer["session"]
            step = session["step"]
            internal = self.daemon.actions.session.steps[step["number"] - 1]  # type: ignore[union-attr]
            if step["kind"] == "wait":
                for _ in range(int(step["seconds"]) // 10 + 1):
                    self.clock.advance(10)
                    answer = self.daemon.action_step({"id": session["id"]})
                    if "wait_s" not in answer:
                        break
            else:
                self.clock.advance(internal.min_seconds + 1)
                reply = step["text"] if step["kind"] == "copy_text" else [str(a) for a in internal.answers]
                answer = self.daemon.action_step({"id": session["id"], "answer": reply})
        return answer

    def rows(self, sql: str, *args: Any) -> list[Any]:
        store = Store(self.paths.db_file)
        try:
            return list(store.conn.execute(sql, args))
        finally:
            store.close()

    def block(self, activity: Activity) -> dict[str, Any] | None:
        return self.daemon._block_for(activity)

    def titles(self) -> list[str]:
        return [call[0] for call in self.notes.calls]


class Lifecycle(SessionTest):
    def test_start_is_free_and_blocks_with_its_profile(self) -> None:
        self.assertIsNone(self.block(REDDIT), "sin sesión, hay presupuesto")
        self.start(name="Tema 4", profile="extra", rigidity="none")
        block = self.block(REDDIT)
        self.assertIsNotNone(block)
        self.assertEqual(block["kind"], "sesion")  # type: ignore[index]
        self.assertIn("tu sesión «Tema 4»", block["reason"])  # type: ignore[index]
        wiki = Activity(Category.NEUTRAL, "app.zen_browser.zen", domain="es.wikipedia.org", rule="por defecto", source="browser")
        self.assertIsNotNone(self.block(wiki), "los dominios del perfil también")
        self.assertIsNone(self.block(DOCS))
        self.assertTrue(any("empieza «Tema 4»" in t for t in self.titles()))
        status = self.daemon.status()
        self.assertEqual(status["session"]["name"], "Tema 4")
        self.assertNotIn("suggestion", status, "ya no hay lista sin PC")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM challenge_log")[0][0], 0, "empezar no es un desafío")

    def test_apps_are_minimized_during_the_session(self) -> None:
        self.start(rigidity="none")
        self.window.window = STEAM
        self.run_for(2, step=1)
        self.assertIn("steam", self.window.minimized)

    def test_timer_ends_by_itself_with_a_summary(self) -> None:
        self.start(name="Tema 4", minutes=30, rigidity="locked")
        self.run_for(30 * 60 + 20)
        self.assertIsNone(self.daemon.status()["session"])
        self.assertIsNone(self.block(REDDIT), "al acabar se levanta el bloqueo")
        row = self.rows("SELECT * FROM sessions")[0]
        self.assertEqual(row["end_reason"], "completada")
        self.assertEqual(row["ended_at"], START + 1800)
        summary = json.loads(row["summary"])
        self.assertAlmostEqual(summary["productive"], 1800, delta=1)
        done = [c for c in self.notes.calls if "HECHA" in c[0]]
        self.assertEqual(len(done), 1)
        self.assertIn("productivo 100 %", done[0][1])
        self.assertFalse(self.daemon.quit_start().get("refused"), "ya no hay nada locked")

    def test_only_one_session_at_a_time(self) -> None:
        self.start()
        answer = self.act({"kind": "session_start", "session": {}})
        self.assertFalse(answer["ok"])
        self.assertIn("ya hay una sesión", answer["error"])

    def test_extend_is_free_but_only_for_timers(self) -> None:
        self.start(minutes=30, rigidity="locked")
        answer = self.act({"kind": "session_extend", "minutes": 10})
        self.assertTrue(answer.get("done"), answer)
        self.assertEqual(self.daemon.status()["session"]["ends_at"], START + 2400)
        self.daemon._session = None  # otra sesión, ahora un pomodoro
        self.start(mode="pomodoro")
        answer = self.act({"kind": "session_extend", "minutes": 10})
        self.assertIn("solo se puede alargar un temporizador", answer["error"])

    def test_survives_a_restart(self) -> None:
        self.start(name="Tema 4", minutes=30, rigidity="locked")
        self.run_for(60)
        self.daemon.shutdown()
        self.daemon = self.new_daemon()
        self.daemon.tick()
        self.assertEqual(self.daemon.status()["session"]["name"], "Tema 4")
        self.assertIsNotNone(self.block(REDDIT))
        self.assertTrue(self.act({"kind": "session_stop"}).get("refused"))

    def test_ends_at_the_right_time_if_the_computer_was_off(self) -> None:
        self.start(minutes=30, rigidity="locked")
        self.run_for(60)
        self.daemon.shutdown()
        self.clock.advance(2 * 3600)
        self.daemon = self.new_daemon()
        self.daemon.tick()
        self.assertIsNone(self.daemon.status()["session"])
        row = self.rows("SELECT * FROM sessions")[0]
        self.assertEqual((row["end_reason"], row["ended_at"]), ("completada", START + 1800))


class Rigidity(SessionTest):
    def test_none_stops_for_free(self) -> None:
        self.start(rigidity="none")
        answer = self.act({"kind": "session_stop"})
        self.assertTrue(answer.get("done"), answer)
        self.daemon.tick()
        self.assertIsNone(self.daemon.status()["session"])
        self.assertEqual(self.rows("SELECT end_reason FROM sessions")[0][0], "parada")
        self.assertTrue(any("te has rendido" in t for t in self.titles()))

    def test_delay_makes_you_wait(self) -> None:
        self.start(rigidity="delay", delay_minutes=1)
        answer = self.act({"kind": "session_stop"})
        self.assertEqual(answer["session"]["step"]["kind"], "wait")
        self.assertEqual(answer["session"]["step"]["seconds"], 60)
        self.assertTrue(self.complete(answer).get("done"))
        self.assertIsNone(self.daemon._session)

    def test_challenge_must_be_passed(self) -> None:
        self.start(rigidity="challenge")
        answer = self.act({"kind": "session_stop"})
        self.assertEqual(answer["session"]["challenge"], "mixto", "por defecto, el desafío de friction")
        self.assertIsNotNone(self.daemon._session, "hasta superarlo, sigue")
        self.assertTrue(self.complete(answer).get("done"))
        self.assertIsNone(self.daemon._session)
        self.assertIn("passed", [r[0] for r in self.rows("SELECT result FROM challenge_log")])

    def test_locked_cannot_be_stopped_nor_quit_nor_relaxed(self) -> None:
        self.start(name="Encierro", minutes=30, rigidity="locked")
        answer = self.act({"kind": "session_stop"})
        self.assertTrue(answer.get("refused"))
        self.assertIn("locked", answer["error"])
        self.assertIn("10:30", answer["error"])
        quit_answer = self.daemon.quit_start()
        self.assertFalse(quit_answer["ok"])
        self.assertIn("tu sesión «Encierro» es locked", quit_answer["error"])
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        apply = self.act({"kind": "config_apply"})
        self.assertTrue(apply.get("refused"), apply)
        # En pausa no bloquea, pero sigue siendo locked.
        self.assertTrue(self.act({"kind": "session_pause", "minutes": 2}).get("done"))
        self.daemon.tick()
        self.assertIsNone(self.block(REDDIT))
        self.assertTrue(self.act({"kind": "session_stop"}).get("refused"))
        self.assertFalse(self.daemon.quit_start()["ok"])

    def test_stopwatch_minimum_then_free(self) -> None:
        # El mínimo es el compromiso: antes no se puede; después, terminar es gratis (sin esperas ni desafíos).
        for rigidity in ("challenge", "locked"):
            self.start(mode="stopwatch", rigidity=rigidity, min_minutes=10)
            answer = self.act({"kind": "session_stop"})
            self.assertTrue(answer.get("refused"))
            self.assertIn("mínimo", answer["error"])
            self.run_for(10 * 60)
            info = self.daemon.session_info()
            self.assertEqual(info["stop"]["kind"], "free", rigidity)
            answer = self.act({"kind": "session_stop"})
            self.assertTrue(answer.get("done"), answer)
            self.assertIn("Hecho", answer["message"])
            self.daemon.tick()
            self.assertEqual(self.rows("SELECT end_reason FROM sessions ORDER BY id DESC")[0][0], "completada")
            self.assertTrue(any("HECHA" in t for t in self.titles()))
            self.assertNotIn("started", [r[0] for r in self.rows("SELECT result FROM challenge_log")], "ni un desafío")

    def test_stopwatch_can_be_locked(self) -> None:
        # Tu rigidez por defecto (locked) vale también en el cronómetro: el mínimo dice cuándo puedes terminar.
        answer = self.act({"kind": "session_start", "session": {"mode": "stopwatch", "rigidity": "locked", "min_minutes": 5}})
        self.assertTrue(answer.get("done"), answer)
        self.assertEqual(self.daemon._session.rigidity, "locked")  # type: ignore[union-attr]

    def test_a_challenge_for_an_old_session_does_not_stop_a_new_one(self) -> None:
        self.start(name="Vieja", minutes=1, rigidity="challenge")
        answer = self.act({"kind": "session_stop"})
        challenge_id = answer["session"]["id"]
        while True:  # la espera del desafío, con su «sigo aquí» cada 10 s
            self.clock.advance(10)
            answer = self.daemon.action_step({"id": challenge_id})
            if "wait_s" not in answer:
                break
        self.daemon.tick()  # mientras tanto, la vieja ha acabado sola…
        self.assertIsNone(self.daemon._session)
        self.start(name="Nueva", minutes=30, rigidity="none")  # …y empieza otra
        result = self.complete(answer)
        self.assertFalse(result["ok"])
        self.assertIn("ya terminó", result["error"])
        self.assertEqual(self.daemon.status()["session"]["name"], "Nueva")


class Pauses(SessionTest):
    def test_pauses_are_limited_lift_the_block_and_end_by_themselves(self) -> None:
        self.start(minutes=30, rigidity="none")
        answer = self.act({"kind": "session_pause", "minutes": 10})
        self.assertIn("como mucho 5", answer["error"])
        self.assertTrue(self.act({"kind": "session_pause", "minutes": 3}).get("done"))
        self.daemon.tick()
        self.assertIsNone(self.block(REDDIT), "en pausa, la sesión no bloquea")
        self.assertIn("ya está en pausa", self.act({"kind": "session_pause"})["error"])
        self.run_for(60)
        self.assertTrue(self.act({"kind": "session_resume"}).get("done"))
        self.daemon.tick()
        self.assertIsNotNone(self.block(REDDIT), "de vuelta, bloquea otra vez")
        self.assertIn("no está en pausa", self.act({"kind": "session_resume"})["error"])
        # Segunda pausa: se acaba sola a los 2 min.
        self.assertTrue(self.act({"kind": "session_pause", "minutes": 2}).get("done"))
        self.run_for(2 * 60 + 10)
        self.assertIsNotNone(self.block(REDDIT))
        self.assertTrue(any("se acabó la pausa" in t for t in self.titles()))
        third = self.act({"kind": "session_pause"})
        self.assertIn("ya has gastado las 2 pausas", third["error"])
        session = self.daemon.status()["session"]
        self.assertEqual(session["pauses_used"], 2)
        self.assertEqual(session["ends_at"], START + 1800 + 60 + 120, "el final se retrasa lo que duraron las pausas")
        pauses = self.rows("SELECT started_at, ended_at, minutes FROM session_pauses ORDER BY id")
        self.assertEqual(len(pauses), 2)
        self.assertEqual(pauses[1]["ended_at"] - pauses[1]["started_at"], 120)

    def test_time_in_pauses_does_not_count_in_the_summary(self) -> None:
        self.start(minutes=10, rigidity="none")
        self.run_for(60)
        self.act({"kind": "session_pause", "minutes": 5})
        self.window.window = STEAM  # en la pausa juega
        self.run_for(5 * 60)
        self.window.window = TERMINAL
        self.run_for(10 * 60)
        summary = json.loads(self.rows("SELECT summary FROM sessions")[0][0])
        self.assertNotIn("distracting", summary, "lo de la pausa no cuenta")
        self.assertAlmostEqual(summary["productive"], 600, delta=15)

    def test_pomodoro_breaks_keep_blocking_and_send_you_away(self) -> None:
        self.start(mode="pomodoro", cycles=2, rigidity="none")
        self.run_for(25 * 60 + 10)
        status = self.daemon.status()
        self.assertEqual(status["session"]["phase"]["kind"], "break")
        self.assertIsNotNone(self.block(REDDIT), "el descanso es para levantarse, no para Reddit")
        breaks = [c for c in self.notes.calls if "descanso" in c[0]]
        self.assertEqual(len(breaks), 1)
        self.assertIn("aléjate de la pantalla", breaks[0][1])
        self.run_for(5 * 60)
        self.assertTrue(any("pomodoro 2 de 2" in t for t in self.titles()))
        self.run_for(25 * 60)
        self.assertIsNone(self.daemon.status()["session"])
        self.assertTrue(any("HECHA" in t for t in self.titles()))


class LiveView(SessionTest):
    def test_session_info_for_the_live_view(self) -> None:
        self.start(name="Tema 4", minutes=30, rigidity="delay", delay_minutes=1)
        info = self.daemon.session_info()
        self.assertEqual(info["session"]["name"], "Tema 4")
        self.assertEqual(info["stop"], {"kind": "wait", "reason": "", "seconds": 60, "challenge": None})
        self.assertEqual(info["limits"], {"max_pauses": 2, "max_pause_minutes": 5})
        self.assertNotIn("todos", info)
        self.assertIsNone(info["last"])
        self.act({"kind": "session_extend", "minutes": 1})
        self.daemon._session.rigidity = "none"  # type: ignore[union-attr]
        self.act({"kind": "session_stop"})
        self.daemon.tick()
        last = self.daemon.session_info()["last"]
        self.assertEqual((last["name"], last["end_reason"]), ("Tema 4", "parada"))
        self.assertIsNotNone(last["summary_text"])


if __name__ == "__main__":
    unittest.main()


class Presence(SessionTest):
    """Inactividad en una sesión: aviso, congelarla si te vas y seguir al volver."""

    def run_away(self, seconds: float, step: float = 10) -> None:
        """Pasa el tiempo sin tocar el ordenador (la inactividad crece con el reloj)."""
        end = self.clock.wall + seconds
        while self.clock.wall < end:
            self.daemon.tick()
            self.clock.advance(step)
            self.idle.idle += int(step * 1000)
        self.daemon.tick()

    def come_back(self) -> None:
        self.idle.idle = 0
        self.idle.locked = False
        self.daemon.tick()

    def test_warns_freezes_and_resumes_without_spending_pauses(self) -> None:
        self.start(name="Tema 4", minutes=30, rigidity="none")
        self.run_for(60)
        left_before = self.daemon.status()["session"]["phase"]["left_s"]
        self.run_away(5 * 60 + 10)
        self.assertTrue(any("sigues ahí" in t for t in self.titles()), "a los 5 min, «¿sigues ahí?»")
        self.assertFalse(self.daemon._session.pause_auto)  # type: ignore[union-attr]
        self.run_away(5 * 60)
        session = self.daemon._session
        self.assertTrue(session.pause_auto, "a los 10 min, congelada")  # type: ignore[union-attr]
        self.assertEqual(self.daemon.status()["session"]["phase"]["kind"], "frozen")
        self.assertIsNotNone(self.block(REDDIT), "congelada, el bloqueo sigue")
        frozen_left = self.daemon.status()["session"]["phase"]["left_s"]
        self.run_away(5 * 60)
        self.assertEqual(self.daemon.status()["session"]["phase"]["left_s"], frozen_left, "el reloj, parado")
        self.come_back()
        session = self.daemon._session
        self.assertFalse(session.pause_auto)  # type: ignore[union-attr]
        self.assertEqual(session.pauses_used, 0, "no gasta pausas")  # type: ignore[union-attr]
        self.assertTrue(any("de vuelta" in t for t in self.titles()))
        # Lo que no estuviste (desde que pasó a inactivo, a los 3 min) no cuenta como sesión.
        left_after = self.daemon.status()["session"]["phase"]["left_s"]
        self.assertAlmostEqual(left_before - left_after, 3 * 60 + 10, delta=25)
        kinds = [r[0] for r in self.rows("SELECT kind FROM events WHERE kind LIKE 'sesion_%' ORDER BY id")]
        self.assertIn("sesion_inactivo_aviso", kinds)
        self.assertIn("sesion_congelada", kinds)
        self.assertIn("sesion_descongelada", kinds)

    def test_locked_screen_counts_as_away(self) -> None:
        self.start(minutes=30, rigidity="none")
        self.idle.locked = True
        self.run_away(11 * 60)
        self.assertTrue(self.daemon._session.pause_auto)  # type: ignore[union-attr]
        self.come_back()
        self.assertFalse(self.daemon._session.pause_auto)  # type: ignore[union-attr]

    def test_not_in_pomodoro_breaks(self) -> None:
        self.start(mode="pomodoro", cycles=2, rigidity="none")
        self.run_for(25 * 60 + 10)
        self.assertEqual(self.daemon.status()["session"]["phase"]["kind"], "break")
        self.run_away(4 * 60 + 40)
        self.assertFalse(any("sigues ahí" in t for t in self.titles()), "en el descanso, irse es lo suyo")
        self.assertFalse(self.daemon._session.pause_auto)  # type: ignore[union-attr]

    def test_turning_it_off_relaxes_and_zero_means_never(self) -> None:
        text = CONFIG.replace("max_pause_minutes: 5", "max_pause_minutes: 5\n  idle_alert_minutes: 0\n  idle_pause_minutes: 0")
        self.paths.config_file.write_text(text, encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        self.assertEqual(self.daemon.config.sessions.idle_pause_minutes, 10, "desactivarlo relaja: queda pendiente")
        self.assertIn("ya no se congela", "; ".join(self.daemon._pending.relaxations))  # type: ignore[union-attr]
        self.daemon._apply_config(parse_config(text))  # como si se hubiera superado el desafío
        self.start(minutes=30, rigidity="none")
        self.run_away(15 * 60)
        self.assertFalse(self.daemon._session.pause_auto)  # type: ignore[union-attr]
        self.assertFalse(any("sigues ahí" in t for t in self.titles()))
