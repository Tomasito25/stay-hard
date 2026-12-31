"""Cliente de la API local del demonio (lo usan `focus status`, `focus quit`, la ventana del icono…)."""

from __future__ import annotations

import http.client
import json
from typing import Any

from .config import Config
from .paths import Paths

Json = dict[str, Any]


class DaemonUnavailable(Exception):
    """El demonio no responde (parado, arrancando o en otro puerto)."""


class Refused(Exception):
    """El demonio contesta, pero dice que no (p. ej. parar con un horario locked activo)."""


class ApiClient:
    def __init__(self, port: int, token: str, timeout: float = 4.0) -> None:
        self.port = port
        self.token = token
        self.timeout = timeout

    @classmethod
    def from_paths(cls, paths: Paths, config: Config) -> ApiClient:
        try:
            token = paths.token_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError as exc:
            raise DaemonUnavailable("aún no hay token: el demonio no ha arrancado nunca") from exc
        return cls(config.server.port, token)

    def request(self, method: str, path: str, body: Json | None = None) -> tuple[int, Json]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        headers = {"Authorization": f"Bearer {self.token}"}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            data = json.loads(response.read().decode("utf-8") or "{}")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise DaemonUnavailable(f"el demonio no responde en 127.0.0.1:{self.port} ({exc})") from exc
        finally:
            conn.close()
        return response.status, data

    def _ok(self, method: str, path: str, body: Json | None = None) -> Json:
        code, data = self.request(method, path, body)
        if code != 200:
            raise DaemonUnavailable(str(data.get("error") or f"respuesta {code}"))
        if data.get("ok") is False:
            raise Refused(str(data.get("error") or "el vigilante dice que no"))
        return data

    def status(self) -> Json:
        return self._ok("GET", "/api/status")

    def quit_start(self) -> Json:
        return self._ok("POST", "/api/quit/start", {})

    def quit_confirm(self, request_id: str, phrase: str) -> tuple[int, Json]:
        return self.request("POST", "/api/quit/confirm", {"id": request_id, "phrase": phrase})

    def quit_cancel(self) -> Json:
        return self._ok("POST", "/api/quit/cancel", {})

    def restart(self) -> Json:
        return self._ok("POST", "/api/restart", {})

    def schedules(self) -> Json:
        return self._ok("GET", "/api/schedules")

    def action_start(self, action: Json) -> Json:
        """Respuesta tal cual: done, session o error (no lanza Refused)."""
        return self.request("POST", "/api/action/start", {"action": action})[1]

    def action_step(self, session_id: str, answer: object = None) -> Json:
        return self.request("POST", "/api/action/step", {"id": session_id, "answer": answer})[1]

    def action_cancel(self, session_id: str | None = None) -> Json:
        return self.request("POST", "/api/action/cancel", {"id": session_id})[1]

    def session(self) -> Json:
        return self._ok("GET", "/api/session")
