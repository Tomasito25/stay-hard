"""Avisos de escritorio con notify-send."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Callable

from . import APP_NAME

log = logging.getLogger("focus.notify")

Notifier = Callable[[str, str, str], None]


def notify(summary: str, body: str = "", urgency: str = "normal") -> None:
    """Muestra un aviso. `urgency`: low | normal | critical (critical no se va solo).

    Con FOCUS_NOTIFY=0 no se muestra nada (lo usan las pruebas aisladas).
    """
    if os.environ.get("FOCUS_NOTIFY") == "0":
        log.info("Aviso no mostrado (FOCUS_NOTIFY=0): %s", summary)
        return
    if shutil.which("notify-send") is None:
        log.warning("notify-send no está instalado; aviso perdido: %s", summary)
        return
    cmd = ["notify-send", f"--app-name={APP_NAME}", f"--urgency={urgency}", summary]
    if body:
        cmd.append(body)
    try:
        subprocess.run(cmd, check=False, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("No se pudo mostrar el aviso (%s): %s", exc, summary)


def ask(summary: str, body: str, actions: list[tuple[str, str]], timeout_s: float = 600) -> str | None:
    """Un aviso con botones; espera a que pulses uno. Devuelve su clave, o None si lo cierras o no hay respuesta.

    Bloquea: llámalo desde un hilo aparte. Con FOCUS_NOTIFY=0 no pregunta nada.
    """
    if os.environ.get("FOCUS_NOTIFY") == "0" or shutil.which("notify-send") is None:
        return None
    keys = {key for key, _ in actions}
    cmd = ["notify-send", f"--app-name={APP_NAME}", "--urgency=normal", "--wait"]
    cmd += [f"--action={key}={label}" for key, label in actions]
    cmd += [summary, body] if body else [summary]
    try:
        done = subprocess.run(cmd, check=False, timeout=timeout_s, capture_output=True, text=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("Pregunta sin respuesta (%s): %s", exc, summary)
        return None
    lines = done.stdout.strip().splitlines()
    return lines[-1].strip() if lines and lines[-1].strip() in keys else None
