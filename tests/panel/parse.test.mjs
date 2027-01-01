import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import './servidor.mjs';
import { parseCapture, describe, without } from '../../focus/panel/tareas/parse.js';

// Viernes 1 de enero de 2027, a la una de la tarde.
const a = (hora) => mock.timers.setTime(new Date(2027, 0, 1, hora).getTime());
mock.timers.enable({ apis: ['Date'], now: new Date(2027, 0, 1, 13).getTime() });
const PROYECTOS = [{ id: 'p1', code: 'P01', name: 'PUENTE' }];
const lee = (raw, mas = {}) => parseCapture(raw, { projects: PROYECTOS, contexts: ['@casa'], ...mas });
const dicho = (p) => describe(p, { projects: PROYECTOS }).map((x) => x.label).join(' · ');

test('la duración se escribe en la propia línea', () => {
  const casos = {
    'Comprar madera 30min': ['Comprar madera', 30],
    'Comprar madera 30 min': ['Comprar madera', 30],
    '90min Repasar': ['Repasar', 90],
    'Estudiar 1h': ['Estudiar', 60],
    'Estudiar 1h30': ['Estudiar', 90],
    'Estudiar 1h30min': ['Estudiar', 90],
    'Estudiar 2H': ['Estudiar', 120],
    'Repasar mates 2 horas': ['Repasar mates', 120],
    'Repasar durante hora y media': ['Repasar', 90],
    'Repasar media hora': ['Repasar', 30],
    'Repasar 1 hora y cuarto': ['Repasar', 75],
    '1 hora de inglés': ['Inglés', 60],
    'Ver la película de 2 horas': ['Ver la película de 2 horas', 120],
  };
  for (const [raw, [title, minutes]] of Object.entries(casos)) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.minutes], [title, minutes], raw);
  }
});

test('un día escrito normal es para cuándo', () => {
  const casos = {
    'Estudiar física mañana': ['Estudiar física', '2027-01-02'],
    'Mañana llamar a mamá': ['Llamar a mamá', '2027-01-02'],
    'Comprar pan hoy': ['Comprar pan', '2027-01-01'],
    'Repasar pasado mañana': ['Repasar', '2027-01-03'],
    'Entregar el ensayo el viernes': ['Entregar el ensayo', '2027-01-08'],
    'El viernes, entregar el ensayo': ['Entregar el ensayo', '2027-01-08'],
    'Ir el lunes que viene a la biblioteca': ['Ir a la biblioteca', '2027-01-04'],
    'Ejercicios 3 y 4 para el lunes': ['Ejercicios 3 y 4', '2027-01-04'],
    'Examen (el 15 de enero)': ['Examen', '2027-01-15'],
    'Dentista lunes 18 de enero': ['Dentista', '2027-01-18'],
    'Entregar la memoria para el 20/01': ['Entregar la memoria', '2027-01-20'],
    'Ver el capítulo 3 el 4': ['Ver el capítulo 3', '2027-01-04'],
    'Llamar dentro de 3 días': ['Llamar', '2027-01-04'],
    'Cerrar cuentas a fin de mes': ['Cerrar cuentas', '2027-01-31'],
    'Nochevieja el 31 de diciembre': ['Nochevieja', '2027-12-31'],
    '¿Llamar a Pepe mañana?': ['¿Llamar a Pepe?', '2027-01-02'],
  };
  for (const [raw, [title, dueDate]] of Object.entries(casos)) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.dueDate, p.deadline], [title, dueDate, null], raw);
  }
});

test('antes de un día, o hasta él, es la fecha tope', () => {
  for (const raw of ['Entregar la memoria antes del 20 de enero', 'Entregar la memoria hasta el 20', 'Entregar la memoria, tope el 20/01', 'Fecha tope el 20 de enero: entregar la memoria']) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.dueDate, p.deadline], ['Entregar la memoria', null, '2027-01-20'], raw);
  }
});

test('una hora pone el aviso, y la tarea en su día', () => {
  const casos = {
    'Dentista el 12 de enero a las 17:30': ['Dentista', '2027-01-12T17:30'],
    'Quedar a las 5 y media con Luis': ['Quedar con Luis', '2027-01-01T17:30'],
    'Llamar mañana a las 9h': ['Llamar', '2027-01-02T09:00'],
    'Cena mañana a las 9 de la noche': ['Cena', '2027-01-02T21:00'],
    'Mañana a las 8 gimnasio': ['Gimnasio', '2027-01-02T08:00'],
    'Ver el partido a las 20.30': ['Ver el partido', '2027-01-01T20:30'],
    'Quedar a las diez menos cuarto': ['Quedar', '2027-01-01T21:45'],
    'Llamar a las 12': ['Llamar', '2027-01-02T12:00'], // hoy ya han pasado
  };
  for (const [raw, [title, reminder]] of Object.entries(casos)) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.reminder, p.dueDate], [title, reminder, reminder.slice(0, 10)], raw);
  }
  const clase = lee('Clase de 17:00 a 18:30 el martes');
  assert.deepEqual([clase.title, clase.reminder, clase.minutes], ['Clase', '2027-01-05T17:00', 90]);
});

test('«a las 9» es la próxima: de la noche si la mañana ya ha pasado', () => {
  assert.equal(lee('Cenar hoy a las 9').reminder, '2027-01-01T21:00');
  a(7); assert.equal(lee('Llamar hoy a las 9').reminder, '2027-01-01T09:00');
  a(22); assert.equal(lee('Llamar a las 9').reminder, '2027-01-02T09:00');
  a(13);
});

test('lo que se repite empieza el primer día que toca', () => {
  const casos = {
    'Gimnasio todos los lunes y miércoles a las 18:00': ['Gimnasio', { kind: 'weekdays', days: [1, 3] }, '2027-01-04', '2027-01-04T18:00'],
    'Repasar de lunes a viernes': ['Repasar', { kind: 'weekdays', days: [1, 2, 3, 4, 5] }, '2027-01-01', null],
    'Regar las plantas cada 3 días': ['Regar las plantas', { kind: 'interval', n: 3 }, '2027-01-01', null],
    'Tomar la pastilla cada noche a las 22:00': ['Tomar la pastilla cada noche', { kind: 'daily' }, '2027-01-01', '2027-01-01T22:00'],
    'Medir cada día a las 9': ['Medir', { kind: 'daily' }, '2027-01-02', '2027-01-02T09:00'],
    'Pagar el alquiler el 5 de cada mes': ['Pagar el alquiler', { kind: 'monthly', day: 5 }, '2027-01-05', null],
    'Cada día 20 minutos de piano': ['Piano', { kind: 'daily' }, '2027-01-01', null],
  };
  for (const [raw, [title, recurrence, dueDate, reminder]] of Object.entries(casos)) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.recurrence, p.dueDate, p.reminder], [title, recurrence, dueDate, reminder], raw);
  }
});

test('ante la duda, se queda en el título', () => {
  for (const raw of [
    'Dentista 17h', 'Comprar 5m de cable', 'Ver 0min', 'Capítulo 30', 'Mañana', 'Hoy',
    'Preparar la clase del lunes', 'Leer el periódico de hoy', 'Plan de mañana', 'Estudiar para el examen del 15 de enero',
    'Invitar a las 3 chicas', 'Leer de la página 10 a 20', 'Hacer los ejercicios 12/15', 'Comprar tornillos 3/4', 'Ver el Madrid 2-1 Barça',
    'Limpiar el lunes y el martes', 'Trabajar hoy y mañana', 'Vacaciones del lunes al viernes', 'Estudiar 2 o 3 horas', 'Llamar en 2 horas',
    'Comprar billetes para el 3 de febrero de 2026', 'Celebrar el 30 de febrero', 'Examen martes 11', 'Leer el 12 de la lista',
    'Comprar entradas para Viernes Santo', 'Leer «Hoy caviar, mañana sardinas»', 'Hacer la cena para 2', 'Estudiar tema 12',
  ]) {
    const p = lee(raw);
    assert.deepEqual([p.title, p.dueDate, p.deadline, p.reminder, p.recurrence, p.minutes], [raw, null, null, null, null, null], raw);
  }
});

test('las marcas mandan sobre lo escrito normal, y conviven', () => {
  const p = lee('Comprar madera #puente ^viernes 30min');
  assert.deepEqual([p.title, p.projectId, p.minutes, p.deadline], ['Comprar madera', 'p1', 30, '2027-01-08']);
  const q = lee('Llamar mañana !lun %9:00 a las 18:00 @casa !!');
  assert.deepEqual([q.title, q.dueDate, q.reminder, q.context, q.isCommitment], ['Llamar mañana a las 18:00', '2027-01-04', '2027-01-04T09:00', '@casa', true]);
  const nota = lee('El wifi cambia el viernes #puente', { natural: false });
  assert.deepEqual([nota.title, nota.dueDate, nota.projectId], ['El wifi cambia el viernes', null, 'p1']);
});

test('se dice lo entendido, y quitarlo lo devuelve al título', () => {
  const raw = 'Dentista el 12 de enero a las 17:30 2 horas #puente';
  const p = lee(raw);
  assert.equal(dicho(p), 'para el martes 12 · aviso a las 17:30 · 2 h · en PUENTE');
  assert.equal(dicho(lee('Gimnasio los lunes a las 18:00')), 'lun, desde el lunes 4 · aviso a las 18:00');

  const [dia, , , proyecto] = describe(p, { projects: PROYECTOS });
  const sinDia = lee(raw, { ignore: new Set([dia.found.phrase]) });
  assert.deepEqual([sinDia.title, sinDia.reminder, sinDia.minutes], ['Dentista el 12 de enero', '2027-01-01T17:30', 120]);
  assert.equal(without(p, proyecto.found), 'Dentista el 12 de enero a las 17:30 2 horas');
});

test('en la columna de un día, es para ese día salvo que se diga otro', () => {
  const en = (raw) => lee(raw, { day: '2027-01-06' });
  assert.deepEqual([en('Dentista a las 17:30').dueDate, en('Dentista a las 17:30').reminder], ['2027-01-06', '2027-01-06T17:30']);
  assert.equal(en('Dentista el viernes').dueDate, '2027-01-08');
  assert.equal(en('Gimnasio los lunes').dueDate, '2027-01-11');
});
