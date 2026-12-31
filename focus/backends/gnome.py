"""Backend para GNOME (Wayland o X11): habla por D-Bus con GNOME Shell.

- Ventana activa: la extensión «stayhard@focus.local» (carpeta gnome-extension/),
  que publica el servicio org.stayhard.Shell. GNOME no deja que un programa
  normal pregunte por la ventana activa; una extensión sí puede.
- Inactividad: org.gnome.Mutter.IdleMonitor, que ya viene con GNOME.
- Pantalla bloqueada: org.gnome.ScreenSaver.

D-Bus es el «buzón» por el que se hablan los programas de tu sesión.
"""

from __future__ import annotations

import json
from typing import Any

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from ..models import FocusSnapshot, WindowInfo  # noqa: E402
from .base import BackendUnavailable  # noqa: E402

EXT_UUID = "stayhard@focus.local"
EXT_BUS = "org.stayhard.Shell"
EXT_PATH = "/org/stayhard/Shell"
EXT_IFACE = "org.stayhard.Shell"
EXT_API_VERSION = 1

_TIMEOUT_MS = 800


def session_bus() -> Gio.DBusConnection:
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        raise BackendUnavailable(f"no hay bus de sesión D-Bus ({exc.message})") from exc


def _call(
    bus: Gio.DBusConnection,
    dest: str,
    path: str,
    iface: str,
    method: str,
    params: GLib.Variant | None,
    reply: str,
) -> tuple[Any, ...]:
    try:
        result = bus.call_sync(
            dest,
            path,
            iface,
            method,
            params,
            GLib.VariantType.new(reply),
            Gio.DBusCallFlags.NO_AUTO_START,
            _TIMEOUT_MS,
            None,
        )
    except GLib.Error as exc:
        remote = Gio.DBusError.get_remote_error(exc) or ""
        if remote.endswith(("NameHasNoOwner", "ServiceUnknown")):
            raise BackendUnavailable(f"{dest} no está en el bus") from exc
        raise BackendUnavailable(f"{dest}.{method} falló: {exc.message}") from exc
    return tuple(result.unpack())


def process_name(pid: int | None) -> str | None:
    """Nombre corto del proceso (lo que sale en `top`)."""
    if not pid:
        return None
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def window_from_json(data: dict[str, Any]) -> WindowInfo:
    app_id = data.get("app_id")
    if isinstance(app_id, str):
        if app_id.startswith("window:"):
            # GNOME inventa «window:N» cuando no encuentra el .desktop de la ventana.
            app_id = None
        elif app_id.endswith(".desktop"):
            app_id = app_id[: -len(".desktop")]
    pid = data.get("pid")
    pid = pid if isinstance(pid, int) and pid > 0 else None

    def text(key: str) -> str | None:
        value = data.get(key)
        return value if isinstance(value, str) and value else None

    return WindowInfo(
        app_id=app_id or None,
        app_name=text("app_name"),
        wm_class=text("wm_class"),
        wm_class_instance=text("wm_class_instance"),
        sandboxed_app_id=text("sandboxed_app_id"),
        gtk_app_id=text("gtk_app_id"),
        process=process_name(pid),
        title=text("title"),
        pid=pid,
    )


class GnomeShellWindowBackend:
    """Ventana activa a través de la extensión de GNOME Shell."""

    name = "gnome"

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        self._bus = bus or session_bus()

    def _ext(self, method: str, params: GLib.Variant | None = None, reply: str = "(s)") -> tuple[Any, ...]:
        try:
            return _call(self._bus, EXT_BUS, EXT_PATH, EXT_IFACE, method, params, reply)
        except BackendUnavailable as exc:
            raise BackendUnavailable(f"la extensión de GNOME «{EXT_UUID}» no responde ({exc})") from exc

    def focused(self) -> FocusSnapshot:
        (raw,) = self._ext("GetFocusedWindow")
        data = json.loads(raw)
        if data.get("api") != EXT_API_VERSION:
            raise BackendUnavailable(
                f"la extensión de GNOME es de otra versión (API {data.get('api')}, se esperaba {EXT_API_VERSION});"
                " reinstálala y vuelve a entrar en la sesión"
            )
        window = data.get("window")
        return FocusSnapshot(
            window=window_from_json(window) if isinstance(window, dict) else None,
            locked=bool(data.get("locked")),
            overview=bool(data.get("overview")),
        )

    def list_windows(self) -> list[WindowInfo]:
        (raw,) = self._ext("ListWindows")
        return [window_from_json(w) for w in json.loads(raw).get("windows", []) if isinstance(w, dict)]

    def minimize_app(self, app: str) -> int:
        (count,) = self._ext("MinimizeApp", GLib.Variant("(s)", (app,)), "(i)")
        return int(count)

    def close_app(self, app: str) -> int:
        (count,) = self._ext("CloseApp", GLib.Variant("(s)", (app,)), "(i)")
        return int(count)


SHELL_BUS = "org.gnome.Shell"
SHELL_PATH = "/org/gnome/Shell"
SHELL_EXTENSIONS = "org.gnome.Shell.Extensions"
EXTENSION_ACTIVE = 1  # ExtensionState.ENABLED (ACTIVE)


class GnomeExtensionControl:
    """Mira y arregla la extensión de STAY HARD en GNOME Shell (fase 7).

    Si alguien la desactiva (o desactiva todas las extensiones), el vigilante
    deja de ver qué ventana tienes delante: esto permite volver a activarla.
    """

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        self._bus = bus or session_bus()

    def info(self) -> dict[str, Any]:
        """El estado de la extensión ({} si GNOME no la conoce: no está instalada)."""
        (info,) = _call(self._bus, SHELL_BUS, SHELL_PATH, SHELL_EXTENSIONS, "GetExtensionInfo", GLib.Variant("(s)", (EXT_UUID,)), "(a{sv})")
        return dict(info)

    def enable(self) -> bool:
        (ok,) = _call(self._bus, SHELL_BUS, SHELL_PATH, SHELL_EXTENSIONS, "EnableExtension", GLib.Variant("(s)", (EXT_UUID,)), "(b)")
        return bool(ok)

    def user_extensions_enabled(self) -> bool:
        (value,) = _call(
            self._bus, SHELL_BUS, SHELL_PATH, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (SHELL_EXTENSIONS, "UserExtensionsEnabled")), "(v)",
        )
        return bool(value)

    def set_user_extensions_enabled(self, value: bool) -> None:
        _call(
            self._bus, SHELL_BUS, SHELL_PATH, "org.freedesktop.DBus.Properties", "Set",
            GLib.Variant("(ssv)", (SHELL_EXTENSIONS, "UserExtensionsEnabled", GLib.Variant("b", value))), "()",
        )


class GnomeIdleBackend:
    """Inactividad (Mutter) y bloqueo de pantalla (GNOME Shell)."""

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        self._bus = bus or session_bus()

    def idle_ms(self) -> int:
        (ms,) = _call(
            self._bus,
            "org.gnome.Mutter.IdleMonitor",
            "/org/gnome/Mutter/IdleMonitor/Core",
            "org.gnome.Mutter.IdleMonitor",
            "GetIdletime",
            None,
            "(t)",
        )
        return int(ms)

    def screen_locked(self) -> bool | None:
        try:
            (active,) = _call(
                self._bus,
                "org.gnome.ScreenSaver",
                "/org/gnome/ScreenSaver",
                "org.gnome.ScreenSaver",
                "GetActive",
                None,
                "(b)",
            )
        except BackendUnavailable:
            return None
        return bool(active)

    def lock_screen(self) -> bool:
        try:
            _call(self._bus, "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "Lock", None, "()")
        except BackendUnavailable:
            return False
        return True
