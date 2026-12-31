"""El menú de Ajustes: los valores de config.yaml que se cambian con un formulario.

Cada ajuste dice dónde vive en config.yaml, cómo se llama en español, de qué tipo
es y sus límites. Para guardarlo se edita el TEXTO del archivo (no se reescribe el
YAML entero), así que los comentarios y el orden se quedan como estaban; después
se comprueba leyéndolo que solo ha cambiado lo que se pedía.

Lo que relaja (subir minutos de ocio, pausas más largas…) no se aplica al
guardarlo: queda pendiente hasta superar el desafío, igual que al editar el
archivo a mano.
"""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from typing import Any

import yaml

from .config import RIGIDITIES, SESSION_MODES, Config


class SettingsError(ValueError):
    """Un ajuste que no se puede guardar; el mensaje dice por qué."""


@dataclass(frozen=True)
class Setting:
    path: tuple[str, ...]
    label: str
    group: str
    kind: str  # number | bool | choice
    help: str = ""
    minimum: float = 0
    maximum: float = 1440
    integer: bool = False
    choices: tuple[str, ...] = ()
    choices_from: str = ""  # «profiles» o «challenges»: las opciones salen de config.yaml

    @property
    def key(self) -> str:
        return ".".join(self.path)


GROUPS = ("Ocio", "Inactividad", "Sesiones", "Pomodoro", "Fricción", "Bloqueo", "Parar la vigilancia")

SETTINGS: tuple[Setting, ...] = (
    Setting(("budget", "daily_minutes"), "Minutos de ocio al empezar el día", "Ocio", "number",
            "Con 0, la distracción está bloqueada hasta que te la ganes. Subirlo relaja."),
    Setting(("budget", "earn_every_productive_minutes"), "Minutos productivos por cada minuto de ocio", "Ocio", "number",
            "0 = no se gana ocio trabajando. Bajarlo relaja.", maximum=600),
    Setting(("budget", "max_earned_minutes"), "Máximo de ocio ganado al día", "Ocio", "number", "Subirlo relaja."),
    Setting(("budget", "when_exhausted", "block"), "Bloquear la distracción al acabarse el ocio", "Ocio", "bool",
            "Quitarlo relaja."),
    Setting(("budget", "when_exhausted", "persistent_notice"), "El aviso del 100 % se queda en pantalla", "Ocio", "bool"),
    Setting(("budget", "when_exhausted", "lock_screen"), "Bloquear la pantalla si insistes en una distracción", "Ocio",
            "bool", "Ponerlo es gratis; quitarlo relaja."),
    Setting(("general", "idle_minutes"), "Minutos sin tocar nada para contar como inactivo", "Inactividad", "number",
            "Lo inactivo no cuenta como uso. Cambiarlo relaja (en un sentido u otro se puede hacer trampa).",
            minimum=1, maximum=60),
    Setting(("sessions", "idle_alert_minutes"), "Aviso «¿Sigues ahí?» en una sesión tras", "Inactividad", "number",
            "Minutos sin tocar el ordenador. 0 = nunca.", maximum=120),
    Setting(("sessions", "idle_pause_minutes"), "Congelar la sesión si te vas tras", "Inactividad", "number",
            "Minutos sin tocar el ordenador; sigue sola al volver. 0 = nunca. Subirlo o quitarlo relaja.", maximum=240),
    Setting(("sessions", "default_mode"), "Modo por defecto", "Sesiones", "choice", choices=SESSION_MODES),
    Setting(("sessions", "default_minutes"), "Minutos del temporizador", "Sesiones", "number", minimum=1, maximum=720),
    Setting(("sessions", "default_profile"), "Perfil por defecto", "Sesiones", "choice", choices_from="profiles"),
    Setting(("sessions", "default_rigidity"), "Rigidez por defecto", "Sesiones", "choice", choices=RIGIDITIES),
    Setting(("sessions", "delay_minutes"), "Espera para rendirse (rigidez delay)", "Sesiones", "number",
            "Bajarlo relaja.", minimum=0.5, maximum=240),
    Setting(("sessions", "stopwatch_min_minutes"), "Mínimo del cronómetro", "Sesiones", "number",
            "Antes no se puede terminar; después, terminar es gratis. Bajarlo relaja.", maximum=720),
    Setting(("sessions", "max_pauses"), "Pausas por sesión", "Sesiones", "number", "Subirlo relaja.", maximum=20,
            integer=True),
    Setting(("sessions", "max_pause_minutes"), "Minutos de cada pausa", "Sesiones", "number", "Subirlo relaja.",
            minimum=1, maximum=120),
    Setting(("sessions", "pomodoro", "work_minutes"), "Minutos de cada pomodoro", "Pomodoro", "number",
            minimum=1, maximum=240),
    Setting(("sessions", "pomodoro", "short_break_minutes"), "Descanso corto", "Pomodoro", "number",
            minimum=1, maximum=120),
    Setting(("sessions", "pomodoro", "long_break_minutes"), "Descanso largo", "Pomodoro", "number",
            minimum=1, maximum=120),
    Setting(("sessions", "pomodoro", "long_break_every"), "Descanso largo cada (pomodoros)", "Pomodoro", "number",
            minimum=1, maximum=20, integer=True),
    Setting(("sessions", "pomodoro", "cycles"), "Pomodoros por sesión", "Pomodoro", "number",
            minimum=1, maximum=20, integer=True),
    Setting(("friction", "config"), "Qué cuesta relajar config.yaml", "Fricción", "choice",
            "none gratis · delay esperar · challenge desafío. Bajarla: 3 días de cuarentena.", choices=("none", "delay", "challenge")),
    Setting(("friction", "config_delay_minutes"), "Espera (si es delay)", "Fricción", "number", "Bajarla: 3 días de cuarentena.",
            minimum=0.5, maximum=240),
    Setting(("friction", "config_challenge"), "Desafío (si es challenge)", "Fricción", "choice",
            "Cambiarlo: 3 días de cuarentena.", choices_from="challenges"),
    Setting(("friction", "escalate"), "Cada desafío superado hoy hace el siguiente más difícil", "Fricción", "bool",
            "Quitarlo: 3 días de cuarentena."),
    Setting(("blocking", "app_action"), "Qué hacer con una app bloqueada", "Bloqueo", "choice",
            "minimize la minimiza; close la cierra.", choices=("minimize", "close")),
    Setting(("general", "quit_wait_minutes"), "Espera para parar la vigilancia (focus quit)", "Parar la vigilancia",
            "number", "Bajarla: 3 días de cuarentena.", minimum=1, maximum=240),
)
BY_KEY = {s.key: s for s in SETTINGS}


def read(config: Config, path: tuple[str, ...]) -> Any:
    value: Any = config
    for part in path:
        value = getattr(value, part)
    return value


def options(setting: Setting, config: Config) -> tuple[str, ...]:
    if setting.choices_from == "profiles":
        return tuple(p.name for p in config.profiles)
    if setting.choices_from == "challenges":
        return tuple(c.name for c in config.challenges)
    return setting.choices


def coerce(setting: Setting, raw: Any, config: Config) -> Any:
    """El valor pedido, del tipo bueno y dentro de sus límites (SettingsError si no)."""
    if setting.kind == "bool":
        if isinstance(raw, bool):
            return raw
        raise SettingsError(f"«{setting.label}»: tiene que ser sí o no")
    if setting.kind == "choice":
        if raw not in options(setting, config):
            raise SettingsError(f"«{setting.label}»: elige una de {', '.join(options(setting, config))}")
        return raw
    try:
        number = float(str(raw).replace(",", "."))
    except ValueError as exc:
        raise SettingsError(f"«{setting.label}»: escribe un número") from exc
    if not setting.minimum <= number <= setting.maximum:
        raise SettingsError(f"«{setting.label}»: entre {setting.minimum:g} y {setting.maximum:g}")
    if setting.integer:
        if number != int(number):
            raise SettingsError(f"«{setting.label}»: tiene que ser un número entero")
        return int(number)
    return number


def describe(config: Config) -> list[dict[str, Any]]:
    """Los ajustes, agrupados, con su valor de ahora (para el formulario)."""
    groups: list[dict[str, Any]] = []
    for group in GROUPS:
        items = []
        for s in SETTINGS:
            if s.group != group:
                continue
            value = read(config, s.path)
            items.append(
                {
                    "key": s.key,
                    "label": s.label,
                    "help": s.help,
                    "kind": s.kind,
                    "value": value,
                    "min": s.minimum,
                    "max": s.maximum,
                    "integer": s.integer,
                    "choices": list(options(s, config)),
                }
            )
        groups.append({"name": group, "settings": items})
    return groups


# -- editar el texto de config.yaml ---------------------------------------------------------------------
_PLAIN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def yaml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value == int(value) else repr(value)
    text = str(value)
    if _PLAIN.match(text) and text.lower() not in ("true", "false", "yes", "no", "on", "off", "null", "none"):
        return text
    return json.dumps(text, ensure_ascii=False)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _block_end(lines: list[str], start: int, indent: int) -> int:
    """Primera línea después de `start` con sangría <= `indent` (sin contar huecos ni comentarios)."""
    for i in range(start + 1, len(lines)):
        stripped = lines[i].strip()
        if stripped and not stripped.startswith("#") and _indent(lines[i]) <= indent:
            return i
    return len(lines)


def _find_key(lines: list[str], begin: int, end: int, key: str, indent: int | None) -> int | None:
    pattern = re.compile(rf"^(\s*){re.escape(key)}:(\s|$)")
    for i in range(begin, end):
        match = pattern.match(lines[i])
        if match and (indent is None or len(match.group(1)) == indent):
            return i
    return None


def _split_comment(rest: str) -> tuple[str, str]:
    """«  5  # comentario» → («5», «  # comentario»). Sin comillas con # dentro (no las hay aquí)."""
    if "#" in rest and not re.search(r"['\"]", rest.split("#", 1)[0]):
        value, comment = rest.split("#", 1)
        return value.strip(), "  #" + comment.rstrip()
    return rest.strip(), ""


def _set_in_flow(prefix: str, flow: str, comment: str, path: tuple[str, ...], value: Any) -> str:
    """Cambia un valor dentro de un bloque escrito en una línea: «pomodoro: {work_minutes: 25, …}»."""
    data = yaml.safe_load(flow)
    if not isinstance(data, dict):
        raise SettingsError("no entiendo esa parte de config.yaml")
    node = data
    for part in path[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise SettingsError("no entiendo esa parte de config.yaml")
    node[path[-1]] = value

    def dump(obj: Any) -> str:
        if isinstance(obj, dict):
            return "{" + ", ".join(f"{k}: {dump(v)}" for k, v in obj.items()) + "}"
        if isinstance(obj, list):
            return "[" + ", ".join(dump(v) for v in obj) + "]"
        return yaml_value(obj)

    return f"{prefix}{dump(data)}{comment}\n"


def _child_indent(lines: list[str], begin: int, end: int) -> int | None:
    for i in range(begin, end):
        stripped = lines[i].strip()
        if stripped and not stripped.startswith("#"):
            return _indent(lines[i])
    return None


def _insert(lines: list[str], begin: int, depth: int, path: tuple[str, ...], value: Any, indent: int) -> str:
    """Añade la clave que falta (y las de debajo) al principio de su bloque."""
    new, pad = [], " " * indent
    for j, key in enumerate(path[depth:], start=depth):
        new.append(f"{pad}{key}: {yaml_value(value)}\n" if j == len(path) - 1 else f"{pad}{key}:\n")
        pad += "  "
    if depth == 0:
        gap = "" if not lines or not lines[-1].strip() else "\n"
        return "".join(lines) + gap + "".join(new)
    lines[begin:begin] = new
    return "".join(lines)


def set_value(text: str, path: tuple[str, ...], value: Any) -> str:
    """El mismo YAML con `path` (p. ej. budget.daily_minutes) a `value`, sin tocar lo demás."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    begin, end, parent = 0, len(lines), -2
    for depth, key in enumerate(path):
        want = 0 if depth == 0 else _child_indent(lines, begin, end)
        found = _find_key(lines, begin, end, key, want) if want is not None else None
        if found is None:
            return _insert(lines, begin, depth, path, value, 0 if depth == 0 else (want if want is not None else parent + 2))
        match = re.match(rf"^(\s*{re.escape(key)}:)(.*)$", lines[found].rstrip("\n"))
        assert match is not None
        prefix, rest = match.group(1), match.group(2)
        raw, comment = _split_comment(rest)
        if depth == len(path) - 1:
            lines[found] = f"{prefix} {yaml_value(value)}{comment}\n"
            return "".join(lines)
        if raw.startswith("{"):
            lines[found] = _set_in_flow(prefix + " ", raw, comment, path[depth + 1 :], value)
            return "".join(lines)
        if raw:
            raise SettingsError(f"no entiendo {'.'.join(path[: depth + 1])} en config.yaml")
        parent = _indent(lines[found])
        begin, end = found + 1, _block_end(lines, found, parent)
    raise SettingsError("ajuste vacío")  # pragma: no cover


def replace_path(config: Config, path: tuple[str, ...], value: Any) -> Config:
    """Una copia de `config` con `path` cambiado (para comprobar que no cambió nada más)."""
    if len(path) == 1:
        return dataclasses.replace(config, **{path[0]: value})
    child = getattr(config, path[0])
    return dataclasses.replace(config, **{path[0]: replace_path(child, path[1:], value)})


def same_except(old: Config, new: Config, changed: dict[tuple[str, ...], Any]) -> bool:
    """¿`new` es `old` con exactamente esos cambios?"""
    expected = old
    for path, value in changed.items():
        expected = replace_path(expected, path, value)
    blank = {"text": "", "sha256": "", "warnings": ()}
    return dataclasses.replace(expected, **blank) == dataclasses.replace(new, **blank)
