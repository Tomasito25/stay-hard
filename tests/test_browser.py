"""El demonio con la extensión de Zen: pestaña, inactividad con sonido, parar y reiniciar."""

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.client import ApiClient
from focus.daemon import QUIT_EXIT_CODE, QUIT_PHRASE, Daemon, parse_tab
from focus.models import Category
from focus.paths import Paths
from focus.store import Store
from tests.fakes import TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

CONFIG = """\
general:
  idle_minutes: 3
  timezone: Europe/Madrid
  quit_wait_minutes: 10
browsers: [app.zen_browser.zen]
rules:
  - name: YouTube de estudio
    domain: youtube.com
    title: '\\b(lecture|tutorial|curso|IB)\\b'
    category: productive
  - name: YouTube
    domain: youtube.com
    category: distracting
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
  - {name: Navegador, app: app.zen_browser.zen, category: neutral}
"""
START = datetime(2026, 11, 24, 10, 0, 0, tzinfo=ZoneInfo("Europe/Madrid")).timestamp()


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


def report(url: str, title: str = "", focused: bool = True, audible: bool = False, muted: bool = False) -> dict:
    return {"v": "0.2.0", "focused": focused, "tab": {"url": url, "title": title, "audible": audible, "muted": muted}}


class BrowserTest(unittest.TestCase):
    serve = False

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(CONFIG, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = ZEN
        self.idle = FakeIdleBackend()
        self.notes = RecordingNotifier()
        self.daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=self.idle,
            clock=self.clock,
            notifier=self.notes,
            serve=self.serve,
            server_port=0,
        )
        self.daemon.start()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def ticks(self, n: int) -> None:
        for _ in range(n):
            self.daemon.tick()
            self.clock.advance(1)

    def rows(self, sql: str) -> list[tuple]:
        self.daemon.shutdown()
        store = Store(self.paths.db_file)
        try:
            return [tuple(r) for r in store.conn.execute(sql).fetchall()]
        finally:
            store.close()


class TabClassification(BrowserTest):
    def test_tab_decides_when_zen_is_in_front(self) -> None:
        answer = self.daemon.handle_report(report("https://www.youtube.com/watch?v=1", "IB Physics lecture"))
        self.assertEqual((answer["category"], answer["rule"], answer["domain"]), ("productive", "YouTube de estudio", "youtube.com"))
        self.ticks(3)
        self.daemon.handle_report(report("https://www.youtube.com/watch?v=2", "Fails 2026"))
        self.ticks(2)
        rows = self.rows("SELECT category, domain, rule, end_ts - start_ts FROM intervals ORDER BY id")
        self.assertEqual(
            rows,
            [("productive", "youtube.com", "YouTube de estudio", 3.0), ("distracting", "youtube.com", "YouTube", 2.0)],
        )

    def test_stale_report_is_ignored(self) -> None:
        self.daemon.handle_report(report("https://youtube.com/", "Fails"))
        self.assertEqual(self.daemon.sample().rule, "YouTube")
        self.clock.advance(60)  # la extensión lleva un minuto sin decir nada
        self.assertEqual(self.daemon.sample().rule, "Navegador")

    def test_report_without_focus_is_ignored(self) -> None:
        # Zen dice que no tiene el foco (p. ej. una ventana privada que la extensión no ve).
        self.daemon.handle_report(report("https://youtube.com/", "Fails", focused=False))
        self.assertEqual(self.daemon.sample().rule, "Navegador")

    def test_without_focus_trusted_if_extension_sees_private_windows(self) -> None:
        # Al volver a Zen, GNOME avisa un instante antes que la extensión. Si ella ve las
        # ventanas privadas, su última pestaña vale: no hay ventana que se le escape.
        data = report("https://youtube.com/", "Fails", focused=False)
        self.daemon.handle_report({**data, "private_ok": True})
        self.assertEqual(self.daemon.sample().rule, "YouTube")
        self.daemon.handle_report({**data, "private_ok": False})
        self.assertEqual(self.daemon.sample().rule, "Navegador")
        self.daemon.handle_report({**data, "private_ok": "sí"})  # valor raro: como si no lo dijera
        self.assertEqual(self.daemon.sample().rule, "Navegador")
        self.assertIsNone(self.daemon.status()["browser"]["private_ok"])

    def test_tab_is_ignored_when_another_app_is_in_front(self) -> None:
        self.daemon.handle_report(report("https://youtube.com/", "Fails"))
        self.window.window = TERMINAL
        self.assertEqual(self.daemon.sample().rule, "Terminal")

    def test_idle_with_sound_still_counts(self) -> None:
        self.idle.idle = 10 * 60_000
        self.daemon.handle_report(report("https://youtube.com/", "Fails", audible=True))
        self.assertEqual(self.daemon.sample().category, Category.DISTRACTING)
        self.daemon.handle_report(report("https://youtube.com/", "Fails", audible=True, muted=True))
        self.assertEqual(self.daemon.sample().category, Category.IDLE)
        self.daemon.handle_report(report("https://youtube.com/", "Fails", audible=False))
        self.assertEqual(self.daemon.sample().category, Category.IDLE)

    def test_parse_tab(self) -> None:
        tab = parse_tab({"url": "https://WWW.YouTube.com./watch", "title": "x", "audible": True})
        assert tab is not None
        self.assertEqual((tab.domain, tab.audible), ("youtube.com", True))
        self.assertEqual(parse_tab({"url": "about:newtab"}).domain, "")  # type: ignore[union-attr]
        self.assertEqual(parse_tab({"url": "moz-extension://abc/popup.html"}).domain, "")  # type: ignore[union-attr]
        self.assertIsNone(parse_tab("no es un objeto"))

    def test_first_report_is_logged(self) -> None:
        self.daemon.handle_report(report("https://youtube.com/"))
        self.daemon.handle_report(report("https://youtube.com/"))
        self.ticks(1)
        kinds = [k for (k,) in self.rows("SELECT kind FROM events ORDER BY id")]
        self.assertEqual(kinds.count("extension_conectada"), 1)

    def test_status(self) -> None:
        self.daemon.handle_report(report("https://youtube.com/", "IB lecture"))
        self.ticks(1)
        status = self.daemon.status()
        self.assertEqual(status["activity"]["rule"], "YouTube de estudio")
        self.assertEqual(status["browser"]["domain"], "youtube.com")
        self.assertTrue(status["browser"]["fresh"])
        self.assertEqual(status["quit"], {"pending": False})


class Quitting(BrowserTest):
    def test_quit_needs_the_wait_and_the_phrase(self) -> None:
        request = self.daemon.quit_start()
        self.assertEqual(request["wait_s"], 600)
        self.assertEqual(len(self.notes.calls), 1, "avisa de que alguien quiere parar")
        code, answer = self.daemon.quit_confirm({"id": request["id"], "phrase": QUIT_PHRASE})
        self.assertEqual(code, 409)
        self.assertIn("todavía no", answer["error"])
        self.clock.advance(600)
        self.assertEqual(self.daemon.quit_confirm({"id": request["id"], "phrase": "me aburro"})[0], 400)
        self.assertEqual(self.daemon.quit_confirm({"id": "otro", "phrase": QUIT_PHRASE})[0], 409)
        code, _ = self.daemon.quit_confirm({"id": request["id"], "phrase": "  hoy elijo   ser blando "})
        self.assertEqual(code, 200)
        self.assertTrue(self.daemon._stop.is_set())
        self.assertEqual(self.daemon._exit_code, QUIT_EXIT_CODE)

    def test_changing_the_clock_does_not_skip_the_wait(self) -> None:
        request = self.daemon.quit_start()
        self.clock.suspend(3600)  # adelantar la hora del sistema no cuenta: se usa el reloj monotónico
        self.assertEqual(self.daemon.quit_confirm({"id": request["id"], "phrase": QUIT_PHRASE})[0], 409)

    def test_request_expires_and_can_be_cancelled(self) -> None:
        request = self.daemon.quit_start()
        again = self.daemon.quit_start()
        self.assertEqual(again["id"], request["id"], "pedirlo otra vez no reinicia la espera")
        self.clock.advance(600 + 121)
        code, answer = self.daemon.quit_confirm({"id": request["id"], "phrase": QUIT_PHRASE})
        self.assertEqual(code, 409)
        self.assertIn("caducado", answer["error"])
        self.daemon.quit_start()
        self.assertTrue(self.daemon.quit_cancel()["cancelled"])
        self.assertEqual(self.daemon.status()["quit"], {"pending": False})
        self.ticks(1)
        kinds = [k for (k,) in self.rows("SELECT kind FROM events ORDER BY id")]
        self.assertEqual(kinds.count("parar_pedido"), 2)
        self.assertIn("parar_cancelado", kinds)

    def test_restart_does_not_quit(self) -> None:
        self.daemon.restart()
        self.assertTrue(self.daemon._stop.is_set())
        self.assertEqual(self.daemon._exit_code, 0)


class OverHttp(BrowserTest):
    """Lo mismo, pero hablando de verdad por HTTP como la extensión y la orden focus."""

    serve = True

    def test_client_against_real_server(self) -> None:
        assert self.daemon.server is not None
        token = self.paths.token_file.read_text(encoding="utf-8").strip()
        self.assertEqual(self.paths.token_file.stat().st_mode & 0o777, 0o600)
        client = ApiClient(self.daemon.server.port, token)
        code, answer = client.request("POST", "/api/ext/report", report("https://youtube.com/", "curso de IB"))
        self.assertEqual((code, answer["category"]), (200, "productive"))
        self.ticks(1)
        self.assertEqual(client.status()["activity"]["rule"], "YouTube de estudio")
        request = client.quit_start()
        self.assertEqual(client.quit_confirm(request["id"], QUIT_PHRASE)[0], 409)
        self.clock.advance(600)
        self.assertEqual(client.quit_confirm(request["id"], QUIT_PHRASE)[0], 200)
        self.assertEqual(self.daemon._exit_code, QUIT_EXIT_CODE)


if __name__ == "__main__":
    unittest.main()


WEB_CONFIG = """\
general:
  timezone: Europe/Madrid
budget:
  daily_minutes: {minutes}
  earn_every_productive_minutes: 0
browsers: [app.zen_browser.zen]
blocked:
  domains: [tiktok.com]
rules:
  - name: YouTube de estudio
    domain: youtube.com
    title: '\\b(lecture|curso|IB)\\b'
    category: productive
  - name: YouTube
    domain: youtube.com
    category: distracting
  - name: Redes
    domain: reddit.com
    category: distracting
"""


class WebBlocking(unittest.TestCase):
    """Qué le dice el demonio a la extensión antes y después de cargar una web."""

    def make(self, minutes: float) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(WEB_CONFIG.format(minutes=minutes), encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = ZEN
        self.daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=FakeIdleBackend(),
            clock=self.clock,
            notifier=RecordingNotifier(),
            serve=False,
        )
        self.daemon.start()
        self.daemon.tick()  # calcula el presupuesto

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def check(self, url: str) -> dict:
        return self.daemon.check_url({"url": url})

    def test_blocked_list_is_blocked_before_loading(self) -> None:
        self.make(45)
        answer = self.check("https://www.tiktok.com/@alguien")
        self.assertTrue(answer["certain"])
        self.assertEqual(answer["block"]["kind"], "prohibido")
        self.assertEqual(answer["block"]["reason"], "está en tu lista prohibida")

    def test_with_budget_left_distractions_pass(self) -> None:
        self.make(45)
        self.assertEqual(self.check("https://reddit.com/r/all"), {"ok": True, "block": None, "certain": True})

    def test_exhausted_blocks_distractions_but_waits_for_youtube_titles(self) -> None:
        self.make(0)  # 0 minutos: agotado desde el principio
        reddit = self.check("https://www.reddit.com/")
        self.assertEqual(reddit["block"]["kind"], "presupuesto")
        # YouTube depende del título (estudio o no): antes de cargar no se puede saber.
        self.assertEqual(self.check("https://www.youtube.com/watch?v=1"), {"ok": True, "block": None, "certain": False})
        self.assertIsNone(self.check("about:blank")["block"])

    def test_after_loading_decides_with_the_real_title(self) -> None:
        self.make(0)
        url = "https://www.youtube.com/watch?v=1"
        stale = self.daemon.handle_report({**report(url, "IB lecture"), "title_fresh": False})
        self.assertIsNone(stale["block"], "con el título de la página anterior no se decide")
        study = self.daemon.handle_report({**report(url, "IB Physics lecture"), "title_fresh": True})
        self.assertIsNone(study["block"])
        self.assertEqual(study["category"], "productive")
        fun = self.daemon.handle_report({**report(url, "Fails 2026"), "title_fresh": True})
        self.assertEqual(fun["block"]["kind"], "presupuesto")
        self.assertEqual(fun["always_blocked"], ["tiktok.com"])
        self.assertTrue(fun["budget"]["exhausted"])

    def test_recheck_when_the_budget_is_about_to_run_out(self) -> None:
        self.make(1)
        self.daemon.handle_report(report("https://reddit.com/", "Reddit"))
        for _ in range(30):  # 30 s en Reddit: quedan 30
            self.daemon.tick()
            self.clock.advance(1)
        answer = self.daemon.handle_report(report("https://reddit.com/", "Reddit"))
        self.assertIsNone(answer["block"])
        self.assertTrue(25 <= answer["recheck_in_s"] <= 32, answer["recheck_in_s"])

    def test_blocked_webs_are_logged_without_spam(self) -> None:
        self.make(45)
        for _ in range(5):
            self.check("https://tiktok.com/")
        self.daemon.tick()
        self.daemon.shutdown()
        store = Store(self.paths.db_file)
        try:
            rows = store.conn.execute("SELECT detail FROM events WHERE kind = 'web_bloqueada'").fetchall()
        finally:
            store.close()
        self.assertEqual(len(rows), 1)
        self.assertIn("tiktok.com", rows[0]["detail"])
