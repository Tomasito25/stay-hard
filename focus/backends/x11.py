"""Backend para escritorios X11 que no son GNOME — NO IMPLEMENTADO (interfaz documentada).

Tu sesión es GNOME en Wayland, que usa el backend `gnome`. Este archivo deja
escrito qué haría falta para otros escritorios X11 (XFCE, MATE, i3…):

Ventana activa (con python-xlib, paquete python3-xlib):
    root = display.screen().root
    ventana = root.get_full_property(_NET_ACTIVE_WINDOW, AnyPropertyType).value[0]
    de esa ventana: WM_CLASS (clase), _NET_WM_NAME (título), _NET_WM_PID (pid).

Inactividad:
    extensión XScreenSaver (XScreenSaverQueryInfo → ms_since_user_input),
    o el programa `xprintidle`, que devuelve los milisegundos sin actividad.

Minimizar / cerrar:
    XIconifyWindow para minimizar; mensaje de cliente _NET_CLOSE_WINDOW para cerrar.

Bloqueo de pantalla:
    `xdg-screensaver status` o el D-Bus org.freedesktop.ScreenSaver si existe.

Para implementarlo, crea clases que cumplan WindowBackend e IdleBackend
(backends/base.py) y devuélvelas en backends/__init__.py.
"""

from __future__ import annotations

from typing import NoReturn

from .base import BackendUnavailable


def create_x11_backends() -> NoReturn:
    raise BackendUnavailable(
        "el backend X11 genérico no está implementado (solo documentado en focus/backends/x11.py);"
        " en GNOME usa backend: gnome, que funciona tanto en Wayland como en X11"
    )
