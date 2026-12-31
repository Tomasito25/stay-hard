"""El panel como conjunto de archivos: lo que pide existe y viaja en el paquete, los módulos
importan nombres que existen y ninguna sección se queda sin pestaña."""

import json
import re
import shutil
import subprocess
import tomllib
import unittest
from fnmatch import fnmatch
from pathlib import Path

from focus import server, tray

ROOT = Path(__file__).resolve().parent.parent
PANEL = ROOT / "focus" / "panel"
MODULES = sorted((PANEL / "tareas").rglob("*.js"))
IMPORT = re.compile(r"""^\s*(?:import|export)\s+(?:([^'"]*?)\s+from\s+)?['"](\.[^'"]+)['"]""", re.MULTILINE)


def exported(text: str) -> set[str]:
    names = set(re.findall(r"^export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+([\w$]+)", text, re.MULTILINE))
    for group in re.findall(r"^export\s*\{([^}]*)\}", text, re.MULTILINE):
        names |= {part.split(" as ")[-1].strip() for part in group.split(",") if part.strip()}
    return names


def tabs() -> dict[str, list[str]]:
    text = (PANEL / "panel.js").read_text(encoding="utf-8")
    table = re.search(r"^const TABS = (\{.*?^\});", text, re.MULTILINE | re.DOTALL)
    assert table, "panel.js tiene que declarar TABS"
    body = re.sub(r"//.*", "", table.group(1))
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", re.sub(r"(\w+):", r'"\1":', body)))


class PanelFiles(unittest.TestCase):
    def test_every_import_exists_and_exports_what_is_asked(self) -> None:
        self.assertGreater(len(MODULES), 10)
        for module in MODULES:
            for names, target in IMPORT.findall(module.read_text(encoding="utf-8")):
                file = (module.parent / target).resolve()
                self.assertTrue(file.is_file() and file.is_relative_to(PANEL), f"{module.name} pide {target}")
                wanted = re.search(r"\{(.*)\}", names, re.DOTALL)
                if wanted:
                    asked = {part.split(" as ")[0].strip() for part in wanted.group(1).split(",") if part.strip()}
                    self.assertLessEqual(asked, exported(file.read_text(encoding="utf-8")), f"{module.name} pide a {target}")

    def test_page_asks_only_for_its_own_files(self) -> None:
        page = (PANEL / "index.html").read_text(encoding="utf-8")
        for link in re.findall(r'(?:src|href)="([^"#][^"]*)"', page):
            self.assertTrue((PANEL / link).is_file(), link)
        self.assertNotRegex(page, r"<[^>]+\sstyle=", "la política de contenido no deja estilos en línea")
        self.assertNotRegex(page, r"<script(?![^>]*\ssrc=)", "ni scripts dentro de la página")
        scripts = [PANEL / "panel.js", *MODULES]
        used = {name for file in scripts for name in re.findall(r"""\bicon\(['"]([a-z-]+)['"]""", file.read_text(encoding="utf-8"))}
        self.assertLessEqual(used, set(re.findall(r'<symbol id="i-([a-z-]+)"', page)), "cada icono está dibujado")

    def test_everything_is_served_and_packaged(self) -> None:
        globs = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["focus"]
        for file in (f for f in PANEL.rglob("*") if f.is_file()):
            name = file.relative_to(PANEL).as_posix()
            self.assertRegex(name, server.PANEL_FILE, "el servidor no lo sirve")
            self.assertTrue(any(fnmatch(f"panel/{name}", g) and g.count("/") == name.count("/") + 1 for g in globs), f"{name} no viaja en el paquete")

    def test_sections_have_a_tab_a_place_and_the_same_names_everywhere(self) -> None:
        table = tabs()
        sections = [s for group in table.values() for s in group]
        self.assertEqual(len(table), 7, "cinco en el menú, y Claude y Ajustes aparte")
        self.assertEqual(len(sections), len(set(sections)), "cada sección vive en una sola pestaña")
        self.assertEqual(server.PANEL_SECTIONS, tray.PANEL_SECTIONS)
        self.assertEqual(set(server.PANEL_SECTIONS), set(sections) | set(table))
        page = (PANEL / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'<a href="#(\w+)">', page[: page.rindex("</nav>")]), list(table), "el menú, en orden")
        app = (PANEL / "tareas" / "app.js").read_text(encoding="utf-8")
        views = set(re.findall(r"^  (\w+): ", re.search(r"^const VISTAS = \{(.*?)^\};", app, re.MULTILINE | re.DOTALL).group(1), re.MULTILINE))  # type: ignore[union-attr]
        fixed = set(re.findall(r'data-tab="(\w+)"', page))
        self.assertEqual(views | fixed, set(sections))
        self.assertFalse(views & fixed, "una sección no se dibuja en dos sitios")

    def test_no_view_writes_a_style_attribute(self) -> None:
        for module in MODULES:
            found = re.search(r"setAttribute\(\s*['\"]style|innerHTML", module.read_text(encoding="utf-8"))
            self.assertIsNone(found, module.name)

    @unittest.skipUnless(shutil.which("node"), "hace falta node")
    def test_logic(self) -> None:
        """Lo que decide el panel sin pantalla: guardar, entender una línea, qué cabe hoy, pasos."""
        files = sorted((ROOT / "tests" / "panel").glob("*.mjs"))
        self.assertTrue(files)
        run = subprocess.run(["node", "--test", *map(str, files)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout[-6000:] + run.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
