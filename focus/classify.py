"""Clasificar de un clic: decir si una web o una app es productiva, neutral,
distracción o prohibida, sin tocar config.yaml a mano.

Este módulo solo escribe el cambio en el texto de config.yaml (los comentarios
y el formato se quedan). Lo que cuesta lo decide el vigilante:

  - Algo SIN CLASIFICAR (hoy cae en «por defecto») → productivo, neutral o
    distracción: gratis y al momento. La regla va al FINAL de `rules:`, así
    que no puede pasar por delante de ninguna otra.
  - Más duro que ahora (neutral → distracción, lo que sea → prohibido): gratis.
  - Más suave: neutral → productivo cuesta el desafío de siempre; sacar algo
    de distracción o de la lista prohibida, cuarentena de 3 días y desafío duro.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .blocklist import BlockError, normalize_domain
from .models import Category, TabInfo, WindowInfo

CATEGORY_WORDS = {
    "productive": Category.PRODUCTIVE,
    "productivo": Category.PRODUCTIVE,
    "p": Category.PRODUCTIVE,
    "neutral": Category.NEUTRAL,
    "n": Category.NEUTRAL,
    "distracting": Category.DISTRACTING,
    "distraccion": Category.DISTRACTING,
    "distracción": Category.DISTRACTING,
    "d": Category.DISTRACTING,
    "blocked": Category.BLOCKED,
    "prohibido": Category.BLOCKED,
    "prohibida": Category.BLOCKED,
    "x": Category.BLOCKED,
}
NAMES = {Category.PRODUCTIVE: "productivo", Category.NEUTRAL: "neutral", Category.DISTRACTING: "distracción", Category.BLOCKED: "prohibido"}
STRICTNESS = {Category.PRODUCTIVE: 0, Category.NEUTRAL: 1, Category.DISTRACTING: 2, Category.BLOCKED: 3}

_APP = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,127}$")
_TOP_KEY = re.compile(r"^[A-Za-z_][\w-]*:")


class ClassifyError(ValueError):
    """No se puede clasificar así; el mensaje dice por qué."""


def parse_category(raw: str) -> Category:
    word = raw.strip().lower()
    if word not in CATEGORY_WORDS:
        raise ClassifyError(f"«{raw}» no es una categoría: productivo, neutral, distracción o prohibido")
    return CATEGORY_WORDS[word]


@dataclass(frozen=True)
class Target:
    """Lo que se clasifica: una web (dominio) o una app (su nombre estable)."""

    kind: str  # domain | app
    value: str

    @classmethod
    def make(cls, kind: str, raw: str) -> Target:
        if kind == "domain":
            try:
                return cls("domain", normalize_domain(raw))
            except BlockError as exc:
                raise ClassifyError(str(exc)) from exc
        if kind == "app":
            value = raw.strip().lower().removesuffix(".desktop")
            if not _APP.match(value):
                raise ClassifyError(f"«{raw.strip()}» no parece el nombre de una app (p. ej. org.gnome.Papers)")
            return cls("app", value)
        raise ClassifyError("hay que decir si es una web (domain) o una app (app)")


def probe(target: Target, browser_id: str, window: WindowInfo | None = None) -> tuple[WindowInfo, TabInfo | None]:
    """Una ventana (y pestaña) de prueba para preguntarle al clasificador qué es ahora."""
    if target.kind == "domain":
        return WindowInfo(app_id=browser_id), TabInfo(url=f"https://{target.value}/", domain=target.value)
    return window or WindowInfo(app_id=target.value), None


# -- editar el texto --------------------------------------------------------------------------
def _lines(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def _section(lines: list[str], key: str) -> tuple[int, int] | None:
    """(línea de «key:», fin de la sección) de una sección de arriba del todo, o None."""
    start = next((i for i, line in enumerate(lines) if re.match(rf"^{key}:\s*(#.*)?$", line.rstrip("\n"))), None)
    if start is None:
        return None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and not lines[i].startswith((" ", "\t")):
            end = i
            break
    return start, end


def _quote(value: str) -> str:
    return value if re.match(r"^[a-z0-9][a-z0-9._-]*$", value) else "'" + value.replace("'", "''") + "'"


def rule_lines(name: str, target: Target, category: Category, pad: str = "  ") -> list[str]:
    key = "domain" if target.kind == "domain" else "app"
    safe_name = name.replace("'", "''")
    return [
        f"{pad}- name: '{safe_name}'\n",
        f"{pad}  {key}: {_quote(target.value)}\n",
        f"{pad}  category: {category.value}\n",
    ]


def add_rule(text: str, name: str, target: Target, category: Category, before: int | None = None) -> str:
    """El mismo YAML con una regla nueva al final de `rules:` (o delante de la regla número `before`)."""
    lines = _lines(text)
    found = _section(lines, "rules")
    if found is None:
        if any(re.match(r"^rules:", line) for line in lines):
            if any(re.match(r"^rules:\s*\[\s*\]\s*(#.*)?$", line.rstrip("\n")) for line in lines):
                at = next(i for i, line in enumerate(lines) if re.match(r"^rules:", line))
                lines[at : at + 1] = ["rules:\n", *rule_lines(name, target, category)]
                return "".join(lines)
            raise ClassifyError("la sección rules está escrita en una sola línea: clasifícalo a mano en config.yaml")
        gap = "" if not lines or not lines[-1].strip() else "\n"
        return "".join(lines) + gap + "rules:\n" + "".join(rule_lines(name, target, category))
    start, end = found
    items: list[int] = []
    item_indent: int | None = None
    last_content = start
    for i in range(start + 1, end):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            continue
        depth = len(lines[i]) - len(lines[i].lstrip(" "))
        if stripped == "-" or stripped.startswith("- "):
            if item_indent is None:
                item_indent = depth
            if depth == item_indent:
                items.append(i)
        last_content = i
    pad = " " * (item_indent if item_indent is not None else 2)
    new = rule_lines(name, target, category, pad)
    if before is not None:
        if not 0 <= before < len(items):
            raise ClassifyError("esa regla no está en config.yaml")
        at = items[before]
        # Si la regla tiene comentarios justo encima, la nueva va encima de ellos.
        while at - 1 > start and lines[at - 1].strip().startswith("#"):
            at -= 1
        lines[at:at] = [*new, "\n"]
        return "".join(lines)
    at = last_content + 1
    lines[at:at] = ["\n", *new] if lines[last_content].strip() else new
    return "".join(lines)


def _blocked_list(lines: list[str], key: str) -> tuple[int, int, str] | None:
    """(línea de «  key:», fin de la sección blocked, sangría de la clave)."""
    found = _section(lines, "blocked")
    if found is None:
        return None
    start, end = found
    for i in range(start + 1, end):
        match = re.match(rf"^(\s+){key}:(.*)$", lines[i].rstrip("\n"))
        if match:
            return i, end, match.group(1)
    return None


def add_blocked(text: str, key: str, value: str) -> str:
    """El mismo YAML con `value` al final de blocked.<key> (domains o apps)."""
    lines = _lines(text)
    found = _blocked_list(lines, key)
    if found is None:
        section = _section(lines, "blocked")
        if section is None:
            if any(line.startswith("blocked:") for line in lines):
                raise ClassifyError("la sección blocked está escrita en una sola línea")
            gap = "" if not lines or not lines[-1].strip() else "\n"
            return "".join(lines) + f"{gap}blocked:\n  {key}:\n    - {_quote(value)}\n"
        lines.insert(section[0] + 1, f"  {key}:\n    - {_quote(value)}\n")
        return "".join(lines)
    i, end, indent = found
    rest = lines[i].rstrip("\n")[len(indent) + len(key) + 1 :]
    value_part, hash_, comment = rest.partition("#")
    flow = value_part.strip()
    tail = f" {hash_}{comment.rstrip()}" if hash_ else ""
    if flow.startswith("["):
        if not flow.endswith("]"):
            raise ClassifyError(f"no entiendo la lista blocked.{key}")
        inner = flow[1:-1].strip()
        items = f"{inner}, {_quote(value)}" if inner else _quote(value)
        lines[i] = f"{indent}{key}: [{items}]{tail}\n"
        return "".join(lines)
    if flow:
        raise ClassifyError(f"no entiendo la lista blocked.{key}")
    insert_at, item_indent = i + 1, len(indent) + 2
    for j in range(i + 1, end):
        stripped = lines[j].strip()
        if not stripped or stripped.startswith("#"):
            continue
        depth = len(lines[j]) - len(lines[j].lstrip(" "))
        if (stripped == "-" or stripped.startswith("- ")) and depth > len(indent):
            item_indent, insert_at = depth, j + 1
            continue
        break
    lines.insert(insert_at, f"{' ' * item_indent}- {_quote(value)}\n")
    return "".join(lines)


def remove_blocked(text: str, key: str, value: str) -> str:
    """El mismo YAML sin `value` en blocked.<key>. Relaja: el vigilante lo pondrá en cuarentena."""
    lines = _lines(text)
    found = _blocked_list(lines, key)
    if found is None:
        raise ClassifyError(f"{value} no está en blocked.{key}")
    i, end, indent = found
    rest = lines[i].rstrip("\n")[len(indent) + len(key) + 1 :]
    value_part, hash_, comment = rest.partition("#")
    flow = value_part.strip()
    tail = f" {hash_}{comment.rstrip()}" if hash_ else ""
    wanted = {value, f"'{value}'", f'"{value}"'}
    if flow.startswith("["):
        inner = [x.strip() for x in flow[1:-1].split(",") if x.strip()]
        if not any(x in wanted for x in inner):
            raise ClassifyError(f"{value} no está en blocked.{key}")
        kept = [x for x in inner if x not in wanted]
        lines[i] = f"{indent}{key}: [{', '.join(kept)}]{tail}\n"
        return "".join(lines)
    for j in range(i + 1, end):
        stripped = lines[j].strip()
        if stripped.startswith("- ") and stripped[2:].split("#")[0].strip() in wanted:
            del lines[j]
            return "".join(lines)
    raise ClassifyError(f"{value} no está en blocked.{key}")
