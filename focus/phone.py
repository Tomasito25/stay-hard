"""La app del móvil: cuenta lo que has usado en él y recibe qué tiene que bloquear.

El ordenador manda. El móvil le manda cada rato las apps que has tenido delante, y aquí se
clasifican con las mismas reglas de config.yaml y gastan (o ganan) el mismo ocio. La respuesta
lleva todo lo que el móvil necesita para decidir él solo aunque luego pierda la conexión: qué
es cada app, cuánto ocio queda, qué horarios y sesiones bloquean, con sus horas, y las tareas
de hoy y de los próximos días para sus widgets.

Desde la 1.5.0 lleva además una copia de tus tareas y de lo que enseña el panel. Con ella el
móvil sigue solo, y al volver manda su diario: lo que cambió, que aquí se junta (reunite.py).

Nada de aquí relaja nada: relajar sigue siendo cosa de config.yaml y sus desafíos.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import random
import re
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from . import budget as budget_rules
from . import panelzip, reunite
from .branding import QUOTES
from .challenges import build_steps, escalation_factor
from .classifier import BLOCKED_RULE, DEFAULT_RULE
from .models import Activity, Category, WindowInfo
from .schedules import blocks_app
from .server import ROUTES
from .store import DOC_STORES, Store
from .timeutil import day_key, next_day_boundary

if TYPE_CHECKING:
    from .config import ChallengeDef, Config
    from .daemon import Daemon

log = logging.getLogger(__name__)

Json = dict[str, Any]
PREF = "phone"  # en la tabla de preferencias, pero no es una: el panel no puede escribirla
DAYS_BACK = 7 * 86400  # una semana fuera de casa sin el ordenador, y lo que Android guarda de tu uso
CLOCK_SLACK = 60.0  # con más diferencia, el reloj del móvil va mal y se corrige
SILENT_AFTER = 12 * 3600.0  # una noche entera sin noticias es normal; más, no
DAYS_AHEAD = 28  # de horarios: lo que puede pasar el móvil sin ver el ordenador y seguir cumpliéndolos
# Lo que pide el panel para dibujarse: el móvil guarda la última respuesta y la enseña sin conexión.
COPIED = (
    "/api/status", "/api/session", "/api/stats/day", "/api/stats/week", "/api/stats/extra", "/api/schedules", "/api/config",
    "/api/settings", "/api/unclassified", "/api/prefs", "/api/tasks/hours",
)
# Lo que el móvil puede haber pedido sin conexión. Se repite aquí tal cual, con el coste de siempre.
REPEATED = ("/api/classify", "/api/classify/many", "/api/block/add", "/api/prefs")
SURRENDERS = 5  # cuántas veces seguidas puede subir el precio de rendirse sin ordenador (a la quinta ya está en el tope)
_PACKAGE = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+")
_NOTE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")


class PhoneError(ValueError):
    """El móvil ha mandado algo que no se entiende."""


def _list(body: Json, key: str, limit: int) -> list[Any]:
    value = body.get(key) or []
    if not isinstance(value, list) or len(value) > limit:
        raise PhoneError(f"«{key}» debería ser una lista de {limit} como mucho")
    return value


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PhoneError("hay una hora que no es un número")
    return float(value)


def _package(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 255 or not _PACKAGE.fullmatch(value):
        raise PhoneError("hay una app con un nombre imposible")
    return value


def _pairs(rows: list[Any], size: int) -> list[Any]:
    if any(not isinstance(row, list) or len(row) != size for row in rows):
        raise PhoneError(f"se esperaban listas de {size}")
    return rows


def _stamp(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


class PhoneLink:
    def __init__(self, daemon: Daemon) -> None:
        self.daemon = daemon
        self._lock = threading.Lock()  # un envío repetido a la vez que el primero no cuenta dos veces
        self._repeated: deque[Any] = deque(maxlen=500)  # lo pedido sin conexión que ya se ha hecho
        self._know(None)

    def load(self, store: Store) -> None:
        self._know(store.prefs().get(PREF))

    def label(self, app: str) -> str | None:
        """«Instagram (móvil)», si es una app del móvil."""
        return self._labels.get(app)

    def _know(self, known: Json | None) -> None:
        # También en minúsculas, que es como quedan en config.yaml. Pero com.anthropic.Claude es la del ordenador.
        names = (known or {}).get("apps", {})
        self._labels = {key: f"{name} (móvil)" for pkg, name in names.items() for key in (pkg.lower(), pkg)}
        self._known = known

    def status(self) -> Json | None:
        """Para el panel: si el móvil da señales y si le falta algún permiso para bloquear."""
        known = self._known
        if known is None:
            return None
        now = self.daemon.clock.time()
        quiet = now - known["seen"] > SILENT_AFTER and now - self.daemon._started_wall > 3600
        return {"name": known["name"], "seen": known["seen"], "silent": quiet, "lost": known["lost"]}

    # -- lo que manda el móvil -------------------------------------------------------
    def sync(self, body: Json) -> tuple[int, Json]:
        now = self.daemon.clock.time()
        try:
            shift = now - _number(body.get("now"))
            shift = shift if abs(shift) > CLOCK_SLACK else 0.0
            apps = {_package(pkg): " ".join(str(name).split())[:60] or pkg for pkg, name in _pairs(_list(body, "apps", 1000), 2)}
            usage = [(_number(a) + shift, _number(b) + shift, _package(pkg)) for a, b, pkg in _pairs(_list(body, "usage", 20000), 3)]
            notes = [self._note(raw) for raw in _list(body, "notes", 200)]
            lost = [str(what)[:20] for what in _list(body, "lost", 10)]
            diary = body.get("diary") or {}
            if not isinstance(diary, dict):
                raise PhoneError("«diary» debería ser un objeto")
            posts = [p for p in _list(diary, "posts", 1000) if isinstance(p, dict)]
            docs, sessions = _list(diary, "docs", 20000), _list(diary, "sessions", 1000)
            # El panel del móvil ya va con la hora de aquí, si la suya estaba mal.
            behind = now - _number(diary.get("now", now))
            behind = behind if abs(behind) > CLOCK_SLACK else 0.0
            held = body.get("copy") or {}
            if not isinstance(held, dict):
                raise PhoneError("«copy» debería ser un objeto")
        except PhoneError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._lock, self.daemon.api_store() as store:
            self._know({"name": str(body.get("name") or "móvil")[:40], "seen": now, "apps": apps, "lost": lost})
            store.set_prefs({PREF: self._known}, now)
            # En su orden: lo que usaste antes de cambiarle la etiqueta a una app cuenta como lo que era.
            said: list[str] = []
            since = now - DAYS_BACK
            for post in posts:
                if post.get("id") in self._repeated:
                    continue  # la respuesta de la otra vez no le llegó
                self._repeated.append(post.get("id"))
                with contextlib.suppress(PhoneError):
                    at = min(now, max(since, _number(post.get("at")) + behind))
                    self._use(store, usage, since, at)
                    since = at
                self._try(store, said, post, lambda p=post: self._repeat(p, said))
            self._use(store, usage, since, now)
            changes: list[Any] = []
            for raw in docs:
                self._try(store, said, raw, lambda r=raw: changes.append(self._change(r)))
            if changes:
                self._try(store, said, docs, lambda: said.extend(self.daemon.tasks.join(store, changes)))
            for raw in sessions:
                self._try(store, said, raw, lambda r=raw: self._session(store, r, behind, now))
            for note in notes:
                self.daemon.tasks.capture(store, note)
            config = self.daemon.config
            answer = {"ok": True, "notes": [note["id"] for note in notes], **self._rules(store, config, apps, now), "today": self.daemon.tasks.pending(store, now)}
            if "diary" in body:  # la app de antes de la 1.5.0 no sabe qué hacer con esto
                answer |= {"said": said, **self._copy(store, config, body.get("have"), held)}
                for window in answer["windows"]:
                    del window["apps"]  # le basta con el perfil
            return 200, answer

    # -- lo que hizo sin conexión --------------------------------------------------------
    def _try(self, store: Store, said: list[str], raw: Any, do: Callable[[], None]) -> None:
        """Una cosa que no se entiende no deja al móvil sin sincronizar para siempre: se apunta entera y se sigue."""
        try:
            do()
        except Exception:  # noqa: BLE001
            log.exception("No se ha podido juntar algo del móvil")
            store.log_event(self.daemon.clock.time(), "movil_sin_juntar", {"que": raw})
            said.append("Algo de lo que hiciste en el móvil no se ha podido juntar. No se ha perdido: está en el registro del ordenador.")

    def _use(self, store: Store, usage: list[tuple[float, float, str]], since: float, until: float) -> None:
        with self.daemon._lock:
            classifier = self.daemon.classifier
        for start, end, pkg in usage:
            if start < until and end > since:
                self._save(store, max(start, since), min(end, until), classifier.classify(WindowInfo(app_id=pkg)))

    def _repeat(self, post: Json, said: list[str]) -> None:
        path, body = post.get("path"), post.get("body")
        if path not in REPEATED or not isinstance(body, dict):
            raise PhoneError(f"eso no se puede pedir sin conexión: {path}")
        answer = ROUTES["POST", str(path)](self.daemon, body)[1]
        if not answer.get("ok") or answer.get("pending") or answer.get("quarantine"):
            said.append(str(answer.get("message") or answer.get("error")))

    @staticmethod
    def _change(raw: Any) -> tuple[str, str, Json | None, Json | None]:
        store, doc_id, mine, base = raw
        if store not in DOC_STORES or not isinstance(doc_id, str) or not 0 < len(doc_id) <= 200:
            raise PhoneError("un documento sin identificador")
        for doc in (mine, base):
            if doc is not None and (not isinstance(doc, dict) or doc.get("id") != doc_id):
                raise PhoneError("un documento que no es el que dice")
        return store, doc_id, mine, base

    def _session(self, store: Store, raw: Any, shift: float, now: float) -> None:
        session, pauses = reunite.session(raw, self.daemon.config, shift)
        self.daemon.adopt_session(session, pauses, store)
        if raw.get("challenged"):  # rendirse allí también encarece el siguiente desafío
            store.log_challenge(now, self.daemon._day_of(session.ended_at or now), "movil", {"kind": "session_stop"}, session.challenge, None, "passed", session.name)

    # -- la copia para seguir solo ---------------------------------------------------------
    def _copy(self, store: Store, config: Config, have: Any, held: Json) -> Json:
        """`have`: la revisión de sus tareas; `held`: de qué copia tiene ya cada cosa. Solo viaja lo que ha cambiado."""
        server = self.daemon.server
        out: Json = {"panel": panelzip.stamp(server.panel_dir) if server is not None and server.panel_dir is not None else ""}
        rev = store.docs_rev()  # antes que los datos, como en tasks.info
        if have != rev:
            out["tasks"] = {"rev": rev, "data": store.docs()}
        out["copy"] = copies = {}
        for path in COPIED:
            answer = ROUTES["GET", path](self.daemon, {"limit": "40"})[1]
            which = _stamp(answer)
            if held.get(path) != which:
                copies[path] = {"which": which, "answer": answer}
        with self.daemon._lock:
            session = self.daemon._session
        challenge = config.challenge((session.challenge if session is not None else None) or config.sessions.challenge or config.friction.config_challenge)
        passed = store.challenges_passed(self.daemon.today())
        which = _stamp([str(challenge), passed, config.friction.escalate])
        if held.get("surrender") != which:
            copies["surrender"] = {"which": which, "answer": self._surrender(config, challenge, passed)}
        return out

    def _surrender(self, config: Config, challenge: ChallengeDef | None, passed: int) -> list[list[Json]]:
        """Los desafíos para rendirse en una sesión sin el ordenador, cada vez más caros. Con las respuestas."""
        if challenge is None:
            return []
        return [
            [
                {**step.public(), "answers": list(step.answers), "min_s": step.min_seconds}
                for step in build_steps(challenge, config, escalation_factor(passed + more, config.friction.escalate), random.Random(), self.daemon.texts())
            ]
            for more in range(SURRENDERS)
        ]

    @staticmethod
    def _note(raw: Any) -> Json:
        if not isinstance(raw, dict) or not _NOTE_ID.fullmatch(str(raw.get("id") or "")):
            raise PhoneError("hay una nota sin identificador")
        at = _number(raw.get("at"))
        return {"id": raw["id"], "title": " ".join(str(raw.get("text") or "").split())[:2000], "at": at}

    def _save(self, store: Store, start: float, end: float, activity: Activity) -> None:
        tz, day_start = self.daemon._tz, self.daemon.config.general.day_starts_at
        while start < end:
            until = min(end, next_day_boundary(start, tz, day_start))
            store.save_phone_use(start, until, day_key(start, tz, day_start), activity)
            start = until

    # -- lo que recibe -----------------------------------------------------------------
    def _rules(self, store: Store, config: Config, apps: dict[str, str], now: float) -> Json:
        daemon = self.daemon
        with daemon._lock:
            schedules, session, tz = list(daemon._schedules), daemon._session, daemon._tz
        classifier = config.classifier()
        what = {pkg: classifier.classify(WindowInfo(app_id=pkg)) for pkg in apps}
        spans: list[tuple[str, str, float, float]] = []  # (etiqueta, perfil, desde, hasta)
        if session is not None:
            paused = session.pause_started is not None and not session.pause_auto
            start = max(now, session.pause_until or now) if paused else session.started_at
            # Un cronómetro no tiene hora de acabar: se manda su tope, que no se quede bloqueado para siempre.
            spans.append((f"tu sesión «{session.name}»", session.profile, start, session.natural_end(max(now, start))))
        for schedule in schedules:
            spans += [(f"el horario «{schedule.name}»", schedule.profile, *span) for span in schedule.coming(now, tz, DAYS_AHEAD)]
        windows = []
        for label, profile_name, start, end in sorted(spans, key=lambda s: s[2]):
            profile = config.profile(profile_name)
            if profile is not None:
                blocked = [pkg for pkg, a in what.items() if blocks_app(profile, a) or (profile.budget_zero and a.category is Category.DISTRACTING)]
                windows.append({"label": label, "start": start, "end": end, "apps": blocked, "profile": profile_name})
        day, rules = daemon._day_of(now), config.budget
        budget = budget_rules.compute(rules, day, daemon._day_totals_live(store, day)).as_json()
        return {
            "now": now,
            "apps": {pkg: a.category.value for pkg, a in what.items()},
            "forbidden": {
                pkg: "está en tu lista prohibida" if a.rule == BLOCKED_RULE else f"lo prohíbe la regla «{a.rule}»"
                for pkg, a in what.items()
                if a.category is Category.BLOCKED
            },
            "windows": windows,
            # Para lo que empieces o clasifiques en el móvil sin conexión.
            "profiles": {
                p.name: {
                    "apps": [pkg for pkg, a in what.items() if blocks_app(replace(p, block_categories=(), only_productive=False), a)],
                    "categories": sorted({c.value for c in p.block_categories} | ({"distracting"} if p.budget_zero else set())),
                    "only_productive": p.only_productive,
                }
                for p in config.profiles
            },
            "unruled": [pkg for pkg, a in what.items() if a.rule == DEFAULT_RULE],
            "budget": {
                **budget,
                "daily_s": rules.daily_minutes * 60,
                "earn_every_s": rules.earn_every_productive_minutes * 60,
                "max_earned_s": rules.max_earned_minutes * 60,
                "ends": next_day_boundary(now, tz, config.general.day_starts_at),
                "block": rules.when_exhausted.block,
            },
            "session": session.public(now) if session is not None else None,
            "phrases": daemon._prefs()["phrases"] or list(QUOTES),
        }
