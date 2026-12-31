"""Abre una web bloqueada por una sesión de focus en un Zen sin ventana y
comprueba la página de bloqueo: el aviso de la sesión y cuánto le queda.
Guarda una captura.

    python3 scripts/zen_block_page_check.py PERFIL PUERTO URL CAPTURA.png

El perfil tiene que tener ya la extensión instalada (y Zen cerrado).
Lo usa scripts/test-zen-extension.sh.
"""

from __future__ import annotations

import base64
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zen_marionette import Marionette  # noqa: E402

READ_PAGE = """
const text = (id) => (document.getElementById(id) || {}).textContent || "";
return {
  url: location.href,
  kicker: text("kicker"),
  why: text("why"),
  hidden: document.getElementById("session") ? document.getElementById("session").hidden : true,
  session: text("session"),
};
"""

failures = 0


def ok(message: str) -> None:
    print(f"  \033[1;32mOK\033[0m     {message}")


def ko(message: str) -> None:
    global failures
    failures += 1
    print(f"  \033[1;31mFALLO\033[0m  {message}")


def page(zen: Marionette) -> dict[str, Any]:
    return zen.command("WebDriver:ExecuteScript", {"script": READ_PAGE, "args": []})["value"]


def wait_for(zen: Marionette, test: Any, seconds: float = 15) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while True:
        try:
            state = page(zen)
        except RuntimeError:
            state = {}
        if (state and test(state)) or time.monotonic() > deadline:
            return state
        time.sleep(0.5)


def main(profile: str, port: int, url: str, shot: Path) -> int:
    with Marionette(profile, port, system_access=True) as zen:
        zen.command("WebDriver:SetWindowRect", {"width": 1100, "height": 1000})
        try:
            zen.command("WebDriver:Navigate", {"url": url})
        except RuntimeError as exc:
            print(f"         (al navegar: {exc})")
        state = wait_for(zen, lambda s: s.get("url", "").startswith("moz-extension:") and not s["hidden"] and s["session"])
        print(f"         {state.get('url', '')[:90]}…")
        if not state.get("url", "").startswith("moz-extension:"):
            ko(f"{url} no acabó en la página de bloqueo")
            return failures
        ok("bloqueada por la sesión: sale la página de bloqueo de la extensión")
        print(f"         «{state['kicker']}» · {state['why']}")
        print(f"         {state['session']}")
        ok("dice que es una sesión de focus") if state["kicker"] == "SESIÓN DE FOCUS EN MARCHA" else ko(state["kicker"])
        ok("y cuál y cuánto le queda") if "«Prueba Zen»" in state["session"] and "quedan" in state["session"] else ko(state["session"])
        shot.write_bytes(base64.b64decode(zen.command("WebDriver:TakeScreenshot", {"full": True, "hash": False})["value"]))
    return failures


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])))
