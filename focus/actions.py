"""Acciones con fricción: crear, cambiar, borrar o saltarse horarios, aplicar
cambios de config.yaml que relajan y practicar desafíos.

Cómo va (lo usa la orden `focus` a través de la API local):
  1. start(acción): el vigilante decide qué cuesta. Gratis → se hace ya.
     Imposible (horario locked activo) → se rechaza con el motivo. Si no,
     empieza una sesión con los pasos del desafío.
  2. step(respuesta): por cada paso (esperar, copiar, cuentas) la ventana
     manda la respuesta o, si es una espera, un «sigo aquí» cada segundo.
     Si deja de llegar más de 20 s en una espera, se considera que cerraste
     la ventana y hay que empezar de nuevo.
  3. Al superar el último paso, se hace la acción. Todo queda en challenge_log.
"""

from __future__ import annotations

import random
import secrets
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .challenges import QUARANTINE_CHALLENGE, Step, build_steps, check_math, check_text, escalation_factor, quarantine_steps
from .config import ChallengeDef

if TYPE_CHECKING:
    from .daemon import Daemon

Json = dict[str, Any]

HEARTBEAT_LIMIT = 20.0  # una espera sin «sigo aquí» durante más de esto se da por abandonada
IDLE_LIMIT = 300.0  # cualquier otro paso sin respuesta durante 5 min caduca
MAX_TRIES = 3  # intentos por paso de copiar o de cuentas


class ActionError(Exception):
    """La acción no se puede hacer tal como se pide; el mensaje dice por qué."""


@dataclass(frozen=True)
class Requirement:
    kind: str  # free | refused | wait | challenge
    description: str  # qué se va a hacer, para enseñarlo
    reason: str = ""  # si refused, por qué
    seconds: float = 0.0  # si wait
    challenge: str | None = None  # si challenge
    hard: bool = False  # el desafío fijo de la cuarentena (no el de config.yaml)


@dataclass
class Session:
    id: str
    action: Json
    description: str
    challenge: str
    factor: float
    steps: list[Step]
    index: int = 0
    step_started: float = 0.0
    last_seen: float = 0.0
    tries: int = 0
    practice: bool = False
    extra: Json = field(default_factory=dict)

    def public(self) -> Json:
        step = self.steps[self.index]
        return {
            "id": self.id,
            "description": self.description,
            "challenge": self.challenge,
            "factor": round(self.factor, 2),
            "step": {**step.public(), "number": self.index + 1, "total": len(self.steps)},
        }


class ActionRunner:
    def __init__(self, daemon: Daemon) -> None:
        self.daemon = daemon
        self.session: Session | None = None
        self.lock = threading.Lock()
        self.rng = random.Random()

    # -- registro ------------------------------------------------------------------
    def _log(self, session_id: str, action: Json, challenge: str | None, factor: float | None, result: str, detail: str | None = None) -> None:
        with self.daemon.api_store() as store:
            store.log_challenge(
                self.daemon.clock.time(), self.daemon.today(), session_id, action, challenge, factor, result, detail
            )

    # -- empezar -----------------------------------------------------------------------
    def start(self, action: Json) -> Json:
        try:
            requirement = self.daemon.requirement_for(action)
        except ActionError as exc:
            return {"ok": False, "error": str(exc)}
        session_id = secrets.token_hex(6)
        if requirement.kind == "refused":
            self._log(session_id, action, None, None, "refused", requirement.reason)
            return {"ok": False, "refused": True, "error": requirement.reason}
        if requirement.kind == "free":
            try:
                message = self.daemon.execute_action(action)
            except ActionError as exc:
                return {"ok": False, "error": str(exc)}
            if action.get("kind") not in ("schedule_add", "session_start", "session_extend"):
                self._log(session_id, action, None, None, "free", requirement.description)
            return {"ok": True, "done": True, "message": message}

        config = self.daemon.config
        practice = action.get("kind") == "practice"
        if requirement.kind == "wait":
            definition = ChallengeDef("espera", "wait", minutes=requirement.seconds / 60)
            factor = 1.0
        elif requirement.hard:
            definition = QUARANTINE_CHALLENGE
            with self.daemon.api_store() as store:
                passed = store.challenges_passed(self.daemon.today())
            factor = escalation_factor(passed, config.friction.escalate)
        else:
            found = config.challenge(requirement.challenge or "")
            if found is None:
                return {"ok": False, "error": f"no existe el desafío «{requirement.challenge}»"}
            definition = found
            with self.daemon.api_store() as store:
                passed = store.challenges_passed(self.daemon.today())
            factor = 1.0 if practice else escalation_factor(passed, config.friction.escalate)
        if requirement.hard:
            steps = quarantine_steps(config, factor, self.rng, self.daemon.texts())
        else:
            steps = build_steps(definition, config, factor, self.rng, self.daemon.texts())
        if not steps:
            return {"ok": False, "error": f"el desafío «{definition.name}» no tiene pasos"}
        now = self.daemon.clock.monotonic()
        session = Session(
            id=session_id,
            action=action,
            description=requirement.description,
            challenge=definition.name if requirement.kind == "challenge" else f"espera de {requirement.seconds / 60:g} min",
            factor=factor,
            steps=steps,
            step_started=now,
            last_seen=now,
            practice=practice,
        )
        with self.lock:
            if self.session is not None:
                self._log(self.session.id, self.session.action, self.session.challenge, self.session.factor, "cancelled", "empezó otra")
            self.session = session
        self._log(session.id, action, session.challenge, factor, "started", requirement.description)
        if not practice:
            self.daemon.notice_friction(requirement.description)
        return {"ok": True, "session": session.public()}

    # -- avanzar -----------------------------------------------------------------------
    def step(self, data: Json) -> Json:
        now = self.daemon.clock.monotonic()
        with self.lock:
            session = self.session
            if session is None or data.get("id") != session.id:
                return {"ok": False, "error": "no hay ningún desafío en curso con ese número: empieza otra vez"}
            step = session.steps[session.index]
            limit = HEARTBEAT_LIMIT if step.kind == "wait" else IDLE_LIMIT
            if now - session.last_seen > limit:
                self.session = None
                expired = session
            else:
                expired = None
                session.last_seen = now
        if expired is not None:
            why = "dejaste de estar en la ventana durante la espera" if step.kind == "wait" else "pasó demasiado tiempo"
            self._log(expired.id, expired.action, expired.challenge, expired.factor, "failed", why)
            return {"ok": False, "failed": True, "error": f"desafío perdido: {why}. Empieza otra vez."}

        elapsed = now - session.step_started
        if step.kind == "wait":
            left = step.seconds - elapsed
            if left > 0:
                return {"ok": True, "wait_s": round(left, 1)}
            return self._advance(session, now)

        if elapsed < step.min_seconds:
            if step.kind == "copy_text":
                ok, message = False, "demasiado rápido: eso es pegar, no escribir"
            else:
                ok, message = False, "demasiado rápido: nadie resuelve las cuentas tan deprisa"
        elif step.kind == "copy_text":
            ok, message = check_text(step.text, str(data.get("answer") or ""))
        else:
            answers = data.get("answer")
            ok, message = check_math(step.answers, answers if isinstance(answers, list) else [])
        if ok:
            return self._advance(session, now)
        with self.lock:
            session.tries += 1
            tries = session.tries
            if tries >= MAX_TRIES:
                self.session = None
        if tries >= MAX_TRIES:
            self._log(session.id, session.action, session.challenge, session.factor, "failed", message)
            return {"ok": False, "failed": True, "error": f"{message}. Tres fallos: desafío perdido."}
        self._log(session.id, session.action, session.challenge, session.factor, "failed_try", message)
        return {"ok": False, "retry": True, "error": f"{message}. Te quedan {MAX_TRIES - tries} intentos."}

    def _advance(self, session: Session, now: float) -> Json:
        with self.lock:
            session.index += 1
            session.tries = 0
            session.step_started = now
            finished = session.index >= len(session.steps)
            if finished:
                self.session = None
        if not finished:
            return {"ok": True, "session": session.public()}
        try:
            message = self.daemon.execute_action(session.action)
        except ActionError as exc:
            self._log(session.id, session.action, session.challenge, session.factor, "failed", str(exc))
            return {"ok": False, "failed": True, "error": f"desafío superado, pero la acción no se pudo hacer: {exc}"}
        self._log(session.id, session.action, session.challenge, session.factor, "passed", session.description)
        return {"ok": True, "done": True, "message": message}

    def cancel(self, data: Json) -> Json:
        with self.lock:
            session = self.session
            if session is None or (data.get("id") and data.get("id") != session.id):
                return {"ok": True, "cancelled": False}
            self.session = None
        self._log(session.id, session.action, session.challenge, session.factor, "cancelled", None)
        return {"ok": True, "cancelled": True}
