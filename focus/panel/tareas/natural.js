/*
 * Entender una línea escrita como se habla: «Dentista el 12 de enero a las 17:30», «Repasar mates 2 horas».
 *
 * Son reglas fijas, sin Claude y sin conexión. Cada una busca su frase en lo que nadie ha entendido aún, de la más
 * concreta a la más suelta. Ante la duda, la frase se queda en el título: «la clase del lunes» es una clase, no una
 * fecha. Lo entendido se enseña antes de guardar, y se quita con un toque.
 */

import { today, addDays, iso, parseISO, plain, weekStart } from './util.js';

const TAPADO = '\u0000'; // lo que ya ha leído otra regla
const DIAS = ['domingo', 'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'];
const DIA = `(?:${DIAS.join('|')})`;
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const MES = '(?:ene(?:ro)?|feb(?:rero)?|mar(?:zo)?|abr(?:il)?|mayo?|jun(?:io)?|jul(?:io)?|ago(?:sto)?|sept?(?:iembre)?|oct(?:ubre)?|nov(?:iembre)?|dic(?:iembre)?)';
const CIFRAS = { una: 1, uno: 1, un: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5, seis: 6, siete: 7, ocho: 8, nueve: 9, diez: 10, once: 11, doce: 12 };
const CIFRA = `(?:\\d{1,3}|${Object.keys(CIFRAS).join('|')})`;
const num = (x) => CIFRAS[x] ?? Number(x);

const SUELTA = '(?<![\\w/:.,-])'; // empieza palabra
const ACABA = '(?![\\w/-]|:\\d)';
const FINAL = `(?=\\s*(?:$|[,.;:)!?${TAPADO}]))`; // no le sigue nada más: «el 12» a secas, sí; «el 12 de la lista», no
/** Detrás de estas, un día describe otra cosa: «la clase del lunes», «el periódico de hoy», «por la mañana». */
const NO_TRAS = (mas = '') => `(?<!\\b(?:de|del|sobre|el|la|las|los|una?|cada|por${mas}) )`;
const LISTADO = '|pagina|paginas|pag|tema|temas|ejercicio|ejercicios|capitulo|capitulos|apartado|unidad|nota';

/* ---------------------------------- Días ---------------------------------- */

const proximo = (dia) => { let d = addDays(today(), 1); while (parseISO(d).getDay() !== dia) d = addDays(d, 1); return d; };
const deLaQueViene = (dia) => addDays(weekStart(), 7 + ((dia + 6) % 7));
const DENTRO = { dia: (n) => addDays(today(), n), sem: (n) => addDays(today(), 7 * n), mes: (n) => { const d = parseISO(today()); d.setMonth(d.getMonth() + n); return iso(d); } };

/** Ese día y ese mes, el próximo que llegue. Con un año ya pasado no es para cuándo hacerlo: es historia. */
function fecha(dia, mes, anio) {
  const este = parseISO(today()).getFullYear();
  const anios = anio ? [Number(anio) + (Number(anio) < 100 ? 2000 : 0)] : [este, este + 1];
  return anios.map((a) => new Date(a, mes, dia)).filter((d) => d.getDate() === dia && d.getMonth() === mes).map((d) => iso(d)).find((d) => d >= today()) || null;
}

/** El próximo día 12, sea de este mes o de otro. */
function delMes(dia) {
  const hoy = parseISO(today());
  return [0, 1, 2].map((n) => fecha(dia, (hoy.getMonth() + n) % 12)).filter(Boolean).sort()[0] || null;
}

const TOPE = '(?:(?<tope>antes del?|hasta|como (?:muy )?tarde|como maximo|a mas tardar|(?:con )?(?:fecha )?(?:tope|limite)(?: para)?:?|vence|caduca) |(?<para>para|desde|a partir del?) )?';
const dia = (articulo, cuerpo, cual, { no = '', fin = ACABA } = {}) => [new RegExp(`${SUELTA}${NO_TRAS(no)}${TOPE}(?<art>${articulo})${cuerpo}${fin}`, 'g'), cual];
const avisado = (g) => !!(g.tope || g.para || g.art); // lleva delante algo que dice que es una fecha
const VARIOS = `(?!,? (?:y|o|a|al|u) (?:el )?(?:${DIA}|pasado)| santo| de ramos)`; // «el lunes y el martes» no es un día

const FECHAS = [
  dia('(?:el )?(?:dia )?', `(?:${DIA},? )?(?:el )?(?<d>\\d{1,2})(?: de)? (?<m>${MES})(?:,? (?:de |del )?(?<y>\\d{4}))?`, (g) => fecha(Number(g.d), MESES.indexOf(g.m.slice(0, 3)), g.y)),
  dia('(?:el )?(?:dia )?', `(?:${DIA},? )?(?<d>\\d{1,2})(?<s>[/-])(?<m>\\d{1,2})(?:[/-](?<y>\\d{4}|\\d{2}))?`,
    (g) => (avisado(g) || (g.s === '/' && g.d.length + g.m.length === 4) ? fecha(Number(g.d), Number(g.m) - 1, g.y) : null), { no: LISTADO }),
  dia('(?:el |este )?', `(?<w>${DIA}) (?<d>\\d{1,2})`, (g) => { const d = delMes(Number(g.d)); return d && parseISO(d).getDay() === DIAS.indexOf(g.w) ? d : null; }),
  dia('(?:el )?', `(?<w>${DIA}) (?:de|en) la (?:semana que viene|proxima semana)`, (g) => deLaQueViene(DIAS.indexOf(g.w))),
  dia('(?:la )?', `(?:semana que viene|proxima semana),? (?:el )?(?<w>${DIA})`, (g) => deLaQueViene(DIAS.indexOf(g.w))),
  dia('', 'pasado manana', () => addDays(today(), 2), { no: '|y|o' }),
  dia('', 'esta (?:manana|tarde|noche)', today),
  dia('', `manana(?: mismo)?${VARIOS}`, () => addDays(today(), 1), { no: '|y|o|pasado' }),
  dia('', `hoy(?: mismo)?(?! en dia| y manana)`, today),
  dia('(?:el |este )?(?:proximo )?', `(?<w>${DIA})(?: que viene| proximo)?${VARIOS}`, (g) => (avisado(g) ? proximo(DIAS.indexOf(g.w)) : null), { no: '|y|o|al' }),
  dia('', `(?<w>${DIA})`, (g) => proximo(DIAS.indexOf(g.w)), { no: '|y|o|a|al', fin: FINAL }),
  dia('(?:la )?', '(?:semana que viene|proxima semana)', () => deLaQueViene(1)),
  dia('(?:el |este )?(?:proximo )?', '(?:fin de semana|finde)(?: que viene)?', () => (parseISO(today()).getDay() === 6 ? today() : proximo(6))),
  dia('(?:a )?', '(?:finales|final|fin) de mes', () => { const d = parseISO(today()); return iso(new Date(d.getFullYear(), d.getMonth() + 1, 0)); }),
  dia('(?:dentro de |en )', `(?<n>${CIFRA}) (?<u>dia|semana|mes)(?:s|es)?`, (g) => DENTRO[g.u.slice(0, 3)](num(g.n))),
  dia('(?:el )?dia ', '(?<d>\\d{1,2})', (g) => delMes(Number(g.d))),
  dia('(?:el )?', '(?<d>\\d{1,2})', (g) => (g.art || g.tope?.endsWith('del') ? delMes(Number(g.d)) : null), { fin: FINAL }),
];

/* ------------------------------ Lo que se repite -------------------------- */

const CADA = '(?:todos los|los|cada)';
const repite = (cuerpo, regla, { deja = false } = {}) => [new RegExp(`${SUELTA}(?<!\\b(?:de|del|sobre) )${cuerpo}${ACABA}`, 'g'), regla, deja];
const LABORABLES = { kind: 'weekdays', days: [1, 2, 3, 4, 5] };

const REPETICIONES = [
  repite('(?:el )?(?:dia )?(?<d>\\d{1,2}|uno|primero) de cada mes', (g) => ({ kind: 'monthly', day: g.d === 'primero' ? 1 : num(g.d) })),
  repite('(?:cada mes,? el (?:dia )?|cada dia )(?<d>\\d{1,2})(?! ?(?:h|m)| \\w*s\\b)', (g) => ({ kind: 'monthly', day: Number(g.d) })),
  repite('(?:de lunes a viernes|entre semana|(?:todos )?los dias laborables)', () => LABORABLES),
  repite(`${CADA} (?:fines de semana|fin de semana|findes?)`, () => ({ kind: 'weekdays', days: [0, 6] })),
  repite(`${CADA} (?<l>${DIA}s?(?:(?:, | y |, y )(?:los |el )?${DIA}s?)*)`, (g) => ({ kind: 'weekdays', days: [...new Set(g.l.match(new RegExp(DIA, 'g')).map((d) => DIAS.indexOf(d)))].sort() })),
  repite('(?:todos los dias|cada dia|a diario|diariamente)', () => ({ kind: 'daily' })),
  repite('(?:cada (?:manana|tarde|noche)|todas las (?:mananas|tardes|noches))', () => ({ kind: 'daily' }), { deja: true }),
  repite('(?:cada semana|todas las semanas|semanalmente)', () => ({ kind: 'interval', n: 7 })),
  repite('(?:cada mes|todos los meses|mensualmente)', () => ({ kind: 'monthly', day: parseISO(today()).getDate() })),
  repite(`cada (?<n>${CIFRA}) (?<u>dia|semana)s?`, (g) => ({ kind: 'interval', n: num(g.n) * (g.u === 'semana' ? 7 : 1) })),
];

/* ---------------------------------- Horas --------------------------------- */

const dos = (n) => String(n).padStart(2, '0');
const reloj = (min) => `${dos(Math.floor(min / 60) % 24)}:${dos(min % 60)}`;
const MINUTOS = { media: 30, cuarto: 15 };

/** «a las 5» es por la tarde y «a las 9», por la mañana, salvo que se diga otra cosa o se escriba «05:00». */
function hora(h, m, parte) {
  let n = num(h);
  if (n === 12 && parte === 'noche') return null; // ¿la de hoy o la de mañana? Que lo diga
  if (/^(?:tarde|noche|pm)$/.test(parte || '') ? n < 12 : !parte && n >= 1 && n <= 7 && h[0] !== '0') n += 12;
  return n <= 23 && m <= 59 ? `${dos(n)}:${dos(m)}` : null;
}

// «A las 8 gimnasio» es una hora; «a las 3 chicas», con un plural detrás, no.
const TRAS_HORA = `(?![:.]?\\d)(?!\\w)(?! (?!(?:los|antes|todos|tras|${DIA})\\b)\\w*s\\b)`;
const PARTE = '(?: de la (?<p>manana|madrugada|tarde|noche)| ?(?<ap>am|pm))?';

const HORAS = [
  // «de 17:00 a 18:30», «10:30-11:30»: la hora y lo que dura
  [new RegExp(`${SUELTA}(?:de )?(?<h>\\d{1,2})(?::(?<m>\\d{2}))?(?: a | ?- ?)(?<h2>\\d{1,2})(?::(?<m2>\\d{2}))? ?h?${PARTE}${ACABA}`, 'g'), (g) => {
    if (!g.m && !g.m2 && !g.p) return null; // «de 10 a 20» pueden ser páginas
    const [a, b] = [hora(g.h, Number(g.m || 0), g.p), hora(g.h2, Number(g.m2 || 0), g.p)];
    const enMin = (x) => Number(x.slice(0, 2)) * 60 + Number(x.slice(3));
    return a && b && enMin(b) > enMin(a) ? { time: a, minutes: enMin(b) - enMin(a) } : null;
  }],
  [new RegExp(`${SUELTA}(?:sobre |hacia )?a las? (?<h>\\d{1,2}|${Object.keys(CIFRAS).join('|')})(?:[:.h](?<m>\\d{2}))?(?: ?(?:horas|hrs?|h))?(?: en punto| (?<y>y|menos) (?<e>media|cuarto|\\d{1,2}))?${PARTE}${TRAS_HORA}`, 'g'), (g) => {
    const mas = g.e ? MINUTOS[g.e] ?? Number(g.e) : 0;
    const t = hora(g.h, Number(g.m || 0), g.p || g.ap);
    if (!t || (g.m && g.e)) return null;
    const total = Number(t.slice(0, 2)) * 60 + Number(t.slice(3)) + (g.y === 'menos' ? -mas : mas);
    // «Cenar hoy a las 9», dicho a las 15:00, es a las 21:00: si no se aclara, se guardan las dos lecturas.
    const dudosa = !g.p && !g.ap && total >= 480 && total < 720 && g.h[0] !== '0';
    return { time: reloj(total), ...(dudosa && { orTime: reloj(total + 720) }) };
  }],
  [new RegExp(`${SUELTA}(?<h>[01]?\\d|2[0-3]):(?<m>[0-5]\\d) ?h?${ACABA}`, 'g'), (g) => ({ time: `${dos(Number(g.h))}:${g.m}` })],
];

/* -------------------------------- Lo que dura ----------------------------- */

const tras = '(?<!\\b(?:las?|cada|dentro de|en|hace|o|a|cuartos? de) )';
const dura = (cuerpo, cuanto) => [new RegExp(`${SUELTA}${tras}(?<de>de )?(?:durante |unos |unas )?${cuerpo}${ACABA}`, 'g'), cuanto];
const DURACIONES = [
  dura('(?<h>\\d)h(?:(?<m>[0-5]?\\d)(?: ?min)?| (?<m2>[0-5]?\\d) ?min)?', (g) => (Number(g.h) <= 6 ? Number(g.h) * 60 + Number(g.m || g.m2 || 0) : 0)),
  dura('(?<m>\\d{1,3}) ?(?:minutos?|mins?)', (g) => Number(g.m)),
  dura('(?<h>[1-6]) h', (g) => Number(g.h) * 60),
  dura(`(?<h>${CIFRA}) ?horas?(?: y (?:(?<e>media|cuarto)|(?<m>\\d{1,2}|diez|cinco)(?: minutos| min)?))?`, (g) => (num(g.h) <= 12 ? num(g.h) * 60 + (g.e ? MINUTOS[g.e] : num(g.m || 0)) : 0)),
  dura('tres cuartos de hora', () => 45),
  dura('(?:un )?cuarto de hora', () => 15),
  dura('hora y media', () => 90),
  dura('media hora', () => 30),
];

/* ---------------------------------- Leer ---------------------------------- */

/**
 * Las frases que se entienden en `text`. Devuelve { dueDate, deadline, time, recurrence, minutes } con lo que haya y
 * `found`: [{ fields, phrase, start, end, keep }], dónde está cada una; con `keep` se queda además en el título.
 * `taken`: los campos que ya se han dicho con una marca. `ignore`: frases que la persona ha dicho que no eran eso.
 */
export function understand(text, { taken = new Set(), ignore = new Set() } = {}) {
  let libre = plain(text).replace(/«[^»]*»|"[^"]*"|“[^”]*”/g, (cita) => TAPADO.repeat(cita.length)); // lo citado es un nombre
  const out = { found: [] };
  if (libre.length !== text.length) return out; // algún signo raro descuadra las posiciones: mejor no tocar nada
  const hay = (field) => taken.has(field) || out[field] !== undefined;

  /** Prueba una regla en cada sitio donde encaja. `leer` devuelve los campos, o null si no era. */
  const probar = (re, leer) => {
    for (const m of libre.matchAll(re)) {
      const frase = m[0].trim();
      const start = m.index + m[0].indexOf(frase);
      const end = start + frase.length;
      const campos = leer(m.groups || {});
      if (!campos) continue;
      libre = libre.slice(0, start) + TAPADO.repeat(end - start) + libre.slice(end);
      if (ignore.has(frase)) continue; // se queda en el título, y nadie más la lee
      const { keep = false, ...valores } = campos;
      Object.assign(out, valores);
      out.found.push({ fields: Object.keys(valores), phrase: frase, start, end, keep });
    }
  };

  for (const [re, regla, deja] of REPETICIONES) probar(re, (g) => (hay('recurrence') ? null : { recurrence: regla(g), keep: deja }));
  for (const [re, leer] of HORAS) probar(re, (g) => { const r = hay('time') ? null : leer(g); return r && hay('minutes') ? { time: r.time } : r; });
  for (const [re, cual] of FECHAS) {
    probar(re, (g) => { const field = g.tope ? 'deadline' : 'dueDate'; const d = hay(field) ? null : cual(g); return d && { [field]: d }; });
  }
  for (const [re, cuanto] of DURACIONES) probar(re, (g) => { const n = hay('minutes') ? 0 : cuanto(g); return n ? { minutes: n, keep: !!g.de } : null; });
  return out;
}
