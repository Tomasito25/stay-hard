"""Piezas comunes de las pruebas de punta a punta: un vigilante aislado
(carpetas temporales, otro puerto, sin avisos en el escritorio) y una terminal
de verdad (pty) para teclearle a la orden `focus` como lo haría una persona.
No tocan tu vigilante ni tus datos."""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Results:
    def __init__(self) -> None:
        self.failures = 0

    def ok(self, message: str) -> None:
        print(f"  \033[1;32mOK\033[0m     {message}")

    def ko(self, message: str) -> None:
        self.failures += 1
        print(f"  \033[1;31mFALLO\033[0m  {message}")

    def check(self, condition: bool, message: str, detail: str = "") -> bool:
        if condition:
            self.ok(message)
        else:
            self.ko(f"{message}\n{detail}" if detail else message)
        return condition

    def summary(self) -> int:
        print("\n\033[1;32mTODO OK\033[0m" if self.failures == 0 else f"\n\033[1;31m{self.failures} fallo(s)\033[0m")
        return self.failures


class Terminal:
    """Una orden en una terminal de verdad, para leer lo que escribe y teclearle respuestas."""

    def __init__(self, args: list[str], env: dict[str, str]) -> None:
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(ROOT)
            os.execvpe(sys.executable, [sys.executable, "-m", "focus", *args], env)
        self.buffer = ""

    def read_until(self, pattern: str, timeout: float = 30) -> re.Match[str]:
        end = time.monotonic() + timeout
        regex = re.compile(pattern, re.S)
        while time.monotonic() < end:
            match = regex.search(self.buffer)
            if match:
                return match
            ready, _, _ = select.select([self.fd], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(self.fd, 4096).decode("utf-8", "replace")
                except OSError:
                    break
                # Sin colores ni movimientos del cursor, y con los saltos de línea de la terminal (\r\n) como \n.
                self.buffer += ANSI.sub("", chunk).replace("\r\n", "\n").replace("\r", "\n")
        raise TimeoutError(f"no apareció {pattern!r}. Salida:\n{self.buffer[-1500:]}")

    def forget(self) -> None:
        """Olvida lo leído hasta ahora (para esperar a que algo vuelva a salir)."""
        self.buffer = ""

    def type(self, text: str) -> None:
        os.write(self.fd, (text + "\r").encode())

    def wait(self) -> int:
        _, status = os.waitpid(self.pid, 0)
        try:
            while os.read(self.fd, 4096):
                pass
        except OSError:
            pass
        return os.waitstatus_to_exitcode(status)


def run(args: list[str], env: dict[str, str]) -> str:
    result = subprocess.run([sys.executable, "-m", "focus", *args], cwd=ROOT, env=env, capture_output=True, text=True)
    return ANSI.sub("", result.stdout + result.stderr)


def sql(work: Path, query: str) -> str:
    return subprocess.run(["sqlite3", str(work / "data" / "focus.db"), query], capture_output=True, text=True).stdout.strip()


@contextmanager
def isolated_daemon(config_text: str, prefix: str) -> Iterator[tuple[dict[str, str], Path]]:
    """Arranca un vigilante con `config_text` en carpetas temporales; lo para y lo borra todo al salir."""
    work = Path(tempfile.mkdtemp(prefix=prefix))
    env = {
        **os.environ,
        "FOCUS_CONFIG_DIR": str(work / "config"),
        "FOCUS_DATA_DIR": str(work / "data"),
        "FOCUS_RUNTIME_DIR": str(work / "run"),
        "FOCUS_NOTIFY": "0",
        "PYTHONPATH": str(ROOT),
    }
    (work / "config").mkdir()
    (work / "config" / "config.yaml").write_text(config_text, encoding="utf-8")
    daemon = subprocess.Popen(
        [sys.executable, "-m", "focus", "daemon"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        for _ in range(40):
            if "Vigilando" in run(["status"], env):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("el vigilante aislado no arranca")
        yield env, work
    finally:
        daemon.terminate()
        daemon.wait(timeout=10)
        shutil.rmtree(work, ignore_errors=True)
