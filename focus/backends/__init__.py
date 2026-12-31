"""Elige el backend según el escritorio."""

from __future__ import annotations

from typing import Any

import os
from collections.abc import Mapping

from .base import BackendUnavailable, IdleBackend, WindowBackend

__all__ = ["BackendUnavailable", "IdleBackend", "WindowBackend", "create_backends", "detect_backend"]


def detect_backend(env: Mapping[str, str] | None = None) -> str:
    """"gnome" si el escritorio es GNOME (Wayland o X11); "x11" si es otro escritorio X11."""
    env = os.environ if env is None else env
    desktop = env.get("XDG_CURRENT_DESKTOP", "").lower()  # en Ubuntu: "ubuntu:GNOME"
    if "gnome" in desktop:
        return "gnome"
    session = env.get("XDG_SESSION_TYPE", "").lower()
    if session == "x11" or (env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY")):
        return "x11"
    # Sin pistas (p. ej. un servicio sin variables de entorno): GNOME es lo habitual en Ubuntu.
    return "gnome"


def create_extension_control(kind: str = "auto") -> Any:
    """Quien mira y arregla la extensión de GNOME (None fuera de GNOME)."""
    if kind == "auto":
        kind = detect_backend()
    if kind != "gnome":
        return None
    from .gnome import GnomeExtensionControl

    try:
        return GnomeExtensionControl()
    except BackendUnavailable:
        return None


def create_backends(kind: str = "auto") -> tuple[WindowBackend, IdleBackend]:
    if kind == "auto":
        kind = detect_backend()
    if kind == "gnome":
        from .gnome import GnomeIdleBackend, GnomeShellWindowBackend, session_bus

        bus = session_bus()
        return GnomeShellWindowBackend(bus), GnomeIdleBackend(bus)
    if kind == "x11":
        from .x11 import create_x11_backends

        return create_x11_backends()
    raise BackendUnavailable(f"backend desconocido «{kind}»")
