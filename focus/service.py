"""El demonio como servicio de systemd (de tu usuario, sin root).

Qué consigue:
  - Arranca solo al entrar en la sesión de GNOME y no depende de ninguna
    terminal: cerrar ventanas no lo para.
  - Restart=always: si lo matan (kill, kill -9, systemctl --user kill…),
    systemd lo vuelve a arrancar a los 2 segundos.
  - RefuseManualStop=yes: `systemctl --user stop` y `restart` se rechazan.
  - La única parada limpia es `focus quit` (espera + frase): sale con el
    código 75, que no se reinicia (RestartPreventExitStatus=75).
  - Al cerrar sesión se para con ella (eso sí se permite) y vuelve al entrar.

Fase 7:
  - Type=notify + WatchdogSec: el demonio le dice a systemd «sigo vivo» cada
    pocos segundos. Si se cuelga o alguien lo congela (kill -STOP), systemd lo
    mata y lo vuelve a arrancar.
  - El propio demonio repara su unidad cada minuto: si alguien la borra, la
    cambia, la enmascara o la desactiva, la vuelve a dejar como estaba.

Sigue sin ser a prueba de alguien con permisos de administrador (ver «Lo que
queda» en el README).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

UNIT_NAME = "focus-daemon.service"
TRAY_UNIT = "focus-tray.service"


def unit_dir() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def unit_path() -> Path:
    return unit_dir() / UNIT_NAME


def unit_text(root: Path, python: str | None = None) -> str:
    python = python or sys.executable or "/usr/bin/python3"
    return f"""\
# STAY HARD — generado por `focus service install`. No lo edites a mano:
# vuelve a ejecutar el instalador si cambias el proyecto de sitio.
[Unit]
Description=STAY HARD: vigilante del tiempo de pantalla
Documentation=file://{root}/README.md
PartOf=graphical-session.target
After=graphical-session.target
# «systemctl --user stop/restart» no valen: para pararlo, focus quit (con espera).
RefuseManualStop=yes
# Que lo reinicie siempre, aunque lo maten muchas veces seguidas.
StartLimitIntervalSec=0

[Service]
Type=notify
NotifyAccess=main
# Si en 60 s no dice «sigo vivo» (colgado o congelado con kill -STOP), systemd lo
# mata y lo vuelve a arrancar. (60 y no menos: con el equipo muy cargado puede
# quedarse sin turno un rato sin estar colgado.)
WatchdogSec=60
TimeoutStartSec=60
ExecStart={python} -m focus daemon
ExecReload=/bin/kill -USR1 $MAINPID
WorkingDirectory={root}
Environment="PYTHONPATH={root}"
Environment=PYTHONUNBUFFERED=1
# Esta marca la pone solo esta unidad: con ella el demonio sabe que es el servicio de
# verdad y se protege (repara la unidad, la extensión de GNOME, vigila Zen). Los
# vigilantes de prueba no la tienen y no tocan nada de tu sistema.
Environment=FOCUS_SERVICE=1
Restart=always
RestartSec=2
# 75 = parada pedida con focus quit: es una parada buena y no se reinicia.
SuccessExitStatus=75
RestartPreventExitStatus=75
TimeoutStopSec=10

[Install]
WantedBy=graphical-session.target
"""


def tray_unit_text(root: Path, python: str | None = None) -> str:
    """El icono de la barra de arriba. Este sí se puede parar: no vigila nada, solo enseña."""
    python = python or sys.executable or "/usr/bin/python3"
    return f"""\
# STAY HARD — generado por `focus service install`. No lo edites a mano.
[Unit]
Description=STAY HARD: icono en la barra de arriba
Documentation=file://{root}/README.md
PartOf=graphical-session.target
After=graphical-session.target {UNIT_NAME}

[Service]
Type=simple
ExecStart={python} -m focus tray
WorkingDirectory={root}
Environment="PYTHONPATH={root}"
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=5

[Install]
WantedBy=graphical-session.target
"""


def systemctl(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, check=check)


def is_installed() -> bool:
    return unit_path().exists()


def is_active() -> bool:
    return systemctl("is-active", "--quiet", UNIT_NAME).returncode == 0


def is_enabled() -> bool:
    return systemctl("is-enabled", "--quiet", UNIT_NAME).returncode == 0


def start() -> tuple[bool, str]:
    result = systemctl("start", UNIT_NAME)
    return result.returncode == 0, (result.stderr or result.stdout).strip()


def repair(root: Path) -> list[str]:
    """Deja las unidades como deben estar (lo llama el demonio cada minuto). Devuelve lo arreglado."""
    fixes: list[str] = []
    for name, text in ((UNIT_NAME, unit_text(root)), (TRAY_UNIT, tray_unit_text(root))):
        path = unit_dir() / name
        if path.is_symlink():  # enmascarada (apunta a /dev/null)
            path.unlink()
            fixes.append(f"{name} estaba enmascarada")
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            unit_dir().mkdir(parents=True, exist_ok=True)
            fixes.append(f"{name} {'cambiada' if path.exists() else 'borrada'}: restaurada")
            path.write_text(text, encoding="utf-8")
            path.chmod(0o644)
    if fixes:
        systemctl("daemon-reload")
    for name in (UNIT_NAME, TRAY_UNIT):
        if systemctl("is-enabled", "--quiet", name).returncode != 0:
            systemctl("enable", name)
            fixes.append(f"{name} estaba desactivada: activada otra vez")
    return fixes


def install(root: Path) -> list[str]:
    """Escribe la unidad, la activa y la arranca. Devuelve lo que ha hecho, para enseñarlo."""
    done: list[str] = []
    unit_dir().mkdir(parents=True, exist_ok=True)
    text = unit_text(root)
    path = unit_path()
    previous = path.read_text(encoding="utf-8") if path.exists() else None
    if previous != text:
        path.write_text(text, encoding="utf-8")
        path.chmod(0o644)
        done.append(f"servicio escrito en {path}")
    systemctl("daemon-reload", check=True)
    systemctl("enable", UNIT_NAME, check=True)
    done.append("activado: arrancará solo al entrar en la sesión")
    if is_active():
        done.append("ya estaba en marcha")
        if previous is not None and previous != text:
            done.append("la unidad cambió: se aplicará en el próximo reinicio (focus restart)")
    else:
        ok, message = start()
        done.append("arrancado" if ok else f"NO arrancó: {message}")
    done += _install_tray(root)
    return done


def _install_tray(root: Path) -> list[str]:
    path = unit_dir() / TRAY_UNIT
    text = tray_unit_text(root)
    changed = not path.exists() or path.read_text(encoding="utf-8") != text
    if changed:
        path.write_text(text, encoding="utf-8")
        path.chmod(0o644)
    systemctl("daemon-reload", check=True)
    systemctl("enable", TRAY_UNIT, check=True)
    result = systemctl("restart" if changed else "start", TRAY_UNIT)
    if result.returncode != 0:
        return [f"icono de la barra: NO arrancó ({(result.stderr or result.stdout).strip()})"]
    return ["icono de la barra de arriba: " + ("instalado y en marcha" if changed else "en marcha")]
