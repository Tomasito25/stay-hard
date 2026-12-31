"""Lectura y validación de ~/.config/focus/config.yaml.

Los errores se explican en castellano y señalan dónde están, por ejemplo:
    rules[3] («YouTube»): «category» debe ser productive, neutral, distracting o blocked
Si el archivo tiene errores, el demonio sigue con la última configuración válida.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, fields
from datetime import time
from importlib import resources
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .classifier import Classifier, Rule
from .models import RULE_CATEGORIES, Category
from .paths import Paths

KNOWN_SECTIONS = (
    "general", "server", "budget", "blocking", "profiles", "friction", "challenges", "sessions",
    "browsers", "blocked", "rules",
)
_RULE_KEYS = ("name", "category", "app", "domain", "title", "url", "case_sensitive")
_GENERAL_KEYS = (
    "tick_seconds",
    "idle_minutes",
    "day_starts_at",
    "timezone",
    "store_titles",
    "default_category",
    "backend",
    "quit_wait_minutes",
)
_SERVER_KEYS = ("port",)
_BUDGET_KEYS = ("daily_minutes", "earn_every_productive_minutes", "max_earned_minutes", "warn_at", "when_exhausted")
_EXHAUSTED_KEYS = ("block", "persistent_notice", "lock_screen")
_BLOCKING_KEYS = ("app_action",)
_APP_ACTIONS = ("minimize", "close")
_BLOCKED_KEYS = ("apps", "domains")
_PROFILE_KEYS = ("block_categories", "block_domains", "block_apps", "budget_zero", "only_productive")
_FRICTION_KEYS = ("config", "config_delay_minutes", "config_challenge", "escalate")
_SESSIONS_KEYS = (
    "default_mode", "default_minutes", "default_profile", "default_rigidity", "delay_minutes", "challenge",
    "stopwatch_min_minutes", "max_pauses", "max_pause_minutes", "pomodoro", "idle_alert_minutes", "idle_pause_minutes",
)
_POMODORO_KEYS = ("work_minutes", "short_break_minutes", "long_break_minutes", "long_break_every", "cycles")
SESSION_MODES = ("timer", "stopwatch", "pomodoro")
_CHALLENGE_KEYS = {
    "wait": ("type", "minutes"),
    "copy_text": ("type", "words"),
    "math": ("type", "problems", "level"),
    "combo": ("type", "steps"),
}
RIGIDITIES = ("none", "delay", "challenge", "locked")  # de menos a más duro
CONFIG_RIGIDITIES = ("none", "delay", "challenge")
_BACKENDS = ("auto", "gnome", "x11")
_CATEGORY_NAMES = "productive, neutral, distracting o blocked"


class ConfigError(Exception):
    """La configuración tiene errores. `problems` los describe uno a uno."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class GeneralConfig:
    tick_seconds: float = 1.0
    idle_minutes: float = 3.0
    day_starts_at: time = time(0, 0)
    timezone: str = "auto"
    store_titles: bool = False
    default_category: Category = Category.NEUTRAL
    backend: str = "auto"
    quit_wait_minutes: float = 10.0  # espera obligatoria para parar la vigilancia


@dataclass(frozen=True)
class ServerConfig:
    port: int = 47474  # API local en 127.0.0.1 (la usan la extensión de Zen y la orden focus)


@dataclass(frozen=True)
class ExhaustedConfig:
    """Qué pasa cuando se acaba el presupuesto de distracción del día."""

    block: bool = True  # bloquear webs y apps de distracción
    persistent_notice: bool = True  # el aviso del 100 % no se va solo
    lock_screen: bool = False  # bloquear la pantalla si sigues 30 s en una distracción


@dataclass(frozen=True)
class BudgetConfig:
    daily_minutes: float = 0.0  # minutos de ocio (distracción) con los que empieza el día
    earn_every_productive_minutes: float = 10.0  # cada N min productivos, 1 min más (0 = no se gana)
    max_earned_minutes: float = 30.0  # tope de minutos ganados al día
    warn_at: tuple[int, ...] = (50, 80, 100)  # avisos, en % del presupuesto gastado
    when_exhausted: ExhaustedConfig = field(default_factory=ExhaustedConfig)


@dataclass(frozen=True)
class BlockingConfig:
    app_action: str = "minimize"  # minimize | close: qué hacer con una app bloqueada


@dataclass(frozen=True)
class Profile:
    """Qué se bloquea mientras dura un horario (o una sesión de focus, fase 5)."""

    name: str
    block_categories: tuple[Category, ...] = (Category.DISTRACTING,)  # además de la lista prohibida
    block_domains: tuple[str, ...] = ()
    block_apps: tuple[str, ...] = ()
    budget_zero: bool = True  # el presupuesto de distracción pasa a 0
    only_productive: bool = False  # todo lo que no sea productive, bloqueado


@dataclass(frozen=True)
class ChallengeDef:
    """Un desafío: wait (esperar), copy_text (copiar a mano), math (cuentas) o combo (varios seguidos)."""

    name: str
    type: str
    minutes: float = 0.0
    words: int = 0
    problems: int = 0
    level: int = 2
    steps: tuple[str, ...] = ()

    def describe(self) -> str:
        if self.type == "wait":
            return f"esperar {self.minutes:g} min con la ventana abierta"
        if self.type == "copy_text":
            return f"copiar a mano un texto de {self.words} palabras"
        if self.type == "math":
            return f"resolver {self.problems} cuentas (nivel {self.level})"
        return " y luego ".join(self.steps)


@dataclass(frozen=True)
class FrictionConfig:
    """Qué cuesta relajar config.yaml (quitar bloqueos, subir minutos…)."""

    config: str = "challenge"  # none | delay | challenge
    config_delay_minutes: float = 10.0
    config_challenge: str = "texto_y_espera"
    escalate: bool = True  # cada desafío superado hoy, el siguiente más difícil


@dataclass(frozen=True)
class PomodoroConfig:
    work_minutes: float = 25.0
    short_break_minutes: float = 5.0
    long_break_minutes: float = 15.0
    long_break_every: int = 4  # cada cuántos pomodoros toca descanso largo
    cycles: int = 4  # pomodoros por sesión (la sesión acaba tras el último)


@dataclass(frozen=True)
class SessionsConfig:
    """Sesiones de focus (fase 5): valores por defecto de `focus start` y límites de pausas."""

    default_mode: str = "timer"  # timer | stopwatch | pomodoro
    default_minutes: float = 50.0  # duración del temporizador
    default_profile: str = "estudio"
    default_rigidity: str = "challenge"
    delay_minutes: float = 5.0  # espera para parar con rigidez delay
    challenge: str | None = None  # desafío para parar (si no, el de friction.config_challenge)
    stopwatch_min_minutes: float = 25.0  # cronómetro: mínimo antes de poder parar
    max_pauses: int = 2  # pausas por sesión para imprevistos
    max_pause_minutes: float = 10.0
    pomodoro: PomodoroConfig = field(default_factory=PomodoroConfig)
    # Inactividad en una sesión (sin tocar teclado ni ratón, o con la pantalla bloqueada).
    idle_alert_minutes: float = 5.0  # aviso «¿Sigues ahí?» (0 = nunca)
    idle_pause_minutes: float = 10.0  # la sesión se congela sola hasta que vuelvas (0 = nunca)


DEFAULT_PROFILES: tuple[Profile, ...] = (
    Profile("estudio"),
    Profile("solo_productivo", only_productive=True),
)
DEFAULT_CHALLENGES: tuple[ChallengeDef, ...] = (
    ChallengeDef("espera_corta", "wait", minutes=5),
    ChallengeDef("texto", "copy_text", words=60),
    ChallengeDef("cuentas", "math", problems=5, level=2),
    ChallengeDef("texto_y_espera", "combo", steps=("espera_corta", "texto")),
)


@dataclass(frozen=True)
class Config:
    general: GeneralConfig = field(default_factory=GeneralConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    blocking: BlockingConfig = field(default_factory=BlockingConfig)
    profiles: tuple[Profile, ...] = DEFAULT_PROFILES
    friction: FrictionConfig = field(default_factory=FrictionConfig)
    challenges: tuple[ChallengeDef, ...] = DEFAULT_CHALLENGES
    sessions: SessionsConfig = field(default_factory=SessionsConfig)
    browsers: tuple[str, ...] = ()
    blocked_apps: tuple[str, ...] = ()
    blocked_domains: tuple[str, ...] = ()
    rules: tuple[Rule, ...] = ()
    text: str = ""  # el YAML tal cual (se guarda en el registro de cambios)
    sha256: str = ""
    warnings: tuple[str, ...] = ()

    def profile(self, name: str) -> Profile | None:
        return next((p for p in self.profiles if p.name == name), None)

    def challenge(self, name: str) -> ChallengeDef | None:
        return next((c for c in self.challenges if c.name == name), None)

    def classifier(self) -> Classifier:
        return Classifier(
            self.rules,
            blocked_apps=self.blocked_apps,
            blocked_domains=self.blocked_domains,
            browsers=self.browsers,
            default=self.general.default_category,
        )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _Parser:
    def __init__(self) -> None:
        self.problems: list[str] = []
        self.warnings: list[str] = []

    def error(self, where: str, message: str) -> None:
        self.problems.append(f"{where}: {message}")

    def warn(self, where: str, message: str) -> None:
        self.warnings.append(f"{where}: {message}")

    # -- piezas sueltas ---------------------------------------------------
    def mapping(self, value: Any, where: str) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.error(where, "debe ser una sección con claves (clave: valor)")
            return {}
        return value

    def unknown_keys(self, data: dict[str, Any], allowed: tuple[str, ...], where: str) -> None:
        for key in data:
            if key not in allowed:
                self.error(where, f"clave desconocida «{key}» (válidas: {', '.join(allowed)})")

    def str_list(self, value: Any, where: str) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            self.error(where, "debe ser un texto o una lista de textos")
            return ()
        out: list[str] = []
        for i, item in enumerate(value):
            if not isinstance(item, str) or not item.strip():
                self.error(f"{where}[{i}]", "debe ser un texto no vacío")
                continue
            out.append(item.strip().lower())
        return tuple(out)

    def domain_list(self, value: Any, where: str) -> tuple[str, ...]:
        out: list[str] = []
        for i, raw in enumerate(self.str_list(value, where)):
            domain = raw
            if "://" in domain:
                domain = domain.split("://", 1)[1]
            domain = domain.split("/", 1)[0].rstrip(".")
            if domain != raw.rstrip("."):
                self.warn(f"{where}[{i}]", f"«{raw}» no es un dominio; uso «{domain}»")
            if domain.startswith("www."):
                domain = domain[4:]
            if domain:
                out.append(domain)
        return tuple(out)

    def number(self, data: dict[str, Any], key: str, default: float, low: float, high: float, where: str) -> float:
        value = data.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.error(f"{where}.{key}", f"debe ser un número (pone «{value}»)")
            return default
        if not low <= value <= high:
            self.error(f"{where}.{key}", f"debe estar entre {low:g} y {high:g} (pone {value:g})")
            return default
        return float(value)

    def boolean(self, data: dict[str, Any], key: str, default: bool, where: str) -> bool:
        value = data.get(key, default)
        if not isinstance(value, bool):
            self.error(f"{where}.{key}", f"debe ser true o false (pone «{value}»)")
            return default
        return value

    def clock(self, value: Any, where: str) -> time | None:
        # YAML 1.1 lee 04:00 sin comillas como un número en base 60 (240).
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 24 * 60:
            return time(value // 60, value % 60)
        if isinstance(value, str):
            match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)
            if match and int(match[1]) < 24 and int(match[2]) < 60:
                return time(int(match[1]), int(match[2]))
        self.error(where, f"debe ser una hora «HH:MM» entre comillas, p. ej. \"04:00\" (pone «{value}»)")
        return None

    def category(self, value: Any, where: str) -> Category | None:
        try:
            category = Category(value)
        except ValueError:
            category = None
        if category is None or category not in RULE_CATEGORIES:
            self.error(where, f"debe ser {_CATEGORY_NAMES} (pone «{value}»)")
            return None
        return category

    def regex(self, value: Any, where: str, flags: int) -> re.Pattern[str] | None:
        if not isinstance(value, str) or not value:
            self.error(where, "debe ser una expresión regular (texto)")
            return None
        try:
            return re.compile(value, flags)
        except re.error as exc:
            self.error(where, f"expresión regular no válida ({exc})")
            return None

    # -- secciones --------------------------------------------------------
    def general(self, value: Any) -> GeneralConfig:
        where = "general"
        data = self.mapping(value, where)
        self.unknown_keys(data, _GENERAL_KEYS, where)
        base = GeneralConfig()
        day_start = base.day_starts_at
        if "day_starts_at" in data:
            day_start = self.clock(data["day_starts_at"], f"{where}.day_starts_at") or base.day_starts_at
        timezone = data.get("timezone", base.timezone)
        if not isinstance(timezone, str):
            self.error(f"{where}.timezone", "debe ser «auto» o un nombre como «Europe/Madrid»")
            timezone = base.timezone
        elif timezone != "auto":
            try:
                ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, ValueError):
                self.error(f"{where}.timezone", f"zona horaria desconocida «{timezone}»")
                timezone = base.timezone
        default_category = base.default_category
        if "default_category" in data:
            default_category = self.category(data["default_category"], f"{where}.default_category") or default_category
        backend = data.get("backend", base.backend)
        if backend not in _BACKENDS:
            self.error(f"{where}.backend", f"debe ser {', '.join(_BACKENDS)} (pone «{backend}»)")
            backend = base.backend
        return GeneralConfig(
            tick_seconds=self.number(data, "tick_seconds", base.tick_seconds, 0.5, 10, where),
            idle_minutes=self.number(data, "idle_minutes", base.idle_minutes, 0.5, 240, where),
            day_starts_at=day_start,
            timezone=timezone,
            store_titles=self.boolean(data, "store_titles", base.store_titles, where),
            default_category=default_category,
            backend=backend,
            quit_wait_minutes=self.number(data, "quit_wait_minutes", base.quit_wait_minutes, 1, 240, where),
        )

    def server(self, value: Any) -> ServerConfig:
        data = self.mapping(value, "server")
        self.unknown_keys(data, _SERVER_KEYS, "server")
        base = ServerConfig()
        port = data.get("port", base.port)
        if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
            self.error("server.port", f"debe ser un número de puerto entre 1024 y 65535 (pone «{port}»)")
            port = base.port
        return ServerConfig(port=port)

    def budget(self, value: Any) -> BudgetConfig:
        where = "budget"
        data = self.mapping(value, where)
        self.unknown_keys(data, _BUDGET_KEYS, where)
        base = BudgetConfig()
        warn_at = base.warn_at
        if "warn_at" in data:
            raw = data["warn_at"]
            if not isinstance(raw, list) or not raw or not all(
                isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 100 for x in raw
            ):
                self.error(f"{where}.warn_at", "debe ser una lista de porcentajes entre 1 y 100, p. ej. [50, 80, 100]")
            else:
                warn_at = tuple(sorted(set(raw)))
        exhausted_data = self.mapping(data.get("when_exhausted"), f"{where}.when_exhausted")
        self.unknown_keys(exhausted_data, _EXHAUSTED_KEYS, f"{where}.when_exhausted")
        eb = ExhaustedConfig()
        exhausted = ExhaustedConfig(
            block=self.boolean(exhausted_data, "block", eb.block, f"{where}.when_exhausted"),
            persistent_notice=self.boolean(
                exhausted_data, "persistent_notice", eb.persistent_notice, f"{where}.when_exhausted"
            ),
            lock_screen=self.boolean(exhausted_data, "lock_screen", eb.lock_screen, f"{where}.when_exhausted"),
        )
        return BudgetConfig(
            daily_minutes=self.number(data, "daily_minutes", base.daily_minutes, 0, 1440, where),
            earn_every_productive_minutes=self.number(
                data, "earn_every_productive_minutes", base.earn_every_productive_minutes, 0, 600, where
            ),
            max_earned_minutes=self.number(data, "max_earned_minutes", base.max_earned_minutes, 0, 1440, where),
            warn_at=warn_at,
            when_exhausted=exhausted,
        )

    def blocking(self, value: Any) -> BlockingConfig:
        data = self.mapping(value, "blocking")
        self.unknown_keys(data, _BLOCKING_KEYS, "blocking")
        action = data.get("app_action", BlockingConfig().app_action)
        if action not in _APP_ACTIONS:
            self.error("blocking.app_action", f"debe ser minimize o close (pone «{action}»)")
            action = BlockingConfig().app_action
        return BlockingConfig(app_action=action)

    def profiles(self, value: Any) -> tuple[Profile, ...]:
        """Los perfiles del archivo se suman a los de serie (estudio, solo_productivo) o los sustituyen."""
        data = self.mapping(value, "profiles")
        merged = {p.name: p for p in DEFAULT_PROFILES}
        for name, raw in data.items():
            where = f"profiles.{name}"
            item = self.mapping(raw, where)
            self.unknown_keys(item, _PROFILE_KEYS, where)
            base = Profile(str(name))
            categories = base.block_categories
            if "block_categories" in item:
                raw_categories = item["block_categories"]
                if isinstance(raw_categories, str):
                    raw_categories = [raw_categories]
                parsed: list[Category] = []
                for i, value_cat in enumerate(raw_categories if isinstance(raw_categories, list) else [None]):
                    try:
                        category = Category(value_cat)
                    except ValueError:
                        category = None
                    if category not in (Category.NEUTRAL, Category.DISTRACTING, Category.BLOCKED):
                        self.error(f"{where}.block_categories[{i}]", f"debe ser neutral, distracting o blocked (pone «{value_cat}»)")
                    else:
                        parsed.append(category)
                categories = tuple(dict.fromkeys(parsed))
            merged[str(name)] = Profile(
                name=str(name),
                block_categories=categories,
                block_domains=self.domain_list(item.get("block_domains"), f"{where}.block_domains"),
                block_apps=self.str_list(item.get("block_apps"), f"{where}.block_apps"),
                budget_zero=self.boolean(item, "budget_zero", base.budget_zero, where),
                only_productive=self.boolean(item, "only_productive", base.only_productive, where),
            )
        return tuple(merged.values())

    def challenges(self, value: Any) -> tuple[ChallengeDef, ...]:
        """Los desafíos del archivo se suman a los de serie o los sustituyen."""
        data = self.mapping(value, "challenges")
        merged = {c.name: c for c in DEFAULT_CHALLENGES}
        for name, raw in data.items():
            where = f"challenges.{name}"
            item = self.mapping(raw, where)
            kind = item.get("type")
            if kind not in _CHALLENGE_KEYS:
                self.error(f"{where}.type", f"debe ser wait, copy_text, math o combo (pone «{kind}»)")
                continue
            self.unknown_keys(item, _CHALLENGE_KEYS[kind], where)
            if kind == "wait":
                merged[str(name)] = ChallengeDef(str(name), kind, minutes=self.number(item, "minutes", 5, 0.1, 240, where))
            elif kind == "copy_text":
                words = self.number(item, "words", 60, 5, 2000, where)
                merged[str(name)] = ChallengeDef(str(name), kind, words=int(words))
            elif kind == "math":
                problems = self.number(item, "problems", 5, 1, 100, where)
                level = self.number(item, "level", 2, 1, 3, where)
                merged[str(name)] = ChallengeDef(str(name), kind, problems=int(problems), level=int(level))
            else:
                steps = self.str_list(item.get("steps"), f"{where}.steps")
                if not steps:
                    self.error(f"{where}.steps", "un combo necesita al menos un paso")
                merged[str(name)] = ChallengeDef(str(name), kind, steps=tuple(steps))
        # Los pasos de un combo tienen que existir y no pueden ser otros combos.
        for challenge in merged.values():
            for step in challenge.steps:
                target = merged.get(step)
                if target is None:
                    self.error(f"challenges.{challenge.name}.steps", f"no existe el desafío «{step}»")
                elif target.type == "combo":
                    self.error(f"challenges.{challenge.name}.steps", f"«{step}» es otro combo: un combo solo junta desafíos simples")
        return tuple(merged.values())

    def sessions(
        self, value: Any, profiles: tuple[Profile, ...], challenges: tuple[ChallengeDef, ...]
    ) -> SessionsConfig:
        where = "sessions"
        data = self.mapping(value, where)
        self.unknown_keys(data, _SESSIONS_KEYS, where)
        base = SessionsConfig()
        mode = data.get("default_mode", base.default_mode)
        if mode not in SESSION_MODES:
            self.error(f"{where}.default_mode", f"debe ser timer, stopwatch o pomodoro (pone «{mode}»)")
            mode = base.default_mode
        profile = data.get("default_profile", base.default_profile)
        if profile not in {p.name for p in profiles}:
            self.error(f"{where}.default_profile", f"no existe el perfil «{profile}»")
            profile = base.default_profile
        rigidity = data.get("default_rigidity", base.default_rigidity)
        if rigidity not in RIGIDITIES:
            self.error(f"{where}.default_rigidity", f"debe ser {', '.join(RIGIDITIES)} (pone «{rigidity}»)")
            rigidity = base.default_rigidity
        challenge = data.get("challenge", base.challenge)
        if challenge is not None and challenge not in {c.name for c in challenges}:
            self.error(f"{where}.challenge", f"no existe el desafío «{challenge}»")
            challenge = None
        pomodoro_data = self.mapping(data.get("pomodoro"), f"{where}.pomodoro")
        self.unknown_keys(pomodoro_data, _POMODORO_KEYS, f"{where}.pomodoro")
        pb = PomodoroConfig()
        pw = f"{where}.pomodoro"
        pomodoro = PomodoroConfig(
            work_minutes=self.number(pomodoro_data, "work_minutes", pb.work_minutes, 1, 240, pw),
            short_break_minutes=self.number(pomodoro_data, "short_break_minutes", pb.short_break_minutes, 1, 120, pw),
            long_break_minutes=self.number(pomodoro_data, "long_break_minutes", pb.long_break_minutes, 1, 120, pw),
            long_break_every=int(self.number(pomodoro_data, "long_break_every", pb.long_break_every, 1, 20, pw)),
            cycles=int(self.number(pomodoro_data, "cycles", pb.cycles, 1, 20, pw)),
        )
        return SessionsConfig(
            default_mode=mode,
            default_minutes=self.number(data, "default_minutes", base.default_minutes, 1, 720, where),
            default_profile=profile,
            default_rigidity=rigidity,
            delay_minutes=self.number(data, "delay_minutes", base.delay_minutes, 0.5, 240, where),
            challenge=challenge,
            stopwatch_min_minutes=self.number(data, "stopwatch_min_minutes", base.stopwatch_min_minutes, 0, 720, where),
            max_pauses=int(self.number(data, "max_pauses", base.max_pauses, 0, 20, where)),
            max_pause_minutes=self.number(data, "max_pause_minutes", base.max_pause_minutes, 1, 120, where),
            idle_alert_minutes=self.number(data, "idle_alert_minutes", base.idle_alert_minutes, 0, 120, where),
            idle_pause_minutes=self.number(data, "idle_pause_minutes", base.idle_pause_minutes, 0, 240, where),
            pomodoro=pomodoro,
        )

    def friction(self, value: Any, challenges: tuple[ChallengeDef, ...]) -> FrictionConfig:
        data = self.mapping(value, "friction")
        self.unknown_keys(data, _FRICTION_KEYS, "friction")
        base = FrictionConfig()
        level = data.get("config", base.config)
        if level not in CONFIG_RIGIDITIES:
            self.error("friction.config", f"debe ser none, delay o challenge (pone «{level}»)")
            level = base.config
        challenge = data.get("config_challenge", base.config_challenge)
        if not isinstance(challenge, str) or challenge not in {c.name for c in challenges}:
            self.error("friction.config_challenge", f"no existe el desafío «{challenge}»")
            challenge = base.config_challenge
        return FrictionConfig(
            config=level,
            config_delay_minutes=self.number(data, "config_delay_minutes", base.config_delay_minutes, 0.5, 240, "friction"),
            config_challenge=challenge,
            escalate=self.boolean(data, "escalate", base.escalate, "friction"),
        )

    def blocked(self, value: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
        data = self.mapping(value, "blocked")
        self.unknown_keys(data, _BLOCKED_KEYS, "blocked")
        return self.str_list(data.get("apps"), "blocked.apps"), self.domain_list(data.get("domains"), "blocked.domains")

    def rules(self, value: Any) -> tuple[Rule, ...]:
        if value is None:
            return ()
        if not isinstance(value, list):
            self.error("rules", "debe ser una lista de reglas (cada una empieza con «- »)")
            return ()
        out: list[Rule] = []
        for i, item in enumerate(value):
            where = f"rules[{i}]"
            if not isinstance(item, dict):
                self.error(where, "cada regla debe tener claves (name, category, app, domain, title, url)")
                continue
            name = item.get("name")
            if name is not None and not isinstance(name, str):
                self.error(f"{where}.name", "debe ser un texto")
                name = None
            name = name or f"regla {i + 1}"
            where = f"rules[{i}] («{name}»)"
            self.unknown_keys(item, _RULE_KEYS, where)
            category = self.category(item.get("category"), f"{where}.category")
            case_sensitive = item.get("case_sensitive", False)
            if not isinstance(case_sensitive, bool):
                self.error(f"{where}.case_sensitive", "debe ser true o false")
                case_sensitive = False
            flags = 0 if case_sensitive else re.IGNORECASE
            apps = self.str_list(item.get("app"), f"{where}.app")
            domains = self.domain_list(item.get("domain"), f"{where}.domain")
            title = self.regex(item["title"], f"{where}.title", flags) if "title" in item else None
            url = self.regex(item["url"], f"{where}.url", flags) if "url" in item else None
            if not (apps or domains or "title" in item or "url" in item):
                self.error(where, "necesita al menos una condición: app, domain, title o url")
                continue
            if category is not None:
                out.append(Rule(name, category, apps, domains, title, url))
        return tuple(out)


def parse_config(text: str) -> Config:
    """Convierte el texto YAML en una Config válida o lanza ConfigError."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError([f"el YAML no se puede leer (¿sangría o comillas?): {exc}"]) from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(["el archivo debe tener secciones (general:, browsers:, blocked:, rules:)"])
    parser = _Parser()
    for key in data:
        if key not in KNOWN_SECTIONS:
            parser.warn(str(key), "sección desconocida; se ignora")
    general = parser.general(data.get("general"))
    server = parser.server(data.get("server"))
    budget = parser.budget(data.get("budget"))
    blocking = parser.blocking(data.get("blocking"))
    profiles = parser.profiles(data.get("profiles"))
    challenges = parser.challenges(data.get("challenges"))
    friction = parser.friction(data.get("friction"), challenges)
    sessions = parser.sessions(data.get("sessions"), profiles, challenges)
    browsers = parser.str_list(data.get("browsers"), "browsers")
    blocked_apps, blocked_domains = parser.blocked(data.get("blocked"))
    rules = parser.rules(data.get("rules"))
    if parser.problems:
        raise ConfigError(parser.problems)
    return Config(
        general=general,
        server=server,
        budget=budget,
        blocking=blocking,
        profiles=profiles,
        friction=friction,
        challenges=challenges,
        sessions=sessions,
        browsers=browsers,
        blocked_apps=blocked_apps,
        blocked_domains=blocked_domains,
        rules=rules,
        text=text,
        sha256=sha256_text(text),
        warnings=tuple(parser.warnings),
    )


def load_config(path: Path) -> Config:
    return parse_config(path.read_text(encoding="utf-8"))


def example_config_text() -> str:
    return resources.files("focus").joinpath("data/config.example.yaml").read_text(encoding="utf-8")


def ensure_config_file(paths: Paths) -> bool:
    """Crea ~/.config/focus/config.yaml a partir del ejemplo si no existe. True si lo creó."""
    if paths.config_file.exists():
        return False
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text(example_config_text(), encoding="utf-8")
    paths.config_file.chmod(0o600)
    return True


class ConfigWatcher:
    """Avisa cuando el archivo cambia (fecha, tamaño o inodo), sin leerlo cada vez."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._signature: tuple[int, int, int] | None = self._read_signature()

    def _read_signature(self) -> tuple[int, int, int] | None:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def changed(self) -> bool:
        signature = self._read_signature()
        if signature != self._signature:
            self._signature = signature
            return True
        return False


def describe_changes(old: Config, new: Config) -> str:
    """Resumen legible de qué cambió entre dos configuraciones."""
    changes: list[str] = []
    for section in ("general", "server", "budget", "blocking"):
        _diff_fields(section, getattr(old, section), getattr(new, section), changes)
    for label, before_list, after_list in (
        ("browsers", old.browsers, new.browsers),
        ("blocked.apps", old.blocked_apps, new.blocked_apps),
        ("blocked.domains", old.blocked_domains, new.blocked_domains),
    ):
        added = [x for x in after_list if x not in before_list]
        removed = [x for x in before_list if x not in after_list]
        if added:
            changes.append(f"{label}: añade {', '.join(added)}")
        if removed:
            changes.append(f"{label}: quita {', '.join(removed)}")
    old_rules = {r.name: r for r in old.rules}
    new_rules = {r.name: r for r in new.rules}
    added_rules = [n for n in new_rules if n not in old_rules]
    removed_rules = [n for n in old_rules if n not in new_rules]
    edited_rules = [n for n in new_rules if n in old_rules and new_rules[n] != old_rules[n]]
    if added_rules:
        changes.append(f"reglas nuevas: {', '.join(added_rules)}")
    if removed_rules:
        changes.append(f"reglas quitadas: {', '.join(removed_rules)}")
    if edited_rules:
        changes.append(f"reglas cambiadas: {', '.join(edited_rules)}")
    common_old = [r.name for r in old.rules if r.name in new_rules]
    common_new = [r.name for r in new.rules if r.name in old_rules]
    if common_old != common_new:
        changes.append("cambia el orden de las reglas")
    return "; ".join(changes) if changes else "sin cambios efectivos (comentarios o formato)"


def _diff_fields(prefix: str, old: Any, new: Any, changes: list[str]) -> None:
    for f in fields(old):
        before, after = getattr(old, f.name), getattr(new, f.name)
        if before == after:
            continue
        if hasattr(before, "__dataclass_fields__"):
            _diff_fields(f"{prefix}.{f.name}", before, after, changes)
        else:
            changes.append(f"{prefix}.{f.name}: {_show(before)} → {_show(after)}")


def _show(value: Any) -> str:
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, tuple):
        return "[" + ", ".join(str(v) for v in value) + "]"
    return str(value)
