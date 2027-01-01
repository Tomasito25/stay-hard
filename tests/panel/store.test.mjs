import { test } from 'node:test';
import assert from 'node:assert/strict';
import { servidor, espera } from './servidor.mjs';
import * as S from '../../focus/panel/tareas/store.js';
import { today, addDays } from '../../focus/panel/tareas/util.js';

const hoy = today();
const tarea = (id, extra = {}) => ({ id, title: id, status: 'next', projectId: null, dueDate: null, createdAt: `2026-01-0${id.at(-1)}T10:00:00.000Z`, completed: false, ...extra });
const ids = (list) => list.map((t) => t.id);
async function con({ hours, ...data }) {
  if (globalThis.panel) await espera(20); // la cola del ejemplo anterior acaba de guardarse antes de empezar otro
  const s = servidor({ projects: [{ id: 'p', code: 'P01', name: 'PUENTE', status: 'active', createdAt: '2026-01-01T00:00:00.000Z', deadline: addDays(hoy, 3) }], meta: [{ id: 'settings', contexts: ['@casa'], folders: [], habitCategories: [] }], ...data });
  Object.assign(s.hours, hours);
  await S.boot();
  return s;
}

test('los pasos esperan su turno; lo que no tiene orden está siempre a la vista', async () => {
  const s = await con({ tasks: [
    tarea('s3', { projectId: 'p', step: 3 }), tarea('s1', { projectId: 'p', step: 1 }), tarea('s2', { projectId: 'p', step: 2, dueDate: hoy }), tarea('x4', { projectId: 'p' }), tarea('y5'),
  ] });
  assert.equal(S.projectById('p').deadline, addDays(hoy, 3), 'la entrega se conserva');
  assert.deepEqual(ids(S.nextActions()).sort(), ['s1', 'x4', 'y5']);
  assert.deepEqual(ids(S.board().next).sort(), ['s1', 'x4', 'y5']);
  assert.deepEqual(ids(S.todayList()), [], 'un paso con fecha de hoy no adelanta al anterior');
  assert.deepEqual(ids(S.waitingSteps()), ['s2', 's3']);
  assert.deepEqual(S.stepInfo(S.byId('s2')), { n: 2, total: 4 });
  assert.equal(S.stepInfo(S.byId('y5')), null);
  await S.complete('s1');
  assert.deepEqual(ids(S.todayList()), ['s2'], 'al cerrar uno aparece el siguiente');
  assert.deepEqual(S.stepInfo(S.byId('s2')), { n: 2, total: 4 });
  await S.makeSomeday('s2');
  assert.deepEqual(ids(S.waitingSteps()), [], 'un paso aparcado no frena a los de detrás');
  await S.setOneThing('s3');
  assert.deepEqual(ids(S.todayList()), ['s3']);
  await espera();
  assert.equal(s.doc('tasks', 's3').isOneThing, true, 'y queda guardado');
});

test('ordenar un proyecto numera lo abierto, en el orden dado', async () => {
  await con({ tasks: [tarea('a1', { projectId: 'p' }), tarea('b2', { projectId: 'p' }), tarea('c3', { projectId: 'p', status: 'done', completed: true, completedAt: '2026-02-01T10:00:00.000Z' })] });
  assert.equal(S.projectOrdered('p'), false);
  await S.orderSteps('p', ['b2', 'a1']);
  assert.equal(S.projectOrdered('p'), true);
  assert.deepEqual(ids(S.projectSteps('p')), ['c3', 'b2', 'a1'], 'lo hecho, delante');
  assert.deepEqual(ids(S.nextActions()), ['b2']);
  const nuevo = await S.addStep('p', { title: 'Pintar', minutes: 20 });
  assert.deepEqual([nuevo.step, nuevo.minutes, nuevo.projectId], [3, 20, 'p']);
  assert.deepEqual(S.stepInfo(nuevo), { n: 4, total: 4 });
});

test('lo que toca en un proyecto es su paso en curso, no la tarea más antigua', async () => {
  await con({ tasks: [tarea('a1', { projectId: 'p', step: 2 }), tarea('b2', { projectId: 'p', step: 1 }), tarea('c3', { projectId: 'p', step: 3 })] });
  assert.deepEqual([S.projectStatus('p').kind, S.projectStatus('p').task.id], ['now', 'b2']);
  await S.updateTask('b2', { status: 'waiting', waitingFor: 'Marta' });
  assert.deepEqual([S.projectStatus('p').kind, S.projectStatus('p').task.id], ['waiting', 'b2'], 'si el paso en curso espera a alguien, lo de detrás no se adelanta');
});

test('el plan de hoy: lo único primero, luego el orden del plan, luego lo demás', async () => {
  const c = { isCommitment: true, dueDate: hoy };
  await con({
    tasks: [tarea('a1', c), tarea('b2', { ...c, minutes: 50 }), tarea('c3', { ...c, isOneThing: true }), tarea('d4', c)],
    meta: [{ id: 'settings', contexts: [], folders: [], habitCategories: [] }, { id: 'plan', day: hoy, items: [{ id: 'b2', why: 'vence antes' }, { id: 'borrada' }, { id: 'a1' }] }],
  });
  const plan = S.dayPlan();
  assert.deepEqual(plan.map((x) => [x.id, x.minutes, x.guessed, x.why]), [['c3', 30, true, ''], ['b2', 50, false, 'vence antes'], ['a1', 30, true, ''], ['d4', 30, true, '']]);
  await S.savePlan([{ id: 'd4' }, { id: 'a1' }]);
  assert.deepEqual(S.dayPlan().map((x) => x.id), ['c3', 'd4', 'a1', 'b2']);
});

test('el plan de ayer no ordena el de hoy', async () => {
  await con({
    tasks: [tarea('a1', { isCommitment: true, dueDate: hoy }), tarea('b2', { isCommitment: true, dueDate: hoy })],
    meta: [{ id: 'plan', day: addDays(hoy, -1), items: [{ id: 'b2', why: 'de ayer' }] }],
  });
  assert.deepEqual(S.dayPlan().map((x) => [x.id, x.why]), [['a1', ''], ['b2', '']]);
});

test('la duración viaja con la captura, la copia y la repetición', async () => {
  await con({ tasks: [] });
  const t = await S.captureSmart('Repasar 45min');
  assert.deepEqual([t.status, t.minutes], ['inbox', 45], 'una duración sola no decide nada');
  assert.equal((await S.duplicateTask(t.id)).minutes, 45);
  await S.updateTask(t.id, { recurrence: { kind: 'daily' }, minutes: 50 });
  await S.complete(t.id);
  assert.equal(S.state.tasks.filter((x) => !x.completed && x.recurrence)[0].minutes, 50);
});

test('las horas salen de las sesiones de STAY HARD', async () => {
  const s = await con({ tasks: [tarea('a1')] });
  s.hours = { ok: true, tasks: { a1: 3000 }, days: { [hoy]: 5400, [addDays(hoy, -1)]: 600 }, capacity: { avg_s: 10800, days: 5, done_s: 5400, left_s: 5400 } };
  await S.refreshHours();
  assert.deepEqual([S.deepMinutesOn(hoy), S.deepMinutes(addDays(hoy, -1)), S.taskMinutes('a1'), S.minutesLeft()], [90, 100, 50, 90]);
});

test('deshacer devuelve las tareas y el plan como estaban', async () => {
  const s = await con({ tasks: [tarea('a1', { isCommitment: true, dueDate: hoy, minutes: 20 })] });
  const deshacer = await S.undoable(['a1'], async () => { await S.postpone('a1', 'tomorrow'); await S.savePlan([]); });
  assert.deepEqual(S.todayList(), []);
  await deshacer();
  assert.deepEqual([S.byId('a1').dueDate, S.byId('a1').postponeCount, S.byId('a1').isCommitment], [hoy, 0, true]);
  await espera();
  assert.equal(s.doc('tasks', 'a1').dueDate, hoy);
});

test('lo que queda de una tarea descuenta lo que ya llevas de sesión', async () => {
  await con({ tasks: [tarea('a1', { minutes: 50, dueDate: hoy }), tarea('b2', { minutes: 50 }), tarea('c3'), tarea('d4', { minutes: 10 })], hours: { tasks: { a1: 30 * 60, b2: 70 * 60, d4: 20 * 60 } } });
  assert.equal(S.minutesToGo(S.byId('a1')), 20);
  assert.equal(S.minutesToGo(S.byId('b2')), 15, 'si ya te has pasado, un rato más');
  assert.equal(S.minutesToGo(S.byId('d4')), 10);
  assert.equal(S.minutesToGo(S.byId('c3')), 30);
  assert.equal(S.dayPlan()[0].minutes, 20, 'y es lo que cuenta el plan de hoy');
});

test('aceptar el plan de Claude: trae, ordena, estima lo que falta, pasa a mañana, y se deshace entero', async () => {
  await con({ tasks: [
    tarea('a1', { dueDate: hoy, isOneThing: true, isCommitment: true }), tarea('b2', { minutes: 25 }), tarea('c3', { dueDate: hoy }), tarea('d4', { status: 'done', completed: true }),
  ] });
  const antes = JSON.stringify(S.state.tasks);
  const deshacer = await S.applyPlan({ hoy: [{ tarea: 'b2', min: 60, porque: 'Corre prisa.' }, { tarea: 'a1', min: 40, porque: '' }, { tarea: 'd4', min: 5, porque: '' }, { tarea: 'zz', min: 5, porque: '' }], manana: ['c3'] });
  assert.deepEqual(S.dayPlan().map((x) => [x.id, x.minutes, x.why]), [['b2', 25, 'Corre prisa.'], ['a1', 40, '']], 'el orden es el aceptado, y tu duración manda');
  assert.equal(S.byId('c3').dueDate, addDays(hoy, 1));
  assert.equal(S.byId('d4').completed, true, 'lo hecho no resucita');
  await deshacer();
  assert.equal(JSON.stringify(S.state.tasks), antes);
  assert.deepEqual(S.dayPlan().map((x) => x.id), ['a1', 'c3']);
});

test('aceptar pasos: aprovecha los que había sin cambiarles el nombre, crea los nuevos, y se deshace', async () => {
  const s = await con({ tasks: [tarea('a1', { projectId: 'p' }), tarea('b2', { projectId: 'p', status: 'someday' })] });
  const deshacer = await S.applySteps('p', [
    { titulo: 'Medir', min: 20, para: addDays(hoy, 1), tarea: null }, { titulo: 'Otro nombre', min: 15, para: null, tarea: 'b2' },
  ]);
  const pasos = S.projectSteps('p');
  assert.deepEqual(pasos.map((t) => [t.title, t.minutes ?? null, t.step, t.status]), [['Medir', 20, 1, 'scheduled'], ['b2', 15, 2, 'next'], ['a1', null, 3, 'next']], 'lo que no nombra va detrás');
  await deshacer();
  assert.deepEqual(S.projectSteps('p').map((t) => [t.title, t.step ?? null, t.status]), [['a1', null, 'next'], ['b2', null, 'someday']]);
  await espera();
  assert.equal(s.doc('tasks', pasos[0].id), null, 'el paso creado desaparece también del disco');
});

test('deshacer devuelve también a quién esperabas y cuándo preguntar', async () => {
  await con({ tasks: [tarea('a1', { status: 'waiting', waitingFor: 'Marta' })], waitings: [{ id: 'w', taskId: 'a1', person: 'Marta', description: 'El libro', reviewDate: addDays(hoy, 2) }] });
  const deshacer = await S.undoable(['a1'], () => S.makeNext('a1'));
  assert.equal(S.waitingByTask('a1'), null);
  await deshacer();
  assert.deepEqual([S.byId('a1').status, S.waitingByTask('a1').description], ['waiting', 'El libro']);
});

test('una tarea con sus campos puestos va directa a su sitio', async () => {
  await con({ tasks: [] });
  const [suelta, manana, espero] = [await S.addTask({ title: 'Pilas', minutes: 10 }), await S.addTask({ title: 'Dentista', dueDate: addDays(hoy, 1), reminder: `${addDays(hoy, 1)}T17:00` }), await S.addTask({ title: 'Diapositivas', projectId: 'p', person: 'Lucía' })];
  assert.deepEqual([suelta.status, suelta.minutes, manana.status, espero.status, espero.waitingFor], ['inbox', 10, 'scheduled', 'waiting', 'Lucía']);
  assert.deepEqual(ids(S.looseTasks()).length, 2, 'sueltas: abiertas y sin proyecto');
});

test('lo que lleva y lo que le queda a un proyecto', async () => {
  await con({ tasks: [
    tarea('a1', { projectId: 'p', minutes: 20, status: 'done', completed: true, completedAt: '2026-02-01T10:00:00.000Z' }), tarea('b2', { projectId: 'p', minutes: 50 }),
    tarea('c3', { projectId: 'p' }), tarea('d4', { projectId: 'p', minutes: 90, status: 'someday' }), tarea('e5', { minutes: 15 }),
  ], hours: { tasks: { a1: 25 * 60, b2: 10 * 60, e5: 600 } } });
  assert.deepEqual(S.projectWork('p'), { total: 4, done: 1, real: 35, left: 70, guessed: 1 });
});

test('deshacer no toca lo que has hecho después', async () => {
  const s = await con({ tasks: [tarea('a1', { status: 'inbox', notes: '' }), tarea('b2')] });
  const deshacer = await S.undoable(['a1'], async () => { await S.updateTask('a1', { projectId: 'p', status: 'next' }); await S.savePlan([{ id: 'a1' }]); });
  await S.updateTask('a1', { notes: 'apuntes de después' });
  await S.complete('a1');
  await S.savePlan([{ id: 'b2' }]);
  await deshacer(); await espera();
  const t = s.doc('tasks', 'a1');
  assert.deepEqual([t.projectId, t.notes, t.completed], [null, 'apuntes de después', true], 'vuelve a estar suelta, y lo tuyo sigue');
  assert.deepEqual(S.state.plan.items.map((x) => x.id), ['b2']);
  const otra = await S.undoable(['b2'], () => S.updateTask('b2', { projectId: 'p' }));
  await S.remove('b2'); await otra();
  assert.equal(S.byId('b2'), null, 'lo que has borrado no resucita');
});

test('deshacer los pasos de Claude deja los que ya has tocado', async () => {
  await con({ tasks: [] });
  const deshacer = await S.applySteps('p', [{ titulo: 'Cimientos', min: 30 }, { titulo: 'Pilares', min: 40 }]);
  const [uno, dos] = S.projectSteps('p');
  await S.updateTask(uno.id, { notes: 'medidas tomadas' });
  await deshacer();
  assert.deepEqual([S.byId(uno.id)?.notes, S.byId(dos.id)], ['medidas tomadas', null]);
});

test('lo de hoy es lo mismo que enseñan los widgets del móvil', async () => {
  const { readFileSync } = await import('node:fs');
  const texto = readFileSync(new URL('./hoy.json', import.meta.url), 'utf8').replace(/\{([+-]\d+)\}/g, (_, n) => addDays(hoy, Number(n)));
  const { tasks, projects, meta, spent_s, hoy: esperado } = JSON.parse(texto);
  await con({ tasks, projects, meta, hours: { tasks: spent_s } });
  assert.deepEqual(S.dayPlan().map((x) => [x.id, x.minutes]), esperado);
});

test('lo que se repite nace con su primer día', async () => {
  await con({ tasks: [] });
  const dia = (n) => new Date(`${addDays(hoy, n)}T12:00`).getDay();
  const [diaria, pasado, conAviso] = [await S.captureSmart('Vitaminas *diario'), await S.addTask({ title: 'Basura', recurrence: { kind: 'weekdays', days: [dia(2)] } }), await S.addTask({ title: 'Natación', recurrence: { kind: 'weekdays', days: [dia(2)] }, reminder: `${addDays(hoy, 3)}T18:00` })];
  assert.deepEqual([diaria.dueDate, pasado.dueDate, pasado.status, conAviso.dueDate], [hoy, addDays(hoy, 2), 'scheduled', addDays(hoy, 9)], 'contando desde el día del aviso');
  assert.deepEqual(ids(S.todayList()), [diaria.id]);
});

test('lo mismo a varias a la vez, y deshacerlo de un toque', async () => {
  const s = await con({ tasks: [
    tarea('a1', { recurrence: { kind: 'daily' }, dueDate: hoy }), tarea('b2', { isCommitment: true, isOneThing: true, dueDate: hoy }), tarea('c3', { status: 'waiting', waitingFor: 'Marta' }),
  ], waitings: [{ id: 'w', taskId: 'c3', person: 'Marta', description: 'El libro' }] });
  let dibujos = 0;
  const adios = S.subscribe(() => { dibujos += 1; });
  const antes = JSON.stringify(S.state.tasks);
  const todas = ['a1', 'b2', 'c3', 'no-existe'];
  let deshacer = await S.toMany(todas, S.complete);
  assert.deepEqual([S.state.tasks.length, S.completedToday().length, dibujos], [4, 3, 1], 'la diaria deja la de mañana, y la pantalla se dibuja una vez');
  await deshacer();
  assert.equal(JSON.stringify(S.state.tasks), antes);
  deshacer = await S.toMany(todas, S.remove);
  await espera();
  assert.deepEqual([S.state.tasks.length, S.state.waitings.length, s.doc('tasks', 'a1')], [0, 0, null]);
  await deshacer(); await espera();
  assert.deepEqual([S.state.tasks.length, S.waitingByTask('c3').description, s.doc('tasks', 'c3').waitingFor], [3, 'El libro', 'Marta']);
  deshacer = await S.toMany(todas, S.makeSomeday);
  assert.equal(S.somedayList().length, 3);
  await deshacer();
  assert.deepEqual([S.oneThing().id, S.byId('c3').status, S.waitingByTask('c3').person], ['b2', 'waiting', 'Marta']);
  adios();
});

test('poner día a una tarea desde fuera de su ficha', async () => {
  await con({ tasks: [tarea('a1', { status: 'inbox' }), tarea('b2', { dueDate: hoy, isCommitment: true }), tarea('c3', { status: 'waiting', waitingFor: 'Marta' }), tarea('d4', { status: 'someday' })] });
  const dia = addDays(hoy, 3);
  for (const id of ['a1', 'b2', 'c3', 'd4']) await S.setDay(id, dia);
  assert.deepEqual(S.state.tasks.map((t) => [t.status, t.dueDate, t.postponeCount, t.isCommitment]), [
    ['scheduled', dia, 0, false], ['scheduled', dia, 1, false], ['waiting', dia, 0, false], ['scheduled', dia, 0, false],
  ], 'solo cuenta como aplazada la que ya tenía día');
  await S.setDay('a1', null);
  assert.deepEqual([S.byId('a1').status, S.byId('a1').dueDate], ['next', null]);
});
