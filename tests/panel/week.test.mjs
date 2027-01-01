import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import { servidor } from './servidor.mjs';
import * as S from '../../focus/panel/tareas/store.js';
import { firstRoom, dueSoon, tooMuch, waitsForDay, weekToSpread } from '../../focus/panel/tareas/week.js';
import { spread } from '../../focus/panel/tareas/plan.js';

// Viernes 1 de enero de 2027, a las diez. Una hora de media al día y media por delante hoy.
mock.timers.enable({ apis: ['Date'], now: new Date(2027, 0, 1, 10).getTime() });
const dia = (n) => `2027-01-${String(n).padStart(2, '0')}`;
const tarea = (id, extra = {}) => ({ id, title: id, status: 'next', projectId: null, dueDate: null, createdAt: `2026-12-0${id.at(-1)}T10:00:00.000Z`, completed: false, ...extra });
const proyecto = (id, extra) => ({ id, code: 'P01', name: id, status: 'active', createdAt: '2026-01-01T00:00:00.000Z', ...extra });
async function con(tasks, projects = []) {
  const s = servidor({ tasks, projects, meta: [{ id: 'settings', contexts: [], folders: [], habitCategories: [] }] });
  s.hours.capacity = { avg_s: 3600, days: 9, done_s: 1800, left_s: 1800 };
  await S.boot();
}
const reparto = () => { const { items, days } = weekToSpread(); return Object.fromEntries(spread(items, days)); };

test('espera día lo que no lo tiene o lo dejó pasar, no lo que ya es de hoy', async () => {
  await con([
    tarea('sin1'), tarea('pasada2', { dueDate: '2026-12-28' }), tarea('tope3', { deadline: dia(5) }),
    tarea('hoy4', { dueDate: dia(1) }), tarea('futura5', { status: 'scheduled', dueDate: dia(3) }), tarea('vence6', { deadline: dia(1) }), tarea('avisa7', { reminder: `${dia(4)}T09:00` }),
    tarea('comprometida8', { dueDate: '2026-12-28', isCommitment: true }), tarea('repite9', { dueDate: '2026-12-28', recurrence: { kind: 'weekdays', days: [1] } }),
    tarea('bandeja1', { status: 'inbox' }), tarea('espera2', { status: 'waiting' }), tarea('aparcada3', { status: 'someday' }),
  ]);
  assert.deepEqual(S.state.tasks.filter(waitsForDay).map((t) => t.id).sort(), ['pasada2', 'sin1', 'tope3']);
  assert.deepEqual(dueSoon().map((t) => t.id), ['tope3']);
});

test('cada día cuenta con lo que ya tiene, también lo que se repite', async () => {
  await con([
    tarea('fija1', { status: 'scheduled', dueDate: dia(2), minutes: 20 }), tarea('hoy2', { dueDate: dia(1), minutes: 10 }), tarea('tarde3', { dueDate: '2026-12-30', minutes: 45 }),
    tarea('diaria4', { dueDate: dia(2), status: 'scheduled', minutes: 15, recurrence: { kind: 'interval', n: 2 } }),
  ]);
  assert.deepEqual(weekToSpread().days.map((d) => [d.date, d.size, d.busy, d.room]), [
    [dia(1), 30, 10, 20], [dia(2), 60, 35, 25], [dia(3), 60, 0, 60], [dia(4), 60, 15, 45], [dia(5), 60, 0, 60], [dia(6), 60, 15, 45], [dia(7), 60, 0, 60],
  ]);
});

test('un día está lleno por sus horas, no por cuántas tareas tiene', async () => {
  await con([1, 2, 3, 4, 5, 6].map((n) => tarea(`corta${n}`, { dueDate: dia(3), status: 'scheduled', minutes: 10 })));
  assert.equal(tooMuch(dia(3), S.state.tasks), false, 'seis de diez minutos caben en una hora');
  assert.equal(tooMuch(dia(1), S.state.tasks), true, 'hoy solo queda media');
  assert.equal(tooMuch('2026-12-31', S.state.tasks), false);
  S.byId('corta1').minutes = 20;
  assert.equal(tooMuch(dia(3), S.state.tasks), true);
});

test('va antes lo que antes se entrega, y los pasos en su orden', async () => {
  await con([
    tarea('libre1'), tarea('tarde2', { dueDate: '2026-12-30' }),
    tarea('a3', { projectId: 'pronto', step: 2 }), tarea('b4', { projectId: 'pronto', step: 1 }), tarea('c5', { projectId: 'pronto', step: 3, deadline: dia(2) }),
    tarea('lejos6', { projectId: 'lejos' }), tarea('acabado7', { projectId: 'pasado' }),
  ], [proyecto('pronto', { deadline: dia(4) }), proyecto('lejos', { deadline: '2027-03-01' }), proyecto('pasado', { deadline: '2026-12-01' })]);
  const { items } = weekToSpread();
  assert.deepEqual(items.slice(0, 3).map((x) => [x.id, x.last]), [['b4', dia(2)], ['a3', dia(2)], ['c5', dia(2)]], 'si un paso vence antes, los de delante también');
  assert.equal(items.find((x) => x.id === 'acabado7').last, null, 'una entrega que ya pasó no pone límite');
  assert.deepEqual(reparto(), { b4: dia(1), a3: dia(2), c5: dia(2), tarde2: dia(3), lejos6: dia(3), libre1: dia(4), acabado7: dia(4) });
});

test('un paso no se pone antes del anterior aunque ese ya tenga su día', async () => {
  await con([tarea('b1', { projectId: 'p', step: 1, status: 'scheduled', dueDate: dia(4) }), tarea('a2', { projectId: 'p', step: 2 })], [proyecto('p', {})]);
  assert.deepEqual(reparto(), { a2: dia(4) });
});

test('lo que no cabe hoy va al primer día con hueco; lo que se entrega hoy se queda', async () => {
  await con([
    tarea('llena1', { status: 'scheduled', dueDate: dia(2), minutes: 60 }), tarea('x2', { dueDate: dia(1) }), tarea('y3', { dueDate: dia(1), deadline: dia(2) }),
    tarea('vence4', { dueDate: dia(1), deadline: dia(1) }), tarea('entrega5', { dueDate: dia(1), projectId: 'p' }),
  ], [proyecto('p', { deadline: dia(1) })]);
  assert.deepEqual(firstRoom(['x2', 'y3', 'vence4', 'entrega5']).sort(), [['x2', dia(3)], ['y3', dia(2)]]);
});
