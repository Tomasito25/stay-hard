"""Refuerzo opcional: bloquear la lista prohibida también en /etc/hosts.

/etc/hosts le dice al sistema a qué dirección va cada nombre. Si apuntamos
tiktok.com a 0.0.0.0, ningún programa llega a tiktok.com, ni siquiera otro
navegador sin la extensión. Hace falta sudo para tocarlo (scripts/hosts-block.sh).

Límites (honestos):
  - Solo bloquea nombres exactos: aquí se añaden el dominio y «www.»; otros
    subdominios (m.tiktok.com…) no, y /etc/hosts no admite comodines.
  - Si el navegador usa DNS cifrado (DoH, en Zen: Ajustes → Privacidad → DNS
    sobre HTTPS), se salta /etc/hosts.
  - Con sudo se puede quitar en cualquier momento.
"""

from __future__ import annotations

from collections.abc import Iterable

BEGIN = "# >>> STAY HARD (focus hosts): no edites entre estas marcas"
END = "# <<< STAY HARD"


def strip_block(text: str) -> list[str]:
    """Las líneas del archivo sin el bloque de STAY HARD."""
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.strip() == BEGIN:
            inside = True
            continue
        if inside and line.strip() == END:
            inside = False
            continue
        if not inside:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return out


def render(current: str, domains: Iterable[str], remove: bool = False) -> str:
    """El /etc/hosts nuevo: el actual sin el bloque viejo y, si no se quita, con el nuevo."""
    lines = strip_block(current)
    names = sorted({d.strip().lower() for d in domains if d.strip() and "*" not in d and "?" not in d})
    if not remove and names:
        lines += ["", BEGIN]
        for domain in names:
            for host in (domain, f"www.{domain}"):
                lines += [f"0.0.0.0 {host}", f":: {host}"]
        lines.append(END)
    return "\n".join(lines) + "\n"


def skipped(domains: Iterable[str]) -> list[str]:
    """Dominios de la lista que /etc/hosts no puede bloquear (llevan comodines)."""
    return [d for d in domains if "*" in d or "?" in d]
