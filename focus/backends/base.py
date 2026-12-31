"""Interfaces que debe cumplir cada «backend» (la pieza que habla con el escritorio).

Así el demonio no depende de GNOME: con otro escritorio bastaría con escribir
otra clase que cumpla estas mismas funciones.
"""

from __future__ import annotations

from typing import Protocol

from ..models import FocusSnapshot, WindowInfo


class BackendUnavailable(Exception):
    """El backend no puede dar datos ahora (p. ej., la extensión de GNOME no está activa)."""


class WindowBackend(Protocol):
    name: str

    def focused(self) -> FocusSnapshot:
        """Ventana enfocada y estado de la pantalla. Lanza BackendUnavailable si no puede."""
        ...

    def list_windows(self) -> list[WindowInfo]: ...

    def minimize_app(self, app: str) -> int:
        """Minimiza las ventanas de la app. Devuelve cuántas."""
        ...

    def close_app(self, app: str) -> int:
        """Pide cerrar las ventanas de la app (como pulsar la X). Devuelve cuántas."""
        ...


class IdleBackend(Protocol):
    def idle_ms(self) -> int:
        """Milisegundos desde la última pulsación de teclado o movimiento de ratón."""
        ...

    def screen_locked(self) -> bool | None:
        """True si la pantalla está bloqueada; None si no se sabe."""
        ...

    def lock_screen(self) -> bool:
        """Bloquea la pantalla. True si se pudo."""
        ...
