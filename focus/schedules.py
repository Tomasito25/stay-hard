"""Horarios: bloqueos que se activan solos a ciertas horas.

Un horario tiene días, hora de inicio y de fin, un perfil de bloqueo (qué se
bloquea) y un nivel de rigidez (qué cuesta quitarlo):

    none       se puede quitar cuando quieras
    delay      hay que esperar N minutos con la ventana abierta
    challenge  hay que superar un desafío
    locked     mientras está activo, no se puede quitar de ninguna forma

Si el fin es antes que el inicio (22:00–06:00), cruza la medianoche y cuenta
como del día en que empieza. Las horas son de reloj local: con el cambio de
hora, un horario de 01:00 a 04:00 dura una hora más o menos esa noche. Si la
hora de inicio no existe (el salto de marzo), empieza en el instante del salto.
"""

from __future__ import annotations

import fnmatch
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from .config import RIGIDITIES, Config, Profile
from .models import Activity, Category
from .timeutil import day_start_ts

DAY_NAMES = ("lun", "mar", "mie", "jue", "vie", "sab", "dom")
_ALIASES = {
    "lunes": 0, "lun": 0, "l": 0, "mon": 0,
    "martes": 1, "mar": 1, "m": 1, "tue": 1,
    "miercoles": 2, "mie": 2, "x": 2, "wed": 2,
    "jueves": 3, "jue": 3, "j": 3, "thu": 3,
    "viernes": 4, "vie": 4, "v": 4, "fri": 4,
    "sabado": 5, "sab": 5, "s": 5, "sat": 5,
    "domingo": 6, "dom": 6, "d": 6, "sun": 6,
}  # fmt: skip
_GROUPS = {
    "todos": range(7), "diario": range(7), "cada-dia": range(7),
    "laborables": range(5), "entre-semana": range(5),
    "finde": (5, 6), "fin-de-semana": (5, 6),
}  # fmt: skip


class ScheduleError(ValueError):
    """Un horario mal escrito; el mensaje explica qué falla."""


def _plain(text: str) -> str:
    """Minúsculas y sin tildes («Miércoles» → «miercoles»)."""
    decomposed = unicodedata.normalize("NFD", text.strip().lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def parse_days(text: str) -> tuple[int, ...]:
    """«lun-vie», «lun,mie,vie», «todos», «finde», «sab, dom»… → (0, 1, 2, 3, 4) (0 = lunes)."""
    days: set[int] = set()
    plain = _plain(text)
    for phrase, group in (("fin de semana", "finde"), ("entre semana", "laborables"), ("cada dia", "todos")):
        plain = plain.replace(phrase, group)
    for chunk in plain.replace(" ", ",").split(","):
        if not chunk:
            continue
        if chunk in _GROUPS:
            days.update(_GROUPS[chunk])
            continue
        if "-" in chunk:
            first, _, last = chunk.partition("-")
            if first not in _ALIASES or last not in _ALIASES:
                raise ScheduleError(f"no entiendo los días «{chunk}» (usa lun, mar, mie, jue, vie, sab, dom)")
            a, b = _ALIASES[first], _ALIASES[last]
            days.update(range(a, b + 1) if a <= b else [*range(a, 7), *range(0, b + 1)])
            continue
        if chunk not in _ALIASES:
            raise ScheduleError(f"no entiendo el día «{chunk}» (usa lun, mar, mie, jue, vie, sab, dom)")
        days.add(_ALIASES[chunk])
    if not days:
        raise ScheduleError("hace falta al menos un día")
    return tuple(sorted(days))


def format_days(days: Iterable[int]) -> str:
    """(0, 1, 2, 3, 4) → «lun-vie»; (5, 6) → «sab-dom»; todos → «todos»."""
    ordered = sorted(set(days))
    if ordered == list(range(7)):
        return "todos"
    parts: list[str] = []
    run: list[int] = []
    for day in ordered + [99]:
        if run and day == run[-1] + 1:
            run.append(day)
            continue
        if run:
            parts.append(DAY_NAMES[run[0]] if len(run) == 1 else f"{DAY_NAMES[run[0]]}-{DAY_NAMES[run[-1]]}")
        run = [day]
    return ",".join(parts)


def parse_clock(text: str) -> time:
    try:
        hours, minutes = text.strip().split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as exc:
        raise ScheduleError(f"la hora «{text}» no es válida (usa HH:MM, p. ej. 16:30)") from exc


@dataclass(frozen=True)
class Schedule:
    id: int
    name: str
    days: tuple[int, ...]
    start: time
    end: time
    profile: str
    rigidity: str = "none"
    delay_minutes: float = 10.0  # para «delay»
    challenge: str | None = None  # para «challenge» (si no, el de friction.config_challenge)
    skipped_until: float | None = None  # saltado hasta el final de la vez actual

    def validate(self, config: Config) -> None:
        if not self.name.strip():
            raise ScheduleError("el horario necesita un nombre")
        if not self.days:
            raise ScheduleError("hace falta al menos un día")
        if self.start == self.end:
            raise ScheduleError("el inicio y el fin no pueden ser la misma hora")
        if self.rigidity not in RIGIDITIES:
            raise ScheduleError(f"la rigidez debe ser {', '.join(RIGIDITIES)} (pone «{self.rigidity}»)")
        if config.profile(self.profile) is None:
            names = ", ".join(p.name for p in config.profiles)
            raise ScheduleError(f"no existe el perfil «{self.profile}» (hay: {names})")
        if self.challenge is not None and config.challenge(self.challenge) is None:
            raise ScheduleError(f"no existe el desafío «{self.challenge}»")
        if not 0.5 <= self.delay_minutes <= 240:
            raise ScheduleError("la espera debe estar entre 0,5 y 240 minutos")

    @property
    def overnight(self) -> bool:
        return self.end <= self.start

    def window(self, day: date, tz: tzinfo) -> tuple[float, float]:
        """Inicio y fin (segundos UTC) de la vez que empieza el día `day`."""
        start = day_start_ts(day, tz, self.start)
        end = day_start_ts(day + timedelta(days=1) if self.overnight else day, tz, self.end)
        return start, end

    def current(self, now: float, tz: tzinfo) -> tuple[float, float] | None:
        """La vez que está en curso ahora (sin contar si se saltó), o None."""
        today = datetime.fromtimestamp(now, tz).date()
        for day in (today - timedelta(days=1), today):
            if day.weekday() in self.days:
                start, end = self.window(day, tz)
                if start <= now < end:
                    return start, end
        return None

    def active(self, now: float, tz: tzinfo) -> tuple[float, float] | None:
        """Como current(), pero None si esta vez se ha saltado."""
        window = self.current(now, tz)
        if window is None or (self.skipped_until is not None and now < self.skipped_until):
            return None
        return window

    def coming(self, now: float, tz: tzinfo, days: int = 7) -> list[tuple[float, float]]:
        """La vez en curso y las de los próximos días, sin la que se saltó."""
        today = datetime.fromtimestamp(now, tz).date()
        out = []
        for offset in range(-1, days):
            day = today + timedelta(days=offset)
            if day.weekday() in self.days:
                start, end = self.window(day, tz)
                start = max(start, self.skipped_until or 0.0)
                if end > max(now, start):
                    out.append((start, end))
        return out

    def next_start(self, now: float, tz: tzinfo) -> float | None:
        today = datetime.fromtimestamp(now, tz).date()
        for offset in range(0, 8):
            day = today + timedelta(days=offset)
            if day.weekday() in self.days:
                start, _ = self.window(day, tz)
                if start > now:
                    return start
        return None

    def minutes_of_week(self) -> set[int]:
        """Minutos de la semana que cubre (0 = lunes 00:00); sirve para saber si un cambio lo acorta."""
        start = self.start.hour * 60 + self.start.minute
        end = self.end.hour * 60 + self.end.minute
        length = (end - start) % (24 * 60)
        covered: set[int] = set()
        for day in self.days:
            base = day * 24 * 60 + start
            covered.update((base + m) % (7 * 24 * 60) for m in range(length))
        return covered

    def summary(self) -> str:
        return (
            f"«{self.name}» {format_days(self.days)} {self.start:%H:%M}–{self.end:%H:%M}, "
            f"perfil {self.profile}, {self.rigidity}"
        )


def blocks_app(rules: Any, activity: Activity) -> bool:
    """¿Lo bloquea por ser esta app o de esta categoría? `rules`: un perfil o varios juntos (Policy)."""
    return (
        any(fnmatch.fnmatchcase(activity.app.lower(), p) for p in rules.block_apps)
        or activity.category in rules.block_categories
        or (rules.only_productive and activity.category is not Category.PRODUCTIVE)
    )


def profile_reductions(old: Profile, new: Profile) -> list[str]:
    """Qué deja de bloquear `new` respecto a `old` (vacío = igual o más duro)."""
    out: list[str] = []
    lost = [c.value for c in old.block_categories if c not in new.block_categories]
    if lost:
        out.append(f"deja de bloquear {', '.join(lost)}")
    gone_domains = [d for d in old.block_domains if d not in new.block_domains]
    if gone_domains:
        out.append(f"deja de bloquear {', '.join(gone_domains)}")
    gone_apps = [a for a in old.block_apps if a not in new.block_apps]
    if gone_apps:
        out.append(f"deja de bloquear {', '.join(gone_apps)}")
    if old.budget_zero and not new.budget_zero:
        out.append("ya no deja el presupuesto en 0")
    if old.only_productive and not new.only_productive:
        out.append("ya no exige que todo sea productivo")
    return out


def schedule_reductions(old: Schedule, new: Schedule, config: Config) -> list[str]:
    """Qué relaja la edición `old` → `new` (vacío = no relaja nada: no hay fricción)."""
    out: list[str] = []
    if old.minutes_of_week() - new.minutes_of_week():
        out.append("acorta el horario o le quita días")
    old_profile, new_profile = config.profile(old.profile), config.profile(new.profile)
    if old_profile is not None and new_profile is not None:
        out += [f"el perfil {r}" for r in profile_reductions(old_profile, new_profile)]
    elif new_profile is None:
        out.append(f"el perfil «{new.profile}» no existe")
    if RIGIDITIES.index(new.rigidity) < RIGIDITIES.index(old.rigidity):
        out.append(f"baja la rigidez de {old.rigidity} a {new.rigidity}")
    elif new.rigidity == old.rigidity == "delay" and new.delay_minutes < old.delay_minutes:
        out.append(f"baja la espera de {old.delay_minutes:g} a {new.delay_minutes:g} min")
    elif new.rigidity == old.rigidity == "challenge" and new.challenge != old.challenge:
        out.append("cambia el desafío")
    return out


def with_changes(schedule: Schedule, changes: dict[str, object]) -> Schedule:
    """Copia del horario con los cambios pedidos (texto → tipos de verdad)."""
    values: dict[str, object] = {}
    for key, value in changes.items():
        if value is None:
            continue
        if key == "days":
            values["days"] = parse_days(str(value))
        elif key in ("start", "end"):
            values[key] = parse_clock(str(value))
        elif key == "delay_minutes":
            values[key] = float(value)  # type: ignore[arg-type]
        elif key in ("name", "profile", "rigidity", "challenge"):
            values[key] = str(value)
        else:
            raise ScheduleError(f"no se puede cambiar «{key}»")
    return replace(schedule, **values)  # type: ignore[arg-type]

