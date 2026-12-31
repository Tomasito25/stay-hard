"""Juntar lo que el móvil ha hecho sin conexión con lo que ha pasado mientras en el ordenador.

El móvil manda, de cada cosa que cambió, cómo estaba cuando se separaron (`base`) y cómo la ha
dejado. Con eso y lo que hay aquí se sabe quién tocó qué: quedan los cambios de los dos. Si los dos
cambiaron justo lo mismo, manda lo de aquí y se dice qué ponía en el móvil.
"""

from __future__ import annotations

import math
from typing import Any

from .config import RIGIDITIES, SESSION_MODES, Config
from .sessions import FocusSession, SessionError, pomodoro_from_dict

Json = dict[str, Any]
_NOTHING: Any = object()  # ese campo no está
# Se ponen solos: que difieran no es que hayas querido dos cosas distintas.
_AUTOMATIC = ("completedAt", "updatedAt", "createdAt", "status", "order")


def _blank(value: Any) -> bool:
    """El panel rellena con «» o [] lo que faltaba: eso no es haberlo cambiado."""
    return value is _NOTHING or value in (None, "", [], False)


def _by_id(rows: Any) -> dict[Any, Any] | None:
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("id"), str) for r in rows):
        return None
    return {r["id"]: r for r in rows}


def join(base: Any, mine: Any, theirs: Any, lost: list[tuple[str, Any]], key: str = "") -> Any:
    """`theirs` con los cambios de `mine` encima. En `lost`, lo de `mine` que no ha podido quedar."""
    if mine == theirs or mine == base:
        return theirs
    if theirs == base or (_blank(theirs) and _blank(base)):
        return mine
    if _blank(mine) and _blank(base):
        return theirs
    if isinstance(mine, dict) and isinstance(theirs, dict):
        was = base if isinstance(base, dict) else {}
        both = {k: join(was.get(k, _NOTHING), mine.get(k, _NOTHING), theirs.get(k, _NOTHING), lost, str(k)) for k in {**theirs, **mine}}
        return {k: v for k, v in both.items() if v is not _NOTHING}
    if isinstance(mine, list) and isinstance(theirs, list):
        was = base if isinstance(base, list) else []
        rows = [_by_id(r) for r in (was, mine, theirs)]
        if all(r is not None for r in rows):  # hábitos, subtareas…: cada uno por su lado
            return list(join(*rows, lost, key).values())
        return [x for x in theirs if x in mine or x not in was] + [x for x in mine if x not in was and x not in theirs]
    if key == "notes" and isinstance(mine, str) and isinstance(theirs, str) and mine and theirs:
        return f"{theirs}\n\n{mine}"
    if key not in _AUTOMATIC:
        lost.append((key, mine))
    return theirs


def document(base: Json | None, mine: Json | None, theirs: Json | None) -> tuple[Json | None, str | None]:
    """Un documento entero (None: borrado) y, si algo del móvil se queda fuera, cómo contarlo."""
    name = str((theirs or mine or base or {}).get("title") or (theirs or mine or base or {}).get("name") or "algo")[:60]
    if theirs is None and base is not None:
        touched = {k for k in {**base, **(mine or {})} if mine and mine.get(k) != base.get(k)} - set(_AUTOMATIC)
        return None, f"«{name}» estaba borrada en el ordenador: sigue borrada, aunque la cambiaste en el móvil." if touched else None
    if mine is None:
        if theirs == base:
            return None, None
        return theirs, f"«{name}» no se ha borrado: la habías cambiado en el ordenador." if theirs is not None else None
    lost: list[tuple[str, Any]] = []
    doc = join(base, mine, theirs, lost) if theirs is not None else mine
    if mine.get("completed") and not (base or {}).get("completed"):  # hecha es hecha: su estado va con ella
        doc = {**doc, **{k: mine[k] for k in ("completed", "status", "completedAt") if k in mine}}
    said = ", ".join(f"«{str(value)[:80]}»" for _, value in lost if value not in (_NOTHING, None, ""))
    return doc, f"«{name}» cambió en los dos sitios a la vez y queda lo del ordenador" + (f". En el móvil ponía {said}." if said else ".") if lost else None


def session(raw: Any, config: Config, shift: float) -> tuple[FocusSession, list[tuple[float, float | None, float]]]:
    """Una sesión llevada por el móvil y sus pausas. `shift`: cuánto va atrasado su reloj."""
    if not isinstance(raw, dict) or raw.get("mode") not in SESSION_MODES or raw.get("rigidity") not in RIGIDITIES:
        raise SessionError("no entiendo una sesión del móvil")

    def number(value: Any, default: Any = None) -> Any:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise SessionError("una sesión del móvil tiene algo que no es un número")
        return float(value)

    def moment(value: Any) -> Any:
        return None if value is None else number(value) + shift

    if raw.get("started_at") is None or (raw["mode"] != "stopwatch" and raw.get("planned_s") is None):
        raise SessionError("una sesión del móvil no dice cuándo empezó o cuánto dura")
    profile = str(raw.get("profile"))
    known = raw.get("pc")
    made = FocusSession(
        id=known if isinstance(known, int) and not isinstance(known, bool) else 0,
        name=str(raw.get("name") or "Focus")[:60],
        mode=raw["mode"],
        profile=profile if config.profile(profile) is not None else config.sessions.default_profile,
        rigidity=raw["rigidity"],
        started_at=moment(raw["started_at"]),
        planned_s=number(raw.get("planned_s")) if raw["mode"] != "stopwatch" else None,
        min_s=number(raw.get("min_s"), 0.0),
        delay_minutes=number(raw.get("delay_minutes"), 5.0),
        challenge=str(raw["challenge"]) if raw.get("challenge") else None,
        pomodoro=pomodoro_from_dict(raw["pomodoro"]) if raw["mode"] == "pomodoro" and isinstance(raw.get("pomodoro"), dict) else None,
        paused_s=max(0.0, number(raw.get("paused_s"), 0.0)),
        pause_started=moment(raw.get("pause_started")),
        pause_until=moment(raw.get("pause_until")),
        pauses_used=int(number(raw.get("pauses_used"), 0)),
        ended_at=moment(raw.get("ended_at")),
        end_reason=str(raw["end_reason"])[:20] if raw.get("end_reason") else None,
        pause_auto=raw.get("pause_auto") is True,
        task_id=str(raw["task_id"])[:200] if raw.get("task_id") else None,
        away=raw.get("away") is True,
    )
    pauses = [(moment(a), moment(b), number(m, 0.0)) for a, b, m in raw.get("pauses") or []]
    return made, pauses
