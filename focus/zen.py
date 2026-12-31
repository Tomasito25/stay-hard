"""Empaqueta la extensión de Zen (carpeta extension/) en un .xpi listo para instalar.

Un .xpi es un .zip con otra extensión. Dentro se mete un config.json con el
puerto y el token de la API local, así la extensión se conecta sola sin que
tengas que copiar nada, y quotes.json con las frases de focus/branding.py (las
mismas que en la terminal). Por eso el .xpi se guarda con permisos 600 y no se sube
a git (build/ está en .gitignore).
"""

from __future__ import annotations

import configparser
import json
import os
import zipfile
from pathlib import Path

from .branding import QUOTES

EXTENSION_ID = "stayhard@focus.local"
XPI_NAME = "stayhard-zen.xpi"


def extension_version(root: Path) -> str:
    manifest = json.loads((root / "extension" / "manifest.json").read_text(encoding="utf-8"))
    return str(manifest["version"])


def build_xpi(root: Path, port: int, token: str, out_dir: Path | None = None) -> Path:
    src = root / "extension"
    out_dir = out_dir or root / "build"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / XPI_NAME
    tmp = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src.rglob("*")):
            if path.is_file() and path.name != "config.json":
                zf.write(path, path.relative_to(src).as_posix())
        zf.write(root / "assets" / "stayhard.svg", "icons/stayhard.svg")
        zf.writestr("config.json", json.dumps({"port": port, "token": token}))
        zf.writestr("quotes.json", json.dumps(list(QUOTES), ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(target)
    return target


# -- ¿Está instalada de verdad en tu perfil? ----------------------------------------------
ZEN_DIRS = (
    Path.home() / ".var" / "app" / "app.zen_browser.zen" / ".zen",  # Flatpak
    Path.home() / ".zen",  # tarball / AppImage
)


def find_profile(dirs: tuple[Path, ...] = ZEN_DIRS) -> Path | None:
    """El perfil que usa Zen al abrirse (installs.ini manda; si no, el «Default=1» de profiles.ini)."""
    for base in dirs:
        for name, key in (("installs.ini", "Default"), ("profiles.ini", "Path")):
            ini = configparser.ConfigParser(interpolation=None)
            try:
                ini.read(base / name, encoding="utf-8")
            except configparser.Error:
                continue
            for section in ini.sections():
                if name == "profiles.ini" and ini[section].get("Default") != "1":
                    continue
                relative = ini[section].get(key)
                if relative and (base / relative).is_dir():
                    return base / relative
    return None


def profile_install(profile: Path) -> dict[str, object] | None:
    """Cómo está STAY HARD en el perfil: None si no está guardada (o solo cargada como temporal)."""
    try:
        data = json.loads((profile / "extensions.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    for addon in data.get("addons", []):
        if addon.get("id") == EXTENSION_ID:
            private = False
            try:
                prefs = json.loads((profile / "extension-preferences.json").read_text(encoding="utf-8"))
                private = "internal:privateBrowsingAllowed" in prefs.get(EXTENSION_ID, {}).get("permissions", [])
            except (OSError, json.JSONDecodeError):
                pass
            return {
                "version": addon.get("version"),
                "location": addon.get("location"),
                "active": bool(addon.get("active")),
                "private": private,
            }
    return None
