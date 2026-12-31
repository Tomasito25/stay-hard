"""Base de datos SQLite en ~/.local/share/focus/focus.db.

SQLite es una base de datos en un solo archivo, sin servidor. La estructura se
crea y actualiza sola con «migraciones» numeradas (PRAGMA user_version).
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from .schedules import Schedule
from .sessions import FocusSession, pomodoro_from_json
from .models import Activity
from .tracker import Segment

# Cada elemento sube la base de datos una versión. Nunca se edita uno ya
# publicado: los cambios nuevos van en uno nuevo al final.
MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE intervals (
        id        INTEGER PRIMARY KEY,
        start_ts  REAL NOT NULL,        -- segundos desde 1970 (UTC)
        end_ts    REAL NOT NULL,
        day       TEXT NOT NULL,        -- día local AAAA-MM-DD (según day_starts_at)
        category  TEXT NOT NULL,        -- productive | neutral | distracting | blocked | idle | locked | unknown
        app       TEXT NOT NULL,
        domain    TEXT,
        title     TEXT,                 -- solo si general.store_titles es true
        rule      TEXT,                 -- regla que decidió la categoría
        source    TEXT NOT NULL         -- window | browser | system
    );
    CREATE INDEX intervals_by_day ON intervals(day, category);

    CREATE TABLE events (
        id      INTEGER PRIMARY KEY,
        ts      REAL NOT NULL,
        kind    TEXT NOT NULL,          -- daemon_start, daemon_stop, salto, error…
        detail  TEXT                    -- JSON
    );
    CREATE INDEX events_by_ts ON events(ts);

    CREATE TABLE config_changes (
        id       INTEGER PRIMARY KEY,
        ts       REAL NOT NULL,
        sha256   TEXT NOT NULL,
        status   TEXT NOT NULL,         -- applied | rejected
        summary  TEXT,
        content  TEXT                   -- el YAML completo de ese momento
    );
    """,
    # 2: horarios (fase 4) y registro de desafíos
    """
    CREATE TABLE schedules (
        id             INTEGER PRIMARY KEY,
        name           TEXT NOT NULL,
        days           TEXT NOT NULL,   -- "0,1,2,3,4" (0 = lunes)
        start_time     TEXT NOT NULL,   -- "HH:MM"
        end_time       TEXT NOT NULL,
        profile        TEXT NOT NULL,
        rigidity       TEXT NOT NULL,   -- none | delay | challenge | locked
        delay_minutes  REAL NOT NULL DEFAULT 10,
        challenge      TEXT,
        skipped_until  REAL,            -- saltado hasta el final de la vez en curso
        created_at     REAL NOT NULL,
        updated_at     REAL NOT NULL,
        deleted_at     REAL             -- borrado (se guarda para el historial)
    );

    CREATE TABLE challenge_log (
        id         INTEGER PRIMARY KEY,
        ts         REAL NOT NULL,
        day        TEXT NOT NULL,
        session    TEXT NOT NULL,
        action     TEXT NOT NULL,       -- qué se quería hacer (JSON)
        challenge  TEXT,
        factor     REAL,
        result     TEXT NOT NULL,       -- started | failed_try | passed | failed | cancelled | refused | free
        detail     TEXT
    );
    CREATE INDEX challenge_log_by_day ON challenge_log(day, result);
    """,
    # 3: sesiones de focus, sus pausas y la lista de cosas sin PC (fase 5).
    # La lista sin PC ya no se usa: la tabla `todos` se queda con sus datos, pero nadie la lee.
    """
    CREATE TABLE sessions (
        id             INTEGER PRIMARY KEY,
        name           TEXT NOT NULL,
        mode           TEXT NOT NULL,   -- timer | stopwatch | pomodoro
        profile        TEXT NOT NULL,
        rigidity       TEXT NOT NULL,
        planned_s      REAL,            -- timer y pomodoro
        min_s          REAL NOT NULL DEFAULT 0,
        delay_minutes  REAL NOT NULL DEFAULT 5,
        challenge      TEXT,
        pomodoro       TEXT,            -- JSON con los minutos y ciclos usados
        started_at     REAL NOT NULL,
        paused_s       REAL NOT NULL DEFAULT 0,
        pause_started  REAL,
        pause_until    REAL,
        pauses_used    INTEGER NOT NULL DEFAULT 0,
        ended_at       REAL,
        end_reason     TEXT,            -- completada | parada
        summary        TEXT             -- JSON: segundos por categoría durante la sesión
    );

    CREATE TABLE session_pauses (
        id          INTEGER PRIMARY KEY,
        session_id  INTEGER NOT NULL REFERENCES sessions(id),
        started_at  REAL NOT NULL,
        ended_at    REAL,
        minutes     REAL NOT NULL       -- lo pedido
    );

    CREATE TABLE todos (
        id          INTEGER PRIMARY KEY,
        text        TEXT NOT NULL,
        minutes     REAL,               -- minutos estimados (opcional)
        tag         TEXT,
        created_at  REAL NOT NULL,
        done_at     REAL,
        deleted_at  REAL
    );
    -- Los ejemplos del encargo, para empezar (se editan o borran sin fricción).
    INSERT INTO todos (text, minutes, tag, created_at) VALUES
        ('Salir a correr', 30, 'cuerpo', strftime('%s','now')),
        ('Estirar', 10, 'cuerpo', strftime('%s','now')),
        ('Leer en papel', 20, 'mente', strftime('%s','now')),
        ('Hacer flexiones', 5, 'cuerpo', strftime('%s','now')),
        ('Ordenar el escritorio', 10, 'casa', strftime('%s','now')),
        ('Beber agua', 1, 'cuerpo', strftime('%s','now'));
    """,
    # 4: sesión congelada por inactividad (fase 7)
    """
    ALTER TABLE sessions ADD COLUMN pause_auto INTEGER NOT NULL DEFAULT 0;
    """,
    # 5: cuarentena de lo que relaja duro (quitarle a algo la etiqueta de distracción…).
    # Cada cosa lleva su reloj: no vuelve a empezar por tocar otra parte del archivo,
    # y desaparece si se deshace el cambio.
    """
    CREATE TABLE quarantine (
        text        TEXT PRIMARY KEY,   -- qué relaja, tal como se enseña
        first_seen  REAL NOT NULL,      -- desde cuándo está pedido (empieza la cuarentena)
        last_seen   REAL NOT NULL
    );
    -- Los nombres con los que GNOME describe cada app (app, snap/flatpak, wm_class,
    -- proceso), para clasificar de un clic lo que usaste aunque ya no esté delante.
    CREATE TABLE apps_seen (
        key         TEXT PRIMARY KEY,
        window      TEXT NOT NULL,      -- JSON
        last_seen   REAL NOT NULL
    );
    """,
    # 6: preferencias del panel (colores, paneles de Hoy, objetivo, intención del día…).
    # No relajan nada, así que van aquí y no en config.yaml (sin fricción).
    """
    CREATE TABLE prefs (
        key         TEXT PRIMARY KEY,
        value       TEXT NOT NULL,      -- JSON
        updated_at  REAL NOT NULL
    );
    """,
    # 7: tareas y proyectos (los documentos de GSD), los avisos ya mandados y a qué
    # tarea pertenece cada sesión.
    """
    CREATE TABLE docs (
        store       TEXT NOT NULL,      -- tasks | projects | waitings | sessions | meta
        id          TEXT NOT NULL,
        data        TEXT,               -- JSON; NULL = borrado (queda la marca para que la revisión no baje)
        rev         INTEGER NOT NULL,
        PRIMARY KEY (store, id)
    );
    CREATE INDEX docs_by_rev ON docs(rev);
    CREATE TABLE reminders_sent (
        key         TEXT PRIMARY KEY,   -- «tarea|fecha y hora»
        sent_at     REAL NOT NULL
    );
    ALTER TABLE sessions ADD COLUMN task_id TEXT;
    """,
    # 8: sesión lejos del ordenador (no se congela aunque no lo toques)
    """
    ALTER TABLE sessions ADD COLUMN away INTEGER NOT NULL DEFAULT 0;
    """,
)
DOC_STORES = ("tasks", "projects", "waitings", "sessions", "meta")


class DocsConflict(Exception):
    """Alguien cambió ese mismo documento después de la revisión que conocía quien guarda."""

    def __init__(self, rev: int) -> None:
        super().__init__(f"hay una revisión más nueva ({rev})")
        self.rev = rev


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            # Se crea vacío con permisos 600 (solo tu usuario) antes de que SQLite lo abra.
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        self.conn = sqlite3.connect(path, timeout=10, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.migrate()

    # -- estructura ---------------------------------------------------------
    @property
    def schema_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        version = self.schema_version
        for number, sql in enumerate(MIGRATIONS, start=1):
            if number <= version:
                continue
            self.conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")

    def close(self) -> None:
        self.conn.close()

    # -- escritura ----------------------------------------------------------
    def save_segment(self, seg: Segment) -> None:
        """Guarda un tramo nuevo o actualiza el final de uno ya guardado."""
        if seg.db_id is None:
            a = seg.activity
            cur = self.conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, title, rule, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (seg.start, seg.end, seg.day, str(a.category), a.app, a.domain, a.title, a.rule, a.source),
            )
            seg.db_id = cur.lastrowid
        else:
            self.conn.execute("UPDATE intervals SET end_ts = ? WHERE id = ?", (seg.end, seg.db_id))

    def save_phone_use(self, start: float, end: float, day: str, activity: Activity) -> None:
        """Un rato en una app del móvil. Mandarlo otra vez no suma dos veces: se guarda solo lo que
        sigue a lo ya guardado, y si entretanto cambió su etiqueta, aparte."""
        a = activity
        row = self.conn.execute(
            "SELECT id, end_ts, category, rule FROM intervals WHERE day = ? AND source = 'phone' AND app = ?"
            " AND end_ts > ? AND start_ts < ? ORDER BY end_ts DESC LIMIT 1",
            (day, a.app, start, end),
        ).fetchone()
        if row is not None and row["end_ts"] >= end:
            return
        if row is not None and (row["category"], row["rule"]) == (str(a.category), a.rule):
            self.conn.execute("UPDATE intervals SET end_ts = ? WHERE id = ?", (end, row["id"]))
            return
        self.conn.execute(
            "INSERT INTO intervals (start_ts, end_ts, day, category, app, rule, source) VALUES (?, ?, ?, ?, ?, ?, 'phone')",
            (row["end_ts"] if row is not None else start, end, day, str(a.category), a.app, a.rule),
        )

    def log_event(self, ts: float, kind: str, detail: dict[str, Any] | None = None) -> None:
        self.conn.execute(
            "INSERT INTO events (ts, kind, detail) VALUES (?, ?, ?)",
            (ts, kind, json.dumps(detail, ensure_ascii=False) if detail is not None else None),
        )

    def log_config_change(self, ts: float, sha256: str, status: str, summary: str, content: str) -> None:
        self.conn.execute(
            "INSERT INTO config_changes (ts, sha256, status, summary, content) VALUES (?, ?, ?, ?, ?)",
            (ts, sha256, status, summary, content),
        )

    def quarantine_sync(self, texts: list[str], now: float) -> dict[str, float]:
        """Deja en cuarentena exactamente `texts`: lo nuevo empieza ahora, lo de antes
        conserva su reloj y lo que ya no se pide se olvida. Devuelve {texto: desde}."""
        self.conn.execute("BEGIN")
        try:
            if texts:
                marks = ",".join("?" * len(texts))
                self.conn.execute(f"DELETE FROM quarantine WHERE text NOT IN ({marks})", texts)
            else:
                self.conn.execute("DELETE FROM quarantine")
            for text in texts:
                self.conn.execute(
                    "INSERT INTO quarantine (text, first_seen, last_seen) VALUES (?, ?, ?)"
                    " ON CONFLICT(text) DO UPDATE SET last_seen = excluded.last_seen",
                    (text, now, now),
                )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return self.quarantine()

    def remember_window(self, key: str, window: dict[str, Any], ts: float) -> None:
        self.conn.execute(
            "INSERT INTO apps_seen (key, window, last_seen) VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET window = excluded.window, last_seen = excluded.last_seen",
            (key, json.dumps(window, ensure_ascii=False), ts),
        )

    def seen_windows(self) -> dict[str, dict[str, Any]]:
        return {row["key"]: json.loads(row["window"]) for row in self.conn.execute("SELECT key, window FROM apps_seen")}

    def unclassified_usage(self, since: float, day: str, rule: str) -> list[sqlite3.Row]:
        """Lo que cayó en «por defecto» desde `since`, sumado por app y web (lo de hoy aparte)."""
        return list(
            self.conn.execute(
                "SELECT app, domain, SUM(end_ts - start_ts) AS seconds,"
                " SUM(CASE WHEN day = ? THEN end_ts - start_ts ELSE 0 END) AS today, MAX(end_ts) AS last"
                " FROM intervals WHERE rule = ? AND end_ts > ? AND category NOT IN ('idle', 'locked', 'unknown')"
                " GROUP BY app, domain ORDER BY seconds DESC",
                (day, rule, since),
            )
        )

    def quarantine(self) -> dict[str, float]:
        return {row["text"]: float(row["first_seen"]) for row in self.conn.execute("SELECT text, first_seen FROM quarantine")}

    # -- lectura --------------------------------------------------------------
    def last_applied_config(self) -> str | None:
        row = self.conn.execute(
            "SELECT content FROM config_changes WHERE status = 'applied' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row["content"] if row else None

    def day_totals(self, day: str, exclude_id: int | None = None) -> dict[str, float]:
        """Segundos por categoría ese día. `exclude_id` deja fuera un tramo (el que aún está abierto)."""
        rows = self.conn.execute(
            "SELECT category, SUM(end_ts - start_ts) AS seconds FROM intervals"
            " WHERE day = ? AND id IS NOT ? GROUP BY category",
            (day, exclude_id),
        ).fetchall()
        return {row["category"]: float(row["seconds"]) for row in rows}

    def budget_warnings(self, day: str) -> set[int]:
        """Umbrales del presupuesto (50, 80, 100…) ya avisados ese día."""
        warned: set[int] = set()
        for row in self.conn.execute("SELECT detail FROM events WHERE kind = 'aviso_presupuesto'"):
            try:
                detail = json.loads(row["detail"] or "{}")
            except json.JSONDecodeError:
                continue
            if detail.get("dia") == day and isinstance(detail.get("pct"), int):
                warned.add(detail["pct"])
        return warned

    def top_apps(self, day: str, limit: int = 10) -> list[tuple[str, str, float]]:
        """(app, categoría, segundos) de lo que más tiempo se usó, sin contar inactividad."""
        rows = self.conn.execute(
            "SELECT app, category, SUM(end_ts - start_ts) AS seconds FROM intervals"
            " WHERE day = ? AND category IN ('productive', 'neutral', 'distracting', 'blocked')"
            " GROUP BY app, category ORDER BY seconds DESC LIMIT ?",
            (day, limit),
        ).fetchall()
        return [(row["app"], row["category"], float(row["seconds"])) for row in rows]

    def unruled(self, day: str, default_rule: str, limit: int = 8) -> list[tuple[str, float]]:
        """(web o app, segundos) de lo que no encajó en ninguna regla ese día.

        En el navegador sale el dominio; fuera de él, el nombre de la app.
        """
        rows = self.conn.execute(
            "SELECT COALESCE(NULLIF(domain, ''), app) AS what, SUM(end_ts - start_ts) AS seconds FROM intervals"
            " WHERE day = ? AND rule = ? AND source != 'system'"
            " GROUP BY what ORDER BY seconds DESC LIMIT ?",
            (day, default_rule, limit),
        ).fetchall()
        return [(row["what"], float(row["seconds"])) for row in rows]

    def day_intervals(self, day: str) -> list[sqlite3.Row]:
        """Los tramos de un día, en orden (para la tira del día del panel)."""
        return self.conn.execute(
            "SELECT id, start_ts, end_ts, category, app, domain FROM intervals WHERE day = ? ORDER BY start_ts", (day,)
        ).fetchall()

    def top_over_days(self, days: list[str], what: str, limit: int = 8) -> list[tuple[str, str, float]]:
        """(app o dominio, categoría, segundos) de varios días juntos. `what`: «app» o «domain»."""
        column = {"app": "app", "domain": "domain"}[what]
        marks = ",".join("?" * len(days))
        rows = self.conn.execute(
            f"SELECT {column} AS name, category, SUM(end_ts - start_ts) AS seconds FROM intervals"
            f" WHERE day IN ({marks}) AND {column} IS NOT NULL AND {column} != ''"
            " AND category IN ('productive', 'neutral', 'distracting', 'blocked')"
            f" GROUP BY {column}, category ORDER BY seconds DESC LIMIT ?",
            (*days, limit),
        ).fetchall()
        return [(row["name"], row["category"], float(row["seconds"])) for row in rows]

    def top_domains(self, day: str, limit: int = 5) -> list[tuple[str, str, float]]:
        """(dominio, categoría, segundos) de las webs en las que más tiempo se pasó."""
        rows = self.conn.execute(
            "SELECT domain, category, SUM(end_ts - start_ts) AS seconds FROM intervals"
            " WHERE day = ? AND domain IS NOT NULL AND domain != ''"
            " AND category IN ('productive', 'neutral', 'distracting', 'blocked')"
            " GROUP BY domain, category ORDER BY seconds DESC LIMIT ?",
            (day, limit),
        ).fetchall()
        return [(row["domain"], row["category"], float(row["seconds"])) for row in rows]

    # -- horarios -----------------------------------------------------------
    def schedules(self) -> list[Schedule]:
        rows = self.conn.execute("SELECT * FROM schedules WHERE deleted_at IS NULL ORDER BY id").fetchall()
        return [_schedule_from_row(row) for row in rows]

    def add_schedule(self, schedule: Schedule, ts: float) -> int:
        cur = self.conn.execute(
            "INSERT INTO schedules (name, days, start_time, end_time, profile, rigidity, delay_minutes, challenge,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*_schedule_values(schedule), ts, ts),
        )
        return int(cur.lastrowid or 0)

    def update_schedule(self, schedule: Schedule, ts: float) -> None:
        self.conn.execute(
            "UPDATE schedules SET name = ?, days = ?, start_time = ?, end_time = ?, profile = ?, rigidity = ?,"
            " delay_minutes = ?, challenge = ?, updated_at = ? WHERE id = ?",
            (*_schedule_values(schedule), ts, schedule.id),
        )

    def delete_schedule(self, schedule_id: int, ts: float) -> None:
        self.conn.execute("UPDATE schedules SET deleted_at = ?, updated_at = ? WHERE id = ?", (ts, ts, schedule_id))

    def skip_schedule(self, schedule_id: int, until: float, ts: float) -> None:
        self.conn.execute(
            "UPDATE schedules SET skipped_until = ?, updated_at = ? WHERE id = ?", (until, ts, schedule_id)
        )

    # -- desafíos -------------------------------------------------------------
    def log_challenge(
        self,
        ts: float,
        day: str,
        session: str,
        action: dict[str, Any],
        challenge: str | None,
        factor: float | None,
        result: str,
        detail: str | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO challenge_log (ts, day, session, action, challenge, factor, result, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (ts, day, session, json.dumps(action, ensure_ascii=False), challenge, factor, result, detail),
        )

    def challenges_passed(self, day: str) -> int:
        """Desafíos superados ese día para saltarse algo (las prácticas no cuentan)."""
        row = self.conn.execute(
            "SELECT COUNT(*) FROM challenge_log WHERE day = ? AND result = 'passed'"
            " AND json_extract(action, '$.kind') != 'practice'",
            (day,),
        ).fetchone()
        return int(row[0])

    def challenge_log_rows(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM challenge_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    # -- sesiones de focus -------------------------------------------------------
    def active_session(self) -> FocusSession | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        return _session_from_row(row) if row else None

    def add_session(self, session: FocusSession) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions (name, mode, profile, rigidity, planned_s, min_s, delay_minutes, challenge, pomodoro,"
            " started_at, task_id, away) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session.name,
                session.mode,
                session.profile,
                session.rigidity,
                session.planned_s,
                session.min_s,
                session.delay_minutes,
                session.challenge,
                session.pomodoro_json(),
                session.started_at,
                session.task_id,
                session.away,
            ),
        )
        return int(cur.lastrowid or 0)

    def save_session_state(self, session: FocusSession) -> None:
        self.conn.execute(
            "UPDATE sessions SET planned_s = ?, paused_s = ?, pause_started = ?, pause_until = ?, pauses_used = ?,"
            " ended_at = ?, end_reason = ?, pause_auto = ? WHERE id = ?",
            (
                session.planned_s,
                session.paused_s,
                session.pause_started,
                session.pause_until,
                session.pauses_used,
                session.ended_at,
                session.end_reason,
                int(session.pause_auto),
                session.id,
            ),
        )

    def set_session_summary(self, session_id: int, summary: dict[str, float]) -> None:
        self.conn.execute("UPDATE sessions SET summary = ? WHERE id = ?", (json.dumps(summary), session_id))

    def add_pause(self, session_id: int, started_at: float, minutes: float) -> None:
        self.conn.execute(
            "INSERT INTO session_pauses (session_id, started_at, minutes) VALUES (?, ?, ?)", (session_id, started_at, minutes)
        )

    def close_pause(self, session_id: int, ended_at: float) -> None:
        self.conn.execute(
            "UPDATE session_pauses SET ended_at = ? WHERE session_id = ? AND ended_at IS NULL", (ended_at, session_id)
        )

    def set_pauses(self, session_id: int, pauses: list[tuple[float, float | None, float]]) -> None:
        self.conn.execute("DELETE FROM session_pauses WHERE session_id = ?", (session_id,))
        self.conn.executemany(
            "INSERT INTO session_pauses (session_id, started_at, ended_at, minutes) VALUES (?, ?, ?, ?)",
            [(session_id, *pause) for pause in pauses],
        )

    def session_started(self, at: float) -> int:
        """La sesión que empezó justo entonces, o 0: así una que llega dos veces del móvil no se repite."""
        row = self.conn.execute("SELECT id FROM sessions WHERE ABS(started_at - ?) < 0.001", (at,)).fetchone()
        return int(row["id"]) if row is not None else 0

    def session_pauses(self, session_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM session_pauses WHERE session_id = ? ORDER BY started_at", (session_id,)
        ).fetchall()

    def totals_between(self, start: float, end: float) -> dict[str, float]:
        """Segundos por categoría entre dos instantes (recortando los tramos que se salen)."""
        rows = self.conn.execute(
            "SELECT category, SUM(MIN(end_ts, ?) - MAX(start_ts, ?)) AS seconds FROM intervals"
            " WHERE end_ts > ? AND start_ts < ? GROUP BY category",
            (end, start, start, end),
        ).fetchall()
        return {row["category"]: float(row["seconds"]) for row in rows if row["seconds"] and row["seconds"] > 0}

    def last_session(self) -> sqlite3.Row | None:
        """La última sesión terminada."""
        return self.conn.execute(
            "SELECT * FROM sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC, id DESC LIMIT 1"
        ).fetchone()

    def sessions_between(self, start: float, end: float) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM sessions WHERE started_at >= ? AND started_at < ? ORDER BY started_at", (start, end)
        ).fetchall()

    def session_times(self) -> list[tuple[str | None, float, float]]:
        """(tarea, principio, segundos activos) de cada sesión terminada."""
        rows = self.conn.execute(
            "SELECT task_id, started_at, MAX(0, ended_at - started_at - paused_s) AS active FROM sessions WHERE ended_at IS NOT NULL"
        )
        return [(row["task_id"], float(row["started_at"]), float(row["active"])) for row in rows]

    # -- tareas y proyectos (documentos JSON con revisión) ---------------------------------
    def docs_rev(self) -> int:
        return int(self.conn.execute("SELECT COALESCE(MAX(rev), 0) FROM docs").fetchone()[0])

    def docs(self) -> dict[str, list[dict[str, Any]]]:
        data: dict[str, list[dict[str, Any]]] = {store: [] for store in DOC_STORES}
        for row in self.conn.execute("SELECT store, data FROM docs WHERE data IS NOT NULL ORDER BY id"):
            data[row["store"]].append(json.loads(row["data"]))
        return data

    def doc_known(self, store: str, doc_id: str) -> bool:
        """¿Existe o existió (borrado) ese documento?"""
        return self.conn.execute("SELECT 1 FROM docs WHERE store = ? AND id = ?", (store, doc_id)).fetchone() is not None

    def docs_save(self, base: int, puts: list[tuple[str, dict[str, Any]]], dels: list[tuple[str, str]]) -> int:
        """Guarda y borra documentos de una vez y devuelve la revisión nueva. Todo o nada:
        si alguno cambió después de `base`, lanza DocsConflict y no toca nada."""
        rows = [(store, doc["id"], json.dumps(doc)) for store, doc in puts] + [(store, doc_id, None) for store, doc_id in dels]
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rev = self.docs_rev()
            news = []
            for store, doc_id, data in rows:
                known = self.conn.execute("SELECT data, rev FROM docs WHERE store = ? AND id = ?", (store, doc_id)).fetchone()
                if known is not None and known["data"] == data:
                    continue  # dos ventanas que pasan de día a la vez escriben lo mismo: no es un conflicto
                if known is not None and known["rev"] > base:
                    raise DocsConflict(rev)
                news.append((store, doc_id, data))
            self._write_docs(news, rev + 1)
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return rev + 1 if news else rev

    def docs_replace(self, data: dict[str, list[dict[str, Any]]]) -> int:
        """Lo cambia todo por `data` (importar, recuperar una copia, borrar)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rev = self.docs_rev() + 1
            self.conn.execute("UPDATE docs SET data = NULL, rev = ? WHERE data IS NOT NULL", (rev,))
            self._write_docs([(store, doc["id"], json.dumps(doc)) for store, docs in data.items() for doc in docs], rev)
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return rev

    def _write_docs(self, rows: list[tuple[str, str, str | None]], rev: int) -> None:
        self.conn.executemany(
            "INSERT INTO docs (store, id, data, rev) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(store, id) DO UPDATE SET data = excluded.data, rev = excluded.rev",
            [(*row, rev) for row in rows],
        )

    def reminders_sent(self) -> dict[str, float]:
        return {row["key"]: float(row["sent_at"]) for row in self.conn.execute("SELECT key, sent_at FROM reminders_sent")}

    def reminders_mark(self, keys: dict[str, float], forget_before: float = 0.0) -> None:
        self.conn.executemany("INSERT OR IGNORE INTO reminders_sent (key, sent_at) VALUES (?, ?)", list(keys.items()))
        self.conn.execute("DELETE FROM reminders_sent WHERE sent_at < ?", (forget_before,))

    # -- preferencias del panel (sin fricción) -------------------------------------------
    def prefs(self) -> dict[str, Any]:
        return {row["key"]: json.loads(row["value"]) for row in self.conn.execute("SELECT key, value FROM prefs")}

    def set_prefs(self, values: dict[str, Any], ts: float) -> None:
        for key, value in values.items():
            self.conn.execute(
                "INSERT INTO prefs (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), ts),
            )

    def productive_by_hour(self, since: float) -> list[sqlite3.Row]:
        """Tramos productivos desde `since` (para «tu mejor hora»)."""
        return self.conn.execute(
            "SELECT start_ts, end_ts FROM intervals WHERE category = 'productive' AND end_ts > ? ORDER BY start_ts", (since,)
        ).fetchall()

    def days_with_data(self, since_day: str) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT DISTINCT day FROM intervals WHERE day >= ? ORDER BY day", (since_day,))]

    def recent_events(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def _schedule_values(schedule: Schedule) -> tuple[object, ...]:
    return (
        schedule.name,
        ",".join(str(d) for d in schedule.days),
        schedule.start.strftime("%H:%M"),
        schedule.end.strftime("%H:%M"),
        schedule.profile,
        schedule.rigidity,
        schedule.delay_minutes,
        schedule.challenge,
    )


def _schedule_from_row(row: sqlite3.Row) -> Schedule:
    from .schedules import parse_clock

    return Schedule(
        id=int(row["id"]),
        name=row["name"],
        days=tuple(int(d) for d in row["days"].split(",") if d != ""),
        start=parse_clock(row["start_time"]),
        end=parse_clock(row["end_time"]),
        profile=row["profile"],
        rigidity=row["rigidity"],
        delay_minutes=float(row["delay_minutes"]),
        challenge=row["challenge"],
        skipped_until=row["skipped_until"],
    )


def _session_from_row(row: sqlite3.Row) -> FocusSession:
    return FocusSession(
        id=int(row["id"]),
        name=row["name"],
        mode=row["mode"],
        profile=row["profile"],
        rigidity=row["rigidity"],
        started_at=float(row["started_at"]),
        planned_s=row["planned_s"],
        min_s=float(row["min_s"]),
        delay_minutes=float(row["delay_minutes"]),
        challenge=row["challenge"],
        pomodoro=pomodoro_from_json(row["pomodoro"]),
        paused_s=float(row["paused_s"]),
        pause_started=row["pause_started"],
        pause_until=row["pause_until"],
        pauses_used=int(row["pauses_used"]),
        ended_at=row["ended_at"],
        end_reason=row["end_reason"],
        pause_auto=bool(row["pause_auto"]),
        task_id=row["task_id"],
        away=bool(row["away"]),
    )
