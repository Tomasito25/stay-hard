#!/usr/bin/env bash
# Prueba la extensión de GNOME en un GNOME Shell aparte: sin pantalla
# (headless), con su propio bus D-Bus y con los ajustes en memoria.
# No toca tu sesión ni tus ajustes y no obliga a cerrar sesión.
# Úsalo cada vez que cambies gnome-extension/stayhard@focus.local/.
#
#   bash scripts/test-gnome-extension.sh
#
# Qué comprueba: que GNOME carga la extensión, que publica org.stayhard.Shell,
# que ve ventanas de prueba (zenity y el Editor de texto), que el demonio las
# entiende (python3 -m focus probe), que sabe minimizarlas y cerrarlas y que un
# vigilante de prueba minimiza solo una app de la lista prohibida.

set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UUID="stayhard@focus.local"

if [ "${STAYHARD_INNER:-}" != "1" ]; then
    available_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    if [ "$available_mb" -lt 500 ]; then
        echo "Solo hay ${available_mb} MB de RAM libres; cierra algo y vuelve a probar (hacen falta ~500 MB)."
        exit 1
    fi
    WORK="$(mktemp -d "${TMPDIR:-/tmp}/stayhard-gnome-test.XXXXXX")"
    cleanup() {
        # Cierra cualquier proceso que haya quedado de la sesión aislada
        # (todos llevan la marca STAYHARD_TEST_MARK en su entorno).
        for pid in $(pgrep -u "$(id -u)"); do
            if { tr '\0' '\n' <"/proc/$pid/environ"; } 2>/dev/null | grep -qx "STAYHARD_TEST_MARK=$WORK"; then
                kill "$pid" 2>/dev/null
            fi
        done
        rm -rf "$WORK"
    }
    trap cleanup EXIT
    mkdir -p "$WORK/data/gnome-shell/extensions" "$WORK/config" "$WORK/cache" "$WORK/state"
    # Su propia carpeta de ejecución: si no, los servicios de la sesión aislada (p. ej. el portal
    # de documentos de Flatpak) se montarían sobre los de tu sesión en /run/user/… y los romperían.
    mkdir -m 700 "$WORK/runtime"
    cp -r "$ROOT/gnome-extension/$UUID" "$WORK/data/gnome-shell/extensions/"
    # Los mensajes de los servicios de la sesión aislada van a un registro aparte.
    env -u WAYLAND_DISPLAY -u DISPLAY -u XDG_SESSION_ID \
        STAYHARD_INNER=1 STAYHARD_TEST_MARK="$WORK" \
        XDG_DATA_HOME="$WORK/data" XDG_CONFIG_HOME="$WORK/config" \
        XDG_CACHE_HOME="$WORK/cache" XDG_STATE_HOME="$WORK/state" XDG_RUNTIME_DIR="$WORK/runtime" \
        GSETTINGS_BACKEND=memory NO_AT_BRIDGE=1 \
        timeout 180 dbus-run-session -- bash "$0" "$WORK" 2>"$WORK/session.log"
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "── Últimas líneas del registro de la sesión aislada ──"
        tail -n 25 "$WORK/session.log"
        echo "── Registro de GNOME Shell ──"
        tail -n 25 "$WORK/gnome-shell.log" 2>/dev/null
    fi
    exit $status
fi

# ── Dentro de la sesión aislada ────────────────────────────────────────
WORK="$1"
WL="stayhard-test-$$"
LOG="$WORK/gnome-shell.log"
failures=0
ok() { printf '  \033[1;32mOK\033[0m     %s\n' "$1"; }
ko() { printf '  \033[1;31mFALLO\033[0m  %s\n' "$1"; failures=$((failures + 1)); }

has_name() {
    gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
        --method org.freedesktop.DBus.NameHasOwner "$1" 2>/dev/null | grep -q true
}
# wait_for SEGUNDOS orden…  → repite la orden hasta que funcione o se acabe el tiempo
wait_for() {
    local tries=$(($1 * 4)); shift
    while ! "$@"; do
        tries=$((tries - 1))
        [ "$tries" -le 0 ] && return 1
        sleep 0.25
    done
}
ext() { # ext Método [argumento]
    gdbus call --session --dest org.stayhard.Shell --object-path /org/stayhard/Shell \
        --method "org.stayhard.Shell.$1" "${@:2}" 2>&1
}
# Saca un campo del JSON que devuelve la extensión: json_field '(…,)' 'window.title'
json_field() {
    python3 -c '
import ast, json, sys
data = json.loads(ast.literal_eval(sys.argv[1])[0])
for key in sys.argv[2].split("."):
    data = data.get(key) if isinstance(data, dict) else None
print(json.dumps(data))' "$1" "$2"
}
focused_title_is() { [ "$(json_field "$(ext GetFocusedWindow)" window.title)" = "\"$1\"" ]; }

echo "Arrancando un GNOME Shell aislado (sin pantalla)…"
gnome-shell --headless --wayland --no-x11 --virtual-monitor 1280x800 --wayland-display "$WL" >"$LOG" 2>&1 &
SHELL_PID=$!

if wait_for 60 has_name org.gnome.Shell; then
    ok "GNOME Shell $(gnome-shell --version | awk '{print $3}') aislado en marcha (pid $SHELL_PID)"
else
    ko "GNOME Shell no arrancó. Últimas líneas del registro:"
    tail -n 20 "$LOG"
    kill "$SHELL_PID" 2>/dev/null
    exit 1
fi

gnome-extensions enable "$UUID" 2>&1
if wait_for 15 has_name org.stayhard.Shell; then
    ok "extensión cargada: publica org.stayhard.Shell"
else
    ko "la extensión no publicó org.stayhard.Shell"
    gnome-extensions info "$UUID" 2>&1 | sed 's/^/         /'
fi

api=$(gdbus call --session --dest org.stayhard.Shell --object-path /org/stayhard/Shell \
    --method org.freedesktop.DBus.Properties.Get org.stayhard.Shell ApiVersion 2>&1)
[ "$api" = "(<uint32 1>,)" ] && ok "ApiVersion = 1" || ko "ApiVersion inesperada: $api"

reply=$(ext GetFocusedWindow)
[ "$(json_field "$reply" window)" = "null" ] && ok "sin ventanas: window = null" || ko "sin ventanas esperaba null: $reply"
[ "$(json_field "$reply" locked)" = "false" ] && ok "pantalla no bloqueada" || ko "locked inesperado: $reply"

# Primera ventana de la lista que cumple una condición (Python sobre «w»).
find_window() {
    python3 -c '
import ast, json, sys
for w in json.loads(ast.literal_eval(sys.argv[1])[0])["windows"]:
    if eval(sys.argv[2], {}, {"w": w}):
        print(json.dumps(w))
        sys.exit(0)
sys.exit(1)' "$(ext ListWindows)" "$1"
}
show_fields() {
    for field in app_id wm_class sandboxed_app_id client type transient can_minimize pid; do
        printf '         %-17s %s\n' "$field" "$(json_field "$1" "window.$field")"
    done
}

# ── Ventana 1: un diálogo (zenity) ──────────────────────────────────────
WAYLAND_DISPLAY="$WL" GDK_BACKEND=wayland zenity --info --title="STAY HARD prueba" --text="Ventana de prueba" >/dev/null 2>&1 &
ZENITY_PID=$!
reply=""
if wait_for 20 focused_title_is "STAY HARD prueba"; then
    reply=$(ext GetFocusedWindow)
    ok "ve el diálogo de prueba (zenity) enfocado"
    show_fields "$reply"
    [ "$(json_field "$reply" window.pid)" = "$ZENITY_PID" ] && ok "el pid coincide con el de zenity" \
        || ko "pid distinto al de zenity ($ZENITY_PID)"
else
    ko "no vio la ventana de prueba: $(ext GetFocusedWindow)"
fi

probe=$(PYTHONPATH="$ROOT" python3 -m focus probe 2>&1)
if printf '%s' "$probe" | grep -q "STAY HARD prueba"; then
    ok "el demonio (focus probe) entiende la respuesta:"
    printf '%s\n' "$probe" | sed 's/^/         /'
else
    ko "focus probe no vio la ventana:"
    printf '%s\n' "$probe" | sed 's/^/         /'
fi

idle=$(gdbus call --session --dest org.gnome.Mutter.IdleMonitor --object-path /org/gnome/Mutter/IdleMonitor/Core \
    --method org.gnome.Mutter.IdleMonitor.GetIdletime 2>&1)
[[ "$idle" =~ ^\(uint64\ [0-9]+,\)$ ]] && ok "inactividad de Mutter responde: $idle" || ko "IdleMonitor: $idle"

find_window 'w["title"] == "STAY HARD prueba"' >/dev/null && ok "ListWindows incluye el diálogo" || ko "ListWindows: $(ext ListWindows)"

# Se pide en mayúsculas para comprobar que da igual cómo se escriba el nombre.
result=$(ext MinimizeApp ZENITY)
if [ "$result" = "(1,)" ]; then
    ok "MinimizeApp ZENITY minimizó el diálogo"
elif [ "$(json_field "$reply" window.can_minimize)" = "false" ]; then
    ok "MinimizeApp ZENITY no lo minimiza: ese diálogo no admite minimizarse (esperado)"
else
    ko "MinimizeApp ZENITY devolvió $result"
fi
result=$(ext CloseApp ZENITY)
[ "$result" = "(1,)" ] && ok "CloseApp ZENITY pidió cerrar 1 ventana" || ko "CloseApp ZENITY devolvió $result"
zenity_gone() { ! kill -0 "$ZENITY_PID" 2>/dev/null; }
wait_for 10 zenity_gone && ok "zenity se cerró" || { ko "zenity sigue abierto"; kill "$ZENITY_PID" 2>/dev/null; }

# ── Ventana 2: una ventana normal (Editor de texto de GNOME) ──────────────
WAYLAND_DISPLAY="$WL" GDK_BACKEND=wayland gnome-text-editor --standalone >/dev/null 2>&1 &
EDITOR_PID=$!
editor_focused() { [ "$(json_field "$(ext GetFocusedWindow)" window.pid)" = "$EDITOR_PID" ]; }
if wait_for 40 editor_focused; then
    reply=$(ext GetFocusedWindow)
    ok "ve el editor de texto enfocado"
    show_fields "$reply"
    key=$(json_field "$reply" window.app_id | tr -d '"')
    case "$key" in null|window:*) key=$(json_field "$reply" window.wm_class | tr -d '"') ;; esac
    result=$(ext MinimizeApp "$key")
    [ "$result" = "(1,)" ] && ok "MinimizeApp $key minimizó 1 ventana" || ko "MinimizeApp $key devolvió $result"
    editor_minimized() { find_window "w['pid'] == $EDITOR_PID and w['minimized']" >/dev/null; }
    wait_for 5 editor_minimized && ok "el editor consta como minimizado" || ko "el editor no aparece minimizado"
    editor_focused && ko "el editor sigue enfocado tras minimizarlo" || ok "tras minimizarlo ya no está enfocado"
    result=$(ext CloseApp "$key")
    [ "$result" = "(1,)" ] && ok "CloseApp $key pidió cerrar 1 ventana" || ko "CloseApp $key devolvió $result"
    editor_gone() { ! kill -0 "$EDITOR_PID" 2>/dev/null; }
    wait_for 10 editor_gone && ok "el editor se cerró" || { ko "el editor sigue abierto"; kill "$EDITOR_PID" 2>/dev/null; }
else
    ko "no vio el editor de texto: $(ext GetFocusedWindow)"
    kill "$EDITOR_PID" 2>/dev/null
fi

none=$(ext MinimizeApp app.que.no.existe)
[ "$none" = "(0,)" ] && ok "una app inexistente devuelve 0" || ko "app inexistente devolvió $none"

# ── Bloqueo de apps (fase 3): un vigilante de prueba dentro de esta sesión aislada ──
DWORK="$WORK/vigilante"
mkdir -p "$DWORK/config"
cat >"$DWORK/config/config.yaml" <<'EOF'
server: {port: 47992}
blocked:
  apps: [org.gnome.TextEditor]
EOF
FOCUS_CONFIG_DIR="$DWORK/config" FOCUS_DATA_DIR="$DWORK/data" FOCUS_RUNTIME_DIR="$DWORK/run" FOCUS_NOTIFY=0 \
    PYTHONPATH="$ROOT" python3 -m focus daemon >"$DWORK/daemon.log" 2>&1 &
DAEMON_PID=$!
WAYLAND_DISPLAY="$WL" GDK_BACKEND=wayland gnome-text-editor --standalone >/dev/null 2>&1 &
BLOCKED_PID=$!
blocked_minimized() { find_window "w['pid'] == $BLOCKED_PID and w['minimized']" >/dev/null; }
if wait_for 40 blocked_minimized; then
    ok "el vigilante minimizó la app prohibida (Editor de texto) en cuanto apareció"
else
    ko "el vigilante no minimizó la app prohibida"
    tail -n 15 "$DWORK/daemon.log" | sed 's/^/         /'
fi
sleep 1.5  # deja al vigilante apuntar el evento
events=$(sqlite3 "$DWORK/data/focus.db" "select detail from events where kind = 'app_bloqueada'" 2>/dev/null)
case "$events" in
    *'"app": "org.gnome.TextEditor", "accion": "minimize", "motivo": "prohibido"'*) ok "queda registrado: app_bloqueada (minimize, prohibido)" ;;
    *) ko "no quedó registrado el bloqueo: $events" ;;
esac
kill "$DAEMON_PID" "$BLOCKED_PID" 2>/dev/null
wait "$DAEMON_PID" 2>/dev/null

# ── Vigilar la vigilancia (fase 7): si desactivan la extensión, el vigilante la vuelve a activar ──
# Un vigilante «de servicio» (FOCUS_SERVICE=1) dentro de esta sesión aislada. Sin INVOCATION_ID,
# para que no toque las unidades de systemd de tu usuario: solo la extensión de este GNOME aparte.
GWORK="$WORK/guardia"
mkdir -p "$GWORK/config"
printf 'server: {port: 47989}\n' >"$GWORK/config/config.yaml"
env -u INVOCATION_ID FOCUS_SERVICE=1 FOCUS_CONFIG_DIR="$GWORK/config" FOCUS_DATA_DIR="$GWORK/data" \
    FOCUS_RUNTIME_DIR="$GWORK/run" FOCUS_NOTIFY=0 PYTHONPATH="$ROOT" python3 -m focus daemon >"$GWORK/daemon.log" 2>&1 &
GUARD_PID=$!
ext_active() { gnome-extensions info "$UUID" 2>/dev/null | grep -qE "(State|Estado): (ACTIVE|ENABLED)"; }
guard_up() { grep -q "en marcha" "$GWORK/daemon.log" 2>/dev/null; }
wait_for 30 guard_up && ok "vigilante «de servicio» en marcha dentro de la sesión aislada" || ko "el vigilante de la guardia no arrancó"
sleep 2
gnome-extensions disable "$UUID" 2>&1
if wait_for 5 ext_active; then ko "la extensión no llegó a desactivarse (la prueba no vale)"; else ok "extensión desactivada a mano (gnome-extensions disable)"; fi
if wait_for 30 ext_active; then
    ok "el vigilante la volvió a activar sola"
else
    ko "el vigilante no la reactivó"
    tail -n 15 "$GWORK/daemon.log" | sed 's/^/         /'
fi
user_ext() { gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
    --method org.freedesktop.DBus.Properties.Get org.gnome.Shell.Extensions UserExtensionsEnabled 2>/dev/null; }
gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
    --method org.freedesktop.DBus.Properties.Set org.gnome.Shell.Extensions UserExtensionsEnabled "<false>" >/dev/null 2>&1
[ "$(user_ext)" = "(<false>,)" ] && ok "todas las extensiones de usuario desactivadas a mano" || ko "no se pudieron desactivar todas: $(user_ext)"
user_on() { [ "$(user_ext)" = "(<true>,)" ] && ext_active; }
if wait_for 30 user_on; then ok "el vigilante volvió a encender las extensiones (y la suya funciona)"; else ko "siguen apagadas: $(user_ext)"; fi
sleep 1.5
fixes=$(sqlite3 "$GWORK/data/focus.db" "select count(*) from events where kind = 'extension_gnome_reparada'" 2>/dev/null)
[ "${fixes:-0}" -ge 2 ] && ok "queda registrado: extension_gnome_reparada ($fixes veces)" || ko "registro: ${fixes:-0} reparaciones"
kill "$GUARD_PID" 2>/dev/null
wait "$GUARD_PID" 2>/dev/null

rss=$(ps -o rss= -p "$SHELL_PID" 2>/dev/null | awk '{print int($1/1024)}')
echo "  (memoria del GNOME Shell aislado: ${rss:-?} MB)"

if grep -i -E "stayhard|focus\.local" "$LOG" | grep -i -E "error|exception|warning" >/dev/null; then
    ko "el registro de GNOME Shell menciona la extensión:"
    grep -i -E "stayhard|focus\.local" "$LOG" | sed 's/^/         /'
else
    ok "sin errores de la extensión en el registro de GNOME Shell"
fi

kill "$SHELL_PID" 2>/dev/null
wait "$SHELL_PID" 2>/dev/null

if [ "$failures" -eq 0 ]; then
    printf '\n\033[1;32mTODO OK\033[0m: la extensión funciona en GNOME Shell aislado.\n'
else
    printf '\n\033[1;31m%d fallo(s)\033[0m. Registro completo: %s (se borra al salir)\n' "$failures" "$LOG"
fi
exit "$failures"
