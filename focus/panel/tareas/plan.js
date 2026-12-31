/* Qué cabe hoy. Solo cuentas: ni pantalla ni almacén. */

/** Lo que se supone que dura una tarea sin estimar. Se dice siempre que se usa. */
export const GUESS_MIN = 30;
const GAP_S = 5 * 60;

/** Se llena por orden y se corta en la primera que no cabe: lo de detrás no se salta la cola. */
export function fit(items, left) {
  let used = 0;
  let cut = false;
  const rows = items.map((item) => {
    cut = cut || used + item.minutes > left;
    if (!cut) used += item.minutes;
    return { ...item, fits: !cut };
  });
  return { rows, used, total: rows.reduce((n, r) => n + r.minutes, 0), over: rows.filter((r) => !r.fits).length };
}

/** El plan como bloques de reloj desde `now`, y dónde se acaban tus horas (null si cabe todo). */
export function blocks(rows, now, dayEnd) {
  let at = now;
  const list = [];
  for (const [i, row] of rows.entries()) {
    if (at >= dayEnd) break;
    const end = at + row.minutes * 60;
    list.push({ ...row, n: i + 1, start: at, end: Math.min(end, dayEnd) });
    at = end + GAP_S;
  }
  const last = list.filter((b) => b.fits).at(-1);
  return { list, cut: rows.some((r) => !r.fits) ? (last ? last.end : now) : null };
}

/** «1 h 50 min», como en el resto del panel. */
export function minutesText(min) {
  const n = Math.max(0, Math.round(min));
  const h = Math.floor(n / 60);
  if (!h) return `${n} min`;
  return n % 60 ? `${h} h ${n % 60} min` : `${h} h`;
}
