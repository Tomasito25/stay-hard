"""Preferencias del panel: cómo se ve y qué enseña Hoy.

Nada de esto relaja una regla (no bloquea ni desbloquea nada), así que se
guarda en SQLite y se cambia sin fricción, al momento. Lo que sí relaja sigue
en config.yaml con sus desafíos.
"""

from __future__ import annotations

import re
from typing import Any

ACCENTS = ("rojo", "naranja", "amarillo", "verde", "azul", "morado", "blanco")
TEXT_SIZES = ("pequeña", "normal", "grande", "enorme")

# Los paneles de Hoy, en su orden de serie. El nombre es lo que se ve en Ajustes.
HOY_PANELS: tuple[tuple[str, str], ...] = (
    ("objetivo", "Objetivo diario"),
    ("presupuesto", "Ocio de hoy"),
    ("sesion", "Sesión de focus"),
    ("semana", "La semana"),
    ("intencion", "Intención del día"),
    ("habitos", "Hábitos"),
    ("viene", "Lo que viene"),
    ("sin-clasificar", "Sin clasificar"),
    ("racha", "Racha"),
    ("comparar", "Hoy contra ayer y tu media"),
    ("reparto", "Reparto del día"),
    ("mejor-hora", "Tu mejor hora"),
    ("webs", "Webs de hoy"),
    ("apps", "Apps de hoy"),
    ("proximo", "Próximo horario"),
)
PANEL_IDS = tuple(pid for pid, _ in HOY_PANELS)
# De serie, estos no salen en Hoy sino en Tiempo → Día: Hoy cabe en una pantalla.
IN_DAY = frozenset({"racha", "comparar", "reparto", "mejor-hora", "webs", "apps", "proximo"})

MAX_PHRASES = 40
MAX_PHRASE = 200

DEFAULTS: dict[str, Any] = {
    "accent": "rojo",
    "text_size": "normal",
    "hoy_panels": [{"id": pid, "on": pid not in IN_DAY} for pid in PANEL_IDS],
    "phrases": [],
    "sounds": True,
    "ask_new": True,
    "goal_hours": 4.0,
    "intention": None,
}


class PrefsError(ValueError):
    """Una preferencia no válida; el mensaje dice por qué."""


def _panels(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise PrefsError("los paneles de Hoy deben ser una lista")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or item.get("id") not in PANEL_IDS or item["id"] in seen:
            raise PrefsError("hay un panel de Hoy que no existe o está repetido")
        seen.add(item["id"])
        out.append({"id": item["id"], "on": bool(item.get("on", True))})
    # Los que falten (paneles nuevos de una versión más moderna) van como de serie, detrás del que
    # tienen delante de serie: quien ya ordenó los suyos no los encuentra al final.
    for i, pid in enumerate(PANEL_IDS):
        if pid not in seen:
            at = next((n + 1 for n, p in enumerate(out) if i and p["id"] == PANEL_IDS[i - 1]), len(out))
            out.insert(at, {"id": pid, "on": pid not in IN_DAY})
    return out


def _phrases(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, list):
        raise PrefsError("las frases deben ser una lista")
    out = []
    for line in raw:
        text = " ".join(str(line).split())
        if not text:
            continue
        if len(text) > MAX_PHRASE:
            raise PrefsError(f"cada frase, como mucho {MAX_PHRASE} letras")
        out.append(text)
    if len(out) > MAX_PHRASES:
        raise PrefsError(f"como mucho {MAX_PHRASES} frases")
    return out


def _intention(raw: Any) -> dict[str, str] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not re.match(r"^\d{4}-\d{2}-\d{2}$", str(raw.get("day") or "")):
        raise PrefsError("la intención necesita su día (AAAA-MM-DD)")
    text = " ".join(str(raw.get("text") or "").split())
    if len(text) > MAX_PHRASE:
        raise PrefsError(f"la intención, como mucho {MAX_PHRASE} letras")
    return {"day": str(raw["day"]), "text": text} if text else None


def _goal(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise PrefsError("el objetivo diario debe ser un número de horas") from exc
    if not 0.5 <= value <= 16:
        raise PrefsError("el objetivo diario va de 0,5 a 16 horas")
    return round(value * 4) / 4  # de cuarto en cuarto de hora


def _choice(options: tuple[str, ...], what: str) -> Any:
    def check(raw: Any) -> str:
        if raw not in options:
            raise PrefsError(f"{what}: elige entre {', '.join(options)}")
        return str(raw)

    return check


_CHECKS = {
    "accent": _choice(ACCENTS, "el color"),
    "text_size": _choice(TEXT_SIZES, "el tamaño de letra"),
    "hoy_panels": _panels,
    "phrases": _phrases,
    "sounds": bool,
    "ask_new": bool,
    "goal_hours": _goal,
    "intention": _intention,
}


def clean(changes: Any) -> dict[str, Any]:
    """Comprueba y normaliza lo que llega del panel. Una clave desconocida es un error."""
    if not isinstance(changes, dict) or not changes:
        raise PrefsError("no hay nada que guardar")
    out = {}
    for key, value in changes.items():
        if key not in _CHECKS:
            raise PrefsError(f"«{key}» no es una preferencia")
        out[key] = _CHECKS[key](value)
    return out


def merged(stored: dict[str, Any]) -> dict[str, Any]:
    """Las de serie con las guardadas encima (lo guardado que ya no valga se ignora)."""
    out = {key: (list(value) if isinstance(value, list) else value) for key, value in DEFAULTS.items()}
    for key, value in stored.items():
        if key in _CHECKS:
            try:
                out[key] = _CHECKS[key](value)
            except PrefsError:
                continue
    return out
