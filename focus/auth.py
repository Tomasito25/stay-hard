"""La contraseña compartida («token») de la API local.

La extensión de Zen y la orden `focus` la mandan en cada petición. Sirve para
que una página web cualquiera no pueda hablar con el demonio aunque sepa el
puerto. Se crea sola la primera vez en ~/.config/focus/token (permisos 600).
"""

from __future__ import annotations

import os
import secrets

from .paths import Paths


def ensure_token(paths: Paths) -> str:
    try:
        token = paths.token_file.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
    except FileNotFoundError:
        pass
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(paths.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    paths.token_file.chmod(0o600)
    return token
