"""Tareas y proyectos (lo que antes era GSD, otra app): un almacén de documentos JSON.

El panel lee todos los documentos y guarda solo los que cambian. Cada guardado sube
una revisión común; quien guarda dice cuál conocía, y si ese mismo documento cambió
después, no se guarda nada (409): una pestaña vieja nunca pisa lo nuevo.

Copias en ~/.local/share/focus/copias/tareas/: una al empezar cada día con cambios y
otra antes de reemplazarlo todo (importar, recuperar una copia, borrar).

También dice cuánto tiempo real lleva cada tarea (el de sus sesiones) y cuánto cabe
hoy, y manda los avisos de tareas y hábitos.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import agenda, reminders, reunite
from .store import DOC_STORES, DocsConflict, Store

if TYPE_CHECKING:
    from .daemon import Daemon

Json = dict[str, Any]
STORES = DOC_STORES
KEEP_DAYS = 30  # copias diarias que se guardan
KEEP_BEFORE = 20  # y de las de antes de reemplazar
CAPACITY_DAYS = 14
FORGET_REMINDERS_S = 30 * 86400.0
_COPY_NAME = re.compile(r"[A-Za-z0-9_-]{1,80}\.json")
_REASONS = ("importar", "recuperar", "borrar")


class TasksError(ValueError):
    """Unos datos que no se pueden guardar; el mensaje explica qué falla."""


def _document(value: Any) -> Json:
    if not isinstance(value, dict) or not isinstance(value.get("id"), str) or not 0 < len(value["id"]) <= 200:
        raise TasksError("hay un documento sin identificador")
    return value


def clean_data(raw: Any) -> dict[str, list[Json]]:
    """Todos los documentos por almacén, comprobados. Lo que falta queda vacío."""
    if not isinstance(raw, dict) or not isinstance(raw.get("tasks"), list):
        raise TasksError("eso no parece una copia de tareas: falta la lista «tasks»")
    data: dict[str, list[Json]] = {}
    for store in STORES:
        rows = raw.get(store) or []
        if not isinstance(rows, list):
            raise TasksError(f"«{store}» debería ser una lista")
        data[store] = [_document(row) for row in rows]
        if len({row["id"] for row in rows}) != len(rows):
            raise TasksError(f"hay identificadores repetidos en «{store}»")
    return data


# -- copias ---------------------------------------------------------------------------------
def write_copy(folder: Path, name: str, data: dict[str, list[Json]], ts: float) -> None:
    """Una copia legible (el mismo formato que exporta el panel) y fuera las que sobran."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")  # solo para tu usuario (600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as file:
            json.dump({"app": "stayhard", "savedAt": datetime.fromtimestamp(ts).astimezone().isoformat(), **data}, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, folder / f"{name}.json")
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    names = [p.name for p in folder.glob("*.json")]
    daily = sorted(n for n in names if re.fullmatch(r"\d{4}-\d\d-\d\d\.json", n))
    before = sorted((n for n in names if n.startswith("antes-de-")), key=lambda n: n.rsplit("_", 2)[1:])
    for old in (*daily[:-KEEP_DAYS], *before[:-KEEP_BEFORE]):
        (folder / old).unlink(missing_ok=True)


def read_gsd(folder: Path) -> tuple[dict[str, list[Json]], dict[str, float]]:
    """Los datos de GSD (su carpeta `data` o el propio archivo) y los avisos que ya mandó."""
    file = folder if folder.is_file() else folder / "gsd-data.json"
    try:
        data = clean_data(json.loads(file.read_text(encoding="utf-8")))
    except OSError as exc:
        raise TasksError(f"no puedo leer {file}: {exc.strerror}") from exc
    except json.JSONDecodeError as exc:
        raise TasksError(f"{file} no es JSON válido: {exc}") from exc
    sent: dict[str, float] = {}
    with contextlib.suppress(OSError, ValueError, AttributeError):
        for key, when in json.loads((file.parent / "avisos-enviados.json").read_text(encoding="utf-8")).items():
            sent[key] = datetime.fromisoformat(when).timestamp()
    return data, sent


class TaskBook:
    """Las tareas para la API (cada llamada, con su propia conexión) y para el bucle del vigilante."""

    def __init__(self, daemon: Daemon) -> None:
        self.daemon = daemon
        self.rev = 0  # la última conocida: el panel la mira cada 2 s para saber si hay novedades
        self._lock = threading.Lock()  # guardar y copiar, de uno en uno
        self._seen: tuple[int, dict[str, list[Json]]] | None = None

    @property
    def folder(self) -> Path:
        return self.daemon.paths.data_dir / "copias" / "tareas"

    # -- leer y guardar -------------------------------------------------------------
    def info(self) -> Json:
        with self.daemon.api_store() as store:
            rev = store.docs_rev()  # antes que los datos: si cambian entre medias, se relee, no se pisa
            data = store.docs()
        self.rev = max(self.rev, rev)
        return {"ok": True, "rev": rev, "data": data, "hours": self.hours()}

    def save(self, body: Json) -> tuple[int, Json]:
        try:
            base = self._base(body)
            puts, dels = body.get("puts") or [], body.get("dels") or []
            if not isinstance(puts, list) or not isinstance(dels, list):
                raise TasksError("«puts» y «dels» deben ser listas")
            changes = [(self._store_name(p), _document(p.get("value"))) for p in puts]
            gone = [(self._store_name(d), _document(d)["id"]) for d in dels]
        except TasksError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._lock, self.daemon.api_store() as store:
            self._daily_copy(store)
            return self._write(lambda: store.docs_save(base, changes, gone), stale=store.docs_rev() != base)

    def _daily_copy(self, store: Store) -> None:
        now = self.daemon.clock.time()
        daily = datetime.fromtimestamp(now, self.daemon._tz).date().isoformat()
        if not (self.folder / f"{daily}.json").exists():
            data = store.docs()
            if any(data.values()):
                write_copy(self.folder, daily, data, now)

    def join(self, store: Store, changes: list[tuple[str, str, Json | None, Json | None]]) -> list[str]:
        """Lo cambiado en el móvil sin conexión (almacén, id, cómo queda, cómo estaba), con lo de aquí.
        Devuelve, para contárselo, lo que no ha podido quedar."""
        said: list[str] = []
        with self._lock:
            self._daily_copy(store)
            here = {(name, doc["id"]): doc for name, docs in store.docs().items() for doc in docs}
            puts, dels = [], []
            for name, doc_id, mine, base in changes:
                theirs = here.get((name, doc_id))
                doc, note = reunite.document(base, mine, theirs)
                if note:
                    said.append(note)
                if doc is None and theirs is not None:
                    dels.append((name, doc_id))
                elif doc is not None and doc != theirs:
                    puts.append((name, doc))
            self.rev = store.docs_save(store.docs_rev(), puts, dels)
        return said

    def capture(self, store: Store, note: Json) -> None:
        """Una nota apuntada en el móvil sin conexión, a la bandeja. Una sola vez, aunque luego la borres."""
        if not note["title"]:
            return
        created = datetime.fromtimestamp(note["at"], UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        doc = {"id": note["id"], "title": note["title"], "status": "inbox", "createdAt": created}
        with self._lock:
            if store.doc_known("tasks", doc["id"]):
                return
            self.rev = store.docs_save(store.docs_rev(), [("tasks", doc)], [])

    def replace(self, body: Json) -> tuple[int, Json]:
        try:
            base = self._base(body)
            data = clean_data(body.get("data"))
        except TasksError as exc:
            return 400, {"ok": False, "error": str(exc)}
        reason = body.get("reason") if body.get("reason") in _REASONS else "reemplazar"
        with self._lock, self.daemon.api_store() as store:
            if store.docs_rev() > base:
                return self._conflict(store.docs_rev())
            self.copy_before(store, str(reason))
            return self._write(lambda: store.docs_replace(data))

    def copy_before(self, store: Store, reason: str) -> None:
        now, data = self.daemon.clock.time(), store.docs()
        if any(data.values()):
            stamp = datetime.fromtimestamp(now, self.daemon._tz).strftime("%Y-%m-%d_%H%M%S")
            write_copy(self.folder, f"antes-de-{reason}_{stamp}", data, now)

    def _write(self, write: Any, stale: bool = False) -> tuple[int, Json]:
        try:
            rev = write()
        except DocsConflict as exc:
            return self._conflict(exc.rev)
        self.rev = rev
        return 200, {"ok": True, "rev": rev, "stale": stale}

    def _conflict(self, rev: int) -> tuple[int, Json]:
        return 409, {"ok": False, "conflict": True, "rev": rev, "error": "esto cambió en otra pestaña: se recarga lo último guardado"}

    @staticmethod
    def _base(body: Json) -> int:
        base = body.get("base")
        if not isinstance(base, int) or base < 0:
            raise TasksError("falta la revisión («base»)")
        return base

    @staticmethod
    def _store_name(change: Any) -> str:
        name = change.get("store") if isinstance(change, dict) else None
        if name not in STORES:
            raise TasksError(f"no existe el almacén «{name}»")
        return str(name)

    # -- copias -------------------------------------------------------------------------
    def copies(self) -> Json:
        found = []
        for file in self.folder.glob("*.json"):
            with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
                data = json.loads(file.read_text(encoding="utf-8"))
                label = f"antes de {file.name[9:].split('_')[0]}" if file.name.startswith("antes-de-") else "copia del día"
                saved = datetime.fromtimestamp(file.stat().st_mtime).astimezone().isoformat()
                found.append(
                    {"name": file.name, "label": label, "savedAt": data.get("savedAt") or saved, "tasks": len(data["tasks"]), "projects": len(data["projects"])}
                )
        return {"ok": True, "folder": str(self.folder), "backups": sorted(found, key=lambda c: c["savedAt"], reverse=True)}

    def copy(self, body: Json) -> tuple[int, Json]:
        name = str(body.get("name") or "")
        if _COPY_NAME.fullmatch(name):
            with contextlib.suppress(OSError, ValueError):
                return 200, {"ok": True, "data": clean_data(json.loads((self.folder / name).read_text(encoding="utf-8")))}
        return 404, {"ok": False, "error": "esa copia no existe o no se puede leer"}

    # -- horas reales y lo que cabe hoy ---------------------------------------------------
    def hours(self) -> Json:
        """Segundos de sesión por tarea y por día (sin pausas ni ratos fuera) y lo que cabe hoy."""
        daemon = self.daemon
        now = daemon.clock.time()
        by_task: dict[str, float] = {}
        by_day: dict[str, float] = {}
        with daemon.api_store() as store:
            for task_id, started, seconds in self._times(store, now):
                day = daemon._day_of(started)
                by_day[day] = by_day.get(day, 0.0) + seconds
                if task_id:
                    by_task[task_id] = by_task.get(task_id, 0.0) + seconds
            capacity = self._capacity(store, now)
        return {
            "ok": True,
            "tasks": {k: round(v) for k, v in by_task.items()},
            "days": {k: round(v) for k, v in by_day.items()},
            "capacity": capacity,
        }

    def _times(self, store: Store, now: float) -> list[Any]:
        """(tarea, empezó, segundos) de cada sesión, también de la que está en marcha."""
        with self.daemon._lock:
            session = self.daemon._session
        times = store.session_times()
        if session is not None:
            times.append((session.task_id, session.started_at, session.active_seconds(now)))
        return times

    def pending(self, store: Store, now: float) -> Json:
        """Lo que queda hoy y los próximos días, para los widgets del móvil."""
        spent: dict[str, float] = {}
        for task_id, _, seconds in self._times(store, now):
            if task_id:
                spent[task_id] = spent.get(task_id, 0.0) + seconds
        return agenda.pending(self._docs(store), spent, now, self.daemon._tz)

    def _capacity(self, store: Store, now: float) -> Json:
        """Lo que sueles rendir en un día entero menos lo de hoy, y nunca más de lo que queda de día."""
        today_key = self.daemon._day_of(now)
        first = (date.fromisoformat(today_key) - timedelta(days=CAPACITY_DAYS)).isoformat()
        past = [store.day_totals(day).get("productive", 0.0) for day in store.days_with_data(first) if day < today_key]
        average = sum(past) / len(past) if past else float(self.daemon._prefs()["goal_hours"]) * 3600
        done = self.daemon._day_totals_live(store, today_key).get("productive", 0.0)
        left = min(average - done, self.daemon._next_boundary(now) - now)
        return {"avg_s": round(average), "days": len(past), "done_s": round(done), "left_s": round(max(0.0, left))}

    # -- avisos ----------------------------------------------------------------------------
    def _docs(self, store: Store) -> dict[str, list[Json]]:
        """Todos los documentos, sin releerlos si no ha cambiado nada. Son compartidos: no se tocan."""
        rev, seen = store.docs_rev(), self._seen
        if seen is None or seen[0] != rev:
            seen = self._seen = (rev, store.docs())
            self.rev = max(self.rev, rev)
        return seen[1]

    def remind(self, store: Store, now: float) -> None:
        """Lo llama el bucle del vigilante, con su propia conexión."""
        sent = store.reminders_sent()
        notices = reminders.due(self._docs(store), set(sent), now, self.daemon._tz)
        store.reminders_mark({n.key: now for n in notices}, forget_before=now - FORGET_REMINDERS_S)
        for notice in notices:
            if not notice.stale:
                self.daemon.notifier(notice.title, notice.body, "critical" if notice.urgent else "normal")
