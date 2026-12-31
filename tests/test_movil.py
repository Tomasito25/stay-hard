"""El panel desde el móvil: solo por Tailscale, solo la cuenta del dueño y solo lo del panel."""

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from focus import tailnet
from tests.test_panel import TOKEN, PanelServer as _PanelServer

HOST = "pc.tail1234.ts.net"
ME = "tomas@example.com"
PHONE = {"Host": HOST, "Tailscale-User-Login": ME}


class Phone(_PanelServer):
    def setUp(self) -> None:
        super().setUp()
        self.server.tailnet = lambda: (HOST, ME)

    def status(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> int:
        return self.call(method, path, body, headers)[0]

    def test_phone_enters_without_a_code(self) -> None:
        code, headers, _ = self.call("GET", "/", headers=PHONE)
        self.assertEqual((code, headers["location"]), (303, "/panel/"), "basta con escribir la dirección")
        self.assertEqual(self.status("GET", "/panel/", headers=PHONE), 200)
        self.assertEqual(self.status("GET", "/api/stats/day", headers=PHONE), 200)
        self.assertEqual(self.status("POST", "/api/classify", {}, {**PHONE, "Origin": f"https://{HOST}"}), 200)

    def test_only_the_owner(self) -> None:
        for who in ({}, {"Tailscale-User-Login": "otra@example.com"}, {"Tailscale-User-Login": ""}):
            headers = {"Host": HOST, **who}
            self.assertEqual(self.status("GET", "/panel/", headers=headers), 403, who)
            self.assertEqual(self.status("GET", "/api/stats/day", headers=headers), 403, who)
            self.assertEqual(self.status("GET", "/api/status", headers={**headers, "Authorization": f"Bearer {TOKEN}"}), 403, who)

    def test_the_header_is_worth_nothing_outside_tailscale(self) -> None:
        login = {"Tailscale-User-Login": ME}
        self.assertEqual(self.status("GET", "/panel/", headers=login), 401)
        self.assertEqual(self.status("GET", "/api/stats/day", headers=login), 401)
        self.assertEqual(self.status("GET", "/panel/", headers={**login, "Host": "otro.tail1234.ts.net"}), 403)
        self.server.tailnet = lambda: None
        self.assertEqual(self.status("GET", "/panel/", headers=PHONE), 403, "sin Tailscale en marcha no entra nadie")

    def test_other_pages_cannot_use_it(self) -> None:
        for origin in ("https://evil.example", self.origin, f"http://{HOST}"):
            self.assertEqual(self.status("POST", "/api/classify", {}, {**PHONE, "Origin": origin}), 403, origin)
        self.assertEqual(self.status("POST", "/api/classify", {}, PHONE), 403, "POST sin Origin: no")
        self.assertEqual(self.status("GET", "/api/stats/day", headers={**PHONE, "Sec-Fetch-Site": "cross-site"}), 403)
        cookie = {"Cookie": self.login(), "Origin": f"https://{HOST}"}
        self.assertEqual(self.status("POST", "/api/classify", {}, cookie), 403, "y el móvil no abre la puerta de casa")

    def test_only_the_phone_reports_phone_use(self) -> None:
        self.api.phone = type("P", (), {"sync": staticmethod(lambda body: (200, {"ok": True}))})
        self.assertEqual(self.status("POST", "/api/phone/sync", {}, {**PHONE, "Origin": f"https://{HOST}"}), 200)
        self.assertEqual(self.status("POST", "/api/phone/sync", {}, PHONE), 403, "sin Origin no")
        cookie = {"Cookie": self.login(), "Origin": self.origin}
        self.assertEqual(self.status("POST", "/api/phone/sync", {}, cookie), 403, "el panel del ordenador, tampoco")

    def test_the_app_is_downloaded_from_the_computer(self) -> None:
        self.assertEqual(self.status("GET", "/panel/stayhard.apk", headers=PHONE), 404, "sin crearla no está")
        with tempfile.TemporaryDirectory() as tmp:
            self.server.apk = Path(tmp) / "stayhard.apk"
            self.server.apk.write_bytes(b"PK apk")
            code, headers, body = self.call("GET", "/panel/stayhard.apk", headers=PHONE)
            self.assertEqual((code, headers["content-type"]), (200, "application/vnd.android.package-archive"))
            self.assertIn("PK apk", str(body))
            self.assertEqual(self.status("GET", "/panel/stayhard.apk", headers={**PHONE, "Tailscale-User-Login": "otra@example.com"}), 403)

    def test_never_stop_nor_restart_even_with_the_token(self) -> None:
        for extra in ({}, {"Authorization": f"Bearer {TOKEN}"}):
            for path in ("/api/quit/start", "/api/restart", "/api/panel/code"):
                self.assertEqual(self.status("POST", path, {}, {**PHONE, **extra, "Origin": f"https://{HOST}"}), 403, path)


class Status(unittest.TestCase):
    def test_reads_what_tailscale_says(self) -> None:
        good = {"Self": {"DNSName": "PC.tail1234.ts.net.", "UserID": 7}, "User": {"7": {"LoginName": ME}, "8": {"LoginName": "x"}}}
        self.assertEqual(tailnet.parse_status(json.dumps(good)), (HOST, ME))
        for bad in ("", "[]", "{}", "null", json.dumps(good | {"User": None}), json.dumps(good | {"Self": {"DNSName": "", "UserID": 7}})):
            self.assertIsNone(tailnet.parse_status(bad), bad)


del _PanelServer  # que no se repitan aquí sus pruebas


if __name__ == "__main__":
    unittest.main()
