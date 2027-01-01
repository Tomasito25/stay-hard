/* La semana por repartir: qué espera día, hasta cuándo vale y qué tiene ya cada uno. Solo cuentas, sin pantalla. */

import { spread } from './plan.js';
import { nextDate } from './recur.js';
import { addDays, today } from './util.js';
import * as S from './store.js';

const { INBOX, NEXT, SCHEDULED } = S.STATUS;
const DIAS = 7;
const BUSCAR_HUECO = 30; // hasta dónde se busca sitio a lo que no cabe hoy

/** El último día que vale: su fecha tope o la entrega de su proyecto. Una entrega que ya pasó no pone límite. */
export function lastDay(t) {
  const p = S.projectById(t.projectId);
  return [t.deadline, p && p.deadline].filter((d) => d && d >= today()).sort()[0] || null;
}

/** Sin día, o con uno que ya pasó. Lo comprometido, lo que se repite y lo que vence hoy siguen siendo de hoy. */
export function waitsForDay(t) {
  if (t.completed || t.isOneThing || t.isCommitment || t.recurrence || ![NEXT, SCHEDULED].includes(t.status)) return false;
  if (t.deadline && t.deadline <= today()) return false;
  return t.dueDate ? t.dueDate < today() : !(t.reminder && t.reminder.slice(0, 10) >= today());
}

/** Lo que te cabe un día, en minutos: lo que rindes de media o, hoy, lo que te queda. */
const size = (date) => (date === today() ? S.minutesLeft() : Math.round((S.state.hours.capacity || { avg_s: 0 }).avg_s / 60));

/** ¿Hay puesto más de lo que cabe? Lo pasado ya no cuenta. */
export const tooMuch = (date, tareas) => date >= today()
  && tareas.reduce((n, t) => n + (t.status === S.STATUS.WAITING ? 0 : S.minutesToGo(t)), 0) > (size(date) || Infinity);

/**
 * Los próximos `n` días, hoy incluido: { date, size, busy, room }, en minutos. `busy` es lo que ya tiene puesto, contando
 * lo que se repite, y `room`, lo que sobra. Sin contar `fuera`.
 */
function nextDays(n, fuera) {
  const hoy = today();
  const busy = new Map(Array.from({ length: n }, (_, i) => [addDays(hoy, i), 0]));
  const fin = addDays(hoy, n - 1);
  for (const t of S.active()) {
    if (fuera.has(t.id) || ![INBOX, NEXT, SCHEDULED].includes(t.status)) continue;
    let dia = S.dayOf(t);
    if (!dia) continue;
    if (dia < hoy) dia = hoy;
    if (busy.has(dia)) busy.set(dia, busy.get(dia) + S.minutesToGo(t));
    while (t.recurrence && (dia = nextDate(t.recurrence, dia)) <= fin) busy.set(dia, busy.get(dia) + S.minutesOf(t));
  }
  return [...busy].map(([date, min]) => ({ date, size: size(date), busy: min, room: size(date) - min }));
}

/** Cada tarea con lo que hace falta para colocarla. Lo que antes se entrega, antes; los pasos, en su orden. */
function pieces(tareas) {
  const suyas = new Set(tareas.map((t) => t.id));
  const items = new Map(tareas.map((t) => [t.id, { id: t.id, task: t, minutes: S.minutesToGo(t), guessed: !t.minutes, late: S.isOverdue(t), last: lastDay(t), after: null, from: null }]));
  for (const projectId of new Set(tareas.map((t) => t.projectId).filter((id) => id && S.projectOrdered(id)))) {
    const pasos = S.projectSteps(projectId).filter((t) => !t.completed && t.step);
    let after = null;
    let from = null;
    for (const t of pasos) {
      if (suyas.has(t.id)) { Object.assign(items.get(t.id), { after, from }); after = t.id; }
      else if (t.dueDate && (!from || t.dueDate > from)) from = t.dueDate;
    }
    // Si un paso vence antes que los de delante, ellos también.
    let last = null;
    for (const x of pasos.map((t) => items.get(t.id)).filter(Boolean).reverse()) {
      if (last && (!x.last || last < x.last)) x.last = last;
      last = x.last;
    }
  }
  // Lo vencido va detrás de lo que se entrega esta semana y delante de lo demás.
  const prisa = (x) => x.last || (x.late ? addDays(today(), DIAS) : '9999');
  return [...items.values()].sort((a, b) => prisa(a).localeCompare(prisa(b)) || (a.task.step || 0) - (b.task.step || 0) || a.task.createdAt.localeCompare(b.task.createdAt));
}

/** Lo que se puede repartir, por orden de prisa, y los días donde cabe. */
export function weekToSpread() {
  const items = pieces(S.active().filter(waitsForDay));
  return { items, days: nextDays(DIAS, new Set(items.map((x) => x.id))) };
}

/** Lo que se entrega estos días y aún no tiene cuándo. */
export const dueSoon = () => { const fin = addDays(today(), DIAS - 1); return S.active().filter((t) => waitsForDay(t) && (lastDay(t) || '9999') <= fin); };

/** El primer día con hueco, desde mañana, para lo que no cabe hoy: [id, día]. Lo que se entrega hoy no se mueve. */
export function firstRoom(ids) {
  const mueve = ids.map(S.byId).filter((t) => t && !(t.deadline && t.deadline <= today()) && lastDay(t) !== today());
  const sitio = spread(pieces(mueve), nextDays(BUSCAR_HUECO, new Set(ids)).slice(1));
  return [...sitio].filter(([, dia]) => dia);
}
