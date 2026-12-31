#!/usr/bin/env bash
# Instala la extensión de GNOME de STAY HARD para tu usuario y la deja activada.
#
#   bash scripts/install-gnome-extension.sh
#
# En Wayland, GNOME solo carga extensiones nuevas (o cambiadas) al entrar en la
# sesión: después de ejecutarlo, cierra sesión y vuelve a entrar.
# Para quitarla:  gnome-extensions disable stayhard@focus.local
#                 rm -r ~/.local/share/gnome-shell/extensions/stayhard@focus.local

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UUID="stayhard@focus.local"
SRC="$ROOT/gnome-extension/$UUID"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$UUID"

mkdir -p "$DEST"
install -m 0644 "$SRC/metadata.json" "$SRC/extension.js" "$DEST/"
echo "Extensión copiada en $DEST"

# Si GNOME ya la conoce, se activa con gnome-extensions. Si es nueva, GNOME aún
# no la ha visto: se añade a la lista de activas para el próximo inicio de sesión.
if gnome-extensions enable "$UUID" 2>/dev/null; then
    echo "Activada (GNOME ya la conocía)."
else
    python3 - "$UUID" <<'PY'
import ast
import subprocess
import sys

uuid = sys.argv[1]


def get(key: str) -> list[str]:
    raw = subprocess.run(
        ["gsettings", "get", "org.gnome.shell", key], capture_output=True, text=True, check=True
    ).stdout.strip()
    if raw.startswith("@as "):
        raw = raw[4:]
    return list(ast.literal_eval(raw))


def put(key: str, values: list[str]) -> None:
    subprocess.run(["gsettings", "set", "org.gnome.shell", key, str(values)], check=True)


enabled = get("enabled-extensions")
if uuid not in enabled:
    put("enabled-extensions", enabled + [uuid])
disabled = get("disabled-extensions")
if uuid in disabled:
    put("disabled-extensions", [u for u in disabled if u != uuid])
print("Añadida a la lista de extensiones activas.")
PY
fi

if [ "$(gsettings get org.gnome.shell disable-user-extensions)" = "true" ]; then
    echo "OJO: tienes desactivadas todas las extensiones de usuario (ajuste disable-user-extensions)."
    echo "     Actívalas en la app Extensiones o con: gsettings set org.gnome.shell disable-user-extensions false"
fi
echo
echo "Ahora cierra sesión y vuelve a entrar. Después comprueba que está cargada con:"
echo "    gnome-extensions info $UUID      (debe poner «Estado: ACTIVE» o «State: ACTIVE»)"
