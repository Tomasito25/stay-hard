"""Horarios activos, bloqueo por perfil y fricción (esperas, desafíos, locked) en el demonio."""

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from focus.daemon import Daemon
from focus.models import Activity, Category, WindowInfo
from focus.paths import Paths
from focus.store import Store
from tests.fakes import STEAM, TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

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
  extra: {block_categories: [distracting], block_domains: [wikipedia.org], block_apps: [org.kde.kate], budget_zero: true}
challenges:
  rapida: {type: wait, minutes: 1}
  copiar: {type: copy_text, words: 12}
  mixto: {type: combo, steps: [rapida, copiar]}
friction: {config: challenge, config_challenge: mixto}
"""


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class FrictionTest(unittest.TestCase):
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
        self.daemon = self.new_daemon()

    def new_daemon(self) -> Daemon:
        daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=FakeIdleBackend(),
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
    def ticks(self, n: int = 1) -> None:
        for _ in range(n):
            self.daemon.tick()
            self.clock.advance(1)

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        return self.daemon.action_start({"action": action})

    def add(self, name: str, days: str, start: str, end: str, **kw: Any) -> int:
        answer = self.act({"kind": "schedule_add", "schedule": {"name": name, "days": days, "start": start, "end": end, **kw}})
        self.assertTrue(answer.get("done"), answer)
        self.ticks()
        return max(s.id for s in self.daemon._schedules)

    def complete(self, answer: dict[str, Any]) -> dict[str, Any]:
        """Supera todos los pasos de la sesión como lo haría alguien honrado."""
        while "session" in answer:
            session = answer["session"]
            step = session["step"]
            internal = self.daemon.actions.session.steps[step["number"] - 1]  # type: ignore[union-attr]
            if step["kind"] == "wait":
                for _ in range(int(step["seconds"]) // 10 + 1):  # «sigo aquí» cada 10 s
                    self.clock.advance(10)
                    answer = self.daemon.action_step({"id": session["id"]})
                    if "wait_s" not in answer:
                        break
            else:
                self.clock.advance(internal.min_seconds + 1)
                reply = step["text"] if step["kind"] == "copy_text" else [str(a) for a in internal.answers]
                answer = self.daemon.action_step({"id": session["id"], "answer": reply})
        return answer

    def log_results(self) -> list[str]:
        store = Store(self.paths.db_file)
        try:
            return [r["result"] for r in store.conn.execute("SELECT result FROM challenge_log ORDER BY id")]
        finally:
            store.close()

    def block(self, activity: Activity) -> dict[str, Any] | None:
        return self.daemon._block_for(activity)


class Schedules(FrictionTest):
    def test_creating_is_free_and_activates_on_time(self) -> None:
        self.add("Estudio", "mie", "10:05", "11:00", profile="estudio", rigidity="none")
        self.assertEqual(self.daemon.status()["schedules"]["active"], [])
        self.ticks(301)  # 10:05
        active = self.daemon.status()["schedules"]["active"]
        self.assertEqual([a["name"] for a in active], ["Estudio"])
        self.assertTrue(any("empieza «Estudio»" in c[0] for c in self.notes.calls))
        self.clock.wall = datetime(2026, 11, 25, 11, 0, 5, tzinfo=MADRID).timestamp()
        self.clock.mono += 3300
        self.ticks()
        self.assertEqual(self.daemon.status()["schedules"]["active"], [])
        self.assertTrue(any("termina «Estudio»" in c[0] for c in self.notes.calls))

    def test_profile_blocks_during_the_schedule(self) -> None:
        self.add("Examen", "mie", "09:00", "12:00", profile="extra")
        reddit = Activity(Category.DISTRACTING, "app.zen_browser.zen", domain="reddit.com", rule="Reddit", source="browser")
        wiki = Activity(Category.NEUTRAL, "app.zen_browser.zen", domain="es.wikipedia.org", rule="por defecto", source="browser")
        kate = Activity(Category.NEUTRAL, "org.kde.kate", rule="por defecto")
        docs = Activity(Category.PRODUCTIVE, "app.zen_browser.zen", domain="docs.google.com", rule="Docs", source="browser")
        internal = Activity(Category.NEUTRAL, "app.zen_browser.zen", rule="Páginas internas", source="browser")
        for activity in (reddit, wiki, kate):
            block = self.block(activity)
            self.assertIsNotNone(block, activity)
            self.assertEqual(block["kind"], "horario")  # type: ignore[index]
        self.assertIsNone(self.block(docs))
        self.assertIsNone(self.block(internal), "la página de bloqueo y about: nunca se bloquean")

    def test_only_productive(self) -> None:
        self.add("Duro", "mie", "09:00", "12:00", profile="solo_productivo")
        neutral = Activity(Category.NEUTRAL, "org.gnome.Nautilus", rule="Sistema")
        desktop = Activity(Category.NEUTRAL, "(escritorio)", rule="sin ventana", source="system")
        self.assertIsNotNone(self.block(neutral))
        self.assertIsNone(self.block(desktop))
        self.assertIsNone(self.block(Activity(Category.PRODUCTIVE, "org.gnome.Ptyxis", rule="Terminal")))

    def test_apps_are_minimized_by_the_schedule(self) -> None:
        self.add("Estudio", "mie", "09:00", "12:00", profile="estudio")
        self.window.window = STEAM
        self.ticks(2)
        self.assertEqual(self.window.minimized, ["steam"])

    def test_browser_pre_check_uses_the_schedule(self) -> None:
        self.add("Estudio", "mie", "09:00", "12:00", profile="estudio")
        self.window.window = ZEN
        self.ticks()
        answer = self.daemon.check_url({"url": "https://www.reddit.com/"})
        self.assertEqual(answer["block"]["kind"], "horario")
        self.assertIn("Estudio", answer["block"]["reason"])


class Locked(FrictionTest):
    def setUp(self) -> None:
        super().setUp()
        self.schedule_id = self.add("Encierro", "mie", "09:00", "12:00", profile="estudio", rigidity="locked")

    def test_cannot_remove_skip_or_soften_while_active(self) -> None:
        for action in (
            {"kind": "schedule_rm", "id": self.schedule_id},
            {"kind": "schedule_skip", "id": self.schedule_id},
            {"kind": "schedule_edit", "id": self.schedule_id, "changes": {"end": "11:00"}},
        ):
            answer = self.act(action)
            self.assertTrue(answer.get("refused"), (action, answer))
            self.assertIn("locked", answer["error"])
        self.assertEqual(len(self.daemon._schedules), 1)
        self.assertIn("refused", self.log_results())

    def test_lengthening_is_still_free(self) -> None:
        answer = self.act({"kind": "schedule_edit", "id": self.schedule_id, "changes": {"end": "13:00"}})
        self.assertTrue(answer.get("done"), answer)

    def test_quit_is_refused(self) -> None:
        answer = self.daemon.quit_start()
        self.assertFalse(answer["ok"])
        self.assertIn("locked", answer["error"])

    def test_config_cannot_relax(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 45)
        self.assertTrue(self.daemon.status()["pending_config"])
        answer = self.act({"kind": "config_apply"})
        self.assertTrue(answer.get("refused"))

    def test_after_it_ends_removing_costs_a_challenge(self) -> None:
        self.clock.wall = datetime(2026, 11, 25, 12, 30, tzinfo=MADRID).timestamp()
        self.clock.mono += 9000
        self.ticks()
        answer = self.act({"kind": "schedule_rm", "id": self.schedule_id})
        self.assertIn("session", answer, "fuera de su hora, un locked se quita con desafío")
        self.assertTrue(self.complete(answer).get("done"))
        self.assertEqual(self.daemon._schedules, [])


class Flows(FrictionTest):
    def test_delay_needs_the_window_open(self) -> None:
        schedule_id = self.add("Lento", "lun", "09:00", "10:00", profile="estudio", rigidity="delay", delay_minutes=2)
        answer = self.act({"kind": "schedule_rm", "id": schedule_id})
        session_id = answer["session"]["id"]
        self.assertEqual(answer["session"]["step"]["kind"], "wait")
        self.clock.advance(10)
        self.assertIn("wait_s", self.daemon.action_step({"id": session_id}))
        self.clock.advance(30)  # 30 s sin «sigo aquí»: cerró la ventana
        lost = self.daemon.action_step({"id": session_id})
        self.assertTrue(lost.get("failed"))
        self.assertEqual(len(self.daemon._schedules), 1)
        done = self.complete(self.act({"kind": "schedule_rm", "id": schedule_id}))
        self.assertTrue(done.get("done"), done)
        self.assertEqual(self.daemon._schedules, [])
        self.assertEqual(self.log_results(), ["started", "failed", "started", "passed"])

    def test_copying_too_fast_or_wrong_is_retried(self) -> None:
        schedule_id = self.add("Retador", "lun", "09:00", "10:00", profile="estudio", rigidity="challenge", challenge="copiar")
        answer = self.act({"kind": "schedule_rm", "id": schedule_id})
        session = answer["session"]
        text = session["step"]["text"]
        fast = self.daemon.action_step({"id": session["id"], "answer": text})  # pegado en el acto
        self.assertTrue(fast.get("retry"))
        self.assertIn("rápido", fast["error"])
        self.clock.advance(60)
        wrong = self.daemon.action_step({"id": session["id"], "answer": "no me apetece copiar esto"})
        self.assertTrue(wrong.get("retry"))
        right = self.daemon.action_step({"id": session["id"], "answer": text})
        self.assertTrue(right.get("done"), right)

    def test_three_failures_lose_the_challenge(self) -> None:
        schedule_id = self.add("Retador", "lun", "09:00", "10:00", profile="estudio", rigidity="challenge", challenge="copiar")
        session_id = self.act({"kind": "schedule_rm", "id": schedule_id})["session"]["id"]
        self.clock.advance(60)
        for _ in range(2):
            self.assertTrue(self.daemon.action_step({"id": session_id, "answer": "mal"}).get("retry"))
        self.assertTrue(self.daemon.action_step({"id": session_id, "answer": "mal"}).get("failed"))
        self.assertEqual(len(self.daemon._schedules), 1)

    def test_escalation_and_practice(self) -> None:
        practice = self.act({"kind": "practice", "challenge": "copiar"})
        self.assertEqual(practice["session"]["factor"], 1)
        self.assertTrue(self.complete(practice).get("done"))
        ids = [self.add(f"H{i}", "lun", "09:00", "10:00", profile="estudio", rigidity="challenge", challenge="copiar") for i in range(2)]
        first = self.act({"kind": "schedule_rm", "id": ids[0]})
        self.assertEqual(first["session"]["factor"], 1, "las prácticas no cuentan para la escalada")
        self.assertTrue(self.complete(first).get("done"))
        second = self.act({"kind": "schedule_rm", "id": ids[1]})
        self.assertEqual(second["session"]["factor"], 1.5)
        self.assertGreater(len(second["session"]["step"]["text"].split()), 12)

    def test_cancel(self) -> None:
        schedule_id = self.add("X", "lun", "09:00", "10:00", profile="estudio", rigidity="challenge")
        session_id = self.act({"kind": "schedule_rm", "id": schedule_id})["session"]["id"]
        self.assertTrue(self.daemon.action_cancel({"id": session_id})["cancelled"])
        self.assertIn("error", self.daemon.action_step({"id": session_id}))

    def test_skip_lasts_until_the_end_of_this_time(self) -> None:
        schedule_id = self.add("Hoy", "mie", "09:00", "12:00", profile="estudio", rigidity="none")
        answer = self.act({"kind": "schedule_skip", "id": schedule_id})
        self.assertTrue(answer.get("done"), answer)
        self.ticks()
        self.assertEqual(self.daemon.status()["schedules"]["active"], [])


class PendingConfig(FrictionTest):
    def test_tightening_applies_now(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 20"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 20)
        self.assertIsNone(self.daemon.status()["pending_config"])

    def test_relaxing_waits_for_the_challenge(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 45)
        self.assertIn("sube los minutos", self.daemon.status()["pending_config"][0])
        self.assertTrue(any("pendiente" in c[0] for c in self.notes.calls))
        done = self.complete(self.act({"kind": "config_apply"}))
        self.assertTrue(done.get("done"), done)
        self.assertEqual(self.daemon.config.budget.daily_minutes, 90)
        self.assertIsNone(self.daemon.status()["pending_config"])

    def test_reverting_clears_the_pending_change(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.paths.config_file.write_text(CONFIG, encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertIsNone(self.daemon.status()["pending_config"])

    def test_editing_while_stopped_is_not_a_shortcut(self) -> None:
        self.daemon.shutdown()
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 45", "daily_minutes: 600"), encoding="utf-8")
        self.daemon = self.new_daemon()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 45)
        self.assertTrue(self.daemon.status()["pending_config"])

    def test_friction_none_applies_relaxations(self) -> None:
        relaxed = CONFIG.replace("friction: {config: challenge, config_challenge: mixto}", "friction: {config: none}")
        # Bajar la fricción es relajar DURO: cuarentena de 3 días…
        self.paths.config_file.write_text(relaxed, encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        detail = self.daemon.status()["pending_detail"]
        self.assertEqual(detail["hard"], ["baja la fricción de config.yaml de challenge a none"])
        self.assertAlmostEqual(detail["wait_s"], 3 * 86400, delta=5)
        answer = self.act({"kind": "config_apply"})
        self.assertTrue(answer.get("refused"), answer)
        self.assertIn("cuarentena", answer["error"])
        # … que no vuelve a empezar por tocar otra parte del archivo…
        self.clock.advance(2 * 86400)
        self.paths.config_file.write_text(relaxed.replace("daily_minutes: 45", "daily_minutes: 50"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertTrue(self.act({"kind": "config_apply"}).get("refused"))
        self.clock.advance(86400)
        self.ticks()
        # … y pasada, el desafío duro: el fijo de la cuarentena, no el de config.yaml.
        answer = self.act({"kind": "config_apply"})
        self.assertEqual(answer["session"]["challenge"], "cuarentena", answer)
        self.assertEqual([s.kind for s in self.daemon.actions.session.steps], ["wait", "copy_text", "math"])  # type: ignore[union-attr]
        self.assertTrue(self.complete(answer).get("done"))
        self.assertEqual(self.daemon.config.friction.config, "none")
        self.assertIsNone(self.daemon.status()["pending_detail"])
        with self.daemon.api_store() as store:
            self.assertEqual(store.quarantine(), {}, "aplicado: la cuarentena se olvida")
        # … y a partir de ahí, lo que relaja se aplica al momento.
        self.paths.config_file.write_text(relaxed.replace("daily_minutes: 45", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.ticks()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 90)


if __name__ == "__main__":
    unittest.main()
