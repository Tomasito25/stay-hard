import unittest
from datetime import time

from focus.config import ConfigError, describe_changes, example_config_text, parse_config
from focus.models import Category, TabInfo, WindowInfo
from tests.fakes import TERMINAL

# Como la dio GNOME en la sesión real del usuario.
ZEN_REAL = WindowInfo(app_id="app.zen_browser.zen", wm_class="app.zen_browser.zen", sandboxed_app_id="app.zen_browser.zen")


def problems_of(text: str) -> list[str]:
    """Los mensajes de error que produce `text` (falla si no hay errores)."""
    try:
        parse_config(text)
    except ConfigError as exc:
        return exc.problems
    raise AssertionError("se esperaba ConfigError")


class ExampleConfig(unittest.TestCase):
    def test_example_is_valid_and_clean(self) -> None:
        config = parse_config(example_config_text())
        self.assertEqual(config.warnings, ())
        self.assertGreater(len(config.rules), 10)
        self.assertEqual(config.general.idle_minutes, 3)
        self.assertEqual(config.general.day_starts_at, time(0, 0))
        self.assertFalse(config.general.store_titles)
        self.assertIn("tiktok.com", config.blocked_domains)

    def test_example_classifies_terminal_as_productive(self) -> None:
        activity = parse_config(example_config_text()).classifier().classify(TERMINAL)
        self.assertEqual((activity.category, activity.rule), (Category.PRODUCTIVE, "Terminal"))

    def test_example_knows_the_apps_seen_on_this_computer(self) -> None:
        # Nombres reales que dio GNOME en la sesión del usuario (2026-11-24).
        classifier = parse_config(example_config_text()).classifier()
        cases = {
            WindowInfo(app_id="org.gnome.Ptyxis", wm_class="org.gnome.Ptyxis"): (Category.PRODUCTIVE, "Terminal"),
            WindowInfo(app_id="com.anthropic.Claude", wm_class="com.anthropic.Claude"): (Category.PRODUCTIVE, "Claude"),
            # Zen sin datos de la pestaña: no hay regla «para el navegador en general».
            ZEN_REAL: (Category.NEUTRAL, "por defecto"),
            WindowInfo(app_id="com.rastersoft.ding"): (Category.NEUTRAL, "Sistema y archivos"),
        }
        for window, expected in cases.items():
            activity = classifier.classify(window)
            self.assertEqual((activity.category, activity.rule), expected, window.app_id)

    def test_example_with_tabs(self) -> None:
        classifier = parse_config(example_config_text()).classifier()
        cases = {
            ("https://www.youtube.com/watch?v=1", "youtube.com", "Fails 2026"): (Category.DISTRACTING, "YouTube", "youtube.com"),
            ("https://www.youtube.com/watch?v=2", "youtube.com", "IB Chemistry lecture"): (
                Category.PRODUCTIVE,
                "YouTube de estudio",
                "youtube.com",
            ),
            ("about:addons", "", "Extensiones"): (Category.NEUTRAL, "Páginas internas del navegador", None),
            # Una web sin regla cae «por defecto», con su dominio: así sale en SIN REGLA.
            ("https://es.wikipedia.org/wiki/Física", "es.wikipedia.org", "Física"): (
                Category.NEUTRAL,
                "por defecto",
                "es.wikipedia.org",
            ),
            ("https://www.tiktok.com/", "tiktok.com", "TikTok"): (Category.BLOCKED, "lista prohibida", "tiktok.com"),
        }
        for (url, domain, title), expected in cases.items():
            activity = classifier.classify(ZEN_REAL, TabInfo(url=url, domain=domain, title=title))
            self.assertEqual((activity.category, activity.rule, activity.domain), expected, url)


class Defaults(unittest.TestCase):
    def test_empty_file_gives_defaults(self) -> None:
        config = parse_config("")
        self.assertEqual(config.general.tick_seconds, 1.0)
        self.assertEqual(config.general.default_category, Category.NEUTRAL)
        self.assertEqual(config.rules, ())
        self.assertEqual(len(config.sha256), 64)

    def test_string_or_list_and_lowercase(self) -> None:
        config = parse_config(
            "rules:\n"
            "  - {name: A, app: Org.Gnome.Ptyxis, category: productive}\n"
            "  - {name: B, app: [Steam, Discord], category: distracting}\n"
        )
        self.assertEqual(config.rules[0].apps, ("org.gnome.ptyxis",))
        self.assertEqual(config.rules[1].apps, ("steam", "discord"))

    def test_day_start_quoted_or_bare(self) -> None:
        # Sin comillas, YAML lee 04:00 como 240 (base 60). Se entiende igual.
        self.assertEqual(parse_config('general: {day_starts_at: "04:00"}').general.day_starts_at, time(4, 0))
        self.assertEqual(parse_config("general:\n  day_starts_at: 04:30\n").general.day_starts_at, time(4, 30))

    def test_domains_are_normalised(self) -> None:
        config = parse_config("blocked:\n  domains: ['https://www.TikTok.com/foryou', 'www.instagram.com']\n")
        self.assertEqual(config.blocked_domains, ("tiktok.com", "instagram.com"))
        self.assertEqual(len(config.warnings), 1)  # solo el que traía https:// y ruta

    def test_unknown_section_is_only_a_warning(self) -> None:
        config = parse_config("presupuesto: 30\n")
        self.assertTrue(any("presupuesto" in w for w in config.warnings))


class Errors(unittest.TestCase):
    def test_bad_category_points_to_rule(self) -> None:
        problems = problems_of("rules:\n  - {name: YouTube, domain: youtube.com, category: productiv}\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("rules[0] («YouTube»).category", problems[0])
        self.assertIn("productiv", problems[0])

    def test_unknown_key_in_rule(self) -> None:
        problems = problems_of("rules:\n  - {name: X, app: steam, categry: distracting}\n")
        self.assertTrue(any("categry" in p for p in problems))

    def test_rule_needs_a_condition(self) -> None:
        problems = problems_of("rules:\n  - {name: Vacía, category: neutral}\n")
        self.assertTrue(any("al menos una condición" in p for p in problems))

    def test_invalid_regex(self) -> None:
        problems = problems_of("rules:\n  - {name: R, title: '(sin cerrar', category: neutral}\n")
        self.assertTrue(any("expresión regular no válida" in p for p in problems))

    def test_bad_values_in_general(self) -> None:
        problems = problems_of(
            "general:\n"
            "  idle_minutes: -1\n"
            "  day_starts_at: '25:00'\n"
            "  store_titles: quizá\n"
            "  timezone: Marte/Olympus\n"
            "  backend: kde\n"
        )
        joined = "\n".join(problems)
        for fragment in ("idle_minutes", "day_starts_at", "store_titles", "timezone", "backend"):
            self.assertIn(fragment, joined)

    def test_bad_sessions(self) -> None:
        problems = problems_of(
            "sessions:\n"
            "  default_mode: carrera\n"
            "  default_profile: nada\n"
            "  default_rigidity: blanda\n"
            "  challenge: nada\n"
            "  max_pauses: -1\n"
            "  pomodoro: {cycles: 0, siesta: 5}\n"
            "  raro: 1\n"
        )
        joined = "\n".join(problems)
        for fragment in (
            "sessions.default_mode",
            "sessions.default_profile",
            "sessions.default_rigidity",
            "sessions.challenge",
            "max_pauses",
            "cycles",
            "siesta",
            "raro",
        ):
            self.assertIn(fragment, joined)

    def test_broken_yaml(self) -> None:
        problems = problems_of("rules: [\n")
        self.assertIn("YAML", problems[0])

    def test_rule_cannot_be_idle(self) -> None:
        problems = problems_of("rules:\n  - {app: x, category: idle}\n")
        self.assertIn("productive, neutral, distracting o blocked", problems[0])


class Changes(unittest.TestCase):
    def test_describe_changes(self) -> None:
        old = parse_config(
            "general: {idle_minutes: 3}\n"
            "blocked: {domains: [tiktok.com]}\n"
            "rules:\n  - {name: A, app: a, category: productive}\n  - {name: B, app: b, category: neutral}\n"
        )
        new = parse_config(
            "general: {idle_minutes: 5}\n"
            "blocked: {domains: [tiktok.com, reddit.com]}\n"
            "rules:\n  - {name: A, app: a, category: distracting}\n  - {name: C, app: c, category: neutral}\n"
        )
        summary = describe_changes(old, new)
        self.assertIn("general.idle_minutes: 3.0 → 5.0", summary)
        self.assertIn("blocked.domains: añade reddit.com", summary)
        self.assertIn("reglas nuevas: C", summary)
        self.assertIn("reglas quitadas: B", summary)
        self.assertIn("reglas cambiadas: A", summary)

    def test_only_comments_changed(self) -> None:
        a = parse_config("rules:\n  - {name: A, app: a, category: productive}\n")
        b = parse_config("# comentario\nrules:\n  - {name: A, app: a, category: productive}\n")
        self.assertNotEqual(a.sha256, b.sha256)
        self.assertIn("sin cambios efectivos", describe_changes(a, b))


if __name__ == "__main__":
    unittest.main()
