"""El servicio de systemd y el empaquetado de la extensión de Zen."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from focus import service
from focus.zen import EXTENSION_ID, build_xpi, extension_version

ROOT = Path(__file__).resolve().parent.parent


class ServiceUnit(unittest.TestCase):
    def test_unit_is_hard_to_stop(self) -> None:
        text = service.unit_text(Path("/home/x/stayhard"), python="/usr/bin/python3")
        for line in (
            "ExecStart=/usr/bin/python3 -m focus daemon",
            "WorkingDirectory=/home/x/stayhard",
            'Environment="PYTHONPATH=/home/x/stayhard"',
            "RefuseManualStop=yes",
            "Restart=always",
            "StartLimitIntervalSec=0",
            "RestartPreventExitStatus=75",
            "SuccessExitStatus=75",
            "WantedBy=graphical-session.target",
        ):
            self.assertIn(line, text.splitlines())


class Xpi(unittest.TestCase):
    def test_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xpi = build_xpi(ROOT, 47474, "secreto" * 6, Path(tmp))
            self.assertEqual(xpi.stat().st_mode & 0o777, 0o600, "lleva el token: solo para tu usuario")
            with zipfile.ZipFile(xpi) as zf:
                names = set(zf.namelist())
                self.assertTrue(
                    {
                        "manifest.json",
                        "background.js",
                        "popup.html",
                        "popup.js",
                        "blocked.html",
                        "blocked.js",
                        "blocked.css",
                        "config.json",
                        "quotes.json",
                        "icons/stayhard.svg",
                    }
                    <= names
                )
                quotes = json.loads(zf.read("quotes.json"))
                self.assertEqual(json.loads(zf.read("config.json")), {"port": 47474, "token": "secreto" * 6})
                manifest = json.loads(zf.read("manifest.json"))
        self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], EXTENSION_ID)
        self.assertEqual(manifest["version"], extension_version(ROOT))
        self.assertIn("http://127.0.0.1/*", manifest["permissions"])
        for permission in ("webRequest", "webRequestBlocking", "<all_urls>"):
            self.assertIn(permission, manifest["permissions"])
        self.assertIn("blocked.html", manifest["web_accessible_resources"])
        from focus.branding import QUOTES

        self.assertEqual(quotes, list(QUOTES), "las frases de la página de bloqueo son las de la terminal")


if __name__ == "__main__":
    unittest.main()


class ProfileCheck(unittest.TestCase):
    """¿Está la extensión guardada en el perfil de Zen, o solo cargada como temporal?"""

    def make_zen_dir(self, base: Path) -> Path:
        zen = base / ".zen"
        profile = zen / "abcd.Default (release)"
        profile.mkdir(parents=True)
        (zen / "installs.ini").write_text("[2953CB39A2589173]\nDefault=abcd.Default (release)\nLocked=1\n", encoding="utf-8")
        (zen / "profiles.ini").write_text(
            "[Profile0]\nName=otro\nIsRelative=1\nPath=otro\nDefault=1\n", encoding="utf-8"
        )
        return profile

    def test_installs_ini_wins(self) -> None:
        from focus.zen import find_profile

        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_zen_dir(Path(tmp))
            self.assertEqual(find_profile((Path(tmp) / ".zen",)), profile)
            self.assertIsNone(find_profile((Path(tmp) / "no-existe",)))

    def test_permanent_vs_temporary(self) -> None:
        from focus.zen import profile_install

        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_zen_dir(Path(tmp))
            self.assertIsNone(profile_install(profile), "sin extensions.json: no está guardada")
            (profile / "extensions.json").write_text(json.dumps({"addons": [{"id": "uBlock0@raymondhill.net"}]}))
            self.assertIsNone(profile_install(profile), "una temporal no aparece en extensions.json")
            (profile / "extensions.json").write_text(
                json.dumps({"addons": [{"id": EXTENSION_ID, "version": "0.3.0", "location": "app-profile", "active": True}]})
            )
            (profile / "extension-preferences.json").write_text(
                json.dumps({EXTENSION_ID: {"permissions": ["internal:privateBrowsingAllowed"], "origins": []}})
            )
            self.assertEqual(
                profile_install(profile),
                {"version": "0.3.0", "location": "app-profile", "active": True, "private": True},
            )
