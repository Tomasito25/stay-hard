"""Prueba de punta a punta de las sesiones de focus, con la
orden `focus` de verdad en una terminal de verdad (pty).

Arranca un vigilante aislado (carpetas temporales, puerto 47997, sin avisos en
el escritorio). Empieza una sesión contestando a las preguntas como lo haría
una persona, la mira en directo, intenta pararla (es locked), la pausa, espera a que acabe sola y comprueba el resumen; luego
para un cronómetro superando el desafío. Tarda unos 2 minutos.
No toca tu vigilante ni tus datos.

    python3 scripts/test_sessions_e2e.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_common import Results, Terminal, isolated_daemon, run, sql  # noqa: E402
from test_friction_e2e import answer_math  # noqa: E402

PORT = 47997
# Sin congelar por inactividad: la prueba vale aunque nadie toque el ordenador mientras corre.
CONFIG = f"""server: {{port: {PORT}}}
challenges:
  corta: {{type: wait, minutes: 0.1}}
  cuentas: {{type: math, problems: 2, level: 1}}
  prueba: {{type: combo, steps: [corta, cuentas]}}
friction: {{config: challenge, config_challenge: prueba}}
sessions: {{max_pauses: 1, max_pause_minutes: 1, stopwatch_min_minutes: 0, idle_pause_minutes: 0}}
"""


def main() -> int:
    r = Results()
    with isolated_daemon(CONFIG, "stayhard-sesiones-") as (env, work):
        r.ok(f"vigilante aislado en 127.0.0.1:{PORT}")

        # 1. Empezar contestando a las preguntas (lo que hace el icono).
        term = Terminal(["start", "--preguntar"], env)
        term.read_until(r"Modo: 1 temporizador.*?\]: $")
        term.type("")  # Intro: temporizador
        term.read_until(r"Nombre \[Focus\]: $")
        term.type("Tema 4")
        term.read_until(r"Minutos \[50\]: $")
        term.type("1")
        term.read_until(r"Perfil de bloqueo .*?\[estudio\]: $")
        term.type("")
        term.read_until(r"Rigidez \(none, delay, challenge, locked\) \[challenge\]: $")
        term.type("locked")
        term.read_until(r"Sesión en marcha: «Tema 4»: temporizador de 1 min, perfil estudio, locked")
        r.ok("sesión empezada contestando a las preguntas")
        term.read_until(r"SESIÓN EN MARCHA.*QUEDAN 00:\d\d", timeout=10)
        r.ok("la vista en directo cuenta atrás")

        # 2. Mientras dura, desde otra terminal.
        out = run(["stop"], env)
        r.check("es locked" in out and "acaba a las" in out, "focus stop: imposible, es locked", out)
        out = run(["quit"], env)
        r.check("no se puede parar" in out and "tu sesión «Tema 4» es locked" in out, "focus quit: rechazado por la sesión", out)
        out = run(["status"], env)
        r.check("«Tema 4»: quedan" in out, "focus status enseña la sesión", out)
        out = run(["pause", "1"], env)
        r.check("Pausa de 1 min" in out and "no te quedan más" in out, "focus pause 1: pausa (la única)", out)
        term.forget()
        term.read_until(r"EN PAUSA · vuelve sola en", timeout=5)
        r.ok("la vista en directo lo enseña: EN PAUSA")
        out = run(["pause"], env)
        r.check("ya está en pausa" in out, "otra pausa encima: no", out)
        out = run(["resume"], env)
        r.check("De vuelta a «Tema 4»" in out, "focus resume: vuelve antes de tiempo", out)
        out = run(["pause"], env)
        r.check("ya has gastado la única pausa" in out, "sin pausas que gastar: no", out)
        term.forget()
        term.read_until(r"QUEDAN 00:\d\d", timeout=5)

        # 3. Acaba sola: la vista enseña el resumen y se cierra en limpio.
        term.read_until(r"SESIÓN TERMINADA\n.*«Tema 4» HECHA.*de uso · productivo", timeout=120)
        r.ok("acaba sola: HECHA, con su resumen")
        r.check(term.wait() == 0, "la vista termina en limpio")
        out = run(["today"], env)
        r.check("SESIONES" in out and "Tema 4" in out and "hecha" in out, "focus today: la sesión, hecha", out)

        # 4. Un cronómetro: antes del mínimo no hay salida; cumplido, terminarlo es gratis y al momento.
        out = run(["start", "Bloque", "--modo", "stopwatch", "--minimo", "0.1", "--rigidez", "locked", "--fondo"], env)
        r.check("cronómetro" in out and "locked" in out, "cronómetro locked con un mínimo (6 s)", out)
        out = run(["start", "--modo", "stopwatch", "--fondo"], env)
        r.check("ya hay una sesión" in out, "solo una sesión a la vez", out)
        out = run(["stop"], env)
        r.check("te comprometiste a" in out and "faltan" in out, "focus stop antes del mínimo: imposible (dice cuánto falta)", out)
        time.sleep(7)  # que se cumpla el mínimo de verdad
        out = run(["stop"], env)
        r.check("Hecho: «Bloque»" in out, "cumplido el mínimo: focus stop termina gratis, sin desafío", out)
        out = run(["session", "--una-vez"], env)
        r.check("No hay ninguna sesión" in out and "Bloque" in out and "HECHA" in out, "focus session: ninguna en marcha, enseña la última (HECHA)", out)

        # 5. Lo que queda en SQLite.
        sessions = sql(work, "select group_concat(name || ':' || end_reason, ' ') from (select * from sessions order by id)")
        print(f"         sesiones: {sessions}")
        r.check(sessions == "Tema 4:completada Bloque:completada", "SQLite: las dos sesiones, hechas", sessions)
        pauses = sql(work, "select count(*) || ' ' || sum(ended_at is not null) from session_pauses")
        r.check(pauses == "1 1", "SQLite: la pausa, cerrada", pauses)
        history = sql(work, "select group_concat(result, ' ') from (select result from challenge_log order by id)")
        print(f"         registro de desafíos: {history}")
        r.check(history.startswith("refused") and "started" not in history and history.endswith("refused free"), "intentos registrados, y terminar sin ningún desafío", history)
    return r.summary()


if __name__ == "__main__":
    sys.exit(main())
