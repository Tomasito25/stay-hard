"""Quién puede entrar desde el móvil: la red privada de Tailscale de este equipo.

`tailscale serve` recibe al móvil con HTTPS y le pasa la petición al vigilante, que sigue
escuchando solo en 127.0.0.1. Pone en la cabecera Tailscale-User-Login la cuenta que pregunta
(y borra la que traiga puesta el que pregunta), así que basta con compararla con la del dueño.
"""

from __future__ import annotations

import json
import subprocess
import time

CACHE_S = 15.0
_last: tuple[float, tuple[str, str] | None] | None = None


def owner() -> tuple[str, str] | None:
    """(dirección de este equipo, cuenta de su dueño), o None si Tailscale no está en marcha."""
    global _last
    if _last is None or time.monotonic() - _last[0] > CACHE_S:
        _last = (time.monotonic(), _ask())
    return _last[1]


def _ask() -> tuple[str, str] | None:
    try:
        run = subprocess.run(["tailscale", "status", "--json"], capture_output=True, timeout=3, check=True)
        return parse_status(run.stdout)
    except (OSError, subprocess.SubprocessError):
        return None


def parse_status(raw: str | bytes) -> tuple[str, str] | None:
    try:
        data = json.loads(raw)
        me = data["Self"]
        host = me["DNSName"].rstrip(".").lower()
        login = data["User"][str(me["UserID"])]["LoginName"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return (host, login) if host and login else None
