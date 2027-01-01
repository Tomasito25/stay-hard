/*
 * Un proyecto por dentro: sus pasos en orden, el que toca ahora y las horas que le has dedicado de
 * verdad. Si está en orden, los pasos de después no salen en el resto del panel hasta su turno.
 */

import { h, icon, toast, plural, today, fmtDate, dayLong, dayShort, inDays, daysBetween } from '../util.js';
import * as S from '../store.js';
import * as focus from '../focus.js';
import * as claude from '../claude.js';
import * as inbox from './inbox.js';
import { parseCapture } from '../parse.js';
import { minutesText } from '../plan.js';
import { projectStrip } from './notes.js';
import { openProjectForm, openPauseSheet, openMoveToFolder, stepsBox } from './projects.js';
import { completeToggle, openEditor, openDelegate, openCountdownForm, confirmSheet, lineForm, bulkButton } from '../components.js';

const { INBOX, WAITING, SOMEDAY } = S.STATUS;
const HECHOS_A_LA_VISTA = 3;
const conTodoLoHecho = new Set();
const rerender = () => dispatchEvent(new CustomEvent('gsd:rerender'));

/* ---------------------------------- Vista --------------------------------- */

export function render(id) {
  const volver = h('a', { class: 'volver', href: '#proyectos', text: 'Volver a proyectos' });
  const p = S.projectById(id);
  if (!p) return h('div', { class: 'wrap' }, h('header', { class: 'vista-cabeza' }, volver, h('h1', { class: 'fecha', text: 'Proyecto' })), h('p', { class: 'intro', text: 'Ese proyecto ya no existe.' }));

  const w = S.projectWork(p.id);
  const cuentas = S.projectCountdowns(p.id).filter((c) => !c.past);
  return h('div', { class: 'wrap' },
    h('header', { class: 'vista-cabeza cabeza-proyecto' },
      volver,
      h('h1', { class: 'fecha', text: p.name }),
      h('p', { class: 'resumen-dia' }, entrega(p, w)),
      p.outcome
        ? h('p', { class: 'resultado', text: `Estará terminado cuando: ${p.outcome}` })
        : h('p', { class: 'resultado' }, 'No has dicho cómo sabrás que está terminado. ', h('button', { class: 'enlace', type: 'button', text: 'Escríbelo', onclick: () => openProjectForm(p) }))),
    p.status === 'paused' ? pausa(p) : null,
    h('div', { class: 'pareja' }, pasos(p, w), horas(p, w)),
    cuentas.length ? h('div', { class: 'filters' }, cuentas.map((c) => h('button', {
      class: 'chip', type: 'button', title: 'Cambiar la cuenta atrás', text: `${S.countdownLabel(c)} · ${c.title}`, onclick: () => openCountdownForm(S.countdownById(c.id)),
    }))) : null,
    projectStrip(p.id),
    acciones(p));
}

/** Cuándo se entrega y si se llega: lo que queda, repartido entre los días que hay. */
function entrega(p, w) {
  const trabajo = w.left ? `Faltan ${minutesText(w.left)} de trabajo` : w.total ? 'Todos los pasos están hechos' : 'Todavía no tiene ningún paso';
  if (!p.deadline) return ['Sin fecha de entrega. ', `${trabajo}. `, h('button', { class: 'enlace', type: 'button', text: 'Ponerle fecha', onclick: () => openProjectForm(p) })];
  const dias = daysBetween(today(), p.deadline);
  const cuando = Math.abs(dias) > 1 ? [h('strong', { text: dayLong(p.deadline) }), `, ${inDays(p.deadline)}`] : [h('strong', { text: dayLong(p.deadline) })];
  const cap = S.state.hours.capacity;
  const alDia = Math.ceil(w.left / Math.max(1, dias));
  const ritmo = !w.left || dias < 1 ? '.'
    : cap && cap.days && alDia * 60 > cap.avg_s ? `: harían falta ${minutesText(alDia)} al día, y de media rindes ${minutesText(cap.avg_s / 60)}.`
      : `: con ${minutesText(alDia)} al día llegas.`;
  return [dias < 0 ? 'La entrega era ' : 'Entrega ', cuando, `. ${trabajo}${ritmo}`];
}

function pausa(p) {
  return h('div', { class: 'notice' },
    h('div', { class: 'notice-title', text: p.pausedUntil ? `EN PAUSA HASTA EL ${fmtDate(p.pausedUntil).toUpperCase()}` : 'EN PAUSA' }),
    h('div', { class: 'notice-body', text: 'Lo suyo no sale en Hoy ni en el tablero mientras dure.' }),
    h('div', { class: 'notice-acts' },
      h('button', { class: 'btn btn-sm btn-primary', type: 'button', text: 'REANUDAR', onclick: () => S.resumeProject(p.id) }),
      h('button', { class: 'btn btn-sm', type: 'button', text: 'CAMBIAR FECHA', onclick: () => openPauseSheet(p) })));
}

/* ---------------------------------- Pasos --------------------------------- */

/** Para cuándo es, o qué la frena. */
function cuando(t) {
  if (t.status === WAITING) return `esperas a ${t.waitingFor || 'alguien'}`;
  if (t.status === SOMEDAY) return 'algún día';
  if (t.dueDate) return S.isOverdue(t) ? `desde ${dayShort(t.dueDate)}` : dayShort(t.dueDate);
  return t.status === INBOX ? 'sin decidir' : t.deadline ? `tope ${dayShort(t.deadline)}` : '';
}

function pasos(p, w) {
  const lista = S.projectSteps(p.id);
  const hechos = lista.filter((t) => t.completed);
  const abiertos = lista.filter((t) => !t.completed);
  const orden = S.projectOrdered(p.id);
  const ahora = orden ? S.projectOpen(p.id)[0] : S.projectStatus(p.id).task;
  const ids = abiertos.map((t) => t.id);
  const mover = (id, a) => { const resto = ids.filter((x) => x !== id); resto.splice(a, 0, id); return S.orderSteps(p.id, resto); };

  const todos = conTodoLoHecho.has(p.id);
  const vistos = todos ? hechos : hechos.slice(-HECHOS_A_LA_VISTA);
  const ocultos = hechos.length - vistos.length;

  const ol = h('ol', { class: 'pasos' },
    vistos.map(hecho),
    abiertos.map((t, i) => (t === ahora ? actual(t, orden ? hechos.length + i + 1 : null) : luego(t, orden ? { n: hechos.length + i + 1, i, mover } : null))));
  if (orden) {
    ol.addEventListener('dragover', (ev) => ev.preventDefault());
    ol.addEventListener('drop', (ev) => {
      ev.preventDefault();
      const id = ev.dataTransfer.getData('text/plain');
      const sobre = ev.target.closest('[data-task-id]');
      if (!ids.includes(id) || !sobre || sobre.dataset.taskId === id) return;
      const caja = sobre.getBoundingClientRect();
      const resto = ids.filter((x) => x !== id);
      const en = resto.indexOf(sobre.dataset.taskId); // sobre uno ya hecho: el primero de lo que falta
      mover(id, en < 0 ? 0 : en + (ev.clientY > caja.top + caja.height / 2 ? 1 : 0));
    });
  }

  return h('section', { class: 'panel', 'aria-label': 'Los pasos' },
    h('div', { class: 'carta-cabeza' },
      h('h2', { text: orden || !abiertos.length ? 'Los pasos, en orden' : 'Lo que falta' }),
      abiertos.length > 1 ? h('span', { class: 'plan-botones' }, bulkButton(), h('button', {
        class: 'enlace', type: 'button', text: orden ? 'Quitar el orden' : 'Ponerlas en orden',
        title: orden ? 'Todas a la vista otra vez, sin turno' : 'Se hacen de una en una: al terminar un paso aparece el siguiente',
        onclick: () => (orden ? S.unorderSteps(p.id) : S.orderSteps(p.id, ids)),
      })) : null),
    ocultos || (todos && hechos.length > HECHOS_A_LA_VISTA) ? h('button', {
      class: 'enlace', type: 'button', 'aria-expanded': String(todos), text: todos ? 'Ver solo lo último hecho' : `y ${plural(ocultos, 'hecho', 'hechos')} antes`,
      onclick: () => { if (todos) conTodoLoHecho.delete(p.id); else conTodoLoHecho.add(p.id); rerender(); },
    }) : null,
    lista.length ? ol : null,
    hechos.length && !abiertos.length ? h('div', { class: 'entregado' },
      h('p', { text: 'Hecho. A por el siguiente.' }),
      p.status === 'done' ? null : h('button', { class: 'boton boton-fuerte', type: 'button', text: 'Dar el proyecto por terminado', onclick: () => S.updateProject(p.id, { status: 'done' }) })) : null,
    lineForm({
      label: 'Añadir paso', placeholder: 'Escribir la conclusión mañana, 40 min', key: `paso-${p.id}`, boton: 'Añadir',
      guardar: async (valor, como) => {
        const paso = parseCapture(valor, { projects: S.selectableProjects(), contexts: S.allContexts(), ...como });
        // En un proyecto recién creado los pasos van en orden desde el primero.
        await S.addStep(p.id, { ...paso, title: paso.title || valor, ordered: orden || !lista.length });
      },
    }),
    stepsBox(p) || h('div', { class: 'botones' },
      claude.askButton(abiertos.length ? 'Rehacer con Claude' : 'Partirlo en pasos con Claude', 'pasos', () => ({ proyecto: p.id }), 'boton boton-gris'),
      abiertos.length ? h('span', { class: 'nota', text: 'Los de ahora se quedan hasta que aceptas.' }) : null));
}

function hecho(t) {
  const real = S.taskMinutes(t.id);
  return h('li', { class: 'paso paso-hecho', dataset: { taskId: t.id } },
    h('button', { class: 'paso-n', type: 'button', 'aria-label': `Volver a abrir: ${t.title}`, title: 'Hecho. Pulsa para volver a abrirlo', onclick: () => completeToggle(t.id) }, icon('check')),
    h('button', { class: 'paso-nombre', type: 'button', text: t.title, onclick: () => openEditor(t.id) }),
    h('span', { class: 'nota', text: real ? minutesText(real) : '' }));
}

function actual(t, n) {
  const espera = t.status === WAITING;
  const min = S.minutesToGo(t);
  const rotulo = `${n ? `Paso ${n}, ` : ''}${espera ? `esperas a ${t.waitingFor || 'alguien'}` : 'ahora'}`;
  const boton = (text, onclick, cls = 'boton') => h('button', { class: cls, type: 'button', text, onclick });
  const principal = {
    [WAITING]: () => boton('Cambiar la espera', () => openDelegate(t.id)),
    [SOMEDAY]: () => boton('Sacarlo de algún día', () => S.makeNext(t.id), 'boton boton-fuerte'),
    [INBOX]: () => boton('Decidir qué es', () => inbox.startProcessing(t.id), 'boton boton-fuerte'),
  }[t.status] || (() => boton(`Empezar ${minutesText(min)}`, () => focus.open(t.id), 'boton boton-fuerte'));
  const datos = [t.minutes ? minutesText(min) : '', espera ? '' : cuando(t)].filter(Boolean).join(' · ');
  return h('li', { class: 'paso-ahora', dataset: { taskId: t.id } },
    h('p', { class: 'paso-rotulo', text: n ? rotulo : espera ? `E${rotulo.slice(1)}` : 'Ahora toca' }),
    h('h3', {}, h('button', { class: `paso-titulo${t.title.length > 45 ? ' paso-titulo-largo' : ''}`, type: 'button', title: 'Abrir la ficha', text: t.title, onclick: () => openEditor(t.id) })),
    datos ? h('p', { class: 'paso-datos', text: datos }) : null,
    h('div', { class: 'botones' }, principal(), boton('Paso hecho', () => completeToggle(t.id))));
}

/** Un paso que aún no toca. Con orden se numera, se arrastra y se sube; sin él se puede hacer ya. */
function luego(t, orden) {
  const el = h('li', { class: 'paso', draggable: orden ? 'true' : null, dataset: { taskId: t.id } },
    orden
      ? h('span', { class: 'paso-n', text: String(orden.n) })
      : h('button', { class: 'paso-n', type: 'button', 'aria-label': `Marcar como hecha: ${t.title}`, title: 'Marcar como hecha', onclick: () => completeToggle(t.id) }),
    h('button', { class: 'paso-nombre', type: 'button', title: 'Abrir la ficha', text: t.title, onclick: () => openEditor(t.id) }),
    h('span', { class: 'nota', text: cuando(t) }),
    h('strong', { text: t.minutes ? minutesText(S.minutesToGo(t)) : '' }),
    orden ? h('button', { class: 'mini mini-icono', type: 'button', 'aria-label': `Hacer antes: ${t.title}`, title: 'Hacer antes', onclick: () => orden.mover(t.id, Math.max(0, orden.i - 1)) }, icon('up')) : null);
  if (orden) {
    el.addEventListener('dragstart', (ev) => { ev.dataTransfer.setData('text/plain', t.id); ev.dataTransfer.effectAllowed = 'move'; el.classList.add('dragging'); });
    el.addEventListener('dragend', () => el.classList.remove('dragging'));
  }
  return el;
}

/* ---------------------------------- Horas --------------------------------- */

function horas(p, w) {
  // Solo se comparan los pasos con las dos cifras: lo que calculaste y lo que midió STAY HARD.
  const medidos = S.projectSteps(p.id).filter((t) => t.completed && t.minutes && S.taskMinutes(t.id));
  const ultimos = medidos.slice(-3);
  const mayor = Math.max(1, ...ultimos.flatMap((t) => [t.minutes, S.taskMinutes(t.id)]));
  const barra = (rotulo, min, cls) => [
    h('span', { class: 'nota', text: rotulo }), h('span', { class: `barra-h ${cls}`, style: `width:${(min / mayor) * 100}%` }), h('strong', { text: minutesText(min) }),
  ];
  const suma = (f) => medidos.reduce((n, t) => n + f(t), 0);
  const desvio = medidos.length ? Math.round((suma((t) => S.taskMinutes(t.id)) / suma((t) => t.minutes) - 1) * 100) : 0;

  return h('section', { class: 'panel', 'aria-label': 'Horas reales' },
    h('h2', { text: 'Horas reales' }),
    h('p', { class: 'cifra' }, h('span', { class: 'cifra-num', text: minutesText(w.real) }), h('span', { class: 'cifra-txt', text: 'hechas' })),
    h('p', { class: 'nota', text: `${w.left ? `Faltan ${minutesText(w.left)}${w.guessed ? `, contando media hora por cada una de las ${w.guessed} sin duración` : ''}` : 'No falta nada'}. No las apuntas tú: salen de tus sesiones.`.replace('por cada una de las 1 sin duración', 'por la que no tiene duración') }),
    h('h3', { class: 'horas-titulo', text: 'Lo que calculaste y lo que fue' }),
    ultimos.length
      ? ultimos.map((t) => h('div', { class: 'medida' }, h('p', { text: t.title }), h('div', { class: 'medida-barras' }, barra('Calculado', t.minutes, 'barra-calculado'), barra('Real', S.taskMinutes(t.id), 'barra-real'))))
      : h('p', { class: 'nota', text: 'Ponle duración a un paso y hazlo con una sesión. Al terminarlo, aquí verás cuánto te equivocaste.' }),
    medidos.length ? h('p', { class: 'desvio', text: Math.abs(desvio) < 5 ? 'Calculas bien: te desvías menos de un 5 %.' : `Sueles tardar un ${Math.abs(desvio)} % ${desvio > 0 ? 'más' : 'menos'} de lo que calculas.` }) : null,
    medidos.length ? h('p', { class: 'nota', text: 'Con eso, el plan de cada día calcula mejor qué te cabe.' }) : null);
}

/* --------------------------------- Acciones ------------------------------- */

function acciones(p) {
  const boton = (text, onclick, cls = '') => h('button', { class: `btn btn-sm${cls}`, type: 'button', text, onclick });
  const carpeta = S.folderById(p.folderId);
  return h('div', { class: 'acciones' },
    boton('EDITAR', () => openProjectForm(p)),
    boton(carpeta ? `CARPETA: ${carpeta.name}` : 'METER EN UNA CARPETA', () => openMoveToFolder(p)),
    p.status === 'active' ? boton('PAUSAR', () => openPauseSheet(p)) : null,
    p.status === 'done'
      ? boton('REABRIR', () => S.updateProject(p.id, { status: 'active' }))
      : boton('TERMINADO', async () => {
        const antes = p.status;
        await S.updateProject(p.id, { status: 'done' });
        toast(`${p.name}, terminado.`, () => S.updateProject(p.id, { status: antes }));
      }),
    boton('ELIMINAR PROYECTO', () => confirmSheet({
      title: 'Eliminar proyecto', body: 'Las acciones no se borran: quedan sueltas.', confirmText: 'ELIMINAR', warn: true, hold: true,
      onConfirm: async () => { await S.removeProject(p.id); toast('Proyecto eliminado. Sus acciones siguen vivas.'); location.hash = '#proyectos'; },
    }), ' btn-warn'));
}
