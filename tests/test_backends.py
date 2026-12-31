import os
import unittest

from focus.backends import detect_backend
from focus.backends.gnome import window_from_json


class WindowFromJson(unittest.TestCase):
    def test_full_window(self) -> None:
        w = window_from_json(
            {
                "app_id": "org.gnome.Ptyxis.desktop",
                "app_name": "Terminal",
                "wm_class": "org.gnome.Ptyxis",
                "sandboxed_app_id": None,
                "title": "~",
                "pid": os.getpid(),
            }
        )
        self.assertEqual(w.app_id, "org.gnome.Ptyxis")
        self.assertEqual(w.app_name, "Terminal")
        self.assertIsNone(w.sandboxed_app_id)
        self.assertEqual(w.pid, os.getpid())
        self.assertTrue(w.process)  # el nombre de este mismo proceso, leído de /proc

    def test_window_backed_app_is_ignored(self) -> None:
        w = window_from_json({"app_id": "window:42", "wm_class": "raro", "pid": 0, "title": ""})
        self.assertIsNone(w.app_id)
        self.assertIsNone(w.pid)
        self.assertIsNone(w.title)
        self.assertEqual(w.key, "raro")

    def test_garbage_is_tolerated(self) -> None:
        w = window_from_json({"pid": "no", "title": 7})
        self.assertIsNone(w.pid)
        self.assertIsNone(w.title)
        self.assertEqual(w.key, "desconocida")


class Detect(unittest.TestCase):
    def test_gnome_wayland_and_x11(self) -> None:
        self.assertEqual(detect_backend({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "wayland"}), "gnome")
        self.assertEqual(detect_backend({"XDG_CURRENT_DESKTOP": "GNOME", "XDG_SESSION_TYPE": "x11"}), "gnome")

    def test_other_x11_desktop(self) -> None:
        self.assertEqual(detect_backend({"XDG_CURRENT_DESKTOP": "XFCE", "XDG_SESSION_TYPE": "x11"}), "x11")

    def test_no_hints_defaults_to_gnome(self) -> None:
        self.assertEqual(detect_backend({}), "gnome")


if __name__ == "__main__":
    unittest.main()
