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

/**
 * Un día para cada cosa: el primero donde cabe. `days`: [{ date, size, room }]; `items`, por orden de prisa:
 * { id, minutes, last, after, from }, con `last` el último día que vale, `after` la que va antes y `from` el primero.
 * Devuelve id → día, o null si no hay sitio. Lo que se entrega nunca queda fuera ni pasa de su día: si no cabe antes,
 * va al más libre de los que le quedan.
 */
export function spread(items, days) {
  const room = new Map(days.map((d) => [d.date, d.room]));
  const por = new Map(items.map((x) => [x.id, x]));
  const sitio = new Map();
  const entero = Math.max(...days.map((d) => d.size));
  const colocar = (x) => {
    if (sitio.has(x.id)) return sitio.get(x.id);
    const antes = por.has(x.after) ? colocar(por.get(x.after)) : '';
    const valen = antes === null ? [] : days.filter((d) => d.date >= antes && d.date >= (x.from || '') && (!x.last || d.date <= x.last));
    // Lo que no cabe en ningún día entero va a uno que esté vacío.
    const cabe = (d) => x.minutes <= room.get(d.date) || (x.minutes > entero && room.get(d.date) === entero);
    const libre = () => valen.reduce((a, b) => (room.get(b.date) > room.get(a.date) ? b : a));
    const dia = valen.find(cabe) || (valen.length && x.last && x.last <= days.at(-1).date ? libre() : null);
    if (dia) room.set(dia.date, room.get(dia.date) - x.minutes);
    sitio.set(x.id, dia ? dia.date : null);
    return sitio.get(x.id);
  };
  items.forEach(colocar);
  return sitio;
}
