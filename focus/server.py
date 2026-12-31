"""API local del demonio en http://127.0.0.1:<puerto>. Solo es accesible desde tu equipo
y, si tienes Tailscale, desde tu móvil.

La usan la extensión de Zen (para contar qué pestaña tienes delante), la orden
`focus` (estado, parar, reiniciar…) y el panel web (/panel/). Defensas:
  - Solo escucha en 127.0.0.1: nada de fuera del equipo puede conectarse.
  - Cada petición debe llevar el token (~/.config/focus/token) en la cabecera
    «Authorization: Bearer …», salvo las del panel (abajo).
  - Comprueba la cabecera Host (contra el truco del «DNS rebinding») y rechaza
    peticiones hechas desde páginas web (cabecera Origin http/https).
  - El panel: `focus panel` (que tiene el token) pide un código de un solo uso
    que caduca en 2 minutos y abre /panel/login?code=…; el servidor lo cambia
    por una cookie HttpOnly y SameSite=Strict (ninguna otra web puede usarla).
    Con esa cookie, el panel solo puede usar una lista cerrada de rutas (nunca
    parar ni reiniciar el vigilante) y solo desde su propio origen.
  - El móvil entra por `tailscale serve`, que está en este equipo: hace falta la dirección
    de este equipo en tu red privada y tu cuenta (focus/tailnet.py). Puede lo mismo que
    el panel, ni con el token puede más.
"""

from __future__ import annotations

import gzip
import hmac
import json
import logging
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qsl

from . import panelzip, tailnet

log = logging.getLogger("focus.server")

MAX_BODY = 64 * 1024
# Las tareas pesan más: un guardado puede llevar notas largas y una importación, todo.
MAX_BODIES = {"/api/phone/sync": 8 * 1024 * 1024, "/api/tasks/save": 4 * 1024 * 1024, "/api/tasks/replace": 16 * 1024 * 1024}
Json = dict[str, Any]


class Api(Protocol):
    """Lo que el servidor necesita del demonio."""

    tasks: Any  # focus.tasks.TaskBook
    claude: Any  # focus.claude.ClaudeDesk
    phone: Any  # focus.phone.PhoneLink

    def handle_report(self, data: Json) -> Json: ...

    def check_url(self, data: Json) -> Json: ...

    def status(self) -> Json: ...

    def quit_start(self) -> Json: ...

    def quit_confirm(self, data: Json) -> tuple[int, Json]: ...

    def quit_cancel(self) -> Json: ...

    def restart(self) -> Json: ...

    def schedules_list(self) -> Json: ...

    def action_start(self, data: Json) -> Json: ...

    def action_step(self, data: Json) -> Json: ...

    def action_cancel(self, data: Json) -> Json: ...

    def session_info(self) -> Json: ...

    def classify_many(self, data: Json) -> Json: ...

    def prefs_info(self) -> Json: ...

    def prefs_save(self, data: Json) -> Json: ...

    def stats_extra(self, data: Json) -> Json: ...

    def stats_day(self, data: Json) -> Json: ...

    def stats_week(self, data: Json) -> Json: ...

    def config_info(self) -> Json: ...

    def config_save(self, data: Json) -> Json: ...

    def block_add(self, data: Json) -> Json: ...

    def block_list(self) -> Json: ...

    def settings_info(self) -> Json: ...

    def unclassified(self, data: Json) -> Json: ...

    def classify(self, data: Json) -> Json: ...

    def config_revert(self, data: Json) -> Json: ...

    def settings_save(self, data: Json) -> Json: ...


class _ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


Route = Callable[[Api, Json], tuple[int, Json]]

ROUTES: dict[tuple[str, str], Route] = {
    ("GET", "/api/status"): lambda api, body: (200, api.status()),
    ("POST", "/api/ext/report"): lambda api, body: (200, api.handle_report(body)),
    ("POST", "/api/ext/check"): lambda api, body: (200, api.check_url(body)),
    ("POST", "/api/quit/start"): lambda api, body: (200, api.quit_start()),
    ("POST", "/api/quit/confirm"): lambda api, body: api.quit_confirm(body),
    ("POST", "/api/quit/cancel"): lambda api, body: (200, api.quit_cancel()),
    ("POST", "/api/restart"): lambda api, body: (200, api.restart()),
    ("GET", "/api/schedules"): lambda api, body: (200, api.schedules_list()),
    ("POST", "/api/action/start"): lambda api, body: (200, api.action_start(body)),
    ("POST", "/api/action/step"): lambda api, body: (200, api.action_step(body)),
    ("POST", "/api/action/cancel"): lambda api, body: (200, api.action_cancel(body)),
    ("GET", "/api/session"): lambda api, body: (200, api.session_info()),
    ("GET", "/api/stats/day"): lambda api, body: (200, api.stats_day(body)),
    ("GET", "/api/stats/week"): lambda api, body: (200, api.stats_week(body)),
    ("GET", "/api/config"): lambda api, body: (200, api.config_info()),
    ("POST", "/api/config/save"): lambda api, body: (200, api.config_save(body)),
    ("POST", "/api/block/add"): lambda api, body: (200, api.block_add(body)),
    ("GET", "/api/block/list"): lambda api, body: (200, api.block_list()),
    ("GET", "/api/settings"): lambda api, body: (200, api.settings_info()),
    ("POST", "/api/settings/save"): lambda api, body: (200, api.settings_save(body)),
    ("GET", "/api/unclassified"): lambda api, body: (200, api.unclassified(body)),
    ("POST", "/api/classify"): lambda api, body: (200, api.classify(body)),
    ("POST", "/api/classify/many"): lambda api, body: (200, api.classify_many(body)),
    ("GET", "/api/prefs"): lambda api, body: (200, api.prefs_info()),
    ("POST", "/api/prefs"): lambda api, body: (200, api.prefs_save(body)),
    ("GET", "/api/stats/extra"): lambda api, body: (200, api.stats_extra(body)),
    ("POST", "/api/config/revert"): lambda api, body: (200, api.config_revert(body)),
    ("GET", "/api/tasks"): lambda api, body: (200, api.tasks.info()),
    ("POST", "/api/tasks/save"): lambda api, body: api.tasks.save(body),
    ("POST", "/api/tasks/replace"): lambda api, body: api.tasks.replace(body),
    ("GET", "/api/tasks/hours"): lambda api, body: (200, api.tasks.hours()),
    ("GET", "/api/tasks/copies"): lambda api, body: (200, api.tasks.copies()),
    ("GET", "/api/tasks/copy"): lambda api, body: api.tasks.copy(body),
    ("GET", "/api/claude"): lambda api, body: (200, api.claude.state()),
    ("POST", "/api/claude/start"): lambda api, body: api.claude.start(body),
    ("POST", "/api/claude/cancel"): lambda api, body: (200, api.claude.cancel()),
    ("POST", "/api/phone/sync"): lambda api, body: api.phone.sync(body),
}

# Lo que puede usar el panel con su cookie. Nunca: parar o reiniciar el vigilante,
# las rutas de la extensión ni pedir códigos nuevos.
PANEL_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/status"),
        ("GET", "/api/session"),
        ("GET", "/api/schedules"),
        ("GET", "/api/stats/day"),
        ("GET", "/api/stats/week"),
        ("GET", "/api/config"),
        ("GET", "/api/block/list"),
        ("GET", "/api/settings"),
        ("POST", "/api/settings/save"),
        ("POST", "/api/config/save"),
        ("POST", "/api/block/add"),
        ("GET", "/api/unclassified"),
        ("POST", "/api/classify"),
        ("POST", "/api/classify/many"),
        ("GET", "/api/prefs"),
        ("POST", "/api/prefs"),
        ("GET", "/api/stats/extra"),
        ("POST", "/api/config/revert"),
        ("POST", "/api/action/start"),
        ("POST", "/api/action/step"),
        ("POST", "/api/action/cancel"),
        ("GET", "/api/tasks"),
        ("POST", "/api/tasks/save"),
        ("POST", "/api/tasks/replace"),
        ("GET", "/api/tasks/hours"),
        ("GET", "/api/tasks/copies"),
        ("GET", "/api/tasks/copy"),
        ("GET", "/api/claude"),
        ("POST", "/api/claude/start"),
        ("POST", "/api/claude/cancel"),
    }
)

# Y lo que es solo de la app del móvil: contar su uso y recibir qué bloquear.
PHONE_ROUTES: frozenset[tuple[str, str]] = frozenset({("POST", "/api/phone/sync")})

PANEL_COOKIE = "stayhard_panel"
# La app del móvil, para descargarla desde el propio móvil. La crea android/build.sh fuera del
# repositorio, porque lleva dentro la dirección de este ordenador.
APK_NAME = "stayhard.apk"
# Las pestañas y las secciones de dentro (la tabla TABS de panel.js): lo que admite `&to=` al abrir el panel.
PANEL_SECTIONS = (
    "hoy", "tareas", "tablero", "proyectos", "inbox", "next", "waiting", "someday", "notas", "calendario", "habitos",
    "tiempo", "dia", "semana", "sesiones", "review", "reglas", "horarios", "claude", "ajustes", "limites", "config", "datos",
)
PANEL_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json",
}
# Archivos del panel, también en subcarpetas. Sin puntos en las carpetas no hay `..` ni ocultos posibles.
PANEL_FILE = re.compile(r"\A[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.(?:html|css|js|svg|png|webmanifest)\Z")
# El panel solo carga cosas suyas: ni scripts de fuera, ni marcos, ni formularios a otros sitios.
PANEL_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class PanelAuth:
    """Códigos de un solo uso para entrar al panel y las cookies que dan a cambio."""

    CODE_TTL = 120.0
    SESSION_TTL = 12 * 3600.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._codes: dict[str, float] = {}
        self._sessions: dict[str, float] = {}
        self._lock = threading.Lock()

    def new_code(self) -> str:
        code = secrets.token_urlsafe(24)
        now = self._clock()
        with self._lock:
            self._codes = {c: t for c, t in self._codes.items() if t > now}
            self._codes[code] = now + self.CODE_TTL
        return code

    def redeem(self, code: str) -> str | None:
        """Cambia un código válido por una sesión. Cada código vale una sola vez."""
        now = self._clock()
        with self._lock:
            expires = None
            for known in list(self._codes):
                if hmac.compare_digest(known.encode(), code.encode()):
                    expires = self._codes.pop(known)
            if expires is None or expires <= now:
                return None
            session = secrets.token_urlsafe(32)
            self._sessions = {s: t for s, t in self._sessions.items() if t > now}
            self._sessions[session] = now + self.SESSION_TTL
            return session

    def valid(self, session: str) -> bool:
        now = self._clock()
        with self._lock:
            return any(
                hmac.compare_digest(known.encode(), session.encode()) and expires > now
                for known, expires in self._sessions.items()
            )


class _Handler(BaseHTTPRequestHandler):
    server: ApiServer
    protocol_version = "HTTP/1.1"
    server_version = "STAYHARD"
    sys_version = ""
    timeout = 10

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 (nombre impuesto por http.server)
        log.debug("%s %s", self.address_string(), format % args)

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_OPTIONS(self) -> None:  # noqa: N802
        # Sin cabeceras CORS: una página web no puede preparar peticiones con el token.
        self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "método no permitido"})

    # -- comprobaciones ------------------------------------------------------
    def _own_origins(self, phone: bool) -> tuple[str, ...]:
        if phone:
            return (f"https://{self.headers['Host']}",)
        port = self.server.port
        return f"http://127.0.0.1:{port}", f"http://localhost:{port}"

    def _check_host(self) -> bool:
        """Devuelve si la petición viene del móvil (por Tailscale y con la cuenta del dueño)."""
        port = self.server.port
        host = self.headers.get("Host", "")
        if host in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        owner = self.server.tailnet() if host.endswith(".ts.net") else None
        if owner is None or host != owner[0]:
            raise _ApiError(HTTPStatus.FORBIDDEN, "cabecera Host no permitida")
        if self.headers.get("Tailscale-User-Login") != owner[1]:
            raise _ApiError(HTTPStatus.FORBIDDEN, "esta cuenta de Tailscale no es la del dueño del ordenador")
        return True

    def _check_origin(self) -> None:
        origin = self.headers.get("Origin")
        if origin and not origin.startswith("moz-extension://"):
            raise _ApiError(HTTPStatus.FORBIDDEN, "las páginas web no pueden usar esta API")

    def _has_token(self) -> bool:
        sent = self.headers.get("Authorization", "").encode()
        expected = f"Bearer {self.server.token}".encode()
        return hmac.compare_digest(sent, expected)

    def _check_token(self) -> None:
        if not self._has_token():
            raise _ApiError(HTTPStatus.UNAUTHORIZED, "token incorrecto o ausente")

    def _panel_session(self) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        try:
            cookie = SimpleCookie(raw)
        except CookieError:
            return None
        morsel = cookie.get(PANEL_COOKIE)
        if morsel is None or not self.server.panel.valid(morsel.value):
            return None
        return morsel.value

    def _check_panel_request(self, method: str, phone: bool) -> None:
        """Una petición del panel: solo desde su propio origen (nunca desde otra web)."""
        origin = self.headers.get("Origin")
        own = self._own_origins(phone)
        if method == "POST" and origin not in own:
            raise _ApiError(HTTPStatus.FORBIDDEN, "el panel solo acepta peticiones de sí mismo")
        if origin is not None and origin not in own:
            raise _ApiError(HTTPStatus.FORBIDDEN, "el panel solo acepta peticiones de sí mismo")
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            raise _ApiError(HTTPStatus.FORBIDDEN, "el panel solo acepta peticiones de sí mismo")

    def _read_json(self) -> Json:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise _ApiError(HTTPStatus.BAD_REQUEST, "Content-Length no válido") from exc
        if length > MAX_BODIES.get(self.path.partition("?")[0], MAX_BODY):
            raise _ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "petición demasiado grande")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _ApiError(HTTPStatus.BAD_REQUEST, "el cuerpo no es JSON válido") from exc
        if not isinstance(data, dict):
            raise _ApiError(HTTPStatus.BAD_REQUEST, "el cuerpo debe ser un objeto JSON")
        return data

    # -- respuesta -------------------------------------------------------------
    def _dispatch(self, method: str) -> None:
        path, _, query = self.path.partition("?")
        if (method, path) == ("GET", "/"):  # en el móvil la dirección se escribe a mano
            self._redirect("/panel/")
            return
        if path == "/panel" or path.startswith("/panel/"):
            self._panel(method, path, query)
            return
        try:
            phone = self._check_host()
            if phone:
                if (method, path) not in PANEL_ROUTES | PHONE_ROUTES:
                    raise _ApiError(HTTPStatus.FORBIDDEN, "eso solo se puede desde el ordenador")
                self._check_panel_request(method, phone)
            elif self._has_token():
                self._check_origin()
            elif self._panel_session() is not None and (method, path) in PANEL_ROUTES:
                self._check_panel_request(method, phone)
            else:
                self._check_origin()
                self._check_token()
            if (method, path) == ("POST", "/api/panel/code"):
                self._read_json()
                code = self.server.panel.new_code()
                url = f"http://127.0.0.1:{self.server.port}/panel/login?code={code}"
                status, payload = HTTPStatus.OK, {"ok": True, "code": code, "url": url}
                self._send_json(status, payload)
                return
            route = ROUTES.get((method, path))
            if route is None:
                raise _ApiError(HTTPStatus.NOT_FOUND, f"no existe {method} {path}")
            body = self._read_json() if method == "POST" else dict(parse_qsl(query))
            status, payload = route(self.server.api, body)
        except _ApiError as exc:
            status, payload = exc.status, {"ok": False, "error": exc.message}
            # Puede quedar cuerpo sin leer en la conexión: se cierra para no confundirlo
            # con la siguiente petición.
            self.close_connection = True
        except Exception:  # un fallo en una petición no debe tumbar el demonio
            log.exception("Error atendiendo %s %s", method, self.path)
            status, payload = HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "error interno"}
            self.close_connection = True
        self._send_json(status, payload)

    # -- el panel web ---------------------------------------------------------------
    def _panel(self, method: str, path: str, query: str) -> None:
        try:
            phone = self._check_host()
        except _ApiError as exc:
            self._send_page(exc.status, _message_page("No permitido", exc.message))
            return
        if method != "GET":
            self._send_page(HTTPStatus.METHOD_NOT_ALLOWED, _message_page("No permitido", "método no permitido"))
            return
        if path == "/panel/login":
            params = dict(parse_qsl(query))
            code = params.get("code", "")
            section = params.get("to", "")
            session = self.server.panel.redeem(code) if code else None
            if session is None:
                self._send_page(
                    HTTPStatus.FORBIDDEN,
                    _message_page(
                        "Este enlace ya no vale",
                        "Cada enlace del panel sirve una sola vez y caduca en 2 minutos. "
                        "Ábrelo otra vez desde el icono de STAY HARD o con: python3 -m focus panel",
                    ),
                )
                return
            self._redirect(
                "/panel/" + (f"#{section}" if section in PANEL_SECTIONS else ""),
                f"{PANEL_COOKIE}={session}; HttpOnly; SameSite=Strict; Path=/; Max-Age={int(PanelAuth.SESSION_TTL)}",
            )
            return
        if not phone and self._panel_session() is None:
            self._send_page(
                HTTPStatus.UNAUTHORIZED,
                _message_page(
                    "Abre el panel desde STAY HARD",
                    "Por seguridad, el panel se abre desde el icono de STAY HARD o con: python3 -m focus panel",
                ),
            )
            return
        name = path[len("/panel/"):] if path.startswith("/panel/") else ""
        name = name or "index.html"
        panel_dir = self.server.panel_dir
        apk = self.server.apk
        if name == APK_NAME and apk is not None and apk.is_file():
            self._send_bytes(HTTPStatus.OK, apk.read_bytes(), "application/vnd.android.package-archive")
            return
        if name == panelzip.NAME and panel_dir is not None:
            self._send_bytes(HTTPStatus.OK, panelzip.pack(panel_dir, PANEL_CSP), "application/zip")
            return
        if panel_dir is None or not PANEL_FILE.match(name):
            self._send_page(HTTPStatus.NOT_FOUND, _message_page("No existe", f"no hay nada en {path}"))
            return
        file = panel_dir / name
        try:
            body = file.read_bytes()
        except OSError:
            self._send_page(HTTPStatus.NOT_FOUND, _message_page("No existe", f"no hay nada en {path}"))
            return
        self._send_bytes(HTTPStatus.OK, body, PANEL_TYPES[file.suffix])

    def _redirect(self, to: str, cookie: str | None = None) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", to)
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_page(self, status: int, html: str) -> None:
        # Los avisos llevan estilos en línea y ningún script.
        csp = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        self._send_bytes(status, html.encode("utf-8"), PANEL_TYPES[".html"], csp)

    def _send_bytes(self, status: int, body: bytes, content_type: str, csp: str = PANEL_CSP) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Json) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8", "replace")  # medio emoji suelto no tumba la respuesta
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if len(body) > 8192 and "gzip" in self.headers.get("Accept-Encoding", ""):  # al móvil le llega con sus datos
            body = gzip.compress(body, 5)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


class ApiServer(ThreadingHTTPServer):
    """Servidor HTTP en un hilo aparte. `port=0` elige uno libre (para los tests)."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, token: str, api: Api, panel_dir: Path | None = None, apk: Path | None = None) -> None:
        self.token = token
        self.api = api
        self.panel_dir = panel_dir
        self.apk = apk
        self.panel = PanelAuth()
        self.tailnet = tailnet.owner
        super().__init__(("127.0.0.1", port), _Handler)
        self.port = int(self.server_address[1])
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.serve_forever, name="focus-api", daemon=True)
        self._thread.start()

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Si el otro lado cuelga a mitad (p. ej. Zen se cierra), no es un error nuestro.
        error = sys.exc_info()[1]
        if isinstance(error, (BrokenPipeError, ConnectionResetError, TimeoutError)):
            log.debug("Conexión cortada por %s: %s", client_address, error)
        else:
            log.exception("Error en la conexión con %s", client_address)

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def _message_page(title: str, text: str) -> str:
    """Una página mínima (sin scripts) para los avisos del panel."""
    from html import escape

    return (
        "<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
        f"<title>STAY HARD · {escape(title)}</title></head>"
        "<body style=\"margin:0;min-height:100vh;display:grid;place-items:center;background:#070708;"
        "color:#f4f4f4;font-family:Ubuntu,system-ui,sans-serif\">"
        "<main style=\"max-width:560px;padding:32px;border-top:8px solid #e10600;background:#111113\">"
        "<p style=\"margin:0 0 8px;font-weight:900;font-size:40px\">STAY <span style=\"color:#e10600\">HARD</span></p>"
        f"<h1 style=\"margin:0 0 12px;font-size:22px\">{escape(title)}</h1>"
        f"<p style=\"margin:0;line-height:1.5;color:#c3c2b7\">{escape(text)}</p></main></body></html>"
    )
