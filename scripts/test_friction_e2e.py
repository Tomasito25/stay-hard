"""Prueba de punta a punta de horarios y desafíos con la orden `focus` de verdad.

Arranca un vigilante aislado (carpetas temporales, puerto 47995, sin avisos en
el escritorio) y maneja `python3 -m focus …` en una terminal de verdad (pty),
tecleando como lo haría una persona. No toca tu vigilante ni tus datos.

    python3 scripts/test_friction_e2e.py
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_common import Results, Terminal, isolated_daemon, run, sql  # noqa: E402

PORT = 47995
CONFIG = f"""server: {{port: {PORT}}}
browsers: [app.zen_browser.zen]
budget: {{daily_minutes: 45}}
challenges:
  corta: {{type: wait, minutes: 0.1}}
  copiar: {{type: copy_text, words: 8}}
  cuentas: {{type: math, problems: 2, level: 1}}
  prueba: {{type: combo, steps: [corta, copiar, cuentas]}}
friction: {{config: challenge, config_challenge: prueba}}
"""


def main() -> int:
    r = Results()
    with isolated_daemon(CONFIG, "stayhard-friccion-") as (env, work):
        r.ok(f"vigilante aislado en 127.0.0.1:{PORT}")
        now = datetime.now()
        day = ("lun", "mar", "mie", "jue", "vie", "sab", "dom")[now.weekday()]
        start = (now - timedelta(minutes=1)).strftime("%H:%M")
        end = (now + timedelta(minutes=30)).strftime("%H:%M")
        out = run(["schedule", "add", "Encierro", day, start, end, "--perfil", "estudio", "--rigidez", "locked"], env)
        r.check("creado" in out, "crear un horario locked es gratis", out)
        time.sleep(1.5)
        out = run(["status"], env)
        r.check("«Encierro» ACTIVO" in out, "«Encierro» sale ACTIVO en focus status", out)

        out = run(["schedule", "rm", "1"], env)
        r.check("locked" in out and "no hay forma" in out, "borrarlo mientras está activo: imposible", out)
        out = run(["quit"], env)
        r.check("no se puede parar" in out, "focus quit: rechazado por el horario locked", out)

        config_file = work / "config" / "config.yaml"
        config_file.write_text(config_file.read_text(encoding="utf-8").replace("daily_minutes: 45", "daily_minutes: 90"))
        time.sleep(2)
        out = run(["status"], env)
        r.check("Pendiente" in out and "sube los minutos" in out, "subir los minutos queda pendiente", out)
        out = run(["config", "apply"], env)
        r.check("es locked" in out, "config apply: rechazado mientras dura el locked", out)

        # Fuera del locked: otro horario con desafío, y quitarlo en una terminal de verdad.
        out = run(["schedule", "add", "Tarde", "dom", "18:00", "20:00", "--rigidez", "challenge", "--desafio", "prueba"], env)
        r.check("creado" in out, "segundo horario creado", out)
        term = Terminal(["schedule", "rm", "2"], env)
        term.read_until(r"Paso 1 de 3")
        term.read_until(r"Paso 2 de 3", timeout=20)
        r.ok("espera obligatoria superada (con la ventana abierta)")
        text = " ".join(term.read_until(r"pegar no vale.*?\n\n(.*?)\n\n", timeout=10).group(1).split())
        time.sleep(len(text.split()) * 0.5 + 0.5)  # a velocidad humana
        term.type(text)
        term.read_until(r"Paso 3 de 3")
        r.ok("texto copiado a mano")
        answer_math(term, 2)
        term.read_until(r"borrado")
        code = term.wait()
        r.check(code == 0, "cuentas resueltas: horario borrado tras el desafío", f"salida {code}")
        out = run(["schedule", "list"], env)
        r.check("Tarde" not in out and "Encierro" in out, "ya no aparece en la lista", out)
        history = sql(work, "select group_concat(result, ' ') from (select result from challenge_log order by id)")
        print(f"         registro de desafíos: {history}")
        r.check(history.count("refused") >= 2 and history.endswith("started passed"), "todo queda registrado", history)

        # Clasificar desde la terminal: lo nuevo y lo que endurece, gratis y al momento;
        # sacar algo de distracción, 3 días de cuarentena (y deshacerlo no cuesta nada).
        out = run(["clasificar", "chatgpt.com", "productivo"], env)
        r.check("productivo desde ya" in out, "focus clasificar chatgpt.com productivo: gratis y al momento", out)
        out = run(["clasificar", "reddit.com", "distraccion"], env)
        r.check("distracción desde ya" in out, "focus clasificar reddit.com distraccion: gratis", out)
        out = run(["clasificar", "reddit.com", "neutral"], env)
        r.check("Cuarentena de 3 días" in out, "sacar reddit.com de distracción: cuarentena de 3 días", out)
        out = run(["status"], env)
        r.check("Cuarentena" in out and "«reddit.com» pasa de distracción a neutral" in out and "dentro de" in out, "focus status: qué está en cuarentena y cuánto falta", out)
        out = run(["config", "revert"], env)
        r.check("Deshecho" in out, "focus config revert: deshecho, sin coste", out)
        time.sleep(2)
        out = run(["status"], env)
        r.check("Cuarentena" not in out and "Pendiente" not in out, "ya no queda nada pendiente", out)
    return r.summary()


def answer_math(term: Terminal, problems: int) -> None:
    """Resuelve las cuentas una a una, a ritmo humano (el vigilante exige al menos 2 s por cuenta)."""
    for _ in range(problems):
        question = term.read_until(r"(\d+) ([+−]) (\d+) = $", timeout=10)
        a, op, b = int(question.group(1)), question.group(2), int(question.group(3))
        term.buffer = term.buffer[question.end():]
        time.sleep(2.5)
        term.type(str(a + b if op == "+" else a - b))


if __name__ == "__main__":
    sys.exit(main())
