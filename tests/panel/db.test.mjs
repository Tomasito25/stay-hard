import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { servidor, espera } from './servidor.mjs';
import * as db from '../../focus/panel/tareas/db.js';

let s; let recargas; let avisos;
beforeEach(async () => {
  s = servidor({ tasks: [{ id: 'a', title: 'A' }, { id: 'b', title: 'B' }] });
  recargas = 0; avisos = [];
  db.listen({ reload: async () => { recargas += 1; await db.load(); }, notice: (kind) => avisos.push(kind) });
  await db.load();
});

test('lo de un mismo gesto viaja en una sola petición', async () => {
  await db.put('tasks', { id: 'a', title: 'A2' });
  await db.putMany('tasks', [{ id: 'c', title: 'C' }]);
  await db.del('tasks', 'b');
  assert.equal(db.pending(), true);
  await espera();
  assert.equal(s.posts.length, 1);
  assert.deepEqual([s.posts[0].base, s.posts[0].puts.length, s.posts[0].dels], [1, 2, [{ store: 'tasks', id: 'b' }]]);
  assert.equal(db.pending(), false);
  await db.put('tasks', { id: 'a', title: 'A3' });
  await espera();
  assert.equal(s.doc('tasks', 'a').title, 'A3', 'el segundo guardado parte de la revisión nueva');
  assert.equal(recargas, 0);
});

test('si el vigilante no responde, no se pierde nada y se reintenta', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const turno = async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); };
  s.caido = true;
  await db.put('tasks', { id: 'a', title: 'primera' });
  t.mock.timers.tick(1); await turno();
  assert.deepEqual(avisos, ['fallo']);
  await db.put('tasks', { id: 'a', title: 'segunda' });
  t.mock.timers.tick(db.RETRY_MS); await turno();
  assert.deepEqual(avisos, ['fallo'], 'se avisa una vez, no en cada intento');
  s.caido = false;
  t.mock.timers.tick(db.RETRY_MS); await turno();
  assert.equal(s.doc('tasks', 'a').title, 'segunda', 'gana lo último que se escribió');
  assert.deepEqual(avisos, ['fallo', 'guardado']);
  assert.equal(db.pending(), false);
});

test('si otra ventana cambió lo mismo, manda lo guardado y se dice', async () => {
  s.otra('tasks', { id: 'a', title: 'de la otra' });
  await db.put('tasks', { id: 'a', title: 'mía' });
  await espera();
  assert.equal(s.doc('tasks', 'a').title, 'de la otra');
  assert.deepEqual([avisos, recargas, db.pending()], [['conflicto'], 1, false]);
  await db.put('tasks', { id: 'a', title: 'mía otra vez' });
  await espera();
  assert.equal(s.doc('tasks', 'a').title, 'mía otra vez', 'después de recargar se puede repetir');
});

test('si otra ventana cambió otra cosa, se recarga sin decir nada', async () => {
  s.otra('tasks', { id: 'b', title: 'de la otra' });
  await db.put('tasks', { id: 'a', title: 'mía' });
  await espera();
  assert.deepEqual([avisos, recargas, s.doc('tasks', 'a').title], [[], 1, 'mía']);
});

test('una recarga no se come lo que aún no se ha guardado', async () => {
  s.caido = false;
  await db.put('tasks', { id: 'a', title: 'sin guardar' });
  await db.del('tasks', 'b');
  const { data } = await db.load();
  assert.deepEqual(data.tasks, [{ id: 'a', title: 'sin guardar' }]);
  await espera();
});

test('lo que el vigilante rechaza no se queda en bucle', async () => {
  globalThis.panel.api = async (m, p, b) => (m === 'POST' ? { ok: false, error: 'tarea sin título' } : s.api(m, p, b));
  await db.put('tasks', { id: 'a', title: '' });
  await espera();
  assert.deepEqual([avisos, recargas, db.pending()], [['tarea sin título'], 1, false]);
});

test('un cambio que choca no se lleva por delante lo demás de la cola', async () => {
  s.otra('tasks', { id: 'a', title: 'de la otra' });
  await db.put('tasks', { id: 'a', title: 'mía' });
  await db.put('tasks', { id: 'c', title: 'captura' });
  await espera(20);
  assert.deepEqual([s.doc('tasks', 'a').title, s.doc('tasks', 'c')?.title, avisos], ['de la otra', 'captura', ['conflicto']]);
});

test('dos ventanas que cambian cosas distintas de la misma tarea: quedan las dos', async () => {
  s.otra('tasks', { id: 'a', title: 'A', status: 'next' });
  await db.put('tasks', { id: 'a', title: 'A', notes: 'mis notas' });
  await espera(20);
  assert.deepEqual([s.doc('tasks', 'a'), avisos], [{ id: 'a', title: 'A', status: 'next', notes: 'mis notas' }, []]);
});

test('lo que esperaba turno mientras se releía tampoco pisa a la otra ventana', async () => {
  const real = s.api; let primera = true;
  globalThis.panel.api = async (m, p, b) => {
    const r = await real(m, p, b);
    if (m === 'POST' && primera) { primera = false; await db.put('tasks', { id: 'b', title: 'B', notes: 'mías' }); }
    return r;
  };
  s.otra('tasks', { id: 'b', title: 'B de la otra' });
  await db.put('tasks', { id: 'a', title: 'A2' });
  await espera(20);
  assert.deepEqual([s.doc('tasks', 'a').title, s.doc('tasks', 'b')], ['A2', { id: 'b', title: 'B de la otra', notes: 'mías' }]);
});

test('si el guardado entró pero la respuesta se perdió, lo que escribiste después no choca contigo', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const turno = async () => { for (let i = 0; i < 40; i += 1) await Promise.resolve(); };
  const real = s.api; let perdida = true;
  globalThis.panel.api = async (m, p, b) => {
    const r = await real(m, p, b);
    if (m === 'POST' && perdida) { perdida = false; throw new Error('el vigilante no responde'); }
    return r;
  };
  await db.put('tasks', { id: 'a', title: 'primera' });
  t.mock.timers.tick(1); await turno();
  await db.put('tasks', { id: 'a', title: 'primera y segunda' });
  t.mock.timers.tick(db.RETRY_MS); await turno(); t.mock.timers.tick(1); await turno();
  assert.deepEqual([s.doc('tasks', 'a').title, avisos], ['primera y segunda', ['fallo', 'guardado']]);
});

test('saved() dice la verdad: sí cuando está guardado, no mientras falle', async () => {
  assert.equal(await db.saved(), true, 'sin nada pendiente');
  await db.put('tasks', { id: 'a', title: 'A2' });
  assert.equal(await db.saved(), true);
  assert.equal(s.doc('tasks', 'a').title, 'A2');
  s.caido = true;
  await db.put('tasks', { id: 'a', title: 'A3' });
  assert.equal(await db.saved(), false);
  s.caido = false; await espera(db.RETRY_MS + 50);
  assert.equal(await db.saved(), true);
});

test('leer mientras algo va de camino no hace olvidar qué has cambiado tú', async () => {
  const real = s.api; let suelta; const espero = new Promise((ok) => { suelta = ok; }); let primera = true;
  globalThis.panel.api = async (m, p, b) => {
    if (m === 'POST' && primera) { primera = false; await espero; }
    return real(m, p, b);
  };
  await db.put('tasks', { id: 'a', title: 'A', notes: 'mías' });
  await espera();
  s.otra('tasks', { id: 'a', title: 'A de la otra' });
  await db.load(); // justo ahora, con lo mío aún sin contestar
  suelta(); await espera(20);
  assert.deepEqual([s.doc('tasks', 'a'), avisos], [{ id: 'a', title: 'A de la otra', notes: 'mías' }, []]);
});

test('si la página muere sin conexión, lo que faltaba se guarda al volver a abrirla', async () => {
  const disco = new Map();
  globalThis.localStorage = { getItem: (k) => disco.get(k) ?? null, setItem: (k, v) => disco.set(k, v), removeItem: (k) => disco.delete(k) };
  try {
    const abrir = async (vez) => { const otra = await import(`../../focus/panel/tareas/db.js?vez=${vez}`); otra.listen({ reload: () => otra.load(), notice: (kind) => avisos.push(kind) }); await otra.load(); return otra; };
    const movil = await abrir(1);
    globalThis.panel.api = () => new Promise(() => {}); // ni sí ni no: el móvil se queda esperando y la página muere así
    await movil.put('tasks', { id: 'a', title: 'A', notes: 'desde el metro' });
    await movil.put('tasks', { id: 'n', title: 'nueva' });
    await movil.del('tasks', 'b');
    await espera();
    assert.equal(disco.size, 1);
    globalThis.panel.api = s.api;
    s.otra('tasks', { id: 'a', title: 'A del ordenador' }); // mientras tanto, en el ordenador
    const { data } = await (await abrir(2)).load();
    assert.deepEqual(data.tasks.map((t) => t.id).sort(), ['a', 'n'], 'se ve nada más abrir');
    await espera(20);
    assert.deepEqual(s.doc('tasks', 'a'), { id: 'a', title: 'A del ordenador', notes: 'desde el metro' });
    assert.deepEqual([s.doc('tasks', 'n').title, s.doc('tasks', 'b')], ['nueva', null]);
    assert.equal(disco.size, 0, 'y no se vuelve a enviar la próxima vez');
    assert.deepEqual(avisos.filter((a) => a === 'conflicto'), []);
  } finally { delete globalThis.localStorage; }
});
