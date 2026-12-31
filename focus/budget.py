"""El presupuesto diario de distracción.

    total   = minutos diarios + minutos ganados
    ganados = 1 minuto por cada N minutos productivos (con tope)
    usado   = tiempo de hoy en la categoría «distracting»

Cuando usado ≥ total, el presupuesto está agotado. Si después trabajas y ganas
minutos, vuelve a quedar margen.

Con «minutos diarios» a 0 (lo que viene de serie), el día empieza sin ocio: la
distracción está bloqueada hasta que te la ganes trabajando. Mientras no hayas
gastado nada no hay avisos: no se avisa de lo que aún no has tenido.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from .config import BudgetConfig


@dataclass(frozen=True)
class BudgetState:
    day: str
    used_s: float  # distracción de hoy
    productive_s: float
    earned_s: float
    total_s: float  # diario + ganado
    remaining_s: float
    percent: float  # gastado, en %; puede pasar de 100 (0 si no has gastado nada)
    exhausted: bool  # sin margen: la distracción se bloquea (también con 0 de 0)

    @property
    def nothing_yet(self) -> bool:
        """¿Empieza el día sin minutos y aún no has ganado ninguno ni gastado nada?"""
        return self.total_s <= 0 and self.used_s <= 0

    def as_json(self) -> dict[str, float | bool | str]:
        return {
            "day": self.day,
            "used_s": round(self.used_s),
            "productive_s": round(self.productive_s),
            "earned_s": round(self.earned_s),
            "total_s": round(self.total_s),
            "remaining_s": round(self.remaining_s),
            "percent": round(self.percent, 1),
            "exhausted": self.exhausted,
            "nothing_yet": self.nothing_yet,
        }


def compute(config: BudgetConfig, day: str, totals: Mapping[str, float]) -> BudgetState:
    used = float(totals.get("distracting", 0.0))
    productive = float(totals.get("productive", 0.0))
    earned = 0.0
    if config.earn_every_productive_minutes > 0:
        earned_minutes = math.floor(productive / 60 / config.earn_every_productive_minutes)
        earned = min(config.max_earned_minutes, earned_minutes) * 60
    total = config.daily_minutes * 60 + earned
    if used <= 0:
        percent = 0.0
    else:
        percent = 100.0 if total <= 0 else used / total * 100
    return BudgetState(
        day=day,
        used_s=used,
        productive_s=productive,
        earned_s=earned,
        total_s=total,
        remaining_s=max(0.0, total - used),
        percent=percent,
        exhausted=used >= total,
    )


def crossed_thresholds(config: BudgetConfig, state: BudgetState, already: Collection[int]) -> list[int]:
    """Umbrales de aviso (50, 80, 100…) alcanzados que aún no se han avisado hoy."""
    return [t for t in config.warn_at if state.percent >= t and t not in already]
