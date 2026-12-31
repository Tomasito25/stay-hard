"""Tipos de datos que comparten todas las piezas del programa."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Category(StrEnum):
    """Qué clase de tiempo es lo que tienes delante."""

    PRODUCTIVE = "productive"
    NEUTRAL = "neutral"
    DISTRACTING = "distracting"
    BLOCKED = "blocked"
    # Estados que NO cuentan como tiempo de pantalla:
    IDLE = "idle"  # más de N minutos sin teclado ni ratón
    LOCKED = "locked"  # pantalla bloqueada
    UNKNOWN = "unknown"  # no se sabe qué hay delante (p. ej., la extensión de GNOME no responde)

    @property
    def counts(self) -> bool:
        """True si este tiempo cuenta como uso del ordenador."""
        return self in RULE_CATEGORIES


# Las únicas categorías que puede asignar una regla del config.yaml.
RULE_CATEGORIES: frozenset[Category] = frozenset(
    {Category.PRODUCTIVE, Category.NEUTRAL, Category.DISTRACTING, Category.BLOCKED}
)

LABELS: dict[Category, str] = {
    Category.PRODUCTIVE: "PRODUCTIVO",
    Category.NEUTRAL: "NEUTRAL",
    Category.DISTRACTING: "DISTRACCIÓN",
    Category.BLOCKED: "PROHIBIDO",
    Category.IDLE: "INACTIVO",
    Category.LOCKED: "BLOQUEADA",
    Category.UNKNOWN: "SIN DATOS",
}


def _strip_desktop(value: str) -> str:
    return value[: -len(".desktop")] if value.endswith(".desktop") else value


@dataclass(frozen=True)
class WindowInfo:
    """La ventana que tienes delante, tal como la describe GNOME."""

    app_id: str | None = None  # nombre del .desktop sin la extensión, p. ej. "org.gnome.Ptyxis"
    app_name: str | None = None  # nombre visible, p. ej. "Terminal" (solo informativo)
    wm_class: str | None = None
    wm_class_instance: str | None = None
    sandboxed_app_id: str | None = None  # apps Flatpak/Snap
    gtk_app_id: str | None = None
    process: str | None = None  # nombre del proceso (/proc/<pid>/comm)
    title: str | None = None
    pid: int | None = None

    def identifiers(self) -> tuple[str, ...]:
        """Todos los nombres con los que una regla `app:` puede reconocer esta ventana.

        Van en minúsculas y sin «.desktop», para que las reglas no dependan de eso.
        """
        out: list[str] = []
        for value in (
            self.app_id,
            self.sandboxed_app_id,
            self.gtk_app_id,
            self.wm_class,
            self.wm_class_instance,
            self.process,
        ):
            if value:
                norm = _strip_desktop(value.strip().lower())
                if norm and norm not in out:
                    out.append(norm)
        return tuple(out)

    @property
    def key(self) -> str:
        """Nombre estable de la app para las estadísticas."""
        for value in (self.app_id, self.sandboxed_app_id, self.gtk_app_id, self.wm_class, self.process):
            if value:
                return _strip_desktop(value.strip())
        return "desconocida"


@dataclass(frozen=True)
class TabInfo:
    """La pestaña activa del navegador (la enviará la extensión de Zen en la fase 2)."""

    url: str
    domain: str
    title: str = ""
    audible: bool = False


@dataclass(frozen=True)
class FocusSnapshot:
    """Lo que dice GNOME en un instante: ventana enfocada y estado de la pantalla."""

    window: WindowInfo | None
    locked: bool = False
    overview: bool = False


@dataclass(frozen=True)
class Activity:
    """Resultado de clasificar lo que tienes delante en un instante."""

    category: Category
    app: str
    domain: str | None = None
    title: str | None = None
    rule: str | None = None  # nombre de la regla que decidió (o el motivo)
    source: str = "window"  # window | browser | system
