/*
 * Lo de Hoy que sale de tus tareas: qué haces ahora, qué cabe en lo que queda de día y qué viene.
 * La franja, el reloj y los demás paneles los dibuja panel.js; aquí se le pasa el plan (sync).
 */

import { add, h, icon, toast, plural, today, dayLong, dayShort, inDays, daysBetween } from '../util.js';
import * as S from '../store.js';
import * as focus from '../focus.js';
import * as claude from '../claude.js';
import { fit, blocks, minutesText, GUESS_MIN } from '../plan.js';
import { plazo } from './projects.js';
import { openSpread } from './spread.js';
import { dueSoon, firstRoom } from '../week.js';
import { askCommit, askOneThing, captureBar, completeToggle, habitStrip, openCountdownForm, openEditor, openPostpone, pickTask } from '../components.js';

const FIN = 'stayhard-fin'; // la última sesión por la que ya se ha preguntado
const FIN_CADUCA_S = 12 * 3600;
const VIENEN = 4;
const A_LA_VISTA = 4; // las del plan que salen sin pedir más
let entero = false;

const boton = (text, onclick, cls = 'boton') => h('button', { class: cls, type: 'button', text, onclick });
const plan = () => fit(S.dayPlan(), S.minutesLeft());

/* ------------------------- Lo que necesita panel.js ------------------------ */

export function sync() {
  const { state, serverNow, renderStrip, renderNow } = globalThis.panel;
  const finDelDia = new Date();
  finDelDia.setHours(24, 0, 0, 0);
  const rows = plan().rows.map((x) => ({ ...x, title: x.task.title }));
  const sesion = focus.session();
  const t = sesion && S.byId(sesion.task_id);
  const p = t && S.projectById(t.projectId);
  state.plan = { ...blocks(rows, serverNow(), finDelDia / 1000), left: S.minutesLeft() };
  state.taskPlace = p ? p.name : null;
  renderStrip();
  renderNow();
}

/* ---------------------------------- Vista --------------------------------- */

export function render() {
  const dia = plan();
  const fin = terminada();
  document.getElementById('hoy-tareas').replaceChildren(h('div', { class: 'pareja' }, fin ? pregunta(fin) : losa(dia), lista(dia)));
  const habitos = habitStrip();
  const caja = document.getElementById('habitos-hoy');
  caja.hidden = !habitos;
  caja.replaceChildren(...[habitos].filter(Boolean));
  document.getElementById('viene').replaceChildren(...viene());
}

/* ------------------------------- Lo único ahora ---------------------------- */

/** Por qué va primera: lo que dijo Claude o, si no, los datos que haya. */
function razon(t, why) {
  if (why) return why;
  const p = S.projectById(t.projectId);
  const paso = S.stepInfo(t);
  const arrastra = S.carriedDays(t);
  const datos = [
    t.deadline && daysBetween(today(), t.deadline) <= 3 ? `su fecha tope ${t.deadline < today() ? 'era' : 'es'} ${dayLong(t.deadline)}` : null,
    p && p.deadline && daysBetween(today(), p.deadline) <= 7 ? `${p.name} se entrega ${dayLong(p.deadline)}` : null,
    arrastra > 1 ? `llevas ${arrastra} días arrastrándola` : null,
    paso && paso.total > paso.n ? (paso.total - paso.n === 1 ? 'el paso que falta depende de este' : `los ${paso.total - paso.n} pasos que faltan dependen de este`) : null,
    t.isOneThing ? 'la elegiste como lo único de hoy' : null,
  ].filter(Boolean).slice(0, 2).join(', y ');
  return datos ? `${datos[0].toUpperCase()}${datos.slice(1)}.` : 'No vence. Puede esperar a mañana.';
}

/** «Puente · paso 3 de 6 · entrega el viernes 22, en 6 días». */
function lugar(t) {
  const p = S.projectById(t.projectId);
  const paso = S.stepInfo(t);
  const fecha = (que, iso) => (Math.abs(daysBetween(today(), iso)) > 1 ? `${que} ${dayLong(iso)}, ${inDays(iso)}` : `${que} ${dayLong(iso)}`);
  return [
    p ? h('a', { href: `#proyectos/${p.id}`, text: p.name }) : 'Sin proyecto',
    paso ? ` · paso ${paso.n} de ${paso.total}` : '',
    t.deadline ? ` · ${fecha('tope', t.deadline)}` : p && p.deadline ? ` · ${fecha('entrega', p.deadline)}` : '',
  ];
}

/** Por qué está aquí lo que no has puesto tú para hoy, y lo que ya no admite otro día. */
function motivo(t) {
  if (t.deadline && t.deadline <= today()) return ` · ${t.deadline < today() ? 'venció' : 'vence'} ${dayLong(t.deadline)}`;
  if (t.dueDate || t.isCommitment) return '';
  return S.reminderDate(t) === today() ? ` · aviso a las ${S.reminderTime(t)}` : t.recurrence ? ' · se repite' : '';
}

const talla = (texto) => (texto.length > 70 ? ' losa-titulo-s' : texto.length > 36 ? ' losa-titulo-m' : '');

function losa({ rows }) {
  if (!rows.length) return vacia();
  const { task: t, minutes, why } = rows[0];
  const p = S.projectById(t.projectId);
  const manana = async () => {
    // Lo que te comprometiste a hacer hoy no se aplaza con un clic: pasa por su ficha de posponer.
    if (t.isCommitment || t.isOneThing) { openPostpone(t.id); return; }
    const deshacer = await S.undoable([t.id], () => S.postpone(t.id, 'tomorrow'));
    toast(`Pasada a mañana: ${t.title}.${S.taskMinutes(t.id) ? ` Los ${minutesText(S.taskMinutes(t.id))} que llevas cuentan igual.` : ''}`, deshacer, 7000);
  };
  return h('section', { class: 'losa', 'aria-label': 'Lo único ahora' },
    h('h2', { text: 'Lo único ahora' }),
    h('h3', {}, h('button', { class: `losa-titulo${talla(t.title)}`, type: 'button', title: 'Abrir la ficha', text: t.title, onclick: () => openEditor(t.id) })),
    h('p', { class: 'losa-lugar' }, lugar(t)),
    h('p', { class: 'losa-razon', text: razon(t, why) }),
    h('div', { class: 'botones' },
      h('button', {
        class: 'boton boton-fuerte', type: 'button', text: `Empezar ${minutesText(minutes)}`, onclick: () => focus.open(t.id),
        title: `Al empezar se bloquea la distracción, y el tiempo se apunta solo en ${p ? p.name : 'la tarea'}`,
      }),
      boton('Hecha', () => completeToggle(t.id)),
      boton('A mañana', manana, 'boton boton-suave')));
}

function elegir() {
  const hoy = new Set(S.dayPlan().map((x) => x.id));
  pickTask({
    title: 'Poner una tarea para hoy',
    tasks: [...S.nextActions(), ...S.inbox()].filter((t) => !hoy.has(t.id)),
    empty: 'No hay más tareas. Escribe una en la captura.',
    onPick: (t) => askCommit(t.id),
  });
}

function vacia() {
  const hechas = S.completedToday().length;
  return h('section', { class: 'losa', 'aria-label': 'Lo único ahora' },
    h('h2', { text: 'Lo único ahora' }),
    h('p', { class: 'losa-titulo losa-titulo-m', text: hechas ? 'No queda nada para hoy' : 'Hoy no has elegido nada' }),
    h('p', { class: 'losa-razon', text: hechas ? `${plural(hechas, 'tarea hecha', 'tareas hechas')}. Cierra el panel y descansa, o adelanta algo de mañana.` : 'Elige qué vas a terminar hoy. Si lo dejas para luego, lo elige otro.' }),
    h('div', { class: 'botones' }, boton('Elegir una tarea', elegir, 'boton boton-fuerte'), claude.askButton('Que Claude me proponga el día', 'plan')));
}

/* ------------------------------ ¿Está hecha? ------------------------------- */

/** La sesión que acaba de terminar, si era de una tarea que sigue abierta y aún no se ha preguntado por ella. */
function terminada() {
  const info = globalThis.panel.state.sessionInfo;
  const last = info && !info.session ? info.last : null;
  const t = last && last.task_id ? S.byId(last.task_id) : null;
  if (!t || t.completed || localStorage.getItem(FIN) === String(last.id)) return null;
  return globalThis.panel.serverNow() - last.ended_at < FIN_CADUCA_S ? { last, t } : null;
}

function pregunta({ last, t }) {
  const p = S.projectById(t.projectId);
  const contestar = (fn) => async () => {
    localStorage.setItem(FIN, String(last.id));
    if (fn) await fn();
    dispatchEvent(new CustomEvent('gsd:rerender'));
  };
  return h('section', { class: 'losa', 'aria-label': 'Sesión terminada' },
    h('h2', { text: 'Sesión terminada' }),
    h('p', { class: 'losa-titulo', text: '¿Está hecha?' }),
    h('p', { class: 'losa-lugar', text: `«${t.title}». ${minutesText(last.active_s / 60)} sumados a ${p ? p.name : 'la tarea'}.` }),
    h('div', { class: 'botones' },
      boton('Sí, hecha', contestar(() => completeToggle(t.id)), 'boton boton-fuerte'),
      boton('No, la sigo hoy', contestar(null)),
      boton('No, la sigo mañana', contestar(async () => {
        const deshacer = await S.undoable([t.id], () => S.postpone(t.id, 'tomorrow'));
        toast(`Pasada a mañana: ${t.title}. Los ${minutesText(last.active_s / 60)} cuentan igual.`, deshacer, 7000);
      }), 'boton boton-suave')));
}

/* -------------------------------- Plan de hoy ------------------------------ */

/** «Pasadas: 3 a mañana, 2 al lunes 4». */
function porDias(dias) {
  const cuenta = new Map();
  for (const d of dias.toSorted()) cuenta.set(d, (cuenta.get(d) || 0) + 1);
  const texto = [...cuenta].map(([d, n]) => `${n} ${`a ${dayLong(d)}`.replace('a el ', 'al ')}`).join(', ');
  return `${dias.length === 1 ? 'Pasada' : 'Pasadas'}: ${texto}`;
}

function lista({ rows, over }) {
  const cap = S.state.hours.capacity || { avg_s: 0, days: 0, done_s: 0 };
  const uno = S.oneThing();
  const estimadas = rows.filter((x) => x.guessed).length;
  const fila = (x, i) => h('li', { class: `plan-fila${x.fits ? '' : ' plan-fila-sobra'}`, dataset: { taskId: x.id } },
    h('span', { class: 'paso-n', text: String(i + 1) }),
    h('span', { class: 'plan-que' },
      h('button', { class: 'plan-nombre', type: 'button', title: 'Abrir la ficha', text: x.task.title, onclick: () => openEditor(x.id) }),
      h('span', { class: 'nota', text: `${(S.projectById(x.task.projectId) || { name: 'Sin proyecto' }).name}${motivo(x.task)}` })),
    h('strong', { title: x.guessed ? `Sin duración: cuento ${GUESS_MIN} min. Pónsela en su ficha` : null, text: `${x.guessed ? 'unos ' : ''}${minutesText(x.minutes)}` }),
    i ? h('button', {
      class: 'mini mini-icono', type: 'button', 'aria-label': `Poner primera: ${x.task.title}`, title: 'Poner primera',
      onclick: () => (uno && uno.id !== x.id ? askOneThing(x.id) : S.putFirst(x.id)),
    }, icon('up')) : h('span', { class: 'mini-hueco' }));
  const corte = rows.findIndex((x) => !x.fits);
  const caben = rows.slice(0, Math.max(1, Math.min(A_LA_VISTA, corte < 0 ? rows.length : corte)));
  const vistas = entero ? rows : caben;
  const dondeCorta = corte >= 0 && h('li', { class: 'plan-hasta' },
    h('span', { text: over === 1 ? 'Una no cabe hoy' : `${over} no caben hoy` }),
    h('button', { class: 'mini', type: 'button', text: over === 1 ? 'Pasarla a otro día' : 'Pasarlas a otro día', title: 'Cada una, al primer día con hueco antes de su entrega', onclick: () => pasar() }));
  const pasar = async () => {
    const fuera = rows.filter((x) => !x.fits).map((x) => x.id);
    const sitio = new Map(firstRoom(fuera));
    const quedan = fuera.length - sitio.size;
    const sinMover = quedan ? `${plural(quedan, 'se queda', 'se quedan')} en hoy: no ${quedan === 1 ? 'admite' : 'admiten'} otro día.` : '';
    if (!sitio.size) { toast(sinMover); return; }
    const deshacer = await S.toMany([...sitio.keys()], (id) => S.postpone(id, sitio.get(id)));
    toast(`${porDias([...sitio.values()])}. ${sinMover}`.trim(), deshacer, 9000);
  };

  return h('section', { class: 'panel', 'aria-label': 'Plan de hoy' },
    h('div', { class: 'carta-cabeza' }, h('h2', { text: 'Plan de hoy' }), h('span', { class: 'plan-botones' },
      rows.length > 1 && !claude.job('plan') ? claude.askButton('Que Claude lo ordene', 'plan', () => ({}), 'enlace') : null,
      rows.length ? h('button', { class: 'enlace', type: 'button', text: 'Añadir una tarea', onclick: elegir }) : null)),
    h('p', { class: 'plan-cabe' }, h('strong', { text: minutesText(S.minutesLeft()) }), ' te caben hoy. ', h('span', { class: 'nota', text: cap.days
      ? `De media rindes ${minutesText(cap.avg_s / 60)} y llevas ${minutesText(cap.done_s / 60)}.`
      : `Sin días tuyos con que calcularlo, cuento tu objetivo: ${minutesText(cap.avg_s / 60)}.` })),
    claudePlan(),
    rows.length ? h('ol', { class: 'plan-lista' }, vistas.map((x, i) => [i === corte ? dondeCorta : null, fila(x, i)]), vistas.length <= corte ? dondeCorta : null) : null,
    entero && estimadas ? h('p', { class: 'nota', text: `${estimadas === 1 ? 'Una no tiene' : `${estimadas} no tienen`} duración: cuento ${GUESS_MIN} min. Pónsela en su ficha.` }) : null,
    rows.length > caben.length ? h('button', {
      class: 'enlace', type: 'button', 'aria-expanded': String(entero), text: entero ? 'Ver menos' : `Ver las ${rows.length}`,
      onclick: () => { entero = !entero; dispatchEvent(new CustomEvent('gsd:rerender')); },
    }) : null,
    captureBar());
}

function claudePlan() {
  const j = claude.job('plan');
  if (!j) return null;
  if (j.state !== 'listo') return claude.status(j, () => claude.start('plan'));
  // Lo que se haya cerrado o delegado mientras pensaba ya no entra.
  const viva = (id) => { const t = S.byId(id); return t && !t.completed && t.status !== S.STATUS.WAITING ? t : null; };
  const hoy = j.result.hoy.filter((x) => viva(x.tarea));
  const manana = j.result.manana.filter(viva);
  const aceptar = async () => {
    const deshacer = await S.applyPlan({ hoy, manana });
    claude.close();
    toast(`Plan de hoy: ${plural(hoy.length, 'tarea', 'tareas')}${manana.length ? `, y ${manana.length} a mañana` : ''}.`, deshacer, 9000);
  };
  return h('div', { class: 'propuesta-caja' },
    h('h3', { class: 'rotulo', text: hoy.length ? 'Claude propone este orden' : 'Claude no pondría nada hoy' }),
    j.result.resumen ? h('p', { text: j.result.resumen }) : null,
    hoy.length ? h('ol', {}, hoy.map((x) => { const t = viva(x.tarea); return h('li', {}, h('strong', { text: t.title }), ` · ${minutesText(t.minutes ? S.minutesToGo(t) : x.min || GUESS_MIN)}`, x.porque ? h('p', { class: 'nota', text: x.porque }) : null); })) : null,
    manana.length ? h('p', { class: 'nota', text: `A mañana: ${manana.map((id) => viva(id).title).join(', ')}.` }) : null,
    h('div', { class: 'botones' }, hoy.length ? boton('Aceptar el plan', aceptar, 'boton boton-fuerte') : null, boton(hoy.length ? 'Dejarlo como está' : 'Cerrar', claude.close, 'boton boton-gris')));
}

/* ------------------------------- Lo que viene ------------------------------ */

/** Una entrega no mueve sus tareas: si se acerca y no tienen día, se dice aquí. */
function repartir() {
  const n = dueSoon().length;
  return n ? h('p', { class: 'sin-dia' }, h('span', { text: n === 1 ? 'Una tarea de lo que entregas esta semana sigue sin día.' : `${n} tareas de lo que entregas esta semana siguen sin día.` }), h('button', { class: 'mini', type: 'button', text: 'Repartir la semana', onclick: openSpread })) : null;
}

function viene() {
  const cuentas = S.upcomingCountdowns(VIENEN);
  const conCuenta = new Set(cuentas.map((c) => c.task && c.task.id).filter(Boolean));
  const cosas = [
    ...S.activeProjects().filter((p) => p.deadline).map((p) => {
      const { left } = S.projectWork(p.id);
      return { fecha: p.deadline, que: h('a', { href: `#proyectos/${p.id}`, text: p.name }), dato: left ? `faltan ${minutesText(left)}` : 'todo hecho' };
    }),
    ...S.upcomingDeadlines(60).filter((t) => !conCuenta.has(t.id)).map((t) => ({ fecha: t.deadline, que: h('button', { class: 'plan-nombre', type: 'button', text: t.title, onclick: () => openEditor(t.id) }), dato: 'fecha tope' })),
    ...cuentas.map((c) => ({ fecha: c.fecha, que: h('button', { class: 'plan-nombre', type: 'button', text: c.title, onclick: () => (c.task ? openEditor(c.task.id) : openCountdownForm(S.countdownById(c.id))) }), dato: 'cuenta atrás' })),
  ].sort((a, b) => a.fecha.localeCompare(b.fecha));
  const lista = add(h('ul', { class: 'viene' }), cosas.slice(0, VIENEN).map(({ fecha, que, dato }) => h('li', {},
    h('strong', { class: fecha < today() ? 'habito-late' : '', text: plazo(fecha) }), h('span', { class: 'viene-que' }, que, h('span', { class: 'nota', text: ` · ${dayShort(fecha)}` })), h('span', { class: 'viene-dato', text: dato }))));
  return [
    h('div', { class: 'carta-cabeza' }, h('h2', { text: 'Lo que viene' }), h('a', { href: '#calendario', text: cosas.length > VIENEN ? `y ${cosas.length - VIENEN} más` : 'Calendario' })),
    repartir(),
    cosas.length ? lista : h('p', { class: 'nota', text: 'Ninguna entrega ni fecha tope a la vista. Si un proyecto tiene fecha, pónsela en su ficha.' }),
  ];
}
