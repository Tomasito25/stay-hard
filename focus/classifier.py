"""El clasificador: decide si lo que tienes delante es productivo, neutral, distracción o prohibido.

Orden de decisión:
  1. Lista prohibida (`blocked:`): gana siempre.
  2. Reglas (`rules:`) en el orden del archivo: la primera que encaja decide.
  3. Si ninguna encaja: `general.default_category`.

Una regla encaja cuando se cumplen TODAS sus condiciones:
  - app:    nombre de la app (admite comodines: `org.libreoffice.*`).
  - domain: dominio de la pestaña; "youtube.com" también vale para "www.youtube.com".
  - title:  expresión regular sobre el título (de la pestaña o de la ventana).
  - url:    expresión regular sobre la URL completa.
Las condiciones de pestaña (domain, url) solo pueden cumplirse cuando hay datos
de la pestaña, que llegan con la extensión de Zen (fase 2).
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable
from dataclasses import dataclass

from .models import Activity, Category, TabInfo, WindowInfo

_WILDCARDS = re.compile(r"[*?\[]")

# Nombres de «regla» que no vienen del config.yaml.
DEFAULT_RULE = "por defecto"  # ninguna regla encajó
BLOCKED_RULE = "lista prohibida"
NO_WINDOW_RULE = "sin ventana"


def match_app(pattern: str, window: WindowInfo) -> bool:
    """¿Reconoce `pattern` (ya en minúsculas) a esta ventana por alguno de sus nombres?"""
    return any(fnmatch.fnmatchcase(ident, pattern) for ident in window.identifiers())


def match_domain(pattern: str, host: str) -> bool:
    """"youtube.com" encaja con youtube.com y www.youtube.com, pero no con notyoutube.com."""
    host = host.lower().rstrip(".")
    if _WILDCARDS.search(pattern):
        return fnmatch.fnmatchcase(host, pattern)
    return host == pattern or host.endswith("." + pattern)


@dataclass(frozen=True)
class Rule:
    name: str
    category: Category
    apps: tuple[str, ...] = ()  # patrones en minúsculas
    domains: tuple[str, ...] = ()  # patrones en minúsculas
    title: re.Pattern[str] | None = None
    url: re.Pattern[str] | None = None

    def matches(self, window: WindowInfo | None, tab: TabInfo | None, ignore_title: bool = False) -> bool:
        """¿Se cumplen todas sus condiciones? Con ignore_title, la del título se da por buena."""
        if self.apps:
            if window is None or not any(match_app(p, window) for p in self.apps):
                return False
        if self.domains:
            if tab is None or not any(match_domain(p, tab.domain) for p in self.domains):
                return False
        if self.url is not None:
            if tab is None or not self.url.search(tab.url):
                return False
        if self.title is not None and not ignore_title:
            text = tab.title if tab is not None else (window.title if window else None)
            if not text or not self.title.search(text):
                return False
        return True


class Classifier:
    def __init__(
        self,
        rules: Iterable[Rule],
        *,
        blocked_apps: Iterable[str] = (),
        blocked_domains: Iterable[str] = (),
        browsers: Iterable[str] = (),
        default: Category = Category.NEUTRAL,
    ) -> None:
        self.rules = tuple(rules)
        self.blocked_apps = tuple(p.lower() for p in blocked_apps)
        self.blocked_domains = tuple(p.lower() for p in blocked_domains)
        self.browsers = tuple(p.lower() for p in browsers)
        self.default = default

    def is_browser(self, window: WindowInfo) -> bool:
        return any(match_app(p, window) for p in self.browsers)

    def classify(self, window: WindowInfo | None, tab: TabInfo | None = None) -> Activity:
        return self._decide(window, tab, ignore_title=False)[0]

    def classify_without_title(self, window: WindowInfo | None, tab: TabInfo | None) -> tuple[Activity, bool]:
        """Clasifica una pestaña que aún no tiene título (justo al empezar a cargar).

        Devuelve (actividad, segura). No es segura si la primera regla que podría
        encajar mira el título (p. ej. «YouTube de estudio»): entonces hay que
        esperar a conocerlo antes de bloquear nada.
        """
        return self._decide(window, tab, ignore_title=True)

    def _decide(self, window: WindowInfo | None, tab: TabInfo | None, ignore_title: bool) -> tuple[Activity, bool]:
        if window is None:
            # Escritorio vacío o vista de actividades sin ventana enfocada.
            return Activity(Category.NEUTRAL, app="(escritorio)", rule=NO_WINDOW_RULE, source="system"), True

        # Los datos de pestaña solo valen si la ventana enfocada es un navegador.
        if tab is not None and not self.is_browser(window):
            tab = None
        domain = (tab.domain or None) if tab else None  # about:…, archivos: sin dominio
        title = tab.title if tab else window.title
        source = "browser" if tab else "window"

        def result(category: Category, rule: str, certain: bool = True) -> tuple[Activity, bool]:
            return Activity(category, window.key, domain, title, rule, source), certain

        if any(match_app(p, window) for p in self.blocked_apps):
            return result(Category.BLOCKED, BLOCKED_RULE)
        if tab is not None and any(match_domain(p, tab.domain) for p in self.blocked_domains):
            return result(Category.BLOCKED, BLOCKED_RULE)
        for rule in self.rules:
            if rule.matches(window, tab, ignore_title=ignore_title):
                return result(rule.category, rule.name, certain=not (ignore_title and rule.title is not None))
        return result(self.default, DEFAULT_RULE)
