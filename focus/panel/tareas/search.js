/* Búsqueda instantánea: tareas, proyectos, personas, contextos y notas. Lo encontrado se puede cambiar de una vez. */

import { add, h, icon, focusSoon, hasWords, relDate } from './util.js';
import * as S from './store.js';
import * as bulk from './bulk.js';
import { openSheet, closeTop, openEditor } from './components.js';

const LIMIT = 40;
const LIMIT_ELIGIENDO = 400; // «Todas» tienen que ser todas

const STATUS_LABEL = {
  inbox: 'BANDEJA', next: 'SIGUIENTE', scheduled: 'AGENDA', waiting: 'ESPERA',
  someday: 'ALGÚN DÍA', reference: 'ANOTACIÓN', done: 'HECHA',
};

function collect(q) {
  if (!q) return [];
  const out = [];

  for (const t of S.state.tasks) {
    const p = S.projectById(t.projectId);
    if (!hasWords(`${t.title} ${t.notes} ${t.context || ''} ${t.waitingFor || ''} ${S.projectLabel(p)}`, q)) continue;
    out.push({
      task: t,
      kind: STATUS_LABEL[t.status] || 'TAREA',
      title: t.title,
      meta: [p && p.name, t.context, t.dueDate ? relDate(t.dueDate) : null].filter(Boolean).join(' · '),
      rank: t.completed ? 4 : hasWords(t.title, q) ? 0 : 1, // primero lo que lo dice en el título
      go: () => { closeTop(); openEditor(t.id); },
    });
  }

  for (const p of S.state.projects) {
    if (!hasWords(`${S.projectLabel(p)} ${p.outcome}`, q)) continue;
    out.push({
      kind: 'PROYECTO',
      title: S.projectLabel(p),
      meta: p.status === 'paused' ? 'EN PAUSA' : p.outcome,
      rank: 0,
      go: () => { closeTop(); location.hash = `#/proyectos/${p.id}`; },
    });
  }

  const people = new Set();
  for (const w of S.state.waitings) {
    if (!w.person || people.has(w.person) || !hasWords(w.person, q)) continue;
    people.add(w.person);
    out.push({
      kind: 'PERSONA',
      title: w.person,
      meta: 'En espera',
      rank: 2,
      go: () => { closeTop(); location.hash = '#/waiting'; },
    });
  }

  for (const c of S.allContexts()) {
    if (!hasWords(c, q)) continue;
    out.push({
      kind: 'CONTEXTO',
      title: c,
      meta: `${S.nextActions({ context: c }).length} acciones`,
      rank: 3,
      go: () => { closeTop(); location.hash = `#/next/${encodeURIComponent(c)}`; },
    });
  }

  return out.sort((a, b) => a.rank - b.rank);
}

export function open(initial = '') {
  let items = [];
  let cursor = 0;

  const input = h('input', {
    class: 'search-input',
    type: 'search',
    placeholder: 'Buscar…',
    'aria-label': 'Buscar en tareas, proyectos, personas y contextos',
    'data-autofocus': '',
    autocomplete: 'off',
    spellcheck: 'false',
    value: initial,
  });
  const results = h('div', { class: 'search-results' });
  const varias = h('button', { class: 'enlace', type: 'button', title: 'Cambiarlas de una vez: proyecto, día, duración…', text: 'Elegir varias', onclick: () => { bulk.start(node, { refresh }); refresh(); } });
  const pie = h('div', { class: 'search-pie' }, varias);

  const paint = () => {
    const eligiendo = bulk.active();
    results.textContent = '';
    const abiertas = items.filter((it) => it.task && !it.task.completed && !S.isNote(it.task));
    pie.hidden = eligiendo || abiertas.length < 2;
    if (!items.length) {
      const q = input.value.trim();
      add(results, h('div', { class: 'sr' },
        h('div', { class: 'sr-kind', text: q ? 'NADA' : '' }),
        h('div', { class: 'sr-title', text: q ? 'Sin resultados. Con ENTER lo guardas en la bandeja.' : 'Escribe para buscar.' })));
      return;
    }
    const vistos = eligiendo ? abiertas.slice(0, LIMIT_ELIGIENDO) : items.slice(0, LIMIT);
    vistos.forEach((it, i) => {
      // Al elegir, cada fila lleva dentro su botón de marcar: entonces no puede ser ella otro botón.
      const row = h(eligiendo ? 'div' : 'button', { class: `sr${i === cursor && !eligiendo ? ' on' : ''}`, type: eligiendo ? null : 'button', tabindex: eligiendo ? null : '-1', dataset: it.task ? { taskId: it.task.id } : {} },
        h('div', { class: 'sr-kind', text: it.kind }),
        h('div', { class: 'sr-title', text: it.title }),
        it.meta ? h('div', { class: 'sr-meta', text: it.meta }) : null);
      if (!eligiendo) row.addEventListener('click', it.go);
      add(results, row);
    });
    if (items.length > vistos.length && !eligiendo) add(results, h('p', { class: 'sr nota', text: `y ${items.length - vistos.length} más: escribe algo más para afinar.` }));
  };

  const refresh = () => { items = collect(input.value.trim()); cursor = 0; paint(); bulk.sync(); };

  input.addEventListener('input', refresh);
  input.addEventListener('keydown', async (e) => {
    const ultimo = Math.min(items.length, LIMIT) - 1;
    if (e.key === 'ArrowDown') { e.preventDefault(); cursor = Math.min(cursor + 1, ultimo); paint(); scrollTo(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); cursor = Math.max(cursor - 1, 0); paint(); scrollTo(); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (bulk.active()) return;
      if (items[cursor]) items[cursor].go();
      else if (input.value.trim()) { await S.capture(input.value.trim()); closeTop(); }
    }
  });

  const scrollTo = () => {
    const el = results.children[cursor];
    if (el) el.scrollIntoView({ block: 'nearest' });
  };

  const node = h('div', { class: 'sheet sheet-buscar', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Buscar' },
    h('div', { class: 'search-fila' }, input, h('button', { class: 'nav-mini', type: 'button', 'aria-label': 'Cerrar', title: 'Cerrar (Esc)', onclick: closeTop }, icon('cross'))),
    results, pie);

  openSheet(node, { onClose: bulk.stop });
  refresh();
  focusSoon(input);
}
