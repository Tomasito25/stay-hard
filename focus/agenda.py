"""Lo que queda por hacer hoy y los próximos días, para los widgets del móvil.

La lista de hoy es la del panel (`dayOf`, `todayList` y `dayPlan` en store.js) y la que hace el
móvil sin el ordenador (`pending` en sin-ordenador.js). Las tres se prueban con los mismos datos
(tests/panel/hoy.json): si cambias una, cambia las otras.
"""

from __future__ import annotations

import contextlib
import re
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from .reminders import _dicts

Json = dict[str, Any]
DAYS_AHEAD = 6  # como los horarios: para que el móvil sepa qué toca con el ordenador apagado
GUESS_MIN = 30  # lo que cuenta una tarea sin duración, como en plan.js
_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_MOMENT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d")


def _if(pattern: re.Pattern[str], value: Any) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _count(value: Any) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def _minutes_to_go(minutes: Any, spent_s: float) -> int:
    total = _count(minutes) or GUESS_MIN
    left = total - int(spent_s / 60 + 0.5)
    return left if left >= 5 else min(total, 15)


def _first(rule: Any, today: date) -> str | None:
    """Cuándo toca por primera vez lo que se repite ciertos días y no tiene ninguno, contando hoy (`firstDate`)."""
    kind, days = (rule.get("kind"), rule.get("days")) if isinstance(rule, dict) else (None, None)
    if kind == "weekdays" and isinstance(days, list):
        return next((d.isoformat() for d in (today + timedelta(days=n) for n in range(7)) if d.isoweekday() % 7 in days), None)  # 0 = domingo
    if kind == "monthly":
        number = max(1, min(28, _count(rule.get("day"))))
        month = today if today.day <= number else today.replace(day=28) + timedelta(days=4)
        return month.replace(day=number).isoformat()
    return None


def _daily(rule: Any) -> bool:
    return isinstance(rule, dict) and rule.get("kind") in ("daily", "interval")


def pending(data: dict[str, Any], spent: dict[str, float], now: float, tz: tzinfo) -> Json:
    """`spent`: segundos de sesión que ya lleva cada tarea."""
    this_day = datetime.fromtimestamp(now, tz).date()
    today, last = this_day.isoformat(), (this_day + timedelta(days=DAYS_AHEAD)).isoformat()
    projects = {p.get("id"): p for p in _dicts(data.get("projects"))}
    paused = {i for i, p in projects.items() if p.get("status") == "paused" and (_if(_DAY, p.get("pausedUntil")) or "9999") > today}
    tasks = [t for t in _dicts(data.get("tasks")) if not t.get("completed") and t.get("status") != "done"]
    plan = next((m for m in _dicts(data.get("meta")) if m.get("id") == "plan" and m.get("day") == today), {})
    order = [item.get("id") for item in _dicts(plan.get("items"))]

    turn: dict[Any, int] = {}  # por qué paso va cada proyecto
    for t in tasks:
        step = _count(t.get("step"))
        if t.get("projectId") and step and t.get("status") not in ("someday", "reference"):
            turn[t["projectId"]] = min(step, turn.get(t["projectId"], step))

    rows: list[tuple[Any, Json]] = []
    for t in tasks:
        if t.get("status") not in ("inbox", "next", "scheduled") or t.get("projectId") in paused:
            continue
        one, promised, due, at = bool(t.get("isOneThing")), bool(t.get("isCommitment")), _if(_DAY, t.get("dueDate")), _if(_MOMENT, t.get("reminder"))
        if t.get("projectId") and _count(t.get("step")) > turn.get(t["projectId"], 0) and not one and not (promised and due):
            continue  # un paso que aún no toca
        # Su día es el que le pusiste. Sin él, lo prometido y lo que se repite a diario es de hoy hasta que se haga
        # (`day` vacío), y lo demás, del día de su fecha tope, de su aviso o en que toca repetirla, lo que antes llegue.
        limit, rule = _if(_DAY, t.get("deadline")), t.get("recurrence")
        always = not due and (promised or _daily(rule))
        given = (limit, at and at[:10] >= today and at[:10], _first(rule, this_day))
        day = due or (None if always else min((d for d in given if d), default=None))
        if (not always and day is None) or (day or today) > last:
            continue
        only = not due and not always and day != limit  # solo ese día: si pasa, no se arrastra. Una fecha tope sí
        when = max(day or today, today)
        pressing = bool((due and due < today) or (limit and limit <= when))
        place = -1 if one else order.index(t["id"]) if t.get("id") in order else len(order)
        key = (when, place, not one, not pressing, not promised, str(t.get("createdAt") or ""))
        rows.append((key, {
            "id": str(t.get("id")),
            "title": str(t.get("title") or "")[:200],
            "project": str((projects.get(t.get("projectId")) or {}).get("name") or "")[:80],
            "day": day,
            "only": only,
            "at": at,
            "minutes": _minutes_to_go(t.get("minutes"), spent.get(str(t.get("id")), 0.0)),
            "guessed": not _count(t.get("minutes")),
        }))
    done = 0
    for t in _dicts(data.get("tasks")):
        with contextlib.suppress(ValueError):
            done += bool(t.get("completed")) and datetime.fromisoformat(str(t.get("completedAt"))).astimezone(tz).date() == this_day
    return {"day": today, "done": done, "tasks": [row for _, row in sorted(rows, key=lambda r: r[0])]}
