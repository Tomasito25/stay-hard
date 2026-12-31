"""El icono de STAY HARD en la barra de arriba de GNOME (la «bandeja»).

    python3 -m focus tray

De un vistazo:
  - El punto del icono tiene el color de lo que tienes delante: verde
    productivo, gris neutral, naranja distracción, rojo prohibido. Hueco si
    estás inactivo o con la pantalla bloqueada; tachado si el vigilante no
    responde.
  - El anillo se pone rojo mientras hay una sesión de focus, y al lado sale lo
    que le queda (31:12), «PAUSA» o «DESCANSO».
Al pulsarlo: cómo vas hoy, empezar una sesión de un clic (25, 50 o 90 min, o
cronómetro), decir qué es lo que tienes delante (productivo, neutral,
distracción o prohibido), la sesión (pausar, volver, alargar; terminarla
cuando has cumplido es gratis, rendirse te lleva al panel a pagar su
fricción) y accesos al panel web.

No decide nada: todo se lo pide al vigilante por la API local, como la orden
`focus`. Cerrarlo no para la vigilancia.
"""

from __future__ import annotations

import fcntl
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .client import ApiClient, DaemonUnavailable, Refused
from .config import Config, ConfigError, load_config
from .notify import ask, notify
from .paths import Paths
from .server import PANEL_SECTIONS
from .timeutil import format_duration

log = logging.getLogger("focus.tray")

ICON_DIR = Path(__file__).resolve().parent / "data" / "tray"
POLL_SECONDS = 2.0
ASK_AFTER_S = 20.0  # lo nuevo tiene que estar delante este rato antes de preguntar (no por un vistazo)
PREFS_EVERY_S = 60.0
DEFAULT_RULE = "por defecto"
LABELS = {
    "productive": "PRODUCTIVO",
    "neutral": "NEUTRAL",
    "distracting": "DISTRACCIÓN",
    "blocked": "PROHIBIDO",
    "idle": "INACTIVO",
    "locked": "PANTALLA BLOQUEADA",
    "unknown": "SIN DATOS",
}
Json = dict[str, Any]
NOT_CLASSIFIABLE = ("idle", "locked", "unknown")
CATEGORY_NAMES = {"productive": "productivo", "neutral": "neutral", "distracting": "distracción", "blocked": "prohibido"}


@dataclass(frozen=True)
class TrayView:
    """Lo que enseña el icono y su menú para un estado del vigilante."""

    icon: str
    label: str
    now: str
    budget: str
    session: str
    has_session: bool = False
    can_pause: bool = False
    can_resume: bool = False
    can_extend: bool = False
    # Lo que tienes delante, para clasificarlo de un clic: ("domain" | "app", valor) y cómo se llama.
    target: tuple[str, str] | None = None
    target_label: str = ""
    category: str = ""
    # Acabar la sesión: «free» (terminar, gratis), «costs» (rendirse en el panel) o «no» (aún no se puede).
    stop: str = ""
    stop_text: str = ""


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds + 0.5))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def tray_view(status: Json | None, max_pauses: int = 2) -> TrayView:
    """Del estado de la API (o None si no responde) a lo que se enseña. Sin GTK: se puede probar."""
    if status is None:
        return TrayView(
            icon="stayhard-off",
            label="",
            now="El vigilante no responde",
            budget="Ábrelo desde el icono del escritorio",
            session="",
        )
    activity = status.get("activity") or {}
    category = activity.get("category", "unknown")
    session = status.get("session")
    base = category if category in ("productive", "neutral", "distracting", "blocked") else "idle"
    icon = f"stayhard-{base}" + ("-session" if session else "")
    what = activity.get("domain") or activity.get("app_label") or activity.get("app") or ""
    now = f"Ahora: {LABELS.get(category, category.upper())}" + (f" · {what}" if what and base != "idle" else "")
    budget = status.get("budget")
    if budget:
        used, total = format_duration(budget["used_s"]), format_duration(budget["total_s"])
        if budget.get("nothing_yet") or (budget["total_s"] <= 0 and budget["used_s"] <= 0):
            budget_text = "Ocio: 0 min por ahora (se gana trabajando)"
        elif budget.get("exhausted"):
            budget_text = f"Ocio: AGOTADO ({used} de {total})"
        else:
            spent = f"{used} de {total}" if budget["used_s"] >= 60 else f"nada gastado de {total}"
            budget_text = f"Ocio: {spent} · quedan {format_duration(budget['remaining_s'])}"
    else:
        budget_text = "Ocio: sin datos todavía"
    target: tuple[str, str] | None = None
    target_label = ""
    category = activity.get("category", "")
    if category and category not in NOT_CLASSIFIABLE and not str(activity.get("app", "")).startswith("("):
        if activity.get("domain"):
            target, target_label = ("domain", activity["domain"]), activity["domain"]
        elif activity.get("source") != "browser" and activity.get("app"):
            target, target_label = ("app", activity["app"]), activity.get("app_label") or activity["app"]
    common = {"target": target, "target_label": target_label, "category": category if target else ""}
    if not session:
        return TrayView(icon=icon, label="", now=now, budget=budget_text, session="Sin sesión de focus", **common)
    phase = session["phase"]
    name = f"«{session['name']}»"
    if phase["kind"] == "frozen":
        label, text = "CONGELADA", f"Sesión {name}: congelada (no estabas); sigue sola al volver"
    elif phase["kind"] == "paused":
        left = (session.get("pause_until") or status.get("now", 0)) - status.get("now", 0)
        label, text = f"PAUSA {_clock(left)}", f"Sesión {name}: en pausa ({_clock(left)})"
    elif session["mode"] == "stopwatch":
        label, text = _clock(session["elapsed_s"]), f"Sesión {name}: llevas {format_duration(session['elapsed_s'])}"
    elif phase["kind"] == "break":
        left = phase.get("left_s") or 0
        label, text = f"DESCANSO {_clock(left)}", f"Sesión {name}: descanso, quedan {_clock(left)}"
    else:
        left = phase.get("left_s") or 0
        label = _clock(left)
        extra = f" (pomodoro {phase['number']} de {phase['total']})" if session["mode"] == "pomodoro" else ""
        text = f"Sesión {name}{extra}: quedan {_clock(left)}"
    paused = phase["kind"] == "paused"
    if session["mode"] == "stopwatch":
        left = (session.get("min_s") or 0) - session.get("elapsed_s", 0)
        stop, stop_text = ("free", f"Terminar {name}") if left <= 0 else ("no", f"Terminar: faltan {_clock(left)} del mínimo")
    elif session.get("rigidity") == "locked":
        stop, stop_text = "no", "Locked: sin rendición hasta el final"
    elif session.get("rigidity") == "none":
        stop, stop_text = "free", f"Terminar {name} antes (gratis)"
    else:
        stop, stop_text = "costs", "Rendirse… (te costará)"
    return TrayView(
        icon=icon,
        label=label,
        now=now,
        budget=budget_text,
        session=text,
        has_session=True,
        can_pause=not paused and session.get("pauses_used", 0) < max_pauses,
        can_resume=paused,
        can_extend=session["mode"] == "timer",
        stop=stop,
        stop_text=stop_text,
        **common,
    )


def new_target(status: Json | None) -> tuple[tuple[str, str], str] | None:
    """Lo que tienes delante si aún no tiene regla (cae en «por defecto»): ((tipo, valor), nombre)."""
    if not status:
        return None
    activity = status.get("activity") or {}
    if activity.get("rule") != DEFAULT_RULE:
        return None
    view = tray_view(status)
    if view.target is None:
        return None
    return view.target, view.target_label


class AskNew:
    """Decide cuándo preguntar «¿qué es esto?» por algo nuevo. Sin GTK: se puede probar."""

    def __init__(self) -> None:
        self.candidate: tuple[str, str] | None = None
        self.since = 0.0
        self.asked: set[tuple[str, str]] = set()

    def check(self, status: Json | None, now: float, enabled: bool = True) -> tuple[tuple[str, str], str] | None:
        found = new_target(status) if enabled else None
        if found is None:
            self.candidate = None
            return None
        target, label = found
        if target != self.candidate:
            self.candidate, self.since = target, now
            return None
        if target in self.asked or now - self.since < ASK_AFTER_S:
            return None
        self.asked.add(target)  # una vez por cosa: si lo cierras sin elegir, sigue en el panel
        return target, label


class Tray:  # pragma: no cover - necesita GTK y una sesión gráfica (se prueba a mano y por D-Bus)
    def __init__(self, paths: Paths) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
        from gi.repository import GLib, Gtk

        self.Gtk, self.GLib, self.AppIndicator = Gtk, GLib, AppIndicator
        self.paths = paths
        self.max_pauses = 2
        self.view: TrayView | None = None
        self.asker = AskNew()
        self.ask_new = True
        self._prefs_at = 0.0
        self.indicator = AppIndicator.Indicator.new(
            "stayhard", "stayhard-off", AppIndicator.IndicatorCategory.APPLICATION_STATUS
        )
        self.indicator.set_icon_theme_path(str(ICON_DIR))
        self.indicator.set_title("STAY HARD")
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self.menu = Gtk.Menu()
        self.item_now = self._item("…", None)
        self.item_budget = self._item("…", None)
        self.item_session = self._item("…", None)
        self._separator()
        self._item("Abrir el panel", lambda: self.open_panel("hoy"))
        self.item_start = self._item("Empezar ya", None)
        start_menu = Gtk.Menu()
        for minutes in (25, 50, 90):
            self._item(f"{minutes} min", lambda m=minutes: self.act({"kind": "session_start", "session": {"mode": "timer", "minutes": m}}), start_menu)
        self._item("Cronómetro", lambda: self.act({"kind": "session_start", "session": {"mode": "stopwatch"}}), start_menu)
        self._item("Con más opciones…", lambda: self.open_panel("sesiones"), start_menu)
        start_menu.show_all()
        self.item_start.set_submenu(start_menu)
        self.item_pause = self._item("Pausar 5 minutos", lambda: self.act({"kind": "session_pause", "minutes": 5}))
        self.item_resume = self._item("Volver de la pausa", lambda: self.act({"kind": "session_resume"}))
        self.item_extend = self._item("Alargar 10 minutos", lambda: self.act({"kind": "session_extend", "minutes": 10}))
        self.item_stop = self._item("Rendirse… (te costará)", self.stop_session)
        self.item_classify = self._item("Esto es…", None)
        classify_menu = Gtk.Menu()
        self.classify_items = {}
        for category, text in (("productive", "Productivo"), ("neutral", "Neutral"), ("distracting", "Distracción"), ("blocked", "Prohibir")):
            self.classify_items[category] = self._item(text, lambda c=category: self.classify(c), classify_menu)
        classify_menu.show_all()
        self.item_classify.set_submenu(classify_menu)
        self._separator()
        self._item("La semana", lambda: self.open_panel("semana"))
        self._item("Horarios", lambda: self.open_panel("horarios"))
        self._item("Reglas y config.yaml", lambda: self.open_panel("reglas"))
        self._item("Ajustes…", lambda: self.open_panel("ajustes"))
        self.menu.show_all()
        self.indicator.set_menu(self.menu)
        for item in (self.item_now, self.item_budget, self.item_session):
            item.set_sensitive(False)
        self.apply(None)
        threading.Thread(target=self._poll, name="focus-tray-poll", daemon=True).start()

    # -- menú ---------------------------------------------------------------------------
    def _item(self, text: str, action: Any, menu: Any = None) -> Any:
        item = self.Gtk.MenuItem(label=text)
        if action is not None:
            item.connect("activate", lambda *_: threading.Thread(target=action, daemon=True).start())
        (menu or self.menu).append(item)
        return item

    def _separator(self) -> None:
        self.menu.append(self.Gtk.SeparatorMenuItem())

    def apply(self, status: Json | None) -> bool:
        view = tray_view(status, self.max_pauses)
        if view == self.view:
            return False
        self.view = view
        self.indicator.set_icon_full(view.icon, "STAY HARD")
        self.indicator.set_label(view.label, "DESCANSO 00:00")
        self.item_now.set_label(view.now)
        self.item_budget.set_label(view.budget)
        self.item_session.set_label(view.session)
        self.item_session.set_visible(bool(view.session))
        self.item_start.set_visible(status is not None and not view.has_session)
        self.item_pause.set_visible(view.can_pause)
        self.item_resume.set_visible(view.can_resume)
        self.item_extend.set_visible(view.can_extend)
        self.item_stop.set_visible(view.has_session)
        self.item_stop.set_label(view.stop_text or "Rendirse… (te costará)")
        self.item_stop.set_sensitive(view.stop in ("free", "costs"))
        self.item_classify.set_visible(view.target is not None)
        if view.target is not None:
            self.item_classify.set_label(f"«{view.target_label}» es…")
            for category, item in self.classify_items.items():
                item.set_sensitive(category != view.category)  # lo que ya es, no se elige
        return False  # para GLib.idle_add: una sola vez

    # -- datos ---------------------------------------------------------------------------
    def _client(self) -> ApiClient | None:
        try:
            config = load_config(self.paths.config_file) if self.paths.config_file.exists() else Config()
        except ConfigError:
            config = Config()
        self.max_pauses = config.sessions.max_pauses
        try:
            return ApiClient.from_paths(self.paths, config)
        except (OSError, DaemonUnavailable):
            return None

    def _poll(self) -> None:
        client: ApiClient | None = None
        while True:
            status = None
            try:
                client = client or self._client()
                if client is not None:
                    status = client.status()
                    if time.monotonic() - self._prefs_at > PREFS_EVERY_S:
                        self._prefs_at = time.monotonic()
                        prefs = client.request("GET", "/api/prefs")[1].get("prefs") or {}
                        self.ask_new = bool(prefs.get("ask_new", True))
            except (DaemonUnavailable, Refused, OSError):
                client = None  # a la siguiente vuelve a leer el puerto y el token
            self.GLib.idle_add(self.apply, status)
            found = self.asker.check(status, time.monotonic(), self.ask_new)
            if found is not None:
                threading.Thread(target=self.ask_what, args=found, name="focus-tray-ask", daemon=True).start()
            time.sleep(POLL_SECONDS)

    # -- acciones ------------------------------------------------------------------------
    def act(self, action: Json) -> None:
        client = self._client()
        if client is None:
            notify("STAY HARD", "El vigilante no responde.", "normal")
            return
        try:
            answer = client.action_start(action)
        except DaemonUnavailable as exc:
            notify("STAY HARD", f"El vigilante no responde ({exc}).", "normal")
            return
        if answer.get("done"):
            notify("STAY HARD", str(answer.get("message")), "low")
        elif answer.get("session"):
            client.action_cancel(answer["session"]["id"])  # cuesta: eso se hace en el panel
            self.open_panel("sesiones")
        else:
            notify("STAY HARD", f"No: {answer.get('error')}.", "normal")

    def stop_session(self) -> None:
        """Terminar lo cumplido es gratis y va aquí mismo; rendirse se paga en el panel."""
        view = self.view
        if view is not None and view.stop == "free":
            self.act({"kind": "session_stop"})
        else:
            self.open_panel("sesiones")

    def classify(self, category: str) -> None:
        view = self.view
        client = self._client()
        if view is None or view.target is None or client is None:
            return
        kind, value = view.target
        try:
            answer = client.request("POST", "/api/classify", {"kind": kind, "value": value, "category": category})[1]
        except DaemonUnavailable as exc:
            notify("STAY HARD", f"El vigilante no responde ({exc}).", "normal")
            return
        notify("STAY HARD", str(answer.get("message") if answer.get("ok") else f"No: {answer.get('error')}."), "normal")

    def ask_what(self, target: tuple[str, str], label: str) -> None:
        """«¿Qué es esto?» con botones, en cuanto aparece algo nuevo. Se apaga en Ajustes del panel."""
        what = "Esta web" if target[0] == "domain" else "Esta app"
        key = ask(
            f"STAY HARD: ¿qué es «{label}»?",
            f"{what} aún no tiene etiqueta y cuenta como neutral. Elige ahora y no te vuelvo a preguntar.",
            [("productive", "Productivo"), ("neutral", "Neutral"), ("distracting", "Distracción")],
        )
        if key is None:
            return
        client = self._client()
        if client is None:
            return
        try:
            answer = client.request("POST", "/api/classify", {"kind": target[0], "value": target[1], "category": key})[1]
        except DaemonUnavailable:
            return
        notify("STAY HARD", str(answer.get("message") if answer.get("ok") else f"No: {answer.get('error')}."), "low")

    def open_panel(self, section: str = "hoy") -> None:
        open_panel(self.paths, section)

    def run(self) -> int:
        self.Gtk.main()
        return 0


def open_panel(paths: Paths, section: str = "hoy") -> tuple[bool, str]:
    """Pide al vigilante un enlace de un solo uso y lo abre en el navegador."""
    try:
        config = load_config(paths.config_file) if paths.config_file.exists() else Config()
    except ConfigError:
        config = Config()
    try:
        client = ApiClient.from_paths(paths, config)
        answer = client.request("POST", "/api/panel/code", {})[1]
    except (OSError, DaemonUnavailable) as exc:
        notify("STAY HARD", f"El vigilante no responde ({exc}).", "normal")
        return False, f"el vigilante no responde ({exc})"
    if not answer.get("ok"):
        return False, str(answer.get("error"))
    url = answer["url"] + (f"&to={section}" if section in PANEL_SECTIONS else "")
    try:
        from gi.repository import Gio

        Gio.AppInfo.launch_default_for_uri(url, None)
    except Exception:  # sin GLib (o sin navegador por defecto): xdg-open
        import subprocess

        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True, url


def run_tray(paths: Paths) -> int:  # pragma: no cover - sesión gráfica
    """Arranca el icono si no hay otro ya (un solo icono por sesión)."""
    paths.ensure()
    lock = os.open(paths.runtime_dir / "tray.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("El icono de STAY HARD ya está en la barra de arriba.")
        return 0
    return Tray(paths).run()
