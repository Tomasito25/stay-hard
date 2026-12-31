/* La página de verdad sobre un DOM de mentira: qué pasa con lo que escribes cuando otra ventana cambia lo mismo. */
import './dom.mjs';
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { servidor, espera } from './servidor.mjs';

const creada = '2026-12-01T10:00:00.000Z';
const nota = (id, notes) => ({ id, title: `Nota ${id}`, status: 'reference', notes, createdAt: creada });
const tarea = (id, extra = {}) => ({ id, title: `Tarea ${id}`, status: 'next', notes: '', createdAt: creada, ...extra });
const s = servidor({
  tasks: [nota('n1', 'viejo'), nota('n2', 'viejo'), nota('n3', 'viejo'), nota('n4', 'viejo'), tarea('t1', { notes: 'corta' }), tarea('t2')],
  projects: [{ id: 'p1', code: 'P01', name: 'Puente', outcome: 'en pie', status: 'active', createdAt: creada }],
  meta: [{ id: 'settings', contexts: [], folders: [], collapsedFolders: [], countdowns: [], habits: [], habitCategories: [] }],
});
let seccion = 'notas'; let caducada = false; const real = s.api;
Object.assign(globalThis.panel, {
  api: async (m, p, b) => {
    if (p.startsWith('/api/claude')) return { ok: true, ready: true, job: null };
    if (caducada) throw new globalThis.panel.SessionExpired();
    return real(m, p, b);
  },
  icon: () => document.createElement('svg'), route: () => ({ tab: seccion, section: seccion, arg: '' }), submenu: () => null,
  renderStrip() {}, renderNow() {}, serverNow: () => Date.now() / 1000, duration: String, hhmm: String, runAction: async () => true,
});
const C = await import('../../focus/panel/tareas/components.js');
const P = await import('../../focus/panel/tareas/views/projects.js');
const S = await import('../../focus/panel/tareas/store.js');
const db = await import('../../focus/panel/tareas/db.js');
await import('../../focus/panel/tareas/app.js');

/** Lo que hace panel.js cada 2 segundos: enterarse de que otra ventana ha guardado algo. */
const sondeo = async () => { panel.state.status = { tasks_rev: s.rev }; document.dispatchEvent(new Event('panel:estado')); await espera(30); };
const otra = (store, id, cambios) => s.otra(store, { ...s.doc(store, id), ...cambios });
const tarjeta = (id) => document.querySelector(`[data-keep-focus="nota-b-${id}"]`);
const escribe = (el, texto) => { el.value = texto; el.dispatchEvent(new Event('input', { bubbles: true })); };
const ficha = () => document.getElementById('overlay');

/** Espera a que algo sea verdad: con el ordenador cargado, los relojes llegan tarde. */
const hasta = async (cond) => { for (let i = 0; i < 500 && !cond(); i += 1) await espera(10); };
/** Lo que tarda en guardarse solo lo que has escrito, y su viaje. */
const autoguardado = async () => { await espera(700); await db.saved(); };

before(() => hasta(() => tarjeta('n1')));
after(() => setTimeout(() => process.exit(), 50)); // la página deja relojes en marcha

test('con el cursor en una anotación sin teclear nada, lo que escribe otra ventana no se pisa', async () => {
  tarjeta('n1').focus();
  otra('tasks', 'n1', { notes: 'viejo y tres párrafos nuevos' });
  await sondeo(); await autoguardado();
  assert.equal(s.doc('tasks', 'n1').notes, 'viejo y tres párrafos nuevos');
  assert.equal(tarjeta('n1').value, 'viejo y tres párrafos nuevos');
  tarjeta('n1').blur();
});

test('lo que tienes a medio escribir sobrevive a que la pantalla se vuelva a dibujar', async () => {
  tarjeta('n2').focus();
  escribe(tarjeta('n2'), 'a medio escr');
  otra('tasks', 'n1', { notes: 'otra cosa' });
  await sondeo();
  assert.equal(tarjeta('n2').value, 'a medio escr');
  await autoguardado();
  assert.equal(s.doc('tasks', 'n2').notes, 'a medio escr');
  otra('tasks', 'n2', { notes: 'a medio escribir en otra' }); // y una vez guardado, vuelve a mandar lo último
  await sondeo(); await autoguardado();
  assert.equal(s.doc('tasks', 'n2').notes, 'a medio escribir en otra');
  tarjeta('n2').blur();
});

test('el reloj de un campo que ya no está no guarda el texto a medias por encima del completo', async () => {
  tarjeta('n1').focus();
  escribe(tarjeta('n1'), 'ab');
  dispatchEvent(new Event('gsd:rerender'));
  escribe(tarjeta('n1'), 'abc'); tarjeta('n1').blur();
  await autoguardado();
  assert.equal(s.doc('tasks', 'n1').notes, 'abc');
});

test('una anotación se puede vaciar desde su ficha', async () => {
  C.openNote('n3');
  escribe(ficha().querySelectorAll('textarea')[1], '');
  await autoguardado();
  C.closeTop(); await autoguardado();
  assert.equal(s.doc('tasks', 'n3').notes, '');
});

test('cerrar una ficha sin tocar nada no guarda el texto que tenía al abrirse', async () => {
  C.openNote('n4'); otra('tasks', 'n4', { notes: 'más largo', title: 'Otro título' }); await sondeo(); C.closeTop(); await db.saved();
  assert.deepEqual([s.doc('tasks', 'n4').notes, s.doc('tasks', 'n4').title], ['más largo', 'Otro título']);
  C.openEditor('t1'); otra('tasks', 't1', { notes: 'corta y diez líneas', title: 'Otra', recurrence: { type: 'days', every: 3 } }); await sondeo(); C.closeTop(); await db.saved();
  assert.deepEqual([s.doc('tasks', 't1').notes, s.doc('tasks', 't1').title, s.doc('tasks', 't1').recurrence], ['corta y diez líneas', 'Otra', { type: 'days', every: 3 }]);
  P.openProjectForm(S.projectById('p1'));
  otra('projects', 'p1', { outcome: 'en pie y pintado', deadline: '2027-02-01' }); await sondeo();
  escribe(ficha().querySelector('input'), 'Puente nuevo'); C.closeTop(); await autoguardado();
  const p = s.doc('projects', 'p1');
  assert.deepEqual([p.name, p.outcome, p.deadline], ['Puente nuevo', 'en pie y pintado', '2027-02-01'], 'solo cambia lo que has cambiado tú');
});

test('no dice «GUARDADO» ni «Guardada» mientras no se está guardando', async () => {
  caducada = true;
  C.openEditor('t2');
  const sello = ficha().querySelector('.saved');
  escribe(ficha().querySelectorAll('textarea')[1], 'un párrafo'); await hasta(() => sello.textContent);
  assert.match(sello.textContent, /SIN GUARDAR/);
  C.closeTop();
  const barra = C.captureBar(); document.body.append(barra);
  barra.querySelector('input').value = 'Comprar pan'; const antes = s.avisos.length; barra.dispatchEvent(new Event('submit')); await hasta(() => s.avisos.length > antes);
  assert.match(s.avisos.at(-1)[1], /sin guardar/i);
  const fijo = s.avisos.find(([tipo]) => tipo === 'error') || [];
  assert.deepEqual([fijo.length, /no cierres/.test(fijo[1])], [2, true], 'el aviso sigue puesto');
  caducada = false; await hasta(() => s.doc('tasks', 't2').notes);
  assert.equal(fijo[2], 'quitado', 'y se quita cuando deja de ser verdad');
  assert.equal(s.doc('tasks', 't2').notes, 'un párrafo', 'al volver, se guarda solo');
  C.openEditor('t2'); escribe(ficha().querySelectorAll('textarea')[1], 'dos párrafos'); await hasta(() => ficha().querySelector('.saved').textContent);
  assert.equal(ficha().querySelector('.saved').textContent, 'GUARDADO');
  C.closeTop();
});

test('la charla manda solo lo último, por larga que sea', async () => {
  const claude = await import('../../focus/panel/tareas/claude.js');
  let cuerpo; const antes = panel.api;
  panel.api = async (m, p, b) => { if (m === 'POST' && p === '/api/claude/start') { cuerpo = b; return { ok: true, id: 'x' }; } return antes(m, p, b); };
  for (let i = 0; i < 200; i += 1) await claude.ask(`pregunta ${i} ${'x'.repeat(400)}`);
  panel.api = antes;
  assert.ok(JSON.stringify(cuerpo).length < 64 * 1024, `${JSON.stringify(cuerpo).length} bytes`);
  assert.match(cuerpo.charla.at(-1).texto, /^pregunta 199/);
  assert.equal(claude.chat().length, 200, 'en pantalla sigue entera');
});
