"""Órdenes de terminal `focus …`.

Hasta la fase 2: `app` (la ventana del icono), `status`, `today`, `quit`,
`restart`, `service`, `extension`, `config`, `daemon` y `probe`. El resto de
la lista del encargo (start, stop, schedule, block, pause) llega en las
fases siguientes.
"""

from __future__ import annotations

import argparse
import logging
import textwrap
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import APP_NAME, __version__, service
from .auth import ensure_token
from .backends import BackendUnavailable, IdleBackend, WindowBackend, create_backends
from .branding import banner, random_quote
from .budget import compute as compute_budget
from .classifier import DEFAULT_RULE, Classifier
from .client import ApiClient, DaemonUnavailable, Refused
from .config import (
    RIGIDITIES,
    SESSION_MODES,
    Config,
    ConfigError,
    ensure_config_file,
    example_config_text,
    load_config,
    parse_config,
)
from .daemon import Daemon
from .hosts import render as render_hosts
from .hosts import skipped as hosts_skipped
from .models import LABELS, Category, FocusSnapshot
from .notify import notify
from .paths import Paths
from .schedules import format_days
from .server import PANEL_SECTIONS
from .sessions import session_row_json
from .store import Store
from .tasks import STORES, TasksError, read_gsd, write_copy
from .timeutil import day_bounds, day_key, format_duration, resolve_tz
from .zen import build_xpi, extension_version, find_profile, profile_install

Json = dict[str, Any]
PROJECT_ROOT = Path(__file__).resolve().parent.parent

_CATEGORY_COLORS = {
    Category.PRODUCTIVE: "\033[1;32m",
    Category.NEUTRAL: "\033[1;37m",
    Category.DISTRACTING: "\033[1;33m",
    Category.BLOCKED: "\033[1;31m",
    Category.IDLE: "\033[2m",
    Category.LOCKED: "\033[2m",
    Category.UNKNOWN: "\033[1;35m",
}
_RED = "\033[1;31m"
_YELLOW = "\033[1;33m"
_GREEN = "\033[1;32m"
_WHITE = "\033[1;97m"
_DIM = "\033[2m"
_BOLD = "\033[1m"
_RESET = "\033[0m"
_ORDER = (
    Category.PRODUCTIVE,
    Category.NEUTRAL,
    Category.DISTRACTING,
    Category.BLOCKED,
    Category.IDLE,
    Category.LOCKED,
    Category.UNKNOWN,
)


class _Style:
    """Pone color solo si la salida es una terminal (no al redirigir a un archivo)."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, code: str, text: str) -> str:
        return f"{code}{text}{_RESET}" if self.enabled else text

    def category(self, category: Category, width: int = 0) -> str:
        return self(_CATEGORY_COLORS[category], LABELS[category].ljust(width))


def _style() -> _Style:
    return _Style(sys.stdout.isatty())


class _LogFormatter(logging.Formatter):
    def __init__(self, color: bool) -> None:
        super().__init__("%(message)s")
        self.style_ = _Style(color)

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        category = getattr(record, "category", None)
        if isinstance(category, Category):
            label = LABELS[category]
            message = message.replace(label, self.style_.category(category), 1)
        if record.levelno >= logging.ERROR:
            return self.style_(_RED, f"ERROR: {message}")
        if record.levelno >= logging.WARNING:
            return self.style_(_BOLD, f"AVISO: {message}")
        return message


def _setup_logging(verbose: bool) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_LogFormatter(sys.stderr.isatty()))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO if verbose else logging.WARNING)
    # Las líneas de arranque y parada se ven siempre.
    logging.getLogger("focus.daemon").setLevel(logging.INFO)


def _load_config_or_default(paths: Paths) -> tuple[Config, str | None]:
    """La config del usuario; si no existe o tiene errores, la de ejemplo y el motivo."""
    if not paths.config_file.exists():
        return parse_config(example_config_text()), f"no existe {paths.config_file}; uso la de ejemplo"
    try:
        return load_config(paths.config_file), None
    except ConfigError as exc:
        return parse_config(example_config_text()), f"tu config.yaml tiene errores ({exc.problems[0]}); uso la de ejemplo"


# -- lo que ve el demonio -----------------------------------------------------------
@dataclass
class _Probe:
    snapshot: FocusSnapshot | None  # None si la extensión de GNOME no responde
    error: str | None
    idle_ms: int | None
    locked: bool | None


def _probe_once(window_backend: WindowBackend, idle_backend: IdleBackend) -> _Probe:
    try:
        snapshot = window_backend.focused()
    except BackendUnavailable as exc:
        return _Probe(None, str(exc), None, idle_backend.screen_locked())
    try:
        idle: int | None = idle_backend.idle_ms()
    except BackendUnavailable:
        idle = None
    return _Probe(snapshot, None, idle, snapshot.locked)


def _watch(
    window_backend: WindowBackend,
    idle_backend: IdleBackend,
    classifier: Classifier,
    idle_limit_ms: float,
    style: _Style,
    seconds: float | None,
) -> int:
    """Una línea por segundo con lo que ve el demonio. `seconds=None`: hasta Ctrl+C."""
    end = None if seconds is None else time.monotonic() + seconds
    while end is None or time.monotonic() < end:
        probe = _probe_once(window_backend, idle_backend)
        now = datetime.now().strftime("%H:%M:%S")
        if probe.snapshot is None:
            print(f"{now}  {style.category(Category.UNKNOWN, 11)}  {probe.error}", flush=True)
        elif probe.snapshot.locked:
            print(f"{now}  {style.category(Category.LOCKED, 11)}", flush=True)
        else:
            activity = classifier.classify(probe.snapshot.window)
            idle_txt = f"inactivo {format_duration((probe.idle_ms or 0) / 1000)}"
            if probe.idle_ms is not None and probe.idle_ms >= idle_limit_ms:
                idle_txt = style(_DIM, f"{idle_txt} → no cuenta")
            print(
                f"{now}  {style.category(activity.category, 11)}  {activity.app}  · {activity.rule}  ({idle_txt})",
                flush=True,
            )
        time.sleep(1)
    return 0


# -- focus daemon ---------------------------------------------------------------------
def cmd_daemon(args: argparse.Namespace) -> int:
    _setup_logging(args.verbose)
    return Daemon(Paths.from_env()).run()


# -- focus probe ----------------------------------------------------------------------
def cmd_probe(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    config, note = _load_config_or_default(paths)
    style = _style()
    if note:
        print(style(_DIM, f"({note})"))
    try:
        window_backend, idle_backend = create_backends(config.general.backend)
    except BackendUnavailable as exc:
        print(f"No puedo conectar con el escritorio: {exc}", file=sys.stderr)
        return 1
    classifier = config.classifier()
    idle_limit_ms = config.general.idle_minutes * 60_000

    if args.watch:
        return _watch(window_backend, idle_backend, classifier, idle_limit_ms, style, args.watch)

    probe = _probe_once(window_backend, idle_backend)
    print(style(_RED, f"{APP_NAME} · lo que ve el demonio ahora"))
    if probe.snapshot is None:
        print(f"  {style.category(Category.UNKNOWN)}: {probe.error}")
        locked = {True: "sí", False: "no", None: "no se sabe"}[probe.locked]
        print(f"  Pantalla bloqueada: {locked}")
        return 1
    idle = probe.idle_ms
    rows: list[tuple[str, str]] = []
    window = probe.snapshot.window
    if window is None:
        rows.append(("Ventana", "ninguna (escritorio o vista de actividades)"))
    else:
        rows += [
            ("Ventana", f"{window.app_name or '—'}"),
            ("app_id", window.app_id or "—"),
            ("wm_class", window.wm_class or "—"),
            ("flatpak/snap", window.sandboxed_app_id or "—"),
            ("proceso", f"{window.process or '—'} (pid {window.pid or '—'})"),
            ("título", window.title or "—"),
        ]
    rows.append(("Inactividad", format_duration(idle / 1000) if idle is not None else "no se sabe"))
    rows.append(("Pantalla", "bloqueada" if probe.locked else "desbloqueada"))
    for label, value in rows:
        print(f"  {label:<13} {value}")
    activity = classifier.classify(window)
    print(f"  {'Categoría':<13} {style.category(activity.category)}  · {activity.rule}")
    if idle is not None and idle >= idle_limit_ms:
        print(f"  {'':<13} {style(_DIM, 'ahora mismo no cuenta: llevas demasiado sin tocar nada')}")
    if window is not None:
        print(style(_DIM, f"  Nombres válidos en reglas «app:»: {', '.join(window.identifiers())}"))
    return 0


# -- presupuesto ------------------------------------------------------------------------
def _budget_text(style: _Style, budget: Json) -> str:
    """Barra y cifras del presupuesto de distracción: «████░░░ 12 min de 45 min · quedan 33 min»."""
    used, total = float(budget["used_s"]), float(budget["total_s"])
    percent = 100.0 if total <= 0 else min(100.0, used / total * 100)
    filled = round(20 * percent / 100)
    color = _RED if budget["exhausted"] or percent >= 80 else _YELLOW if percent >= 50 else _GREEN
    bar = style(color, "█" * filled) + style(_DIM, "░" * (20 - filled))
    earned = float(budget.get("earned_s") or 0)
    extra = f" (+{format_duration(earned)} ganados)" if earned else ""
    if total <= 0 and used <= 0:
        return f"{bar}  0 min de ocio por ahora: se ganan trabajando"
    if budget["exhausted"]:
        return f"{bar}  {style(_RED, 'AGOTADO')}: {format_duration(used)} de {format_duration(total)}{extra}"
    left = format_duration(float(budget["remaining_s"]))
    return f"{bar}  {format_duration(used)} de {format_duration(total)}{extra} · quedan {left}"


# -- focus today ----------------------------------------------------------------------
def _print_day(paths: Paths, config: Config, day: str | None, style: _Style) -> bool:
    """Resumen de un día (hoy si `day` es None). False si no hay base de datos."""
    if not paths.db_file.exists():
        return False
    tz = resolve_tz(config.general.timezone)
    today = day_key(time.time(), tz, config.general.day_starts_at)
    day = day or today
    start, end = day_bounds(date.fromisoformat(day), tz, config.general.day_starts_at)
    store = Store(paths.db_file)
    try:
        totals = store.day_totals(day)
        top = store.top_apps(day, 5 if day == today else 10)
        webs = store.top_domains(day, 5 if day == today else 10)
        unruled = store.unruled(day, DEFAULT_RULE)
        sessions = [session_row_json(row, time.time()) for row in store.sessions_between(start, end)]
    finally:
        store.close()
    title = "HOY" if day == today else "DÍA"
    print(f"  {style(_RED, f'{title} {day}')}")
    if not totals:
        print("    Sin datos para ese día.")
        return True
    counted = sum(sec for cat, sec in totals.items() if Category(cat).counts)
    budget = compute_budget(config.budget, day, totals).as_json()
    print(f"    {'PRESUPUESTO':<12} {_budget_text(style, budget)}")
    longest = max(totals.values())
    for category in _ORDER:
        seconds = totals.get(str(category), 0.0)
        if not seconds:
            continue
        bar = "█" * max(1, round(24 * seconds / longest))
        print(f"    {style.category(category, 12)} {format_duration(seconds):>12}  {style(_CATEGORY_COLORS[category], bar)}")
    print(f"    {'TOTAL DE USO':<12} {format_duration(counted):>12}  {style(_DIM, '(sin inactivo ni bloqueada)')}")
    if top:
        print(f"  {style(_BOLD, 'MÁS USADO')}")
        for app, category, seconds in top:
            print(f"    {format_duration(seconds):>12}  {style.category(Category(category), 12)} {app}")
    if webs:
        print(f"  {style(_BOLD, 'WEBS')}")
        for domain, category, seconds in webs:
            print(f"    {format_duration(seconds):>12}  {style.category(Category(category), 12)} {domain}")
    if unruled:
        default = LABELS[config.general.default_category].lower()
        print(f"  {style(_BOLD, 'SIN REGLA')} {style(_DIM, f'(cuentan como {default}; dales una en config.yaml)')}")
        for what, seconds in unruled:
            print(f"    {format_duration(seconds):>12}  {what}")
    if sessions:
        print(f"  {style(_BOLD, 'SESIONES')}")
        for item in sessions:
            print(f"    {_session_row_text(style, item)}")
    return True


def _session_row_text(style: _Style, item: Json) -> str:
    """Una sesión del día: hora, nombre, modo, duración, cómo acabó y el resumen."""
    if item["ended_at"] is None:
        state = style(_RED, "EN MARCHA")
    elif item["end_reason"] == "completada":
        state = style(_GREEN, "hecha")
    elif item["end_reason"] == "juntada":
        state = style(_YELLOW, "siguió la del ordenador")
    elif item["end_reason"] == "limite":
        state = style(_YELLOW, "parada sola")
    elif item["mode"] == "stopwatch":
        state = style(_GREEN, "terminada")
    else:
        state = style(_YELLOW, "te rendiste")
    summary = style(_DIM, f"  {item['summary_text']}") if item.get("summary_text") else ""
    name = item["name"] if len(item["name"]) <= 16 else item["name"][:15] + "…"
    return (
        f"{_hhmm(item['started_at'])}  {name:<16} {_MODE_NAMES.get(item['mode'], item['mode']):<12} "
        f"{format_duration(item['active_s']):>10}  {state}{summary}"
    )


def cmd_today(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    style = _style()
    config, _ = _load_config_or_default(paths)
    print(style(_RED, APP_NAME))
    if not _print_day(paths, config, args.day, style):
        print("Aún no hay datos. Arranca el demonio: python3 -m focus daemon -v")
        return 1
    return 0


# -- la ventana del icono, estado, parar y reiniciar --------------------------------------
def _set_terminal_title(title: str) -> None:
    if sys.stdout.isatty():
        sys.stdout.write(f"\033]0;{title}\007")
        sys.stdout.flush()


def _client(paths: Paths, config: Config) -> ApiClient | None:
    try:
        return ApiClient.from_paths(paths, config)
    except DaemonUnavailable:
        return None


def _try_status(paths: Paths, config: Config) -> tuple[ApiClient | None, Json | None]:
    client = _client(paths, config)
    if client is None:
        return None, None
    try:
        return client, client.status()
    except DaemonUnavailable:
        return client, None


def _wait_for_status(paths: Paths, config: Config, seconds: float) -> tuple[ApiClient | None, Json | None]:
    end = time.monotonic() + seconds
    while True:
        client, status = _try_status(paths, config)
        if status is not None or time.monotonic() >= end:
            return client, status
        time.sleep(0.5)


def _hhmm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def _activity_line(style: _Style, activity: Json, fallback_ts: float) -> str:
    when = datetime.fromtimestamp(activity.get("since") or fallback_ts).strftime("%H:%M:%S")
    category = Category(activity["category"])
    where = f" ({activity['domain']})" if activity.get("domain") else ""
    return f"{when}  {style.category(category, 11)}  {activity['app']}{where}  · {activity['rule']}"


def _browser_text(browser: Json) -> str:
    if not browser.get("seen"):
        return "la extensión de Zen no ha dado señales (¿instalada?)"
    if browser.get("fresh"):
        text = f"extensión de Zen conectada (v{browser.get('ext_version') or '?'})"
    else:
        text = f"la extensión de Zen no informa desde hace {format_duration(browser.get('age_s') or 0)}"
    profile = find_profile()
    if browser.get("fresh") and profile is not None and profile_install(profile) is None:
        # Conectada pero no guardada en el perfil: está cargada como temporal (about:debugging).
        text += " · ¡TEMPORAL!: desaparecerá al cerrar Zen; instálala desde about:addons"
    if browser.get("private_ok") is False:
        text += " · ¡NO tiene permiso en ventanas privadas! (about:addons → STAY HARD)"
    return text


def _not_running_help(style: _Style) -> None:
    print(style(_RED, "✗ El vigilante NO está en marcha."))
    if not service.is_installed():
        print("  Instálalo como servicio (una sola vez):  python3 -m focus service install")
    else:
        print("  Arráncalo con el icono de STAY HARD o con:  systemctl --user start focus-daemon")
        print("  Si no arranca, mira por qué:  journalctl --user -u focus-daemon -n 30")


def _follow(client: ApiClient, style: _Style) -> int:
    """Una línea cada vez que cambia lo que ve el demonio. Hasta Ctrl+C o cerrar la ventana."""
    last_key: tuple[Any, ...] | None = None
    last_browser = ""
    last_quit = False
    last_budget: tuple[int, bool] | None = None
    last_schedules = ""
    last_pending: list[str] | None = None
    last_session: tuple[Any, ...] | None = None
    down = False
    while True:
        try:
            status = client.status()
        except DaemonUnavailable as exc:
            if not down:
                print(style(_DIM, f"… el vigilante no responde ({exc}); reintento"), flush=True)
                down = True
            time.sleep(2)
            continue
        if down:
            print(style(_DIM, "… vuelve a responder"), flush=True)
            down = False
        activity = status.get("activity")
        if activity:
            key = (activity["category"], activity["app"], activity.get("domain"), activity["rule"])
            if key != last_key:
                print(_activity_line(style, activity, status["now"]), flush=True)
                last_key = key
        browser = _browser_text(status.get("browser", {}))
        if browser != last_browser:
            print(style(_DIM, f"          {browser}"), flush=True)
            last_browser = browser
        budget = status.get("budget")
        if budget:
            key_budget = (int(budget["used_s"]) // 60, bool(budget["exhausted"]))
            if key_budget != last_budget:
                print(f"          {_budget_text(style, budget)}", flush=True)
                last_budget = key_budget
        schedules = _schedules_text(style, status.get("schedules"))
        if schedules != last_schedules:
            print(f"          Horarios: {schedules}", flush=True)
            last_schedules = schedules
        session = status.get("session")
        session_key = None if not session else (session["id"], session["phase"]["kind"], session["phase"]["number"])
        if session_key != last_session:
            if session:
                print(style(_RED, f"          Sesión {_session_brief(session)}"), flush=True)
            elif last_session is not None:
                print(style(_DIM, "          Sesión terminada (resumen: focus today)"), flush=True)
            last_session = session_key
        pending_config = status.get("pending_config")
        if pending_config != last_pending:
            if pending_config:
                print(style(_YELLOW, f"          config.yaml pendiente (relaja: {pending_config[0]}): focus config apply"), flush=True)
            last_pending = pending_config
        pending = bool(status.get("quit", {}).get("pending"))
        if pending and not last_quit:
            print(style(_RED, "          ¡Alguien ha pedido parar la vigilancia! (focus quit)"), flush=True)
        last_quit = pending
        time.sleep(1)


def cmd_app(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    style = _style()
    _set_terminal_title(APP_NAME)
    print()
    for line in banner(lambda s: style(_WHITE, s), lambda s: style(_RED, s)):
        print(f"  {line}")
    print()
    print(f"  {style(_BOLD, random_quote())}")
    print()
    config, note = _load_config_or_default(paths)
    if note and paths.config_file.exists():
        print(style(_DIM, f"  ({note})"))
    if _print_day(paths, config, None, style):
        print()

    client, status = _try_status(paths, config)
    if status is None:
        if not service.is_installed():
            _not_running_help(style)
            return 1
        print(style(_BOLD, "▶ Arrancando la vigilancia…"))
        ok, message = service.start()
        if not ok:
            print(style(_RED, f"✗ No arranca: {message}"))
            return 1
        client, status = _wait_for_status(paths, config, 15)
    if client is None or status is None:
        _not_running_help(style)
        return 1

    how = "servicio de systemd" if status.get("systemd") else f"a mano, pid {status.get('pid')}"
    print(style(_BOLD, f"▶ VIGILANDO desde las {_hhmm(status['started_at'])} ({how})."))
    print(style(_DIM, "  Cerrar esta ventana NO para la vigilancia."))
    print(style(_DIM, f"  Para pararla: focus quit (te costará {status['quit_wait_minutes']:g} min de espera)."))
    print()
    return _follow(client, style)


def cmd_status(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    style = _style()
    config, _ = _load_config_or_default(paths)
    _, status = _try_status(paths, config)
    print(style(_RED, f"{APP_NAME} · ESTADO"))
    if status is None:
        _not_running_help(style)
        return 1
    how = "servicio de systemd" if status.get("systemd") else f"a mano (pid {status.get('pid')})"
    print(f"  {'Vigilando':<12} desde las {_hhmm(status['started_at'])}, {how}")
    activity = status.get("activity")
    if activity:
        category = Category(activity["category"])
        where = f" ({activity['domain']})" if activity.get("domain") else ""
        elapsed = format_duration(status["now"] - (activity.get("since") or status["now"]))
        print(f"  {'Ahora':<12} {style.category(category)}  {activity['app']}{where}  · {activity['rule']}  ({elapsed})")
    if status.get("budget"):
        print(f"  {'Presupuesto':<12} {_budget_text(style, status['budget'])}")
    idle = status.get("idle_ms")
    if idle is not None:
        limit = status.get("idle_limit_ms") or 0
        note = style(_DIM, " → no cuenta") if limit and idle >= limit else ""
        print(f"  {'Inactivo':<12} {format_duration(idle / 1000)}{note}")
    print(f"  {'Zen':<12} {_browser_text(status.get('browser', {}))}")
    print(f"  {'Horarios':<12} {_schedules_text(style, status.get('schedules'))}")
    session = status.get("session")
    if session:
        print(f"  {'Sesión':<12} {style(_RED, _session_brief(session))}  " + style(_DIM, "(en directo: focus session)"))
    else:
        print(f"  {'Sesión':<12} " + style(_DIM, "ninguna (empieza una: focus start)"))
    detail = status.get("pending_detail")
    if detail and detail.get("hard"):
        wait = detail.get("wait_s") or 0
        when = "ya se puede aplicar, con el desafío duro: focus config apply" if wait <= 0 else (
            f"podrás aplicarlo dentro de {format_duration(wait)} (con un desafío duro); si lo deshaces, no pasa nada"
        )
        print(style(_YELLOW, f"  {'Cuarentena':<12} {'; '.join(detail['hard'])}"))
        print(style(_YELLOW, f"  {'':<12} {when}"))
        rest = [t for t in detail.get("relaxations", []) if t not in detail["hard"]]
        if rest:
            print(style(_YELLOW, f"  {'Pendiente':<12} config.yaml relaja: {'; '.join(rest)}"))
    elif status.get("pending_config"):
        print(style(_YELLOW, f"  {'Pendiente':<12} config.yaml relaja: {'; '.join(status['pending_config'])}"))
        print(style(_DIM, f"  {'':<12} no se aplica hasta superar el desafío: focus config apply"))
    if status.get("quit", {}).get("pending"):
        print(style(_RED, f"  {'¡Ojo!':<12} hay una petición para parar la vigilancia en curso"))
    return 0


def _when(ts: float) -> str:
    """«a las 16:00» hoy; «el mié a las 16:00» otro día."""
    moment = datetime.fromtimestamp(ts)
    if moment.date() == datetime.now().date():
        return f"a las {moment:%H:%M}"
    return f"el {('lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom')[moment.weekday()]} a las {moment:%H:%M}"


def _schedules_text(style: _Style, schedules: Json | None) -> str:
    if not schedules or not schedules.get("count"):
        return style(_DIM, "ninguno (crea uno con focus schedule add)")
    active = schedules.get("active") or []
    if active:
        return "; ".join(
            style(_RED, f"«{a['name']}» ACTIVO") + f" hasta las {_hhmm(a['until'])} ({a['rigidity']}, perfil {a['profile']})"
            for a in active
        )
    nxt = schedules.get("next")
    if nxt:
        return f"ninguno activo · el próximo, «{nxt['name']}», empieza {_when(nxt['start'])}"
    return "ninguno activo"


def _mmss(seconds: float) -> str:
    seconds = max(0, int(seconds + 0.999))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def cmd_quit(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    style = _style()
    config, _ = _load_config_or_default(paths)
    _set_terminal_title(f"{APP_NAME} · ¿TE RINDES?")
    client, status = _try_status(paths, config)
    if client is None or status is None:
        print("El vigilante no está en marcha: no hay nada que parar.")
        return 1
    print()
    print(style(_RED, "  ¿TE RINDES?"))
    print()
    print(f"  Para parar la vigilancia tienes que esperar {status['quit_wait_minutes']:g} minutos con")
    print("  esta ventana abierta y después escribir una frase. Todo queda registrado.")
    print(style(_DIM, "  Ctrl+C en cualquier momento: te arrepientes y la vigilancia sigue."))
    print()
    try:
        request = client.quit_start()
        end = time.monotonic() + float(request["wait_s"])
        while True:
            left = end - time.monotonic()
            if left <= 0:
                break
            print(f"\r  {style(_RED, _mmss(left))}  Piénsalo. ¿De verdad quieres ser blando hoy?  ", end="", flush=True)
            time.sleep(min(1.0, left))
        print("\r" + " " * 70)
        print(f"  Escribe exactamente:  {style(_BOLD, request['phrase'])}")
        for _ in range(5):
            typed = input("  > ")
            code, answer = client.quit_confirm(request["id"], typed)
            if code == 200:
                print()
                print(style(_RED, "  Vigilancia parada. Lo has elegido tú. Queda registrado."))
                print(style(_DIM, "  Vuelve a arrancarla con el icono de STAY HARD (o arrancará sola al entrar en la sesión)."))
                return 0
            print(f"  ✗ {answer.get('error')}")
            if code == 409:
                return 1
        client.quit_cancel()
        return 1
    except (KeyboardInterrupt, EOFError):
        try:
            client.quit_cancel()
        except DaemonUnavailable:
            pass
        print()
        print(style(_BOLD, "\n  Bien. La vigilancia sigue. STAY HARD."))
        return 130
    except Refused as exc:
        print(style(_RED, f"  ✗ {exc}."))
        return 1
    except DaemonUnavailable as exc:
        print(f"\n  ✗ {exc}")
        return 1


# -- fricción: esperas, textos y cuentas en la terminal -------------------------------------------
_PASTE_ON, _PASTE_OFF, _PASTE_MARK = "\033[?2004h", "\033[?2004l", "\x1b[200~"


def _step_wait(client: ApiClient, session_id: str, style: _Style) -> Json:
    """Cuenta atrás. Cada segundo le dice al vigilante «sigo aquí»: si cierras la ventana, se pierde."""
    while True:
        answer = client.action_step(session_id)
        if "wait_s" not in answer:
            print("\r" + " " * 72 + "\r", end="")
            return answer
        left = float(answer["wait_s"])
        print(f"\r  {style(_RED, _mmss(left))}  Espera obligatoria. No cierres esta ventana.   ", end="", flush=True)
        time.sleep(min(1.0, max(0.2, left)))


def _step_copy(client: ApiClient, session_id: str, text: str, style: _Style) -> Json:
    print("  Cópialo a mano, tal cual (pegar no vale; se perdona alguna errata):")
    print()
    for line in textwrap.wrap(text, 72):
        print(f"    {style(_BOLD, line)}")
    print()
    tty = sys.stdout.isatty()
    while True:
        if tty:
            print(_PASTE_ON, end="", flush=True)  # la terminal marcará lo que se pegue
        try:
            typed = input("  > ")
        finally:
            if tty:
                print(_PASTE_OFF, end="", flush=True)
        if _PASTE_MARK in typed or "[200~" in typed:
            print(style(_RED, "  ✗ Eso es pegar. Escríbelo."))
            continue
        answer = client.action_step(session_id, typed)
        if answer.get("retry"):
            print(style(_RED, f"  ✗ {answer.get('error')}"))
            continue
        return answer


def _step_math(client: ApiClient, session_id: str, questions: list[str], style: _Style) -> Json:
    while True:
        answers = [input(f"  {question} = ") for question in questions]
        answer = client.action_step(session_id, answers)
        if answer.get("retry"):
            print(style(_RED, f"  ✗ {answer.get('error')}"))
            continue
        return answer


def _run_action(client: ApiClient, action: Json, style: _Style) -> int:
    """Pide al vigilante hacer algo y, si cuesta, guía el desafío paso a paso."""
    answer = client.action_start(action)
    if not answer.get("ok"):
        print(style(_RED, f"✗ {answer.get('error')}."))
        return 1
    if answer.get("done"):
        print(style(_GREEN, f"✓ {answer.get('message')}"))
        return 0
    session = answer["session"]
    print(style(_RED, "  ¿DE VERDAD?"))
    print(f"  Para {session['description']} tienes que ganártelo.")
    extra = f" (×{session['factor']:g} por la escalada de hoy)" if session.get("factor", 1) > 1 else ""
    print(style(_DIM, f"  Desafío: {session['challenge']}{extra}. Ctrl+C para echarte atrás."))
    print()
    try:
        while True:
            step = session["step"]
            print(style(_BOLD, f"  Paso {step['number']} de {step['total']}"))
            if step["kind"] == "wait":
                answer = _step_wait(client, session["id"], style)
            elif step["kind"] == "copy_text":
                answer = _step_copy(client, session["id"], step["text"], style)
            else:
                answer = _step_math(client, session["id"], step["questions"], style)
            if answer.get("done"):
                print(style(_GREEN, f"✓ {answer.get('message')}"))
                return 0
            if not answer.get("ok"):
                print(style(_RED, f"✗ {answer.get('error')}"))
                return 1
            session = answer["session"]
            print()
    except (KeyboardInterrupt, EOFError):
        try:
            client.action_cancel(session["id"])
        except DaemonUnavailable:
            pass
        print()
        print(style(_BOLD, "  Te has echado atrás. Todo sigue como estaba. Bien."))
        return 130


def _connected(style: _Style) -> ApiClient | None:
    paths = Paths.from_env()
    config, _ = _load_config_or_default(paths)
    client, status = _try_status(paths, config)
    if client is None or status is None:
        _not_running_help(style)
        return None
    return client


# -- focus schedule ---------------------------------------------------------------------
def cmd_schedule(args: argparse.Namespace) -> int:
    style = _style()
    client = _connected(style)
    if client is None:
        return 1
    if args.action == "list":
        items = client.schedules()["schedules"]
        print(style(_RED, f"{APP_NAME} · HORARIOS"))
        if not items:
            print("  No hay ninguno. Crea uno, p. ej.:")
            print("    python3 -m focus schedule add Estudio lun-vie 16:00 19:00 --perfil estudio --rigidez locked")
            return 0
        for item in items:
            if item["active_until"]:
                state = style(_RED, f"ACTIVO hasta las {_hhmm(item['active_until'])}")
            elif item["skipped"]:
                state = style(_YELLOW, "saltado esta vez")
            elif item["next_start"]:
                state = style(_DIM, f"empieza {_when(item['next_start'])}")
            else:
                state = ""
            extra = ""
            if item["rigidity"] == "delay":
                extra = f" {item['delay_minutes']:g} min"
            elif item["rigidity"] in ("challenge", "locked") and item["challenge"]:
                extra = f" ({item['challenge']})"
            print(
                f"  {item['id']:>3}  {item['name']:<16} {format_days(item['days']):<14} {item['start']}–{item['end']}  "
                f"perfil {item['profile']:<15} {item['rigidity']}{extra}  {state}"
            )
        return 0
    if args.action == "add":
        schedule = {
            "name": args.nombre,
            "days": args.dias,
            "start": args.inicio,
            "end": args.fin,
            "profile": args.perfil,
            "rigidity": args.rigidez,
            "delay_minutes": args.espera,
            "challenge": args.desafio,
        }
        return _run_action(client, {"kind": "schedule_add", "schedule": schedule}, style)
    if args.action == "edit":
        changes = {
            key: value
            for key, value in (
                ("name", args.nombre),
                ("days", args.dias),
                ("start", args.inicio),
                ("end", args.fin),
                ("profile", args.perfil),
                ("rigidity", args.rigidez),
                ("delay_minutes", args.espera),
                ("challenge", args.desafio),
            )
            if value is not None
        }
        return _run_action(client, {"kind": "schedule_edit", "id": args.id, "changes": changes}, style)
    kind = {"rm": "schedule_rm", "skip": "schedule_skip"}[args.action]
    return _run_action(client, {"kind": kind, "id": args.id}, style)

# -- sesiones de focus -----------------------------------------------------------------------
_MODE_NAMES = {"timer": "temporizador", "stopwatch": "cronómetro", "pomodoro": "pomodoro"}


def _clock(seconds: float) -> str:
    """Reloj: 07:05 o 1:02:05."""
    seconds = max(0, int(seconds + 0.5))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _bar(style: _Style, fraction: float, color: str = _RED, width: int = 24) -> str:
    filled = round(width * max(0.0, min(1.0, fraction)))
    return style(color, "█" * filled) + style(_DIM, "░" * (width - filled))


def _session_brief(session: Json) -> str:
    """Una línea: «Focus»: quedan 31 min (acaba a las 11:45)."""
    phase = session["phase"]
    name = f"«{session['name']}»"
    if phase["kind"] == "frozen":
        return f"{name} CONGELADA (no estabas: sigue sola cuando vuelvas)"
    if phase["kind"] == "paused":
        return f"{name} EN PAUSA (vuelve sola a las {_hhmm(session['pause_until'])})"
    if session["mode"] == "stopwatch":
        return f"{name}, cronómetro: llevas {format_duration(session['elapsed_s'])}"
    left = format_duration(phase["left_s"] or 0)
    end = f" · termina a las {_hhmm(session['ends_at'])}" if session.get("ends_at") else ""
    if session["mode"] == "pomodoro":
        what = "DESCANSO" if phase["kind"] == "break" else f"pomodoro {phase['number']} de {phase['total']}"
        return f"{name}, {what}: quedan {left}{end}"
    return f"{name}: quedan {left}{end}"


def _stop_text(stop: Json | None) -> str:
    if not stop:
        return "—"
    if stop["kind"] == "refused":
        return f"imposible ({stop['reason']})"
    if stop["kind"] == "free":
        return "gratis: focus stop"
    if stop["kind"] == "wait":
        return f"esperar {format_duration(stop['seconds'])} sin cerrar la ventana: focus stop"
    return f"desafío «{stop['challenge']}»: focus stop"


def _session_screen(style: _Style, info: Json, down: bool = False) -> list[str]:
    """Lo que enseña `focus session` (se redibuja cada segundo)."""
    session = info["session"]
    phase = session["phase"]
    kind = phase["kind"]
    lines = [style(_RED, f"{APP_NAME} · SESIÓN EN MARCHA"), f"  {session['description']}", ""]
    if kind == "frozen":
        lines.append(style(_YELLOW, "  CONGELADA · no estabas: el reloj se ha parado"))
        lines.append(style(_DIM, "  Sigue sola en cuanto toques el ordenador (no gasta pausas)."))
    elif kind == "paused":
        left = (session["pause_until"] or info["now"]) - info["now"]
        lines.append(style(_YELLOW, f"  EN PAUSA · vuelve sola en {_clock(left)}"))
        lines.append(style(_DIM, "  Mientras dura no bloquea. Para volver ya: focus resume"))
    elif session["mode"] == "stopwatch":
        elapsed, minimum = session["elapsed_s"], session["min_s"]
        lines.append(style(_WHITE, f"  LLEVAS {_clock(elapsed)}"))
        if minimum and elapsed < minimum:
            lines.append(f"  {_bar(style, elapsed / minimum)}  mínimo {format_duration(minimum)}: faltan {_clock(minimum - elapsed)}")
        else:
            lines.append(style(_DIM, "  Sin final: la paras tú cuando termines (focus stop)."))
    else:
        if session["mode"] == "pomodoro":
            if kind == "break":
                title = f"DESCANSO {'LARGO' if phase['long'] else 'CORTO'} · LEVÁNTATE DE LA SILLA"
                lines.append(style(_GREEN, f"  {title}"))
            else:
                lines.append(style(_RED, f"  POMODORO {phase['number']} DE {phase['total']} · A TRABAJAR"))
        planned = session.get("planned_s") or 1
        lines.append(
            style(_WHITE, f"  QUEDAN {_clock(phase['left_s'] or 0)}")
            + (f" · {'todo ' if session['mode'] == 'pomodoro' else ''}termina a las {_hhmm(session['ends_at'])}" if session.get("ends_at") else "")
        )
        lines.append(f"  {_bar(style, session['elapsed_s'] / planned)}  {round(100 * session['elapsed_s'] / planned)} %")
    limits = info.get("limits") or {}
    lines.append("")
    lines.append(
        f"  Pausas: {session['pauses_used']} de {limits.get('max_pauses', '?')}"
        + style(_DIM, f" · focus pause [MIN] (hasta {limits.get('max_pause_minutes', 0):g} min)")
    )
    lines.append(f"  Parar antes de tiempo: {_stop_text(info.get('stop'))}")
    lines.append("")
    if down:
        lines.append(style(_YELLOW, "  … el vigilante no responde; reintento"))
    lines.append(style(_DIM, "  Ctrl+C o cerrar la ventana: dejas de mirar, la sesión sigue."))
    return lines


def _last_session_text(style: _Style, last: Json) -> str:
    reason = last.get("end_reason")
    if reason == "completada":
        state = style(_GREEN, "HECHA")
    elif reason == "juntada":
        state = style(_YELLOW, "siguió la del ordenador")
    elif reason == "limite":
        state = style(_YELLOW, "parada sola (tope de 12 h)")
    elif last["mode"] == "stopwatch":
        state = style(_GREEN, "terminada")
    else:
        state = style(_YELLOW, "te rendiste antes de tiempo")
    summary = last.get("summary_text") or "sin resumen todavía"
    return f"  «{last['name']}» {state} · {format_duration(last['active_s'])}\n  {summary}"


def _session_view(client: ApiClient, style: _Style, once: bool = False) -> int:
    """La sesión en directo hasta que acabe (o Ctrl+C). Al acabar, el resumen."""
    info = client.session()
    session = info.get("session")
    if session is None:
        print(style(_RED, f"{APP_NAME} · SESIÓN"))
        print("  No hay ninguna sesión en marcha. Empieza una: focus start")
        if info.get("last"):
            print(style(_BOLD, "  La última:"))
            print(_last_session_text(style, info["last"]))
        return 1
    if once or not sys.stdout.isatty():
        print("\n".join(_session_screen(style, info)))
        return 0
    session_id = session["id"]
    down = False
    sys.stdout.write("\033[?1049h\033[?25l")  # pantalla aparte y sin cursor, como `top`
    try:
        while info.get("session") is not None and info["session"]["id"] == session_id:
            lines = _session_screen(style, info, down)
            sys.stdout.write("\033[H" + "".join(f"{line}\033[K\n" for line in lines) + "\033[J")
            sys.stdout.flush()
            time.sleep(1)
            try:
                info = client.session()
                down = False
            except DaemonUnavailable:
                down = True
    finally:
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
    # Ha terminado: espera un momento a que el vigilante haga el resumen.
    last = info.get("last")
    for _ in range(10):
        if last and last["id"] == session_id and last.get("summary") is not None:
            break
        time.sleep(0.5)
        last = client.session().get("last")
    print(style(_RED, f"{APP_NAME} · SESIÓN TERMINADA"))
    if last and last["id"] == session_id:
        print(_last_session_text(style, last))
    return 0


def _ask(prompt: str, default: object) -> str:
    answer = input(f"  {prompt} [{default}]: ").strip()
    return answer or str(default)


def _ask_number(prompt: str, default: float, style: _Style) -> float:
    while True:
        answer = _ask(prompt, f"{default:g}").replace(",", ".")
        try:
            value = float(answer)
        except ValueError:
            print(style(_RED, "  Escribe un número."))
            continue
        if value > 0:
            return value
        print(style(_RED, "  Tiene que ser mayor que 0."))


def _ask_session(config: Config, style: _Style) -> Json:
    """Las preguntas de «Empezar una sesión» (el icono). Intro = valor por defecto."""
    defaults = config.sessions
    print(style(_RED, f"{APP_NAME} · NUEVA SESIÓN DE FOCUS"))
    print(style(_DIM, "  Intro acepta lo que hay entre corchetes. Ctrl+C para no empezar."))
    print()
    modes = {"1": "timer", "2": "pomodoro", "3": "stopwatch", "timer": "timer", "pomodoro": "pomodoro", "stopwatch": "stopwatch"}
    default_number = {"timer": "1", "pomodoro": "2", "stopwatch": "3"}[defaults.default_mode]
    while True:
        mode = modes.get(_ask("Modo: 1 temporizador · 2 pomodoro · 3 cronómetro", default_number).lower())
        if mode:
            break
        print(style(_RED, "  Elige 1, 2 o 3."))
    params: Json = {"mode": mode, "name": _ask("Nombre", {"timer": "Focus", "pomodoro": "Pomodoro", "stopwatch": "Cronómetro"}[mode])}
    if mode == "timer":
        params["minutes"] = _ask_number("Minutos", defaults.default_minutes, style)
    elif mode == "pomodoro":
        params["cycles"] = int(_ask_number("Cuántos pomodoros", defaults.pomodoro.cycles, style))
        params["minutes"] = _ask_number("Minutos de cada pomodoro", defaults.pomodoro.work_minutes, style)
    else:
        params["min_minutes"] = _ask_number("Mínimo en minutos (antes no se puede terminar; después, gratis)", defaults.stopwatch_min_minutes, style)
    profiles = ", ".join(profile.name for profile in config.profiles)
    params["profile"] = _ask(f"Perfil de bloqueo ({profiles})", defaults.default_profile)
    if mode == "stopwatch":
        params["rigidity"] = defaults.default_rigidity  # el compromiso es el mínimo: no hay nada más que elegir
    else:
        print(style(_DIM, "  Rigidez = lo que cuesta rendirse antes de tiempo: none gratis · delay esperar · challenge desafío"))
        print(style(_DIM, "  · locked imposible hasta el final"))
        params["rigidity"] = _ask("Rigidez (none, delay, challenge, locked)", defaults.default_rigidity)
    print()
    return params


def cmd_start(args: argparse.Namespace) -> int:
    style = _style()
    paths = Paths.from_env()
    config, _ = _load_config_or_default(paths)
    client = _connected(style)
    if client is None:
        return 1
    if args.preguntar:
        params = _ask_session(config, style)
    else:
        params = {
            key: value
            for key, value in (
                ("name", args.nombre),
                ("mode", args.modo),
                ("minutes", args.minutos),
                ("cycles", args.ciclos),
                ("min_minutes", args.minimo),
                ("profile", args.perfil),
                ("rigidity", args.rigidez),
                ("delay_minutes", args.espera),
                ("challenge", args.desafio),
            )
            if value is not None
        }
    code = _run_action(client, {"kind": "session_start", "session": params}, style)
    if code != 0 or args.fondo or not sys.stdout.isatty():
        if code == 0:
            print(style(_DIM, "  Mírala en directo: focus session · pausa: focus pause"))
        return code
    time.sleep(1.5)  # que se lea el mensaje antes de pasar a la vista en directo
    return _session_view(client, style)


def cmd_session_action(args: argparse.Namespace) -> int:
    """focus stop, pause, resume y extend: todo pasa por el vigilante (y su fricción)."""
    style = _style()
    client = _connected(style)
    if client is None:
        return 1
    action: Json = {"kind": f"session_{args.command}"}
    if getattr(args, "minutos", None) is not None:
        action["minutes"] = args.minutos
    return _run_action(client, action, style)


def cmd_session(args: argparse.Namespace) -> int:
    style = _style()
    client = _connected(style)
    if client is None:
        return 1
    return _session_view(client, style, once=args.una_vez)


def cmd_challenge(args: argparse.Namespace) -> int:
    style = _style()
    paths = Paths.from_env()
    config, _ = _load_config_or_default(paths)
    if args.action == "list":
        print(style(_RED, f"{APP_NAME} · DESAFÍOS"))
        for challenge in config.challenges:
            mark = style(_BOLD, " ← para relajar config.yaml") if challenge.name == config.friction.config_challenge else ""
            print(f"  {challenge.name:<16} {challenge.describe()}{mark}")
        escalate = "sí: cada uno superado hoy hace el siguiente ×1,5" if config.friction.escalate else "no"
        print(style(_DIM, f"  Escalada: {escalate}. Practica uno con: focus challenge practice NOMBRE"))
        return 0
    client = _connected(style)
    if client is None:
        return 1
    return _run_action(client, {"kind": "practice", "challenge": args.nombre}, style)


def cmd_restart(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    config, _ = _load_config_or_default(paths)
    client, status = _try_status(paths, config)
    if client is None or status is None:
        print("El vigilante no está en marcha.")
        return 1
    old_pid = status.get("pid")
    answer = client.restart()
    if not answer.get("will_return"):
        print("Parado. No corre como servicio, así que no vuelve solo: arráncalo otra vez.")
        return 0
    print("Reiniciando…", end="", flush=True)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        time.sleep(1)
        print(".", end="", flush=True)
        _, new = _try_status(paths, config)
        if new is not None and new.get("pid") != old_pid:
            print(f" de vuelta (pid {new.get('pid')}, versión {new.get('version')}).")
            return 0
    print(" no ha vuelto en 20 s. Mira: journalctl --user -u focus-daemon -n 30")
    return 1


def cmd_service(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    if args.action == "status":
        result = service.systemctl("status", "--no-pager", service.UNIT_NAME)
        print(result.stdout or result.stderr)
        return result.returncode
    config, _ = _load_config_or_default(paths)
    _, status = _try_status(paths, config)
    if status is not None and not status.get("systemd"):
        print(f"Hay un demonio en marcha fuera del servicio (pid {status.get('pid')}).")
        print("Ciérralo primero (Ctrl+C en su terminal) y vuelve a ejecutar esto.")
        return 1
    for line in service.install(PROJECT_ROOT):
        print(f"  · {line}")
    _, status = _wait_for_status(paths, config, 15)
    if status is None:
        print("✗ El servicio no responde. Mira por qué: journalctl --user -u focus-daemon -n 30")
        return 1
    print(f"OK: vigilando como servicio (pid {status.get('pid')}). Ya puedes cerrar cualquier terminal.")
    return 0


# -- panel web, icono de la barra y lista prohibida ----------------------------------------
def cmd_panel(args: argparse.Namespace) -> int:
    from .tray import open_panel

    style = _style()
    paths = Paths.from_env()
    config, _ = _load_config_or_default(paths)
    _, status = _try_status(paths, config)
    if status is None and service.is_installed():
        print(style(_BOLD, "▶ La vigilancia estaba parada: arrancándola…"))
        ok, message = service.start()
        if ok:
            _, status = _wait_for_status(paths, config, 15)
    if status is None:
        notify("STAY HARD", "El vigilante no responde: no puedo abrir el panel.", "normal")
        _not_running_help(style)
        return 1
    ok, detail = open_panel(paths, args.seccion)
    if not ok:
        print(style(_RED, f"✗ No se pudo abrir el panel: {detail}."))
        return 1
    print(style(_GREEN, "✓ Panel abierto en el navegador."))
    print(style(_DIM, "  El enlace vale una sola vez y caduca en 2 minutos; para volver a entrar, repite esta orden."))
    return 0


def cmd_tray(args: argparse.Namespace) -> int:
    from .tray import run_tray

    return run_tray(Paths.from_env())


def cmd_block(args: argparse.Namespace) -> int:
    style = _style()
    client = _connected(style)
    if client is None:
        return 1
    if args.action == "list":
        data = client.request("GET", "/api/block/list")[1]
        print(style(_RED, f"{APP_NAME} · LISTA PROHIBIDA"))
        print(f"  Webs: {', '.join(data.get('domains') or []) or 'ninguna'}")
        print(f"  Apps: {', '.join(data.get('apps') or []) or 'ninguna'}")
        print(style(_DIM, "  Añadir es gratis: focus block add DOMINIO. Quitar es lo más caro: 3 días de cuarentena y un desafío duro."))
        return 0
    if not args.dominio:
        print(style(_RED, "✗ Falta el dominio: focus block add youtube.com"))
        return 2
    data = client.request("POST", "/api/block/add", {"domain": args.dominio})[1]
    if not data.get("ok"):
        print(style(_RED, f"✗ {data.get('error')}."))
        return 1
    print(style(_GREEN, f"✓ {data.get('message')}"))
    return 0


_CATEGORY_KEYS = {"p": "productive", "n": "neutral", "d": "distracting", "x": "blocked"}


_SUGGESTED_NAMES = {"productive": "productivo", "neutral": "neutral", "distracting": "distracción", "blocked": "prohibido"}


def cmd_classify(args: argparse.Namespace) -> int:
    """focus clasificar: lo que usaste sin regla, uno a uno, o una web o app directamente."""
    style = _style()
    client = _connected(style)
    if client is None:
        return 1
    if args.que:
        if not args.categoria:
            print(style(_RED, "✗ Falta qué es: focus clasificar youtube.com distraccion (o productivo, neutral, prohibido)"))
            return 2
        kind = "app" if args.app else "domain"
        data = client.request("POST", "/api/classify", {"kind": kind, "value": args.que, "category": args.categoria})[1]
        if not data.get("ok"):
            print(style(_RED, f"✗ {data.get('error')}."))
            return 1
        warn = data.get("quarantine") or data.get("pending")
        print(style(_YELLOW if warn else _GREEN, f"{'!' if warn else '✓'} {data.get('message')}"))
        return 0
    data = client.request("GET", "/api/unclassified?limit=100")[1]
    items = data.get("items") or []
    print(style(_RED, f"{APP_NAME} · SIN CLASIFICAR"))
    if not items:
        print("  Todo lo que usaste esta semana tiene etiqueta. Así se hace.")
        return 0
    print(f"  {format_duration(data.get('total_s') or 0)} esta semana sin etiqueta (cuenta como neutral). Decide qué es cada cosa:")
    suggested = [i for i in items if i.get("suggested")]
    if suggested:
        print(f"  {len(suggested)} {'tiene' if len(suggested) == 1 else 'tienen'} sugerencia: " + ", ".join(f"{i['label']} → {_SUGGESTED_NAMES[i['suggested']]}" for i in suggested[:6]) + (" …" if len(suggested) > 6 else ""))
        try:
            all_in = input("  ¿Aceptar todas las sugerencias? [s/N] → ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if all_in in ("s", "si", "sí", "y"):
            body = {"items": [{"kind": i["kind"], "value": i["value"], "category": i["suggested"]} for i in suggested]}
            client.timeout = max(client.timeout, 120.0)  # cada una reescribe config.yaml: con muchas, tarda
            answer_many = client.request("POST", "/api/classify/many", body)[1]
            print(style(_GREEN if answer_many.get("ok") else _RED, f"    {'✓' if answer_many.get('ok') else '✗'} {answer_many.get('message') or answer_many.get('error')}"))
            items = [i for i in items if not i.get("suggested")]
    print(style(_DIM, "  [p] productivo · [n] neutral · [d] distracción · [x] prohibido · [a] la sugerencia · Intro, saltar · [q] salir"))
    for item in items:
        kind = "web" if item["kind"] == "domain" else "app"
        hint = f" · sugerido: {_SUGGESTED_NAMES[item['suggested']]}" if item.get("suggested") else ""
        line = f"  {item['label']} ({kind}) · {format_duration(item['seconds'])} en 7 días{hint}"
        try:
            answer = input(f"{line} → ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if answer in ("q", "salir"):
            return 0
        if answer == "a" and item.get("suggested"):
            category = item["suggested"]
        elif answer in _CATEGORY_KEYS:
            category = _CATEGORY_KEYS[answer]
        else:
            continue
        data = client.request("POST", "/api/classify", {"kind": item["kind"], "value": item["value"], "category": category})[1]
        if data.get("ok"):
            warn = data.get("quarantine") or data.get("pending")
            print(style(_YELLOW if warn else _GREEN, f"    {'!' if warn else '✓'} {data.get('message')}"))
        else:
            print(style(_RED, f"    ✗ {data.get('error')}."))
    return 0


def cmd_extension(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    config, note = _load_config_or_default(paths)
    if note:
        print(f"({note})")
    paths.ensure()
    xpi = build_xpi(PROJECT_ROOT, config.server.port, ensure_token(paths))
    print(f"Extensión empaquetada: {xpi}")
    print(f"  versión {extension_version(PROJECT_ROOT)}, puerto {config.server.port}, con tu token dentro")
    print("Cómo instalarla en Zen: mira «Extensión de Zen» en el README.")
    return 0


# -- focus hosts ----------------------------------------------------------------------
def cmd_hosts(args: argparse.Namespace) -> int:
    """Escribe en la salida cómo quedaría /etc/hosts (lo aplica scripts/hosts-block.sh con sudo)."""
    paths = Paths.from_env()
    config, note = _load_config_or_default(paths)
    if note:
        print(f"({note})", file=sys.stderr)
    current = Path(args.hosts).read_text(encoding="utf-8")
    for domain in hosts_skipped(config.blocked_domains):
        print(f"AVISO: /etc/hosts no admite comodines; «{domain}» queda fuera", file=sys.stderr)
    sys.stdout.write(render_hosts(current, config.blocked_domains, remove=args.remove))
    return 0


# -- focus config ---------------------------------------------------------------------
def cmd_gsd(args: argparse.Namespace) -> int:
    """Trae las tareas de GSD (solo lee su carpeta) y comprueba que han llegado todas."""
    paths = Paths.from_env()
    try:
        data, sent = read_gsd(Path(args.folder).expanduser())
    except TasksError as exc:
        print(f"No he traído nada: {exc}", file=sys.stderr)
        return 1
    paths.ensure()
    store = Store(paths.db_file)
    try:
        before = store.docs()
        if any(before.values()):
            if not args.reemplazar:
                print(
                    f"STAY HARD ya tiene {len(before['tasks'])} tareas. No toco nada. Con --reemplazar guardo una copia"
                    " de ellas y pongo las de GSD en su lugar.",
                    file=sys.stderr,
                )
                return 1
            now = time.time()
            write_copy(paths.data_dir / "copias" / "tareas", f"antes-de-importar_{datetime.fromtimestamp(now):%Y-%m-%d_%H%M%S}", before, now)
        store.docs_replace(data)
        store.reminders_mark(sent)
        after = store.docs()
    finally:
        store.close()
    for name in STORES:
        if sorted(after[name], key=lambda d: d["id"]) != sorted(data[name], key=lambda d: d["id"]):
            print(f"Algo no cuadra en «{name}»: había {len(data[name])} y han quedado {len(after[name])}.", file=sys.stderr)
            return 1
    done = sum(1 for t in after["tasks"] if t.get("completed"))
    print(
        f"Hecho. {len(after['tasks'])} tareas ({done} {'hecha' if done == 1 else 'hechas'}), {len(after['projects'])} proyectos,"
        f" {len(after['waitings'])} esperas, {len(after['sessions'])} sesiones y tus ajustes. Comprobado una a una: están todas."
    )
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    paths = Paths.from_env()
    if args.action == "path":
        print(paths.config_file)
        return 0
    if args.action == "apply":
        style = _style()
        client = _connected(style)
        if client is None:
            return 1
        return _run_action(client, {"kind": "config_apply"}, style)
    if args.action == "revert":
        style = _style()
        client = _connected(style)
        if client is None:
            return 1
        data = client.request("POST", "/api/config/revert", {})[1]
        print(style(_GREEN, f"✓ {data.get('message')}") if data.get("ok") else style(_RED, f"✗ {data.get('error')}."))
        return 0 if data.get("ok") else 1
    if args.action == "edit":
        paths.ensure()
        if ensure_config_file(paths):
            print(f"Creado {paths.config_file} a partir del ejemplo.")
        print(f"Abriendo {paths.config_file}…")
        subprocess.Popen(["xdg-open", str(paths.config_file)], start_new_session=True)
        return 0
    if not paths.config_file.exists():
        print(f"No existe {paths.config_file}. Se crea al arrancar el demonio la primera vez.")
        return 1
    try:
        config = load_config(paths.config_file)
    except ConfigError as exc:
        print(f"{paths.config_file} tiene {len(exc.problems)} error(es):")
        for problem in exc.problems:
            print(f"  ✗ {problem}")
        return 2
    for warning in config.warnings:
        print(f"  ! {warning}")
    print(f"OK: {len(config.rules)} reglas, {len(config.blocked_apps)} apps y {len(config.blocked_domains)} dominios prohibidos.")
    return 0


def _schedule_options(parser: argparse.ArgumentParser, editing: bool) -> None:
    """Opciones comunes de schedule add y edit (al editar, sin valor por defecto: solo cambia lo que pongas)."""
    parser.add_argument("--perfil", default=None if editing else "estudio", help="perfil de bloqueo de config.yaml")
    parser.add_argument(
        "--rigidez", choices=("none", "delay", "challenge", "locked"), default=None if editing else "none"
    )
    parser.add_argument("--espera", type=float, help="minutos de espera, para la rigidez delay")
    parser.add_argument("--desafio", help="desafío, para challenge o locked (si no, el de config.yaml)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="focus", description=f"{APP_NAME} — control del tiempo de pantalla")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="ORDEN")

    p = sub.add_parser("app", help="la ventana de STAY HARD (la abre el icono del escritorio)")
    p.set_defaults(func=cmd_app)

    p = sub.add_parser("status", help="qué está viendo ahora el vigilante")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("today", help="resumen del día")
    p.add_argument("--day", metavar="AAAA-MM-DD", help="otro día")
    p.set_defaults(func=cmd_today)

    p = sub.add_parser("quit", help="parar la vigilancia (exige esperar y escribir una frase)")
    p.set_defaults(func=cmd_quit)

    p = sub.add_parser("schedule", help="horarios: list, add, edit, rm (borrar) o skip (saltarse esta vez)")
    schedule_sub = p.add_subparsers(dest="action", required=True, metavar="ACCIÓN")
    schedule_sub.add_parser("list", help="ver los horarios")
    q = schedule_sub.add_parser("add", help="crear un horario (gratis)")
    q.add_argument("nombre")
    q.add_argument("dias", help="lun-vie, lun,mie,vie, finde, todos…")
    q.add_argument("inicio", help="HH:MM")
    q.add_argument("fin", help="HH:MM (si es antes que el inicio, cruza la medianoche)")
    _schedule_options(q, editing=False)
    q = schedule_sub.add_parser("edit", help="cambiar un horario (si relaja, cuesta)")
    q.add_argument("id", type=int)
    q.add_argument("--nombre")
    q.add_argument("--dias")
    q.add_argument("--inicio")
    q.add_argument("--fin")
    _schedule_options(q, editing=True)
    for name, helptext in (("rm", "borrar un horario"), ("skip", "saltarse un horario activo hasta que acabe esta vez")):
        q = schedule_sub.add_parser(name, help=helptext)
        q.add_argument("id", type=int)
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("challenge", help="desafíos: list (ver) o practice (probar uno sin consecuencias)")
    challenge_sub = p.add_subparsers(dest="action", required=True, metavar="ACCIÓN")
    challenge_sub.add_parser("list", help="ver los desafíos")
    q = challenge_sub.add_parser("practice", help="practicar uno (no cuenta para la escalada)")
    q.add_argument("nombre", nargs="?", help="el desafío (si no, el de config.yaml)")
    p.set_defaults(func=cmd_challenge)

    p = sub.add_parser("start", help="empezar una sesión de focus: temporizador, pomodoro o cronómetro")
    p.add_argument("nombre", nargs="?", help="cómo se llama (p. ej. «Tema 4»)")
    p.add_argument("--modo", choices=SESSION_MODES, help="timer (temporizador), pomodoro o stopwatch (cronómetro)")
    p.add_argument("--minutos", type=float, help="temporizador: cuánto dura; pomodoro: minutos de cada pomodoro")
    p.add_argument("--ciclos", type=int, help="pomodoro: cuántos pomodoros")
    p.add_argument("--minimo", type=float, help="cronómetro: minutos antes de poder terminarlo (luego, gratis)")
    p.add_argument("--perfil", help="perfil de bloqueo de config.yaml")
    p.add_argument("--rigidez", choices=RIGIDITIES, help="lo que cuesta rendirse antes de tiempo")
    p.add_argument("--espera", type=float, help="minutos de espera, para la rigidez delay")
    p.add_argument("--desafio", help="desafío, para la rigidez challenge (si no, el de config.yaml)")
    p.add_argument("--preguntar", action="store_true", help="pregunta cada cosa (lo usa el icono)")
    p.add_argument("--fondo", action="store_true", help="empieza y devuelve la terminal, sin la vista en directo")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("stop", help="terminar la sesión (cumplida, gratis; rendirse antes cuesta lo que diga su rigidez)")
    p.set_defaults(func=cmd_session_action)
    p = sub.add_parser("pause", help="pausar la sesión (pausas limitadas; sin número, la más larga)")
    p.add_argument("minutos", nargs="?", type=float)
    p.set_defaults(func=cmd_session_action)
    p = sub.add_parser("resume", help="volver de la pausa antes de que acabe")
    p.set_defaults(func=cmd_session_action)
    p = sub.add_parser("extend", help="alargar el temporizador (gratis)")
    p.add_argument("minutos", type=float)
    p.set_defaults(func=cmd_session_action)
    p = sub.add_parser("session", help="la sesión en directo: tiempo y pausas")
    p.add_argument("--una-vez", action="store_true", help="enseñarla una vez y salir")
    p.set_defaults(func=cmd_session)

    p = sub.add_parser("panel", help="abrir el panel web (tareas, proyectos, gráficas, sesiones, horarios y reglas)")
    p.add_argument("seccion", nargs="?", default="hoy", choices=PANEL_SECTIONS, metavar="sección")
    p.set_defaults(func=cmd_panel)

    p = sub.add_parser("tray", help="el icono de la barra de arriba (lo arranca el servicio)")
    p.set_defaults(func=cmd_tray)

    p = sub.add_parser("block", help="lista prohibida: add DOMINIO (gratis, al momento) o list")
    p.add_argument("action", choices=("add", "list"))
    p.add_argument("dominio", nargs="?", help="p. ej. youtube.com (vale también una dirección entera)")
    p.set_defaults(func=cmd_block)

    p = sub.add_parser(
        "clasificar",
        aliases=["classify"],
        help="decir qué es cada web o app: sin nada, repasa lo que usaste sin etiqueta (lo nuevo, gratis)",
    )
    p.add_argument("que", nargs="?", help="una web (chatgpt.com) o, con --app, una app (org.gnome.Papers)")
    p.add_argument("categoria", nargs="?", help="productivo, neutral, distraccion o prohibido")
    p.add_argument("--app", action="store_true", help="lo que se clasifica es una app, no una web")
    p.set_defaults(func=cmd_classify)

    p = sub.add_parser("restart", help="reiniciar el vigilante (para cargar código nuevo); no lo para")
    p.set_defaults(func=cmd_restart)

    p = sub.add_parser("service", help="instalar el vigilante como servicio de systemd o ver su estado")
    p.add_argument("action", choices=("install", "status"))
    p.set_defaults(func=cmd_service)

    p = sub.add_parser("extension", help="empaquetar la extensión de Zen")
    p.add_argument("action", choices=("build",))
    p.set_defaults(func=cmd_extension)

    p = sub.add_parser("hosts", help="cómo quedaría /etc/hosts con la lista prohibida (para scripts/hosts-block.sh)")
    p.add_argument("action", choices=("render",))
    p.add_argument("--hosts", default="/etc/hosts", help="archivo de partida (por defecto /etc/hosts)")
    p.add_argument("--remove", action="store_true", help="quitar el bloque de STAY HARD")
    p.set_defaults(func=cmd_hosts)

    p = sub.add_parser("gsd", help="traer las tareas y proyectos de GSD (su carpeta data)")
    p.add_argument("folder", nargs="?", default=str(PROJECT_ROOT.parent / "gsd" / "data"), help="la carpeta data de GSD")
    p.add_argument("--reemplazar", action="store_true", help="aunque ya haya tareas (antes guarda una copia)")
    p.set_defaults(func=cmd_gsd)

    p = sub.add_parser("config", help="ruta, comprobación o edición de config.yaml")
    p.add_argument(
        "action",
        choices=("path", "check", "edit", "apply", "revert"),
        help="path: dónde está; check: busca errores; edit: lo abre; apply: aplica lo que relaja (con desafío)",
    )
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("daemon", help="arranca el demonio en esta terminal (para pruebas)")
    p.add_argument("-v", "--verbose", action="store_true", help="muestra cada cambio de actividad")
    p.set_defaults(func=cmd_daemon)

    p = sub.add_parser("probe", help="pregunta directamente a GNOME qué ventana hay delante (sin el demonio)")
    p.add_argument("--watch", type=float, metavar="SEG", help="repite cada segundo durante SEG segundos")
    p.set_defaults(func=cmd_probe)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print()
        return 130
