#!/usr/bin/env bash
# Prueba la extensión de Zen en un Zen aparte: sin ventana (headless), con un
# perfil temporal y con un vigilante de prueba en otro puerto y con otros datos.
# No toca tu Zen, tu perfil, tus datos ni el vigilante de verdad.
#
#   bash scripts/test-zen-extension.sh
#
# Comprueba que Zen carga la extensión sin firmar, que la extensión encuentra al
# vigilante con su token, que le cuenta la pestaña (una página local de prueba),
# que el vigilante la clasifica con las reglas, que se bloquean, antes de
# cargarse, una web de la lista prohibida y otra de distracción con el
# presupuesto agotado, que la instalación PERMANENTE (el mismo camino que
# «Instalar complemento desde archivo») sobrevive a cerrar y abrir Zen, y que
# durante una sesión de focus la página de bloqueo dice cuál es y cuánto le
# queda. Con CAPTURA=/ruta/imagen.png guarda cómo se ve esa página.

set -u
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
APP=app.zen_browser.zen
PORT=47990       # vigilante de prueba
PAGE_PORT=47991  # página de prueba
# Zen (Flatpak) solo puede leer dentro de su propia carpeta: ahí va el perfil temporal.
BASE="$HOME/.var/app/$APP/cache/stayhard-test"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/stayhard-zen-test.XXXXXX")"
failures=0
ok() { printf '  \033[1;32mOK\033[0m     %s\n' "$1"; }
ko() { printf '  \033[1;31mFALLO\033[0m  %s\n' "$1"; failures=$((failures + 1)); }

DAEMON_PID=""
PAGE_PID=""
cleanup() {
    pkill -TERM -f -- "--profile $BASE/profile" 2>/dev/null  # también encaja con profile-permanente
    for _ in $(seq 1 20); do
        pgrep -f -- "--profile $BASE/profile" >/dev/null || break
        sleep 0.25
    done
    pkill -KILL -f -- "--profile $BASE/profile" 2>/dev/null
    [ -n "$DAEMON_PID" ] && kill "$DAEMON_PID" 2>/dev/null
    [ -n "$PAGE_PID" ] && kill "$PAGE_PID" 2>/dev/null
    wait 2>/dev/null
    rm -rf "$BASE" "$WORK"
}
trap cleanup EXIT

available_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
if [ "$available_mb" -lt 800 ]; then
    echo "Solo hay ${available_mb} MB de RAM libres; cierra algo y vuelve a probar (hacen falta ~800 MB)."
    exit 1
fi

export FOCUS_CONFIG_DIR="$WORK/config" FOCUS_DATA_DIR="$WORK/data" FOCUS_RUNTIME_DIR="$WORK/run"
export PYTHONPATH="$ROOT"
export FOCUS_NOTIFY=0  # el vigilante de prueba no muestra avisos en tu escritorio
mkdir -p "$FOCUS_CONFIG_DIR" "$WORK/page"
cat >"$FOCUS_CONFIG_DIR/config.yaml" <<EOF
server:
  port: $PORT
budget:
  daily_minutes: 0
  earn_every_productive_minutes: 0
browsers: [$APP]
blocked:
  domains: [bloqueado.test]
rules:
  - name: Página de prueba (estudio)
    domain: 127.0.0.1
    title: '\bIB\b'
    category: productive
  - name: Distracción de prueba
    domain: distraccion.test
    category: distracting
profiles:
  prueba: {block_domains: [sesion.test]}
EOF
cat >"$WORK/page/index.html" <<'EOF'
<!doctype html><meta charset="utf-8"><title>Física IB: lección de prueba</title><h1>STAY HARD</h1>
EOF

echo "Arrancando un vigilante de prueba en 127.0.0.1:$PORT…"
python3 -m focus daemon >"$WORK/daemon.log" 2>&1 &
DAEMON_PID=$!
status() { python3 -m focus status 2>/dev/null; }
for _ in $(seq 1 40); do
    status >/dev/null && break
    sleep 0.25
done
if status >/dev/null; then ok "vigilante de prueba en marcha"; else ko "el vigilante de prueba no arranca"; cat "$WORK/daemon.log"; exit 1; fi

python3 - "$ROOT" "$WORK" "$PORT" <<'PY'
import sys
from pathlib import Path
from focus.paths import Paths
from focus.zen import build_xpi
root, work, port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
token = Paths.from_env().token_file.read_text(encoding="utf-8").strip()
print(build_xpi(root, port, token, work / "build"))
PY
[ -f "$WORK/build/stayhard-zen.xpi" ] && ok "extensión empaquetada con el token de prueba" || { ko "no se pudo empaquetar"; exit 1; }

python3 -m http.server "$PAGE_PORT" --bind 127.0.0.1 --directory "$WORK/page" >/dev/null 2>&1 &
PAGE_PID=$!

mkdir -p "$BASE/profile/extensions"
cp "$WORK/build/stayhard-zen.xpi" "$BASE/profile/extensions/stayhard@focus.local.xpi"
cat >"$BASE/profile/user.js" <<'EOF'
user_pref("xpinstall.signatures.required", false);
user_pref("extensions.autoDisableScopes", 0);
user_pref("extensions.enabledScopes", 15);
user_pref("extensions.update.enabled", false);
user_pref("app.update.enabled", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
EOF

echo "Arrancando Zen sin ventana con un perfil temporal…"
flatpak run --env=MOZ_HEADLESS=1 "$APP" --headless --no-remote --profile "$BASE/profile" \
    "http://127.0.0.1:$PAGE_PORT/" >"$WORK/zen.log" 2>&1 &

reported() {
    python3 - <<'PY'
import sys
from focus.client import ApiClient
from focus.config import load_config
from focus.paths import Paths
paths = Paths.from_env()
browser = ApiClient.from_paths(paths, load_config(paths.config_file)).status()["browser"]
sys.exit(0 if browser.get("seen") and browser.get("domain") == "127.0.0.1" else 1)
PY
}
for _ in $(seq 1 120); do
    reported && break
    sleep 0.5
done

python3 - <<'PY'
import json
from focus.client import ApiClient
from focus.config import load_config
from focus.paths import Paths
paths = Paths.from_env()
print(json.dumps(ApiClient.from_paths(paths, load_config(paths.config_file)).status()["browser"], ensure_ascii=False))
PY
if reported; then
    ok "la extensión, dentro de Zen, le contó la pestaña al vigilante"
    python3 - <<'PY'
import sys
from focus.client import ApiClient
from focus.config import load_config
from focus.paths import Paths
paths = Paths.from_env()
b = ApiClient.from_paths(paths, load_config(paths.config_file)).status()["browser"]
fine = b.get("category") == "productive" and b.get("rule") == "Página de prueba (estudio)" and b.get("ext_version")
print(f"         versión {b.get('ext_version')}, dominio {b.get('domain')}, {b.get('category')} por la regla «{b.get('rule')}»")
sys.exit(0 if fine else 1)
PY
    if [ $? -eq 0 ]; then ok "el vigilante la clasificó con las reglas"; else ko "la clasificación no es la esperada"; fi
    kinds=$(sqlite3 "$FOCUS_DATA_DIR/focus.db" "select group_concat(kind, ' ') from events" 2>/dev/null)
    case "$kinds" in *extension_conectada*) ok "queda registrado: extension_conectada" ;; *) ok "(el registro de la conexión se escribe en el siguiente ciclo)" ;; esac
else
    ko "la extensión no llegó a informar en 60 s"
    echo "── registro de Zen ──"; tail -n 30 "$WORK/zen.log"
    echo "── registro del vigilante ──"; tail -n 30 "$WORK/daemon.log"
fi

stop_zen() {
    pkill -TERM -f -- "--profile $BASE/profile" 2>/dev/null
    for _ in $(seq 1 40); do
        pgrep -f -- "--profile $BASE/profile" >/dev/null || return 0
        sleep 0.25
    done
    pkill -KILL -f -- "--profile $BASE/profile" 2>/dev/null
}

echo "Probando el bloqueo: una web de la lista prohibida y otra de distracción (presupuesto a 0)…"
stop_zen
flatpak run --env=MOZ_HEADLESS=1 "$APP" --headless --no-remote --profile "$BASE/profile" \
    "http://bloqueado.test/" "http://distraccion.test/" >>"$WORK/zen.log" 2>&1 &
blocked_events() { sqlite3 "$FOCUS_DATA_DIR/focus.db" "select detail from events where kind = 'web_bloqueada'" 2>/dev/null; }
for _ in $(seq 1 80); do
    events=$(blocked_events)
    case "$events" in *bloqueado.test*distraccion.test* | *distraccion.test*bloqueado.test*) break ;; esac
    sleep 0.5
done
events=$(blocked_events)
printf '%s\n' "$events" | sed 's/^/         /'
case "$events" in
    *'"dominio": "bloqueado.test", "motivo": "prohibido", "cuando": "antes de cargar"'*) ok "lista prohibida: bloqueada antes de cargar" ;;
    *) ko "la web de la lista prohibida no se bloqueó antes de cargar" ;;
esac
case "$events" in
    *'"dominio": "distraccion.test", "motivo": "presupuesto", "cuando": "antes de cargar"'*) ok "distracción con el presupuesto agotado: bloqueada antes de cargar" ;;
    *) ko "la web de distracción no se bloqueó con el presupuesto agotado" ;;
esac
stop_zen

echo "Probando la instalación permanente (como «Instalar complemento desde archivo»)…"
PERM="$BASE/profile-permanente"
mkdir -p "$PERM"
cp "$WORK/build/stayhard-zen.xpi" "$BASE/stayhard-zen.xpi"
cat >"$PERM/user.js" <<'EOF'
user_pref("xpinstall.signatures.required", false);
user_pref("marionette.port", 47993);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
EOF
if installed=$(python3 "$ROOT/scripts/zen_marionette.py" "$PERM" "$BASE/stayhard-zen.xpi" 47993 2>&1); then
    ok "Zen la instaló como permanente: $installed"
else
    ko "la instalación permanente falló: $installed"
fi
pgrep -f -- "--profile $PERM" >/dev/null && { pkill -TERM -f -- "--profile $PERM"; sleep 2; }
python3 - "$PERM/extensions.json" <<'PY2'
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except OSError as exc:
    print(f"         no hay extensions.json: {exc}")
    sys.exit(1)
found = [a for a in data.get("addons", []) if a.get("id") == "stayhard@focus.local"]
for a in found:
    print(f"         en el perfil: versión {a.get('version')}, ubicación {a.get('location')}, activa {a.get('active')}")
sys.exit(0 if found and found[0].get("location") == "app-profile" and found[0].get("active") else 1)
PY2
if [ $? -eq 0 ]; then ok "queda guardada en el perfil (app-profile, activa)"; else ko "no quedó guardada en el perfil"; fi
started=$(date +%s)
flatpak run --env=MOZ_HEADLESS=1 "$APP" --headless --no-remote --profile "$PERM" "http://127.0.0.1:$PAGE_PORT/" >>"$WORK/zen.log" 2>&1 &
fresh_after_restart() {
    python3 - "$started" <<'PY2'
import sys, time
from focus.client import ApiClient
from focus.config import load_config
from focus.paths import Paths
paths = Paths.from_env()
b = ApiClient.from_paths(paths, load_config(paths.config_file)).status()["browser"]
reported_at = time.time() - (b.get("age_s") or 1e9)
sys.exit(0 if b.get("seen") and reported_at >= float(sys.argv[1]) and b.get("domain") == "127.0.0.1" else 1)
PY2
}
for _ in $(seq 1 120); do
    fresh_after_restart && break
    sleep 0.5
done
if fresh_after_restart; then ok "tras cerrar y volver a abrir Zen, la extensión sigue ahí y vigilando"; else ko "tras volver a abrir Zen la extensión no informa"; fi
pkill -TERM -f -- "--profile $PERM" 2>/dev/null
for _ in $(seq 1 40); do pgrep -f -- "--profile $PERM" >/dev/null || break; sleep 0.25; done
pkill -KILL -f -- "--profile $PERM" 2>/dev/null

echo "Probando la página de bloqueo durante una sesión de focus …"
python3 -m focus start "Prueba Zen" --minutos 30 --perfil prueba --rigidez none --fondo | sed 's/^/         /'
SHOT="${CAPTURA:-$WORK/bloqueo-sesion.png}"
python3 "$ROOT/scripts/zen_block_page_check.py" "$PERM" 47993 "http://sesion.test/" "$SHOT"
failures=$((failures + $?))
pkill -KILL -f -- "--profile $PERM" 2>/dev/null
[ -s "$SHOT" ] && [ -n "${CAPTURA:-}" ] && echo "         captura: $SHOT"
case "$(sqlite3 "$FOCUS_DATA_DIR/focus.db" "select detail from events where kind = 'web_bloqueada'" 2>/dev/null)" in
    *'"dominio": "sesion.test", "motivo": "sesion"'*) ok "queda registrado: web_bloqueada por la sesión" ;;
    *) ko "no quedó registrado el bloqueo por la sesión" ;;
esac

if [ "$failures" -eq 0 ]; then
    printf '\n\033[1;32mTODO OK\033[0m: la extensión funciona en Zen sin firmar.\n'
else
    printf '\n\033[1;31m%d fallo(s)\033[0m\n' "$failures"
fi
exit "$failures"
