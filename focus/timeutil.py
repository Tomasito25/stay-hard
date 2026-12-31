"""Días y horas locales, con cambios de hora (horario de verano) incluidos.

Todo se guarda en segundos desde 1970 (UTC), que no tienen cambios de hora.
Para decidir a qué «día» pertenece un instante se pasa a la hora local y se
resta la hora de inicio del día (config: general.day_starts_at).
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def system_timezone_name() -> str | None:
    """Nombre de la zona horaria del sistema, p. ej. "Europe/Madrid"."""
    try:
        name = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        if name:
            return name
    except OSError:
        pass
    try:
        target = Path("/etc/localtime").resolve()
        parts = target.parts
        if "zoneinfo" in parts:
            return "/".join(parts[parts.index("zoneinfo") + 1 :])
    except OSError:
        pass
    return None


def resolve_tz(name: str = "auto") -> tzinfo:
    """Zona horaria a usar. "auto" = la del sistema."""
    if name == "auto":
        detected = system_timezone_name()
        if detected:
            try:
                return ZoneInfo(detected)
            except (ZoneInfoNotFoundError, ValueError):
                pass
        local = datetime.now().astimezone().tzinfo
        assert local is not None
        return local
    return ZoneInfo(name)


def _wall(ts: float, tz: tzinfo) -> datetime:
    """Hora local «de reloj de pared», sin zona."""
    return datetime.fromtimestamp(ts, tz).replace(tzinfo=None)


def day_start_ts(day: date, tz: tzinfo, day_start: time) -> float:
    """Primer instante en que el reloj local marca `day` a la hora `day_start`.

    Con los cambios de hora hay dos casos raros:
      - la hora se repite (octubre): cuenta la primera vez;
      - la hora no existe (marzo): el día empieza en el instante del salto.
    """
    naive = datetime.combine(day, day_start)
    first = naive.replace(tzinfo=tz, fold=0).timestamp()
    second = naive.replace(tzinfo=tz, fold=1).timestamp()
    if first <= second:  # hora normal o repetida
        return first
    # Hora inexistente: el salto está entre `second` y `first`. Búsqueda binaria
    # del primer segundo cuya hora local ya es igual o posterior a la pedida.
    low, high = math.floor(second), math.ceil(first)
    while high - low > 1:
        middle = (low + high) // 2
        if _wall(middle, tz) >= naive:
            high = middle
        else:
            low = middle
    return float(high)


def day_key(ts: float, tz: tzinfo, day_start: time) -> str:
    """Día (AAAA-MM-DD) al que pertenece el instante `ts`.

    Un día D va de day_start_ts(D) (incluido) a day_start_ts(D + 1) (excluido),
    así que los días nunca se solapan ni dejan huecos, haya o no cambio de hora.
    """
    shifted = _wall(ts, tz) - timedelta(hours=day_start.hour, minutes=day_start.minute)
    guess = shifted.date()
    if ts < day_start_ts(guess, tz, day_start):
        guess -= timedelta(days=1)
    elif ts >= day_start_ts(guess + timedelta(days=1), tz, day_start):
        guess += timedelta(days=1)
    return guess.isoformat()


def next_day_boundary(ts: float, tz: tzinfo, day_start: time) -> float:
    """Primer instante posterior a `ts` en que cambia el día."""
    current = date.fromisoformat(day_key(ts, tz, day_start))
    return day_start_ts(current + timedelta(days=1), tz, day_start)


def day_bounds(day: date, tz: tzinfo, day_start: time) -> tuple[float, float]:
    """Principio y fin (instantes) del día `day` de STAY HARD."""
    return day_start_ts(day, tz, day_start), day_start_ts(day + timedelta(days=1), tz, day_start)


def format_duration(seconds: float) -> str:
    """1 h 05 min, 12 min, 40 s…"""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min"
