"""La API local: token, Host, Origin, tamaños y rutas (con un demonio falso)."""

import http.client
import json
import unittest
from typing import Any

from focus.server import ApiServer

TOKEN = "t" * 43


class FakeApi:
    def __init__(self) -> None:
        self.reports: list[dict[str, Any]] = []

    def handle_report(self, data: dict[str, Any]) -> dict[str, Any]:
        self.reports.append(data)
        return {"ok": True, "category": "productive"}

    def check_url(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "block": {"kind": "prohibido"} if "tiktok" in str(data.get("url")) else None}

    def status(self) -> dict[str, Any]:
        return {"ok": True, "version": "test"}

    def quit_start(self) -> dict[str, Any]:
        return {"ok": True, "id": "abc", "wait_s": 600}

    def quit_confirm(self, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        return 409, {"ok": False, "error": "todavía no"}

    def quit_cancel(self) -> dict[str, Any]:
        return {"ok": True}

    def restart(self) -> dict[str, Any]:
        return {"ok": True}

    def session_info(self) -> dict[str, Any]:
        return {"ok": True, "session": None}



class ServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.server = ApiServer(0, TOKEN, self.api)
        self.server.start()

    def tearDown(self) -> None:
        self.server.stop()

    def call(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        token: str | None = TOKEN,
    ) -> tuple[int, dict[str, Any]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        all_headers = {"Content-Type": "application/json"}
        if token is not None:
            all_headers["Authorization"] = f"Bearer {token}"
        all_headers.update(headers or {})
        try:
            conn.request(method, path, body=body, headers=all_headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read() or b"{}")
        finally:
            conn.close()

    def test_only_listens_on_localhost(self) -> None:
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_status_with_token(self) -> None:
        self.assertEqual(self.call("GET", "/api/status"), (200, {"ok": True, "version": "test"}))

    def test_missing_or_wrong_token(self) -> None:
        self.assertEqual(self.call("GET", "/api/status", token=None)[0], 401)
        self.assertEqual(self.call("GET", "/api/status", token="x" * 43)[0], 401)

    def test_wrong_host_is_rejected(self) -> None:
        # Una web que haga «DNS rebinding» llega con su propio nombre en Host.
        status, _ = self.call("GET", "/api/status", headers={"Host": f"evil.example:{self.server.port}"})
        self.assertEqual(status, 403)

    def test_web_pages_are_rejected_but_extensions_pass(self) -> None:
        self.assertEqual(self.call("GET", "/api/status", headers={"Origin": "https://evil.example"})[0], 403)
        ok = self.call("POST", "/api/ext/report", b"{}", headers={"Origin": "moz-extension://1234-abcd"})
        self.assertEqual(ok[0], 200)

    def test_report_reaches_the_daemon(self) -> None:
        body = json.dumps({"v": "0.2.0", "focused": True, "tab": {"url": "https://example.com/"}}).encode()
        status, answer = self.call("POST", "/api/ext/report", body)
        self.assertEqual((status, answer["category"]), (200, "productive"))
        self.assertEqual(self.api.reports[0]["tab"]["url"], "https://example.com/")

    def test_check_before_loading(self) -> None:
        status, answer = self.call("POST", "/api/ext/check", json.dumps({"url": "https://www.tiktok.com/"}).encode())
        self.assertEqual((status, answer["block"]), (200, {"kind": "prohibido"}))

    def test_bad_bodies(self) -> None:
        self.assertEqual(self.call("POST", "/api/ext/report", b"no es json")[0], 400)
        self.assertEqual(self.call("POST", "/api/ext/report", b"[1, 2]")[0], 400)
        self.assertEqual(self.call("POST", "/api/ext/report", b"x" * (64 * 1024 + 1))[0], 413)

    def test_unknown_route_and_method(self) -> None:
        self.assertEqual(self.call("GET", "/api/nada")[0], 404)
        self.assertEqual(self.call("GET", "/api/restart")[0], 404)  # solo con POST
        self.assertEqual(self.call("OPTIONS", "/api/status")[0], 405)

    def test_session_route_and_no_todo_list(self) -> None:
        self.assertEqual(self.call("GET", "/api/session"), (200, {"ok": True, "session": None}))
        self.assertEqual(self.call("POST", "/api/todo/done", json.dumps({"id": 3}).encode())[0], 404, "la lista sin PC ya no existe")
        self.assertEqual(self.call("GET", "/api/session", token=None)[0], 401)

    def test_quit_confirm_passes_status_code(self) -> None:
        self.assertEqual(self.call("POST", "/api/quit/confirm", b"{}")[0], 409)


if __name__ == "__main__":
    unittest.main()
