"""El panel entero en un archivo: la app del móvil lo guarda y lo abre aunque no haya ordenador."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

NAME = "panel.zip"
KINDS = (".html", ".css", ".js", ".svg", ".png")


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix in KINDS and p.is_file())


def stamp(folder: Path) -> str:
    """Cambia en cuanto cambia un archivo del panel."""
    known = hashlib.sha256()
    for file in _files(folder):
        info = file.stat()
        known.update(f"{file.relative_to(folder)}|{info.st_size}|{info.st_mtime_ns}\n".encode())
    return known.hexdigest()[:16]


def pack(folder: Path, csp: str = "") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.comment = csp.encode()  # la app lo sirve con las mismas defensas que el ordenador
        for file in _files(folder):
            pack.write(file, file.relative_to(folder).as_posix())
    return out.getvalue()
