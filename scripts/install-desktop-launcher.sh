#!/usr/bin/env bash
# Pone el icono de STAY HARD en el escritorio y en el menú de aplicaciones.
#
#   bash scripts/install-desktop-launcher.sh
#
# Doble clic en el icono → se abre el panel de STAY HARD en el navegador.
# Clic derecho en el icono del menú o del dock → «Ajustes», «Ventana en directo (terminal)»,
# «Empezar una sesión de focus»,
# «Ver la sesión en marcha», «Terminar la sesión», «Resumen de
# hoy», «Qué está viendo ahora», «Horarios», «Probar un desafío», «Editar las
# reglas» y «Parar la vigilancia».
# Para quitarlo: borra stayhard.desktop del escritorio y de
# ~/.local/share/applications/.

set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
DESKTOP_DIR="${DESKTOP_DIR:-$HOME/Desktop}"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
LAUNCHER="$ROOT/scripts/stayhard"
ICON="$ROOT/assets/stayhard.svg"

chmod +x "$LAUNCHER"

entry() {
    cat <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=STAY HARD
GenericName=Control del tiempo de pantalla
Comment=Vigila en qué se te va el tiempo. Sin excusas.
Exec="$LAUNCHER" panel
Path=$ROOT
Icon=$ICON
Terminal=false
StartupNotify=false
Categories=Utility;
Keywords=focus;productividad;tiempo;pantalla;distracción;goggins;
Actions=app;ajustes;start;sesion;parar;today;status;horarios;desafio;config;quit;

[Desktop Action ajustes]
Name=Ajustes
Exec="$LAUNCHER" ajustes

[Desktop Action app]
Name=Ventana en directo (terminal)
Exec="$LAUNCHER" app

[Desktop Action start]
Name=Empezar una sesión de focus
Exec="$LAUNCHER" start

[Desktop Action sesion]
Name=Ver la sesión en marcha
Exec="$LAUNCHER" sesion

[Desktop Action parar]
Name=Terminar la sesión (rendirse te costará)
Exec="$LAUNCHER" parar

[Desktop Action today]
Name=Resumen de hoy
Exec="$LAUNCHER" today

[Desktop Action status]
Name=Qué está viendo ahora
Exec="$LAUNCHER" status

[Desktop Action horarios]
Name=Horarios
Exec="$LAUNCHER" horarios

[Desktop Action desafio]
Name=Probar un desafío
Exec="$LAUNCHER" desafio

[Desktop Action config]
Name=Editar las reglas (config.yaml)
Exec="$LAUNCHER" config

[Desktop Action quit]
Name=Parar la vigilancia (te costará)
Exec="$LAUNCHER" quit
EOF
}

mkdir -p "$APPS_DIR" "$DESKTOP_DIR"
for target in "$APPS_DIR/stayhard.desktop" "$DESKTOP_DIR/stayhard.desktop"; do
    entry >"$target"
    chmod 755 "$target"
done

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPS_DIR/stayhard.desktop"
fi
# El escritorio de Ubuntu solo abre con doble clic los lanzadores ejecutables
# y marcados como de confianza (lo mismo que «Permitir lanzar» en el menú).
gio set "$DESKTOP_DIR/stayhard.desktop" metadata::trusted true
update-desktop-database "$APPS_DIR" 2>/dev/null || true

echo "Icono creado:"
echo "  escritorio: $DESKTOP_DIR/stayhard.desktop"
echo "  menú:       $APPS_DIR/stayhard.desktop"
