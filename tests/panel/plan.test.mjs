import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fit, blocks, minutesText, spread } from '../../focus/panel/tareas/plan.js';

const cosas = (...min) => min.map((minutes, i) => ({ id: `t${i + 1}`, minutes }));

test('cabe lo que cabe, y lo de detrás del corte no se cuela', () => {
  const r = fit(cosas(50, 40, 30, 10), 100);
  assert.deepEqual(r.rows.map((x) => x.fits), [true, true, false, false], 'la de 10 no se salta la cola');
  assert.deepEqual([r.used, r.total, r.over], [90, 130, 2]);
  assert.deepEqual(fit(cosas(50, 50), 100).over, 0, 'justo, cabe');
  assert.deepEqual(fit(cosas(50), 0).rows[0].fits, false);
  assert.deepEqual(fit([], 60), { rows: [], used: 0, total: 0, over: 0 });
});

test('los bloques salen desde ahora, con cinco minutos entre medias, y no pasan de medianoche', () => {
  const ahora = 1000000;
  const { rows } = fit(cosas(50, 30, 60), 80);
  const b = blocks(rows, ahora, ahora + 7200);
  assert.deepEqual(b.list.map((x) => [x.n, x.start - ahora, x.end - ahora, x.fits]), [[1, 0, 3000, true], [2, 3300, 5100, true], [3, 5400, 7200, false]]);
  assert.equal(b.cut - ahora, 5100, 'el corte va al final de lo último que cabe');
  assert.equal(blocks(fit(cosas(30), 60).rows, ahora, ahora + 7200).cut, null, 'si cabe todo no hay corte');
  assert.equal(blocks(fit(cosas(30), 0).rows, ahora, ahora + 7200).cut, ahora, 'si no cabe nada, el corte es ahora');
  assert.equal(blocks(rows, ahora, ahora + 3100).list.length, 1, 'lo que empieza después de medianoche no se dibuja');
});

test('las duraciones se leen como en el resto del panel', () => {
  assert.deepEqual([110, 50, 120, 0, 60].map(minutesText), ['1 h 50 min', '50 min', '2 h', '0 min', '1 h']);
});

test('repartir: el primer día con hueco, sin pasar de la entrega', () => {
  const dias = (...room) => room.map((r, i) => ({ date: `d${i + 1}`, size: 60, room: r }));
  const pon = (items, ds) => { const sitio = spread(items.map((x, i) => ({ id: `t${i + 1}`, minutes: 30, ...x })), ds); return items.map((_, i) => sitio.get(`t${i + 1}`)); };
  assert.deepEqual(pon([{}, {}, {}], dias(30, 60)), ['d1', 'd2', 'd2']);
  assert.deepEqual(pon([{ minutes: 50 }, { minutes: 20 }], dias(30, 60)), ['d2', 'd1'], 'la pequeña aprovecha el hueco que deja la grande');
  assert.deepEqual(pon([{}, {}], dias(30)), ['d1', null], 'sin sitio se queda sin día');
  assert.deepEqual(pon([{ last: 'd2' }], dias(0, 10, 60)), ['d2'], 'si no cabe antes de entregarla, al más libre de los que valen');
  assert.deepEqual(pon([{ last: 'd9' }], dias(0, 10)), [null], 'lo que se entrega más adelante puede esperar');
  assert.deepEqual(pon([{ minutes: 90 }, {}], dias(50, 60, 60)), ['d2', 'd1'], 'lo que no cabe en ningún día entero va a uno vacío');
  assert.deepEqual(pon([{ after: 't2' }, { minutes: 60 }], dias(30, 60, 60)), ['d3', 'd2'], 'un paso no se adelanta al anterior');
  assert.deepEqual(pon([{ after: 't2' }, { minutes: 50 }], dias(30)), [null, null], 'ni se hace si el anterior no tiene día');
  assert.deepEqual(pon([{ from: 'd2' }], dias(60, 60)), ['d2']);
});
