// STAY HARD — extensión mínima de GNOME Shell (GNOME 50).
//
// Qué hace: publica en el bus de sesión (D-Bus) el servicio «org.stayhard.Shell».
// El demonio `focus` lo consulta cada segundo para saber qué ventana tienes
// delante. También puede minimizar o cerrar las ventanas de una app, algo que
// en Wayland un programa normal no puede hacer.
//
// Qué NO hace: no usa la red, no guarda nada y no toma decisiones. Toda la
// lógica vive en el demonio. Se mantiene pequeña a propósito: en Wayland, cada
// cambio en este archivo obliga a cerrar sesión y volver a entrar.
//
// Sigue activa con la pantalla bloqueada («unlock-dialog» en metadata.json)
// para poder decirle al demonio que la pantalla está bloqueada.

import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const BUS_NAME = 'org.stayhard.Shell';
const OBJECT_PATH = '/org/stayhard/Shell';
// Súbelo si cambia lo que devuelven los métodos: el demonio lo comprueba.
const API_VERSION = 1;

const IFACE_XML = `
<node>
  <interface name="org.stayhard.Shell">
    <property name="ApiVersion" type="u" access="read"/>
    <method name="GetFocusedWindow">
      <arg type="s" name="json" direction="out"/>
    </method>
    <method name="ListWindows">
      <arg type="s" name="json" direction="out"/>
    </method>
    <method name="MinimizeApp">
      <arg type="s" name="app" direction="in"/>
      <arg type="i" name="count" direction="out"/>
    </method>
    <method name="CloseApp">
      <arg type="s" name="app" direction="in"/>
      <arg type="i" name="count" direction="out"/>
    </method>
  </interface>
</node>`;

// Solo se actúa sobre ventanas «de verdad» (no menús, tooltips ni el escritorio).
const ACTIONABLE_TYPES = new Set([
    Meta.WindowType.NORMAL,
    Meta.WindowType.DIALOG,
    Meta.WindowType.MODAL_DIALOG,
    Meta.WindowType.UTILITY,
]);

function normalize(id) {
    if (!id)
        return null;
    const s = String(id).trim().toLowerCase();
    return s.endsWith('.desktop') ? s.slice(0, -'.desktop'.length) : s;
}

function enumName(enumObject, value) {
    for (const [name, v] of Object.entries(enumObject)) {
        if (v === value)
            return name;
    }
    return String(value);
}

function windowApp(win) {
    return Shell.WindowTracker.get_default().get_window_app(win);
}

function describe(win) {
    const app = windowApp(win);
    return {
        id: win.get_id(),
        app_id: app ? app.get_id() : null,
        app_name: app ? app.get_name() : null,
        wm_class: win.get_wm_class(),
        wm_class_instance: win.get_wm_class_instance(),
        sandboxed_app_id: win.get_sandboxed_app_id(),
        gtk_app_id: win.get_gtk_application_id(),
        title: win.get_title(),
        pid: win.get_pid(),
        client: win.get_client_type() === Meta.WindowClientType.WAYLAND ? 'wayland' : 'x11',
        type: enumName(Meta.WindowType, win.get_window_type()),
        transient: Boolean(win.get_transient_for()),
        can_minimize: win.can_minimize(),
        minimized: win.minimized,
        fullscreen: win.is_fullscreen(),
    };
}

// Todos los nombres con los que se puede pedir actuar sobre una ventana.
function identifiers(win) {
    const app = windowApp(win);
    return [
        app ? app.get_id() : null,
        win.get_wm_class(),
        win.get_wm_class_instance(),
        win.get_sandboxed_app_id(),
        win.get_gtk_application_id(),
    ].map(normalize).filter(Boolean);
}

function actionableWindows() {
    return global.display.list_all_windows()
        .filter(win => ACTIONABLE_TYPES.has(win.get_window_type()));
}

function appWindows(key) {
    const wanted = normalize(key);
    if (!wanted)
        return [];
    return actionableWindows().filter(win => identifiers(win).includes(wanted));
}

function isLocked() {
    return Boolean(Main.sessionMode.isLocked || Main.screenShield?.locked);
}

class StayHardService {
    get ApiVersion() {
        return API_VERSION;
    }

    GetFocusedWindow() {
        const win = global.display.get_focus_window();
        return JSON.stringify({
            api: API_VERSION,
            locked: isLocked(),
            overview: Main.overview.visible,
            window: win ? describe(win) : null,
        });
    }

    ListWindows() {
        return JSON.stringify({
            api: API_VERSION,
            windows: actionableWindows().map(describe),
        });
    }

    MinimizeApp(app) {
        // Se minimizan las ventanas principales aunque no tengan botón de
        // minimizar (p. ej. diálogos); las que dependen de otra se van con ella.
        let count = 0;
        for (const win of appWindows(app)) {
            if (win.minimized || win.get_transient_for())
                continue;
            win.minimize();
            if (win.minimized)
                count++;
        }
        return count;
    }

    CloseApp(app) {
        const wins = appWindows(app);
        const now = global.get_current_time();
        for (const win of wins)
            win.delete(now);
        return wins.length;
    }
}

export default class StayHardExtension extends Extension {
    enable() {
        this._service = new StayHardService();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE_XML, this._service);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
        this._nameId = Gio.bus_own_name_on_connection(
            Gio.DBus.session, BUS_NAME, Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        if (this._nameId) {
            Gio.bus_unown_name(this._nameId);
            this._nameId = 0;
        }
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
        this._service = null;
    }
}
