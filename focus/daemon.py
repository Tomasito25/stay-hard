"""El demonio: cada segundo mira qué tienes delante, lo clasifica y lo apunta en SQLite.

Es la única fuente de verdad del estado. Corre como servicio de systemd
(focus-daemon.service): arranca al entrar en la sesión y, si se cae o lo matan,
systemd lo vuelve a levantar. También se puede arrancar a mano
(`python3 -m focus daemon -v`) para pruebas.

Además atiende una API local (focus/server.py) para:
  - la extensión de Zen, que cuenta qué pestaña tienes delante y pregunta si
    tiene que bloquear una web;
  - `focus status`, `focus quit` y `focus restart`.

Presupuesto (fase 3): lleva la cuenta de la distracción del día, avisa al 50,
80 y 100 % y, al agotarse, bloquea webs (lo hace la extensión) y apps
(minimizándolas o cerrándolas con la extensión de GNOME). La lista prohibida
(`blocked:`) se bloquea siempre.

Cómo se para:
  - SIGTERM, SIGINT y SIGHUP lo cierran guardando todo (código 0). Bajo
    systemd eso NO basta: el servicio tiene Restart=always y vuelve a arrancar.
  - La única parada «de verdad» es `focus quit`: exige esperar
    general.quit_wait_minutes y escribir una frase. Entonces sale con el código
    75, que systemd tiene configurado para no reiniciar.
  - SIGUSR1 fuerza a releer config.yaml (aunque ya se relee solo al guardarlo).
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import functools
import logging
import os
import secrets
import signal
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from . import __version__
from . import budget as budget_rules
from .actions import ActionError, ActionRunner, Requirement
from .auth import ensure_token
from .backends import BackendUnavailable, IdleBackend, WindowBackend, create_backends, create_extension_control
from .sdnotify import notify as sd_notify
from .blocklist import BlockError, add_blocked_domain, covered_by, normalize_domain
from .budget import BudgetState
from .challenges import load_texts
from . import classify as classify_edit
from .claude import ClaudeDesk
from .classifier import BLOCKED_RULE, DEFAULT_RULE, Classifier, match_app, match_domain
from .config import (
    Config,
    ConfigError,
    ConfigWatcher,
    describe_changes,
    ensure_config_file,
    example_config_text,
    parse_config,
    sha256_text,
)
from .models import LABELS, Activity, Category, TabInfo, WindowInfo
from .relax import Relax
from .relax import relaxations as relax_items
from .schedules import Schedule, ScheduleError, blocks_app, parse_clock, parse_days, schedule_reductions, with_changes
from . import settings as settings_menu
from .sessions import FocusSession, SessionError, build_session, session_row_json, session_summary_text
from .notify import Notifier, notify
from . import prefs as prefs_rules
from .sound import Player
from .sound import play as play_sound
from . import suggest as suggestions
from .paths import Paths
from .phone import PhoneLink
from .server import APK_NAME, ApiServer
from .store import Store
from .tasks import TaskBook
from .timeutil import day_bounds, day_key, format_duration, next_day_boundary, resolve_tz
from .tracker import Segment, Tracker

log = logging.getLogger("focus.daemon")

FLUSH_EVERY = 15.0  # segundos entre escrituras del tramo abierto (como mucho se pierden 15 s si se cae)
BROWSER_STALE_AFTER = 45.0  # sin noticias de la extensión en este tiempo, sus datos ya no valen
WATCHDOG_EVERY = 5.0  # «sigo vivo» a systemd (WatchdogSec=30 en la unidad)
GUARD_EVERY = 10.0  # cada cuánto se repasa la extensión de GNOME
SERVICE_CHECK_EVERY = 60.0  # cada cuánto se repasa la unidad de systemd
GNOME_LOCK_AFTER = 60.0  # sin extensión de GNOME durante algo locked: bloquear la pantalla pasado esto
GNOME_LOCK_EVERY = 300.0
UNWATCHED_WARN, UNWATCHED_MINIMIZE, UNWATCHED_CLOSE = 20.0, 60.0, 120.0  # Zen sin extensión en algo estricto
GUARD_NOTIFY_EVERY = 600.0
REMIND_EVERY = 30.0  # cada cuánto se miran los avisos de tareas y hábitos
QUIT_EXIT_CODE = 75  # systemd no reinicia con este código (RestartPreventExitStatus=75)
QUIT_PHRASE = "HOY ELIJO SER BLANDO"
QUIT_CONFIRM_WINDOW = 120.0  # segundos para escribir la frase cuando acaba la espera
APP_ACTION_COOLDOWN = 3.0  # no actuar sobre la misma app más de una vez cada 3 s
APP_ESCALATE_AFTER = 3  # si en un minuto vuelve 3 veces, se cierra en vez de minimizar
APP_ESCALATE_WINDOW = 60.0
APP_NOTIFY_EVERY = 600.0  # avisar de una app bloqueada como mucho cada 10 min
LOCK_SCREEN_AFTER = 30.0  # con lock_screen: segundos seguidos en una distracción con el presupuesto agotado
WEB_BLOCK_LOG_EVERY = 30.0  # registrar la misma web bloqueada como mucho cada 30 s
RECHECK_WHEN_LEFT = 120.0  # si quedan menos de 2 min, la extensión vuelve a preguntar antes
# Lo que relaja DURO (sacar algo de distracción o de la lista prohibida, bajar la fricción)
# espera esto antes de poder aplicarse, y luego cuesta el desafío fijo de la cuarentena.
QUARANTINE_S = 3 * 24 * 3600.0
_MAX_URL = 4096
_MAX_TITLE = 1000

Json = dict[str, Any]


class Clock(Protocol):
    def time(self) -> float: ...

    def monotonic(self) -> float: ...


class SystemClock:
    def time(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()


def daemon_running(paths: Paths) -> bool:
    """¿Hay ya un demonio en marcha? (mira si alguien tiene cogido el archivo de bloqueo)."""
    try:
        fd = os.open(paths.lock_file, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def parse_tab(data: Any) -> TabInfo | None:
    """La pestaña que manda la extensión. Se guarda el dominio sin «www.»."""
    if not isinstance(data, dict):
        return None
    url = str(data.get("url") or "")[:_MAX_URL]
    title = str(data.get("title") or "")[:_MAX_TITLE]
    domain = ""
    try:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname:
            domain = parts.hostname.lower().rstrip(".")
    except ValueError:
        pass
    if domain.startswith("www."):
        domain = domain[4:]
    muted = bool(data.get("muted"))
    return TabInfo(url=url, domain=domain, title=title, audible=bool(data.get("audible")) and not muted)


PANEL_DIR = Path(__file__).resolve().parent / "panel"


@functools.lru_cache(maxsize=1)
def _desktop_app_info() -> Any:
    """GioUnix.DesktopAppInfo (GLib nuevo) o Gio.DesktopAppInfo (el de siempre)."""
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            import gi

            gi.require_version("GioUnix", "2.0")
            from gi.repository import GioUnix

            return GioUnix.DesktopAppInfo
        except (ImportError, ValueError, AttributeError):
            try:
                from gi.repository import Gio

                return Gio.DesktopAppInfo
            except ImportError:
                return None


@functools.lru_cache(maxsize=512)
def app_label(app: str) -> str:
    """El nombre de la app como sale en el menú de Ubuntu (org.gnome.Ptyxis → «Terminal»).

    Se busca su archivo .desktop (también el de los snaps, «code_code.desktop»). Si
    no hay, se queda el nombre técnico.
    """
    if not app or app.startswith("("):
        return app
    desktop_app_info = _desktop_app_info()
    if desktop_app_info is None:  # pragma: no cover - sin PyGObject
        return app
    for candidate in dict.fromkeys((app, app.lower(), f"{app}_{app}")):
        try:
            info = desktop_app_info.new(f"{candidate}.desktop")
        except TypeError:
            info = None
        if info is not None and info.get_name():
            return str(info.get_name())
    return app
COUNTED = ("productive", "neutral", "distracting", "blocked")
TIMELINE = (*COUNTED, "idle")  # lo inactivo se ve en la tira; apagado y pantalla bloqueada, no


def timeline_blocks(rows: list[dict[str, Any]], gap: float = 60.0, name_of: Callable[[str], str] = app_label) -> list[Json]:
    """La tira del día: tramos seguidos de la misma categoría, juntos (huecos de menos de `gap` s).

    Cada bloque lleva lo que más tiempo ocupó en él (la web o la app), para el detalle al pasar el ratón.
    Lo que no cuenta como uso (inactivo, pantalla bloqueada) queda como hueco.
    """
    blocks: list[Json] = []
    shares: list[dict[str, float]] = []
    for row in sorted(rows, key=lambda r: r["start_ts"]):
        if row["category"] not in TIMELINE or row["end_ts"] <= row["start_ts"]:
            continue
        label = row.get("domain") or row.get("app") or "?"
        seconds = row["end_ts"] - row["start_ts"]
        last = blocks[-1] if blocks else None
        if last is not None and last["category"] == row["category"] and row["start_ts"] - last["end"] < gap:
            last["end"] = max(last["end"], row["end_ts"])
            last["seconds"] += seconds
            shares[-1][label] = shares[-1].get(label, 0.0) + seconds
            continue
        blocks.append({"start": row["start_ts"], "end": row["end_ts"], "category": row["category"], "seconds": seconds})
        shares.append({label: seconds})
    for block, share in zip(blocks, shares, strict=True):
        block["seconds"] = round(block["seconds"])
        names = [] if block["category"] == "idle" else sorted(share.items(), key=lambda item: -item[1])[:3]
        block["top"] = [name_of(name) for name, _ in names]
    return blocks


def _only_blocked_domain_added(old: Config, new: Config, domain: str) -> bool:
    """¿La única diferencia es `domain` al final de blocked.domains?"""
    if new.blocked_domains != (*old.blocked_domains, domain):
        return False
    blank = {"text": "", "sha256": "", "warnings": (), "blocked_domains": ()}
    return dataclasses.replace(old, **blank) == dataclasses.replace(new, **blank)


@dataclass(frozen=True)
class BrowserReport:
    received_mono: float
    received_wall: float
    focused: bool  # ¿tiene Zen el foco según el propio navegador?
    tab: TabInfo | None
    ext_version: str
    activity: Activity | None  # cómo se clasificó esa pestaña al recibirla
    private_ok: bool | None = None  # ¿la extensión ve las ventanas privadas? (None: versión que no lo dice)


@dataclass(frozen=True)
class Policy:
    """Lo que bloquean los horarios activos (fase 4) juntos."""

    sources: tuple[str, ...] = ()  # «el horario «Estudio»», «tu sesión «Focus»»…
    until: float | None = None  # cuándo acaba el último activo
    locked: tuple[str, ...] = ()  # los que tienen rigidez locked
    locked_until: float | None = None
    session: bool = False  # ¿hay una sesión de focus entre las fuentes?
    strict: tuple[str, ...] = ()  # los activos con rigidez challenge o locked (fase 7: vigilar la vigilancia)
    block_categories: frozenset[Category] = field(default_factory=frozenset)
    block_domains: tuple[str, ...] = ()
    block_apps: tuple[str, ...] = ()
    budget_zero: bool = False
    only_productive: bool = False


@dataclass(frozen=True)
class PendingConfig:
    """Un config.yaml nuevo que relaja algo: espera a que se supere la fricción.

    Lo que relaja duro va además en cuarentena: cada cosa con la hora desde la que
    se pidió (`since`), que no se reinicia por tocar otras partes del archivo."""

    config: Config
    relaxations: tuple[str, ...]
    hard: tuple[str, ...] = ()
    since: tuple[tuple[str, float], ...] = ()

    @property
    def ready_at(self) -> float | None:
        """Cuándo acaba la cuarentena (la de lo último que se pidió). None: no hay nada duro."""
        return max(t for _, t in self.since) + QUARANTINE_S if self.since else None

    def public(self, now: float) -> Json:
        ready = self.ready_at
        since = dict(self.since)
        return {
            "relaxations": list(self.relaxations),
            "hard": list(self.hard),
            "items": [
                {"text": t, "hard": t in since, "ready_at": since[t] + QUARANTINE_S if t in since else None}
                for t in self.relaxations
            ],
            "ready_at": ready,
            "wait_s": max(0.0, ready - now) if ready is not None else 0.0,
            "quarantine_s": QUARANTINE_S,
        }


@dataclass(frozen=True)
class QuitRequest:
    id: str
    ready_mono: float  # desde cuándo se puede confirmar
    expires_mono: float  # hasta cuándo


class Daemon:
    def __init__(
        self,
        paths: Paths,
        *,
        window_backend: WindowBackend | None = None,
        idle_backend: IdleBackend | None = None,
        clock: Clock | None = None,
        notifier: Notifier | None = None,
        player: Player | None = None,
        serve: bool = True,
        server_port: int | None = None,
        extension_control: Any = None,
        gnome_extensions_dir: Path | None = None,
        guard: bool | None = None,
    ) -> None:
        self.paths = paths
        self.window_backend = window_backend
        self.idle_backend = idle_backend
        self.extension_control = extension_control  # mira y arregla la extensión de GNOME (fase 7)
        # Vigilar la vigilancia solo en el servicio de verdad (la unidad pone FOCUS_SERVICE=1). Un
        # vigilante de prueba no debe tocar systemd, la extensión de GNOME ni el Zen de nadie.
        self.guard = os.environ.get("FOCUS_SERVICE") == "1" if guard is None else guard
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.gnome_extensions_dir = gnome_extensions_dir or data_home / "gnome-shell" / "extensions"
        self.clock: Clock = clock or SystemClock()
        self.notifier: Notifier = notifier or notify
        self.player: Player = player or play_sound
        self._prefs_cache: dict[str, Any] | None = None
        self.serve = serve
        self.server_port = server_port  # None = el de config.yaml; 0 = uno libre (tests)
        self.store: Store | None = None
        self.server: ApiServer | None = None
        self.config = Config()
        self.classifier = self.config.classifier()
        self._tz = resolve_tz("auto")
        self.tracker = Tracker(self._day_of, self._next_boundary)
        self._watcher: ConfigWatcher | None = None
        self._stop = threading.Event()
        self._reload_requested = False
        self._last_flush = 0.0
        self._last_rejected_sha: str | None = None
        self._active_warnings: set[str] = set()
        self._started_wall = 0.0
        self._exit_code = 0
        # Lo que sigue lo comparten el bucle principal y los hilos de la API.
        self._lock = threading.RLock()
        self._last_activity: Activity | None = None
        self._last_activity_since = 0.0
        self._last_idle_ms: int | None = None
        self._last_browser_window: WindowInfo | None = None
        self._browser: BrowserReport | None = None
        self._quit: QuitRequest | None = None
        self._pending_events: list[tuple[float, str, Json | None]] = []
        self._last_window: WindowInfo | None = None
        self._remembered_key: str | None = None  # la última app cuyos nombres se guardaron (apps_seen)
        self._budget: BudgetState | None = None
        self._web_block_logged: dict[str, float] = {}
        # Solo los usa el bucle principal:
        self._budget_warned: dict[str, set[int]] = {}
        self._app_actions: dict[str, list[float]] = {}
        self._app_notified: dict[str, float] = {}
        self._distracting_since: float | None = None
        # Fase 4: horarios, fricción y cambios pendientes.
        self._schedules: list[Schedule] = []
        self._policy = Policy()
        self._active_schedules: dict[int, str] = {}
        self._pending: PendingConfig | None = None
        self._texts: list[str] | None = None
        self.actions = ActionRunner(self)
        # Fase 5: sesión de focus en curso.
        self._session: FocusSession | None = None
        self._session_phase: tuple[str, int] | None = None
        self._ended_sessions: list[FocusSession] = []  # terminadas: el bucle les hace el resumen
        self._away_since: float | None = None  # desde cuándo estás inactivo o con la pantalla bloqueada
        self._away_alerted = False  # ya se avisó «¿Sigues ahí?» en este rato fuera
        # Fase 7: vigilar la vigilancia.
        self._guard_next = 0.0  # siguiente repaso de la extensión de GNOME y del servicio (monotónico)
        self._service_next = 0.0
        self._gnome_down_since: float | None = None
        self._gnome_lock_last: float | None = None
        self._guard_notified: dict[str, float] = {}
        self._unwatched_s = 0.0  # Zen delante y sin la extensión, durante algo estricto
        self._unwatched_last: float | None = None
        self._unwatched_stage = 0
        self._unwatched_closed: float | None = None
        self._watchdog_last = 0.0
        self.tasks = TaskBook(self)
        self.claude = ClaudeDesk(self)
        self.phone = PhoneLink(self)
        self._remind_next = 0.0
        self._config_lock = threading.Lock()  # quien escribe config.yaml (panel, block add) frente a la recarga

    # -- días ---------------------------------------------------------------
    def _day_of(self, ts: float) -> str:
        return day_key(ts, self._tz, self.config.general.day_starts_at)

    def _next_boundary(self, ts: float) -> float:
        return next_day_boundary(ts, self._tz, self.config.general.day_starts_at)

    # -- arranque y parada ----------------------------------------------------
    def run(self) -> int:
        """Arranca y da vueltas hasta que lo paren. Devuelve el código de salida."""
        # Lo primero: si lo matan mientras arranca, que se cierre en orden y quede registrado.
        self._install_signal_handlers()
        self.paths.ensure()
        lock_fd = self._acquire_lock()
        if lock_fd is None:
            log.error("Ya hay un demonio de STAY HARD en marcha (bloqueo: %s).", self.paths.lock_file)
            return 1
        try:
            try:
                self.start()
            except BackendUnavailable as exc:
                log.error("No puedo arrancar: %s", exc)
                return 1
            log.info("STAY HARD %s en marcha.", __version__)
            sd_notify("READY=1\nSTATUS=Vigilando")
            self._loop()
            return self._exit_code
        finally:
            self.shutdown()
            os.close(lock_fd)

    def start(self) -> None:
        self.paths.ensure()
        created = ensure_config_file(self.paths)
        self.store = Store(self.paths.db_file)
        now = self.clock.time()
        self._started_wall = now
        if created:
            log.info("Creado %s a partir del ejemplo.", self.paths.config_file)
        self.phone.load(self.store)
        self._schedules = self.store.schedules()
        self._session = self.store.active_session()
        self._apply_config(self._initial_config(now))
        self._watcher = ConfigWatcher(self.paths.config_file)
        if self.window_backend is None or self.idle_backend is None:
            self.window_backend, self.idle_backend = create_backends(self.config.general.backend)
            if self.extension_control is None:
                self.extension_control = create_extension_control(self.config.general.backend)
        last = self.store.recent_events(1)
        if last and last[0]["kind"] != "daemon_stop":
            # La vez anterior no se cerró bien: lo mataron (kill -9), se colgó o se fue la luz.
            self.store.log_event(now, "parada_brusca", {"ultimo_evento": last[0]["kind"], "ts": last[0]["ts"]})
            log.warning("La vez anterior el demonio no se cerró bien (¿lo mataron?). Queda registrado.")
        self.store.log_event(
            now,
            "daemon_start",
            {
                "version": __version__,
                "backend": self.window_backend.name,
                "pid": os.getpid(),
                "systemd": bool(os.environ.get("INVOCATION_ID")),
            },
        )
        if self.serve:
            self._start_server()

    def _start_server(self) -> None:
        port = self.config.server.port if self.server_port is None else self.server_port
        try:
            server = ApiServer(port, ensure_token(self.paths), self, PANEL_DIR, self.paths.data_dir / APK_NAME)
        except OSError as exc:
            self._warn("api", f"no puedo abrir la API en 127.0.0.1:{port} ({exc}); la extensión de Zen no conectará", True)
            return
        self._clear_warning("api")
        server.start()
        self.server = server
        log.info("API local en http://127.0.0.1:%s", server.port)

    def stop(self) -> None:
        self._stop.set()

    def request_reload(self) -> None:
        self._reload_requested = True

    def shutdown(self) -> None:
        self.claude.cancel()
        if self.server is not None:
            self.server.stop()
            self.server = None
        if self.store is None:
            return
        result = self.tracker.finish(self.clock.time(), self.clock.monotonic())
        for seg in result.closed:
            self._save(seg)
        self._flush_events()
        self.store.log_event(self.clock.time(), "daemon_stop", {"codigo": self._exit_code})
        self.store.close()
        self.store = None
        log.info("Demonio parado. Lo hecho está guardado.")

    def _acquire_lock(self) -> int | None:
        fd = os.open(self.paths.lock_file, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        return fd

    def _install_signal_handlers(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, lambda *_: self.stop())
        signal.signal(signal.SIGUSR1, lambda *_: self.request_reload())

    def _loop(self) -> None:
        next_tick = time.monotonic()
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # un fallo puntual no debe tumbar el demonio
                log.exception("Error en un ciclo; sigo.")
            now = time.monotonic()
            if now - self._watchdog_last >= WATCHDOG_EVERY:
                self._watchdog_last = now
                sd_notify("WATCHDOG=1")  # «sigo vivo»: si deja de llegar, systemd me reinicia
            next_tick += self.config.general.tick_seconds
            delay = next_tick - time.monotonic()
            if delay < 0:  # vamos con retraso (equipo cargado): no se intenta recuperar
                next_tick = time.monotonic()
                delay = 0
            self._stop.wait(delay)

    # -- configuración --------------------------------------------------------
    def _initial_config(self, now: float) -> Config:
        assert self.store is not None
        previous_text = self.store.last_applied_config()
        try:
            text = self.paths.config_file.read_text(encoding="utf-8")
            config = parse_config(text)
        except (OSError, ConfigError) as exc:
            problems = exc.problems if isinstance(exc, ConfigError) else [str(exc)]
            for problem in problems:
                log.error("config.yaml: %s", problem)
            self.notifier(
                "STAY HARD: config.yaml tiene errores",
                f"{problems[0]}\nSigo con la última configuración válida.",
                "critical",
            )
            fallback = previous_text if previous_text is not None else example_config_text()
            return parse_config(fallback)
        if previous_text is None:
            self.store.log_config_change(now, config.sha256, "applied", "primera configuración", text)
            return config
        if sha256_text(previous_text) == config.sha256:
            return config
        try:
            previous = parse_config(previous_text)
        except ConfigError:
            self.store.log_config_change(now, config.sha256, "applied", "la anterior no se pudo leer", text)
            return config
        relaxations = self._relaxations(previous, config)
        if self._costs(previous, relaxations):
            # Editar config.yaml con el vigilante parado tampoco es un atajo.
            self._set_pending(previous, config, relaxations, now, "cambiada con el vigilante parado")
            return previous
        self._clear_quarantine(now)
        summary = describe_changes(previous, config)
        self.store.log_config_change(now, config.sha256, "applied", f"cambiada con el demonio parado: {summary}", text)
        log.info("La configuración cambió mientras el demonio estaba parado: %s", summary)
        return config

    def _relaxations(self, old: Config, new: Config) -> list[Relax]:
        with self._lock:
            schedules = list(self._schedules)
            session = self._session
        used_profiles = {s.profile for s in schedules}
        used_challenges = {s.challenge for s in schedules if s.challenge}
        if session is not None:  # la sesión en marcha también usa su perfil y su desafío
            used_profiles.add(session.profile)
            if session.challenge:
                used_challenges.add(session.challenge)
        return relax_items(old, new, used_profiles, used_challenges)

    def _free_to_relax(self, current: Config) -> bool:
        """Con friction.config «none» se puede relajar gratis, salvo con un horario locked activo."""
        with self._lock:
            locked = self._policy.locked
        return current.friction.config == "none" and not locked

    def _costs(self, current: Config, relaxations: list[Relax]) -> bool:
        """¿Tiene que esperar este cambio? Lo duro siempre; lo demás, según friction.config."""
        if not relaxations:
            return False
        return any(r.hard for r in relaxations) or not self._free_to_relax(current)

    def _pending_for(self, new: Config, relaxations: list[Relax], now: float) -> PendingConfig:
        """El cambio pendiente, con el reloj de la cuarentena de cada cosa dura (guardado en SQLite)."""
        hard = [r.text for r in relaxations if r.hard]
        with self.api_store() as store:
            since = store.quarantine_sync(hard, now)
        return PendingConfig(new, tuple(r.text for r in relaxations), tuple(hard), tuple((t, since.get(t, now)) for t in hard))

    def _refresh_pending(self, applied: Config, file_config: Config, now: float) -> None:
        """Tras aplicar algo que endurece con un cambio pendiente: lo pendiente es lo que queda en el archivo."""
        items = self._relaxations(applied, file_config)
        if not items or applied.sha256 == file_config.sha256:
            with self._lock:
                self._pending = None
            self._clear_quarantine(now)
            return
        pending = self._pending_for(file_config, items, now)
        with self._lock:
            self._pending = pending

    def _clear_quarantine(self, now: float) -> None:
        with self.api_store() as store:
            if store.quarantine():
                store.quarantine_sync([], now)

    def _set_pending(self, current: Config, new: Config, relaxations: list[Relax], now: float, why: str) -> None:
        pending = self._pending_for(new, relaxations, now)
        with self._lock:
            same = self._pending is not None and self._pending.config.sha256 == new.sha256
            self._pending = pending
        if same:
            return
        texts = list(pending.relaxations)
        with self.api_store() as store:
            store.log_config_change(now, new.sha256, "pending", f"{why}: " + "; ".join(texts), new.text)
        log.warning("Cambio en config.yaml pendiente (relaja: %s).", "; ".join(texts))
        if pending.hard:
            when = self._when(pending.ready_at or now)
            self.notifier(
                "STAY HARD: en cuarentena",
                f"{pending.hard[0].capitalize()}{' (y más)' if len(pending.hard) > 1 else ''}.\n"
                f"Eso no se decide en caliente: podrás aplicarlo {when}, con un desafío duro. "
                "Si lo deshaces antes, no pasa nada.",
                "normal",
            )
            return
        self.notifier(
            "STAY HARD: cambio pendiente en config.yaml",
            f"Relaja: {texts[0]}{' (y más)' if len(texts) > 1 else ''}.\n"
            "No se aplica hasta que superes el desafío: focus config apply",
            "normal",
        )

    def _when(self, ts: float) -> str:
        """«el lunes 1 a las 18:43» (o «hoy a las…», «mañana a las…»)."""
        moment = datetime.fromtimestamp(ts, self._tz)
        today = datetime.fromtimestamp(self.clock.time(), self._tz).date()
        if moment.date() == today:
            day = "hoy"
        elif moment.date() == today + timedelta(days=1):
            day = "mañana"
        else:
            names = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
            day = f"el {names[moment.weekday()]} {moment.day}"
        return f"{day} a las {moment:%H:%M}"

    def _apply_config(self, config: Config) -> None:
        with self._lock:
            self.config = config
            self.classifier = config.classifier()
            self._tz = resolve_tz(config.general.timezone)
        for warning in config.warnings:
            log.warning("config.yaml: %s", warning)

    def _maybe_reload_config(self, wall: float) -> None:
        with self._config_lock:
            self._reload_config(wall)

    def _reload_config(self, wall: float) -> None:
        assert self.store is not None and self._watcher is not None
        forced, self._reload_requested = self._reload_requested, False
        if not self._watcher.changed() and not forced:
            return
        try:
            text = self.paths.config_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            # Borrar config.yaml no es un atajo: se vuelve a escribir el que está aplicado.
            self._write_config_file(self.config.text or example_config_text())
            self._watcher.changed()
            self.store.log_event(wall, "config_restaurada", {"motivo": "borrado"})
            log.warning("config.yaml había desaparecido: restaurado.")
            self.notifier("STAY HARD: config.yaml restaurado", "Alguien lo borró. Lo he vuelto a escribir tal como estaba aplicado.", "normal")
            return
        except OSError as exc:
            self._warn("config-missing", f"no puedo leer {self.paths.config_file} ({exc}); sigo con la anterior", True)
            return
        self._clear_warning("config-missing")
        sha = sha256_text(text)
        if sha == self.config.sha256:
            with self._lock:
                had = self._pending is not None
                self._pending = None  # se volvió a dejar como estaba
            if had:
                self._clear_quarantine(wall)
            return
        try:
            new = parse_config(text)
        except ConfigError as exc:
            if sha != self._last_rejected_sha:
                self._last_rejected_sha = sha
                for problem in exc.problems:
                    log.error("config.yaml: %s", problem)
                self.store.log_config_change(wall, sha, "rejected", "; ".join(exc.problems), text)
                self.notifier(
                    "STAY HARD: config.yaml tiene errores",
                    f"{exc.problems[0]}\nSigo con la configuración anterior. Detalles: focus config check",
                    "normal",
                )
            return
        old = self.config
        relaxations = self._relaxations(old, new)
        if self._costs(old, relaxations):
            self._set_pending(old, new, relaxations, wall, "editada")
            return
        with self._lock:
            self._pending = None
        self._clear_quarantine(wall)
        summary = describe_changes(old, new)
        self.store.log_config_change(wall, sha, "applied", summary, text)
        self._apply_config(new)
        log.info("Configuración recargada: %s", summary)
        if self.serve and new.server.port != old.server.port and self.server_port is None:
            if self.server is not None:
                self.server.stop()
                self.server = None
            self._start_server()

    # -- cada segundo -----------------------------------------------------------
    def tick(self) -> Activity:
        assert self.store is not None
        wall, mono = self.clock.time(), self.clock.monotonic()
        self._flush_events()
        self._maybe_reload_config(wall)
        activity = self.sample()
        if not self.config.general.store_titles and activity.title is not None:
            activity = replace(activity, title=None)
        result = self.tracker.update(wall, mono, activity)
        if result.discontinuity is not None:
            jump = result.discontinuity
            log.info(
                "Salto de reloj (%s, %s): ese hueco no cuenta.",
                jump.kind,
                format_duration(abs(jump.wall_delta)),
            )
            self.store.log_event(
                wall,
                jump.kind,
                {"desde": jump.wall_before, "hasta": jump.wall_after, "pared_s": jump.wall_delta, "monotonico_s": jump.mono_delta},
            )
        for seg in result.closed:
            self._save(seg)
        current = result.current
        if current is not None and (current.db_id is None or wall - self._last_flush >= FLUSH_EVERY):
            self._save(current)
            self._last_flush = wall
        self._update_session(wall, activity)
        self._update_policy(wall)
        state = self._update_budget()
        self._maybe_warn_budget(state, wall)
        self._enforce(activity, state, wall, mono)
        self._guard(wall, mono)
        self._finalize_sessions()
        self._remember_window(wall)
        if mono >= self._remind_next:
            self._remind_next = mono + REMIND_EVERY
            self.tasks.remind(self.store, wall)
        with self._lock:
            changed = activity != self._last_activity
            if changed:
                self._last_activity = activity
                self._last_activity_since = wall
        if changed:
            self._report(activity, wall)
        return activity

    def sample(self) -> Activity:
        """Qué hay delante ahora mismo, ya clasificado."""
        assert self.window_backend is not None and self.idle_backend is not None
        try:
            snapshot = self.window_backend.focused()
        except BackendUnavailable as exc:
            self._warn("window", f"no sé qué tienes delante: {exc}", True)
            if self.idle_backend.screen_locked():
                return Activity(Category.LOCKED, "(pantalla bloqueada)", rule="pantalla bloqueada", source="system")
            return Activity(Category.UNKNOWN, "(sin datos)", rule="la extensión de GNOME no responde", source="system")
        self._clear_warning("window")
        if snapshot.locked:
            return Activity(Category.LOCKED, "(pantalla bloqueada)", rule="pantalla bloqueada", source="system")
        window = snapshot.window
        with self._lock:
            self._last_window = window
        tab: TabInfo | None = None
        if window is not None and self.classifier.is_browser(window):
            with self._lock:
                self._last_browser_window = window
            tab = self._fresh_tab()
        activity = self.classifier.classify(window, tab)
        idle_ms = self._idle_ms()
        with self._lock:
            self._last_idle_ms = idle_ms
        idle_minutes = self.config.general.idle_minutes
        if idle_ms is not None and idle_ms >= idle_minutes * 60_000:
            if tab is not None and tab.audible:
                return activity  # está viendo o escuchando algo en la pestaña: cuenta aunque no toque nada
            return Activity(
                Category.IDLE,
                "(inactivo)",
                rule=f"más de {idle_minutes:g} min sin teclado ni ratón",
                source="system",
            )
        return activity

    def _fresh_tab(self) -> TabInfo | None:
        """La pestaña activa de Zen, si la extensión ha informado hace poco.

        Se llama solo cuando GNOME dice que Zen está delante. Si a la vez Zen dice
        que no tiene el foco, suele ser un instante de transición o un menú de Zen,
        y su última pestaña vale. Pero solo se le cree si la extensión ve también
        las ventanas privadas: si no, podría ser una ventana privada que ella no ve.
        """
        with self._lock:
            report = self._browser
        if report is None or self.clock.monotonic() - report.received_mono > BROWSER_STALE_AFTER:
            return None
        if report.focused or report.private_ok:
            return report.tab
        return None

    def _idle_ms(self) -> int | None:
        assert self.idle_backend is not None
        try:
            value = self.idle_backend.idle_ms()
        except BackendUnavailable as exc:
            self._warn("idle", f"no puedo medir la inactividad: {exc}", False)
            return None
        self._clear_warning("idle")
        return value

    def _save(self, seg: Segment) -> None:
        assert self.store is not None
        if seg.db_id is None and seg.duration <= 0:
            return
        self.store.save_segment(seg)

    # -- presupuesto ------------------------------------------------------------------
    def _update_budget(self) -> BudgetState:
        """Distracción de hoy = lo guardado en SQLite + el tramo abierto (que se guarda cada 15 s)."""
        assert self.store is not None
        current = self.tracker.current
        day = current.day if current is not None else self._day_of(self.clock.time())
        open_today = current is not None and current.day == day
        totals = self.store.day_totals(day, exclude_id=current.db_id if open_today and current is not None else None)
        if open_today and current is not None:
            key = current.activity.category.value
            totals[key] = totals.get(key, 0.0) + current.duration
        state = budget_rules.compute(self.config.budget, day, totals)
        with self._lock:
            self._budget = state
        return state

    def _maybe_warn_budget(self, state: BudgetState, wall: float) -> None:
        assert self.store is not None
        warned = self._budget_warned.get(state.day)
        if warned is None:
            warned = self.store.budget_warnings(state.day)  # por si se reinició a media tarde
            self._budget_warned = {state.day: warned}
        new = budget_rules.crossed_thresholds(self.config.budget, state, warned)
        if not new:
            return
        warned.update(new)
        for pct in new:
            self.store.log_event(wall, "aviso_presupuesto", {"dia": state.day, "pct": pct})
        self._notify_budget(max(new), state)

    def _notify_budget(self, pct: int, state: BudgetState) -> None:
        config = self.config.budget
        used, total = format_duration(state.used_s), format_duration(state.total_s)
        log.warning("Presupuesto de distracción al %s %%: %s de %s.", pct, used, total)
        if pct < 100:
            self._sound("aviso")
            self.notifier(
                f"STAY HARD: {pct} % del presupuesto",
                f"Llevas {used} de {total} de distracción. Te quedan {format_duration(state.remaining_s)}.",
                "normal",
            )
            return
        body = "Hoy no tienes minutos de distracción." if state.total_s <= 0 else f"Has gastado tus {total} de distracción de hoy."
        if config.when_exhausted.block:
            body += " Las webs y apps de distracción quedan bloqueadas."
        if config.earn_every_productive_minutes > 0:
            body += f" Cada {config.earn_every_productive_minutes:g} min de trabajo te dan 1 más."
        urgency = "critical" if config.when_exhausted.persistent_notice else "normal"
        self._sound("agotado")
        self.notifier("STAY HARD: PRESUPUESTO AGOTADO", body, urgency)

    # -- bloqueo ----------------------------------------------------------------------
    def _block_for(self, activity: Activity) -> Json | None:
        """¿Hay que bloquear esta actividad? None si no; si sí, el motivo."""
        with self._lock:
            state = self._budget
            config = self.config
            policy = self._policy
        base: Json = {"domain": activity.domain, "rule": activity.rule}
        if activity.category is Category.BLOCKED:
            if activity.rule == BLOCKED_RULE:
                reason = "está en tu lista prohibida"
            else:
                reason = f"lo prohíbe la regla «{activity.rule}»"
            return {"kind": "prohibido", "reason": reason, **base}
        if policy.sources:
            # Lo del sistema (escritorio, pantalla bloqueada…) y las páginas internas del
            # navegador (incluida la de bloqueo) nunca se bloquean.
            exempt = activity.source == "system" or (activity.source == "browser" and not activity.domain)
            names = " y ".join(policy.sources)
            schedule_block: Json = {"kind": "sesion" if policy.session else "horario", "until": policy.until, **base}
            if not exempt and (
                (activity.domain and any(match_domain(p, activity.domain) for p in policy.block_domains))
                or blocks_app(policy, activity)
            ):
                return {**schedule_block, "reason": f"lo bloquea {names}"}
            if policy.budget_zero and activity.category is Category.DISTRACTING:
                return {**schedule_block, "reason": f"{names} deja la distracción a 0"}
        if (
            activity.category is Category.DISTRACTING
            and state is not None
            and state.exhausted
            and config.budget.when_exhausted.block
        ):
            earn = config.budget.earn_every_productive_minutes
            if state.total_s <= 0:
                reason = (
                    f"aún no tienes minutos de ocio hoy: cada {earn:g} min productivos te dan 1"
                    if earn > 0
                    else "hoy no tienes minutos de ocio"
                )
            else:
                reason = "has agotado tu presupuesto de distracción de hoy"
            return {
                "kind": "presupuesto",
                "reason": reason,
                "used_min": round(state.used_s / 60),
                "total_min": round(state.total_s / 60),
                **base,
            }
        return None

    def _enforce(self, activity: Activity, state: BudgetState, wall: float, mono: float) -> None:
        self._maybe_lock_screen(activity, state, wall, mono)
        with self._lock:
            window = self._last_window
        if window is None or self.classifier.is_browser(window):
            return  # en el navegador decide la extensión, pestaña a pestaña
        block = self._block_for(activity)
        if block is not None:
            self._act_on_app(window, activity, block, wall, mono)

    def _act_on_app(self, window: WindowInfo, activity: Activity, block: Json, wall: float, mono: float) -> None:
        assert self.store is not None and self.window_backend is not None
        key = window.app_id or window.sandboxed_app_id or window.wm_class or window.gtk_app_id
        if not key:
            return
        recent = [t for t in self._app_actions.get(key, []) if mono - t < APP_ESCALATE_WINDOW]
        if recent and mono - recent[-1] < APP_ACTION_COOLDOWN:
            return
        action = "close" if len(recent) >= APP_ESCALATE_AFTER else self.config.blocking.app_action
        try:
            if action == "minimize":
                count = self.window_backend.minimize_app(key)
                if count == 0:  # no se deja minimizar (p. ej. un diálogo): se cierra
                    action = "close"
                    count = self.window_backend.close_app(key)
            else:
                count = self.window_backend.close_app(key)
        except BackendUnavailable as exc:
            self._warn("app-block", f"no puedo bloquear {activity.app}: {exc}", False)
            return
        recent.append(mono)
        self._app_actions[key] = recent
        verb = "minimizada" if action == "minimize" else "cerrada"
        self.store.log_event(
            wall, "app_bloqueada", {"app": key, "accion": action, "motivo": block["kind"], "ventanas": count}
        )
        log.warning("App bloqueada (%s): %s %s.", block["reason"], activity.app, verb)
        last = self._app_notified.get(key)
        if last is None or mono - last > APP_NOTIFY_EVERY:
            self._app_notified[key] = mono
            self.notifier(f"STAY HARD: {activity.app} bloqueada", f"{block['reason'].capitalize()}. Ventana {verb}.", "normal")

    def _maybe_lock_screen(self, activity: Activity, state: BudgetState, wall: float, mono: float) -> None:
        assert self.store is not None and self.idle_backend is not None
        if not (
            self.config.budget.when_exhausted.lock_screen
            and state.exhausted
            and activity.category is Category.DISTRACTING
        ):
            self._distracting_since = None
            return
        if self._distracting_since is None:
            self._distracting_since = mono
            return
        if mono - self._distracting_since >= LOCK_SCREEN_AFTER:
            self._distracting_since = None
            if self.idle_backend.lock_screen():
                self.store.log_event(wall, "pantalla_bloqueada", {"app": activity.app, "dominio": activity.domain})
                log.warning("Pantalla bloqueada: %s con el presupuesto agotado.", activity.app)

    def _browser_window(self) -> WindowInfo:
        with self._lock:
            window = self._last_browser_window
            browsers = self.config.browsers
        return window or WindowInfo(app_id=browsers[0] if browsers else "navegador")

    def _tab_block(self, classifier: Classifier, window: WindowInfo, tab: TabInfo, title_fresh: bool) -> Json | None:
        """Bloqueo de una pestaña ya cargada. Si la regla mira el título, espera a que sea el de esta página."""
        activity, certain = classifier.classify_without_title(window, tab)
        if not certain:
            if not title_fresh:
                return None
            activity = classifier.classify(window, tab)
        return self._block_for(activity)

    def _log_web_block(self, block: Json, when: str) -> None:
        domain = str(block.get("domain") or "")
        now = self.clock.monotonic()
        with self._lock:
            last = self._web_block_logged.get(domain)
            if last is not None and now - last < WEB_BLOCK_LOG_EVERY:
                return
            self._web_block_logged[domain] = now
        self._queue_event("web_bloqueada", {"dominio": domain, "motivo": block.get("kind"), "cuando": when})

    # -- horarios -------------------------------------------------------------------------
    def _update_policy(self, wall: float) -> Policy:
        with self._lock:
            schedules = list(self._schedules)
            config = self.config
            tz = self._tz
        active: list[tuple[Schedule, tuple[float, float]]] = []
        for schedule in schedules:
            window = schedule.active(wall, tz)
            if window is not None:
                active.append((schedule, window))
        # (etiqueta, perfil, hasta, locked) de cada cosa que bloquea ahora
        sources: list[tuple[str, str, float | None, bool]] = [
            (f"el horario «{s.name}»", s.profile, w[1], s.rigidity == "locked") for s, w in active
        ]
        with self._lock:
            session = self._session
        if session is not None:
            locked = session.rigidity == "locked"
            if session.pause_started is None or session.pause_auto:  # congelada: el bloqueo sigue
                sources.append((f"tu sesión «{session.name}»", session.profile, session.ends_at(wall), locked))
            elif locked:
                # En pausa no bloquea, pero sigue siendo locked: ni parar ni relajar config.yaml.
                sources.append((f"tu sesión «{session.name}»", "", session.ends_at(wall), True))
        categories: set[Category] = set()
        domains: list[str] = []
        apps: list[str] = []
        budget_zero = only_productive = False
        for _, profile_name, _, _ in sources:
            profile = config.profile(profile_name)
            if profile is None:
                continue
            categories.update(profile.block_categories)
            domains += profile.block_domains
            apps += profile.block_apps
            budget_zero = budget_zero or profile.budget_zero
            only_productive = only_productive or profile.only_productive
        locked_sources = [src for src in sources if src[3]]
        strict_labels = [f"el horario «{s.name}»" for s, _ in active if s.rigidity in ("challenge", "locked")]
        if session is not None and session.rigidity in ("challenge", "locked"):
            strict_labels.append(f"tu sesión «{session.name}»")
        policy = Policy(
            strict=tuple(strict_labels),
            sources=tuple(label for label, profile_name, _, _ in sources if profile_name),
            until=max((until for _, _, until, _ in sources if until is not None), default=None),
            locked=tuple(label for label, _, _, _ in locked_sources),
            locked_until=max((until for _, _, until, _ in locked_sources if until is not None), default=None),
            session=session is not None and (session.pause_started is None or session.pause_auto),
            block_categories=frozenset(categories),
            block_domains=tuple(dict.fromkeys(domains)),
            block_apps=tuple(dict.fromkeys(apps)),
            budget_zero=budget_zero,
            only_productive=only_productive,
        )
        now_active = {s.id: s.name for s, _ in active}
        with self._lock:
            self._policy = policy
            before = self._active_schedules
            self._active_schedules = now_active
        for schedule, window in active:
            if schedule.id not in before:
                until = datetime.fromtimestamp(window[1], tz).strftime("%H:%M")
                self._queue_event("horario_empieza", {"id": schedule.id, "nombre": schedule.name, "hasta": window[1]})
                log.warning("Empieza el horario «%s» (hasta las %s, %s).", schedule.name, until, schedule.rigidity)
                self.notifier(
                    f"STAY HARD: empieza «{schedule.name}»",
                    f"Hasta las {until}. Perfil {schedule.profile}, rigidez {schedule.rigidity}. Fuera distracciones.",
                    "normal",
                )
        for schedule_id, name in before.items():
            if schedule_id not in now_active:
                self._queue_event("horario_termina", {"id": schedule_id, "nombre": name})
                log.warning("Termina el horario «%s».", name)
                self.notifier(f"STAY HARD: termina «{name}»", "Bien hecho. Lo que has hecho ya nadie te lo quita.", "low")
        return policy

    def _schedules_json(self, schedules: list[Schedule], now: float, policy: Policy) -> Json:
        tz = self._tz
        active = []
        upcoming: list[tuple[float, Schedule]] = []
        for schedule in schedules:
            window = schedule.active(now, tz)
            if window is not None:
                active.append(
                    {"id": schedule.id, "name": schedule.name, "until": window[1], "rigidity": schedule.rigidity,
                     "profile": schedule.profile}
                )
            start = schedule.next_start(now, tz)
            if start is not None:
                upcoming.append((start, schedule))
        nxt = min(upcoming, key=lambda item: item[0], default=None)
        return {
            "active": active,
            "next": None if nxt is None else {"id": nxt[1].id, "name": nxt[1].name, "start": nxt[0]},
            "count": len(schedules),
        }

    def _reload_schedules(self, store: Store) -> None:
        schedules = store.schedules()
        with self._lock:
            self._schedules = schedules

    def schedules_list(self) -> Json:
        now = self.clock.time()
        with self._lock:
            schedules = list(self._schedules)
            tz = self._tz
        items = []
        for schedule in schedules:
            window = schedule.current(now, tz)
            skipped = window is not None and schedule.skipped_until is not None and now < schedule.skipped_until
            start = schedule.next_start(now, tz)
            items.append(
                {
                    "id": schedule.id,
                    "name": schedule.name,
                    "days": list(schedule.days),
                    "start": schedule.start.strftime("%H:%M"),
                    "end": schedule.end.strftime("%H:%M"),
                    "profile": schedule.profile,
                    "rigidity": schedule.rigidity,
                    "delay_minutes": schedule.delay_minutes,
                    "challenge": schedule.challenge,
                    "active_until": window[1] if window is not None and not skipped else None,
                    "skipped": skipped,
                    "next_start": start,
                }
            )
        return {"ok": True, "schedules": items}

    # -- sesiones de focus -------------------------------------------------------------------
    def _update_session(self, wall: float, activity: Activity | None = None) -> None:
        assert self.store is not None
        self._track_away(wall, activity)
        with self._lock:
            session = self._session
            pause_end = (
                session.pause_until
                if session is not None and session.pause_started is not None and not session.pause_auto
                else None
            )
            if session is not None and pause_end is not None and wall >= pause_end:
                session.end_pause(pause_end)
            else:
                pause_end = None
        if session is None:
            return
        if pause_end is not None:
            self.store.close_pause(session.id, pause_end)
            self.store.save_session_state(session)
            self.store.log_event(wall, "pausa_termina", {"sesion": session.id})
            log.warning("Se acabó la pausa de «%s».", session.name)
            self.notifier("STAY HARD: se acabó la pausa", f"«{session.name}» sigue. A lo tuyo.", "normal")
        self._session_presence(session, wall)
        if session.finished(wall):
            reason = "completada" if session.planned_s is not None else "limite"
            self._end_session(session, reason, session.natural_end(wall), self.store)
            return
        phase = session.phase(wall)
        key = (phase.kind, phase.number)
        with self._lock:
            previous, self._session_phase = self._session_phase, key
        if previous is None or previous == key or phase.kind == "paused" or previous[0] == "paused":
            return
        if phase.kind == "break":
            minutes = format_duration(phase.left_s or 0)
            log.warning("Descanso de «%s» (%s).", session.name, minutes)
            self._sound("descanso")
            self.notifier(
                f"STAY HARD: descanso de {minutes}",
                "Levántate de la silla y aléjate de la pantalla. El bloqueo sigue.",
                "normal",
            )
        elif phase.kind == "work":
            self._sound("trabajo")
            self.notifier(f"STAY HARD: pomodoro {phase.number} de {phase.total}", "A trabajar. Sin excusas.", "normal")

    def _track_away(self, wall: float, activity: Activity | None) -> None:
        """¿Estás fuera del ordenador (inactivo o con la pantalla bloqueada)? Desde cuándo."""
        away = activity is not None and activity.category in (Category.IDLE, Category.LOCKED)
        if not away:
            self._away_since = None
            self._away_alerted = False
            return
        if self._away_since is None:
            current = self.tracker.current
            started = current.start if current is not None and current.activity.category is activity.category else wall
            self._away_since = min(started, wall)

    def _session_presence(self, session: FocusSession, wall: float) -> None:
        """Inactividad en una sesión: aviso «¿Sigues ahí?», congelarla si te vas y seguir al volver."""
        assert self.store is not None
        limits = self.config.sessions
        if session.away:
            return  # es para estudiar lejos: no tocar el ordenador es lo suyo
        if session.pause_auto:
            if self._away_since is not None:
                return  # sigues fuera: sigue congelada
            with self._lock:
                lasted = session.end_pause(wall)
            self.store.save_session_state(session)
            self.store.log_event(wall, "sesion_descongelada", {"sesion": session.id, "fuera_s": round(lasted)})
            left = session.phase(wall).left_s
            rest = f" Quedan {format_duration(left)}." if left else ""
            log.warning("De vuelta: «%s» sigue (estuviste fuera %s).", session.name, format_duration(lasted))
            self.notifier(f"STAY HARD: de vuelta a «{session.name}»", f"Estuviste fuera {format_duration(lasted)}.{rest} A lo tuyo.", "normal")
            return
        if self._away_since is None or session.pause_started is not None:
            return
        phase = session.phase(wall)
        if phase.kind != "work":
            return  # en los descansos del pomodoro irse es lo suyo
        idle_ms = self._last_idle_ms
        away_s = (idle_ms / 1000) if idle_ms is not None else wall - self._away_since
        alert, freeze = limits.idle_alert_minutes * 60, limits.idle_pause_minutes * 60
        if freeze > 0 and away_s >= freeze:
            since = max(self._away_since, session.work_phase_started(wall), session.started_at)
            with self._lock:
                session.start_freeze(min(since, wall))
            self.store.save_session_state(session)
            self.store.log_event(wall, "sesion_congelada", {"sesion": session.id, "desde": since})
            log.warning("«%s» congelada: llevas %s fuera del ordenador.", session.name, format_duration(away_s))
            self.notifier(
                f"STAY HARD: «{session.name}» congelada",
                f"Llevas {format_duration(away_s)} sin tocar el ordenador: el reloj se ha parado desde que te fuiste. "
                "Sigue solo en cuanto vuelvas (no gasta pausas).",
                "normal",
            )
            return
        if alert > 0 and away_s >= alert and not self._away_alerted and (freeze == 0 or alert < freeze):
            self._away_alerted = True
            self.store.log_event(wall, "sesion_inactivo_aviso", {"sesion": session.id})
            later = f" A los {limits.idle_pause_minutes:g} min se congela sola hasta que vuelvas." if freeze > 0 else ""
            self.notifier(
                "STAY HARD: ¿sigues ahí?",
                f"Llevas {format_duration(away_s)} sin tocar el ordenador en «{session.name}». Si estudias en papel, sigue.{later}",
                "normal",
            )

    def _end_session(self, session: FocusSession, reason: str, end: float, store: Store) -> bool:
        """Termina la sesión (desde el bucle o desde la API). El resumen lo hace el bucle."""
        with self._lock:
            if session.ended_at is not None:
                return False  # ya la terminó el otro hilo
            if session.pause_started is not None:
                session.end_pause(min(end, session.pause_until or end))
            session.ended_at = end
            session.end_reason = reason
            if self._session is session:
                self._session = None
                self._session_phase = None
            self._ended_sessions.append(session)
        store.close_pause(session.id, end)
        store.save_session_state(session)
        return True

    def _sum_up(self, session: FocusSession, end: float, store: Store) -> str:
        """Guarda en qué se fue el tiempo de una sesión terminada, y lo devuelve en palabras."""
        totals = store.totals_between(session.started_at, end)
        for pause in store.session_pauses(session.id):
            # Lo que hiciste en las pausas no cuenta para la sesión.
            for cat, sec in store.totals_between(pause["started_at"], pause["ended_at"] or end).items():
                totals[cat] = max(0.0, totals.get(cat, 0.0) - sec)
        totals = {cat: round(sec, 1) for cat, sec in totals.items() if sec > 0}
        store.set_session_summary(session.id, totals)
        store.log_event(self.clock.time(), "sesion_termina", {"id": session.id, "motivo": session.end_reason, "resumen": totals})
        return session_summary_text(totals)

    def adopt_session(self, session: FocusSession, pauses: list[tuple[float, float | None, float]], store: Store) -> None:
        """Una sesión que el móvil ha llevado sin conexión: una suya, o una de aquí que ha cambiado allí."""
        now = self.clock.time()
        if session.pause_started is not None and session.pause_until is not None and session.pause_until <= now:
            session.end_pause(session.pause_until)
        if session.ended_at is None and session.finished(now):
            session.ended_at, session.end_reason = session.natural_end(now), "completada" if session.planned_s is not None else "limite"
        session.id = session.id or store.session_started(session.started_at)
        with self._lock:
            active = self._session
            same = active is not None and active.id == session.id
            if session.ended_at is None and not same:
                if session.id:
                    return  # aquí ya se terminó: no resucita
                if active is not None:  # una en cada sitio: sigue la del ordenador
                    session.ended_at, session.end_reason = now, "juntada"
            session.id = session.id or store.add_session(session)
            if same and active is not None:
                active.ended_at = now  # si el bucle la tenía entre manos, que la suelte
            if same or session.ended_at is None:
                self._session = session if session.ended_at is None else None
                self._session_phase = None
        store.save_session_state(session)
        store.set_pauses(session.id, pauses)
        if session.ended_at is not None:
            self._sum_up(session, session.ended_at, store)

    def _finalize_sessions(self) -> None:
        assert self.store is not None
        with self._lock:
            ended, self._ended_sessions = self._ended_sessions, []
        if not ended:
            return
        current = self.tracker.current
        if current is not None:
            self._save(current)  # que el último tramo esté entero en SQLite antes de sumar
        for session in ended:
            end = session.ended_at or self.clock.time()
            summary = self._sum_up(session, end, self.store)
            log.warning("Sesión «%s» terminada (%s): %s", session.name, session.end_reason, summary)
            length = format_duration(session.active_seconds(end))
            if session.end_reason == "completada":
                title, tail = f"«{session.name}» HECHA ({length})", " Una más en la cuenta. Mañana, otra."
                self._sound("hecho")
            elif session.end_reason == "limite":
                title, tail = f"«{session.name}» parada sola tras {length}", " ¿Te olvidaste de terminarla?"
            else:
                title, tail = f"te has rendido en «{session.name}» ({length})", " Queda registrado. La próxima, hasta el final."
            self.notifier(f"STAY HARD: {title}", summary + "." + tail, "normal")

    # -- clasificar de un clic --------------------------------------------------------------
    _NOT_APPS = frozenset({"(escritorio)", "(inactivo)", "(pantalla bloqueada)", "(sin datos)", "desconocida"})

    def _remember_window(self, wall: float) -> None:
        """Guarda con qué nombres describe GNOME la app de delante (para clasificarla luego de un clic)."""
        assert self.store is not None
        with self._lock:
            window = self._last_window
        if window is None or window.key == self._remembered_key:
            return
        self._remembered_key = window.key
        names = {f: getattr(window, f) for f in ("app_id", "app_name", "wm_class", "wm_class_instance", "sandboxed_app_id", "gtk_app_id", "process")}
        self.store.remember_window(window.key.lower(), names, wall)

    def _label(self, app: str) -> str:
        return self.phone.label(app) or app_label(app)

    def _target_label(self, target: classify_edit.Target, seen: dict[str, Json] | None = None, raw: str | None = None) -> str:
        """El nombre para enseñar: la web tal cual; la app, como en el menú de Ubuntu (con sus mayúsculas)."""
        if target.kind == "domain":
            return target.value
        known = (seen or {}).get(target.value) or {}
        for name in (raw, known.get("app_id"), target.value):
            if name and self._label(name) != name:
                return self._label(name)
        return raw or target.value

    def _probe(self, target: classify_edit.Target, config: Config, seen: dict[str, Json]) -> tuple[WindowInfo, TabInfo | None]:
        known = seen.get(target.value) if target.kind == "app" else None
        window = WindowInfo(**{k: v for k, v in known.items() if v}) if known else None
        if target.kind == "app" and window is None:
            # Sin sus nombres guardados, se deducen: un snap es «nombre_app» (steam_steam: snap «steam»,
            # ventana «steam»); un flatpak usa su id también como id de la caja (sandbox).
            key = target.value
            if "_" in key and "." not in key:
                snap, _, app = key.partition("_")
                window = WindowInfo(app_id=key, sandboxed_app_id=snap, wm_class=app)
            elif key.count(".") >= 2:
                window = WindowInfo(app_id=key, sandboxed_app_id=key)
        browser = config.browsers[0] if config.browsers else "app.zen_browser.zen"
        return classify_edit.probe(target, browser, window)

    def unclassified(self, data: Json) -> Json:
        """Lo que usaste estos 7 días sin regla (cae en «por defecto»), lo más usado primero."""
        now = self.clock.time()
        with self._lock:
            config, classifier = self.config, self.classifier
        with self.api_store() as store:
            rows = store.unclassified_usage(now - 7 * 86400, self.today(), DEFAULT_RULE)
            seen = store.seen_windows()
        merged: dict[tuple[str, str], Json] = {}
        for row in rows:
            app, domain = row["app"], row["domain"]
            if app in self._NOT_APPS:
                continue
            try:
                if domain:
                    target = classify_edit.Target.make("domain", domain)
                else:
                    target = classify_edit.Target.make("app", app)
            except classify_edit.ClassifyError:
                continue
            window, tab = self._probe(target, config, seen)
            if target.kind == "app" and classifier.is_browser(window):
                continue  # el navegador sin pestaña: se clasifica cada web, no «Zen»
            if classifier.classify(window, tab).rule != DEFAULT_RULE:
                continue  # ya tiene regla (la puso hace poco)
            item = merged.get((target.kind, target.value))
            if item is None:
                guess = suggestions.suggest(target.kind, target.value)
                base = suggestions.base_domain(target.value) if target.kind == "domain" else None
                item = merged[(target.kind, target.value)] = {
                    "kind": target.kind,
                    "value": target.value,
                    "label": self._target_label(target, seen, app),
                    "seconds": 0.0,
                    "today": 0.0,
                    "last": 0.0,
                    "suggested": guess.value if guess is not None else None,
                    "base": base if base and base != target.value else None,
                }
            item["seconds"] += float(row["seconds"] or 0)
            item["today"] += float(row["today"] or 0)
            item["last"] = max(item["last"], float(row["last"] or 0))
        items = sorted((i for i in merged.values() if i["seconds"] >= 60), key=lambda i: -i["seconds"])
        try:
            limit = max(1, min(100, int(data.get("limit") or 12))) if isinstance(data, dict) else 12
        except (TypeError, ValueError):
            limit = 12
        for item in items:
            item["seconds"], item["today"] = round(item["seconds"]), round(item["today"])
        return {
            "ok": True,
            "items": items[:limit],
            "count": len(items),
            "total_s": round(sum(i["seconds"] for i in items)),
            "default": config.general.default_category.value,
            "suggested": sum(1 for i in items if i["suggested"]),
        }

    def classify_many(self, data: Json) -> Json:
        """Varias de golpe (marcadas o «aceptar las sugerencias»): cada una con su coste, como si fuera sola."""
        raw = data.get("items") if isinstance(data, dict) else None
        if not isinstance(raw, list) or not raw:
            return {"ok": False, "error": "no hay nada que clasificar"}
        if len(raw) > 100:
            return {"ok": False, "error": "como mucho 100 de golpe"}
        results = []
        for item in raw:
            if not isinstance(item, dict):
                results.append({"ok": False, "error": "no entiendo uno de ellos"})
                continue
            answer = self.classify(item)
            results.append({"value": item.get("value"), **answer})
        done = sum(1 for r in results if r.get("ok") and not r.get("pending") and not r.get("quarantine"))
        waiting = sum(1 for r in results if r.get("ok") and (r.get("pending") or r.get("quarantine")))
        failed = [r for r in results if not r.get("ok")]
        parts = [f"{done} clasificada{'s' if done != 1 else ''} desde ya"]
        if waiting:
            parts.append(f"{waiting} esperan su desafío o su cuarentena")
        if failed:
            parts.append(f"{len(failed)} no: {failed[0].get('error')}")
        return {"ok": not failed or done + waiting > 0, "results": results, "message": "; ".join(parts) + "."}

    def _classify_edit(
        self, config: Config, target: classify_edit.Target, category: Category, window: WindowInfo, tab: TabInfo | None
    ) -> tuple[list[Any], bool]:
        """Los cambios de texto que dejan `target` en `category`, y si es «solo añadir una regla al final»."""
        key = "domains" if target.kind == "domain" else "apps"
        if category is Category.BLOCKED:
            return [lambda t: classify_edit.add_blocked(t, key, target.value)], False
        edits: list[Any] = []
        current = config.classifier().classify(window, tab)
        if current.rule == BLOCKED_RULE:
            patterns = config.blocked_domains if target.kind == "domain" else config.blocked_apps
            hits = [p for p in patterns if (match_domain(p.lower(), target.value) if target.kind == "domain" else match_app(p.lower(), window))]
            if hits != [target.value] and not (target.kind == "app" and len(hits) == 1):
                raise classify_edit.ClassifyError(
                    f"lo prohíbe {', '.join(hits)} en la lista prohibida, que abarca más: cámbialo a mano en config.yaml"
                )
            pattern = hits[0]
            edits.append(lambda t: classify_edit.remove_blocked(t, key, pattern))
            config = parse_config(classify_edit.remove_blocked(config.text, key, pattern))
            current = config.classifier().classify(window, tab)
            if current.category is category:
                return edits, False
        # Se llama como lo que clasifica: si ya había una regla suya, el cambio se lee «pasa de X a Y».
        name = self._target_label(target, None, window.app_id if target.kind == "app" else None)
        if current.rule == DEFAULT_RULE:
            edits.append(lambda t: classify_edit.add_rule(t, name, target, category))
            return edits, len(edits) == 1
        index = next(i for i, r in enumerate(config.rules) if r.matches(window, tab))
        edits.append(lambda t: classify_edit.add_rule(t, name, target, category, before=index))
        return edits, False

    def classify(self, data: Json) -> Json:
        """Clasifica una web o una app de un clic. Lo nuevo y lo que endurece, al momento; lo que relaja, espera."""
        try:
            target = classify_edit.Target.make(str(data.get("kind") or ""), str(data.get("value") or ""))
            category = classify_edit.parse_category(str(data.get("category") or ""))
        except classify_edit.ClassifyError as exc:
            return {"ok": False, "error": str(exc)}
        now = self.clock.time()
        word = classify_edit.NAMES[category]
        if target.kind == "domain" and not self.config.browsers:
            return {"ok": False, "error": "config.yaml no tiene navegadores (browsers:): sin eso no se miran las webs y no hay nada que clasificar"}
        with self._config_lock:
            with self._lock:
                applied = self.config
                pending = self._pending
            with self.api_store() as store:
                seen = store.seen_windows()
            label = self._target_label(target, seen, str(data.get("value") or ""))
            window, tab = self._probe(target, applied, seen)
            current = applied.classifier().classify(window, tab)
            if current.category is category and current.rule != DEFAULT_RULE:
                return {"ok": True, "already": True, "message": f"{label} ya es {word}."}
            try:
                edits, appended = self._classify_edit(applied, target, category, window, tab)
                new_applied_text = applied.text
                for edit in edits:
                    new_applied_text = edit(new_applied_text)
                new_applied = parse_config(new_applied_text)
            except (classify_edit.ClassifyError, ConfigError) as exc:
                reason = exc.problems[0] if isinstance(exc, ConfigError) else str(exc)
                return {"ok": False, "error": f"no sé hacerlo solo ({reason})"}
            if new_applied.classifier().classify(window, tab).category is not category:
                return {"ok": False, "error": "no sé hacerlo solo: algo más arriba en config.yaml lo decide. Cámbialo a mano."}
            items = self._relaxations(applied, new_applied)
            new_rule_only = appended and current.rule == DEFAULT_RULE and len(new_applied.rules) == len(applied.rules) + 1
            free = not items or (new_rule_only and all(r.text.startswith("añade la regla") and not r.hard for r in items))
            try:
                file_text = self.paths.config_file.read_text(encoding="utf-8")
            except OSError:
                file_text = applied.text
            try:
                new_file_text = new_applied_text if file_text == applied.text else functools.reduce(lambda t, e: e(t), edits, file_text)
                new_file = parse_config(new_file_text)
            except (classify_edit.ClassifyError, ConfigError):
                return {"ok": False, "error": "config.yaml tiene cambios a medias que no sé combinar: aplícalos o deshazlos primero"}
            self._write_config_file(new_file_text)
            if free:
                with self.api_store() as store:
                    store.log_config_change(now, new_applied.sha256, "applied", f"clasificado: {label} → {word}", new_applied_text)
                self._apply_config(new_applied)
                if pending is not None or new_file.sha256 != new_applied.sha256:
                    self._refresh_pending(new_applied, new_file, now)
            if not free:
                # Lo pendiente queda marcado ya (la recarga verá el mismo archivo y no repetirá nada).
                file_items = self._relaxations(applied, new_file)
                if self._costs(applied, file_items):
                    self._set_pending(applied, new_file, file_items, now, f"clasificado: {label} → {word}")
        self._queue_event("clasificado", {"que": target.value, "categoria": category.value, "gratis": free})
        if free:
            log.warning("Clasificado: %s → %s", label, word)
            return {"ok": True, "message": f"{label}: {word} desde ya."}
        self.request_reload()
        if not self._costs(applied, items):
            return {"ok": True, "message": f"{label}: {word}. Relaja, pero friction.config es none: se aplica ya."}
        hard = [r.text for r in items if r.hard]
        if hard:
            return {
                "ok": True,
                "quarantine": True,
                "message": f"{label} a {word}: eso le quita la etiqueta de {classify_edit.NAMES[current.category]}. "
                "Cuarentena de 3 días y luego un desafío duro. Si te arrepientes, deshazlo y no pasa nada.",
            }
        return {
            "ok": True,
            "pending": True,
            "message": f"{label} a {word}: relaja, así que queda pendiente hasta superar el desafío (pestaña Reglas o focus config apply).",
        }

    def _session_requirement(self, action: Json) -> Requirement:
        kind = action.get("kind")
        now = self.clock.time()
        with self._lock:
            session = self._session
        if kind == "session_start":
            if session is not None:
                raise ActionError(f"ya hay una sesión en marcha ({session.describe()}): párala o espera a que acabe")
            try:
                new = build_session(action.get("session") or {}, self.config, now)
            except SessionError as exc:
                raise ActionError(str(exc)) from exc
            return Requirement("free", f"empezar la sesión {new.describe()}")
        if session is None:
            raise ActionError("no hay ninguna sesión en marcha")
        action.setdefault("session_id", session.id)  # si acaba y empieza otra, el desafío no vale para la nueva
        if kind == "session_extend":
            if session.mode != "timer":
                raise ActionError("solo se puede alargar un temporizador")
            return Requirement("free", f"alargar «{session.name}»")
        if kind == "session_pause":
            limits = self.config.sessions
            if session.pause_started is not None and not session.pause_auto:
                raise ActionError("la sesión ya está en pausa")
            if limits.max_pauses == 0:
                raise ActionError("config.yaml no permite pausas (sessions.max_pauses: 0)")
            if session.pauses_used >= limits.max_pauses:
                what = "la única pausa" if limits.max_pauses == 1 else f"las {limits.max_pauses} pausas"
                raise ActionError(f"ya has gastado {what} de esta sesión")
            minutes = float(action.get("minutes") or limits.max_pause_minutes)
            if not 0 < minutes <= limits.max_pause_minutes:
                raise ActionError(f"una pausa dura como mucho {limits.max_pause_minutes:g} minutos")
            return Requirement("free", f"pausar «{session.name}» {minutes:g} min")
        if kind == "session_resume":
            if session.pause_started is None:
                raise ActionError("la sesión no está en pausa")
            return Requirement("free", f"volver a «{session.name}»")
        # session_stop. Terminar lo que te comprometiste a hacer es gratis; rendirse antes, no.
        if session.mode == "stopwatch":
            done = session.active_seconds(now)
            if done < session.min_s:
                left = format_duration(session.min_s - done)
                return Requirement(
                    "refused",
                    f"rendirte en «{session.name}»",
                    reason=f"te comprometiste a {format_duration(session.min_s)} como mínimo: faltan {left}",
                )
            return Requirement("free", f"terminar «{session.name}»")
        description = f"rendirte en «{session.name}» antes de tiempo"
        if session.rigidity == "locked":
            end = session.ends_at(now)
            when = datetime.fromtimestamp(end, self._tz).strftime("%H:%M") if end else "que acabe"
            return Requirement("refused", description, reason=f"«{session.name}» es locked: acaba a las {when}, no antes")
        if session.rigidity == "none":
            return Requirement("free", description)
        if session.rigidity == "delay":
            return Requirement("wait", description, seconds=session.delay_minutes * 60)
        return Requirement("challenge", description, challenge=session.challenge or self.config.friction.config_challenge)

    def _session_execute(self, action: Json) -> str:
        kind = action.get("kind")
        now = self.clock.time()
        with self.api_store() as store:
            if kind == "session_start":
                try:
                    session = build_session(action.get("session") or {}, self.config, now)
                except SessionError as exc:
                    raise ActionError(str(exc)) from exc
                with self._lock:
                    if self._session is not None:
                        raise ActionError("ya hay una sesión en marcha")
                    session.id = store.add_session(session)
                    self._session = session
                    self._session_phase = None
                self._queue_event("sesion_empieza", {"id": session.id, "sesion": session.describe()})
                end = session.ends_at(now)
                until = f" Acaba a las {datetime.fromtimestamp(end, self._tz):%H:%M}." if end else ""
                self.notifier(f"STAY HARD: empieza «{session.name}»", f"{session.describe()}.{until} Nadie lo va a hacer por ti.", "normal")
                return f"Sesión en marcha: {session.describe()}.{until}"
            with self._lock:
                session = self._session
            if session is None or action.get("session_id") not in (None, session.id):
                raise ActionError("esa sesión ya terminó")
            if kind == "session_stop":
                done = session.mode == "stopwatch" and session.active_seconds(now) >= session.min_s
                if not self._end_session(session, "completada" if done else "parada", now, store):
                    raise ActionError("esa sesión ya terminó")
                lasted = format_duration(session.active_seconds(now))
                if done:
                    return f"Hecho: «{session.name}», {lasted}. Eso ya no te lo quita nadie."
                return f"Te has rendido en «{session.name}» a los {lasted}. Queda registrado."
            if kind == "session_extend":
                minutes = float(action.get("minutes") or 10)
                with self._lock:
                    session.planned_s = (session.planned_s or 0) + minutes * 60
                store.save_session_state(session)
                self._queue_event("sesion_alargada", {"id": session.id, "minutos": minutes})
                end = session.ends_at(now) or now
                return f"«{session.name}» alargada {minutes:g} min: acaba a las {datetime.fromtimestamp(end, self._tz):%H:%M}."
            if kind == "session_pause":
                limits = self.config.sessions
                minutes = float(action.get("minutes") or limits.max_pause_minutes)
                with self._lock:
                    if session.pause_auto:
                        session.end_pause(now)  # estabas aquí: se acaba la congelación
                    if session.pause_started is not None or session.pauses_used >= limits.max_pauses:
                        raise ActionError("no quedan pausas o ya estás en una")
                    session.start_pause(now, minutes)
                store.add_pause(session.id, now, minutes)
                store.save_session_state(session)
                left = limits.max_pauses - session.pauses_used
                left_text = "no te quedan más" if left == 0 else f"te queda {left}" if left == 1 else f"te quedan {left}"
                self._queue_event("pausa_empieza", {"sesion": session.id, "minutos": minutes})
                self.notifier(
                    f"STAY HARD: pausa de {minutes:g} min",
                    f"En esta sesión {left_text}. Aléjate de la pantalla.",
                    "normal",
                )
                return (
                    f"Pausa de {minutes:g} min ({left_text}). Mientras dura, la sesión no bloquea"
                    + (" (los horarios activos, sí)." if self._active_schedules else ".")
                )
            if kind == "session_resume":
                with self._lock:
                    if session.pause_started is None:
                        raise ActionError("la sesión no está en pausa")
                    was_frozen = session.pause_auto
                    session.end_pause(now)
                if not was_frozen:
                    store.close_pause(session.id, now)
                store.save_session_state(session)
                self._queue_event("pausa_termina", {"sesion": session.id, "antes_de_tiempo": True})
                return f"De vuelta a «{session.name}»."
        raise ActionError(f"acción desconocida «{kind}»")

    def session_info(self) -> Json:
        """Todo lo que enseña `focus session`: la sesión, lo que cuesta pararla y la última."""
        now = self.clock.time()
        with self._lock:
            session = self._session
        stop: Json | None = None
        if session is not None:
            try:
                req = self._session_requirement({"kind": "session_stop"})
                stop = {"kind": req.kind, "reason": req.reason, "seconds": req.seconds, "challenge": req.challenge}
            except ActionError:
                stop = None
        with self.api_store() as store:
            last = store.last_session()
        limits = self.config.sessions
        return {
            "ok": True,
            "now": now,
            "session": session.public(now) if session is not None else None,
            "stop": stop,
            "last": session_row_json(last, now) if last is not None else None,
            "limits": {"max_pauses": limits.max_pauses, "max_pause_minutes": limits.max_pause_minutes},
        }

    # -- fase 7: vigilar la vigilancia ---------------------------------------------------------
    def _guard(self, wall: float, mono: float) -> None:
        if not self.guard:
            return
        with self._lock:
            window = self._last_window
        self._guard_browser(window, wall, mono)
        if mono >= self._guard_next:
            self._guard_next = mono + GUARD_EVERY
            self._guard_gnome_extension(wall, mono)
        if mono >= self._service_next:
            self._service_next = mono + SERVICE_CHECK_EVERY
            self._guard_service(wall)

    def _guard_say(self, key: str, mono: float, title: str, body: str, urgency: str = "normal") -> None:
        last = self._guard_notified.get(key)
        if last is None or mono - last >= GUARD_NOTIFY_EVERY:
            self._guard_notified[key] = mono
            self.notifier(title, body, urgency)

    def _guard_browser(self, window: WindowInfo | None, wall: float, mono: float) -> None:
        """Zen delante sin la extensión (desactivada, quitada o ventana privada sin permiso) durante algo estricto."""
        assert self.store is not None and self.window_backend is not None
        with self._lock:
            report = self._browser
            strict = self._policy.strict
        watched = report is not None and mono - report.received_mono <= BROWSER_STALE_AFTER and report.focused
        if not strict or watched:
            self._unwatched_s, self._unwatched_last, self._unwatched_stage = 0.0, None, 0
            return
        if window is None or not self.classifier.is_browser(window):
            self._unwatched_last = None  # el reloj solo corre con Zen delante
            return
        if self._unwatched_last is not None:
            self._unwatched_s += max(0.0, mono - self._unwatched_last)
        self._unwatched_last = mono
        key = window.app_id or window.sandboxed_app_id or window.wm_class or ""
        what = strict[0]
        # La extensión solo existe para Zen: otro navegador de la lista (Firefox) nunca informa.
        zen = "zen" in " ".join(window.identifiers()).lower()
        name = "Zen" if zen else (window.app_name or "Este navegador")
        if self._unwatched_s >= UNWATCHED_WARN and self._unwatched_stage < 1:
            self._unwatched_stage = 1
            self.store.log_event(wall, "zen_sin_extension", {"durante": what, "app": name})
            log.warning("%s delante sin la extensión de STAY HARD durante %s.", name, what)
            if zen:
                body = (
                    f"Durante {what}, la extensión de STAY HARD no responde en esta ventana (¿desactivada, o ventana "
                    "privada sin permiso?). Actívala en about:addons o Zen se minimizará y luego se cerrará."
                )
            else:
                body = f"Durante {what}, {name} no tiene la extensión de STAY HARD (solo existe para Zen). Usa Zen o se minimizará y luego se cerrará."
            self.notifier(f"STAY HARD: {name} sin vigilancia", body, "critical")
        try:
            if self._unwatched_s >= UNWATCHED_MINIMIZE and self._unwatched_stage < 2:
                self._unwatched_stage = 2
                count = self.window_backend.minimize_app(key) if key else 0
                self.store.log_event(wall, "zen_minimizado", {"durante": what, "app": name, "ventanas": count})
            elif self._unwatched_s >= UNWATCHED_CLOSE and (self._unwatched_closed is None or mono - self._unwatched_closed >= 60):
                self._unwatched_closed = mono
                count = self.window_backend.close_app(key) if key else 0
                self.store.log_event(wall, "zen_cerrado", {"durante": what, "app": name, "ventanas": count})
                log.warning("%s cerrado: seguía sin la extensión durante %s.", name, what)
                self.notifier(f"STAY HARD: {name} cerrado", f"Seguía sin la extensión de STAY HARD durante {what}.", "critical")
        except BackendUnavailable as exc:
            self._warn("zen-guard", f"no puedo minimizar ni cerrar Zen: {exc}", False)

    def _guard_gnome_extension(self, wall: float, mono: float) -> None:
        """Si desactivan (o borran) la extensión de GNOME, se vuelve a poner. Durante algo locked, sin ella, pantalla bloqueada."""
        assert self.store is not None and self.idle_backend is not None
        control = self.extension_control
        if control is None:
            return
        fixes: list[str] = []
        try:
            if not control.user_extensions_enabled():
                control.set_user_extensions_enabled(True)
                fixes.append("las extensiones de GNOME estaban desactivadas: activadas otra vez")
            info = control.info()
            if not info:
                if self._reinstall_gnome_extension():
                    fixes.append("la extensión no estaba instalada: reinstalada (cargará al volver a entrar en la sesión)")
            elif not info.get("enabled") or int(info.get("state") or 0) != 1:
                if control.enable():
                    fixes.append("la extensión estaba desactivada: activada otra vez")
                elif info.get("error"):
                    fixes.append(f"la extensión da un error: {info.get('error')}")
        except BackendUnavailable:
            return  # GNOME Shell no contesta: no hay nada que arreglar desde aquí
        if fixes:
            self.store.log_event(wall, "extension_gnome_reparada", {"arreglos": fixes})
            log.warning("Extensión de GNOME: %s", "; ".join(fixes))
            self._guard_say("gnome", mono, "STAY HARD: alguien tocó la extensión de GNOME", "; ".join(fixes).capitalize() + ".")
        with self._lock:
            locked = self._policy.locked
        down = "window" in self._active_warnings
        if not down:
            self._gnome_down_since = None
            return
        if self._gnome_down_since is None:
            self._gnome_down_since = mono
        if locked and mono - self._gnome_down_since >= GNOME_LOCK_AFTER and (
            self._gnome_lock_last is None or mono - self._gnome_lock_last >= GNOME_LOCK_EVERY
        ):
            self._gnome_lock_last = mono
            if self.idle_backend.lock_screen():
                self.store.log_event(wall, "pantalla_bloqueada", {"motivo": "sin extensión de GNOME", "durante": locked[0]})
                log.warning("Pantalla bloqueada: sin la extensión de GNOME durante %s.", locked[0])
                self.notifier(
                    "STAY HARD: pantalla bloqueada",
                    f"Sin la extensión de GNOME no veo qué haces durante {locked[0]}, que es locked.",
                    "critical",
                )

    def _reinstall_gnome_extension(self) -> bool:
        """Vuelve a copiar la extensión desde el proyecto si alguien borró su carpeta."""
        source = Path(__file__).resolve().parent.parent / "gnome-extension" / "stayhard@focus.local"
        target = self.gnome_extensions_dir / "stayhard@focus.local"
        if not source.is_dir() or target.exists():
            return False
        import shutil

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
        return True

    def _guard_service(self, wall: float) -> None:
        """Bajo systemd: si alguien desactiva, cambia, borra o enmascara la unidad, se deja como estaba."""
        assert self.store is not None
        if not self.guard or not os.environ.get("INVOCATION_ID") or not self.serve:
            return
        from . import service

        try:
            fixes = service.repair(Path(__file__).resolve().parent.parent)
        except OSError as exc:
            self._warn("service-guard", f"no puedo revisar el servicio de systemd: {exc}", False)
            return
        if fixes:
            self.store.log_event(wall, "servicio_reparado", {"arreglos": fixes})
            log.warning("Servicio de systemd: %s", "; ".join(fixes))
            self.notifier("STAY HARD: alguien tocó el servicio", "; ".join(fixes).capitalize() + ".", "normal")

    # -- panel web: estadísticas ----------------------------------------------------------------
    def _live_segment(self, day: str) -> Segment | None:
        """El tramo abierto ahora (se guarda cada 15 s): se suma en vivo para no ir con retraso."""
        current = self.tracker.current
        return current if current is not None and current.day == day else None

    def _day_totals_live(self, store: Store, day: str) -> dict[str, float]:
        live = self._live_segment(day)
        totals = store.day_totals(day, exclude_id=live.db_id if live is not None else None)
        if live is not None:
            key = live.activity.category.value
            totals[key] = totals.get(key, 0.0) + live.duration
        return totals

    def _parse_day(self, raw: Any, today: str) -> date:
        try:
            return date.fromisoformat(str(raw or today))
        except ValueError as exc:
            raise ActionError("día no válido: usa AAAA-MM-DD") from exc

    def stats_day(self, data: Json) -> Json:
        """Un día para el panel: totales, presupuesto, la tira del día, lo más usado y sesiones."""
        now = self.clock.time()
        today = self._day_of(now)
        try:
            day_date = self._parse_day(data.get("day"), today)
        except ActionError as exc:
            return {"ok": False, "error": str(exc)}
        day = day_date.isoformat()
        start, end = day_bounds(day_date, self._tz, self.config.general.day_starts_at)
        live = self._live_segment(day)
        with self.api_store() as store:
            totals = self._day_totals_live(store, day)
            rows = [dict(row) for row in store.day_intervals(day) if live is None or row["id"] != live.db_id]
            top_apps = store.top_apps(day, 8)
            top_domains = store.top_domains(day, 8)
            sessions = [session_row_json(row, now) for row in store.sessions_between(start, end)]
        if live is not None:
            act = live.activity
            rows.append({"start_ts": live.start, "end_ts": live.end, "category": act.category.value, "app": act.app, "domain": act.domain})
        return {
            "ok": True,
            "day": day,
            "today": day == today,
            "start": start,
            "end": end,
            "now": now,
            "totals": {k: round(v, 1) for k, v in totals.items()},
            "budget": budget_rules.compute(self.config.budget, day, totals).as_json(),
            "timeline": timeline_blocks(rows, name_of=self._label),
            "top_apps": [{"name": a, "label": self._label(a), "category": c, "seconds": round(s)} for a, c, s in top_apps],
            "top_domains": [{"name": d, "category": c, "seconds": round(s)} for d, c, s in top_domains],
            "sessions": sessions,
        }

    def stats_week(self, data: Json) -> Json:
        """Los 7 días que acaban en `end` (hoy si no se dice): totales, presupuesto y sesiones."""
        now = self.clock.time()
        today = self._day_of(now)
        try:
            last = self._parse_day(data.get("end"), today)
        except ActionError as exc:
            return {"ok": False, "error": str(exc)}
        days = [(last - timedelta(days=offset)) for offset in range(6, -1, -1)]
        keys = [d.isoformat() for d in days]
        out = []
        with self.api_store() as store:
            for day_date, key in zip(days, keys, strict=True):
                totals = self._day_totals_live(store, key)
                start, end = day_bounds(day_date, self._tz, self.config.general.day_starts_at)
                sessions = [session_row_json(row, now) for row in store.sessions_between(start, end)]
                budget = budget_rules.compute(self.config.budget, key, totals).as_json()
                out.append(
                    {
                        "day": key,
                        "weekday": day_date.weekday(),
                        "today": key == today,
                        "future": key > today,
                        "totals": {k: round(v, 1) for k, v in totals.items()},
                        "budget": budget,
                        "sessions": len(sessions),
                        "sessions_done": sum(1 for s in sessions if s["end_reason"] == "completada"),
                        "focus_s": round(sum(s["active_s"] for s in sessions)),
                    }
                )
            top_apps = store.top_over_days(keys, "app", 8)
            top_domains = store.top_over_days(keys, "domain", 8)
        return {
            "ok": True,
            "days": out,
            "top_apps": [{"name": a, "label": self._label(a), "category": c, "seconds": round(s)} for a, c, s in top_apps],
            "top_domains": [{"name": d, "category": c, "seconds": round(s)} for d, c, s in top_domains],
        }

    # -- panel web: reglas y config.yaml -------------------------------------------------------
    def config_info(self) -> Json:
        with self._lock:
            config = self.config
            pending = self._pending
        try:
            text = self.paths.config_file.read_text(encoding="utf-8")
        except OSError:
            text = config.text
        return {
            "ok": True,
            "path": str(self.paths.config_file),
            "text": text,
            "pending": list(pending.relaxations) if pending is not None else [],
            "pending_detail": pending.public(self.clock.time()) if pending is not None else None,
            "file_differs": sha256_text(text) != config.sha256,
            "blocked": {"domains": list(config.blocked_domains), "apps": list(config.blocked_apps)},
            "budget": {
                "daily_minutes": config.budget.daily_minutes,
                "earn_every_productive_minutes": config.budget.earn_every_productive_minutes,
                "max_earned_minutes": config.budget.max_earned_minutes,
            },
            "profiles": [
                {
                    "name": p.name,
                    "block_categories": [c.value for c in p.block_categories],
                    "block_domains": list(p.block_domains),
                    "block_apps": list(p.block_apps),
                    "budget_zero": p.budget_zero,
                    "only_productive": p.only_productive,
                }
                for p in config.profiles
            ],
            "challenges": [{"name": c.name, "describe": c.describe()} for c in config.challenges],
            "friction": {
                "config": config.friction.config,
                "config_challenge": config.friction.config_challenge,
                "escalate": config.friction.escalate,
            },
            "sessions": dataclasses.asdict(config.sessions),
            "rules": [
                {
                    "name": r.name,
                    "category": r.category.value,
                    "apps": list(r.apps),
                    "domains": list(r.domains),
                    "title": r.title.pattern if r.title is not None else None,
                    "url": r.url.pattern if r.url is not None else None,
                }
                for r in config.rules
            ],
        }

    def _write_config_file(self, text: str) -> None:
        """Escribe config.yaml de una vez (un archivo temporal y un cambio de nombre), con permisos 600."""
        path = self.paths.config_file
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)

    def config_save(self, data: Json) -> Json:
        """Guarda config.yaml desde el panel. Lo que relaja queda pendiente, igual que al editarlo a mano."""
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "falta el texto de config.yaml"}
        try:
            new = parse_config(text)
        except ConfigError as exc:
            return {"ok": False, "error": "config.yaml tiene errores: no se ha guardado", "problems": exc.problems}
        return self._store_config_text(text, new, "config_guardada_panel")

    def _store_config_text(self, text: str, new: Config, event: str) -> Json:
        """Escribe config.yaml y dice si se aplica ya o queda pendiente (lo decide la recarga)."""
        with self._config_lock:
            self._write_config_file(text)
        with self._lock:
            current = self.config
        items = self._relaxations(current, new)
        texts = [r.text for r in items]
        self.request_reload()
        self._queue_event(event, {"relaja": texts})
        if not items:
            return {"ok": True, "message": "Guardado. Se aplica en un segundo."}
        hard = [r.text for r in items if r.hard]
        if hard:
            return {
                "ok": True,
                "pending": texts,
                "quarantine": hard,
                "message": f"Guardado, pero {hard[0]}{' (y más)' if len(hard) > 1 else ''}: cuarentena de 3 días y "
                "luego un desafío duro. Lo que endurece, si había algo, también espera: guárdalo aparte.",
            }
        if self._free_to_relax(current):
            return {"ok": True, "message": "Guardado. Relaja algo, pero friction.config es none: se aplica ya."}
        return {
            "ok": True,
            "pending": texts,
            "message": "Guardado, pero relaja: " + "; ".join(texts) + ". No se aplica hasta superar el desafío.",
        }

    # -- panel web: el menú de Ajustes ----------------------------------------------------------
    def settings_info(self) -> Json:
        with self._lock:
            config = self.config
            pending = self._pending
        return {
            "ok": True,
            "groups": settings_menu.describe(config),
            "pending": list(pending.relaxations) if pending is not None else [],
            "pending_detail": pending.public(self.clock.time()) if pending is not None else None,
        }

    def settings_save(self, data: Json) -> Json:
        """Guarda los ajustes cambiados en el formulario, editando solo esos valores de config.yaml."""
        changes = data.get("changes")
        if not isinstance(changes, dict) or not changes:
            return {"ok": False, "error": "no has cambiado nada"}
        with self._lock:
            applied = self.config
        try:
            file_text = self.paths.config_file.read_text(encoding="utf-8")
            base = parse_config(file_text)
        except OSError:
            file_text, base = applied.text, applied
        except ConfigError:
            return {"ok": False, "error": "config.yaml tiene errores ahora mismo: arréglalo en la pestaña Reglas"}
        typed: dict[tuple[str, ...], Any] = {}
        try:
            for key, raw in changes.items():
                setting = settings_menu.BY_KEY.get(str(key))
                if setting is None:
                    return {"ok": False, "error": f"no existe el ajuste «{key}»"}
                value = settings_menu.coerce(setting, raw, base)
                if settings_menu.read(base, setting.path) != value:
                    typed[setting.path] = value
            if not typed:
                return {"ok": True, "message": "No has cambiado nada."}
            text = file_text
            for path, value in typed.items():
                text = settings_menu.set_value(text, path, value)
        except settings_menu.SettingsError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            new = parse_config(text)
        except ConfigError as exc:
            return {"ok": False, "error": "no se pudo guardar", "problems": exc.problems}
        if not settings_menu.same_except(base, new, typed):
            return {"ok": False, "error": "al guardarlo cambiaba algo más de config.yaml: cámbialo en la pestaña Reglas"}
        return self._store_config_text(text, new, "ajustes_guardados")

    def config_revert(self, data: Json) -> Json:
        """Deshace lo pendiente: config.yaml vuelve a ser el aplicado. Endurece, así que es gratis."""
        with self._config_lock:
            with self._lock:
                applied = self.config
                had = self._pending
            if had is None:
                return {"ok": True, "message": "No hay nada pendiente que deshacer."}
            self._write_config_file(applied.text)
            with self._lock:
                self._pending = None
            self._clear_quarantine(self.clock.time())
        self.request_reload()
        self._queue_event("pendiente_deshecho", {"relajaba": list(had.relaxations)})
        return {"ok": True, "message": "Deshecho: config.yaml vuelve a estar como está aplicado. No ha pasado nada."}

    def block_list(self) -> Json:
        with self._lock:
            config = self.config
        return {"ok": True, "domains": list(config.blocked_domains), "apps": list(config.blocked_apps)}

    def block_add(self, data: Json) -> Json:
        """Añade un dominio a la lista prohibida: en config.yaml y, como endurece, ya mismo."""
        try:
            domain = normalize_domain(str(data.get("domain") or ""))
        except BlockError as exc:
            return {"ok": False, "error": str(exc)}
        now = self.clock.time()
        with self._config_lock:
            with self._lock:
                applied = self.config
                pending = self._pending
            already = covered_by(domain, applied.blocked_domains)
            if already is not None:
                return {"ok": True, "already": True, "message": f"{domain} ya está prohibido (por {already})."}
            try:
                file_text = self.paths.config_file.read_text(encoding="utf-8")
            except OSError:
                file_text = applied.text
            try:
                new_applied_text = add_blocked_domain(applied.text, domain)
                new_file_text = new_applied_text if file_text == applied.text else add_blocked_domain(file_text, domain)
                new_applied = parse_config(new_applied_text)
                new_file = parse_config(new_file_text)
            except (BlockError, ConfigError) as exc:
                reason = exc.problems[0] if isinstance(exc, ConfigError) else str(exc)
                return {"ok": False, "error": f"no sé añadirlo solo ({reason}): ponlo a mano en blocked.domains de config.yaml"}
            if not _only_blocked_domain_added(applied, new_applied, domain):
                return {"ok": False, "error": "al añadirlo cambiaba algo más de config.yaml: ponlo a mano en blocked.domains"}
            self._write_config_file(new_file_text)
            with self.api_store() as store:
                store.log_config_change(now, new_applied.sha256, "applied", f"focus block add {domain}", new_applied_text)
            self._apply_config(new_applied)
            if pending is not None:
                self._refresh_pending(new_applied, new_file, now)
        self._queue_event("bloqueo_anadido", {"dominio": domain})
        log.warning("Añadido a la lista prohibida: %s", domain)
        return {"ok": True, "message": f"{domain} está en la lista prohibida desde ya (y en config.yaml)."}

    # -- preferencias del panel (sin fricción: no relajan ninguna regla) -------------------------
    def _prefs(self) -> dict[str, Any]:
        with self._lock:
            cached = self._prefs_cache
        if cached is not None:
            return cached
        try:
            with self.api_store() as store:
                stored = store.prefs()
        except Exception:  # noqa: BLE001 - sin base de datos, las de serie
            stored = {}
        cached = prefs_rules.merged(stored)
        with self._lock:
            self._prefs_cache = cached
        return cached

    def _sound(self, kind: str) -> None:
        if self._prefs().get("sounds"):
            try:
                self.player(kind)
            except Exception:  # noqa: BLE001 - un sonido nunca tumba el vigilante
                log.info("No se pudo sonar «%s»", kind)

    def prefs_info(self) -> Json:
        return {
            "ok": True,
            "prefs": self._prefs(),
            "panels": [{"id": pid, "label": label} for pid, label in prefs_rules.HOY_PANELS],
            "accents": list(prefs_rules.ACCENTS),
            "text_sizes": list(prefs_rules.TEXT_SIZES),
            "today": self.today(),
        }

    def prefs_save(self, data: Json) -> Json:
        try:
            changes = prefs_rules.clean(data.get("prefs") if isinstance(data, dict) else None)
        except prefs_rules.PrefsError as exc:
            return {"ok": False, "error": str(exc)}
        with self.api_store() as store:
            store.set_prefs(changes, self.clock.time())
            stored = store.prefs()
        with self._lock:
            self._prefs_cache = prefs_rules.merged(stored)
        self._queue_event("preferencias", {"claves": sorted(changes)})
        return {"ok": True, "prefs": self._prefs_cache, "message": "Guardado."}

    # -- lo de más en Hoy: objetivo, rachas, comparación y tu mejor hora ---------------------------
    def _productive_until(self, store: Store, day: date, seconds_in: float) -> float:
        """Segundos productivos de `day` en sus primeros `seconds_in` segundos."""
        start, _ = day_bounds(day, self._tz, self.config.general.day_starts_at)
        limit = start + seconds_in
        total = 0.0
        for row in store.day_intervals(day.isoformat()):
            if row["category"] != "productive":
                continue
            total += max(0.0, min(row["end_ts"], limit) - max(row["start_ts"], start))
        return total

    def stats_extra(self, data: Json) -> Json:
        now = self.clock.time()
        today_key = self._day_of(now)
        today = date.fromisoformat(today_key)
        prefs = self._prefs()
        goal_s = float(prefs["goal_hours"]) * 3600
        start_today, _ = day_bounds(today, self._tz, self.config.general.day_starts_at)
        elapsed = max(0.0, now - start_today)
        with self.api_store() as store:
            totals_today = self._day_totals_live(store, today_key)
            productive_today = totals_today.get("productive", 0.0)
            # Rachas: hacia atrás desde ayer; hoy cuenta si ya lo has cumplido.
            first = (today - timedelta(days=365)).isoformat()
            with_data = set(store.days_with_data(first))
            goal_run = budget_run = 0
            goal_alive = budget_alive = True
            best = current = 0
            history: list[bool] = []
            for back in range(1, 366):
                day = today - timedelta(days=back)
                key = day.isoformat()
                if key not in with_data:
                    met = inside = False
                else:
                    totals = store.day_totals(key)
                    met = totals.get("productive", 0.0) >= goal_s
                    budget = budget_rules.compute(self.config.budget, key, totals)
                    inside = budget.used_s <= budget.total_s
                history.append(met)
                if goal_alive and met:
                    goal_run += 1
                else:
                    goal_alive = False
                if budget_alive and inside:
                    budget_run += 1
                else:
                    budget_alive = False
            met_today = productive_today >= goal_s
            budget_today = budget_rules.compute(self.config.budget, today_key, totals_today)
            inside_today = budget_today.used_s <= budget_today.total_s
            for met in [*reversed(history), met_today]:
                current = current + 1 if met else 0
                best = max(best, current)
            # Hoy contra ayer y contra la media de los últimos 7 días, a la misma hora del día.
            yesterday = self._productive_until(store, today - timedelta(days=1), elapsed)
            past = [
                self._productive_until(store, today - timedelta(days=back), elapsed)
                for back in range(1, 8)
                if (today - timedelta(days=back)).isoformat() in with_data
            ]
            # Tu mejor hora: lo productivo de los últimos 28 días, por hora del reloj.
            since = now - 28 * 86400
            hours = [0.0] * 24
            for row in store.productive_by_hour(since):
                a, b = max(row["start_ts"], since), row["end_ts"]
                while a < b:
                    moment = datetime.fromtimestamp(a, self._tz)
                    next_hour = (moment.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()
                    chunk = min(b, next_hour) - a
                    hours[moment.hour] += chunk
                    a += chunk
            days_28 = len([d for d in with_data if d >= (today - timedelta(days=28)).isoformat()]) or 1
        best_hour = max(range(24), key=lambda h: hours[h]) if any(hours) else None
        return {
            "ok": True,
            "day": today_key,
            "goal_s": goal_s,
            "productive_s": round(productive_today),
            "streak": {
                "goal": goal_run + (1 if met_today else 0),
                "goal_today": met_today,
                "goal_best": best,
                "budget": budget_run + (1 if inside_today else 0),
                "budget_today": inside_today,
            },
            "compare": {
                "elapsed_s": round(elapsed),
                "today_s": round(productive_today),
                "yesterday_s": round(yesterday),
                "yesterday_data": (today - timedelta(days=1)).isoformat() in with_data,
                "avg_s": round(sum(past) / len(past)) if past else None,
                "avg_days": len(past),
            },
            "hours": [round(h / days_28) for h in hours],
            "best_hour": best_hour,
        }

    # -- acciones con fricción ------------------------------------------------------------------
    @contextlib.contextmanager
    def api_store(self) -> Iterator[Store]:
        """Una conexión propia a SQLite para los hilos de la API (no pueden usar la del bucle)."""
        store = Store(self.paths.db_file)
        try:
            yield store
        finally:
            store.close()

    def today(self) -> str:
        return self._day_of(self.clock.time())

    def texts(self) -> list[str]:
        if self._texts is None:
            self._texts = load_texts(self.paths.config_dir / "textos.txt")
        return self._texts

    def notice_friction(self, description: str) -> None:
        self._queue_event("friccion_pedida", {"para": description})
        self.notifier("STAY HARD: ¿TE ESTÁS ECHANDO ATRÁS?", f"Alguien quiere {description}. Tendrá que ganárselo.", "normal")

    def _find_schedule(self, action: Json) -> Schedule:
        try:
            schedule_id = int(action.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ActionError("falta el número del horario") from exc
        with self._lock:
            found = next((s for s in self._schedules if s.id == schedule_id), None)
        if found is None:
            raise ActionError(f"no hay ningún horario con el número {schedule_id} (míralos con focus schedule list)")
        return found

    def _cost(self, schedule: Schedule, description: str, active: bool) -> Requirement:
        config = self.config
        if schedule.rigidity == "none":
            return Requirement("free", description)
        if schedule.rigidity == "delay":
            return Requirement("wait", description, seconds=schedule.delay_minutes * 60)
        if schedule.rigidity == "locked" and active:
            window = schedule.current(self.clock.time(), self._tz)
            when = datetime.fromtimestamp(window[1], self._tz).strftime("%H:%M") if window else "que termine"
            return Requirement(
                "refused",
                description,
                reason=f"«{schedule.name}» es locked y está activo hasta las {when}: no hay forma de quitarlo antes",
            )
        return Requirement("challenge", description, challenge=schedule.challenge or config.friction.config_challenge)

    def requirement_for(self, action: Json) -> Requirement:
        """Qué cuesta hacer `action`. Lanza ActionError si la acción no tiene sentido."""
        kind = action.get("kind")
        config = self.config
        now = self.clock.time()
        if kind == "practice":
            name = str(action.get("challenge") or config.friction.config_challenge)
            if config.challenge(name) is None:
                raise ActionError(f"no existe el desafío «{name}»")
            return Requirement("challenge", f"practicar el desafío «{name}»", challenge=name)
        if isinstance(kind, str) and kind.startswith("session_"):
            return self._session_requirement(action)
        if kind == "schedule_add":
            schedule = self._schedule_from_json(action.get("schedule"))
            return Requirement("free", f"crear el horario {schedule.summary()}")
        if kind == "config_apply":
            with self._lock:
                pending = self._pending
                locked = self._policy.locked
            if pending is None:
                raise ActionError("no hay cambios pendientes en config.yaml")
            description = "aplicar config.yaml (" + "; ".join(pending.relaxations) + ")"
            if locked:
                return Requirement(
                    "refused", description, reason=f"{locked[0]} es locked y está en marcha: espera a que termine"
                )
            if pending.hard:
                with self._lock:
                    session = self._session
                    strict = self._policy.strict
                if session is not None:
                    return Requirement(
                        "refused", description, reason=f"estás en «{session.name}»: esto no se toca en mitad de una sesión"
                    )
                if strict:
                    return Requirement("refused", description, reason=f"{strict[0]} está en marcha: espera a que acabe")
                ready = pending.ready_at or now
                if now < ready:
                    return Requirement(
                        "refused",
                        description,
                        reason=f"está en cuarentena hasta {self._when(ready)} (quedan {format_duration(ready - now)}). "
                        "Si lo deshaces antes, no pasa nada",
                    )
                return Requirement("challenge", description, challenge="cuarentena", hard=True)
            friction = config.friction
            if friction.config == "none":
                return Requirement("free", description)
            if friction.config == "delay":
                return Requirement("wait", description, seconds=friction.config_delay_minutes * 60)
            return Requirement("challenge", description, challenge=friction.config_challenge)
        if kind in ("schedule_rm", "schedule_skip", "schedule_edit"):
            schedule = self._find_schedule(action)
            active = schedule.active(now, self._tz) is not None
            if kind == "schedule_rm":
                return self._cost(schedule, f"borrar el horario «{schedule.name}»", active)
            if kind == "schedule_skip":
                if not active:
                    raise ActionError(f"«{schedule.name}» no está activo ahora: no hay nada que saltarse")
                return self._cost(schedule, f"saltarte «{schedule.name}» hasta que acabe esta vez", active)
            changes = action.get("changes")
            if not isinstance(changes, dict) or not changes:
                raise ActionError("no dices qué cambiar")
            try:
                new = with_changes(schedule, changes)
                new.validate(config)
            except ScheduleError as exc:
                raise ActionError(str(exc)) from exc
            reductions = schedule_reductions(schedule, new, config)
            if not reductions:
                return Requirement("free", f"cambiar «{schedule.name}» (sin relajar nada)")
            return self._cost(schedule, f"cambiar «{schedule.name}» ({'; '.join(reductions)})", active)
        raise ActionError(f"acción desconocida «{kind}»")

    def _schedule_from_json(self, data: Any) -> Schedule:
        if not isinstance(data, dict):
            raise ActionError("faltan los datos del horario")
        try:
            schedule = Schedule(
                id=0,
                name=str(data.get("name") or "").strip(),
                days=parse_days(str(data.get("days") or "")),
                start=parse_clock(str(data.get("start") or "")),
                end=parse_clock(str(data.get("end") or "")),
                profile=str(data.get("profile") or "estudio"),
                rigidity=str(data.get("rigidity") or "none"),
                delay_minutes=float(data.get("delay_minutes") or 10),
                challenge=str(data["challenge"]) if data.get("challenge") else None,
            )
            schedule.validate(self.config)
        except (ScheduleError, ValueError) as exc:
            raise ActionError(str(exc)) from exc
        return schedule

    def execute_action(self, action: Json) -> str:
        """Hace la acción (ya pagada la fricción). Devuelve un mensaje para enseñar."""
        kind = action.get("kind")
        now = self.clock.time()
        if kind == "practice":
            return "Desafío superado. Era de práctica: no cambia nada ni cuenta para la escalada."
        if kind == "config_apply":
            return self._apply_pending(now)
        if isinstance(kind, str) and kind.startswith("session_"):
            return self._session_execute(action)
        with self.api_store() as store:
            if kind == "schedule_add":
                schedule = self._schedule_from_json(action.get("schedule"))
                schedule_id = store.add_schedule(schedule, now)
                self._reload_schedules(store)
                self._queue_event("horario_creado", {"id": schedule_id, "horario": schedule.summary()})
                return f"Horario {schedule_id} creado: {schedule.summary()}."
            schedule = self._find_schedule(action)
            if kind == "schedule_rm":
                store.delete_schedule(schedule.id, now)
                self._reload_schedules(store)
                self._queue_event("horario_borrado", {"id": schedule.id, "horario": schedule.summary()})
                return f"Horario «{schedule.name}» borrado."
            if kind == "schedule_skip":
                window = schedule.current(now, self._tz)
                if window is None:
                    raise ActionError(f"«{schedule.name}» ya no está activo")
                store.skip_schedule(schedule.id, window[1], now)
                self._reload_schedules(store)
                self._queue_event("horario_saltado", {"id": schedule.id, "hasta": window[1]})
                until = datetime.fromtimestamp(window[1], self._tz).strftime("%H:%M")
                return f"Te saltas «{schedule.name}» hasta las {until}. Queda registrado."
            if kind == "schedule_edit":
                try:
                    new = with_changes(schedule, action.get("changes") or {})
                    new.validate(self.config)
                except ScheduleError as exc:
                    raise ActionError(str(exc)) from exc
                store.update_schedule(new, now)
                self._reload_schedules(store)
                self._queue_event("horario_cambiado", {"id": schedule.id, "antes": schedule.summary(), "ahora": new.summary()})
                return f"Horario cambiado: {new.summary()}."
        raise ActionError(f"acción desconocida «{kind}»")

    def _apply_pending(self, now: float) -> str:
        with self._lock:
            pending = self._pending
        if pending is None:
            raise ActionError("ya no hay cambios pendientes")
        try:
            text = self.paths.config_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise ActionError(f"no puedo leer config.yaml: {exc}") from exc
        if sha256_text(text) != pending.config.sha256:
            raise ActionError("config.yaml ha cambiado mientras hacías el desafío: vuelve a pedirlo")
        old = self.config
        with self.api_store() as store:
            store.log_config_change(
                now, pending.config.sha256, "applied", "tras superar la fricción: " + "; ".join(pending.relaxations), text
            )
        self._apply_config(pending.config)
        with self._lock:
            self._pending = None
        self._clear_quarantine(now)
        if self.serve and pending.config.server.port != old.server.port and self.server_port is None:
            self.request_reload()  # el puerto nuevo lo abre el bucle principal
        return "Cambios de config.yaml aplicados. Queda registrado."

    def action_start(self, data: Json) -> Json:
        action = data.get("action")
        if not isinstance(action, dict):
            return {"ok": False, "error": "falta la acción"}
        return self.actions.start(action)

    def action_step(self, data: Json) -> Json:
        return self.actions.step(data)

    def action_cancel(self, data: Json) -> Json:
        return self.actions.cancel(data)

    # -- eventos que llegan de otros hilos ------------------------------------------
    def _queue_event(self, kind: str, detail: Json | None = None) -> None:
        """Los hilos de la API no pueden tocar SQLite: dejan el evento para el bucle principal."""
        with self._lock:
            self._pending_events.append((self.clock.time(), kind, detail))

    def _flush_events(self) -> None:
        assert self.store is not None
        with self._lock:
            events, self._pending_events = self._pending_events, []
        for ts, kind, detail in events:
            self.store.log_event(ts, kind, detail)

    # -- API: extensión de Zen ------------------------------------------------------
    def handle_report(self, data: Json) -> Json:
        tab = self._without_own_panel(parse_tab(data.get("tab")))
        now_mono, now_wall = self.clock.monotonic(), self.clock.time()
        window = self._browser_window()
        with self._lock:
            previous = self._browser
            classifier = self.classifier
            state = self._budget
            always_blocked = list(self.config.blocked_domains)
            session = self._session
        activity = classifier.classify(window, tab) if tab is not None else None
        private_ok = data.get("private_ok")
        report = BrowserReport(
            received_mono=now_mono,
            received_wall=now_wall,
            focused=bool(data.get("focused")),
            tab=tab,
            ext_version=str(data.get("v") or "")[:20],
            activity=activity,
            private_ok=private_ok if isinstance(private_ok, bool) else None,
        )
        with self._lock:
            self._browser = report
        if previous is None or now_mono - previous.received_mono > BROWSER_STALE_AFTER:
            self._queue_event("extension_conectada", {"version": report.ext_version})
        response: Json = {
            "ok": True,
            "daemon_version": __version__,
            "budget": state.as_json() if state is not None else None,
            "always_blocked": always_blocked,
            "session": session.public(now_wall) if session is not None else None,
        }
        if tab is not None and activity is not None:
            title_fresh = data.get("title_fresh")
            block = self._tab_block(classifier, window, tab, True if title_fresh is None else bool(title_fresh))
            if block is not None:
                self._log_web_block(block, "pestaña")
            response.update(
                category=activity.category.value,
                label=LABELS[activity.category],
                rule=activity.rule,
                domain=activity.domain,
                block=block,
            )
            if (
                block is None
                and activity.category is Category.DISTRACTING
                and state is not None
                and not state.exhausted
                and state.remaining_s < RECHECK_WHEN_LEFT
            ):
                # Quedan menos de 2 min: que la extensión vuelva a preguntar cuando se acaben.
                response["recheck_in_s"] = max(2, int(state.remaining_s) + 1)
        return response

    def _without_own_panel(self, tab: TabInfo | None) -> TabInfo | None:
        """El panel de STAY HARD (127.0.0.1:puerto) cuenta como página interna: nunca se bloquea."""
        if tab is None or tab.domain not in ("127.0.0.1", "localhost"):
            return tab
        try:
            port = urlsplit(tab.url).port
        except ValueError:
            return tab
        own = self.server.port if self.server is not None else self.config.server.port
        return dataclasses.replace(tab, domain="") if port == own else tab

    def check_url(self, data: Json) -> Json:
        """Antes de cargar una web: ¿se puede bloquear ya, sin saber el título?"""
        tab = self._without_own_panel(parse_tab({"url": data.get("url")}))
        if tab is None or not tab.domain:
            return {"ok": True, "block": None, "certain": True}
        window = self._browser_window()
        with self._lock:
            classifier = self.classifier
        activity, certain = classifier.classify_without_title(window, tab)
        if not certain:
            return {"ok": True, "block": None, "certain": False}
        block = self._block_for(activity)
        if block is not None:
            self._log_web_block(block, "antes de cargar")
        return {"ok": True, "block": block, "certain": True}

    # -- API: estado ------------------------------------------------------------------
    def status(self) -> Json:
        now_mono, now_wall = self.clock.monotonic(), self.clock.time()
        with self._lock:
            activity = self._last_activity
            since = self._last_activity_since
            idle_ms = self._last_idle_ms
            report = self._browser
            quit_request = self._quit
            config = self.config
            state = self._budget
            policy = self._policy
            pending = self._pending
            schedules = list(self._schedules)
            session = self._session
        browser: Json = {"seen": report is not None}
        if report is not None:
            age = now_mono - report.received_mono
            browser.update(
                age_s=round(age, 1),
                fresh=age <= BROWSER_STALE_AFTER,
                focused=report.focused,
                private_ok=report.private_ok,
                ext_version=report.ext_version,
                domain=report.tab.domain if report.tab else None,
                audible=report.tab.audible if report.tab else False,
                category=report.activity.category.value if report.activity else None,
                rule=report.activity.rule if report.activity else None,
            )
        quit_info: Json = {"pending": False}
        if quit_request is not None and now_mono <= quit_request.expires_mono:
            quit_info = {"pending": True, "wait_s": round(max(0.0, quit_request.ready_mono - now_mono))}
        return {
            "ok": True,
            "version": __version__,
            "pid": os.getpid(),
            "systemd": bool(os.environ.get("INVOCATION_ID")),
            "now": now_wall,
            "started_at": self._started_wall,
            "activity": None
            if activity is None
            else {
                "category": activity.category.value,
                "label": LABELS[activity.category],
                "counts": activity.category.counts,
                "app": activity.app,
                "app_label": app_label(activity.app),
                "domain": activity.domain,
                "rule": activity.rule,
                "source": activity.source,
                "since": since,
            },
            "idle_ms": idle_ms,
            "idle_limit_ms": int(config.general.idle_minutes * 60_000),
            "browser": browser,
            "budget": state.as_json() if state is not None else None,
            "schedules": self._schedules_json(schedules, now_wall, policy),
            "session": session.public(now_wall) if session is not None else None,
            "pending_config": list(pending.relaxations) if pending is not None else None,
            "pending_detail": pending.public(now_wall) if pending is not None else None,
            "tasks_rev": self.tasks.rev,
            "phone": self.phone.status(),
            "quit": quit_info,
            "quit_wait_minutes": config.general.quit_wait_minutes,
        }

    # -- API: parar (con espera) y reiniciar ---------------------------------------------
    def quit_start(self) -> Json:
        with self._lock:
            locked = self._policy.locked
            until = self._policy.locked_until
        if locked:
            when = datetime.fromtimestamp(until, self._tz).strftime("%H:%M") if until else "que termine"
            return {
                "ok": False,
                "refused": True,
                "error": f"no se puede parar: {locked[0]} es locked y sigue en marcha hasta las {when}",
            }
        now = self.clock.monotonic()
        wait = self.config.general.quit_wait_minutes * 60
        with self._lock:
            request = self._quit
            is_new = request is None or now > request.expires_mono
            if is_new:
                request = QuitRequest(secrets.token_hex(8), now + wait, now + wait + QUIT_CONFIRM_WINDOW)
                self._quit = request
        assert request is not None
        if is_new:
            self._queue_event("parar_pedido", {"espera_s": wait})
            log.warning("Alguien ha pedido parar la vigilancia. Podrá confirmarlo dentro de %s.", format_duration(wait))
            self.notifier(
                "STAY HARD: ¿TE RINDES?",
                f"Alguien ha pedido parar la vigilancia. Hasta dentro de {format_duration(wait)} no podrá.",
                "normal",
            )
        return {
            "ok": True,
            "id": request.id,
            "wait_s": round(max(0.0, request.ready_mono - now)),
            "confirm_window_s": QUIT_CONFIRM_WINDOW,
            "phrase": QUIT_PHRASE,
        }

    def quit_confirm(self, data: Json) -> tuple[int, Json]:
        now = self.clock.monotonic()
        typed = " ".join(str(data.get("phrase") or "").split()).upper()
        with self._lock:
            request = self._quit
            if request is None or data.get("id") != request.id:
                return 409, {"ok": False, "error": "no hay ninguna petición para parar en curso: empieza con focus quit"}
            if now > request.expires_mono:
                self._quit = None
                return 409, {"ok": False, "error": "la petición ha caducado: tardaste demasiado en escribir la frase"}
            if now < request.ready_mono:
                left = round(request.ready_mono - now)
                return 409, {"ok": False, "error": f"todavía no: faltan {format_duration(left)}", "wait_s": left}
            if typed != QUIT_PHRASE:
                return 400, {"ok": False, "error": "la frase no coincide"}
            self._quit = None
            self._exit_code = QUIT_EXIT_CODE
        self._queue_event("parar_confirmado", None)
        log.warning("Vigilancia parada con focus quit.")
        self.stop()
        return 200, {"ok": True}

    def quit_cancel(self) -> Json:
        with self._lock:
            had = self._quit is not None
            self._quit = None
        if had:
            self._queue_event("parar_cancelado", None)
        return {"ok": True, "cancelled": had}

    def restart(self) -> Json:
        """Sale con código 0: systemd lo vuelve a arrancar (sirve para cargar código nuevo)."""
        self._queue_event("reinicio_pedido", None)
        with self._lock:
            self._exit_code = 0
        self.stop()
        return {"ok": True, "will_return": bool(os.environ.get("INVOCATION_ID"))}

    # -- mensajes ---------------------------------------------------------------
    def _report(self, activity: Activity, wall: float) -> None:
        when = datetime.fromtimestamp(wall, self._tz).strftime("%H:%M:%S")
        where = f" ({activity.domain})" if activity.domain else ""
        log.info(
            "%s  %-11s  %s%s  · %s",
            when,
            LABELS[activity.category],
            activity.app,
            where,
            activity.rule,
            extra={"category": activity.category},  # la terminal lo usa para el color
        )

    def _warn(self, key: str, message: str, notify_user: bool) -> None:
        if key in self._active_warnings:
            return
        self._active_warnings.add(key)
        log.warning("%s", message)
        if self.store is not None:
            self.store.log_event(self.clock.time(), "aviso", {"clave": key, "mensaje": message})
        if notify_user:
            self.notifier("STAY HARD no ve lo que haces", message, "normal")

    def _clear_warning(self, key: str) -> None:
        if key in self._active_warnings:
            self._active_warnings.discard(key)
            log.info("Recuperado (%s).", key)
            if self.store is not None:
                self.store.log_event(self.clock.time(), "recuperado", {"clave": key})
