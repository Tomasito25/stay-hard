"""Sonidos de aviso (fin de sesión, descanso, presupuesto), con los del sistema.

Usa canberra-gtk-play (el tema de sonidos de GNOME) y, si no está, paplay con
los archivos de freedesktop. Si no hay ninguno, no suena y ya está.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("focus.sound")

Player = Callable[[str], None]

# Qué suena en cada caso: (nombre del tema de sonidos, archivo de freedesktop).
SOUNDS = {
    "hecho": ("complete", "complete.oga"),
    "descanso": ("bell", "bell.oga"),
    "trabajo": ("message-new-instant", "message-new-instant.oga"),
    "aviso": ("dialog-information", "dialog-information.oga"),
    "agotado": ("dialog-warning", "dialog-warning.oga"),
}
FREEDESKTOP = Path("/usr/share/sounds/freedesktop/stereo")


def play(kind: str) -> None:
    """Suena sin esperar. Con FOCUS_NOTIFY=0 (pruebas aisladas) no suena nada."""
    if os.environ.get("FOCUS_NOTIFY") == "0" or kind not in SOUNDS:
        return
    event_id, file_name = SOUNDS[kind]
    if shutil.which("canberra-gtk-play"):
        cmd = ["canberra-gtk-play", "-i", event_id, "-d", "STAY HARD"]
    elif shutil.which("paplay") and (FREEDESKTOP / file_name).exists():
        cmd = ["paplay", str(FREEDESKTOP / file_name)]
    else:
        return
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        log.info("No se pudo sonar (%s)", exc)
