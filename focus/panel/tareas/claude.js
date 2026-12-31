/*
 * Lo que se le pide a Claude y lo que contesta. Aquí no cambia ninguna tarea: propone, y lo aplica
 * quien acepta. Quien piensa es el vigilante, así que cerrar el panel no lo pierde; lo que ya le has
 * contestado se recuerda en este navegador, para que recargar no lo aplique dos veces.
 */

import { h, plural } from './util.js';
import * as S from './store.js';

const MEMO = 'stayhard-claude';
const CADA_MS = 1000;
/** Dónde se ve cada respuesta y cómo se avisa si estás en otra parte. */
const SITIO = {
  texto: ['claude', 'Claude ya tiene tus tareas.'],
  pregunta: ['claude', 'Claude te ha contestado.'],
  plan: ['hoy', 'Claude ya tiene tu plan de hoy.'],
  sueltas: ['proyectos', 'Claude ya tiene sitio para las tareas sueltas.'],
  pasos: ['proyectos', 'Claude ya tiene los pasos.'],
};

let estado = { ready: true, job: null };
/** Por qué no está, si no está. */
export const falta = () => (globalThis.panel.state.status?.alone ? 'Claude piensa en el ordenador, y ahora no lo tienes a mano.' : 'No encuentro Claude Code en este ordenador.');
let reloj = null;
const vueltas = new Map(); // cómo deshacer lo aceptado, mientras no se recargue

const memo = () => { try { return JSON.parse(localStorage.getItem(MEMO)) || {}; } catch { return {}; } };
const recordar = (cambios) => localStorage.setItem(MEMO, JSON.stringify({ ...memo(), ...cambios }));
const redibujar = () => dispatchEvent(new CustomEvent('gsd:rerender'));

/* --------------------------------- Preguntar ------------------------------ */

export const ready = () => estado.ready;
export const busy = () => !!estado.job && estado.job.state === 'pensando';

/** Lo último que se le ha pedido de ese tipo, si sigue sin contestar. */
export function job(kind) {
  const j = estado.job;
  if (!j || j.kind !== kind || j.state === 'cancelado') return null;
  return memo().id === j.id && memo().cerrado ? null : j;
}

export async function refresh() {
  clearTimeout(reloj);
  const antes = estado;
  try {
    const { ready: hay, job: j } = await globalThis.panel.api('GET', '/api/claude');
    estado = { ready: hay, job: j };
  } catch { /* el vigilante no responde: eso ya se dice arriba, y si había algo en marcha se vuelve a mirar */ }
  if (busy()) reloj = setTimeout(refresh, CADA_MS);

  const j = estado.job;
  const charla = memo().charla || [];
  if (j && j.kind === 'pregunta' && j.state === 'listo' && charla.length && charla.at(-1).quien === 'tu') {
    recordar({ charla: [...charla, { quien: 'claude', texto: j.result.respuesta }] });
  }
  const cambia = estado.ready !== antes.ready || (j && j.id) !== (antes.job && antes.job.id) || (j && j.state) !== (antes.job && antes.job.state);
  if (!cambia) return;
  if (j && j.state === 'listo' && antes.job && antes.job.state === 'pensando') {
    const [seccion, texto] = SITIO[j.kind];
    if (globalThis.panel.route().section !== seccion) {
      const ir = j.kind === 'pasos' ? `#proyectos/${j.params.proyecto}` : `#${seccion}`;
      globalThis.panel.toast(texto, 'ok', { label: 'Ver', fn: () => { location.hash = ir; } }, 12000);
    }
  }
  redibujar();
}

export async function start(kind, params = {}) {
  let r;
  try {
    r = await globalThis.panel.api('POST', '/api/claude/start', { kind, hoy: S.dayPlan().map((x) => x.id), ...params });
  } catch (error) {
    if (error instanceof globalThis.panel.SessionExpired) globalThis.panel.showExpired();
    else globalThis.panel.toast(`No le ha llegado a Claude: ${error.message}.`, 'error');
    return false;
  }
  if (!r.ok) { globalThis.panel.toast(r.error, 'error'); return false; }
  recordar({ id: r.id, cerrado: false, dicho: {} });
  await refresh();
  return true;
}

export async function cancel() {
  await globalThis.panel.api('POST', '/api/claude/cancel').catch(() => {});
  await refresh();
}

/** Lo que propuso ya está contestado: no vuelve a salir. */
export function close() {
  recordar({ id: estado.job && estado.job.id, cerrado: true });
  redibujar();
}

/* ------------------------------- Conversación ----------------------------- */

export const chat = () => memo().charla || [];

export async function ask(texto) {
  const antes = chat();
  recordar({ charla: [...antes, { quien: 'tu', texto }] });
  // Las 8 últimas, que son las que lee el vigilante: la charla entera acabaría sin caber en la petición.
  if (!await start('pregunta', { charla: chat().slice(-8) })) recordar({ charla: antes });
  redibujar();
}

export function clearChat() {
  recordar({ charla: [] });
  if (job('pregunta')) close();
  redibujar();
}

/* ---------------------------------- Piezas -------------------------------- */

/** Un botón que le pide algo. Apagado mientras piensa: contesta de una en una. */
export function askButton(text, kind, params = () => ({}), cls = 'boton') {
  return h('button', {
    class: cls, type: 'button', text, disabled: busy() || !ready(),
    title: !ready() ? falta() : busy() ? 'Claude está con otra cosa' : null,
    onclick: () => start(kind, params()),
  });
}

/** «Está pensando», con su botón de parar; o qué ha fallado, con el de repetir. */
export function status(j, otraVez) {
  if (!j || j.state === 'listo') return null;
  const boton = (text, onclick) => h('button', { class: 'mini', type: 'button', text, onclick });
  return j.state === 'error'
    ? h('div', { class: 'claude-estado', role: 'alert' }, h('p', { text: j.error }), boton('Otra vez', otraVez), boton('Dejarlo', close))
    : h('div', { class: 'claude-estado claude-piensa', role: 'status' }, h('p', { text: 'Claude está pensando. Suele tardar entre 10 y 20 segundos.' }), boton('Cancelar', cancel));
}

/** Si ya se dijo que sí o que no a esa fila. */
export const answered = (j, i) => memo().id === j.id && Boolean((memo().dicho || {})[i]);

/**
 * Una propuesta, fila a fila, cada una con su Sí y su No.
 * Fila: { i, nombre, cuerpo: [nodos], si: async () => deshacer }. `i` es su puesto en la respuesta.
 */
export function proposal(j, filas, { verbo = 'Aceptar', hecho = 'Aceptada', dejado = 'Se queda como está' } = {}) {
  const dicho = memo().id === j.id ? memo().dicho || {} : {};
  const clave = (f) => `${j.id}:${f.i}`;
  const decir = (f, valor) => { const d = { ...(memo().dicho || {}) }; if (valor) d[f.i] = valor; else delete d[f.i]; recordar({ id: j.id, dicho: d }); };

  const aceptar = async (f) => {
    if ((memo().dicho || {})[f.i]) return; // un doble clic no la aplica dos veces
    decir(f, 'si');
    vueltas.set(clave(f), await f.si());
    redibujar();
  };
  const deshacer = async (f) => {
    const volver = vueltas.get(clave(f));
    vueltas.delete(clave(f));
    decir(f, null);
    if (volver) await volver();
    redibujar();
  };
  const pendientes = filas.filter((f) => !dicho[f.i]);

  return h('div', { class: 'propuesta' },
    filas.map((f) => h('div', { class: 'propuesta-fila' },
      f.cuerpo,
      dicho[f.i]
        ? h('span', { class: 'propuesta-dicho' },
          h('strong', { text: dicho[f.i] === 'si' ? hecho : dejado }),
          dicho[f.i] === 'no' || vueltas.has(clave(f)) ? h('button', { class: 'mini', type: 'button', 'aria-label': `Deshacer: ${f.nombre}`, text: 'Deshacer', onclick: () => deshacer(f) }) : null)
        : h('span', { class: 'propuesta-dicho' },
          h('button', { class: 'mini', type: 'button', 'aria-label': `${verbo}: ${f.nombre}`, text: 'Sí', onclick: () => aceptar(f) }),
          h('button', { class: 'mini', type: 'button', 'aria-label': `Descartar: ${f.nombre}`, text: 'No', onclick: () => { decir(f, 'no'); redibujar(); } })))),
    h('div', { class: 'botones' },
      pendientes.length
        ? h('button', {
          class: 'boton boton-fuerte', type: 'button',
          text: pendientes.length === 1 ? `${verbo} la que queda` : `${verbo} las ${pendientes.length}`,
          onclick: async () => { for (const f of pendientes) await aceptar(f); },
        })
        : null,
      h('button', { class: 'boton boton-gris', type: 'button', text: pendientes.length ? 'Descartar el resto' : 'Cerrar', onclick: close }),
      pendientes.length ? h('span', { class: 'nota', text: `${plural(pendientes.length, 'propuesta', 'propuestas')} sin contestar. Nada cambia hasta que aceptas.` }) : null));
}
