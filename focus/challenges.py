"""Desafíos: lo que cuesta saltarse algo que tú mismo decidiste.

Tipos (se configuran en config.yaml, sección challenges):
  wait       esperar N minutos con la ventana abierta (si la cierras, empiezas de nuevo)
  copy_text  copiar a mano un texto de N palabras (pegar no vale)
  math       resolver N cuentas (nivel 1, 2 o 3)
  combo      varios de los anteriores seguidos

Escalada (friction.escalate): cada desafío superado hoy para saltarte algo
multiplica el siguiente por 1,5 (como mucho ×4): más espera, más palabras,
más cuentas.

Todo se comprueba en el vigilante, no en la ventana: el tiempo con su reloj
monotónico (no se puede adelantar) y las respuestas guardadas solo allí.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from .config import ChallengeDef, Config

MAX_FACTOR = 4.0
SECONDS_PER_WORD = 0.5  # más rápido que 120 palabras por minuto es pegar, no escribir
SECONDS_PER_PROBLEM = 2.0
TYPO_RATIO = 0.02  # se perdona un 2 % de erratas (y al menos 2)


@dataclass
class Step:
    kind: str  # wait | copy_text | math
    seconds: float = 0.0
    text: str = ""
    questions: tuple[str, ...] = ()
    answers: tuple[int, ...] = field(default=(), repr=False)  # nunca sale del vigilante
    min_seconds: float = 0.0

    def public(self) -> dict[str, Any]:
        data: dict[str, Any] = {"kind": self.kind}
        if self.kind == "wait":
            data["seconds"] = round(self.seconds)
        elif self.kind == "copy_text":
            data["text"] = self.text
            data["words"] = len(self.text.split())
        else:
            data["questions"] = list(self.questions)
        return data


def escalation_factor(passed_today: int, escalate: bool) -> float:
    if not escalate:
        return 1.0
    return min(MAX_FACTOR, 1.5**passed_today)


def load_texts(user_file: Path | None = None) -> list[str]:
    """Frases para copiar: las de serie y, si existe, ~/.config/focus/textos.txt (una por línea)."""
    lines = resources.files("focus").joinpath("data/textos.txt").read_text(encoding="utf-8").splitlines()
    if user_file is not None and user_file.exists():
        lines += user_file.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def passage(words: int, rng: random.Random, sentences: list[str]) -> str:
    """Un texto de al menos `words` palabras, con frases enteras seguidas."""
    order = sentences[:]
    rng.shuffle(order)
    chosen: list[str] = []
    count = 0
    i = 0
    while count < words:
        sentence = order[i % len(order)]
        chosen.append(sentence)
        count += len(sentence.split())
        i += 1
    return " ".join(chosen)


def math_problems(n: int, level: int, rng: random.Random) -> list[tuple[str, int]]:
    problems: list[tuple[str, int]] = []
    for _ in range(n):
        if level <= 1:
            a, b = rng.randint(10, 99), rng.randint(10, 99)
            if rng.random() < 0.5:
                problems.append((f"{a} + {b}", a + b))
            else:
                a, b = max(a, b), min(a, b)
                problems.append((f"{a} − {b}", a - b))
        elif level == 2:
            if rng.random() < 0.5:
                a, b = rng.randint(100, 999), rng.randint(100, 999)
                if rng.random() < 0.5:
                    problems.append((f"{a} + {b}", a + b))
                else:
                    a, b = max(a, b), min(a, b)
                    problems.append((f"{a} − {b}", a - b))
            else:
                a, b = rng.randint(12, 99), rng.randint(3, 9)
                problems.append((f"{a} × {b}", a * b))
        else:
            if rng.random() < 0.5:
                a, b = rng.randint(12, 99), rng.randint(12, 99)
                problems.append((f"{a} × {b}", a * b))
            else:
                b, q = rng.randint(3, 9), rng.randint(15, 120)
                problems.append((f"{b * q} ÷ {b}", q))
    return problems


def build_steps(
    challenge: ChallengeDef, config: Config, factor: float, rng: random.Random, sentences: list[str]
) -> list[Step]:
    if challenge.type == "combo":
        steps: list[Step] = []
        for name in challenge.steps:
            part = config.challenge(name)
            if part is not None and part.type != "combo":
                steps += build_steps(part, config, factor, rng, sentences)
        return steps
    if challenge.type == "wait":
        return [Step("wait", seconds=challenge.minutes * 60 * factor)]
    if challenge.type == "copy_text":
        text = passage(round(challenge.words * factor), rng, sentences)
        return [Step("copy_text", text=text, min_seconds=len(text.split()) * SECONDS_PER_WORD)]
    problems = math_problems(round(challenge.problems * factor), challenge.level, rng)
    return [
        Step(
            "math",
            questions=tuple(q for q, _ in problems),
            answers=tuple(a for _, a in problems),
            min_seconds=len(problems) * SECONDS_PER_PROBLEM,
        )
    ]


# El desafío de la cuarentena (sacar algo de distracción, bajar la fricción…): fijo,
# no se puede tocar desde config.yaml. Si se pudiera suavizar, no serviría de nada.
QUARANTINE_PARTS = (
    ChallengeDef("cuarentena: espera", "wait", minutes=15),
    ChallengeDef("cuarentena: texto", "copy_text", words=120),
    ChallengeDef("cuarentena: cuentas", "math", problems=8, level=3),
)
QUARANTINE_CHALLENGE = ChallengeDef("cuarentena", "combo", steps=tuple(c.name for c in QUARANTINE_PARTS))


def quarantine_steps(config: Config, factor: float, rng: random.Random, sentences: list[str]) -> list[Step]:
    steps: list[Step] = []
    for part in QUARANTINE_PARTS:
        steps += build_steps(part, config, factor, rng, sentences)
    return steps


def _distance(a: str, b: str) -> int:
    """Distancia de Levenshtein: cuántas letras hay que cambiar, poner o quitar."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def check_text(expected: str, typed: str) -> tuple[bool, str]:
    want = " ".join(expected.split())
    got = " ".join(typed.split())
    errors = _distance(want, got)
    allowed = max(2, int(len(want) * TYPO_RATIO))
    if errors <= allowed:
        return True, "texto correcto"
    return False, f"hay {errors} letras distintas al original (se perdonan {allowed})"


def check_math(expected: tuple[int, ...], given: list[Any]) -> tuple[bool, str]:
    if len(given) != len(expected):
        return False, f"faltan respuestas ({len(given)} de {len(expected)})"
    wrong = 0
    for want, got in zip(expected, given, strict=True):
        try:
            if int(str(got).strip()) != want:
                wrong += 1
        except ValueError:
            wrong += 1
    if wrong:
        return False, f"{wrong} de {len(expected)} cuentas están mal"
    return True, "todas bien"
