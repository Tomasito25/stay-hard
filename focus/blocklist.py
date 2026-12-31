"""`focus block add`: añadir un dominio a la lista prohibida de config.yaml sin
estropear el archivo. Se edita el texto (no se reescribe el YAML entero), así
que los comentarios y el formato se quedan como estaban.

Endurecer es gratis: el vigilante lo aplica al momento. Quitar un dominio de la
lista es lo más caro: 3 días de cuarentena y luego un desafío duro.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit


class BlockError(ValueError):
    """No se puede añadir; el mensaje dice por qué."""


_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"^(?=.{{1,253}}$){_LABEL}(?:\.{_LABEL})+$")
_TOP_BLOCKED = re.compile(r"^blocked:\s*(#.*)?$")
_DOMAINS_KEY = re.compile(r"^(\s+)domains:(.*)$")


def normalize_domain(raw: str) -> str:
    """«https://www.YouTube.com/watch?v=…» → «youtube.com». BlockError si no es un dominio."""
    text = raw.strip().lower()
    if not text:
        raise BlockError("falta el dominio (p. ej. youtube.com)")
    if "://" not in text:
        text = "http://" + text
    try:
        host = (urlsplit(text).hostname or "").rstrip(".")
    except ValueError as exc:
        raise BlockError(f"«{raw.strip()}» no es un dominio (p. ej. youtube.com)") from exc
    if host.startswith("www."):
        host = host[4:]
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise BlockError(f"«{raw.strip()}» no es un dominio (p. ej. youtube.com)") from exc
    if not _DOMAIN.match(host):
        raise BlockError(f"«{raw.strip()}» no es un dominio (p. ej. youtube.com)")
    return host


def covered_by(domain: str, blocked: tuple[str, ...] | list[str]) -> str | None:
    """El dominio de la lista que ya incluye a `domain` (youtube.com incluye m.youtube.com)."""
    for pattern in blocked:
        if domain == pattern or domain.endswith("." + pattern):
            return pattern
    return None


def add_blocked_domain(text: str, domain: str) -> str:
    """El mismo YAML con `domain` añadido al final de blocked.domains."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    start = next((i for i, line in enumerate(lines) if _TOP_BLOCKED.match(line.rstrip("\n"))), None)
    if start is None:
        if any(line.startswith("blocked:") for line in lines):
            raise BlockError("la sección blocked está escrita en una sola línea")
        gap = "" if not lines or not lines[-1].strip() else "\n"
        return "".join(lines) + f"{gap}blocked:\n  domains:\n    - {domain}\n"
    # La sección acaba en la siguiente línea sin sangría (otra sección o su comentario).
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and not lines[i].startswith((" ", "\t")):
            end = i
            break
    for i in range(start + 1, end):
        match = _DOMAINS_KEY.match(lines[i].rstrip("\n"))
        if not match:
            continue
        indent, rest = match.group(1), match.group(2)
        value, hash_, comment = rest.partition("#")
        value = value.strip()
        if value.startswith("["):  # domains: [a, b]
            if not value.endswith("]"):
                raise BlockError("no entiendo la lista blocked.domains")
            inner = value[1:-1].strip()
            items = f"{inner}, {domain}" if inner else domain
            tail = f" {hash_}{comment.rstrip()}" if hash_ else ""
            lines[i] = f"{indent}domains: [{items}]{tail}\n"
            return "".join(lines)
        if value:
            raise BlockError("no entiendo la lista blocked.domains")
        insert_at, item_indent = i + 1, None
        for j in range(i + 1, end):
            stripped = lines[j].strip()
            if not stripped or stripped.startswith("#"):
                continue
            depth = len(lines[j]) - len(lines[j].lstrip(" "))
            if stripped == "-" or stripped.startswith("- "):
                if item_indent is None:
                    if depth < len(indent):
                        break
                    item_indent = depth
                elif depth < item_indent:
                    break
                insert_at = j + 1
                continue
            if item_indent is not None and depth > item_indent:
                insert_at = j + 1  # continuación de un elemento
                continue
            break
        pad = " " * (item_indent if item_indent is not None else len(indent) + 2)
        lines.insert(insert_at, f"{pad}- {domain}\n")
        return "".join(lines)
    # Hay sección blocked pero sin domains: se añade la clave justo debajo.
    child = next(
        (line[: len(line) - len(line.lstrip(" "))] for line in lines[start + 1 : end] if line.strip()),
        "  ",
    ) or "  "
    lines.insert(start + 1, f"{child}domains:\n{child}  - {domain}\n")
    return "".join(lines)
