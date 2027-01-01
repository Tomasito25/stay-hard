/*
 * Las tareas y los proyectos dentro del panel de STAY HARD.
 *
 * Dibuja en #modulo las secciones que no tienen sitio fijo en index.html y, en Hoy, lo único y el
 * plan. Las direcciones y las pestañas son de panel.js. Todo se puede usar sin ratón.
 */

import { $, $$, h, isTyping, toast, today, plural, edited, settle } from './util.js';
import * as db from './db.js';
import * as S from './store.js';
import * as focus from './focus.js';
import * as search from './search.js';
import * as bulk from './bulk.js';
import * as viewkeys from './viewkeys.js';
import { openHelp } from './help.js';
import { refresh as mirarClaude } from './claude.js';
import { openCapture, closeTop, anyOpen, openEditor, pickTask, askOneThing, completeToggle } from './components.js';

import * as hoy from './views/hoy.js';
import * as inbox from './views/inbox.js';
import * as lists from './views/lists.js';
import * as projects from './views/projects.js';
import * as project from './views/project.js';
import * as board from './views/board.js';
import * as calendar from './views/calendar.js';
import * as habits from './views/habits.js';
import * as notes from './views/notes.js';
import * as review from './views/review.js';
import * as data from './views/data.js';
import * as config from './views/config.js';
import * as claude from './views/claude.js';

const panel = globalThis.panel;

const VISTAS = {
  tablero: (arg) => board.render({ context: arg || null }),
  next: (arg) => lists.next({ context: arg || null }),
  waiting: () => lists.waiting(),
  someday: () => lists.someday(),
  notas: () => notes.render(),
  inbox: () => inbox.render(),
  proyectos: (arg) => (arg ? project.render(arg) : projects.render()),
  calendario: () => calendar.render(),
  habitos: () => habits.render(),
  review: () => review.render(),
  config: () => config.render(),
  datos: () => data.render(),
  claude: () => claude.render(),
};

/* --------------------------------- Dibujar ------------------------------- */

let cursor = -1;
let arrastrando = false;
let pendiente = false;

/** Lo que estás escribiendo sobrevive a que la pantalla se vuelva a dibujar. */
function conservar(box, dibujar) {
  const act = document.activeElement;
  const con = (el) => el.dataset.keepFocus && box.contains(el);
  const antes = $$('[data-keep-focus]', box).filter(edited).map((el) => [el.dataset.keepFocus, el.value, el]);
  const foco = act && con(act) ? { key: act.dataset.keepFocus, caret: act.selectionStart } : null;
  dibujar();
  const busca = (key) => box.querySelector(`[data-keep-focus="${CSS.escape(key)}"]`);
  for (const [key, valor, viejo] of antes) {
    const el = busca(key);
    if (el) settle(viejo); // sigue el nuevo: que el reloj del viejo no guarde a medias por detrás
    if (el && el.value !== valor && (!el.value || (foco && foco.key === key))) {
      el.value = valor;
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }
  const el = foco && busca(foco.key);
  if (el) {
    el.focus({ preventScroll: true });
    if (typeof foco.caret === 'number') el.setSelectionRange(foco.caret, foco.caret);
  }
}

function render() {
  if (!S.state.ready) return;
  if (arrastrando) { pendiente = true; return; } // redibujar a mitad de un arrastre lo cancela
  const { section, arg } = panel.route();
  hoy.sync();
  if (section === 'hoy') {
    conservar($('[data-tab="hoy"]'), () => hoy.render());
    return;
  }
  const vista = VISTAS[section];
  if (!vista) return;
  const main = $('#modulo');
  const y = window.scrollY;
  conservar(main, () => main.replaceChildren(vista(arg)));
  bulk.sync();
  window.scrollTo(0, y);
  applyCursor();
}

document.addEventListener('dragstart', () => { arrastrando = true; });
// Si lo que se arrastra desaparece de la página no llega «dragend»: el primer movimiento del ratón lo da por acabado.
for (const fin of ['dragend', 'pointermove']) {
  document.addEventListener(fin, () => {
    if (!arrastrando) return;
    arrastrando = false;
    if (pendiente) { pendiente = false; render(); }
  });
}

/* -------------------------- Cursor de teclado ---------------------------- */

const rows = () => $$('#modulo .row[data-task-id]');

function applyCursor() {
  const list = rows();
  if (cursor >= list.length) cursor = list.length - 1;
  list.forEach((el, i) => el.classList.toggle('cursor', i === cursor));
}

function moveCursor(delta) {
  const list = rows();
  if (!list.length) return false;
  cursor = cursor < 0
    ? (delta > 0 ? 0 : list.length - 1)
    : Math.min(list.length - 1, Math.max(0, cursor + delta));
  applyCursor();
  list[cursor].scrollIntoView({ block: 'nearest' });
  return true;
}

const cursorTask = () => {
  const el = rows()[cursor];
  return el ? S.byId(el.dataset.taskId) : null;
};

/* --------------------------------- Teclado ------------------------------- */

const GO = {
  t: '#hoy', i: '#inbox', b: '#tablero', p: '#proyectos',
  w: '#waiting', s: '#someday', c: '#calendario', r: '#review',
  a: '#notas', h: '#habitos', l: '#claude',
};

function startFirst() {
  if (focus.session()) { location.hash = '#hoy'; return; }
  const target = S.dayPlan()[0]?.task || S.nextActions()[0];
  if (!target) { toast('Nada que empezar. Guarda antes una tarea.'); return; }
  focus.open(target.id);
}

function chooseOneThing() {
  const one = S.oneThing();
  if (one) { location.hash = '#hoy'; toast(`Lo único de hoy: ${one.title}`); return; }
  pickTask({
    title: '¿Cuál es la única cosa?',
    tasks: [...S.nextActions(), ...S.inbox()],
    empty: 'No hay nada que elegir.',
    onPick: (t) => askOneThing(t.id),
  });
}

function elegirVarias() {
  if (!$('#modulo .elegir-varias')) return false; // solo donde hay listas de tareas
  if (bulk.active()) bulk.stop(); else bulk.start($('#modulo'));
  return true;
}

document.addEventListener('keydown', (e) => {
  // Un desafío abierto (dialog) o un panel que ya usó la tecla mandan sobre los atajos.
  if (e.defaultPrevented || !S.state.ready || document.querySelector('dialog[open]')) return;

  if (e.key === 'Escape') {
    if (anyOpen()) { e.preventDefault(); closeTop(); return; }
    if (bulk.active()) { e.preventDefault(); bulk.stop(); return; }
    if (viewkeys.run(e)) { e.preventDefault(); return; }
    if (cursor >= 0) { cursor = -1; applyCursor(); }
    return;
  }

  // En Windows, AltGr llega como Ctrl+Alt.
  const altGr = e.getModifierState && e.getModifierState('AltGraph');
  if ((e.ctrlKey || e.metaKey) && !altGr && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    if (anyOpen()) closeTop();
    search.open();
    return;
  }
  if (isTyping() || anyOpen() || ((e.ctrlKey || e.metaKey || e.altKey) && !altGr)) return;
  if (viewkeys.run(e)) { e.preventDefault(); return; }

  const k = e.key.toLowerCase();
  // Con el foco en un botón o un enlace, Enter y espacio son suyos.
  const enControl = e.target.closest && e.target.closest('button, a, [tabindex]');
  const hecho = (() => {
    if (k === 'arrowdown' || k === 'j') return moveCursor(1);
    if (k === 'arrowup' || k === 'k') return moveCursor(-1);
    if ((e.key === ' ' || e.key === 'Enter') && !enControl) {
      const t = cursorTask();
      if (!t) return false;
      if (bulk.active()) { bulk.toggle(t.id); applyCursor(); return true; }
      if (e.key === ' ') completeToggle(t.id); else openEditor(t.id);
      return true;
    }
    if (k === 'n') { openCapture(); return true; }
    if (k === 'v') return elegirVarias();
    if (k === 'f') { startFirst(); return true; }
    if (k === 'o') { chooseOneThing(); return true; }
    if (k === '/') { search.open(); return true; }
    if (k === '?') { openHelp(); return true; }
    if (GO[k]) { location.hash = GO[k]; return true; }
    return false;
  })();
  if (hecho) e.preventDefault();
});

/* --------------------------------- Arranque ------------------------------ */

const AVISOS = {
  fallo: ['No se ha podido guardar. Lo reintento solo: no cierres esta ventana.', 'error'],
  guardado: ['Guardado. Todo está al día.', 'ok'],
  conflicto: ['Eso mismo ha cambiado en otra ventana y se queda lo de la otra: repite aquí el último cambio.', 'warn'],
};

let lectura = null;
function releer() {
  // Si falla es que el vigilante no responde: refreshStatus ya lo dice arriba, y se reintenta.
  if (!lectura) lectura = S.boot().catch(() => {}).finally(() => { lectura = null; });
  return lectura;
}

let fijo = null; // el aviso de que no se está guardando sigue a la vista hasta que deja de ser verdad
db.listen({
  reload: releer,
  notice: (kind) => {
    if (fijo) fijo.remove();
    const [texto, tipo] = AVISOS[kind] || [`No se ha guardado: ${kind}.`, 'error'];
    const aviso = panel.toast(texto, tipo, null, kind === 'fallo' ? 24 * 3600 * 1000 : 12000);
    fijo = kind === 'fallo' ? aviso : null;
  },
});

let sesion;
let solo = false; // en el móvil, sin el ordenador
document.addEventListener('panel:estado', () => {
  const st = panel.state.status;
  if (!S.state.ready || !st || panel.state.down) return;
  if (solo !== !!st.alone) { solo = !!st.alone; mirarClaude(); }
  if (st.tasks_rev > db.version() && !db.pending()) releer(); // otra ventana, o los avisos del vigilante
  const id = focus.session() ? focus.session().id : null;
  if (sesion !== undefined && sesion !== id) S.refreshHours().catch(() => {});
  sesion = id;
});

document.addEventListener('panel:vista', () => {
  viewkeys.clear();
  bulk.stop();
  cursor = -1;
  window.scrollTo(0, 0);
  render();
});
addEventListener('gsd:rerender', render);
addEventListener('gsd:elegir', () => elegirVarias());
document.getElementById('buscar')?.addEventListener('click', () => { if (S.state.ready) search.open(); });
addEventListener('beforeunload', (e) => { if (db.pending()) e.preventDefault(); });

async function arrancar() {
  const main = $('#modulo');
  try {
    await S.boot();
  } catch (error) {
    if (error instanceof panel.SessionExpired) { panel.showExpired(); return; }
    main.replaceChildren(h('p', { class: 'vacio', role: 'status', text: `No puedo leer tus tareas: ${error.message}. Lo vuelvo a intentar solo; siguen guardadas.` }));
    setTimeout(arrancar, 2000);
    return;
  }
  S.subscribe(render);
  render();
  mirarClaude(); // si estaba pensando cuando se cerró el panel, su respuesta sigue ahí

  const vuelven = S.state.wokenProjects || [];
  if (vuelven.length) toast(`${plural(vuelven.length, 'proyecto vuelve', 'proyectos vuelven')} de la pausa: ${vuelven.map((p) => p.name).join(', ')}.`);

  // El panel abierto de un día para otro: lo programado llega, y lo que te cabe va bajando.
  let dia = today();
  const minuto = async () => {
    if (document.hidden && today() === dia) return;
    if (today() !== dia) { dia = today(); await S.promoteDue(); }
    await S.refreshHours().catch(() => {});
  };
  setInterval(minuto, 60 * 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) minuto(); });
}

arrancar();
