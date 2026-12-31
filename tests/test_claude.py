"""Claude dentro de STAY HARD, con un `claude` de mentira: qué se le manda, qué se
acepta de lo que contesta y qué pasa cuando falla. No gasta nada ni sale de aquí."""

import json
import os
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_tasks import Base, put, setUpModule, task, tearDownModule  # noqa: F401

FAKE = """#!/usr/bin/python3
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
(here / "visto.json").write_text(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ), "files": os.listdir("."), "stdin": sys.stdin.read()}))
(here / "pid").write_text(str(os.getpid()))
if (here / "tarda").exists():
    time.sleep(30)
sys.stdout.write((here / "respuesta").read_text())
sys.exit(int((here / "codigo").read_text()) if (here / "codigo").exists() else 0)
"""


class ClaudeTest(Base):
    def setUp(self) -> None:
        super().setUp()
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        (self.bin / "claude").write_text(FAKE)
        (self.bin / "claude").chmod(0o755)
        self.claude = self.daemon.claude
        self.claude.binary = str(self.bin / "claude")
        self.save(
            0,
            put({"id": "pr-1", "name": "Trabajo de Historia", "outcome": "Entregado", "status": "active", "deadline": "2026-11-29"}, "projects"),
            put({"id": "pr-2", "name": "Viejo", "status": "done"}, "projects"),
            put(task("t-a", "Escribir la introducción", projectId="pr-1", minutes=50, step=3, notes="NOTA PRIVADA")),
            put(task("t-b", "Devolver el taladro")),
            put(task("t-c", "Hecha hace poco", status="done", completed=True, completedAt="2026-11-24T10:00:00.000Z", minutes=20, projectId="pr-1")),
            put(task("t-d", "Una anotación", status="reference")),
        )

    def answer(self, output: Any = None, raw: str | None = None, **extra: Any) -> None:
        (self.bin / "respuesta").write_text(raw if raw is not None else json.dumps({"is_error": False, "structured_output": output, **extra}))

    def ask(self, kind: str, **params: Any) -> dict[str, Any]:
        status, answer = self.claude.start({"kind": kind, **params})
        self.assertEqual(status, 200, answer)
        return self.wait()

    def wait(self) -> dict[str, Any]:
        for _ in range(200):
            job = self.claude.state()["job"]
            if job["state"] != "pensando":
                return job
            time.sleep(0.02)
        self.fail("Claude no acaba")

    def seen(self) -> dict[str, Any]:
        return json.loads((self.bin / "visto.json").read_text())


class Asking(ClaudeTest):
    def test_what_it_gets(self) -> None:
        self.answer({"tareas": []})
        with mock.patch.dict(os.environ, {"SECRETO": "no", "ANTHROPIC_API_KEY": "no"}):
            job = self.ask("texto", texto="comprar pan")
        self.assertEqual((job["state"], job["result"]), ("listo", {"tareas": []}))
        seen = self.seen()
        argv = seen["argv"]
        self.assertEqual(argv[:3], ["-p", "--model", "claude-opus-5-6"])
        self.assertEqual(argv[argv.index("--tools") + 1], "", "sin herramientas: no puede tocar ni leer nada")
        for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--json-schema", "--system-prompt"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertEqual(seen["files"], [], "trabaja en una carpeta vacía")
        self.assertFalse({"SECRETO", "ANTHROPIC_API_KEY"} & set(seen["env"]))
        self.assertIn("comprar pan", seen["stdin"])
        self.assertIn("Escribir la introducción", seen["stdin"])
        self.assertIn('"proyecto": "P1"', seen["stdin"])
        for private in ("NOTA PRIVADA", "Una anotación", "t-a", "pr-1", "org.gnome"):
            self.assertNotIn(private, seen["stdin"], "ni notas, ni apps, ni identificadores")

    def test_text_to_tasks(self) -> None:
        self.answer({"tareas": [
            {"titulo": " Ir al dentista ", "proyecto": None, "para": "2026-11-26", "hora": "17:00", "tope": None, "min": 60, "espera_a": None},
            {"titulo": "Buscar fuentes", "proyecto": "P1", "para": "pronto", "hora": "25:99", "tope": "2026-11-27", "min": 9999, "espera_a": ""},
            {"titulo": "", "proyecto": "P9", "para": None, "hora": None, "tope": None, "min": None, "espera_a": None},
            {"titulo": "Otra", "proyecto": "P9", "para": None, "hora": None, "tope": None, "min": None, "espera_a": "Lucía"},
        ]})
        rows = self.ask("texto", texto="x")["result"]["tareas"]
        self.assertEqual(rows[0], {"titulo": "Ir al dentista", "proyecto": None, "para": "2026-11-26", "hora": "17:00", "tope": None, "min": 60, "espera_a": None})
        self.assertEqual(rows[1], {"titulo": "Buscar fuentes", "proyecto": "pr-1", "para": None, "hora": None, "tope": "2026-11-27", "min": None, "espera_a": None})
        self.assertEqual([r["titulo"] for r in rows], ["Ir al dentista", "Buscar fuentes", "Otra"], "sin título no es una tarea")
        self.assertIsNone(rows[2]["proyecto"], "un proyecto que no existe no se inventa")

    def test_plan(self) -> None:
        self.answer({"hoy": [
            {"tarea": "T1", "min": 50, "porque": "Se entrega el domingo."},
            {"tarea": "T77", "min": 5, "porque": "no existe"},
            {"tarea": "T1", "min": 50, "porque": "repetida"},
        ], "manana": ["T2", "T1", "T99"], "resumen": "Con esto llegas."})
        result = self.ask("plan", hoy=["t-b", "t-a", "nadie"])["result"]
        self.assertEqual(result, {"hoy": [{"tarea": "t-a", "min": 50, "porque": "Se entrega el domingo."}], "manana": ["t-b"], "resumen": "Con esto llegas."})
        self.assertIn('"hoy": 1', self.seen()["stdin"], "sabe qué hay hoy y en qué orden")
        self.assertIn('"hoy_caben_min": 240', self.seen()["stdin"])

    def test_places_steps_and_question(self) -> None:
        self.answer({"sitios": [
            {"tarea": "T2", "proyecto": None, "para": "2026-11-30", "porque": "Es un recado."},
            {"tarea": "T1", "proyecto": "P1", "para": None, "porque": "ya tiene proyecto"},
        ]})
        self.assertEqual(self.ask("sueltas")["result"]["sitios"], [{"tarea": "t-b", "proyecto": None, "para": "2026-11-30", "porque": "Es un recado."}])
        self.answer({"pasos": [
            {"titulo": "Leer el tema", "min": 30, "para": "2026-11-26", "tarea": None},
            {"titulo": "Escribir la introducción", "min": 50, "para": None, "tarea": "T1"},
            {"titulo": "Devolver", "min": 10, "para": None, "tarea": "T2"},
        ]})
        job = self.ask("pasos", proyecto="pr-1")
        self.assertEqual([s["tarea"] for s in job["result"]["pasos"]], [None, "t-a", None], "solo recoloca tareas de ese proyecto")
        self.assertEqual(job["params"], {"proyecto": "pr-1"})
        self.answer({"respuesta": "Sí, si no paras.", "cambio": {"hoy": ["T1"], "manana": ["T2", "T8"]}})
        job = self.ask("pregunta", charla=[{"quien": "tu", "texto": "¿Llego?"}])
        self.assertEqual(job["result"], {"respuesta": "Sí, si no paras.", "cambio": {"hoy": ["t-a"], "manana": ["t-b"]}})
        self.answer({"respuesta": "No hace falta.", "cambio": {"hoy": ["T50"], "manana": []}})
        self.assertIsNone(self.ask("pregunta", charla=[{"quien": "tu", "texto": "¿Y ahora?"}])["result"]["cambio"])

    def test_bad_requests(self) -> None:
        for body in ({}, {"kind": "borrar"}, {"kind": "texto"}, {"kind": "texto", "texto": "  "}, {"kind": "texto", "texto": "x" * 9000},
                     {"kind": "pasos", "proyecto": "nadie"}, {"kind": "pregunta", "charla": []}, {"kind": "pregunta", "charla": "hola"}):
            self.assertEqual(self.claude.start(body)[0], 400, body)
        self.assertIsNone(self.claude.state()["job"])


class Failing(ClaudeTest):
    def test_errors_say_what_to_do(self) -> None:
        cases = {
            json.dumps({"is_error": True, "result": "Invalid API key · Please run /login"}): "claude",
            json.dumps({"is_error": True, "result": "You've hit your limit · resets 7pm"}): "resets 7pm",
            json.dumps({"is_error": False, "result": "hola"}): "Prueba otra vez",
            "no soy json": "Prueba otra vez",
            "": "Prueba otra vez",
            json.dumps({"is_error": False, "structured_output": {"otra": 1}}): "Prueba otra vez",
        }
        for raw, expected in cases.items():
            self.answer(raw=raw)
            job = self.ask("texto", texto="x")
            self.assertEqual(job["state"], "error", raw)
            self.assertIn(expected, job["error"], raw)
            self.assertIsNone(job["result"])

    def test_not_installed(self) -> None:
        self.claude.binary = str(self.bin / "no-esta")
        self.assertFalse(self.claude.state()["ready"])
        self.assertEqual(self.claude.start({"kind": "sueltas"})[0], 503)

    def test_one_at_a_time_and_cancel(self) -> None:
        self.answer({"tareas": []})
        (self.bin / "tarda").touch()
        self.assertEqual(self.claude.start({"kind": "texto", "texto": "x"})[0], 200)
        self.assertEqual(self.claude.start({"kind": "sueltas"})[0], 409)
        for _ in range(200):
            if (self.bin / "pid").exists() and (self.bin / "pid").read_text():
                break
            time.sleep(0.02)
        pid = int((self.bin / "pid").read_text())
        self.claude.cancel()
        self.assertEqual(self.claude.state()["job"]["state"], "cancelado")
        for _ in range(200):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)
        else:
            self.fail("el proceso sigue vivo")
        (self.bin / "tarda").unlink()
        self.assertEqual(self.ask("texto", texto="x")["state"], "listo", "después se puede volver a preguntar")

    def test_timeout(self) -> None:
        (self.bin / "tarda").touch()
        self.answer({"tareas": []})
        with mock.patch("focus.claude.TIMEOUT_S", 0.3):
            job = self.ask("texto", texto="x")
        self.assertEqual(job["state"], "error")
        self.assertIn("tarda demasiado", job["error"])


if __name__ == "__main__":
    unittest.main()
