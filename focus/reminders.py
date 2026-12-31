"""Los avisos de tareas y hábitos: qué toca avisar ahora (sin mandar ni guardar nada).

Cada aviso lleva una clave («tarea|fecha y hora»): quien lo manda la apunta para no
repetirlo. Lo que se pasó de hora por más de un día ya no avisa de nada: sale como
`stale` para apuntarlo y callarse.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Any

LATE_S = 5 * 60.0
STALE_S = 24 * 3600.0


@dataclass(frozen=True)
class Notice:
    key: str
    title: str
    body: str
    urgent: bool = False
    stale: bool = False


def _moment(text: Any, tz: tzinfo) -> float | None:
    """«2026-09-12T09:00» en hora local → instante."""
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M").replace(tzinfo=tz).timestamp()
    except ValueError:
        return None


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _dicts(rows: Any) -> list[dict[str, Any]]:
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def due(data: dict[str, Any], sent: set[str], now: float, tz: tzinfo) -> list[Notice]:
    today = datetime.fromtimestamp(now, tz)
    projects = {p.get("id"): p for p in _dicts(data.get("projects"))}
    found: list[Notice] = []
    for task in _dicts(data.get("tasks")):
        when = _moment(task.get("reminder"), tz) if task.get("reminder") else None
        # Lo aparcado en «algún día» y las anotaciones no se hacen: no pueden avisar.
        if when is None or when > now or task.get("completed") or task.get("status") in ("someday", "reference"):
            continue
        project = projects.get(task.get("projectId")) or {}
        key = f"{task.get('id')}|{task['reminder']}"
        if key in sent or project.get("status") == "paused":
            continue
        deadline = str(task.get("deadline") or "")
        lines = (
            task.get("title"),
            " ".join(str(project[k]) for k in ("code", "name") if project.get(k)),
            f"Fecha tope: {'/'.join(reversed(deadline.split('-')))}" if deadline else "",
            f"(debía sonar a las {task['reminder'][11:16]})" if now - when > LATE_S else "",
        )
        one = bool(task.get("isOneThing"))
        found.append(
            Notice(
                key,
                "STAY HARD: lo único" if one else "STAY HARD: aviso",
                "\n".join(str(line) for line in lines if line),
                urgent=one or bool(deadline and deadline <= today.date().isoformat()),
                stale=now - when > STALE_S,
            )
        )
    settings = next((m for m in _dicts(data.get("meta")) if m.get("id") == "settings"), {})
    for habit in _dicts(settings.get("habits")):
        notice = _habit(habit, today, tz)
        if notice is not None and notice.key not in sent:
            found.append(notice)
    return found


def _habit(habit: dict[str, Any], now: datetime, tz: tzinfo) -> Notice | None:
    """A su hora, los días que toca y solo si hoy aún queda algo que hacer (o que aguantar)."""
    today = now.date().isoformat()
    when = _moment(f"{today}T{habit.get('time')}", tz) if habit.get("id") and habit.get("time") else None
    days = habit.get("days")
    if when is None or when > now.timestamp() or not isinstance(days, list) or now.isoweekday() % 7 not in days:  # 0 = domingo
        return None
    if str(habit.get("start") or "") > today:
        return None
    if any(str(p.get("from") or "") <= today and (not p.get("to") or p["to"] >= today) for p in _dicts(habit.get("pauses"))):
        return None
    log, done = habit.get("log"), habit.get("done")
    value = _number(log.get(today)) if isinstance(log, dict) else 0.0
    if not value and isinstance(done, list) and today in done:
        value = 1.0
    kind = habit.get("kind") if habit.get("kind") in ("amount", "limit", "quit") else "check"
    target = _number(habit.get("target"))
    unit = f" {habit['unit']}" if habit.get("unit") else ""
    if value >= {"check": 1.0, "amount": target or 1.0, "quit": 1.0}.get(kind, float("inf")) or (kind == "limit" and value > target):
        return None  # hecho, objetivo alcanzado o ya caído: no queda nada que recordar
    title = str(habit.get("title") or "")
    lines = (
        f"Hoy no: {title}" if kind == "quit" else title,
        f"Llevas {value:g} de {target:g}{unit}" if kind == "amount" else "",
        f"Como mucho {target:g}{unit} · llevas {value:g}" if kind == "limit" else "",
        str(habit.get("cue") or ""),
        f"(tocaba a las {habit['time']})" if now.timestamp() - when > LATE_S else "",
    )
    return Notice(f"habito|{habit['id']}|{today}T{habit['time']}", "STAY HARD: hábito", "\n".join(line for line in lines if line))
