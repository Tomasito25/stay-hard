import { test } from 'node:test';
import assert from 'node:assert/strict';
import './servidor.mjs';
import { parseCapture, describe } from '../../focus/panel/tareas/parse.js';

const lee = (raw) => parseCapture(raw, { projects: [{ id: 'p1', code: 'P01', name: 'PUENTE' }], contexts: ['@casa'] });

test('la duración se escribe en la propia línea', () => {
  const casos = {
    'Comprar madera 30min': ['Comprar madera', 30],
    'Comprar madera 30 min': ['Comprar madera', 30],
    '90min Repasar': ['Repasar', 90],
    'Estudiar 1h': ['Estudiar', 60],
    'Estudiar 1h30': ['Estudiar', 90],
    'Estudiar 1h30min': ['Estudiar', 90],
    'Estudiar 2H': ['Estudiar', 120],
  };
  for (const [raw, [title, minutes]] of Object.entries(casos)) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.minutes], [title, minutes], raw);
  }
});

test('lo que no es una duración se queda en el título', () => {
  for (const raw of ['Dentista 17h', 'Comprar 5m de cable', 'Llamar a las 9h', 'Llamar a las 5h', 'Ver 0min', 'Capítulo 30']) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.minutes], [raw, null], raw);
  }
});

test('convive con el proyecto y la fecha, y se dice lo entendido', () => {
  const p = lee('Comprar madera #puente ^viernes 30min');
  assert.deepEqual([p.title, p.projectId, p.minutes, typeof p.deadline], ['Comprar madera', 'p1', 30, 'string']);
  assert.match(describe(p, { projects: [{ id: 'p1', code: 'P01', name: 'PUENTE' }], recurrenceLabel: () => '' }), /30 min/);
});
