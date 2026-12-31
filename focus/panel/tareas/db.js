/*
 * Las tareas viven en el vigilante. Aquí solo hay una cola: lo que cambias se ve al momento y se
 * guarda por detrás, todo lo de un mismo gesto en una sola petición (o entra todo o no entra nada).
 *
 * Los documentos sin enviar son el propio objeto del estado: al enviar viaja su última versión.
 *
 * Con dos ventanas abiertas, al releer se junta campo a campo: queda lo que cambió la otra y lo que
 * has cambiado tú. Si las dos tocaron el mismo campo manda lo guardado, y se dice.
 */

export const RETRY_MS = 2000;
const MEMO = 'stayhard.sin-guardar';

let rev = 0;
let queue = new Map(); // «almacén/id» → documento, o null si se borra
let sending = new Map();
let known = new Map(); // «almacén/id» → lo último que se sabe guardado, para saber qué has cambiado tú
let unsure = new Map(); // lo que se envió sin llegar a tener respuesta: pudo entrar
let timer = null;
let busy = false;
let failed = false;
let waiting = [];
let recovered = false;
let on = { reload: async () => {}, notice: () => {} };

/** `reload` vuelve a leerlo todo; `notice` recibe 'fallo', 'guardado', 'conflicto' o el error del vigilante. */
export function listen(handlers) { on = { ...on, ...handlers }; }

export const version = () => rev;
export const pending = () => busy || queue.size > 0;

const split = (key) => { const i = key.indexOf('/'); return [key.slice(0, i), key.slice(i + 1)]; };
const copy = (doc) => JSON.parse(JSON.stringify(doc));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Cuándo se ha guardado lo último: true, o false si no ha podido ser (se sigue intentando). */
export function saved() {
  if (failed || !pending()) return Promise.resolve(!failed);
  return new Promise((ok) => { waiting.push(ok); });
}

function answer(ok) {
  const list = waiting;
  waiting = [];
  for (const f of list) f(ok);
}

/**
 * Lo que falta por guardar, también en el disco del navegador: en el móvil se va la conexión y Android
 * cierra la página sin avisar. Al volver a abrirla se junta y se envía como si nunca se hubiera cerrado.
 */
function remember() {
  const rows = [...new Map([...sending, ...queue])].map(([key, doc]) => [key, doc, known.get(key) || null, ...(unsure.has(key) ? [unsure.get(key)] : [])]);
  try {
    if (rows.length) localStorage.setItem(MEMO, JSON.stringify(rows));
    else localStorage.removeItem(MEMO);
  } catch { /* sin sitio o sin permiso: queda la cola de la página, como siempre */ }
}

function recover() {
  let rows = [];
  try { rows = JSON.parse(localStorage.getItem(MEMO)) || []; } catch { /* nada que recuperar */ }
  for (const [key, doc, base, ...sent] of rows) {
    if (queue.has(key)) continue;
    queue.set(key, doc);
    if (base) known.set(key, base);
    if (sent.length) unsure.set(key, sent[0]);
  }
  if (queue.size) schedule();
}

/** Lo tuyo encima de lo guardado, partiendo de lo que se conocía. `clash`: algo tuyo no ha podido quedar. */
function merge(base, mine, theirs) {
  if (same(theirs, base)) return { doc: mine, clash: false };
  if (!mine || !theirs) return { doc: theirs, clash: !same(mine, theirs) };
  const doc = { ...theirs };
  let clash = false;
  for (const k of new Set([...Object.keys(base || {}), ...Object.keys(mine)])) {
    const was = base ? base[k] : undefined;
    if (same(mine[k], was) || same(mine[k], theirs[k])) continue;
    if (!same(theirs[k], was)) clash = true;
    else if (mine[k] === undefined) delete doc[k];
    else doc[k] = mine[k];
  }
  return { doc, clash };
}

/** Lee todo del vigilante y lo junta con lo que aún no se ha guardado. */
export async function load() {
  const before = rev;
  const r = await globalThis.panel.api('GET', '/api/tasks');
  if (!r.ok) throw new Error(r.error || 'no se han podido leer tus tareas');
  if (rev !== before && r.rev < rev) return load(); // un guardado acabó mientras se leía: esto ya es viejo
  if (!recovered) { recovered = true; recover(); }
  rev = r.rev;
  const now = new Map(Object.entries(r.data).flatMap(([store, docs]) => docs.map((d) => [`${store}/${d.id}`, copy(d)])));
  let clash = false;
  for (const pack of [sending, queue]) { // lo que va de camino se ve tal cual; lo que espera, se junta
    for (const [key, doc] of pack) {
      const theirs = now.get(key) || null;
      const mine = doc && copy(doc);
      const base = unsure.has(key) && same(unsure.get(key), theirs) ? theirs : known.get(key) || null;
      const m = pack === queue ? merge(base, mine, theirs) : { doc: mine };
      clash = clash || !!m.clash;
      if (pack === queue && same(m.doc, theirs)) queue.delete(key); // ya está guardado así
      else if (pack === queue) queue.set(key, m.doc);
      const [store, id] = split(key);
      const rest = r.data[store].filter((d) => d.id !== id);
      r.data[store] = m.doc ? [...rest, copy(m.doc)] : rest;
    }
  }
  for (const key of sending.keys()) now.set(key, known.get(key)); // aún no se sabe si entrará
  known = now;
  unsure = new Map();
  if (clash) on.notice('conflicto');
  return r;
}

function schedule(ms = 0) {
  if (timer === null) timer = setTimeout(() => { timer = null; flush(); }, ms);
}

async function flush() {
  if (busy || !queue.size) return;
  busy = true;
  let wait = 0;
  try { wait = await send(); } finally { busy = false; remember(); }
  if (queue.size) schedule(wait);
  else if (!failed) answer(true);
}

/** Envía lo que hay. Devuelve cuánto esperar antes de enviar lo que quede. */
async function send() {
  [sending, queue] = [queue, new Map()];
  const rows = [...sending].map(([key, doc]) => [...split(key), doc && copy(doc)]);
  const sent = new Map([...sending.keys()].map((key, i) => [key, rows[i][2]]));
  const body = {
    base: rev,
    puts: rows.filter(([, , doc]) => doc).map(([store, , value]) => ({ store, value })),
    dels: rows.filter(([, , doc]) => !doc).map(([store, id]) => ({ store, id })),
  };
  const back = () => { queue = new Map([...sending, ...queue]); sending = new Map(); };
  let r;
  try {
    r = await globalThis.panel.api('POST', '/api/tasks/save', body);
  } catch (error) {
    // Sin respuesta no se sabe si entró: se repite tal cual, que guardar dos veces lo mismo no daña.
    back();
    unsure = new Map([...unsure, ...sent]);
    if (error instanceof globalThis.panel.SessionExpired) globalThis.panel.showExpired();
    if (!failed) { failed = true; on.notice('fallo'); }
    answer(false);
    return RETRY_MS;
  }
  if (r.conflict) { // otra ventana cambió algo de esto: se relee, se junta (en load) y se vuelve a enviar
    back();
    await on.reload();
    return 0;
  }
  sending = new Map();
  if (!r.ok) { // no lo quiere ni lo va a querer: se suelta, para no enseñar algo que no existe
    queue = new Map();
    failed = false;
    answer(false);
    on.notice(r.error || 'no se ha podido guardar');
    await on.reload();
    return 0;
  }
  for (const [key, doc] of sent) { if (doc) known.set(key, doc); else known.delete(key); unsure.delete(key); }
  if (failed) { failed = false; on.notice('guardado'); }
  if (r.stale) await on.reload(); // otra ventana cambió otras cosas: leerlas antes de enviar nada más
  else rev = Math.max(rev, r.rev);
  return 0;
}

function push(store, id, doc) { queue.set(`${store}/${id}`, doc); remember(); schedule(); }

export async function put(store, value) { push(store, value.id, value); }
export async function putMany(store, values) { for (const v of values) push(store, v.id, v); }
export async function del(store, id) { push(store, id, null); }

/** Cambiarlo todo de una vez (importar, recuperar una copia, borrar). El vigilante guarda antes una copia. */
export async function replaceAll(data, reason) {
  if (pending()) throw new Error('Aún se está guardando lo último. Espera un momento y repítelo.');
  const r = await globalThis.panel.api('POST', '/api/tasks/replace', { base: rev, reason, data });
  if (!r.ok) throw new Error(r.error || 'no se ha podido guardar');
  rev = Math.max(rev, r.rev);
}
