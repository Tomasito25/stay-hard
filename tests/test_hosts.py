import unittest

from focus.hosts import BEGIN, END, render, skipped

ORIGINAL = "127.0.0.1 localhost\n127.0.1.1 mi-equipo\n\n::1 ip6-localhost\n"


class Hosts(unittest.TestCase):
    def test_adds_a_marked_block(self) -> None:
        text = render(ORIGINAL, ["tiktok.com", "instagram.com"])
        self.assertTrue(text.startswith(ORIGINAL.rstrip("\n")))
        block = text[text.index(BEGIN) : text.index(END)]
        for line in ("0.0.0.0 tiktok.com", ":: tiktok.com", "0.0.0.0 www.tiktok.com", "0.0.0.0 instagram.com"):
            self.assertIn(line, block)

    def test_is_idempotent_and_reversible(self) -> None:
        once = render(ORIGINAL, ["tiktok.com"])
        self.assertEqual(render(once, ["tiktok.com"]), once)
        self.assertEqual(render(once, ["tiktok.com"], remove=True), ORIGINAL)

    def test_updates_the_list(self) -> None:
        old = render(ORIGINAL, ["tiktok.com"])
        new = render(old, ["instagram.com"])
        self.assertNotIn("tiktok.com", new)
        self.assertIn("instagram.com", new)
        self.assertEqual(new.count(BEGIN), 1)

    def test_wildcards_cannot_go_in_hosts(self) -> None:
        self.assertNotIn("*", render(ORIGINAL, ["*.example.com"]))
        self.assertEqual(skipped(["*.example.com", "tiktok.com"]), ["*.example.com"])


if __name__ == "__main__":
    unittest.main()
