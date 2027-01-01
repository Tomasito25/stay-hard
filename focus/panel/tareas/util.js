/* Utilidades minimas: DOM, fechas, friccion, avisos. */

import { saved } from './db.js';

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/*
 * Cada campo recuerda con qué texto se abrió o se guardó, y solo se guarda si la persona lo ha
 * cambiado. Si no, uno abierto hace rato escribiría encima de lo que puso otra ventana.
 */
const abierto = new WeakMap();
export const settle = (el) => { abierto.set(el, el.value); };
export const edited = (el) => el.value !== (abierto.get(el) ?? '');

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    // Por CSSOM: la política de la página no admite atributos style.
    else if (k === 'style') el.style.cssText = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'value') { el.value = v; settle(el); }
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(4)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

/**
 * Monta hijos ignorando null/undefined/false. Element.append() los convertiria
 * en el texto "null"; esto evita esa clase entera de fallo.
 */
export function add(el, ...kids) {
  for (const kid of kids.flat(4)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

/** Un icono de los dibujados en index.html. */
export const icon = (name, cls = 'icon icon-s') => globalThis.panel.icon(name, cls);

export const uid = () =>
  (crypto.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);

export const now = () => new Date().toISOString();

/* --------------------------------- Texto --------------------------------- */

/** Sin mayúsculas ni tildes: como se compara lo que se busca. */
export const plain = (text) => String(text || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');

/** ¿Están todas las palabras de `query` en el texto? En cualquier orden y aunque estén a medias. */
export const hasWords = (text, query) => { const donde = plain(text); return plain(query).split(/\s+/).every((w) => donde.includes(w)); };

/* --------------------------------- Fechas -------------------------------- */

const pad = (n) => String(n).padStart(2, '0');

/** Fecha local en formato YYYY-MM-DD (nunca UTC: el dia del usuario es local). */
export function iso(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
export const today = () => iso();
export function addDays(isoDate, n) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  dt.setDate(dt.getDate() + n);
  return iso(dt);
}
export const tomorrow = () => addDays(today(), 1);
export function parseISO(isoDate) {
  const [y, m, d] = isoDate.split('-').map(Number);
  return new Date(y, m - 1, d);
}
export function daysBetween(a, b) {
  return Math.round((parseISO(b) - parseISO(a)) / 86400000);
}

const MESES = ['enero','febrero','marzo','abril','mayo','junio','julio','agosto','septiembre','octubre','noviembre','diciembre'];
const DIAS = ['domingo','lunes','martes','miércoles','jueves','viernes','sábado'];

export function fmtDate(isoDate) {
  if (!isoDate) return '';
  const d = parseISO(isoDate);
  return `${d.getDate()} ${MESES[d.getMonth()].slice(0, 3)}`;
}
export function fmtLong(isoDate) {
  const d = parseISO(isoDate);
  return `${DIAS[d.getDay()]} ${d.getDate()} de ${MESES[d.getMonth()]}`;
}
export const monthName = (i) => MESES[i];

/** Etiqueta relativa corta: HOY, MAÑANA, +3D, HACE 2D. */
export function relDate(isoDate) {
  if (!isoDate) return '';
  const diff = daysBetween(today(), isoDate);
  if (diff === 0) return 'HOY';
  if (diff === 1) return 'MAÑANA';
  if (diff === -1) return 'AYER';
  if (diff < 0) return `HACE ${-diff}D`;
  if (diff <= 7) return `+${diff}D`;
  return fmtDate(isoDate).toUpperCase();
}

const DIAS_CORTOS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
const CERCANOS = { 0: 'hoy', 1: 'mañana', '-1': 'ayer' };

/** Para leerlo dentro de una frase: «hoy», «mañana», «mar 19» o, si cae lejos, «12 ene». */
export function dayShort(isoDate) {
  const diff = daysBetween(today(), isoDate);
  const d = parseISO(isoDate);
  return CERCANOS[diff] || (Math.abs(diff) < 14 ? `${DIAS_CORTOS[d.getDay()]} ${d.getDate()}` : fmtDate(isoDate));
}

/** «hoy», «el viernes 22» o, si es otro mes, «el viernes 22 de enero». */
export function dayLong(isoDate) {
  const d = parseISO(isoDate);
  const mes = d.getMonth() === new Date().getMonth() ? '' : ` de ${MESES[d.getMonth()]}`;
  return CERCANOS[daysBetween(today(), isoDate)] || `el ${DIAS[d.getDay()]} ${d.getDate()}${mes}`;
}

/** «en 6 días», «hoy», «hace 2 días». */
export function inDays(isoDate) {
  const diff = daysBetween(today(), isoDate);
  return CERCANOS[diff] || (diff > 0 ? `en ${diff} días` : `hace ${-diff} días`);
}

/** Lunes de la semana de una fecha. */
export function weekStart(isoDate = today()) {
  const d = parseISO(isoDate);
  const shift = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - shift);
  return iso(d);
}

/* ------------------------------- Interaccion ------------------------------ */

/** Aviso breve, en la misma pila que los del panel. Con `undo` lleva un botón para deshacer. */
export async function toast(msg, undo = null, ms = 5200) {
  const ok = await saved(); // «Guardada» solo cuando lo está
  globalThis.panel.toast(ok ? msg : `${msg} Aún sin guardar.`, ok ? 'ok' : 'warn', undo ? { label: 'Deshacer', fn: undo } : null, ms);
}

/**
 * Friccion deliberada: la accion solo ocurre si se mantiene pulsado.
 * No es un castigo. Impide que renegociar sea tan barato como un clic.
 */
export function holdToConfirm(btn, onDone, ms = 800) {
  let timer = null;
  btn.classList.add('hold');
  btn.style.setProperty('--hold-ms', `${ms}ms`);

  const stop = () => {
    clearTimeout(timer);
    timer = null;
    btn.classList.remove('holding');
  };
  const begin = (ev) => {
    if (ev.type === 'pointerdown' && ev.button !== 0) return;
    ev.preventDefault();
    if (timer) return;
    btn.classList.add('holding');
    timer = setTimeout(() => { stop(); onDone(); }, ms);
  };

  btn.addEventListener('pointerdown', begin);
  btn.addEventListener('pointerup', stop);
  btn.addEventListener('pointerleave', stop);
  btn.addEventListener('pointercancel', stop);
  btn.addEventListener('keydown', (e) => { if (e.key === ' ' || e.key === 'Enter') begin(e); });
  btn.addEventListener('keyup', stop);
  btn.addEventListener('blur', stop);
  return btn;
}

export const isTyping = (el = document.activeElement) =>
  !!el && (el.matches('input, textarea, select') || el.isContentEditable);

/** Foco inmediato y de nuevo en el siguiente frame: escribir no debe esperar. */
export function focusSoon(el) {
  if (!el) return;
  // data-autofocus="end": el cursor al final, sin seleccionar. En una ficha que ya
  // tiene texto, seleccionarlo todo hacía que la primera tecla lo borrase.
  const alFinal = el.dataset && el.dataset.autofocus === 'end';
  const grab = () => {
    if (!el.isConnected) return;
    el.focus();
    if (alFinal && el.setSelectionRange) {
      const n = (el.value || '').length;
      el.setSelectionRange(n, n);
    } else if (el.select) {
      el.select();
    }
  };
  grab();
  requestAnimationFrame(grab);
}

export function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}
