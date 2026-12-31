"""Piezas falsas para probar el demonio sin GNOME ni reloj real."""

from __future__ import annotations

from focus.backends.base import BackendUnavailable
from focus.models import FocusSnapshot, WindowInfo


class FakeClock:
    """Reloj que solo avanza cuando el test lo dice."""

    def __init__(self, wall: float, mono: float = 1000.0) -> None:
        self.wall = wall
        self.mono = mono

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def advance(self, seconds: float = 1.0) -> None:
        self.wall += seconds
        self.mono += seconds

    def suspend(self, seconds: float) -> None:
        """Como una suspensión: la hora real avanza, el reloj monotónico no."""
        self.wall += seconds


class FakeWindowBackend:
    name = "fake"

    def __init__(self) -> None:
        self.window: WindowInfo | None = None
        self.locked = False
        self.available = True
        self.minimized: list[str] = []  # apps que el demonio mandó minimizar
        self.closed: list[str] = []  # apps que el demonio mandó cerrar
        self.minimize_result = 1  # cuántas ventanas «minimiza» (0 = no se deja)

    def focused(self) -> FocusSnapshot:
        if not self.available:
            raise BackendUnavailable("extensión apagada (test)")
        return FocusSnapshot(self.window, locked=self.locked)

    def list_windows(self) -> list[WindowInfo]:
        return [self.window] if self.window else []

    def minimize_app(self, app: str) -> int:
        self.minimized.append(app)
        return self.minimize_result

    def close_app(self, app: str) -> int:
        self.closed.append(app)
        return 1


class FakeIdleBackend:
    def __init__(self) -> None:
        self.idle = 0
        self.locked: bool | None = False
        self.lock_requests = 0

    def idle_ms(self) -> int:
        return self.idle

    def screen_locked(self) -> bool | None:
        return self.locked

    def lock_screen(self) -> bool:
        self.lock_requests += 1
        return True


class RecordingNotifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def __call__(self, summary: str, body: str = "", urgency: str = "normal") -> None:
        self.calls.append((summary, body, urgency))


TERMINAL = WindowInfo(app_id="org.gnome.Ptyxis", wm_class="org.gnome.Ptyxis", process="ptyxis", title="~/stayhard")
ZEN = WindowInfo(
    app_id="app.zen_browser.zen",
    wm_class="zen",
    sandboxed_app_id="app.zen_browser.zen",
    process="zen",
    title="Reddit — Zen Browser",
)
STEAM = WindowInfo(app_id="steam", wm_class="steam", process="steam", title="Steam")
