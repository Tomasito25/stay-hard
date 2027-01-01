"""Los avisos de tareas, entregas y hábitos: qué toca avisar ahora (sin mandar ni guardar nada).

Cada aviso lleva una clave («tarea|fecha y hora», «tope|día»): quien lo manda la apunta para no
repetirlo. Lo que se pasó de hora por más de un día ya no avisa de nada: sale como
`stale` para apuntarlo y callarse.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

LATE_S = 5 * 60.0
STALE_S = 24 * 3600.0
EVE_HOUR = 18  # la víspera de una entrega se avisa a esta hora
EVE_LINES = 5  # y se nombran como mucho estas cosas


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
    found += [notice for notice in _deadlines(data, today) if notice.key not in sent]
    settings = next((m for m in _dicts(data.get("meta")) if m.get("id") == "settings"), {})
    for habit in _dicts(settings.get("habits")):
        notice = _habit(habit, today, tz)
        if notice is not None and notice.key not in sent:
            found.append(notice)
    return found


def _deadlines(data: dict[str, Any], now: datetime) -> list[Notice]:
    """Lo que vence mañana, en un solo aviso y desde las 18:00. Si el ordenador estaba apagado sale al encenderlo,
    aunque ya sea el propio día. Lo creado después de esa hora no: lo acabas de escribir."""
    found = []
    for day in (now.date(), now.date() + timedelta(days=1)):
        eve = datetime(day.year, day.month, day.day, EVE_HOUR, tzinfo=now.tzinfo) - timedelta(days=1)
        names = _expiring(data, day, eve) if now >= eve else []
        if names:
            more = [f"y {len(names) - EVE_LINES} más"] if len(names) > EVE_LINES else []
            today = day == now.date()
            found.append(Notice(f"tope|{day.isoformat()}", f"STAY HARD: vence {'hoy' if today else 'mañana'}", "\n".join(names[:EVE_LINES] + more), urgent=today))
    return found


def _expiring(data: dict[str, Any], day: date, eve: datetime) -> list[str]:
    """Lo abierto con esa fecha tope: primero los proyectos, con lo que les queda, y luego las tareas."""
    def counts(doc: dict[str, Any]) -> bool:
        try:
            return doc.get("deadline") == day.isoformat() and datetime.fromisoformat(str(doc.get("createdAt"))).astimezone(eve.tzinfo) < eve
        except ValueError:
            return True  # sin fecha de creación, mejor avisar

    projects = {p.get("id"): p for p in _dicts(data.get("projects"))}
    tasks = [
        t for t in _dicts(data.get("tasks"))
        if not t.get("completed") and t.get("status") not in ("done", "someday", "reference") and (projects.get(t.get("projectId")) or {}).get("status") != "paused"
    ]
    lines = []
    for project_id, project in projects.items():
        if project.get("status") in ("paused", "done") or not counts(project):
            continue
        left = sum(t.get("projectId") == project_id for t in tasks)
        rest = "todo hecho" if not left else "queda 1 tarea" if left == 1 else f"quedan {left} tareas"
        lines.append(f"Entrega de {project.get('name')}: {rest}")
    for t in tasks:
        if counts(t):
            place = str((projects.get(t.get("projectId")) or {}).get("name") or "")
            lines.append(f"{t.get('title')}{f' ({place})' if place else ''}")
    return lines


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
