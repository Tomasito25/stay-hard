/*
 * Captura enriquecida sin formularios: se escribe una línea y ya. Los detalles van dentro del propio texto,
 * escritos como se habla (natural.js) o con marcas:
 *
 *   Entregar el ensayo el viernes a las 17:00
 *   Comprar PLA @calle !mañana
 *   Sacar la basura *lun,mie,vie
 *   Entregar la memoria ^20/09
 *
 *   @  contexto        !  fecha planificada     #  proyecto (#P04 o nombre)
 *   *  repetición      ^  fecha tope            %  aviso (%9:00, %mañana-18)
 *   !! no negociar
 *
 * Nada que no se entienda se pierde: se queda en el título.
 */

import { minutesText } from './plan.js';
import { understand } from './natural.js';
import { firstDate, recurrenceLabel } from './recur.js';
import { today, addDays, iso, parseISO, plain as limpio, dayLong } from './util.js';

const DIAS = {
  dom: 0, domingo: 0,
  lun: 1, lunes: 1,
  mar: 2, martes: 2,
  mie: 3, miercoles: 3,
  jue: 4, jueves: 4,
  vie: 5, viernes: 5,
  sab: 6, sabado: 6,
};

/* --------------------------------- Fechas -------------------------------- */

export function parseDate(raw) {
  const v = limpio(raw);
  if (!v) return null;

  if (v === 'hoy') return today();
  if (v === 'manana' || v === 'man') return addDays(today(), 1);
  if (v === 'pasado') return addDays(today(), 2);

  // +3d  /  3d  /  +2s (semanas)
  let m = v.match(/^\+?(\d{1,3})([ds])?$/);
  if (m) return addDays(today(), Number(m[1]) * (m[2] === 's' ? 7 : 1));

  // Próximo lunes, martes…
  if (DIAS[v] !== undefined) {
    const objetivo = DIAS[v];
    for (let i = 1; i <= 7; i += 1) {
      const d = addDays(today(), i);
      if (parseISO(d).getDay() === objetivo) return d;
    }
  }

  // 2026-09-12
  if (/^\d{4}-\d{2}-\d{2}$/.test(v)) {
    const d = parseISO(v);
    return Number.isNaN(d.getTime()) ? null : v;
  }

  // 12/09  ·  12-09  ·  12/09/2026
  m = v.match(/^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?$/);
  if (m) {
    const dia = Number(m[1]);
    const mes = Number(m[2]) - 1;
    let anio = m[3] ? Number(m[3]) : parseISO(today()).getFullYear();
    if (anio < 100) anio += 2000;
    const d = new Date(anio, mes, dia);
    if (d.getMonth() !== mes || d.getDate() !== dia) return null;
    // Sin año explícito y ya pasada: se entiende el año que viene.
    if (!m[3] && iso(d) < today()) d.setFullYear(anio + 1);
    return iso(d);
  }
  return null;
}

/* ------------------------------- Repeticion ------------------------------ */

export function parseRecurrence(raw) {
  const v = limpio(raw);
  if (!v) return null;

  if (['diario', 'dia', 'd', 'cada-dia'].includes(v)) return { kind: 'daily' };
  if (['semanal', 'semana', 's'].includes(v)) return { kind: 'interval', n: 7 };
  if (['mensual', 'mes'].includes(v)) return { kind: 'monthly', day: 1 };

  // mes-15  ·  dia-15   (día concreto de cada mes)
  let m = v.match(/^(?:mes|dia)-(\d{1,2})$/);
  if (m) return { kind: 'monthly', day: Number(m[1]) };

  // 3d  ·  cada-3d  ·  3   (cada N días)
  m = v.match(/^(?:cada-)?(\d{1,3})d?$/);
  if (m) return { kind: 'interval', n: Number(m[1]) };

  // lun,mie,vie
  const partes = v.split(/[,+]/).filter(Boolean);
  if (partes.length && partes.every((p) => DIAS[p] !== undefined)) {
    return { kind: 'weekdays', days: [...new Set(partes.map((p) => DIAS[p]))].sort() };
  }
  return null;
}

/* --------------------------------- Avisos -------------------------------- */

/**
 * «%9», «%18:30», «%mañana-9», «%lun-18», «%12/09-9:15».
 * Devuelve { day, time } sin resolver: el día definitivo depende de si la
 * línea trae fecha de acción, y eso se sabe al final del análisis.
 */
export function parseReminder(raw) {
  const v = limpio(raw);
  if (!v) return null;
  const m = v.match(/^(?:(.+)-)?(\d{1,2})(?::(\d{2}))?$/);
  if (!m) return null;
  const hh = Number(m[2]);
  const mm = m[3] ? Number(m[3]) : 0;
  if (hh > 23 || mm > 59) return null;
  const day = m[1] ? parseDate(m[1]) : null;
  if (m[1] && !day) return null;
  return { day, time: `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}` };
}

const hhmm = () => new Date().toTimeString().slice(0, 5);

/** Día del aviso: el escrito, o el de acción, o hoy (mañana si la hora ya pasó). */
export function resolveReminder(r, dueDate = null) {
  if (!r) return null;
  if (r.day) return `${r.day}T${r.time}`;
  if (dueDate) return `${dueDate}T${r.time}`;
  return `${r.time > hhmm() ? today() : addDays(today(), 1)}T${r.time}`;
}

/* -------------------------------- Contexto ------------------------------- */

function normContext(valor, contextos) {
  const bruto = `@${String(valor).replace(/^@+/, '')}`;
  const encontrado = contextos.find((c) => limpio(c) === limpio(bruto));
  return encontrado || bruto.toLowerCase();
}

function matchProject(valor, proyectos) {
  const codigo = /^p(\d{1,3})$/i.exec(String(valor).trim());
  if (codigo) {
    const n = Number(codigo[1]);
    const exacto = proyectos.find((p) => p.code && Number(p.code.slice(1)) === n);
    if (exacto) return exacto;
  }
  const v = limpio(valor).replace(/[-_]/g, ' ');
  if (!v) return null;
  return proyectos.find((p) => limpio(p.name) === v)
    || proyectos.find((p) => limpio(p.name).startsWith(v))
    || proyectos.find((p) => limpio(p.name).includes(v))
    || null;
}

/* --------------------------------- Parser -------------------------------- */

/** Qué dice cada marca. Devuelve los campos, o nada si no se entiende: entonces es texto. */
function marca(palabra, { projects, contexts }) {
  if (palabra === '!!') return { isCommitment: true };
  const valor = palabra.slice(1);
  if (!valor) return null;
  const si = (campo, v) => (v ? { [campo]: v } : null);
  switch (palabra[0]) {
    case '@': return { context: normContext(valor, contexts) };
    case '#': { const p = matchProject(valor, projects); return p ? { projectId: p.id } : { projectName: valor.replace(/[-_]/g, ' ') }; }
    case '!': return si('dueDate', parseDate(valor));
    case '^': return si('deadline', parseDate(valor));
    case '*': return si('recurrence', parseRecurrence(valor));
    case '%': return si('aviso', parseReminder(valor));
    default: return null;
  }
}

const TAPADO = '\u0000';
const tapar = (text, trozos) => trozos.reduce((t, x) => t.slice(0, x.start) + TAPADO.repeat(x.end - x.start) + t.slice(x.end), text);

/**
 * Lo que dice una línea. `found` es dónde lo dice, para enseñarlo y poder quitarlo: [{ fields, start, end, phrase }],
 * con las posiciones de `text`; sin `phrase` es una marca. `ignore`: frases que no eran eso. `day`: para cuándo es si la
 * línea no lo dice. Con `natural` en false, solo las marcas.
 */
export function parseCapture(raw, { projects = [], contexts = [], ignore = new Set(), day = null, natural = true } = {}) {
  const text = String(raw || '').normalize('NFC').replace(/\s+/g, ' ').trim();
  const dicho = {};
  const marcas = [];
  for (const m of text.matchAll(/\S+/g)) {
    const campos = marca(m[0], { projects, contexts });
    if (!campos) continue;
    Object.assign(dicho, campos);
    marcas.push({ fields: Object.keys(campos), start: m.index, end: m.index + m[0].length });
  }
  const libre = tapar(text, marcas);
  const taken = new Set([...Object.keys(dicho), dicho.aviso && 'time']);
  let { found: frases, time = null, orTime = null, ...visto } = natural ? understand(libre, { taken, ignore }) : { found: [] };
  let title = titulo(tapar(libre, frases.filter((x) => !x.keep)));
  // «Mañana», a secas, es un título: si entenderlo lo deja sin nada, no había nada que entender.
  if (!title && frases.length) { title = titulo(libre); frases = []; visto = {}; time = null; }

  const { aviso = time && { day: null, time }, ...campos } = { ...visto, ...dicho };
  const out = {
    title, context: null, projectId: null, projectName: null, dueDate: day, deadline: null, recurrence: null, isCommitment: false, minutes: null,
    ...campos, text, found: [...marcas, ...frases],
  };
  if (orTime && !out.recurrence && (out.dueDate || today()) === today() && aviso.time <= hhmm() && orTime > hhmm()) aviso.time = orTime;
  // Lo que se repite empieza el primer día que toca; si su hora de hoy ya ha pasado, el siguiente.
  if (out.recurrence && !campos.dueDate) {
    out.dueDate = firstDate(out.recurrence, day || (aviso ? resolveReminder(aviso).slice(0, 10) : today()));
  }
  out.reminder = resolveReminder(aviso, out.dueDate);
  if (time && !out.dueDate) out.dueDate = out.reminder.slice(0, 10); // «a las 18:00» es hoy a las 18:00, no cuando sea
  return out;
}

/** Lo que queda al quitar lo entendido, sin los huecos ni los signos que dejaría colgando. */
function titulo(texto) {
  const limpia = texto.replace(/\(\s*\u0000+\s*\)/g, ' ').replace(/\u0000+/g, ' ').replace(/\s+([,.;:)?!])/g, '$1').replace(/\s+/g, ' ')
    .replace(/^[\s,.;:·-]+(?=\S)|[\s,;:·-]+$/g, '').trim();
  if (texto[0] !== TAPADO) return limpia;
  const nombre = limpia.replace(/^del? (?=\S)/i, ''); // «1 hora de inglés» es «Inglés»
  return nombre.charAt(0).toUpperCase() + nombre.slice(1);
}

/* ------------------------------ Lo entendido ------------------------------ */

/** Qué decir de cada campo. `dicho`: los campos que salen en la línea, y `day`, el de la columna: para no repetir el día. */
const DECIR = {
  dueDate: (p) => `para ${dayLong(p.dueDate)}`,
  deadline: (p) => `fecha tope ${dayLong(p.deadline)}`,
  aviso: (p, { dicho, day }) => {
    const dia = p.reminder.slice(0, 10);
    return `aviso ${dia === p.dueDate && (dicho.has('dueDate') || dicho.has('recurrence') || dia === day) ? '' : `${dayLong(dia)} `}a las ${p.reminder.slice(11)}`;
  },
  recurrence: (p, { dicho }) => `${recurrenceLabel(p.recurrence).toLowerCase().replaceAll('·', ', ')}${dicho.has('dueDate') ? '' : `, desde ${dayLong(p.dueDate)}`}`,
  minutes: (p) => minutesText(p.minutes),
  context: (p) => p.context,
  projectId: (p, { projects }) => `en ${projects.find((x) => x.id === p.projectId)?.name || 'su proyecto'}`,
  projectName: (p) => `en ${p.projectName}, proyecto nuevo`,
  isCommitment: () => 'no negociar',
};
DECIR.time = DECIR.aviso;

/** Lo entendido, para leerlo antes de guardar: [{ label, found }]. Un campo escrito dos veces se dice una: vale el último. */
export function describe(parsed, { projects = [], day = null } = {}) {
  const ultimo = new Map(parsed.found.flatMap((f) => f.fields.map((campo) => [campo, f])));
  const dicho = new Set(ultimo.keys());
  return parsed.found.toSorted((a, b) => a.start - b.start)
    .map((found) => ({ found, label: found.fields.filter((c) => ultimo.get(c) === found && DECIR[c]).map((c) => DECIR[c](parsed, { projects, dicho, day })).join(', ') }))
    .filter((x) => x.label);
}

/** La línea sin una de sus marcas, para cuando se quita desde lo entendido. */
export const without = (parsed, { start, end }) => `${parsed.text.slice(0, start)}${parsed.text.slice(end)}`.replace(/\s+/g, ' ').trim();
