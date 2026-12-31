"""Qué cambios de config.yaml relajan (cuestan) y cuáles endurecen (gratis); y los desafíos."""

import random
import unittest

from focus.challenges import (
    SECONDS_PER_WORD,
    build_steps,
    check_math,
    check_text,
    escalation_factor,
    load_texts,
    math_problems,
    passage,
)
from focus.config import example_config_text, parse_config
from focus.relax import config_relaxations

BASE = example_config_text()


def relax(new_text: str, **kw: object) -> list[str]:
    return config_relaxations(parse_config(BASE), parse_config(new_text), **kw)  # type: ignore[arg-type]


class Relaxations(unittest.TestCase):
    def test_same_file_or_comments(self) -> None:
        self.assertEqual(relax(BASE), [])
        self.assertEqual(relax("# un comentario nuevo\n" + BASE), [])

    def test_tightening_is_free(self) -> None:
        for change in (
            ("max_earned_minutes: 30", "max_earned_minutes: 10"),
            ("earn_every_productive_minutes: 10", "earn_every_productive_minutes: 0"),
            ("    - instagram.com\n", "    - instagram.com\n    - reddit.com\n"),
            ("lock_screen: false", "lock_screen: true"),
            ("app_action: minimize", "app_action: close"),
            ("quit_wait_minutes: 10", "quit_wait_minutes: 30"),
        ):
            self.assertNotEqual(BASE.replace(*change), BASE, change)
            self.assertEqual(relax(BASE.replace(*change)), [], change)

    def test_relaxing_costs(self) -> None:
        for change, fragment in (
            (("daily_minutes: 0", "daily_minutes: 30"), "sube los minutos"),
            (("    - tiktok.com\n", ""), "tiktok.com"),
            (("earn_every_productive_minutes: 10", "earn_every_productive_minutes: 5"), "ganar minutos"),
            (("block: true", "block: false"), "when_exhausted.block"),
            (("quit_wait_minutes: 10", "quit_wait_minutes: 1"), "espera para parar"),
            (('day_starts_at: "00:00"', 'day_starts_at: "04:00"'), "empieza el día"),
            (("port: 47474", "port: 47475"), "puerto"),
            (("config: challenge", "config: delay"), "fricción"),
        ):
            joined = "; ".join(relax(BASE.replace(*change)))
            self.assertIn(fragment, joined, change)

    def test_sessions(self) -> None:
        for change, fragment in (
            (("max_pauses: 2", "max_pauses: 3"), "más pausas"),
            (("max_pause_minutes: 10", "max_pause_minutes: 20"), "alarga las pausas"),
            (("stopwatch_min_minutes: 25", "stopwatch_min_minutes: 5"), "mínimo del cronómetro"),
            (("  delay_minutes: 5\n", "  delay_minutes: 1\n"), "espera para rendirse"),
            (("  max_pauses: 2\n", "  max_pauses: 2\n  challenge: cuentas\n"), "desafío para rendirse"),
        ):
            self.assertNotEqual(BASE.replace(*change), BASE, change)
            self.assertIn(fragment, "; ".join(relax(BASE.replace(*change))), change)
        # Endurecer o cambiar solo los valores por defecto (cada sesión elige los suyos gratis): gratis.
        for change in (
            ("max_pauses: 2", "max_pauses: 1"),
            ("max_pause_minutes: 10", "max_pause_minutes: 5"),
            ("stopwatch_min_minutes: 25", "stopwatch_min_minutes: 40"),
            ("default_minutes: 50", "default_minutes: 25"),
            ("default_rigidity: challenge", "default_rigidity: locked"),
        ):
            self.assertNotEqual(BASE.replace(*change), BASE, change)
            self.assertEqual(relax(BASE.replace(*change)), [], change)

    def test_rules(self) -> None:
        # Hacer más dura una regla que ya existe: gratis.
        stricter = BASE.replace(
            "  - name: Juegos y chats\n    app:", "  - name: Juegos y chats\n    app:"
        ).replace("      - telegram-desktop\n    category: distracting", "      - telegram-desktop\n    category: blocked")
        self.assertEqual(relax(stricter), [])
        # Suavizar, quitar o reordenar: cuesta.
        softer = BASE.replace("      - telegram-desktop\n    category: distracting", "      - telegram-desktop\n    category: neutral")
        self.assertIn("Juegos y chats", "; ".join(relax(softer)))
        # Añadir al final una regla de distracción: gratis; una productiva: cuesta.
        self.assertEqual(relax(BASE + "  - {name: Chess, domain: chess.com, category: distracting}\n"), [])
        self.assertIn("Wiki", "; ".join(relax(BASE + "  - {name: Wiki, domain: wikipedia.org, category: productive}\n")))

    def test_profiles_and_challenges(self) -> None:
        softer_profile = BASE + "profiles:\n  estudio: {block_categories: [distracting], budget_zero: false}\n"
        self.assertIn("presupuesto", "; ".join(relax(softer_profile)))
        harder_profile = BASE + "profiles:\n  estudio: {block_categories: [distracting, neutral]}\n"
        self.assertEqual(relax(harder_profile), [])
        softer_challenge = BASE + "challenges:\n  texto: {type: copy_text, words: 10}\n"
        self.assertIn("texto", "; ".join(relax(softer_challenge)))
        harder_challenge = BASE + "challenges:\n  texto: {type: copy_text, words: 200}\n"
        self.assertEqual(relax(harder_challenge), [])


class Challenges(unittest.TestCase):
    def setUp(self) -> None:
        self.config = parse_config("")
        self.rng = random.Random(1)
        self.texts = load_texts()

    def test_texts_are_ours(self) -> None:
        self.assertGreaterEqual(len(self.texts), 15)
        text = passage(60, self.rng, self.texts)
        self.assertGreaterEqual(len(text.split()), 60)

    def test_combo_and_escalation(self) -> None:
        steps = build_steps(self.config.challenge("texto_y_espera"), self.config, 1.0, self.rng, self.texts)
        self.assertEqual([s.kind for s in steps], ["wait", "copy_text"])
        self.assertEqual(steps[0].seconds, 300)
        harder = build_steps(self.config.challenge("texto_y_espera"), self.config, 1.5, self.rng, self.texts)
        self.assertEqual(harder[0].seconds, 450)
        self.assertGreater(len(harder[1].text.split()), len(steps[1].text.split()) * 1.3)
        self.assertEqual(steps[1].min_seconds, len(steps[1].text.split()) * SECONDS_PER_WORD)
        self.assertEqual(escalation_factor(0, True), 1.0)
        self.assertEqual(escalation_factor(2, True), 2.25)
        self.assertEqual(escalation_factor(10, True), 4.0)
        self.assertEqual(escalation_factor(10, False), 1.0)

    def test_public_step_hides_answers(self) -> None:
        step = build_steps(self.config.challenge("cuentas"), self.config, 1.0, self.rng, self.texts)[0]
        self.assertNotIn("answers", step.public())
        self.assertEqual(len(step.public()["questions"]), 5)

    def test_check_text(self) -> None:
        text = passage(40, self.rng, self.texts)
        self.assertTrue(check_text(text, text)[0])
        self.assertTrue(check_text(text, "  " + text.replace(" ", "  ") + " ")[0], "los espacios dan igual")
        self.assertTrue(check_text(text, text[:-1])[0], "una errata se perdona")
        self.assertFalse(check_text(text, text[: len(text) // 2])[0])

    def test_math(self) -> None:
        for level in (1, 2, 3):
            for question, answer in math_problems(20, level, self.rng):
                expression = question.replace("×", "*").replace("÷", "//").replace("−", "-")
                self.assertEqual(eval(expression), answer, question)  # noqa: S307 (cuentas generadas aquí)
        self.assertTrue(check_math((3, 4), ["3", " 4 "])[0])
        self.assertFalse(check_math((3, 4), ["3", "5"])[0])
        self.assertFalse(check_math((3, 4), ["3"])[0])


if __name__ == "__main__":
    unittest.main()
