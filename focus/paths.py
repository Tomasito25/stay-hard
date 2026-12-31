"""Dónde guarda cada cosa el programa (sigue el estándar XDG de Linux)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    config_dir: Path  # ~/.config/focus        → config.yaml
    data_dir: Path  # ~/.local/share/focus     → focus.db (SQLite)
    runtime_dir: Path  # /run/user/<uid>/focus → archivo de bloqueo (se borra al apagar)

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.yaml"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "focus.db"

    @property
    def lock_file(self) -> Path:
        return self.runtime_dir / "daemon.lock"

    @property
    def token_file(self) -> Path:
        return self.config_dir / "token"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Paths:
        """Calcula las rutas. Las variables FOCUS_*_DIR sirven para pruebas aisladas."""
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home())
        config = env.get("FOCUS_CONFIG_DIR") or Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "focus"
        data = env.get("FOCUS_DATA_DIR") or Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / "focus"
        runtime_base = env.get("XDG_RUNTIME_DIR") or f"/tmp/focus-{os.getuid()}"
        runtime = env.get("FOCUS_RUNTIME_DIR") or Path(runtime_base) / "focus"
        return cls(Path(config), Path(data), Path(runtime))

    def ensure(self) -> None:
        """Crea las carpetas, solo legibles por tu usuario (permisos 700)."""
        for folder in (self.config_dir, self.data_dir, self.runtime_dir):
            folder.mkdir(parents=True, exist_ok=True)
            folder.chmod(0o700)
