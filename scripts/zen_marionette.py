"""Instala la extensión de forma PERMANENTE en un perfil de Zen, por el mismo
camino que «Instalar complemento desde archivo» (AddonManager), pero sin clics.

Usa Marionette, el mando a distancia que Firefox (y Zen) traen para pruebas:
arranca Zen sin ventana con --marionette, le pide instalar el .xpi con
temporary=false y lo cierra. Solo para perfiles con Zen CERRADO.

    python3 scripts/zen_marionette.py PERFIL XPI [PUERTO]

PERFIL y XPI tienen que estar donde el Flatpak de Zen pueda leerlos
(dentro de ~/.var/app/app.zen_browser.zen/).
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from typing import Any

APP = "app.zen_browser.zen"


def _read(sock: socket.socket) -> Any:
    """Un mensaje de Marionette: «longitud:json»."""
    head = b""
    while not head.endswith(b":"):
        byte = sock.recv(1)
        if not byte:
            raise ConnectionError("Marionette cerró la conexión")
        head += byte
    length = int(head[:-1])
    body = b""
    while len(body) < length:
        chunk = sock.recv(length - len(body))
        if not chunk:
            raise ConnectionError("Marionette cerró la conexión")
        body += chunk
    return json.loads(body)


def _command(sock: socket.socket, msg_id: int, name: str, params: dict[str, Any]) -> Any:
    body = json.dumps([0, msg_id, name, params]).encode()
    sock.sendall(str(len(body)).encode() + b":" + body)
    _, _, error, result = _read(sock)
    if error:
        raise RuntimeError(f"{name}: {error}")
    return result


class Marionette:
    """Un Zen sin ventana con Marionette encendido, para mandarle órdenes de WebDriver."""

    def __init__(
        self,
        profile: str,
        port: int = 2828,
        timeout: float = 60,
        system_access: bool = False,
        screen: tuple[int, int] | None = None,
    ) -> None:
        # system_access: deja a Marionette leer páginas «privilegiadas», como las de
        # las extensiones (moz-extension://). Solo para el Zen de prueba.
        # screen: tamaño de la «pantalla» sin ventana (las ventanas no pueden ser mayores).
        env = ["--env=MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1"] if system_access else []
        if screen is not None:
            env += [f"--env=MOZ_HEADLESS_WIDTH={screen[0]}", f"--env=MOZ_HEADLESS_HEIGHT={screen[1]}"]
        self.zen = subprocess.Popen(
            ["flatpak", "run", "--env=MOZ_HEADLESS=1", *env, APP, "--headless", "--no-remote", "--marionette", "--profile", profile],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.next_id = 1
        deadline = time.monotonic() + timeout
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=20)
                break
            except OSError:
                if time.monotonic() > deadline or self.zen.poll() is not None:
                    self.close()
                    raise RuntimeError(f"Zen no abrió Marionette en el puerto {port}") from None
                time.sleep(0.5)
        _read(self.sock)  # saludo
        self.command("WebDriver:NewSession", {"capabilities": {}})

    def command(self, name: str, params: dict[str, Any] | None = None) -> Any:
        self.next_id += 1
        return _command(self.sock, self.next_id, name, params or {})

    def close(self) -> None:
        """Cierra Zen (por las buenas y, si no, por las malas)."""
        sock = getattr(self, "sock", None)
        if sock is not None:
            try:
                self.command("Marionette:Quit", {"flags": ["eAttemptQuit"]})
            except (ConnectionError, RuntimeError, OSError):
                pass  # al cerrarse Zen corta la conexión: es lo esperado
            sock.close()
        try:
            self.zen.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.zen.terminate()

    def __enter__(self) -> Marionette:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def install(profile: str, xpi: str, port: int = 2828, timeout: float = 60) -> str:
    with Marionette(profile, port, timeout) as zen:
        result = zen.command("Addon:Install", {"path": xpi, "temporary": False})
    return str(result.get("value") if isinstance(result, dict) else result)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    port = int(sys.argv[3]) if len(sys.argv) > 3 else 2828
    print(install(sys.argv[1], sys.argv[2], port))
