"""Prueba de punta a punta del panel web en un Zen aparte, sin ventana.

Arranca un vigilante aislado (puerto 47998, carpetas temporales, sin avisos) con
una semana de DATOS DE EJEMPLO, abre el panel en un Zen sin ventana con un perfil
temporal y lo maneja con Marionette como lo haría una persona: entra con el
enlace de un solo uso, mira la jornada, empieza una sesión desde el formulario,
la pausa, la para superando el desafío (una espera corta) y
prohíbe una web. No toca tu Zen, tu vigilante ni tus datos.

    python3 scripts/test_panel_e2e.py [--capturas DIR]

Con --capturas guarda cómo se ve (escritorio 1440 de ancho y móvil 390).
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_common import ROOT, Results, isolated_daemon, run, sql  # noqa: E402
from panel_demo import fill  # noqa: E402
from zen_marionette import Marionette  # noqa: E402

PORT = 47998
MARIONETTE_PORT = 47994
BASE = Path.home() / ".var/app/app.zen_browser.zen/cache/stayhard-panel-test"


def config_text() -> str:
    text = (ROOT / "focus" / "data" / "config.example.yaml").read_text(encoding="utf-8")
    text = text.replace("port: 47474", f"port: {PORT}")
    text = text.replace("challenges:\n", "challenges:\n  corta: {type: wait, minutes: 0.1}\n", 1)
    return text.replace("config_challenge: texto_y_espera", "config_challenge: corta")


def panel_url(work: Path) -> str:
    token = (work / "config" / "token").read_text(encoding="utf-8").strip()
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    conn.request("POST", "/api/panel/code", body="{}", headers={"Authorization": f"Bearer {token}"})
    return json.loads(conn.getresponse().read())["url"]


def other_window(work: Path, title: str, **changes: Any) -> None:
    """Lo que haría otra ventana: leer las tareas y guardar un cambio en una."""
    token = (work / "config" / "token").read_text(encoding="utf-8").strip()

    def api(method: str, path: str, body: Any = None) -> Any:
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        conn.request(method, path, body=body and json.dumps(body), headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        return json.loads(conn.getresponse().read())

    now = api("GET", "/api/tasks")
    doc = next(d for d in now["data"]["tasks"] if d["title"] == title)
    assert api("POST", "/api/tasks/save", {"base": now["rev"], "puts": [{"store": "tasks", "value": doc | changes}], "dels": []})["ok"]


class Page:
    def __init__(self, zen: Marionette) -> None:
        self.zen = zen

    def js(self, script: str) -> Any:
        return self.zen.command("WebDriver:ExecuteScript", {"script": script, "args": []})["value"]

    def wait(self, script: str, seconds: float = 15) -> Any:
        deadline = time.monotonic() + seconds
        while True:
            value = self.js(script)
            if value or time.monotonic() > deadline:
                return value
            time.sleep(0.3)

    def element(self, selector: str) -> str:
        found = self.zen.command("WebDriver:FindElement", {"using": "css selector", "value": selector})["value"]
        return next(iter(found.values()))

    def click(self, selector: str) -> None:
        self.zen.command("WebDriver:ElementClick", {"id": self.element(selector)})

    def type(self, selector: str, text: str) -> None:
        element = self.element(selector)
        self.zen.command("WebDriver:ElementClear", {"id": element})
        self.zen.command("WebDriver:ElementSendKeys", {"id": element, "text": text})

    def click_text(self, text: str, scope: str = "body") -> bool:
        """Pulsa el primer botón visible de `scope` cuyo texto es `text`."""
        return bool(
            self.js(
                f"""const b = [...document.querySelectorAll({json.dumps(scope + ' button')})]
                .find(x => x.textContent.trim().toLowerCase() === {json.dumps(text.lower())} && x.offsetParent !== null);
                if (b) b.click(); return Boolean(b);"""
            )
        )

    def viewport(self, width: int, height: int) -> None:
        """Que la PÁGINA mida eso (Zen tiene su barra de pestañas a un lado)."""
        self.zen.command("WebDriver:SetWindowRect", {"width": width + 400, "height": height + 200})
        extra_w, extra_h = self.js("return [window.outerWidth - window.innerWidth, window.outerHeight - window.innerHeight]")
        self.zen.command("WebDriver:SetWindowRect", {"width": width + extra_w, "height": height + extra_h})
        time.sleep(0.8)

    def shot(self, path: Path) -> None:
        data = self.zen.command("WebDriver:TakeScreenshot", {"full": True, "hash": False})["value"]
        path.write_bytes(base64.b64decode(data))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capturas", type=Path, help="carpeta donde guardar una captura de cada pantalla, a 1440 y a 390 px")
    args = parser.parse_args()
    r = Results()
    shutil.rmtree(BASE, ignore_errors=True)
    (BASE / "profile").mkdir(parents=True)
    (BASE / "profile" / "user.js").write_text(
        f'user_pref("marionette.port", {MARIONETTE_PORT});\nuser_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("datareporting.policy.dataSubmissionEnabled", false);\nuser_pref("toolkit.telemetry.enabled", false);\n',
        encoding="utf-8",
    )
    try:
        with isolated_daemon(config_text(), "stayhard-panel-") as (env, work):
            fill(work / "data" / "focus.db")  # una semana de datos de ejemplo
            r.ok(f"vigilante aislado en 127.0.0.1:{PORT} con datos de ejemplo")
            with Marionette(str(BASE / "profile"), MARIONETTE_PORT, screen=(2400, 1600)) as zen:
                page = Page(zen)
                zen.command("WebDriver:SetWindowRect", {"width": 1440, "height": 1000})
                zen.command("WebDriver:Navigate", {"url": panel_url(work)})
                url = page.js("return location.href")
                r.check(url.endswith("/panel/"), "el enlace de un solo uso entra y lleva al panel", url)
                ready = page.wait("return document.querySelectorAll('[data-tira] .tramo').length >= 2 && document.querySelector('#resumen-dia').textContent.includes('productivas')")
                r.check(bool(ready), "la jornada: tira del día con sus tramos y resumen")
                print("         " + page.js("return document.querySelector('.jornada-cabeza').innerText.replace(/\\n/g, ' · ')"))
                r.check(bool(page.js("return Boolean(document.querySelector('.ahora-linea'))")), "la línea roja de AHORA está en la tira")
                idle = page.js("return [document.querySelectorAll('[data-tira] .tramo.seg-idle').length, document.querySelector('#reparto').textContent.includes('inactivo')]")
                r.check(idle[0] > 0 and idle[1], "la inactividad se ve: su color en la tira y su total en Tiempo, Día", str(idle))
                cols = page.js("return document.querySelectorAll('[data-semana=mini] .semana-svg .hit').length")
                r.check(cols == 7, "la semana: 7 columnas", str(cols))
                extra = page.wait("return Boolean(document.querySelector('#objetivo .medidor') && document.querySelector('#racha .racha-num') && document.querySelector('#comparar .comparar-lista'))")
                r.check(bool(extra), "objetivo diario, racha y comparación con ayer")
                where = "return document.querySelector('#racha').parentNode.id + ' ' + document.querySelector('#objetivo').parentNode.id"
                r.check(page.js(where) == "dia-rejilla hoy-rejilla", "de serie, la racha está en Tiempo, Día, y el objetivo en Hoy", page.js(where))
                page.js("location.hash = '#ajustes'")
                page.wait("return document.querySelector('[data-panel=racha] input') !== null")
                page.js("document.querySelector('[data-panel=racha] input').click(); document.querySelector('#prefs-cuerpo button[type=submit]').click()")
                moved = page.wait("return document.querySelector('#hoy-rejilla > #racha') !== null", 10)
                r.check(bool(moved), "marcar la racha en Ajustes la trae a Hoy")
                page.js("location.hash = '#hoy'")
                again = page.js("return fetch(location.origin + '/panel/login?code=x').then(r => r.status)")
                r.check(again == 403, "un enlace inventado o usado no entra", str(again))

                # Sin clasificar: lo que no tiene regla sale en Hoy y se clasifica de un clic, gratis.
                listed = page.wait("return [...document.querySelectorAll('#sin-clasificar .clasif')].map(l => l.dataset.valor).join(' ')")
                r.check("chatgpt.com" in str(listed), "sin clasificar: lo que no tiene regla sale en Hoy", str(listed))
                page.click("#sin-clasificar summary")
                seen = page.wait("return document.querySelector('#sin-clasificar .clasif[data-valor=\"chatgpt.com\"]').offsetParent !== null", 5)
                r.check(bool(seen), "«Verlas una a una» abre la lista")
                page.js("document.querySelector('#sin-clasificar .clasif[data-valor=\"chatgpt.com\"] [data-categoria=productive]').click()")
                gone = page.wait("return !document.querySelector('#sin-clasificar .clasif[data-valor=\"chatgpt.com\"]')")
                toast = page.js("return document.querySelector('#avisos').textContent")
                r.check(bool(gone) and "productivo desde ya" in toast, "un clic: chatgpt.com, productivo al momento", toast)
                text = (work / "config" / "config.yaml").read_text(encoding="utf-8")
                r.check("domain: chatgpt.com\n    category: productive" in text and "# Reglas en orden" in text, "y queda como regla al final de config.yaml, con sus comentarios")

                # Una sesión de un clic desde Hoy.
                page.type("#f-rapida-nombre", "Prueba e2e")
                page.click("[data-sesion=corta] [data-minutos='25']")
                clock = page.wait("const c = document.querySelector('[data-sesion=corta] .reloj-sesion'); return c && /^(24|25):\\d\\d$/.test(c.textContent) && c.textContent")
                r.check(bool(clock), f"sesión de un clic (25 min); cuenta atrás {clock}")
                focus = page.wait("const h = document.querySelector('[data-tab=hoy]'); return h.classList.contains('en-sesion') && [getComputedStyle(document.querySelector('[data-semana=mini]')).display, getComputedStyle(document.querySelector('#viene')).display, getComputedStyle(document.querySelector('#presupuesto')).display]")
                r.check(focus == ["none", "none", "none"], "modo sesión: en Hoy solo queda la sesión (sin semana, ocio ni listas)", str(focus))
                r.check("Prueba e2e" in run(["status"], env), "el vigilante la tiene (focus status)")
                bracket = page.wait("return [...document.querySelectorAll('.corchete-txt')].some(t => t.textContent === 'PRUEBA E2E')", 40)
                r.check(bool(bracket), "la sesión sale como corchete encima de la tira, hasta su hora de fin")

                page.click_text("Pausar 5 min", "[data-sesion=corta]")
                paused = page.wait("return document.querySelector('[data-sesion=corta] .fase-pausa') !== null")
                r.check(bool(paused), "pausa: la tarjeta dice EN PAUSA")
                page.click_text("Volver ya", "[data-sesion=corta]")
                back = page.wait("return document.querySelector('[data-sesion=corta] .fase-pausa') === null && document.querySelector('[data-sesion=corta] .reloj-sesion') !== null")
                r.check(bool(back), "volver de la pausa")

                page.click_text("Rendirse", "[data-sesion=corta]")
                opened = page.wait("return document.querySelector('#friccion').open && document.querySelector('#espera') !== null")
                r.check(bool(opened), "rendirse antes de tiempo abre el desafío (una espera)")
                done = page.wait("return !document.querySelector('#friccion').open && document.querySelector('[data-sesion=corta] .arranque') !== null", 30)
                r.check(bool(done), "superada la espera, se acaba y vuelve «Sesión libre»")
                toast = page.js("return document.querySelector('#avisos').textContent")
                r.check("rendido" in toast, "aviso: te has rendido (queda registrado)", toast)
                reason = sql(work, "select end_reason from sessions where name = 'Prueba e2e'")
                r.check(reason == "parada", "SQLite: la sesión, parada", reason)
                log = sql(work, "select group_concat(result, ' ') from (select result from challenge_log order by id)")
                r.check(log.endswith("started passed"), "el desafío queda registrado", log)

                # Un cronómetro cumplido se termina gratis: sin espera ni desafío.
                run(["start", "Crono e2e", "--modo", "stopwatch", "--minimo", "0", "--fondo"], env)
                ready = page.wait("const b = [...document.querySelectorAll('[data-sesion=corta] button')].find(x => x.textContent.trim() === 'Terminar'); return b && !b.disabled", 15)
                r.check(bool(ready), "cronómetro: «Terminar» activo pasado el mínimo")
                page.click_text("Terminar", "[data-sesion=corta]")
                finished = page.wait("return !document.querySelector('#friccion').open && document.querySelector('[data-sesion=corta] .arranque') !== null", 15)
                toast = page.js("return document.querySelector('#avisos').textContent")
                r.check(bool(finished) and "Hecho" in toast, "terminado al momento, sin abrir ningún desafío", toast)
                after = sql(work, "select end_reason from sessions where name = 'Crono e2e'")
                now_log = sql(work, "select group_concat(result, ' ') from (select result from challenge_log order by id)")
                r.check(after == "completada" and now_log == log + " free", "SQLite: completada, y apuntado como gratis (ningún desafío)", f"{after} · {now_log}")

                # Reglas: prohibir una web.
                page.js("location.hash = '#reglas'")
                page.wait("return document.querySelector('#reglas-cuerpo input[name=domain]') !== null")
                page.type("#reglas-cuerpo input[name=domain]", "https://www.reddit.com/r/all")
                page.click("#reglas-cuerpo form.fila-form button")
                listed = page.wait("return [...document.querySelectorAll('.etiquetas li')].some(l => l.textContent === 'reddit.com')")
                r.check(bool(listed), "prohibir desde el panel: reddit.com en la lista")
                saved = "- reddit.com" in (work / "config" / "config.yaml").read_text(encoding="utf-8")
                r.check(saved, "y en config.yaml")

                # Límites: endurecer se aplica al momento; relajar queda pendiente y se paga con el desafío.
                page.js("location.hash = '#limites'")
                field = '#ajustes-cuerpo input[name="budget.max_earned_minutes"]'
                page.wait(f"return document.querySelector({json.dumps(field)}) !== null")
                page.type(field, "20")
                page.click("#ajustes-cuerpo .ajustes-pie button[type=submit]")
                toast = page.wait("const t = document.querySelector('#avisos').textContent; return t.includes('Guardado') && t")
                r.check("Se aplica" in str(toast), "Ajustes: bajar el ocio ganado se aplica al momento", str(toast))
                text = (work / "config" / "config.yaml").read_text(encoding="utf-8")
                r.check("  max_earned_minutes: 20\n" in text and "# Ganar minutos trabajando" in text, "y queda en config.yaml, con sus comentarios")
                time.sleep(2.5)  # que el formulario se vuelva a pintar con lo guardado
                field = '#ajustes-cuerpo input[name="budget.daily_minutes"]'
                page.type(field, "15")
                page.click("#ajustes-cuerpo .ajustes-pie button[type=submit]")
                pending = page.wait("return document.querySelector('#ajustes-cuerpo .pendiente') !== null", 15)
                r.check(bool(pending), "subir el ocio (de 0 a 15 min) queda pendiente")
                page.click_text("Aplicar (desafío)", "#ajustes-cuerpo")
                applied = page.wait("return !document.querySelector('#friccion').open && document.querySelector('#ajustes-cuerpo .pendiente') === null", 40)
                summary = sql(work, "select summary from config_changes where status = 'applied' order by id desc limit 1")
                r.check(bool(applied) and "de 0 a 15" in summary, "superado el desafío, se aplica", summary)

                # Sacar algo de distracción: 3 días de cuarentena (con el botón de aplicar apagado).
                page.js("location.hash = '#reglas'")
                page.wait("return document.querySelector('#clasificar-que') !== null")
                page.type("#clasificar-que", "youtube.com")
                time.sleep(0.6)  # lo que tarda una persona: la pantalla se relee mientras escribes
                page.js("document.querySelector('#reglas-cuerpo .bloque [data-categoria=neutral]').click()")
                toast = page.wait("const t = document.querySelector('#avisos').textContent; return t.includes('Cuarentena') && t", 10)
                r.check(bool(toast), "youtube.com a neutral: cuarentena de 3 días", str(toast))
                banner = page.wait("const b = document.querySelector('#reglas-cuerpo .pendiente-cuarentena'); return b && b.querySelector('.boton-fuerte').disabled && b.textContent", 10)
                r.check(bool(banner) and "En cuarentena" in str(banner), "Reglas: «En cuarentena», con la fecha y sin poder aplicarlo", str(banner)[:120])
                quarantined = sql(work, "select count(*) from quarantine")
                r.check(quarantined == "1", "SQLite: la cuarentena tiene su reloj", quarantined)

                # Las tareas: el mismo panel, guardadas en el mismo vigilante.
                page.js("window.fallos = []; for (const t of ['error', 'unhandledrejection']) window.addEventListener(t, e => window.fallos.push(String(e.message || e.reason)))")
                page.js("location.hash = '#hoy'; window.scrollTo(0, 0)")
                page.wait("return document.querySelector('#hoy-tareas .linea input') !== null", 10)
                page.type("#hoy-tareas .linea input", "Comprar pan 10min !hoy")
                page.click("#hoy-tareas .linea button[type=submit]")
                page.wait("const b = document.querySelector('#hoy-tareas [aria-expanded=false]'); if (b) b.click(); return Boolean(b)", 5)  # «Ver las N»
                in_plan = page.wait("return [...document.querySelectorAll('.plan-nombre')].some(b => b.textContent === 'Comprar pan')", 10)
                r.check(bool(in_plan), "escribir una tarea en Hoy la pone en el plan")
                time.sleep(1)
                kept = sql(work, "select count(*) from docs where store = 'tasks' and data like '%Comprar pan%'")
                r.check(kept == "1", "SQLite: la tarea está guardada", kept)

                # Dos ventanas a la vez, y vaciar una anotación desde su ficha.
                in_note = "select json_extract(data, '$.notes') from docs where json_extract(data, '$.title') = 'Medidas del salón'"
                page.js("location.hash = '#notas'")
                page.wait("return document.querySelector('.note-body') !== null", 10)
                page.click(".note-body")
                other_window(work, "Medidas del salón", notes="lo que ha escrito la otra")
                shown = page.wait("return document.querySelector('.note-body').value === 'lo que ha escrito la otra'", 10)
                time.sleep(1.5)
                kept = sql(work, in_note)
                r.check(bool(shown) and kept == "lo que ha escrito la otra", "con el cursor en una anotación, lo que escribe otra ventana llega y no se pisa", kept)
                page.click_text("archivo", ".note")
                page.type("#overlay .field + .field textarea", "x")
                page.zen.command("WebDriver:ElementSendKeys", {"id": page.element("#overlay .field + .field textarea"), "text": "\ue003"})
                time.sleep(1.2)
                page.click_text("cerrar", "#overlay")
                time.sleep(1.5)
                kept = sql(work, in_note)
                r.check(kept == "", "una anotación se puede vaciar desde su ficha", kept)
                shots = args.capturas
                if shots:
                    shots.mkdir(parents=True, exist_ok=True)
                sections = ["hoy", "tareas", "next", "waiting", "someday", "notas", "inbox", "proyectos", "proyectos/p1", "calendario", "habitos",
                            "dia", "semana", "sesiones", "review", "reglas", "horarios", "ajustes", "limites", "config", "datos", "claude"]
                for width, height in ((1440, 900), (390, 844)):
                    page.viewport(width, height)
                    size = page.js("return window.innerWidth")
                    r.check(size == width, f"la página mide {width} px de ancho", str(size))
                    wide, empty = [], []
                    for section in sections:
                        page.js(f"location.hash = '#{section}'; window.scrollTo(0, 0)")
                        time.sleep(0.6)
                        over, text = page.js("return [document.documentElement.scrollWidth - window.innerWidth, document.querySelector('main').innerText.trim().length]")
                        if over > 0:
                            wide.append(f"{section} {over}")
                        if text < 60:
                            empty.append(section)
                        if shots:
                            page.shot(shots / f"{section.replace('/', '-')}-{width}.png")
                    r.check(not empty, f"a {width} px, las {len(sections)} pantallas tienen contenido", ", ".join(empty))
                    r.check(not wide, f"a {width} px, ninguna se sale por los lados", ", ".join(wide))
                    page.js("location.hash = '#tablero'")
                    time.sleep(0.6)
                    menu, columns = page.js("""const m = document.querySelector('.barra nav').getBoundingClientRect();
                        return [Math.round(innerHeight - m.bottom), [...document.querySelectorAll('.col')].filter(c => c.offsetParent).length]""")
                    if width < 760:
                        r.check(menu == 0 and columns == 1, "en el móvil, el menú abajo y el tablero de columna en columna", f"{menu} {columns}")
                    else:
                        r.check(menu > 400 and columns == 5, "en el PC, el menú arriba y el tablero entero", f"{menu} {columns}")
                page.viewport(1440, 900)
                page.js("location.hash = '#hoy'; window.scrollTo(0, 0)")
                time.sleep(0.6)
                page.click(".losa .boton-fuerte")
                page.wait("return document.querySelector('[data-sesion=corta] .reloj-sesion') !== null", 10)
                task = sql(work, "select task_id from sessions order by id desc limit 1")
                r.check(task == "t3", "«Empezar» abre la sesión con esa tarea", task)
                if shots:
                    time.sleep(1)
                    page.shot(shots / "sesion-1440.png")
                    r.ok(f"capturas en {shots}")
                errors = page.js("return window.fallos")
                r.check(errors == [], "ningún error de JavaScript en todo el recorrido", str(errors))
    finally:
        shutil.rmtree(BASE, ignore_errors=True)
    return r.summary()


if __name__ == "__main__":
    sys.exit(main())
