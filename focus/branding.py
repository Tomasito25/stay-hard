"""Imagen de marca de STAY HARD: el rótulo en bloques y las frases.

Las letras son de 5×5 «píxeles». En la terminal cada píxel es un carácter █
(que es el doble de alto que de ancho, así que salen letras altas y estrechas);
el icono del escritorio (assets/stayhard.svg) usa exactamente las mismas letras.
"""

from __future__ import annotations

import random
from collections.abc import Callable

Paint = Callable[[str], str]

GLYPHS: dict[str, tuple[str, ...]] = {
    "S": ("#####", "#....", "#####", "....#", "#####"),
    "T": ("#####", "..#..", "..#..", "..#..", "..#.."),
    "A": (".###.", "#...#", "#####", "#...#", "#...#"),
    "Y": ("#...#", "#...#", ".###.", "..#..", "..#.."),
    "H": ("#...#", "#...#", "#####", "#...#", "#...#"),
    "R": ("####.", "#...#", "####.", "#..#.", "#...#"),
    "D": ("####.", "#...#", "#...#", "#...#", "####."),
}

# Frases propias en el tono de David Goggins (no son citas suyas).
QUOTES: tuple[str, ...] = (
    "Nadie va a venir a salvarte. Ponte a trabajar.",
    "Cuando crees que no puedes más, vas por el 40 %.",
    "La comodidad es la trampa. Sal de ella.",
    "Tu mente te miente. Tu horario no.",
    "Hoy no se negocia.",
    "Haz lo difícil primero. Lo fácil no te cambia.",
    "Sin excusas. Sin atajos. Sin testigos.",
    "Callo mental: cada día, un poco más duro.",
    "La distracción es una decisión. Decide mejor.",
    "Nadie se acuerda de lo que casi hiciste.",
)


def word_rows(word: str, on: str = "█", off: str = " ") -> list[str]:
    """Las 5 filas de una palabra en letras de bloque."""
    rows = []
    for r in range(5):
        rows.append(".".join(GLYPHS[ch][r] for ch in word).replace("#", on).replace(".", off))
    return rows


def _plain(text: str) -> str:
    return text


def banner(paint_stay: Paint = _plain, paint_hard: Paint = _plain) -> list[str]:
    """«STAY  HARD» en bloques; cada palabra se puede pintar de un color."""
    stay, hard = word_rows("STAY"), word_rows("HARD")
    return [f"{paint_stay(a)}   {paint_hard(b)}" for a, b in zip(stay, hard)]


def random_quote(rng: random.Random | None = None) -> str:
    return (rng or random).choice(QUOTES)
