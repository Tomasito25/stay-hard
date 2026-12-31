"""Avisos a systemd (sd_notify) sin librerías: «ya estoy listo» y «sigo vivo».

Con Type=notify y WatchdogSec en la unidad, systemd espera un «WATCHDOG=1» cada
poco. Si el demonio se cuelga o alguien lo congela (kill -STOP), dejan de llegar
y systemd lo mata y lo vuelve a arrancar. Fuera de systemd no hace nada.
"""

from __future__ import annotations

import os
import socket


def notify(message: str) -> bool:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):  # socket abstracto de Linux
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as sock:
            sock.connect(address)
            sock.sendall(message.encode())
    except OSError:
        return False
    return True
