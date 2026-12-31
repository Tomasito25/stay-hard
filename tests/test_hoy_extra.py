"""Lo nuevo: clasificar más rápido (sugerencias, varias de golpe, dominio entero),
las preferencias del panel (sin fricción), los sonidos y lo de más en Hoy
(objetivo, rachas, comparación y tu mejor hora)."""

from __future__ import annotations

import logging
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus import prefs as prefs_rules
from focus import suggest
from focus.config import example_config_text
from focus.daemon import Daemon
from focus.models import Category, WindowInfo
from focus.paths import Paths
from tests.fakes import TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

TZ = ZoneInfo("Europe/Madrid")
START = datetime(2026, 11, 29, 10, 0, tzinfo=TZ).timestamp()
PAPERS = WindowInfo(app_id="org.gnome.Papers", wm_class="org.gnome.Papers", title="apuntes.pdf")
GAME = WindowInfo(app_id="org.libretro.RetroArch", wm_class="retroarch", title="RetroArch")
OBSCURE = WindowInfo(app_id="com.example.Rarisima", wm_class="rarisima", title="x")


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


class Catalog(unittest.TestCase):
    def test_domains(self) -> None:
        self.assertIs(suggest.suggest("domain", "www.youtube.com"), Category.DISTRACTING)
        self.assertIs(suggest.suggest("domain", "music.youtube.com"), Category.NEUTRAL, "lo más concreto gana")
        self.assertIs(suggest.suggest("domain", "docs.python.org"), Category.PRODUCTIVE)
        self.assertIsNone(suggest.suggest("domain", "notyoutube.com"))
        self.assertIsNone(suggest.suggest("domain", "rarisimo.example"))

    def test_apps(self) -> None:
        self.assertIs(suggest.suggest("app", "com.visualstudio.code"), Category.PRODUCTIVE)
        self.assertIs(suggest.suggest("app", "steam_steam"), Category.DISTRACTING)
        self.assertIs(suggest.suggest("app", "org.gnome.nautilus"), Category.NEUTRAL)
        self.assertIsNone(suggest.suggest("app", "com.example.rarisima"))

    def test_never_suggests_blocking(self) -> None:
        self.assertNotIn(Category.BLOCKED, set(suggest.DOMAINS.values()) | {c for _, c in suggest.APPS})

    def test_base_domain(self) -> None:
        self.assertEqual(suggest.base_domain("mail.google.com"), "google.com")
        self.assertEqual(suggest.base_domain("www.bbc.co.uk"), "bbc.co.uk")
        self.assertEqual(suggest.base_domain("campus.uni.com.es"), "uni.com.es")
        self.assertEqual(suggest.base_domain("google.com"), "google.com")
        self.assertEqual(suggest.base_domain("127.0.0.1"), "127.0.0.1")
        self.assertEqual(suggest.base_domain("localhost"), "localhost")


class Prefs(unittest.TestCase):
    def test_defaults_and_clean(self) -> None:
        merged = prefs_rules.merged({})
        self.assertEqual(merged["accent"], "rojo")
        self.assertEqual([p["id"] for p in merged["hoy_panels"]], list(prefs_rules.PANEL_IDS))
        self.assertEqual({p["id"] for p in merged["hoy_panels"] if not p["on"]}, prefs_rules.IN_DAY)
        clean = prefs_rules.clean({"goal_hours": "3.1", "phrases": "  uno \n\n dos  ", "accent": "azul"})
        self.assertEqual(clean, {"goal_hours": 3.0, "phrases": ["uno", "dos"], "accent": "azul"})

    def test_panels_fill_in_new_ones(self) -> None:
        panels = prefs_rules.clean({"hoy_panels": [{"id": "webs", "on": False}, {"id": "objetivo"}]})["hoy_panels"]
        self.assertEqual([p for p in panels if p["id"] in ("webs", "objetivo")], [{"id": "webs", "on": False}, {"id": "objetivo", "on": True}])
        self.assertEqual(sorted(p["id"] for p in panels), sorted(prefs_rules.PANEL_IDS))

    def test_new_panel_goes_next_to_its_neighbour(self) -> None:
        # Quien ya ordenó su Hoy antes de que existiera «hábitos» lo encuentra detrás de la intención, no al final.
        mine = ["apps", "intencion", *(pid for pid in prefs_rules.PANEL_IDS if pid not in ("apps", "intencion", "habitos"))]
        panels = prefs_rules.merged({"hoy_panels": [{"id": pid, "on": pid != "webs"} for pid in mine]})["hoy_panels"]
        self.assertEqual([p["id"] for p in panels], ["apps", "intencion", "habitos", *mine[2:]])
        self.assertEqual([p["id"] for p in panels if not p["on"]], ["webs"])

    def test_what_leaves_today_has_a_place_in_the_day(self) -> None:
        # Un panel que de serie no sale en Hoy tiene que poder verse en Tiempo → Día (data-dia en index.html).
        page = (Path(__file__).resolve().parent.parent / "focus" / "panel" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'data-hoy="([\w-]+)"', page)), set(prefs_rules.PANEL_IDS))
        self.assertLessEqual(prefs_rules.IN_DAY, set(re.findall(r'data-hoy="([\w-]+)" data-dia', page)))

    def test_bad_values(self) -> None:
        for bad in (
            {"accent": "fucsia"},
            {"goal_hours": 40},
            {"hoy_panels": [{"id": "nada"}]},
            {"hoy_panels": [{"id": "webs"}, {"id": "webs"}]},
            {"phrases": ["x" * 300]},
            {"intention": {"day": "ayer", "text": "x"}},
            {"que": 1},
            {},
        ):
            with self.assertRaises(prefs_rules.PrefsError, msg=str(bad)):
                prefs_rules.clean(bad)

    def test_stored_garbage_is_ignored(self) -> None:
        self.assertEqual(prefs_rules.merged({"accent": "fucsia", "vieja": 1})["accent"], "rojo")


class DaemonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(example_config_text(), encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.sounds: list[str] = []
        self.daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=FakeIdleBackend(),
            clock=self.clock,
            notifier=RecordingNotifier(),
            player=self.sounds.append,
            serve=False,
        )
        self.daemon.start()
        self.daemon.tick()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def use(self, window: WindowInfo, seconds: int) -> None:
        self.window.window = window
        for _ in range(seconds):
            self.daemon.tick()
            self.clock.advance(1)

    def add_interval(self, day: str, start: float, end: float, category: str = "productive", app: str = "org.gnome.Ptyxis") -> None:
        with self.daemon.api_store() as store:
            store.conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, NULL, 'x', 'window')",
                (start, end, day, category, app),
            )


class FasterClassify(DaemonTest):
    def test_unclassified_brings_suggestions(self) -> None:
        self.use(GAME, 120)
        self.use(OBSCURE, 120)
        self.use(TERMINAL, 5)
        data = self.daemon.unclassified({"limit": "30"})
        by_value = {i["value"]: i for i in data["items"]}
        self.assertEqual(by_value["org.libretro.retroarch"]["suggested"], "distracting")
        self.assertIsNone(by_value["com.example.rarisima"]["suggested"])
        self.assertEqual(data["suggested"], 1)

    def test_many_at_once(self) -> None:
        self.use(GAME, 120)
        self.use(OBSCURE, 120)
        self.use(TERMINAL, 5)
        answer = self.daemon.classify_many(
            {"items": [{"kind": "app", "value": "org.libretro.RetroArch", "category": "distracting"}, {"kind": "app", "value": "com.example.Rarisima", "category": "neutral"}]}
        )
        self.daemon.tick()
        self.assertTrue(answer["ok"], answer)
        self.assertIn("2 clasificadas desde ya", answer["message"])
        self.assertEqual(self.daemon.unclassified({})["items"], [])
        self.assertIs(self.daemon.classifier.classify(GAME).category, Category.DISTRACTING)

    def test_many_reports_failures(self) -> None:
        answer = self.daemon.classify_many({"items": [{"kind": "app", "value": "¡¡", "category": "neutral"}]})
        self.assertFalse(answer["ok"])
        self.assertFalse(self.daemon.classify_many({"items": []})["ok"])

    def test_whole_domain(self) -> None:
        answer = self.daemon.classify({"kind": "domain", "value": "rarisimo.example", "category": "productive"})
        self.assertTrue(answer["ok"], answer)
        self.daemon.tick()
        from focus.models import TabInfo

        tab = TabInfo("https://apuntes.rarisimo.example/", "apuntes.rarisimo.example", "x")
        self.assertIs(self.daemon.classifier.classify(ZEN, tab).category, Category.PRODUCTIVE, "todas sus subwebs")


class PanelPrefs(DaemonTest):
    def test_save_is_free_and_sticks(self) -> None:
        info = self.daemon.prefs_info()
        self.assertEqual(info["prefs"]["goal_hours"], 4.0)
        self.assertEqual(len(info["panels"]), len(prefs_rules.HOY_PANELS))
        answer = self.daemon.prefs_save({"prefs": {"goal_hours": 6, "accent": "verde", "intention": {"day": "2026-11-29", "text": "Tema 5 entero"}}})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(self.daemon.prefs_info()["prefs"]["intention"]["text"], "Tema 5 entero")
        self.daemon.shutdown()
        self.daemon = Daemon(self.paths, window_backend=self.window, idle_backend=FakeIdleBackend(), clock=self.clock, notifier=RecordingNotifier(), serve=False)
        self.daemon.start()
        self.assertEqual(self.daemon.prefs_info()["prefs"]["accent"], "verde", "sobrevive a reiniciar")
        self.assertFalse(self.daemon.prefs_save({"prefs": {"accent": "fucsia"}})["ok"])
        self.assertIsNone(self.daemon.status()["pending_config"], "no toca config.yaml")

    def test_sounds_follow_the_pref(self) -> None:
        self.daemon._sound("hecho")
        self.daemon.prefs_save({"prefs": {"sounds": False}})
        self.daemon._sound("hecho")
        self.assertEqual(self.sounds, ["hecho"])

    def test_session_done_sounds(self) -> None:
        self.assertTrue(self.daemon.action_start({"action": {"kind": "session_start", "session": {"mode": "timer", "minutes": 1, "rigidity": "none"}}}).get("done"))
        self.use(TERMINAL, 70)
        self.assertIn("hecho", self.sounds)


class HoyExtra(DaemonTest):
    def test_goal_streak_compare_and_best_hour(self) -> None:
        self.daemon.prefs_save({"prefs": {"goal_hours": 1}})
        # Tres días atrás con tiempo productivo a las 7; antes de ayer no llega.
        tz = self.daemon._tz
        now = datetime.fromtimestamp(START, tz)
        for day, minutes in (("2026-11-26", 90), ("2026-11-27", 30), ("2026-11-28", 70)):
            nine = datetime.fromisoformat(f"{day}T07:00").replace(tzinfo=tz).timestamp()
            self.add_interval(day, nine, nine + minutes * 60)
        extra = self.daemon.stats_extra({})
        self.assertTrue(extra["ok"])
        self.assertEqual(extra["goal_s"], 3600)
        self.assertEqual(extra["streak"]["goal"], 1, "ayer sí, antes de ayer no; hoy aún no")
        self.assertFalse(extra["streak"]["goal_today"])
        self.assertEqual(extra["streak"]["goal_best"], 1)
        self.assertEqual(extra["best_hour"], 7)
        # A esta hora (las 9 o más), ayer ya llevaba los 70 min de las 7.
        self.assertGreaterEqual(now.hour, 9)
        self.assertEqual(extra["compare"]["yesterday_s"], 70 * 60)
        self.assertEqual(extra["compare"]["avg_days"], 3)
        self.assertEqual(extra["compare"]["avg_s"], round((90 + 30 + 70) * 60 / 3))
        # Hoy: una hora y pico de terminal cumple el objetivo y alarga la racha.
        self.use(TERMINAL, 3700)
        extra = self.daemon.stats_extra({})
        self.assertTrue(extra["streak"]["goal_today"])
        self.assertEqual(extra["streak"]["goal"], 2)
        self.assertEqual(extra["streak"]["goal_best"], 2)

    def test_empty_history(self) -> None:
        extra = self.daemon.stats_extra({})
        self.assertIsNone(extra["compare"]["avg_s"])
        self.assertFalse(extra["compare"]["yesterday_data"])
        self.assertEqual(extra["streak"]["goal"], 0)


class AskNewInTray(unittest.TestCase):
    NEW = {"activity": {"category": "neutral", "app": "app.zen_browser.zen", "domain": "rarisimo.example", "rule": "por defecto", "source": "browser"}}
    RULED = {"activity": {"category": "distracting", "app": "app.zen_browser.zen", "domain": "reddit.com", "rule": "Redes", "source": "browser"}}

    def test_asks_once_after_a_while(self) -> None:
        from focus.tray import ASK_AFTER_S, AskNew

        asker = AskNew()
        self.assertIsNone(asker.check(self.NEW, 0.0), "un vistazo no basta")
        self.assertIsNone(asker.check(self.NEW, ASK_AFTER_S - 1))
        self.assertEqual(asker.check(self.NEW, ASK_AFTER_S + 1), (("domain", "rarisimo.example"), "rarisimo.example"))
        self.assertIsNone(asker.check(self.NEW, ASK_AFTER_S + 5), "una sola vez")
        self.assertIsNone(asker.check(self.RULED, 100.0), "lo que ya tiene regla, nunca")
        self.assertIsNone(asker.check(None, 101.0))

    def test_can_be_turned_off(self) -> None:
        from focus.tray import AskNew

        asker = AskNew()
        asker.check(self.NEW, 0.0, enabled=False)
        self.assertIsNone(asker.check(self.NEW, 100.0, enabled=False))
