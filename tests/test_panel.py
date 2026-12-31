"""Fase 6: el panel web (acceso con código y cookie, rutas permitidas), sus datos
(estadísticas del día y de la semana, reglas, config.yaml), `focus block add` y el
icono de la barra de arriba."""

import http.client
import json
import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from focus.blocklist import BlockError, add_blocked_domain, covered_by, normalize_domain
from focus.config import example_config_text, parse_config
from focus.daemon import Daemon, app_label, timeline_blocks
from focus.models import Activity, Category, TabInfo
from focus.paths import Paths
from focus.server import ApiServer, PanelAuth
from focus.service import tray_unit_text
from focus.store import Store
from focus.tray import tray_view
from tests.fakes import TERMINAL, ZEN, FakeClock, FakeIdleBackend, FakeWindowBackend, RecordingNotifier

TOKEN = "t" * 43
MADRID = ZoneInfo("Europe/Madrid")
START = datetime(2026, 11, 25, 10, 0, tzinfo=MADRID).timestamp()  # miércoles


def setUpModule() -> None:
    logging.disable(logging.CRITICAL)


def tearDownModule() -> None:
    logging.disable(logging.NOTSET)


# -- acceso al panel ---------------------------------------------------------------------------------
class Auth(unittest.TestCase):
    def test_codes_are_single_use_and_expire(self) -> None:
        now = [100.0]
        auth = PanelAuth(clock=lambda: now[0])
        code = auth.new_code()
        session = auth.redeem(code)
        self.assertIsNotNone(session)
        self.assertIsNone(auth.redeem(code), "un código vale una sola vez")
        self.assertTrue(auth.valid(session))  # type: ignore[arg-type]
        late = auth.new_code()
        now[0] += PanelAuth.CODE_TTL + 1
        self.assertIsNone(auth.redeem(late), "y caduca")
        self.assertIsNone(auth.redeem("inventado"))
        now[0] += PanelAuth.SESSION_TTL
        self.assertFalse(auth.valid(session), "la cookie también caduca")  # type: ignore[arg-type]
        self.assertFalse(auth.valid("inventada"))


class FakeApi:
    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    def status(self) -> dict[str, Any]:
        return {"ok": True}

    def stats_day(self, data: dict[str, Any]) -> dict[str, Any]:
        self.seen.append(data)
        return {"ok": True, "day": data.get("day")}

    def classify(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    def quit_start(self) -> dict[str, Any]:
        return {"ok": True}

    def restart(self) -> dict[str, Any]:
        return {"ok": True}


class PanelServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        panel = Path(self.tmp.name)
        (panel / "index.html").write_text("<!doctype html><title>STAY HARD</title>", encoding="utf-8")
        (panel / "panel.js").write_text("'use strict';", encoding="utf-8")
        (panel / "secreto.txt").write_text("no", encoding="utf-8")
        (panel / "tareas" / "views").mkdir(parents=True)
        for name in ("app.js", ".oculto.js", "views/x.js", "notas.txt"):
            (panel / "tareas" / name).write_text("export const x = 1;", encoding="utf-8")
        self.api = FakeApi()
        self.server = ApiServer(0, TOKEN, self.api, panel)
        self.server.start()
        self.origin = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.stop()
        self.tmp.cleanup()

    def call(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        try:
            data = json.dumps(body).encode() if body is not None else None
            conn.request(method, path, body=data, headers={"Content-Type": "application/json", **(headers or {})})
            response = conn.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            conn.close()

    def login(self, to: str = "") -> str:
        status, _, raw = self.call("POST", "/api/panel/code", {}, {"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(status, 200)
        url = json.loads(raw)["url"]
        self.assertTrue(url.startswith(f"http://127.0.0.1:{self.server.port}/panel/login?code="))
        status, headers, _ = self.call("GET", url.split(str(self.server.port), 1)[1] + (f"&to={to}" if to else ""))
        self.assertEqual(status, 303)
        cookie = headers["set-cookie"]
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, cookie)
        return cookie.split(";", 1)[0]

    def test_codes_need_the_token(self) -> None:
        self.assertEqual(self.call("POST", "/api/panel/code", {})[0], 401)

    def test_login_once_then_cookie(self) -> None:
        status, _, raw = self.call("POST", "/api/panel/code", {}, {"Authorization": f"Bearer {TOKEN}"})
        path = json.loads(raw)["url"].split(str(self.server.port), 1)[1]
        self.assertEqual(self.call("GET", path)[0], 303)
        status, headers, page = self.call("GET", path)
        self.assertEqual(status, 403, "el mismo enlace no vale dos veces")
        self.assertIn("Este enlace ya no vale".encode(), page)
        self.assertIn("unsafe-inline", headers["content-security-policy"], "los avisos no llevan scripts")

    def test_sections_and_no_open_redirect(self) -> None:
        status, _, raw = self.call("POST", "/api/panel/code", {}, {"Authorization": f"Bearer {TOKEN}"})
        path = json.loads(raw)["url"].split(str(self.server.port), 1)[1]
        self.assertEqual(self.call("GET", path + "&to=semana")[1]["location"], "/panel/#semana")
        status, _, raw = self.call("POST", "/api/panel/code", {}, {"Authorization": f"Bearer {TOKEN}"})
        path = json.loads(raw)["url"].split(str(self.server.port), 1)[1]
        self.assertEqual(self.call("GET", path + "&to=//evil.example")[1]["location"], "/panel/")
        for section in ("tareas", "proyectos", "calendario", "habitos", "review", "claude"):
            status, _, raw = self.call("POST", "/api/panel/code", {}, {"Authorization": f"Bearer {TOKEN}"})
            path = json.loads(raw)["url"].split(str(self.server.port), 1)[1]
            self.assertEqual(self.call("GET", f"{path}&to={section}")[1]["location"], f"/panel/#{section}")

    def test_static_files_need_the_cookie(self) -> None:
        self.assertEqual(self.call("GET", "/panel/")[0], 401)
        cookie = self.login()
        status, headers, body = self.call("GET", "/panel/", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn(b"STAY HARD", body)
        self.assertIn("script-src 'self'", headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(self.call("GET", "/panel/panel.js", headers={"Cookie": cookie})[1]["content-type"], "text/javascript; charset=utf-8")
        for bad in ("/panel/secreto.txt", "/panel/../server.py", "/panel/.oculto.js", "/panel/sub/x.js"):
            self.assertEqual(self.call("GET", bad, headers={"Cookie": cookie})[0], 404, bad)
        self.assertEqual(self.call("GET", "/panel/", headers={"Cookie": "stayhard_panel=inventada"})[0], 401)

    def test_module_folders_and_nothing_else(self) -> None:
        self.assertEqual(self.call("GET", "/panel/tareas/app.js")[0], 401, "los módulos también piden la cookie")
        cookie = {"Cookie": self.login()}
        for good in ("/panel/tareas/app.js", "/panel/tareas/views/x.js"):
            status, headers, body = self.call("GET", good, headers=cookie)
            self.assertEqual((status, body), (200, b"export const x = 1;"), good)
            self.assertEqual(headers["content-type"], "text/javascript; charset=utf-8")
        for bad in (
            "/panel/tareas/", "/panel/tareas/views", "/panel/tareas/notas.txt", "/panel/tareas/.oculto.js",
            "/panel/tareas/../../server.py", "/panel/tareas/../panel.js", "/panel//tareas/app.js", "/panel/tareas//app.js",
            "/panel/tareas/%2e%2e/panel.js", "/panel/tareas\\app.js", "/panel/./panel.js", "/panel/tareas/no-existe.js",
        ):
            self.assertEqual(self.call("GET", bad, headers=cookie)[0], 404, bad)

    def test_cookie_only_for_panel_routes_and_own_origin(self) -> None:
        cookie = self.login()
        status, _, raw = self.call("GET", "/api/stats/day?day=2026-11-24", headers={"Cookie": cookie})
        self.assertEqual((status, json.loads(raw)["day"]), (200, "2026-11-24"))
        self.assertEqual(self.api.seen[-1], {"day": "2026-11-24"}, "los parámetros de la dirección llegan como datos")
        own = {"Cookie": cookie, "Origin": self.origin}
        self.assertEqual(self.call("POST", "/api/classify", {}, own)[0], 200)
        self.assertEqual(self.call("POST", "/api/classify", {}, {"Cookie": cookie})[0], 403, "POST sin Origin: no")
        self.assertEqual(self.call("POST", "/api/classify", {}, {"Cookie": cookie, "Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/stats/day", headers={"Cookie": cookie, "Sec-Fetch-Site": "cross-site"})[0], 403)
        for path in ("/api/quit/start", "/api/restart", "/api/panel/code"):
            self.assertIn(self.call("POST", path, {}, own)[0], (401, 403), f"{path}: el panel nunca puede")
        self.assertEqual(self.call("GET", "/api/stats/day", headers={"Cookie": cookie, "Host": "evil.example"})[0], 403)


# -- lista prohibida en config.yaml ------------------------------------------------------------------
class Blocklist(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize_domain("https://www.YouTube.com/watch?v=1"), "youtube.com")
        self.assertEqual(normalize_domain("reddit.com/r/all"), "reddit.com")
        self.assertEqual(normalize_domain("m.Facebook.com."), "m.facebook.com")
        self.assertEqual(normalize_domain("ñandú.es"), "xn--and-6ma2c.es")
        for bad in ("", "  ", "youtube", "a..b.com", "-a.com", "http://", "exa mple.com"):
            with self.assertRaises(BlockError, msg=bad):
                normalize_domain(bad)

    def test_covered(self) -> None:
        self.assertEqual(covered_by("m.youtube.com", ("youtube.com",)), "youtube.com")
        self.assertIsNone(covered_by("notyoutube.com", ("youtube.com",)))

    def test_add_keeps_comments_and_format(self) -> None:
        cases = {
            "lista": "# mis bloqueos\nblocked:\n  apps: []\n  domains:\n    - tiktok.com  # la peor\n    - x.com\n\n# reglas\nrules: []\n",
            "misma sangría": "blocked:\n  domains:\n  - tiktok.com\nrules: []\n",
            "en línea": "blocked:\n  domains: [tiktok.com]  # corta\n",
            "vacía": "blocked:\n  domains: []\n",
            "sin domains": "blocked:\n  apps: [steam]\n",
            "sin sección": "budget:\n  daily_minutes: 30",
        }
        for name, text in cases.items():
            new = add_blocked_domain(text, "youtube.com")
            config = parse_config(new)
            self.assertEqual(config.blocked_domains[-1], "youtube.com", name)
            self.assertEqual(parse_config(text).blocked_domains, config.blocked_domains[:-1], name)
            for line in text.splitlines():
                if line.strip().startswith("#"):
                    self.assertIn(line, new, f"{name}: se conserva el comentario")
        self.assertIn("    - youtube.com\n\n# reglas", add_blocked_domain(cases["lista"], "youtube.com"))
        with self.assertRaises(BlockError):
            add_blocked_domain("blocked: {domains: [a.com]}\n", "b.com")

    def test_example_config(self) -> None:
        new = add_blocked_domain(example_config_text(), "youtube.com")
        old, now = parse_config(example_config_text()), parse_config(new)
        self.assertEqual(now.blocked_domains, (*old.blocked_domains, "youtube.com"))
        self.assertEqual(len(new.splitlines()), len(example_config_text().splitlines()) + 1)


# -- datos del panel en el vigilante -----------------------------------------------------------------
CONFIG = """\
general: {timezone: Europe/Madrid}
budget: {daily_minutes: 30, earn_every_productive_minutes: 0}
browsers: [app.zen_browser.zen]
blocked:
  domains:
    - tiktok.com
rules:
  - {name: Terminal, app: org.gnome.Ptyxis, category: productive}
  - {name: Reddit, domain: reddit.com, category: distracting}
friction: {config: challenge}
"""


class PanelDaemon(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.paths = Paths(base / "config", base / "data", base / "run")
        self.paths.config_dir.mkdir(parents=True)
        self.paths.config_file.write_text(CONFIG, encoding="utf-8")
        self.clock = FakeClock(START)
        self.window = FakeWindowBackend()
        self.window.window = TERMINAL
        self.daemon = Daemon(
            self.paths,
            window_backend=self.window,
            idle_backend=FakeIdleBackend(),
            clock=self.clock,
            notifier=RecordingNotifier(),
            serve=False,
        )
        self.daemon.start()

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self.tmp.cleanup()

    def run_for(self, seconds: float, step: float = 10) -> None:
        end = self.clock.wall + seconds
        while self.clock.wall < end:
            self.daemon.tick()
            self.clock.advance(min(step, end - self.clock.wall))
        self.daemon.tick()

    def add_interval(self, start: float, end: float, category: str, app: str, domain: str | None = None, day: str = "2026-11-25") -> None:
        store = Store(self.paths.db_file)
        try:
            store.conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, ?, 'x', 'window')",
                (start, end, day, category, app, domain),
            )
        finally:
            store.close()

    def test_day_stats_include_the_open_segment(self) -> None:
        self.add_interval(START - 3600, START - 1800, "distracting", "app.zen_browser.zen", "reddit.com")
        self.add_interval(START - 1790, START - 600, "productive", "org.gnome.Ptyxis")
        self.run_for(300)
        day = self.daemon.stats_day({})
        self.assertTrue(day["ok"] and day["today"])
        self.assertEqual(day["day"], "2026-11-25")
        self.assertAlmostEqual(day["totals"]["productive"], 1190 + 300, delta=2, msg="lo guardado más el tramo abierto")
        self.assertEqual(day["totals"]["distracting"], 1800)
        cats = [b["category"] for b in day["timeline"]]
        self.assertEqual(cats, ["distracting", "productive", "productive"], "hueco de 10 min: dos bloques productivos")
        self.assertEqual(day["timeline"][0]["top"], ["reddit.com"])
        self.assertEqual(day["budget"]["used_s"], 1800)
        self.assertTrue(day["budget"]["exhausted"])
        self.assertEqual(day["top_domains"][0]["name"], "reddit.com")
        self.assertFalse(self.daemon.stats_day({"day": "ayer"})["ok"])
        self.assertEqual(self.daemon.stats_day({"day": "2026-11-24"})["totals"], {})

    def test_week_stats(self) -> None:
        self.add_interval(START - 86400, START - 86400 + 3600, "productive", "org.gnome.Ptyxis", day="2026-11-24")
        self.add_interval(START - 86400 * 3, START - 86400 * 3 + 2400, "distracting", "app.zen_browser.zen", "reddit.com", day="2026-11-22")
        self.run_for(60)
        week = self.daemon.stats_week({})
        days = week["days"]
        self.assertEqual([d["day"] for d in days][0], "2026-11-19")
        self.assertEqual(days[-1]["day"], "2026-11-25")
        self.assertTrue(days[-1]["today"])
        self.assertEqual(days[-2]["totals"]["productive"], 3600)
        sunday = next(d for d in days if d["day"] == "2026-11-22")
        self.assertEqual(sunday["weekday"], 6)
        self.assertGreater(sunday["budget"]["used_s"], sunday["budget"]["total_s"], "el domingo se pasó")
        self.assertEqual(week["top_apps"][0]["name"], "org.gnome.Ptyxis")
        self.assertIn("label", week["top_apps"][0])

    def test_timeline_blocks(self) -> None:
        rows = [
            {"start_ts": 0, "end_ts": 100, "category": "productive", "app": "a", "domain": None},
            {"start_ts": 130, "end_ts": 400, "category": "productive", "app": "b", "domain": None},
            {"start_ts": 400, "end_ts": 500, "category": "idle", "app": "(inactivo)", "domain": None},
            {"start_ts": 500, "end_ts": 520, "category": "distracting", "app": "z", "domain": "x.com"},
            {"start_ts": 520, "end_ts": 900, "category": "locked", "app": "(pantalla bloqueada)", "domain": None},
        ]
        blocks = timeline_blocks(rows)
        self.assertEqual(
            [(b["start"], b["end"], b["category"]) for b in blocks],
            [(0, 400, "productive"), (400, 500, "idle"), (500, 520, "distracting")],
            "lo inactivo se ve; la pantalla bloqueada es un hueco",
        )
        self.assertEqual(blocks[1]["top"], [], "lo inactivo no lleva apps")
        self.assertEqual(blocks[0]["seconds"], 370)
        self.assertEqual(blocks[0]["top"][0], "b", "lo que más tiempo ocupó, primero")

    def test_own_panel_is_never_blocked(self) -> None:
        self.paths.config_file.write_text(CONFIG + "profiles:\n  duro: {only_productive: true}\n", encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        self.daemon.action_start({"action": {"kind": "session_start", "session": {"profile": "duro", "rigidity": "none"}}})
        self.window.window = ZEN
        self.run_for(2, step=1)
        port = self.daemon.config.server.port
        self.assertIsNone(self.daemon.check_url({"url": f"http://127.0.0.1:{port}/panel/"})["block"])
        self.assertIsNotNone(self.daemon.check_url({"url": "http://127.0.0.1:8080/"})["block"], "otro puerto sí es una web")

    def test_block_add_applies_now_and_keeps_the_file(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("    - tiktok.com", "    - tiktok.com  # la peor"), encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        answer = self.daemon.block_add({"domain": "https://www.YouTube.com/watch"})
        self.assertTrue(answer["ok"], answer)
        self.assertIn("youtube.com", self.daemon.config.blocked_domains)
        text = self.paths.config_file.read_text(encoding="utf-8")
        self.assertIn("    - tiktok.com  # la peor\n    - youtube.com\n", text)
        tab = TabInfo(url="https://m.youtube.com/", domain="m.youtube.com", title="")
        block = self.daemon._block_for(self.daemon.classifier.classify(ZEN, tab))
        self.assertEqual(block["kind"], "prohibido", "ya bloquea, también los subdominios")  # type: ignore[index]
        self.assertTrue(self.daemon.block_add({"domain": "m.youtube.com"})["already"])
        self.assertFalse(self.daemon.block_add({"domain": "youtube"})["ok"])
        self.daemon.tick()
        self.assertIsNone(self.daemon._pending, "el archivo y lo aplicado coinciden: nada pendiente")

    def test_block_add_with_a_pending_relaxation(self) -> None:
        self.paths.config_file.write_text(CONFIG.replace("daily_minutes: 30", "daily_minutes: 90"), encoding="utf-8")
        self.daemon.request_reload()
        self.daemon.tick()
        self.assertIsNotNone(self.daemon._pending)
        self.assertTrue(self.daemon.block_add({"domain": "x.com"})["ok"])
        self.assertIn("x.com", self.daemon.config.blocked_domains, "lo que endurece, ya")
        self.assertEqual(self.daemon.config.budget.daily_minutes, 30, "lo que relaja sigue pendiente")
        self.daemon.tick()
        self.assertIsNotNone(self.daemon._pending)
        self.assertIn("x.com", self.daemon._pending.config.blocked_domains)  # type: ignore[union-attr]

    def test_config_save(self) -> None:
        bad = self.daemon.config_save({"text": "budget: [\n"})
        self.assertFalse(bad["ok"])
        self.assertTrue(bad["problems"])
        self.assertEqual(self.paths.config_file.read_text(encoding="utf-8"), CONFIG, "con errores no se toca el archivo")
        tighter = self.daemon.config_save({"text": CONFIG.replace("daily_minutes: 30", "daily_minutes: 20")})
        self.assertTrue(tighter["ok"])
        self.assertNotIn("pending", tighter)
        self.daemon.tick()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 20)
        looser = self.daemon.config_save({"text": CONFIG.replace("daily_minutes: 30", "daily_minutes: 60")})
        self.assertTrue(looser["pending"])
        self.daemon.tick()
        self.assertEqual(self.daemon.config.budget.daily_minutes, 20, "lo que relaja espera al desafío")
        info = self.daemon.config_info()
        self.assertTrue(info["pending"])
        self.assertTrue(info["file_differs"])
        self.assertEqual(info["rules"][0]["name"], "Terminal")
        self.assertEqual(oct(self.paths.config_file.stat().st_mode & 0o777), "0o600")

    def test_app_labels(self) -> None:
        self.assertEqual(app_label("(escritorio)"), "(escritorio)")
        self.assertEqual(app_label("zzz.no.existe"), "zzz.no.existe")
        self.assertIn("app_label", self.daemon.status()["activity"] or {"app_label": ""})


# -- el icono de la barra -------------------------------------------------------------------------
class TrayView(unittest.TestCase):
    STATUS = {
        "now": 1000.0,
        "activity": {"category": "distracting", "app": "app.zen_browser.zen", "domain": "reddit.com"},
        "budget": {"used_s": 1500, "total_s": 1800, "remaining_s": 300, "exhausted": False},
        "session": None,
    }

    def session(self, **phase: Any) -> dict[str, Any]:
        return {
            **self.STATUS,
            "session": {
                "name": "Tema 4",
                "mode": phase.pop("mode", "timer"),
                "elapsed_s": 600,
                "pauses_used": phase.pop("pauses_used", 0),
                "pause_until": phase.pop("pause_until", None),
                "phase": {"kind": "work", "number": 1, "total": 1, "left_s": 1872, **phase},
            },
        }

    def test_offline(self) -> None:
        view = tray_view(None)
        self.assertEqual(view.icon, "stayhard-off")
        self.assertIn("no responde", view.now)

    def test_no_session(self) -> None:
        view = tray_view(self.STATUS)
        self.assertEqual((view.icon, view.label), ("stayhard-distracting", ""))
        self.assertEqual(view.now, "Ahora: DISTRACCIÓN · reddit.com")
        self.assertIn("quedan 5 min", view.budget)
        self.assertFalse(view.has_session)

    def test_sessions(self) -> None:
        timer = tray_view(self.session())
        self.assertEqual((timer.icon, timer.label), ("stayhard-distracting-session", "31:12"))
        self.assertTrue(timer.can_pause and timer.can_extend and not timer.can_resume)
        paused = tray_view(self.session(kind="paused", pause_until=1240.0))
        self.assertEqual(paused.label, "PAUSA 04:00")
        self.assertTrue(paused.can_resume and not paused.can_pause)
        rest = tray_view(self.session(mode="pomodoro", kind="break", left_s=180))
        self.assertEqual(rest.label, "DESCANSO 03:00")
        self.assertFalse(rest.can_extend)
        watch = tray_view(self.session(mode="stopwatch", left_s=None))
        self.assertEqual(watch.label, "10:00")
        spent = tray_view(self.session(pauses_used=2), max_pauses=2)
        self.assertFalse(spent.can_pause)
        exhausted = dict(self.STATUS, budget={"used_s": 1900, "total_s": 1800, "remaining_s": 0, "exhausted": True})
        self.assertIn("AGOTADO", tray_view(exhausted).budget)
        fresh = dict(self.STATUS, budget={"used_s": 20, "total_s": 1800, "remaining_s": 1780, "exhausted": False})
        self.assertEqual(tray_view(fresh).budget, "Ocio: nada gastado de 30 min · quedan 29 min")
        named = dict(self.STATUS, activity={"category": "productive", "app": "org.gnome.Ptyxis", "app_label": "Terminal", "domain": None})
        self.assertEqual(tray_view(named).now, "Ahora: PRODUCTIVO · Terminal")

    def test_what_is_in_front_can_be_classified(self) -> None:
        web = tray_view(self.STATUS)
        self.assertEqual((web.target, web.target_label, web.category), (("domain", "reddit.com"), "reddit.com", "distracting"))
        app = tray_view(dict(self.STATUS, activity={"category": "neutral", "app": "org.gnome.Papers", "app_label": "Papers", "domain": None, "source": "window"}))
        self.assertEqual((app.target, app.target_label), (("app", "org.gnome.Papers"), "Papers"))
        for nothing in (
            {"category": "idle", "app": "(inactivo)"},
            {"category": "locked", "app": "(pantalla bloqueada)"},
            {"category": "neutral", "app": "app.zen_browser.zen", "domain": None, "source": "browser"},  # Zen sin web: no
        ):
            self.assertIsNone(tray_view(dict(self.STATUS, activity=nothing)).target, nothing)

    def test_finishing_is_free_giving_up_costs(self) -> None:
        def stop_of(**extra: Any) -> tuple[str, str]:
            status = self.session(mode=extra.pop("mode", "timer"))
            status["session"].update(extra)
            view = tray_view(status)
            return view.stop, view.stop_text

        self.assertEqual(stop_of(mode="stopwatch", min_s=300), ("free", "Terminar «Tema 4»"))
        self.assertEqual(stop_of(mode="stopwatch", min_s=1200)[0], "no")
        self.assertIn("faltan 10:00", stop_of(mode="stopwatch", min_s=1200)[1])
        self.assertEqual(stop_of(rigidity="challenge"), ("costs", "Rendirse… (te costará)"))
        self.assertEqual(stop_of(rigidity="locked")[0], "no")
        self.assertEqual(stop_of(rigidity="none")[0], "free")

    def test_unit(self) -> None:
        text = tray_unit_text(Path("/x/stayhard"), "/usr/bin/python3")
        self.assertIn("ExecStart=/usr/bin/python3 -m focus tray", text)
        self.assertIn("PartOf=graphical-session.target", text)
        self.assertIn("Restart=on-failure", text)
        self.assertNotIn("RefuseManualStop", text, "el icono sí se puede parar: no vigila nada")


if __name__ == "__main__":
    unittest.main()
