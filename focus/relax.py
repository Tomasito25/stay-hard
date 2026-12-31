"""¿Relaja este cambio de config.yaml las restricciones? ¿Y cuánto?

La regla es una lista cerrada: solo se aplica al momento lo que se sabe que
endurece (o no afecta a nada). Todo lo demás relaja, en dos niveles:

  - Relajar (cuesta la fricción de friction.config): subir minutos de ocio,
    más pausas, reglas productivas nuevas, suavizar un perfil o un desafío de
    sesión, cambiar la zona horaria…
  - Relajar DURO (cuarentena de 3 días y luego un desafío fijo, aunque
    friction.config sea none, y nunca durante una sesión): que algo deje de
    ser distracción o deje de estar prohibido, bajar la propia fricción o
    dejar al vigilante ciego (puerto, backend, navegadores). Es lo que, una
    vez hecho, abre la puerta a todo lo demás.

Endurecer (gratis): añadir a la lista prohibida, bajar minutos, subir esperas,
añadir reglas de distracción (en cualquier sitio, mientras no pasen por
delante de algo más duro), hacer más dura una regla, añadir perfiles…

Las reglas se comparan por su efecto: la primera que encaja decide, así que
una regla nueva o movida «roba» lo que encajaba en las de detrás, y una regla
quitada o recortada «suelta» lo suyo hacia las de detrás o hacia «por
defecto». Cuando no se puede saber si dos reglas tocan lo mismo, se supone
que sí: ante la duda, cuesta.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from .classifier import Rule
from .config import CONFIG_RIGIDITIES, ChallengeDef, Config
from .models import Category
from .schedules import profile_reductions

_STRICTNESS = {Category.PRODUCTIVE: 0, Category.NEUTRAL: 1, Category.DISTRACTING: 2, Category.BLOCKED: 3}
_HARD = _STRICTNESS[Category.DISTRACTING]  # bajar algo desde aquí («distracción» o más) es relajar duro
_NAMES = {Category.PRODUCTIVE: "productivo", Category.NEUTRAL: "neutral", Category.DISTRACTING: "distracción", Category.BLOCKED: "prohibido"}


@dataclass(frozen=True)
class Relax:
    """Una cosa que relaja. `hard`: cuarentena de 3 días y desafío fijo."""

    text: str
    hard: bool = False


def _earn_ease(every_minutes: float) -> float:
    """Lo fácil que es ganar minutos: 0 = nada (no se gana)."""
    return 0.0 if every_minutes <= 0 else 1.0 / every_minutes


def challenge_weaker(old: ChallengeDef, new: ChallengeDef) -> bool:
    if old.type != new.type:
        return True
    if old.type == "wait":
        return new.minutes < old.minutes
    if old.type == "copy_text":
        return new.words < old.words
    if old.type == "math":
        return new.problems < old.problems or new.level < old.level
    return any(step not in new.steps for step in old.steps)


# -- reglas -------------------------------------------------------------------------------
def _pattern(p: object) -> tuple[str, int] | None:
    return None if p is None else (p.pattern, p.flags)  # type: ignore[attr-defined]


def _same_conditions(a: Rule, b: Rule) -> bool:
    return (a.apps, a.domains, _pattern(a.title), _pattern(a.url)) == (b.apps, b.domains, _pattern(b.title), _pattern(b.url))


def _covers(big: Rule, small: Rule) -> bool:
    """¿Encaja `big` con todo lo que encajaba `small`? (Si no se sabe, no.)"""
    for mine, theirs in ((big.apps, small.apps), (big.domains, small.domains)):
        if mine and (not theirs or not set(theirs) <= set(mine)):
            return False
    for mine_p, theirs_p in ((big.title, small.title), (big.url, small.url)):
        if mine_p is not None and _pattern(mine_p) != _pattern(theirs_p):
            return False
    return True


def _wild(pattern: str) -> bool:
    return any(c in pattern for c in "*?[")


def _apps_overlap(a: Sequence[str], b: Sequence[str]) -> bool:
    """Una ventana tiene varios nombres (app, snap, wm_class, proceso): basta con parecerse."""
    return any(_wild(x) or _wild(y) or x in y or y in x for x in a for y in b)


def _domains_overlap(a: Sequence[str], b: Sequence[str]) -> bool:
    return any(_wild(x) or _wild(y) or x == y or x.endswith("." + y) or y.endswith("." + x) for x in a for y in b)


def _may_overlap(a: Rule, b: Rule, browsers: Sequence[str]) -> bool:
    """¿Pueden encajar `a` y `b` con lo mismo? Ante la duda, sí."""
    if a.domains and b.domains and not _domains_overlap(a.domains, b.domains):
        return False
    if a.apps and b.apps and not _apps_overlap(a.apps, b.apps):
        return False
    # Una regla de dominios solo encaja en un navegador: si la otra es de apps que no lo son, no se tocan.
    for doms, apps in ((a, b), (b, a)):
        if doms.domains and not doms.apps and apps.apps and not apps.domains:
            if not _apps_overlap(apps.apps, browsers):
                return False
    return True


def _rule_relaxations(old: Config, new: Config) -> list[Relax]:
    out: list[Relax] = []
    o_rules, n_rules = old.rules, new.rules
    d0, d1 = _STRICTNESS[old.general.default_category], _STRICTNESS[new.general.default_category]
    browsers = tuple(p.lower() for p in new.browsers)

    # 1. Emparejar por nombre (la primera libre con el mismo nombre).
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for i, rule in enumerate(o_rules):
        k = next((k for k, r in enumerate(n_rules) if k not in used and r.name == rule.name), None)
        if k is not None:
            used.add(k)
            pairs.append((i, k))
    # 2. Las que siguen en el mismo orden (la subsecuencia creciente más larga); el resto se ha movido.
    kept = _longest_increasing([k for _, k in pairs])
    kept_pairs = [(i, k) for i, k in pairs if k in kept]
    kept_old = {i for i, _ in kept_pairs}
    kept_new = {k for _, k in kept_pairs}

    def after(k: int) -> list[Rule]:
        return list(n_rules[k + 1 :])

    def fall_floor(rule: Rule, candidates: list[Rule]) -> int:
        """Lo más suave en lo que puede acabar lo que soltaba `rule`."""
        return min([d1] + [_STRICTNESS[r.category] for r in candidates if _may_overlap(rule, r, browsers)])

    def steal_ceiling(rule: Rule, k: int) -> int:
        """Lo más duro que puede robar `rule` puesta en la posición k."""
        return max([d1] + [_STRICTNESS[r.category] for r in after(k) if _may_overlap(rule, r, browsers)])

    def lose(rule: Rule, floor: int, text: str) -> None:
        s = _STRICTNESS[rule.category]
        if floor < s:
            out.append(Relax(text, hard=s >= _HARD))

    def steal(rule: Rule, ceiling: int, text: str) -> None:
        s = _STRICTNESS[rule.category]
        if s < ceiling:
            out.append(Relax(text, hard=ceiling >= _HARD))

    # 3. Las que siguen en su sitio: ¿más suaves, recortadas o ampliadas?
    for i, k in kept_pairs:
        o, n = o_rules[i], n_rules[k]
        so, sn = _STRICTNESS[o.category], _STRICTNESS[n.category]
        if sn < so:
            out.append(Relax(f"la regla «{o.name}» pasa de {_NAMES[o.category]} a {_NAMES[n.category]}", hard=so >= _HARD))
        if _same_conditions(o, n):
            continue
        if not _covers(n, o):
            lose(o, fall_floor(o, after(k)), f"la regla «{o.name}» ({_NAMES[o.category]}) deja fuera cosas que encajaban")
        if not _covers(o, n):
            steal(n, steal_ceiling(n, k), f"la regla «{n.name}» ({_NAMES[n.category]}) encaja con cosas nuevas")

    # 4. Quitadas o movidas: lo suyo cae en otras reglas o en «por defecto».
    for i, o in enumerate(o_rules):
        if i in kept_old:
            continue
        still = any(r.name == o.name for r in n_rules)
        verb = "mueve" if still else "quita"
        lose(o, fall_floor(o, list(n_rules)), f"{verb} la regla «{o.name}» ({_NAMES[o.category]})")
    # 5. Nuevas o movidas: roban lo que encajaba en las de detrás o en «por defecto».
    for k, n in enumerate(n_rules):
        if k in kept_new:
            continue
        moved = any(r.name == n.name for r in o_rules)
        ceiling = steal_ceiling(n, k)
        if _STRICTNESS[n.category] < ceiling:
            harder = [r for r in after(k) if _may_overlap(n, r, browsers) and _STRICTNESS[r.category] > _STRICTNESS[n.category]]
            if harder:
                top = max(harder, key=lambda r: _STRICTNESS[r.category])
                text = f"«{n.name}» pasa a {_NAMES[n.category]} por delante de «{top.name}» ({_NAMES[top.category]})"
            else:
                verb = "mueve" if moved else "añade"
                text = f"{verb} la regla «{n.name}» ({_NAMES[n.category]}), más suave que «por defecto»"
            out.append(Relax(text, hard=ceiling >= _HARD))

    if d1 < d0:
        out.append(Relax(f"suaviza default_category ({old.general.default_category.value} → {new.general.default_category.value})", hard=d0 >= _HARD))
    # Una misma regla puede salir por dos caminos: una vez basta.
    seen: dict[str, Relax] = {}
    for item in out:
        seen[item.text] = Relax(item.text, item.hard or (item.text in seen and seen[item.text].hard))
    return list(seen.values())


def _longest_increasing(values: list[int]) -> set[int]:
    """Los valores de la subsecuencia creciente más larga (las reglas que no se han movido)."""
    if not values:
        return set()
    best: list[list[int]] = []
    for v in values:
        candidates = [seq for seq in best if seq[-1] < v]
        seq = max(candidates, key=len, default=[]) + [v]
        best.append(seq)
    return set(max(best, key=len))


# -- todo lo demás -------------------------------------------------------------------------
def relaxations(
    old: Config,
    new: Config,
    used_profiles: Collection[str] = (),
    used_challenges: Collection[str] = (),
) -> list[Relax]:
    """Lo que relaja `new` frente a `old`, con su nivel. Vacía = se puede aplicar ya."""
    out: list[Relax] = []
    g0, g1 = old.general, new.general
    if g1.idle_minutes != g0.idle_minutes:
        # Bajarlo deja de contar antes la distracción pasiva; subirlo cuenta como trabajo
        # (y da minutos de ocio) el rato que no estás. Las dos cosas relajan.
        out.append(Relax(f"cambia los minutos para contar como inactivo ({g0.idle_minutes:g} → {g1.idle_minutes:g})"))
    if g1.day_starts_at != g0.day_starts_at:
        out.append(Relax("cambia la hora a la que empieza el día"))
    if g1.timezone != g0.timezone:
        out.append(Relax("cambia la zona horaria"))
    if g1.backend != g0.backend:
        out.append(Relax("cambia el backend (el vigilante podría quedarse ciego)", hard=True))
    if g1.quit_wait_minutes < g0.quit_wait_minutes:
        out.append(Relax(f"baja la espera para parar la vigilancia de {g0.quit_wait_minutes:g} a {g1.quit_wait_minutes:g} min", hard=True))
    if new.server.port != old.server.port:
        out.append(Relax("cambia el puerto de la API (la extensión de Zen dejaría de conectar)", hard=True))

    b0, b1 = old.budget, new.budget
    if b1.daily_minutes > b0.daily_minutes:
        out.append(Relax(f"sube los minutos de ocio de {b0.daily_minutes:g} a {b1.daily_minutes:g}"))
    if _earn_ease(b1.earn_every_productive_minutes) > _earn_ease(b0.earn_every_productive_minutes):
        out.append(Relax("facilita ganar minutos"))
    if b1.max_earned_minutes > b0.max_earned_minutes:
        out.append(Relax(f"sube el tope de minutos ganados de {b0.max_earned_minutes:g} a {b1.max_earned_minutes:g}"))
    for name in ("block", "persistent_notice", "lock_screen"):
        if getattr(b0.when_exhausted, name) and not getattr(b1.when_exhausted, name):
            out.append(Relax(f"desactiva when_exhausted.{name}"))
    if old.blocking.app_action == "close" and new.blocking.app_action == "minimize":
        out.append(Relax("las apps bloqueadas pasan de cerrarse a solo minimizarse"))

    for removed in (x for x in old.browsers if x not in new.browsers):
        out.append(Relax(f"quita {removed} de los navegadores (dejaría de mirar sus pestañas)", hard=True))
    for removed in (x for x in old.blocked_apps if x not in new.blocked_apps):
        out.append(Relax(f"quita {removed} de la lista prohibida (apps)", hard=True))
    for removed in (x for x in old.blocked_domains if x not in new.blocked_domains):
        out.append(Relax(f"quita {removed} de la lista prohibida (webs)", hard=True))

    out += _rule_relaxations(old, new)

    for profile in old.profiles:
        replacement = new.profile(profile.name)
        if replacement is None:
            if profile.name in used_profiles:
                out.append(Relax(f"quita el perfil «{profile.name}», que usa un horario"))
            continue
        out += [Relax(f"perfil «{profile.name}»: {r}") for r in profile_reductions(profile, replacement)]

    f0, f1 = old.friction, new.friction
    if CONFIG_RIGIDITIES.index(f1.config) < CONFIG_RIGIDITIES.index(f0.config):
        out.append(Relax(f"baja la fricción de config.yaml de {f0.config} a {f1.config}", hard=True))
    elif f1.config == f0.config == "delay" and f1.config_delay_minutes < f0.config_delay_minutes:
        out.append(Relax("baja la espera para relajar config.yaml", hard=True))
    elif f1.config == f0.config == "challenge" and f1.config_challenge != f0.config_challenge:
        out.append(Relax("cambia el desafío para relajar config.yaml", hard=True))
    if f0.escalate and not f1.escalate:
        out.append(Relax("desactiva la escalada de desafíos", hard=True))

    s0, s1 = old.sessions, new.sessions
    if s1.max_pauses > s0.max_pauses:
        out.append(Relax(f"permite más pausas por sesión ({s0.max_pauses} → {s1.max_pauses})"))
    if s1.max_pause_minutes > s0.max_pause_minutes:
        out.append(Relax(f"alarga las pausas ({s0.max_pause_minutes:g} → {s1.max_pause_minutes:g} min)"))
    if s1.stopwatch_min_minutes < s0.stopwatch_min_minutes:
        out.append(Relax(f"baja el mínimo del cronómetro ({s0.stopwatch_min_minutes:g} → {s1.stopwatch_min_minutes:g} min)"))
    if s1.delay_minutes < s0.delay_minutes:
        out.append(Relax(f"baja la espera para rendirse en una sesión ({s0.delay_minutes:g} → {s1.delay_minutes:g} min)"))
    if s1.challenge != s0.challenge:
        out.append(Relax("cambia el desafío para rendirse en una sesión"))
    p0, p1 = s0.idle_pause_minutes, s1.idle_pause_minutes
    if (p0 > 0 and p1 == 0) or (p0 > 0 and p1 > p0):
        out.append(Relax("la sesión tarda más en congelarse si te vas" if p1 else "la sesión ya no se congela si te vas"))

    referenced = set(used_challenges) | {f0.config_challenge, f1.config_challenge}
    if s0.challenge:
        referenced.add(s0.challenge)
    for challenge in old.challenges:
        replacement = new.challenge(challenge.name)
        friction_one = challenge.name == f0.config_challenge or challenge.name in _combo_parts(old, f0.config_challenge)
        if replacement is None:
            if challenge.name in referenced:
                out.append(Relax(f"quita el desafío «{challenge.name}», que está en uso", hard=friction_one))
        elif challenge_weaker(challenge, replacement):
            out.append(Relax(f"suaviza el desafío «{challenge.name}»", hard=friction_one))
    return out


def _combo_parts(config: Config, name: str) -> set[str]:
    found = config.challenge(name)
    return set(found.steps) if found is not None and found.type == "combo" else set()


def config_relaxations(
    old: Config,
    new: Config,
    used_profiles: Collection[str] = (),
    used_challenges: Collection[str] = (),
) -> list[str]:
    """Solo los textos (para quien no necesita el nivel)."""
    return [r.text for r in relaxations(old, new, used_profiles, used_challenges)]
