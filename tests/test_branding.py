import unittest

from focus.branding import GLYPHS, QUOTES, banner, word_rows


class Branding(unittest.TestCase):
    def test_glyphs_are_5x5(self) -> None:
        for letter, rows in GLYPHS.items():
            self.assertEqual(len(rows), 5, letter)
            for row in rows:
                self.assertEqual(len(row), 5, letter)
                self.assertTrue(set(row) <= {"#", "."}, letter)

    def test_banner_fits_a_small_terminal(self) -> None:
        lines = banner()
        self.assertEqual(len(lines), 5)
        self.assertEqual(len({len(line) for line in lines}), 1, "todas las filas miden lo mismo")
        self.assertLessEqual(len(lines[0]) + 2, 80)  # Ptyxis abre con 80 columnas

    def test_banner_spells_the_words(self) -> None:
        self.assertEqual(word_rows("HARD", on="#", off=".")[2], "#####.#####.####..#...#")

    def test_paint_wraps_each_word(self) -> None:
        line = banner(lambda s: f"<{s}>", lambda s: f"[{s}]")[0]
        self.assertTrue(line.startswith("<") and line.endswith("]"))

    def test_quotes_fit(self) -> None:
        self.assertGreaterEqual(len(QUOTES), 5)
        for quote in QUOTES:
            self.assertLessEqual(len(quote) + 2, 80, quote)


if __name__ == "__main__":
    unittest.main()
