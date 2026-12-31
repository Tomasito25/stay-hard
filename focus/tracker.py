"""Convierte las muestras de cada segundo en tramos de tiempo («intervalos»).

Cada segundo llega una actividad. Si es igual que la anterior, el tramo abierto
se alarga; si cambia, el tramo se cierra y empieza otro. El tiempo entre dos
muestras se apunta a la actividad que se vio al principio de ese tiempo.

También corta los tramos:
  - en el cambio de día (para que las estadísticas diarias cuadren);
  - cuando el reloj da un salto: suspensión, cambio manual de hora o el
    programa estuvo parado. Ese hueco no se cuenta como uso.

Se usan dos relojes: el de pared (time.time, la hora real) y el monotónico
(time.monotonic, que solo avanza mientras el equipo está encendido y nunca va
hacia atrás). Si avanzan distinto, ha habido un salto.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .models import Activity


@dataclass
class Segment:
    start: float
    end: float
    day: str
    activity: Activity
    boundary: float = field(default=float("inf"), repr=False)  # cuándo cambia el día
    db_id: int | None = None  # fila en SQLite cuando ya se ha guardado

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class Discontinuity:
    kind: str  # "salto" (suspensión o cambio de hora) | "parada" (el programa no corrió)
    wall_before: float
    wall_after: float
    wall_delta: float
    mono_delta: float


@dataclass
class TrackResult:
    closed: list[Segment]
    current: Segment | None
    discontinuity: Discontinuity | None = None


class Tracker:
    def __init__(
        self,
        day_of: Callable[[float], str],
        next_boundary: Callable[[float], float],
        *,
        jump_tolerance: float = 5.0,
        max_stall: float = 15.0,
    ) -> None:
        self._day_of = day_of
        self._next_boundary = next_boundary
        self.jump_tolerance = jump_tolerance
        self.max_stall = max_stall
        self._current: Segment | None = None
        self._last_wall: float | None = None
        self._last_mono: float | None = None

    @property
    def current(self) -> Segment | None:
        return self._current

    def _open(self, start: float, activity: Activity) -> Segment:
        return Segment(start, start, self._day_of(start), activity, self._next_boundary(start))

    def _check_jump(self, wall: float, mono: float) -> Discontinuity | None:
        assert self._last_wall is not None and self._last_mono is not None
        dw, dm = wall - self._last_wall, mono - self._last_mono
        if abs(dw - dm) > self.jump_tolerance or dw < 0:
            return Discontinuity("salto", self._last_wall, wall, dw, dm)
        if dm > self.max_stall:
            return Discontinuity("parada", self._last_wall, wall, dw, dm)
        return None

    def _extend_to(self, wall: float) -> list[Segment]:
        """Alarga el tramo abierto hasta `wall`, partiéndolo en los cambios de día."""
        assert self._current is not None
        closed: list[Segment] = []
        current = self._current
        while wall >= current.boundary:
            current.end = current.boundary
            closed.append(current)
            current = self._open(current.boundary, current.activity)
        current.end = wall
        self._current = current
        return closed

    def update(self, wall: float, mono: float, activity: Activity) -> TrackResult:
        closed: list[Segment] = []
        jump: Discontinuity | None = None
        if self._current is None:
            self._current = self._open(wall, activity)
        else:
            jump = self._check_jump(wall, mono)
            if jump is not None:
                # El tramo se queda donde estaba (última muestra buena): el hueco no cuenta.
                closed.append(self._current)
                self._current = self._open(wall, activity)
            else:
                closed.extend(self._extend_to(wall))
                if activity != self._current.activity:
                    closed.append(self._current)
                    self._current = self._open(wall, activity)
        self._last_wall, self._last_mono = wall, mono
        return TrackResult(closed, self._current, jump)

    def finish(self, wall: float, mono: float) -> TrackResult:
        """Cierra todo (al apagar el demonio)."""
        if self._current is None:
            return TrackResult([], None)
        closed: list[Segment] = []
        jump = self._check_jump(wall, mono)
        if jump is None:
            closed.extend(self._extend_to(wall))
        closed.append(self._current)
        self._current = None
        self._last_wall = self._last_mono = None
        return TrackResult(closed, None, jump)
