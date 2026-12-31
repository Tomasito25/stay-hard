"""Un vigilante aislado con DATOS DE EJEMPLO (inventados) para ver y probar el panel.

    python3 scripts/panel_demo.py [--port 47996] [--sin-sesion]

Crea carpetas temporales, rellena una semana de uso de mentira (tramos de apps y
webs, sesiones terminadas, tareas, proyectos y hábitos), arranca el
vigilante en ese puerto (sin avisos en el escritorio), empieza una sesión de
focus y escribe el enlace de un solo uso del panel. Ctrl+C lo para y lo borra
todo. No toca tu vigilante ni tus datos.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from focus.store import Store  # noqa: E402

# (categoría, app, dominio, regla) de lo que se usa en un día de estudio de mentira.
PRODUCTIVE = [
    ("productive", "code", None, "Programación"),
    ("productive", "app.zen_browser.zen", "docs.google.com", "Google Docs, Drive y Classroom"),
    ("productive", "net.ankiweb.Anki", None, "Anki"),
    ("productive", "app.zen_browser.zen", "savemyexams.com", "Estudio y programación"),
    ("productive", "org.gnome.Ptyxis", None, "Terminal"),
]
NEUTRAL = [
    ("neutral", "org.gnome.Nautilus", None, "Sistema y archivos"),
    ("neutral", "app.zen_browser.zen", "wikipedia.org", "por defecto"),
    ("neutral", "org.gnome.Settings", None, "Sistema y archivos"),
    ("neutral", "org.gnome.Papers", None, "por defecto"),
    ("neutral", "app.zen_browser.zen", "chatgpt.com", "por defecto"),
    ("neutral", "app.zen_browser.zen", "www.twitch.tv", "por defecto"),
    ("neutral", "app.zen_browser.zen", "aulavirtual.uni-demo.es", "por defecto"),
    ("neutral", "org.libretro.RetroArch", None, "por defecto"),
]
DISTRACTING = [
    ("distracting", "app.zen_browser.zen", "youtube.com", "YouTube"),
    ("distracting", "app.zen_browser.zen", "reddit.com", "Redes y entretenimiento"),
    ("distracting", "app.zen_browser.zen", "x.com", "Redes y entretenimiento"),
]


def fake_day(conn: sqlite3.Connection, day: datetime, until: float, rng: random.Random, heavy: bool) -> None:
    """Tramos de un día: mañana y tarde de estudio, con alguna distracción."""
    t = day.replace(hour=8, minute=40).timestamp() + rng.randint(0, 1200)
    stops = [day.replace(hour=13, minute=30).timestamp(), day.replace(hour=16, minute=0).timestamp(), day.replace(hour=20, minute=30).timestamp()]
    key = day.strftime("%Y-%m-%d")
    while t < min(until, stops[-1]):
        if stops[0] <= t < stops[1]:  # comida: sin ordenador
            t = stops[1] + rng.randint(0, 900)
            continue
        roll = rng.random()
        if roll < (0.30 if heavy else 0.08):
            pick, length = rng.choice(DISTRACTING), rng.randint(180, 1500 if heavy else 600)
        elif roll < 0.25:
            pick, length = rng.choice(NEUTRAL), rng.randint(120, 600)
        else:
            pick, length = rng.choice(PRODUCTIVE), rng.randint(600, 2400)
        end = min(t + length, until)
        category, app, domain, rule = pick
        conn.execute(
            "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (t, end, key, category, app, domain, rule, "browser" if domain else "window"),
        )
        t = end + (rng.randint(60, 600) if rng.random() < 0.3 else 1)
        if rng.random() < 0.18 and t < until - 1200:  # un rato sin tocar el ordenador
            idle_end = t + rng.randint(300, 1200)
            conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (t, idle_end, key, "idle", "(inactivo)", None, "más de 3 min sin teclado ni ratón", "system"),
            )
            t = idle_end + 1


def fake_tasks(now: datetime) -> dict[str, list[dict[str, Any]]]:
    """Proyectos, tareas y hábitos de mentira, con fechas alrededor de hoy."""

    def day(n: int) -> str:
        return (now + timedelta(days=n)).date().isoformat()

    def ago(n: float) -> str:
        return (now - timedelta(days=n)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    tasks: list[dict[str, Any]] = []

    def task(title: str, project: str | None = None, *, done: float | None = None, age: float = 6, **more: Any) -> str:
        doc = {"id": f"t{len(tasks) + 1}", "title": title, "status": "done" if done is not None else "next", "projectId": project, "createdAt": ago(max(age, (done or 0) + 1)), **more}
        if done is not None:
            doc |= {"completed": True, "completedAt": ago(done)}
        tasks.append(doc)
        return doc["id"]

    task("Elegir el tema y las fuentes", "p1", done=5, step=1, minutes=60)
    task("Leer los tres artículos", "p1", done=2, step=2, minutes=120)
    task("Escribir la introducción", "p1", step=3, minutes=90, context="@ordenador", isCommitment=True, isOneThing=True, dueDate=day(0), notes="Empezar por la pregunta, no por el siglo.")
    task("Escribir el desarrollo", "p1", step=4, minutes=180, context="@ordenador")
    task("Repasar la bibliografía y entregar", "p1", step=5, minutes=45, deadline=day(6))
    task("Hacer el examen de 2024 con cronómetro", "p2", step=1, minutes=120, dueDate=day(0), deadline=day(2), isCommitment=True)
    task("Corregir los fallos y repetir los problemas de campos que salgan mal", "p2", step=2, minutes=60)
    task("Pedir cajas en el supermercado", "p4", context="@calle", minutes=30, dueDate=day(0))
    task("Comparar tres empresas de furgonetas", "p4", context="@ordenador", dueDate=day(1), reminder=f"{day(1)}T18:00")
    task("Dar de baja la luz del piso viejo", "p4", context="@teléfono", deadline=day(-1), postponeCount=4, age=40)
    waiting = task("Que Lucía confirme la fecha de las llaves", "p4", status="waiting", waitingFor="Lucía")
    task("Llamar al dentista", context="@teléfono", minutes=10, dueDate=day(0), age=30)
    task("Renovar el carné de la biblioteca", context="@universidad", deadline=day(9))
    task("Preguntar en secretaría por la convalidación", context="@universidad")
    task("Comprar un cargador para el portátil", context="@calle")
    task("Pagar la cuota del gimnasio", minutes=5, dueDate=day(3), recurrence={"kind": "monthly", "day": 1})
    task("Regalo de cumpleaños de mamá", status="inbox", age=1)
    task("Mirar si el seguro cubre la bici", status="inbox", age=2)
    task("Aprender a hacer pan de masa madre", status="someday", age=150)
    task("Ruta de tres días por los Pirineos", status="someday", age=20)
    task("Medidas del salón", "p4", status="reference", notes="Pared larga 4,20 m. Ventana 1,60 m. El sofá pasa por la puerta por 3 cm.", pinned=True)
    task("Resolver la hoja 4 de Química", "p3", done=0.02, minutes=60)
    task("Mandar el formulario de la beca", done=0.03, minutes=20)
    task("Ordenar los apuntes de Física", "p2", done=3, minutes=45)

    projects = [
        {"id": "p1", "code": "P01", "name": "Trabajo de Historia", "outcome": "Entregado y con la bibliografía revisada", "folderId": "f1", "deadline": day(6)},
        {"id": "p2", "code": "P02", "name": "Examen de Física", "outcome": "Los cinco temas repasados", "folderId": "f1", "deadline": day(3)},
        {"id": "p3", "code": "P03", "name": "Química", "outcome": "Aprobar la recuperación", "folderId": "f1"},
        {"id": "p4", "code": "P04", "name": "Mudanza", "outcome": "Vivir en el piso nuevo", "folderId": "f2"},
        {"id": "p5", "code": "P05", "name": "Arreglar la bicicleta", "folderId": "f2", "status": "paused", "pausedUntil": day(20)},
    ]
    done_days = {day(-n): 1 for n in (1, 2, 3, 5, 6, 8)}
    settings = {
        "id": "settings",
        "folders": [{"id": "f1", "name": "ESTUDIOS"}, {"id": "f2", "name": "CASA"}],
        "habitCategories": [{"id": "mente", "name": "MENTE"}, {"id": "cuerpo", "name": "CUERPO"}],
        "countdowns": [{"id": "c1", "title": "Viaje a Oporto", "date": day(24)}],
        "habits": [
            {"id": "h1", "title": "Leer 20 minutos", "cue": "Después de cenar", "category": "mente", "days": [0, 1, 2, 3, 4, 5, 6], "time": "22:00", "start": day(-20), "log": done_days},
            {"id": "h2", "title": "Beber agua", "category": "cuerpo", "kind": "amount", "target": 8, "unit": "vasos", "days": [0, 1, 2, 3, 4, 5, 6], "start": day(-20), "log": {day(0): 3, day(-1): 8, day(-2): 6}},
        ],
    }
    waitings = [{"id": "w1", "taskId": waiting, "person": "Lucía", "description": "Que confirme la fecha de las llaves", "reviewDate": day(1)}]
    return {"tasks": tasks, "projects": [{"createdAt": ago(30), **p} for p in projects], "waitings": waitings, "meta": [settings]}


def fill(db: Path) -> None:
    store = Store(db)  # crea las tablas
    store.docs_replace(fake_tasks(datetime.now()))
    store.close()
    conn = sqlite3.connect(db)
    rng = random.Random(7)
    now = time.time()
    today = datetime.now().replace(second=0, microsecond=0)
    for back in range(6, -1, -1):
        day = (today - timedelta(days=back)).replace(hour=0, minute=0)
        until = now - 600 if back == 0 else day.replace(hour=23, minute=0).timestamp()
        if back == 0:
            # Hoy, pase la hora que pase: lo de la mañana, un rato inactivo y lo último productivo.
            fake_day(conn, day, until - 1500, rng, heavy=False)
            key = day.strftime("%Y-%m-%d")
            start = max(day.timestamp() + 60, until - 1500)
            conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (start, until - 900, key, "idle", "(inactivo)", None, "más de 3 min sin teclado ni ratón", "system"),
            )
            conn.execute(
                "INSERT INTO intervals (start_ts, end_ts, day, category, app, domain, rule, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (until - 899, until, key, "productive", "code", None, "Programación", "window"),
            )
            continue
        fake_day(conn, day, until, rng, heavy=(back == 2))
    # Una sesión de pomodoro terminada esta mañana, con su resumen.
    start = today.replace(hour=9, minute=5).timestamp()
    if start + 6900 < now:
        summary = {"productive": 6420.0, "neutral": 300.0, "distracting": 180.0}
        conn.execute(
            "INSERT INTO sessions (name, mode, profile, rigidity, planned_s, min_s, delay_minutes, challenge, pomodoro,"
            " started_at, ended_at, end_reason, summary) VALUES (?, ?, ?, ?, ?, 0, 5, NULL, ?, ?, ?, 'completada', ?)",
            (
                "Química · tema 7",
                "pomodoro",
                "estudio",
                "challenge",
                6900.0,
                json.dumps({"work_minutes": 25, "short_break_minutes": 5, "long_break_minutes": 15, "long_break_every": 4, "cycles": 4}),
                start,
                start + 6900,
                json.dumps(summary),
            ),
        )
    # Sesiones de días pasados con su tarea: las horas reales de cada proyecto.
    for back, task_id, name, seconds in ((5, "t1", "Elegir el tema y las fuentes", 5400), (3, "t2", "Leer los tres artículos", 6300), (2, "t2", "Leer los tres artículos", 3900), (1, "t24", "Ordenar los apuntes de Física", 3000)):
        begin = (today - timedelta(days=back)).replace(hour=17, minute=0).timestamp()
        conn.execute(
            "INSERT INTO sessions (name, mode, profile, rigidity, planned_s, min_s, delay_minutes, challenge, pomodoro,"
            " started_at, ended_at, end_reason, summary, task_id) VALUES (?, 'timer', 'estudio', 'challenge', ?, 0, 5, NULL, NULL, ?, ?, 'completada', ?, ?)",
            (name, seconds, begin, begin + seconds, json.dumps({"productive": seconds * 0.93, "neutral": seconds * 0.07}), task_id),
        )
    conn.commit()
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=47996)
    parser.add_argument("--sin-sesion", action="store_true", help="no empezar ninguna sesión")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="stayhard-panel-demo-"))
    env = {
        **os.environ,
        "FOCUS_CONFIG_DIR": str(work / "config"),
        "FOCUS_DATA_DIR": str(work / "data"),
        "FOCUS_RUNTIME_DIR": str(work / "run"),
        "FOCUS_NOTIFY": "0",
        "PYTHONPATH": str(ROOT),
    }
    (work / "config").mkdir()
    (work / "data").mkdir(mode=0o700)
    example = (ROOT / "focus" / "data" / "config.example.yaml").read_text(encoding="utf-8")
    (work / "config" / "config.yaml").write_text(example.replace("port: 47474", f"port: {args.port}"), encoding="utf-8")
    fill(work / "data" / "focus.db")
    daemon = subprocess.Popen([sys.executable, "-m", "focus", "daemon"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def focus(*argv: str) -> str:
        done = subprocess.run([sys.executable, "-m", "focus", *argv], cwd=ROOT, env=env, capture_output=True, text=True)
        return done.stdout + done.stderr

    try:
        for _ in range(40):
            if "Vigilando" in focus("status"):
                break
            time.sleep(0.25)
        if not args.sin_sesion:
            focus("start", "Física · tema 4", "--minutos", "50", "--rigidez", "challenge", "--fondo")
        token = (work / "config" / "token").read_text(encoding="utf-8").strip()
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=5)
        conn.request("POST", "/api/panel/code", body="{}", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        url = json.loads(conn.getresponse().read())["url"]
        print(f"DATOS DE EJEMPLO en {work}", flush=True)
        print(f"PANEL {url}", flush=True)
        print(f"TOKEN_FILE {work / 'config' / 'token'}", flush=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        while daemon.poll() is None:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        daemon.terminate()
        daemon.wait(timeout=10)
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
