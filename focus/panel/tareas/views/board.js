/*
 * Tablero. Las columnas son los estados de GTD: mover una tarjeta cambia la tarea.
 *
 * Lo de hoy va primero, en el orden del plan, y dice si te cabe. Los pasos a los que aún no les
 * toca no salen: esperan su turno dentro de su proyecto.
 */

import { add, h, icon, dayShort, plural, today } from '../util.js';
import * as S from '../store.js';
import * as V from '../voice.js';
import * as focus from '../focus.js';
import * as inbox from './inbox.js';
import { minutesText } from '../plan.js';
import {
  tasksHead, openEditor, askDelete, askOneThing, askCommit, openSheet, closeTop, sheet, deadlineTag, completeToggle, openDelegate,
} from '../components.js';

const { INBOX, NEXT, WAITING, SOMEDAY, DONE, SCHEDULED } = S.STATUS;

/** Filtros vivos del tablero: una lupa, no un ajuste. */
const filtro = { q: '', hoy: false, tope: false, abierto: false };
/** Grupos que se han pedido enteros, para no volver a plegarlos al redibujar. */
const enteros = new Set();
/** En el móvil se ve una columna cada vez: esta. */
let enMovil = NEXT;

const rerender = () => dispatchEvent(new CustomEvent('gsd:rerender'));
const norm = (x) => String(x || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const columnaDe = (t) => (t.completed ? DONE : t.status === SCHEDULED ? NEXT : t.status);

/* --------------------------------- Tarjeta -------------------------------- */

/** Al pie de la tarjeta: cuánto dura y para cuándo es, o cuándo toca preguntar. */
function pie(t, ver) {
  if (t.completed) return S.taskMinutes(t.id) ? minutesText(S.taskMinutes(t.id)) : '';
  if (t.status === WAITING) {
    const w = ver.waiting && S.waitingByTask(t.id);
    if (!w || !w.reviewDate) return '';
    return w.reviewDate <= today() ? 'toca preguntar' : `preguntar ${dayShort(w.reviewDate)}`;
  }
  const dias = S.carriedDays(t);
  let dia = '';
  if (ver.due && dias) dia = dias === 1 ? 'desde ayer' : `desde el ${dayShort(t.dueDate)}`;
  else if (ver.due && t.dueDate && t.dueDate > today()) dia = dayShort(t.dueDate);
  return [t.minutes ? minutesText(t.minutes) : '', dia].filter(Boolean).join(' · ');
}

/** Una tarea. Lo que enseña se elige en Ajustes; `preview` la dibuja quieta, para enseñarla allí. */
export function taskCard(t, { cols = [], preview = false, fuerte = false } = {}) {
  const pref = S.cardPrefs();
  const ver = pref.show;
  const p = S.projectById(t.projectId);
  const paso = p && !t.completed ? S.stepInfo(t) : null;
  const espera = t.status === WAITING && !t.completed;
  const accionable = S.isActionable(t);
  const edad = S.taskAge(t);
  const nota = ver.notes ? (t.notes || '').trim().split('\n')[0] : '';

  const de = [
    espera ? `Esperas a ${t.waitingFor || 'alguien'}` : null,
    p && ver.project ? `${p.name}${paso ? ` · paso ${paso.n} de ${paso.total}` : ''}` : null,
    ver.context ? t.context : null,
  ].filter(Boolean).join(' · ') || (t.status === INBOX ? 'Sin ordenar' : 'Sin proyecto');

  const tags = t.completed ? [] : [
    t.isOneThing ? h('span', { class: 'tag tag-star', text: 'LO ÚNICO' }) : null,
    t.isCommitment && !t.isOneThing ? h('span', { class: 'tag tag-lock', text: 'NO NEGOCIAR' }) : null,
    ver.deadline && t.deadline ? deadlineTag(t) : null,
    ver.reminder && t.reminder ? h('span', { class: 'tag' }, icon('clock'), ` ${S.reminderLabel(t)}`) : null,
    ver.recurrence && t.recurrence ? h('span', { class: 'tag' }, icon('repeat'), ` ${S.recurrenceLabel(t.recurrence)}`) : null,
    ver.postpone && (t.postponeCount || 0) >= S.postponeAlert() ? h('span', { class: 'tag tag-warn', text: `POSPUESTA ${t.postponeCount} VECES` }) : null,
    ver.age && t.status !== SOMEDAY && V.ageLine(edad) ? h('span', { class: 'tag tag-warn', text: `${V.ageLine(edad)} · ${edad} DÍAS` }) : null,
  ].filter(Boolean);

  const hacer = (fn) => () => { if (!preview) fn(t.id); };
  const accion = (text, title, fn, warn = false) => h('button', { class: `card-act${warn ? ' warn' : ''}`, type: 'button', title, text, onclick: hacer(fn) });
  const mover = () => openMove(t, cols);

  const el = h('article', {
    class: ['carta', fuerte && 'carta-fuerte', t.completed && 'carta-hecha', pref.density === 'compact' && 'carta-compacta', pref.actions === 'always' && 'carta-acciones'].filter(Boolean).join(' '),
    draggable: preview ? null : 'true',
    dataset: { taskId: t.id },
  },
    h('h3', {}, h('button', { class: 'carta-abrir', type: 'button', title: 'Abrir la ficha', text: t.title, onclick: hacer(openEditor) })),
    h('p', { class: 'carta-de', text: de }),
    nota ? h('p', { class: 'carta-nota', text: nota.length > 90 ? `${nota.slice(0, 90)}…` : nota }) : null,
    tags.length ? h('div', { class: 'carta-tags' }, tags) : null,
    accionable || pie(t, ver) ? h('div', { class: 'carta-pie' },
      h('strong', { text: pie(t, ver) }),
      accionable ? h('button', { class: 'mini', type: 'button', 'aria-label': `Marcar como hecha: ${t.title}`, text: 'Hecha', onclick: hacer(completeToggle) }) : null) : null,
    h('div', { class: 'card-acts' },
      accionable && !espera ? accion('EMPEZAR', 'Empezar una sesión con esta tarea', focus.open) : null,
      accionable && !espera && !t.isCommitment ? accion('HOY', 'Comprometerla para hoy', askCommit) : null,
      accionable && !espera && !t.isOneThing ? accion('LO ÚNICO', 'Convertirla en lo único', askOneThing) : null,
      t.completed ? accion('REABRIR', 'Vuelve a estar por hacer', completeToggle) : accion('MOVER', 'Mover de columna (M)', mover),
      accion('ELIMINAR', 'Eliminar', askDelete, true)));
  if (preview) return el;

  el.addEventListener('click', (e) => { if (!e.target.closest('button')) openEditor(t.id); });
  el.addEventListener('keydown', (e) => {
    if (e.key.toLowerCase() !== 'm' || e.ctrlKey || e.metaKey || e.altKey || t.completed) return;
    e.preventDefault();
    mover();
  });
  el.addEventListener('dragstart', (ev) => {
    ev.dataTransfer.setData('text/plain', t.id);
    ev.dataTransfer.effectAllowed = 'move';
    el.classList.add('dragging');
  });
  el.addEventListener('dragend', () => el.classList.remove('dragging'));
  return el;
}

/** Llevar una tarjeta a una columna. EN ESPERA pregunta a quién: sin persona no hay espera. */
async function llevarA(t, columna) {
  if (columna === WAITING) {
    if (t.completed) await S.uncomplete(t.id);
    openDelegate(t.id);
    return;
  }
  if (columna === DONE) { await completeToggle(t.id); return; }
  await S.moveTo(t.id, columna);
}

/** Mover sin arrastrar: se elige la columna, no se empuja de una en una. */
function openMove(t, cols) {
  const actual = columnaDe(t);
  openSheet(sheet({
    title: 'Mover a',
    body: h('div', {},
      h('div', { class: 'hard-line', text: t.title }),
      h('div', { class: 'opciones' }, cols.map((c) => h('button', {
        class: `btn btn-block${c.key === actual ? ' btn-primary' : ''}`, type: 'button',
        onclick: async () => { closeTop(); if (c.key !== actual) await llevarA(t, c.key); },
      }, h('span', { text: c.label }), h('span', { class: 'micro', text: c.hint }))))),
  }));
}

/* --------------------------------- Grupos --------------------------------- */

const horasHoy = () => (S.state.hours.capacity ? Math.floor(S.state.hours.capacity.done_s / 60) : 0);

function ordenar(tareas) {
  return [...tareas].sort((a, b) => S.isOverdue(b) - S.isOverdue(a)
    || (a.deadline || '9999').localeCompare(b.deadline || '9999')
    || (a.dueDate || '9999').localeCompare(b.dueDate || '9999')
    || a.createdAt.localeCompare(b.createdAt));
}

/** Los grupos de una columna: [{ texto, tareas, tope }]. `tope` son las que se ven sin pedir más. */
function agrupar(col, tareas, modo, plan) {
  if ((modo === 'project' || modo === 'context') && col.key !== DONE) {
    const mapa = new Map();
    for (const t of ordenar(tareas)) {
      const p = S.projectById(t.projectId);
      const texto = modo === 'project' ? (p ? p.name : 'Sin proyecto') : (t.context || 'Sin contexto');
      const suelta = modo === 'project' ? !p : !t.context;
      if (!mapa.has(texto)) mapa.set(texto, { texto, tareas: [], tope: 8, orden: `${suelta ? 'z' : 'a'}${texto}` });
      mapa.get(texto).tareas.push(t);
    }
    return [...mapa.values()].sort((a, b) => a.orden.localeCompare(b.orden));
  }
  if (col.key === NEXT) {
    const puesto = new Map(plan.map((x, i) => [x.id, i]));
    const hoy = tareas.filter((t) => puesto.has(t.id)).sort((a, b) => puesto.get(a.id) - puesto.get(b.id));
    const total = plan.reduce((n, x) => n + x.minutes, 0);
    const caben = S.minutesLeft();
    const texto = hoy.length ? `Para hoy: ${minutesText(total)}. ${total > caben ? `Te caben ${minutesText(caben)}.` : 'Cabe todo.'}` : 'Para hoy, nada más.';
    return [{ texto, tareas: hoy, tope: 99, hoy: true }, { texto: 'Más adelante', tareas: ordenar(tareas.filter((t) => !puesto.has(t.id))), tope: 8 }];
  }
  if (col.key === DONE) {
    const deHoy = new Set(S.completedToday().map((t) => t.id));
    return [
      { texto: `Hoy: ${minutesText(horasHoy())} productivas`, tareas: tareas.filter((t) => deHoy.has(t.id)), tope: 99 },
      { texto: 'Los últimos 7 días', tareas: tareas.filter((t) => !deHoy.has(t.id)), tope: 3 },
    ];
  }
  const textos = { [INBOX]: 'Sin decidir todavía', [WAITING]: 'Depende de otra persona', [SOMEDAY]: 'Sin compromiso. Se mira una vez por semana' };
  return [{ texto: textos[col.key], tareas: ordenar(tareas), tope: col.key === INBOX ? 3 : 8 }];
}

/* --------------------------------- Columna -------------------------------- */

function column(col, tareas, { cols, modo, plan, filtrando }) {
  const excede = col.wip > 0 && tareas.length > col.wip;
  const el = h('section', { class: `col${col.key === enMovil ? ' col-visible' : ''}`, dataset: { col: col.key }, 'aria-label': col.label },
    h('div', { class: 'col-cabeza' },
      h('h2', {}, col.key === DONE ? col.label : h('a', { href: `#${col.key}`, title: 'Abrir como lista', text: col.label })),
      h('strong', { class: excede ? 'habito-late' : '', text: col.wip > 0 ? `${tareas.length} de ${col.wip}` : String(tareas.length) })),
    excede ? h('p', { class: 'col-texto habito-late', text: 'Demasiado abierto a la vez.' }) : null);

  for (const [i, g] of agrupar(col, tareas, modo, plan).entries()) {
    if (!g.tareas.length && (i > 0 || filtrando)) continue;
    const clave = `${col.key}:${g.texto}`;
    const visibles = enteros.has(clave) ? g.tareas : g.tareas.slice(0, g.tope);
    const faltan = g.tareas.length - visibles.length;
    add(el,
      h('p', { class: 'col-texto', text: g.texto }),
      visibles.map((t, n) => taskCard(t, { cols, fuerte: g.hoy && n === 0 })),
      faltan ? h('button', { class: 'enlace col-mas', type: 'button', text: `y ${faltan} más`, onclick: () => { enteros.add(clave); rerender(); } }) : null);
  }
  if (!tareas.length && filtrando) add(el, h('p', { class: 'col-texto', text: 'Nada con este filtro.' }));

  if (col.key === INBOX && tareas.length && !filtrando) {
    add(el, h('div', { class: 'col-pie' },
      h('a', { class: 'boton boton-ancho', href: '#proyectos', text: 'Ordenarlas con Claude' }),
      h('button', { class: 'mini', type: 'button', text: 'Decidir una a una', onclick: () => inbox.startProcessing() })));
  }
  const turno = col.key === NEXT ? S.waitingSteps().length : 0;
  if (turno) add(el, h('p', { class: 'col-texto', text: `${plural(turno, 'paso espera', 'pasos esperan')} su turno en ${turno === 1 ? 'su proyecto' : 'sus proyectos'}.` }));

  el.addEventListener('dragover', (ev) => { ev.preventDefault(); el.classList.add('over'); });
  el.addEventListener('dragleave', (ev) => { if (!el.contains(ev.relatedTarget)) el.classList.remove('over'); });
  el.addEventListener('drop', async (ev) => {
    ev.preventDefault();
    el.classList.remove('over');
    const t = S.byId(ev.dataTransfer.getData('text/plain'));
    if (t && columnaDe(t) !== col.key) await llevarA(t, col.key);
  });
  return el;
}

/* ---------------------------------- Vista --------------------------------- */

export function render({ context = null } = {}) {
  const wrap = h('div', { class: 'wrap wrap-board' }, tasksHead());
  const modo = S.state.settings.boardGroup || 'none';
  const plan = S.dayPlan();
  const deHoy = new Set(plan.map((x) => x.id));
  const cols = S.visibleColumns();

  const q = norm(filtro.q.trim());
  const filtrando = !!(q || filtro.hoy || filtro.tope || context);
  const pasa = (t) => {
    if ((filtro.hoy && !deHoy.has(t.id)) || (filtro.tope && !t.deadline)) return false;
    const p = q && S.projectById(t.projectId);
    return !q || norm(`${t.title} ${t.notes} ${t.context || ''} ${p ? S.projectLabel(p) : ''} ${t.waitingFor || ''}`).includes(q);
  };
  const datos = S.board({ context });

  const chip = (text, activo, onclick) => h('button', { class: `chip${activo ? ' on' : ''}`, 'aria-pressed': String(!!activo), type: 'button', text, onclick });
  const cambia = (que) => () => { filtro[que] = !filtro[que]; rerender(); };
  const busca = h('input', {
    class: 'input', type: 'search', placeholder: 'Título, notas, proyecto o persona', 'aria-label': 'Filtrar las tarjetas',
    value: filtro.q, autocomplete: 'off', dataset: { keepFocus: 'board-busca' },
  });
  busca.addEventListener('input', () => { filtro.q = busca.value; rerender(); });
  const filtros = h('details', { class: 'plegable', open: filtrando || filtro.abierto },
    h('summary', { text: filtrando ? 'Filtrando' : 'Filtrar y agrupar' }),
    h('div', { class: 'filtro-caja' },
      busca,
      h('div', { class: 'filters' },
        chip('PARA HOY', filtro.hoy, cambia('hoy')),
        chip('CON TOPE', filtro.tope, cambia('tope')),
        S.allContexts().map((c) => chip(c.toUpperCase(), context === c, () => { location.hash = context === c ? '#tablero' : `#tablero/${encodeURIComponent(c)}`; }))),
      h('div', { class: 'filters' },
        h('span', { class: 'filters-l', text: 'AGRUPAR' }),
        [['none', 'POR CUÁNDO'], ['project', 'POR PROYECTO'], ['context', 'POR CONTEXTO']].map(([k, l]) => chip(l, modo === k, () => S.saveSettings({ boardGroup: k }))),
        filtrando ? h('button', {
          class: 'btn btn-sm', type: 'button', text: 'QUITAR FILTROS',
          onclick: () => { Object.assign(filtro, { q: '', hoy: false, tope: false }); if (context) location.hash = '#tablero'; else rerender(); },
        }) : null)));
  filtros.addEventListener('toggle', () => { filtro.abierto = filtros.open; });

  add(wrap, filtros);
  if (!Object.values(datos).some((l) => l.length) && !filtrando) add(wrap, h('p', { class: 'intro', text: V.emptyBoard() }));
  if (!cols.some((c) => c.key === enMovil) && cols.length) enMovil = cols[0].key;
  const deCada = cols.map((col) => [col, (datos[col.key] || []).filter(pasa)]);
  add(wrap,
    h('div', { class: 'tablero-cual', role: 'group', 'aria-label': 'Columna a la vista' },
      deCada.map(([col, tareas]) => chip(`${col.label} ${tareas.length}`, col.key === enMovil, () => { enMovil = col.key; rerender(); }))),
    h('div', { class: 'tablero' }, deCada.map(([col, tareas]) => column(col, tareas, { cols, modo, plan, filtrando }))));
  return wrap;
}

/* ---------------------------- Editor de columnas -------------------------- */

/**
 * Las columnas SON los estados de GTD: no se inventan fases nuevas porque
 * entonces el sistema deja de ser GTD. Lo que si es tuyo: como se llaman,
 * en que orden van, cuales escondes y cuantas admites abiertas a la vez.
 */
export function openColumnEditor() {
  let cols = S.columns().map((c) => ({ ...c }));
  const lista = h('div', { class: 'colcfg' });

  const pintar = () => {
    lista.textContent = '';
    cols.forEach((c, i) => {
      const nombre = h('input', { class: 'input', type: 'text', value: c.label, maxlength: '24', 'aria-label': `Nombre de la columna ${c.label}` });
      nombre.addEventListener('input', () => { c.label = nombre.value; });

      const tope = h('input', { class: 'input', type: 'number', min: '0', max: '99', value: String(c.wip || 0) });
      tope.addEventListener('input', () => { c.wip = Number(tope.value) || 0; });

      const ver = h('input', { type: 'checkbox' });
      ver.checked = !c.hidden;
      ver.addEventListener('change', () => { c.hidden = !ver.checked; });

      add(lista, h('div', { class: 'colcfg-row' },
        h('div', { class: 'colcfg-order' },
          h('button', {
            class: 'cfg-arrow', type: 'button', 'aria-label': `Subir ${c.label}`, disabled: i === 0,
            onclick: () => { [cols[i - 1], cols[i]] = [cols[i], cols[i - 1]]; pintar(); },
          }, icon('up')),
          h('button', {
            class: 'cfg-arrow', type: 'button', 'aria-label': `Bajar ${c.label}`, disabled: i === cols.length - 1,
            onclick: () => { [cols[i + 1], cols[i]] = [cols[i], cols[i + 1]]; pintar(); },
          }, icon('down'))),
        h('div', { class: 'colcfg-main' },
          nombre,
          h('div', { class: 'colcfg-sub', text: c.hint })),
        h('label', { class: 'colcfg-wip' }, h('span', { class: 'label', text: 'TOPE' }), tope),
        h('label', { class: 'colcfg-see' }, ver, h('span', { class: 'check-text', text: 'Ver' }))));
    });
  };
  pintar();

  const guardar = async () => {
    await S.saveColumns(cols);
    closeTop();
  };

  openSheet(sheet({
    title: 'Columnas del tablero',
    wide: true,
    body: h('div', {},
      lista,
      h('div', { class: 'micro', style: 'margin-top:16px', text: 'EL TOPE A 0 SIGNIFICA SIN LÍMITE. AL PASARTE, LA COLUMNA TE AVISA.' })),
    foot: [
      h('button', {
        class: 'btn btn-ghost', type: 'button', text: 'RESTAURAR',
        onclick: async () => { await S.resetColumns(); closeTop(); },
      }),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }),
      h('button', { class: 'btn', type: 'button', text: 'GUARDAR', onclick: guardar }),
    ],
  }));
}
