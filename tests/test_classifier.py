import re
import unittest

from focus.classifier import Classifier, Rule, match_domain
from focus.models import Category, TabInfo, WindowInfo
from tests.fakes import STEAM, TERMINAL, ZEN

I = re.IGNORECASE


def tab(domain: str, title: str = "", url: str | None = None) -> TabInfo:
    return TabInfo(url=url or f"https://{domain}/", domain=domain, title=title)


def make(rules: list[Rule], **kw: object) -> Classifier:
    kw.setdefault("browsers", ("app.zen_browser.zen",))
    return Classifier(rules, **kw)  # type: ignore[arg-type]


class AppRules(unittest.TestCase):
    def test_match_by_app_id(self) -> None:
        c = make([Rule("Terminal", Category.PRODUCTIVE, apps=("org.gnome.ptyxis",))])
        a = c.classify(TERMINAL)
        self.assertEqual(a.category, Category.PRODUCTIVE)
        self.assertEqual(a.rule, "Terminal")
        self.assertEqual(a.app, "org.gnome.Ptyxis")
        self.assertEqual(a.source, "window")

    def test_match_by_process_or_wm_class(self) -> None:
        c = make([Rule("Juegos", Category.DISTRACTING, apps=("steam",))])
        self.assertEqual(c.classify(STEAM).category, Category.DISTRACTING)
        by_class = WindowInfo(wm_class="Code", title="main.py")
        c2 = make([Rule("VS Code", Category.PRODUCTIVE, apps=("code",))])
        self.assertEqual(c2.classify(by_class).category, Category.PRODUCTIVE)

    def test_glob_pattern(self) -> None:
        c = make([Rule("LibreOffice", Category.PRODUCTIVE, apps=("org.libreoffice.libreoffice*",))])
        writer = WindowInfo(app_id="org.libreoffice.LibreOffice.writer", title="Trabajo.odt")
        self.assertEqual(c.classify(writer).category, Category.PRODUCTIVE)
        self.assertEqual(c.classify(TERMINAL).category, Category.NEUTRAL)

    def test_desktop_suffix_is_ignored(self) -> None:
        window = WindowInfo(app_id="org.gnome.Ptyxis.desktop")
        c = make([Rule("Terminal", Category.PRODUCTIVE, apps=("org.gnome.ptyxis",))])
        self.assertEqual(c.classify(window).category, Category.PRODUCTIVE)
        self.assertEqual(window.key, "org.gnome.Ptyxis")

    def test_first_match_wins(self) -> None:
        c = make(
            [
                Rule("Primera", Category.DISTRACTING, apps=("org.gnome.ptyxis",)),
                Rule("Segunda", Category.PRODUCTIVE, apps=("org.gnome.ptyxis",)),
            ]
        )
        self.assertEqual(c.classify(TERMINAL).rule, "Primera")

    def test_default_category(self) -> None:
        c = make([], default=Category.DISTRACTING)
        a = c.classify(TERMINAL)
        self.assertEqual((a.category, a.rule), (Category.DISTRACTING, "por defecto"))

    def test_no_window_is_neutral_desktop(self) -> None:
        a = make([]).classify(None)
        self.assertEqual((a.category, a.app, a.source), (Category.NEUTRAL, "(escritorio)", "system"))

    def test_title_regex_on_window(self) -> None:
        rule = Rule("Proyecto", Category.PRODUCTIVE, apps=("org.gnome.ptyxis",), title=re.compile("stayhard", I))
        c = make([rule])
        self.assertEqual(c.classify(TERMINAL).category, Category.PRODUCTIVE)
        other = WindowInfo(app_id="org.gnome.Ptyxis", title="htop")
        self.assertEqual(c.classify(other).category, Category.NEUTRAL)

    def test_all_conditions_must_hold(self) -> None:
        rule = Rule("Solo VS Code", Category.PRODUCTIVE, apps=("code",), title=re.compile("stayhard", I))
        self.assertEqual(make([rule]).classify(TERMINAL).category, Category.NEUTRAL)


class DomainRules(unittest.TestCase):
    def setUp(self) -> None:
        self.c = make(
            [
                Rule(
                    "YouTube de estudio",
                    Category.PRODUCTIVE,
                    domains=("youtube.com",),
                    title=re.compile(r"\b(lecture|tutorial|curso|IB|Anki)\b", I),
                ),
                Rule("YouTube", Category.DISTRACTING, domains=("youtube.com",)),
                Rule("Navegador", Category.NEUTRAL, apps=("app.zen_browser.zen",)),
            ]
        )

    def test_youtube_study_vs_distraction(self) -> None:
        study = self.c.classify(ZEN, tab("www.youtube.com", "IB Physics: Kinematics lecture"))
        self.assertEqual((study.category, study.rule), (Category.PRODUCTIVE, "YouTube de estudio"))
        self.assertEqual((study.domain, study.source), ("www.youtube.com", "browser"))
        fun = self.c.classify(ZEN, tab("www.youtube.com", "Los mejores fails de 2026"))
        self.assertEqual(fun.category, Category.DISTRACTING)

    def test_word_boundaries_avoid_false_positives(self) -> None:
        # «IB» no debe encajar dentro de «Libro» ni «tribuna».
        result = self.c.classify(ZEN, tab("youtube.com", "Libro de la tribuna"))
        self.assertEqual(result.category, Category.DISTRACTING)

    def test_domain_rules_need_tab_data(self) -> None:
        # Sin datos de pestaña (fase 1) manda la regla de la app.
        result = self.c.classify(ZEN)
        self.assertEqual((result.category, result.rule), (Category.NEUTRAL, "Navegador"))

    def test_tab_data_ignored_if_window_is_not_a_browser(self) -> None:
        result = self.c.classify(TERMINAL, tab("youtube.com", "fails"))
        self.assertEqual((result.category, result.domain, result.source), (Category.NEUTRAL, None, "window"))

    def test_match_domain(self) -> None:
        self.assertTrue(match_domain("youtube.com", "youtube.com"))
        self.assertTrue(match_domain("youtube.com", "m.youtube.com"))
        self.assertTrue(match_domain("youtube.com", "WWW.YouTube.com."))
        self.assertFalse(match_domain("youtube.com", "notyoutube.com"))
        self.assertFalse(match_domain("youtube.com", "youtube.com.evil.example"))
        self.assertTrue(match_domain("*.google.com", "docs.google.com"))
        self.assertFalse(match_domain("*.google.com", "google.com"))

    def test_url_regex(self) -> None:
        rule = Rule("Shorts", Category.BLOCKED, domains=("youtube.com",), url=re.compile(r"/shorts/", I))
        c = make([rule])
        self.assertEqual(
            c.classify(ZEN, tab("youtube.com", url="https://www.youtube.com/shorts/abc")).category, Category.BLOCKED
        )
        self.assertEqual(c.classify(ZEN, tab("youtube.com", url="https://www.youtube.com/watch?v=1")).category, Category.NEUTRAL)


class WithoutTitle(unittest.TestCase):
    """Antes de cargar una web aún no hay título: ¿se puede decidir ya?"""

    def setUp(self) -> None:
        self.c = make(
            [
                Rule("YouTube de estudio", Category.PRODUCTIVE, domains=("youtube.com",), title=re.compile(r"\bIB\b", I)),
                Rule("YouTube", Category.DISTRACTING, domains=("youtube.com",)),
                Rule("Reddit", Category.DISTRACTING, domains=("reddit.com",)),
                Rule("Shorts", Category.BLOCKED, url=re.compile(r"/shorts/", I)),
            ],
            blocked_domains=("tiktok.com",),
        )

    def test_title_rule_first_means_wait(self) -> None:
        activity, certain = self.c.classify_without_title(ZEN, tab("youtube.com"))
        self.assertFalse(certain)

    def test_domain_only_rules_are_certain(self) -> None:
        activity, certain = self.c.classify_without_title(ZEN, tab("www.reddit.com"))
        self.assertEqual((activity.category, certain), (Category.DISTRACTING, True))

    def test_blocked_list_is_certain(self) -> None:
        activity, certain = self.c.classify_without_title(ZEN, tab("tiktok.com"))
        self.assertEqual((activity.category, activity.rule, certain), (Category.BLOCKED, "lista prohibida", True))

    def test_url_rules_need_no_title(self) -> None:
        activity, certain = self.c.classify_without_title(ZEN, tab("example.com", url="https://example.com/shorts/1"))
        self.assertEqual((activity.category, certain), (Category.BLOCKED, True))

    def test_unknown_site_is_certain_default(self) -> None:
        activity, certain = self.c.classify_without_title(ZEN, tab("wikipedia.org"))
        self.assertEqual((activity.category, activity.rule, certain), (Category.NEUTRAL, "por defecto", True))


class BlockedList(unittest.TestCase):
    def test_blocked_list_beats_rules(self) -> None:
        c = make(
            [Rule("Todo productivo", Category.PRODUCTIVE, title=re.compile(".", I))],
            blocked_apps=("steam",),
            blocked_domains=("tiktok.com",),
        )
        steam = c.classify(STEAM)
        self.assertEqual((steam.category, steam.rule), (Category.BLOCKED, "lista prohibida"))
        tiktok = c.classify(ZEN, tab("www.tiktok.com", "Para ti"))
        self.assertEqual(tiktok.category, Category.BLOCKED)
        self.assertEqual(c.classify(TERMINAL).category, Category.PRODUCTIVE)


if __name__ == "__main__":
    unittest.main()
