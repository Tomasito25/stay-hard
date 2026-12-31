"""Sesiones de focus: temporizador, cronómetro o pomodoro.

  timer      cuenta atrás de N minutos; acaba sola.
  stopwatch  cuenta hacia arriba; acaba cuando la paras (tras un mínimo).
  pomodoro   bloques de trabajo con descansos entre medias; acaba tras el último.

Mientras dura, se aplica su perfil de bloqueo (como un horario). En los
descansos del pomodoro el bloqueo SIGUE: el descanso es para levantarse.

Terminar lo que te comprometiste a hacer es gratis: el temporizador y el
pomodoro acaban solos, y el cronómetro se termina sin pagar nada en cuanto
pasa su mínimo (antes, no se puede: el mínimo es el compromiso).
Rendirse antes de tiempo en un temporizador o un pomodoro pasa por su rigidez:
  none (gratis), delay (esperar), challenge (desafío), locked (imposible hasta
  el final). En el cronómetro la rigidez solo dice lo estricta que es la sesión
  mientras dura (locked: ni focus quit ni relajar config.yaml).

Pausas (sessions.max_pauses, de hasta sessions.max_pause_minutes): para
imprevistos; durante la pausa se levanta el bloqueo de la sesión y el reloj se
congela (el final se retrasa lo que dure la pausa).

Congelada: si te vas del ordenador (sessions.idle_pause_minutes sin tocar nada,
o con la pantalla bloqueada), el reloj se para solo desde que empezaste a estar
inactivo, hasta que vuelvas. No gasta pausas y el bloqueo sigue. Una sesión «lejos
del ordenador» (away) no se congela: es para estudiar en papel o fuera, y la app
del móvil bloquea mientras tanto.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from typing import Any

from .config import RIGIDITIES, SESSION_MODES, Config, PomodoroConfig
from .models import Category
from .timeutil import format_duration

STOPWATCH_MAX_S = 12 * 3600  # un cronómetro olvidado se para solo a las 12 h


class SessionError(ValueError):
    """Una sesión mal pedida; el mensaje explica qué falla."""


@dataclass(frozen=True)
class Block:
    kind: str  # work | break
    seconds: float
    number: int  # nº de pomodoro (en un descanso, el que acaba de terminar)
    long: bool = False


def pomodoro_blocks(p: PomodoroConfig) -> list[Block]:
    blocks: list[Block] = []
    for i in range(1, p.cycles + 1):
        blocks.append(Block("work", p.work_minutes * 60, i))
        if i < p.cycles:
            long = i % p.long_break_every == 0
            blocks.append(Block("break", (p.long_break_minutes if long else p.short_break_minutes) * 60, i, long))
    return blocks


@dataclass(frozen=True)
class Phase:
    kind: str  # work | break | paused | done
    number: int = 1
    total: int = 1
    left_s: float | None = None  # lo que queda del bloque (None: cronómetro)
    long: bool = False


@dataclass
class FocusSession:
    id: int
    name: str
    mode: str
    profile: str
    rigidity: str
    started_at: float
    planned_s: float | None  # timer y pomodoro; None en cronómetro
    min_s: float = 0.0  # cronómetro: mínimo antes de poder parar
    delay_minutes: float = 5.0
    challenge: str | None = None
    pomodoro: PomodoroConfig | None = None
    paused_s: float = 0.0  # tiempo ya pausado
    pause_started: float | None = None
    pause_until: float | None = None
    pauses_used: int = 0
    ended_at: float | None = None
    end_reason: str | None = None
    pause_auto: bool = False  # la pausa en curso es una congelación por inactividad
    task_id: str | None = None  # la tarea a la que se apunta el tiempo
    away: bool = False  # lejos del ordenador (papel, móvil…): no se congela aunque no lo toques

    # -- tiempo -----------------------------------------------------------------
    def _paused_total(self, now: float) -> float:
        current = (min(now, self.pause_until or now) - self.pause_started) if self.pause_started is not None else 0.0
        return self.paused_s + max(0.0, current)

    def active_seconds(self, now: float) -> float:
        """Tiempo de sesión sin contar las pausas."""
        return max(0.0, now - self.started_at - self._paused_total(now))

    def ends_at(self, now: float) -> float | None:
        """Hora a la que acabará (se retrasa con las pausas). None en cronómetro."""
        if self.planned_s is None:
            return None
        return self.started_at + self.planned_s + self._paused_total(now)

    def phase(self, now: float) -> Phase:
        if self.pause_started is not None and not self.pause_auto:
            left = (self.pause_until or now) - now
            return Phase("paused", left_s=max(0.0, left))
        frozen = self.pause_started is not None  # congelada: la fase de debajo, con el reloj parado
        elapsed = self.active_seconds(now)
        if self.mode == "pomodoro" and self.pomodoro is not None:
            offset = 0.0
            for block in pomodoro_blocks(self.pomodoro):
                if elapsed < offset + block.seconds:
                    kind = "frozen" if frozen else block.kind
                    return Phase(kind, block.number, self.pomodoro.cycles, offset + block.seconds - elapsed, block.long)
                offset += block.seconds
            return Phase("done", self.pomodoro.cycles, self.pomodoro.cycles, 0.0)
        if self.planned_s is not None:
            left = self.planned_s - elapsed
            return Phase("frozen" if frozen else "work" if left > 0 else "done", left_s=max(0.0, left))
        return Phase("frozen" if frozen else "work")

    def work_phase_started(self, now: float) -> float:
        """Desde cuándo (en reloj de pared) dura la fase de trabajo en curso, aproximado."""
        phase = self.phase(now)
        if self.mode == "pomodoro" and self.pomodoro is not None and phase.left_s is not None:
            return now - (self.pomodoro.work_minutes * 60 - phase.left_s)
        return self.started_at

    def limit_s(self) -> float:
        """Duración máxima: la planeada o, en cronómetro, el tope de 12 h."""
        return self.planned_s if self.planned_s is not None else STOPWATCH_MAX_S

    def natural_end(self, now: float) -> float:
        """Cuándo acaba (o acabó) sola, contando las pausas."""
        return self.started_at + self.limit_s() + self._paused_total(now)

    def finished(self, now: float) -> bool:
        return self.pause_started is None and self.active_seconds(now) >= self.limit_s()

    # -- pausas ---------------------------------------------------------------------
    def start_pause(self, now: float, minutes: float) -> None:
        self.pause_started = now
        self.pause_until = now + minutes * 60
        self.pauses_used += 1

    def start_freeze(self, since: float) -> None:
        """Congela el reloj desde `since` (cuando empezaste a estar inactivo). No gasta pausas."""
        self.pause_started = since
        self.pause_until = None
        self.pause_auto = True

    def end_pause(self, at: float) -> float:
        """Cierra la pausa (o la congelación) en curso en `at`. Devuelve los segundos que duró."""
        assert self.pause_started is not None
        lasted = max(0.0, at - self.pause_started)
        self.paused_s += lasted
        self.pause_started = None
        self.pause_until = None
        self.pause_auto = False
        return lasted

    # -- para guardar y enseñar ------------------------------------------------------
    def pomodoro_json(self) -> str | None:
        return json.dumps(asdict(self.pomodoro)) if self.pomodoro is not None else None

    def describe(self) -> str:
        if self.mode == "timer":
            what = f"temporizador de {(self.planned_s or 0) / 60:g} min"
        elif self.mode == "pomodoro" and self.pomodoro is not None:
            p = self.pomodoro
            what = f"pomodoro {p.cycles}×{p.work_minutes:g} min"
        else:
            what = "cronómetro" + (f" (mínimo {self.min_s / 60:g} min)" if self.min_s else "")
        return f"«{self.name}»: {what}, perfil {self.profile}, {self.rigidity}" + (", lejos del ordenador" if self.away else "")

    def public(self, now: float) -> dict[str, Any]:
        phase = self.phase(now)
        return {
            "id": self.id,
            "task_id": self.task_id,
            "away": self.away,
            "name": self.name,
            "mode": self.mode,
            "profile": self.profile,
            "rigidity": self.rigidity,
            "started_at": self.started_at,
            "elapsed_s": round(self.active_seconds(now)),
            "planned_s": self.planned_s,
            "ends_at": self.ends_at(now),
            "min_s": self.min_s,
            "phase": {"kind": phase.kind, "number": phase.number, "total": phase.total, "left_s": phase.left_s, "long": phase.long},
            "pauses_used": self.pauses_used,
            "pause_until": self.pause_until,
            "frozen_since": self.pause_started if self.pause_auto else None,
            "description": self.describe(),
            "pomodoro": asdict(self.pomodoro) if self.pomodoro is not None else None,
            # Con esto el móvil puede seguir llevándola si se queda sin conexión.
            "paused_s": self.paused_s,
            "pause_started": self.pause_started,
            "delay_minutes": self.delay_minutes,
            "challenge": self.challenge,
        }


def _given(params: dict[str, Any], key: str, default: Any) -> Any:
    """Lo pedido o, si no se pidió nada, el valor por defecto (un 0 pedido sigue siendo 0)."""
    value = params.get(key)
    return default if value is None or value == "" else value


def _number(params: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(_given(params, key, default))
    except (TypeError, ValueError) as exc:
        raise SessionError(f"«{params.get(key)}» no es un número") from exc


def build_session(params: dict[str, Any], config: Config, now: float) -> FocusSession:
    """Una sesión nueva a partir de lo pedido y los valores por defecto de config.yaml."""
    defaults = config.sessions
    mode = str(params.get("mode") or defaults.default_mode)
    if mode not in SESSION_MODES:
        raise SessionError(f"el modo debe ser timer, stopwatch o pomodoro (pone «{mode}»)")
    profile = str(params.get("profile") or defaults.default_profile)
    if config.profile(profile) is None:
        raise SessionError(f"no existe el perfil «{profile}» (hay: {', '.join(p.name for p in config.profiles)})")
    rigidity = str(params.get("rigidity") or defaults.default_rigidity)
    if rigidity not in RIGIDITIES:
        raise SessionError(f"la rigidez debe ser {', '.join(RIGIDITIES)} (pone «{rigidity}»)")
    challenge = params.get("challenge") or defaults.challenge
    if challenge is not None and config.challenge(str(challenge)) is None:
        raise SessionError(f"no existe el desafío «{challenge}»")
    delay = _number(params, "delay_minutes", defaults.delay_minutes)
    if not 0 < delay <= 240:
        raise SessionError("la espera para parar debe estar entre 0 y 240 minutos")
    planned: float | None = None
    minimum = 0.0
    pomodoro: PomodoroConfig | None = None
    if mode == "timer":
        minutes = _number(params, "minutes", defaults.default_minutes)
        if not 1 <= minutes <= 720:
            raise SessionError("el temporizador debe durar entre 1 y 720 minutos")
        planned = minutes * 60
    elif mode == "pomodoro":
        base = defaults.pomodoro
        cycles_value = _number(params, "cycles", base.cycles)
        cycles = int(cycles_value)
        work = _number(params, "minutes", base.work_minutes)
        if cycles != cycles_value:
            raise SessionError("el número de pomodoros tiene que ser entero")
        if not 1 <= cycles <= 20 or not 1 <= work <= 240:
            raise SessionError("un pomodoro tiene de 1 a 20 ciclos de 1 a 240 minutos")
        pomodoro = PomodoroConfig(work, base.short_break_minutes, base.long_break_minutes, base.long_break_every, cycles)
        planned = sum(block.seconds for block in pomodoro_blocks(pomodoro))
    else:
        minimum = _number(params, "min_minutes", defaults.stopwatch_min_minutes) * 60
        if not 0 <= minimum <= 720 * 60:
            raise SessionError("el mínimo del cronómetro debe estar entre 0 y 720 minutos")
    default_names = {"timer": "Focus", "stopwatch": "Cronómetro", "pomodoro": "Pomodoro"}
    name = str(params.get("name") or default_names[mode]).strip()[:60]
    return FocusSession(
        id=0,
        name=name,
        mode=mode,
        profile=profile,
        rigidity=rigidity,
        started_at=now,
        planned_s=planned,
        min_s=minimum,
        delay_minutes=delay,
        challenge=str(challenge) if challenge else None,
        pomodoro=pomodoro,
        task_id=str(params["task_id"])[:200] if params.get("task_id") else None,
        away=params.get("away") is True,
    )


def pomodoro_from_json(text: str | None) -> PomodoroConfig | None:
    if not text:
        return None
    return pomodoro_from_dict(json.loads(text))


def pomodoro_from_dict(data: dict[str, Any]) -> PomodoroConfig:
    return PomodoroConfig(
        float(data["work_minutes"]),
        float(data["short_break_minutes"]),
        float(data["long_break_minutes"]),
        int(data["long_break_every"]),
        int(data["cycles"]),
    )


def session_summary_text(totals: dict[str, float]) -> str:
    """«47 min de uso · productivo 85 % (40 min) · distracción 2 min»."""
    known = {c.value for c in Category}
    counted = sum(sec for cat, sec in totals.items() if cat in known and Category(cat).counts)
    productive = totals.get("productive", 0.0)
    percent = round(100 * productive / counted) if counted else 0
    away = totals.get("idle", 0.0) + totals.get("locked", 0.0)
    return (
        f"{format_duration(counted)} de uso · productivo {percent} % ({format_duration(productive)})"
        f" · distracción {format_duration(totals.get('distracting', 0.0) + totals.get('blocked', 0.0))}"
        + (f" · fuera del ordenador {format_duration(away)}" if away >= 60 else "")
    )


def session_row_json(row: sqlite3.Row, now: float) -> dict[str, Any]:
    """Una sesión guardada (fila de SQLite), para enseñarla."""
    end = row["ended_at"] if row["ended_at"] is not None else now
    summary = json.loads(row["summary"]) if row["summary"] else None
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "name": row["name"],
        "mode": row["mode"],
        "profile": row["profile"],
        "rigidity": row["rigidity"],
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
        "end_reason": row["end_reason"],
        "active_s": max(0.0, end - row["started_at"] - (row["paused_s"] or 0.0)),
        "pauses": row["pauses_used"],
        "summary": summary,
        "summary_text": session_summary_text(summary) if summary is not None else None,
    }
