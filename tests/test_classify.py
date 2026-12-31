"""Clasificar de un clic (fácil) y sacar algo de distracción (cuarentena de 3 días).

Lo fácil, fácil: lo que no tiene regla se clasifica gratis y al momento, y
endurecer también. Lo difícil, difícil: que algo deje de ser distracción o
deje de estar prohibido (o bajar la fricción) espera 3 días y luego cuesta el
desafío fijo de la cuarentena."""

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus import classify as edit
from focus.config import example_config_text, parse_config
from focus.daemon import QUARANTINE_S, Daemon
from focus.models import Category, TabInfo, WindowInfo
from focus.paths import Paths
from focus.relax import relaxations
from tests.fakes import TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

BASE = example_config_text()
START = datetime(2026, 11, 29, 10, 0, tzinfo=ZoneInfo("Europe/Madrid")).timestamp()
PAPERS = WindowInfo(app_id="org.gnome.Papers", wm_class="org.gnome.Papers", title="apuntes.pdf")
STEAM_SNAP = WindowInfo(app_id="steam_steam", sandboxed_app_id="steam", wm_class="steam", title="Steam")
YOUTUBE_RULE = "  - name: YouTube\n    domain: [youtube.com, youtu.be]\n    category: distracting\n\n"


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


def levels(text: str) -> tuple[list[str], list[str]]:
    """(lo que relaja duro, lo que relaja normal) de pasar del ejemplo a `text`."""
    found = relaxations(parse_config(BASE), parse_config(text))
    return [r.text for r in found if r.hard], [r.text for r in found if not r.hard]


class Levels(unittest.TestCase):
    def test_undistracting_is_hard(self) -> None:
        cases = {
            "quitar de la lista prohibida": BASE.replace("    - tiktok.com\n", ""),
            "quitar la regla de distracción": BASE.replace(YOUTUBE_RULE, ""),
            "suavizarla": BASE.replace("[youtube.com, youtu.be]\n    category: distracting", "[youtube.com, youtu.be]\n    category: neutral"),
            "recortarla (youtu.be se queda fuera)": BASE.replace("domain: [youtube.com, youtu.be]", "domain: [youtube.com]"),
            "ampliar la de estudio para que se lo coma todo": BASE.replace(
                "title: '\\b(lecture|tutorial|curso|clase|IB|Anki)\\b'", "title: '.'"
            ),
            "una productiva por delante": BASE.replace(
                "rules:\n", "rules:\n  - {name: Mi YouTube, domain: youtube.com, category: productive}\n", 1
            ),
            "moverla detrás de una más suave": BASE.replace(YOUTUBE_RULE, "").replace(
                "  - name: Páginas internas", YOUTUBE_RULE + "  - name: Páginas internas"
            ).replace("  - name: Correo y calendario\n", "  - {name: Todo, domain: youtube.com, category: neutral}\n\n  - name: Correo y calendario\n"),
            "bajar la fricción": BASE.replace("config: challenge", "config: none"),
            "quitar la escalada": BASE.replace("escalate: true", "escalate: false"),
            "cambiar el puerto": BASE.replace("port: 47474", "port: 47475"),
        }
        for what, text in cases.items():
            self.assertNotEqual(text, BASE, what)
            hard, _ = levels(text)
            self.assertTrue(hard, what)

    def test_the_rest_stays_cheap(self) -> None:
        # Una productiva delante de una de distracción con la que no tiene nada que ver: relaja, pero no es duro.
        text = BASE.replace(
            "  - name: Redes y entretenimiento\n",
            "  - {name: Wiki, domain: wikipedia.org, category: productive}\n\n  - name: Redes y entretenimiento\n",
        )
        hard, soft = levels(text)
        self.assertEqual(hard, [])
        self.assertTrue(soft)
        hard, soft = levels(BASE.replace("daily_minutes: 0", "daily_minutes: 30"))
        self.assertEqual((hard, bool(soft)), ([], True), "subir el ocio cuesta el desafío, sin cuarentena")
        # Gratis: distracción en cualquier sitio, quitar una productiva, una neutral al final.
        for what, text in {
            "distracción al principio": BASE.replace("rules:\n", "rules:\n  - {name: Chess, domain: chess.com, category: distracting}\n", 1),
            "quitar una productiva": BASE.replace("  - name: Claude\n    app: com.anthropic.Claude\n    category: productive\n\n", ""),
            "neutral al final": BASE + "  - {name: Papers, app: org.gnome.papers, category: neutral}\n",
            "endurecer una regla": BASE.replace("[youtube.com, youtu.be]\n    category: distracting", "[youtube.com, youtu.be]\n    category: blocked"),
        }.items():
            self.assertNotEqual(text, BASE, what)
            self.assertEqual(relaxations(parse_config(BASE), parse_config(text)), [], what)


class Editing(unittest.TestCase):
    def test_add_rule_at_the_end_keeps_everything(self) -> None:
        text = edit.add_rule(BASE, "Papers", edit.Target.make("app", "org.gnome.Papers"), Category.PRODUCTIVE)
        old, new = parse_config(BASE), parse_config(text)
        self.assertEqual(new.rules[:-1], old.rules)
        self.assertEqual((new.rules[-1].name, new.rules[-1].category, new.rules[-1].apps), ("Papers", Category.PRODUCTIVE, ("org.gnome.papers",)))
        self.assertIn("# com.rastersoft.ding son los iconos del escritorio", text, "los comentarios se quedan")

    def test_add_rule_before_another_goes_above_its_comments(self) -> None:
        index = [r.name for r in parse_config(BASE).rules].index("Claude")
        text = edit.add_rule(BASE, "Claude (2)", edit.Target.make("app", "com.anthropic.Claude"), Category.NEUTRAL, before=index)
        names = [r.name for r in parse_config(text).rules]
        self.assertEqual(names.index("Claude (2)") + 1, names.index("Claude"))
        self.assertLess(text.index("name: 'Claude (2)'"), text.index("# La app de escritorio de Claude"))

    def test_blocked_lists(self) -> None:
        self.assertEqual(parse_config(edit.add_blocked(BASE, "apps", "steam_steam")).blocked_apps, ("steam_steam",))
        self.assertEqual(parse_config(edit.add_blocked(BASE, "domains", "reddit.com")).blocked_domains[-1], "reddit.com")
        self.assertNotIn("tiktok.com", parse_config(edit.remove_blocked(BASE, "domains", "tiktok.com")).blocked_domains)
        with self.assertRaises(edit.ClassifyError):
            edit.remove_blocked(BASE, "domains", "youtube.com")
        flow = BASE.replace("  domains:\n    - tiktok.com\n    - instagram.com\n", "  domains: [tiktok.com, instagram.com]\n")
        self.assertEqual(parse_config(edit.remove_blocked(flow, "domains", "tiktok.com")).blocked_domains, ("instagram.com",))
        self.assertEqual(edit.parse_category("Distracción"), Category.DISTRACTING)
        with self.assertRaises(edit.ClassifyError):
            edit.Target.make("domain", "no es un dominio")


class OneClick(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(BASE, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.daemon = self.new_daemon()

    def new_daemon(self) -> Daemon:
        daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=FakeIdleBackend(),
            clock=self.clock,
            notifier=RecordingNotifier(),
            serve=False,
        )
        daemon.start()
        daemon.tick()
        return daemon

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def use(self, window: WindowInfo, seconds: int) -> None:
        self.window.window = window
        for _ in range(seconds):
            self.daemon.tick()
            self.clock.advance(1)

    def click(self, kind: str, value: str, category: str) -> dict:
        answer = self.daemon.classify({"kind": kind, "value": value, "category": category})
        self.daemon.tick()
        return answer

    def category_of(self, domain: str) -> Category:
        return self.daemon.classifier.classify(ZEN, TabInfo(f"https://{domain}/", domain, "x")).category

    def test_unclassified_then_one_click(self) -> None:
        self.use(PAPERS, 180)
        self.use(TERMINAL, 5)
        items = self.daemon.unclassified({})["items"]
        papers = next(i for i in items if i["value"] == "org.gnome.papers")
        self.assertGreaterEqual(papers["seconds"], 170)
        answer = self.click("app", "org.gnome.Papers", "productivo")
        self.assertTrue(answer["ok"], answer)
        self.assertIn("desde ya", answer["message"])
        self.assertIs(self.daemon.classifier.classify(PAPERS).category, Category.PRODUCTIVE, "al momento")
        self.assertIsNone(self.daemon.status()["pending_config"])
        self.assertNotIn("org.gnome.papers", [i["value"] for i in self.daemon.unclassified({})["items"]])
        text = self.paths.config_file.read_text(encoding="utf-8")
        self.assertIn("# com.rastersoft.ding son los iconos del escritorio", text)

    def test_snap_names_are_remembered(self) -> None:
        # Steam (snap) se reconoce por «steam» aunque su app sea steam_steam: no sale como sin clasificar.
        self.use(STEAM_SNAP, 120)
        self.use(TERMINAL, 5)
        self.assertNotIn("steam_steam", [i["value"] for i in self.daemon.unclassified({})["items"]])
        self.assertTrue(self.click("app", "steam_steam", "distraccion").get("already"))

    def test_snap_names_are_guessed_when_not_seen_yet(self) -> None:
        # Tras reiniciar el vigilante aún no ha visto Steam, pero «steam_steam» es el snap «steam».
        with self.daemon.api_store() as store:
            store.conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, 'neutral', 'steam_steam', NULL, 'por defecto', 'window')",
                (START - 3600, START - 600, "2026-11-29"),
            )
        self.assertNotIn("steam_steam", [i["value"] for i in self.daemon.unclassified({})["items"]])
        self.assertTrue(self.click("app", "steam_steam", "distraccion").get("already"))

    def test_tightening_is_free_relaxing_waits(self) -> None:
        self.assertIs(self.category_of("mail.google.com"), Category.NEUTRAL)
        answer = self.click("domain", "mail.google.com", "distraccion")
        self.assertIn("desde ya", answer["message"])
        self.assertIs(self.category_of("mail.google.com"), Category.DISTRACTING)
        self.assertIn("ya es", self.click("domain", "reddit.com", "distraccion")["message"])
        # Y de vuelta: sacarlo de distracción va a cuarentena; mientras, sigue siendo distracción.
        answer = self.click("domain", "mail.google.com", "productivo")
        self.assertTrue(answer.get("quarantine"), answer)
        self.assertIs(self.category_of("mail.google.com"), Category.DISTRACTING)
        self.assertTrue(self.daemon.status()["pending_detail"]["hard"])
        # Endurecer otra cosa mientras tanto sigue siendo gratis y al momento.
        self.assertIn("desde ya", self.click("domain", "chess.com", "prohibido")["message"])
        self.assertIs(self.category_of("chess.com"), Category.BLOCKED)
        self.assertTrue(self.daemon.status()["pending_detail"]["hard"], "lo pendiente sigue pendiente")

    def test_neutral_to_productive_costs_the_usual_challenge(self) -> None:
        answer = self.click("domain", "outlook.office.com", "productivo")
        self.assertTrue(answer.get("pending"), answer)
        detail = self.daemon.status()["pending_detail"]
        self.assertEqual(detail["hard"], [])
        self.assertIs(self.category_of("outlook.office.com"), Category.NEUTRAL)

    def test_undistracting_waits_three_days_even_across_restarts(self) -> None:
        answer = self.click("domain", "youtube.com", "neutral")
        self.assertTrue(answer.get("quarantine"), answer)
        ready = self.daemon.status()["pending_detail"]["ready_at"]
        self.assertAlmostEqual(ready, self.clock.wall + QUARANTINE_S, delta=5)
        self.clock.advance(86400)
        self.daemon.shutdown()
        self.daemon = self.new_daemon()
        self.assertEqual(self.daemon.status()["pending_detail"]["ready_at"], ready, "reiniciar no reinicia la cuarentena")
        refused = self.daemon.action_start({"action": {"kind": "config_apply"}})
        self.assertTrue(refused.get("refused"))
        self.assertIn("cuarentena", refused["error"])
        # Deshacerlo: no pasa nada y se olvida.
        self.paths.config_file.write_text(BASE, encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        self.assertIsNone(self.daemon.status()["pending_detail"])
        with self.daemon.api_store() as store:
            self.assertEqual(store.quarantine(), {})

    def test_from_the_blocked_list(self) -> None:
        answer = self.click("domain", "tiktok.com", "distraccion")
        self.assertTrue(answer.get("quarantine"), answer)
        self.assertIn("quita tiktok.com de la lista prohibida (webs)", self.daemon.status()["pending_detail"]["hard"])
        self.assertIs(self.category_of("tiktok.com"), Category.BLOCKED, "hasta dentro de 3 días, prohibido")

    def test_the_quarantine_reads_well_and_can_be_undone(self) -> None:
        self.click("domain", "mail.google.com", "distraccion")
        self.assertTrue(self.click("domain", "mail.google.com", "neutral").get("quarantine"))
        hard = self.daemon.status()["pending_detail"]["hard"]
        self.assertEqual(hard, ["la regla «mail.google.com» pasa de distracción a neutral"])
        answer = self.daemon.config_revert({})
        self.daemon.tick()
        self.assertTrue(answer["ok"], answer)
        self.assertIsNone(self.daemon.status()["pending_detail"])
        self.assertIs(self.category_of("mail.google.com"), Category.DISTRACTING, "lo que endureciste se queda")
        with self.daemon.api_store() as store:
            self.assertEqual(store.quarantine(), {})

    def test_never_during_a_session(self) -> None:
        self.click("domain", "youtube.com", "neutral")
        self.clock.advance(QUARANTINE_S + 60)
        self.daemon.tick()
        self.assertTrue(self.daemon.action_start({"action": {"kind": "session_start", "session": {"minutes": 30}}}).get("done"))
        refused = self.daemon.action_start({"action": {"kind": "config_apply"}})
        self.assertTrue(refused.get("refused"), refused)
        self.assertIn("sesión", refused["error"])


if __name__ == "__main__":
    unittest.main()
