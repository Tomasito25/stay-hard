/*
 * Elegir varias tareas y cambiarlas a la vez: proyecto, día, duración, aparcarlas, hechas o fuera.
 *
 * Mientras se elige, pulsar una fila o una tarjeta la marca en vez de abrirla, sea de la vista que sea: basta
 * con que lleve data-task-id. Solo cuenta lo que se ve: nunca se cambia algo que no tengas delante.
 */

import { $$, h, icon, toast, plural, today, addDays, dayLong, fmtLong } from './util.js';
import * as S from './store.js';
import { parseDate } from './parse.js';
import { openSheet, closeTop, sheet, confirmSheet, pickFrom } from './components.js';

const elegidas = new Set();
let caja = null; // dónde se elige: la vista o los resultados de la búsqueda
let alCambiar = null; // lo que hay que volver a dibujar si no es la vista
let ultima = null; // con Mayús se elige desde la última pulsada

export const active = () => !!caja;

export function start(box, { refresh = null } = {}) {
  stop();
  caja = box;
  alCambiar = refresh;
  caja.classList.add('eligiendo');
  caja.addEventListener('click', pulsar, true);
  caja.addEventListener('dragstart', quieta, true);
  sync();
  if (!filas().length) { stop(); toast('Aquí no hay tareas abiertas que elegir.'); }
}

export function stop() {
  if (!caja) return;
  const box = caja;
  caja = null;
  ultima = null;
  elegidas.clear();
  box.classList.remove('eligiendo');
  box.removeEventListener('click', pulsar, true);
  box.removeEventListener('dragstart', quieta, true);
  for (const el of $$('.varias, .elige', box)) el.remove();
  for (const el of $$('.elegida', box)) el.classList.remove('elegida');
}

const filas = () => $$('[data-task-id]', caja).filter((el) => {
  const t = S.byId(el.dataset.taskId);
  return t && !t.completed && el.getClientRects().length > 0;
});

/** Tras cada dibujo: las marcas, la barra, y fuera de la elección lo que ya no se ve. */
export function sync() {
  if (!caja || !caja.isConnected) return; // detrás de otra ficha no se ve nada, pero se sigue eligiendo
  const vistas = filas();
  const ids = new Set(vistas.map((el) => el.dataset.taskId));
  for (const id of elegidas) if (!ids.has(id)) elegidas.delete(id);
  for (const el of vistas) {
    const si = elegidas.has(el.dataset.taskId);
    let marca = el.querySelector('.elige');
    if (!marca) { marca = h('button', { class: 'elige', type: 'button', 'aria-label': `Elegir: ${S.byId(el.dataset.taskId).title}` }, icon('check')); el.prepend(marca); }
    marca.setAttribute('aria-pressed', String(si));
    el.classList.toggle('elegida', si);
  }
  const vieja = caja.querySelector('.varias');
  const conFoco = vieja && vieja.contains(document.activeElement) ? document.activeElement.textContent : null;
  const nueva = barra(ids.size);
  if (vieja) vieja.replaceWith(nueva); else caja.append(nueva);
  if (conFoco) { const b = $$('button', nueva).find((x) => x.textContent === conFoco && !x.disabled); if (b) b.focus(); }
}

export function toggle(id, hasta = false) {
  const orden = filas().map((el) => el.dataset.taskId);
  const [a, b] = [orden.indexOf(ultima), orden.indexOf(id)];
  if (b < 0) return;
  const si = !elegidas.has(id);
  for (const x of hasta && a >= 0 ? orden.slice(Math.min(a, b), Math.max(a, b) + 1) : [id]) { if (si) elegidas.add(x); else elegidas.delete(x); }
  ultima = id;
  sync();
}

function pulsar(e) {
  const el = e.target.closest('[data-task-id]');
  if (!el) return;
  e.preventDefault();
  e.stopPropagation();
  toggle(el.dataset.taskId, e.shiftKey);
}

function quieta(e) { e.preventDefault(); e.stopPropagation(); }

/* ---------------------------------- Barra --------------------------------- */

function barra(hay) {
  const n = elegidas.size;
  const accion = (text, onclick, cls = '') => h('button', { class: `row-act${cls}`, type: 'button', text, onclick, disabled: !n });
  const todas = n === hay;
  return h('div', { class: 'varias', role: 'toolbar', 'aria-label': 'Cambiar las elegidas' },
    h('div', { class: 'varias-cuantas' },
      h('strong', { role: 'status', text: n ? plural(n, 'elegida', 'elegidas') : 'Pulsa las que quieras' }),
      h('button', {
        class: 'mini', type: 'button', text: todas ? 'Ninguna' : `Todas (${hay})`,
        onclick: () => { for (const el of filas()) { if (todas) elegidas.delete(el.dataset.taskId); else elegidas.add(el.dataset.taskId); } sync(); },
      }),
      h('button', { class: 'mini', type: 'button', text: 'Salir', onclick: stop })),
    h('div', { class: 'varias-que' },
      accion('Proyecto', aProyecto), accion('Día', aDia), accion('Duración', aDuracion),
      accion('Algún día', aparcar), accion('Hechas', hechas), accion('Eliminar', eliminar, ' warn')));
}

/* --------------------------------- Cambios -------------------------------- */

const tareas = (n) => plural(n, 'tarea', 'tareas');

/** Aplica `fn` a cada elegida y lo dice, con deshacer. `dicho` recibe cuántas han sido. */
async function aplicar(fn, dicho) {
  const ids = [...elegidas];
  const redibuja = alCambiar;
  const deshacer = await S.toMany(ids, fn);
  if (redibuja) redibuja();
  sync();
  toast(dicho(ids.length), async () => { await deshacer(); if (redibuja) redibuja(); }, 10000);
}

/** Soltar un compromiso cuesta lo mismo de uno en uno que con otros: mantener pulsado. */
function conFirmeza(title, hacer) {
  const firmes = [...elegidas].map(S.byId).filter((t) => t && (t.isCommitment || t.isOneThing));
  if (!firmes.length) { hacer(); return; }
  confirmSheet({
    title,
    body: h('div', {},
      h('p', { class: 'notice-body', text: `${firmes.length === 1 ? 'Una de las elegidas es un compromiso' : `${firmes.length} de las elegidas son compromisos`}: dijiste que no se negociaba.` }),
      firmes.slice(0, 5).map((t) => h('p', { class: 'hard-line', text: t.title })),
      firmes.length > 5 ? h('p', { class: 'nota', text: `y ${firmes.length - 5} más` }) : null),
    confirmText: 'SEGUIR', warn: true, hold: true, onConfirm: hacer,
  });
}

function aProyecto() {
  const poner = (p) => () => aplicar((id) => S.updateTask(id, { projectId: p ? p.id : null, step: null }), (n) => (p ? `${tareas(n)} en ${p.name}.` : `${tareas(n)} sin proyecto.`));
  pickFrom({
    title: `${tareas(elegidas.size)}: ¿en qué proyecto?`,
    rows: [
      ...S.selectableProjects().map((p) => ({ title: S.projectLabel(p), bits: [p.status === 'paused' ? 'en pausa' : plural(S.projectTasks(p.id).length, 'abierta', 'abiertas')], go: poner(p) })),
      { title: 'Sin proyecto', go: poner(null) },
    ],
  });
}

/** Una pregunta con respuestas de un toque y un campo para lo demás. `valor` del botón vacío: quitarlo. */
function preguntar({ title, opciones, campo, leer, poner, nota }) {
  const ir = (valor) => { closeTop(); poner(valor); };
  const enviar = () => { const valor = leer(); if (valor) ir(valor); else campo.focus(); };
  campo.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); enviar(); } });
  openSheet(sheet({
    title,
    body: h('div', {},
      h('div', { class: 'pause-opts' }, opciones.map(([text, valor, pista]) => h('button', { class: `btn btn-sm${valor ? '' : ' btn-ghost'}`, type: 'button', text, title: pista || null, onclick: () => ir(valor) }))),
      h('div', { class: 'field', style: 'margin-top:20px' }, h('label', { class: 'label', text: nota }, campo))),
    foot: [h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }), h('div', { class: 'spacer' }), h('button', { class: 'btn', type: 'button', text: 'PONER', onclick: enviar })],
  }));
}

function aDia() {
  const campo = h('input', { class: 'input', type: 'date', min: today() });
  const poner = (dia) => {
    const hacer = () => {
      const tarde = dia ? [...elegidas].filter((id) => { const t = S.byId(id); return t && t.deadline && t.deadline < dia; }).length : 0;
      return aplicar((id) => S.setDay(id, dia), (n) => `${tareas(n)} ${dia ? `para ${dayLong(dia)}` : 'sin día'}.${tarde ? ` Ojo: ${tarde === 1 ? 'una queda' : `${tarde} quedan`} después de su fecha tope.` : ''}`);
    };
    if (dia && dia <= today()) hacer(); else conFirmeza('Mover compromisos', hacer);
  };
  const dias = [['HOY', today()], ['MAÑANA', addDays(today(), 1)], ['LUNES', parseDate('lun')], ['+1 SEMANA', addDays(today(), 7)]];
  preguntar({
    title: `${tareas(elegidas.size)}: ¿qué día?`, campo, leer: () => campo.value, poner, nota: 'O un día concreto',
    opciones: [...dias.map(([l, v]) => [l, v, fmtLong(v)]), ['SIN DÍA', '']],
  });
}

function aDuracion() {
  const campo = h('input', { class: 'input', type: 'number', min: '5', max: '1440', step: '5', inputmode: 'numeric', placeholder: 'minutos' });
  preguntar({
    title: `${tareas(elegidas.size)}: ¿cuánto dura cada una?`, campo, nota: 'O los minutos que sean',
    leer: () => Math.min(24 * 60, Math.max(0, Math.round(Number(campo.value)))),
    poner: (min) => aplicar((id) => S.updateTask(id, { minutes: min || null }), (n) => (min ? `${tareas(n)} de ${min} min.` : `${tareas(n)} sin duración.`)),
    opciones: [['15 MIN', 15], ['25 MIN', 25], ['50 MIN', 50], ['90 MIN', 90], ['SIN DURACIÓN', 0]],
  });
}

const aparcar = () => conFirmeza('Aparcar compromisos', () => aplicar(S.makeSomeday, (n) => `${n === 1 ? '1 aparcada' : `${n} aparcadas`} en algún día.`));
const hechas = () => aplicar(S.complete, (n) => `${plural(n, 'hecha', 'hechas')}.`);

function eliminar() {
  const n = elegidas.size;
  const fuera = () => aplicar(S.remove, () => `${plural(n, 'eliminada', 'eliminadas')}.`);
  if (n === 1) { fuera(); return; }
  confirmSheet({
    title: `Eliminar ${tareas(n)}`, body: 'Desaparecen de todas las listas. Tendrás unos segundos para deshacerlo.',
    confirmText: `ELIMINAR ${n}`, warn: true, hold: true, onConfirm: fuera,
  });
}
