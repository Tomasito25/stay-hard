#!/usr/bin/env bash
# Refuerzo OPCIONAL: bloquea también en /etc/hosts los dominios de tu lista
# prohibida (blocked.domains de config.yaml). Así no llegan ni otros
# navegadores ni otros programas. Pide tu contraseña de sudo.
#
#   bash scripts/hosts-block.sh          poner o actualizar el bloqueo
#   bash scripts/hosts-block.sh quitar   quitarlo
#
# Límites: solo el dominio y «www.» (sin otros subdominios); el DNS cifrado
# (DoH) del navegador se lo salta; con sudo se puede quitar. Más en
# focus/hosts.py y en el README.
#
# Para probarlo sin tocar el sistema: HOSTS_FILE=/ruta/a/una/copia bash scripts/hosts-block.sh

set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
TARGET="${HOSTS_FILE:-/etc/hosts}"
remove_flag=""
[ "${1:-}" = "quitar" ] && remove_flag="--remove"

new="$(PYTHONPATH="$ROOT" python3 -m focus hosts render --hosts "$TARGET" $remove_flag)"
if [ "$new" = "$(cat "$TARGET")" ]; then
    echo "No hay nada que cambiar en $TARGET."
    exit 0
fi
echo "Cambios en $TARGET:"
diff -u "$TARGET" <(printf '%s\n' "$new") || true
read -r -p "¿Aplicarlos? (s/N) " answer
[ "$answer" = "s" ] || [ "$answer" = "S" ] || { echo "Sin cambios."; exit 0; }
if [ -w "$TARGET" ] && [ "$TARGET" != "/etc/hosts" ]; then
    printf '%s\n' "$new" >"$TARGET"
else
    printf '%s\n' "$new" | sudo tee "$TARGET" >/dev/null
fi
echo "Hecho. Si el navegador ya tenía abierta alguna de esas webs, recárgala."
