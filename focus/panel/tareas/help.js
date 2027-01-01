/* La ayuda: atajos y la forma de escribir al capturar, con buscador. */

import { add, h } from './util.js';
import { closeTop, openSheet, sheet } from './components.js';

/* ---------------------------------- Ayuda -------------------------------- */

/*
 * El menú de atajos. Agrupado por lo que estás haciendo, no por orden
 * alfabético, con buscador —cuando no recuerdas la tecla recuerdas la palabra—
 * y con los atajos de pantalla pulsables: si estás aquí buscándolo, ve ya.
 */
const ATAJOS = [
  {
    grupo: 'IR A UNA PANTALLA',
    items: [
      ['T', 'Hoy: qué hago ahora', '#/hoy'],
      ['L', 'Claude: tareas desde un texto y preguntas', '#/claude'],
      ['B', 'Tablero', '#/tablero'],
      ['P', 'Proyectos', '#/proyectos'],
      ['H', 'Hábitos: los de hoy y cómo va cada uno', '#/habitos'],
      ['I', 'Bandeja: aclarar lo capturado', '#/inbox'],
      ['W', 'En espera: lo que depende de otros', '#/waiting'],
      ['S', 'Algún día', '#/someday'],
      ['A', 'Anotaciones', '#/notas'],
      ['C', 'Calendario', '#/calendario'],
      ['R', 'Revisión semanal', '#/review'],
    ],
  },
  {
    grupo: 'HACER',
    items: [
      ['N', 'Capturar algo nuevo, sin salir de donde estás'],
      ['F', 'Empezar lo primero de hoy: una sesión que bloquea la distracción'],
      ['O', 'Elegir lo único del día'],
    ],
  },
  {
    grupo: 'EN LAS LISTAS',
    items: [
      ['Flechas', 'Moverse por la lista'],
      ['J K', 'Lo mismo, sin soltar la fila del teclado'],
      ['Espacio', 'Completar la tarea marcada (se puede deshacer)'],
      ['Enter', 'Abrir la ficha de la tarea'],
      ['M', 'Mover de columna la tarjeta con el foco'],
      ['V', 'Elegir varias y cambiarlas a la vez: proyecto, día, duración, hechas… Con Mayús, todo un tramo'],
    ],
  },
  {
    grupo: 'DECIDIR',
    items: [
      ['0 – 6', 'Aclarar la bandeja: hacerla, eliminar, anotar, algún día, delegar, programar, siguiente acción'],
      ['1 – 6', 'Algún día, decidiendo una a una'],
      ['1 – 3', 'Hábitos: el primero, el segundo o el tercero de hoy (marcar, apuntar la cifra o la caída)'],
      ['Esc', 'Salir de lo que estés: capa, aclarado o decisión'],
    ],
  },
  {
    grupo: 'SIN TECLA, PERO ESTÁ AQUÍ',
    items: [
      ['·', 'Posponer: en la fila de la tarea, o en su ficha'],
      ['·', 'Delegar: en la ficha, botón EN ESPERA (pide a quién)'],
      ['·', 'Duplicar una tarea: en su ficha'],
      ['·', 'Convertir en anotación: en la ficha, ES UNA ANOTACIÓN'],
      ['·', 'Fijar una anotación para verla arriba: la chincheta'],
      ['·', 'Cuenta atrás para una fecha: en CALENDARIO, o en la ficha de una tarea'],
      ['·', 'Marcar un hábito: en HOY; un día olvidado, en HÁBITOS o en CALENDARIO'],
      ['·', 'Tipos de hábito: sí/no, cantidad, límite o dejarlo, en su ficha'],
      ['·', 'Ordenar o crear categorías de hábitos: botón CATEGORÍAS en HÁBITOS'],
      ['·', 'Aviso de un hábito: en su ficha, con la hora (solo si aún queda algo por hacer)'],
      ['·', 'Pausar un proyecto: en su tarjeta o en su tablero'],
      ['·', 'Mover un proyecto de carpeta: botón CARPETA de su tarjeta'],
      ['·', 'Cambiar un día en el calendario: arrastrar la tarea'],
      ['·', 'Repartir la semana: en CALENDARIO, un día para cada tarea que no lo tiene, antes lo que antes se entrega'],
      ['·', 'Qué enseñan las tarjetas: en Ajustes, TAREAS'],
      ['·', 'Clasificar una web o una app: en Hoy, «Sin clasificar», verlas una a una y P N D X'],
      ['·', 'Renombrar columnas o poner un tope: botón COLUMNAS'],
    ],
  },
  {
    grupo: 'LA PANTALLA',
    items: [
      ['/', 'Buscar en todo. Lo encontrado también se puede cambiar a la vez'],
      ['Ctrl K', 'Buscar en todo'],
      ['Flechas', 'Calendario: semana o mes anterior y siguiente'],
      ['?', 'Esta ayuda'],
    ],
  },
];

/** La sintaxis de captura, junto a los atajos: se aprende una vez. */
const HABLANDO = [
  ['el viernes', 'para cuándo: hoy · pasado mañana · el lunes que viene · el 12 de enero · en 3 días'],
  ['a las 17:30', 'aviso a esa hora: a las 5 y media · a las 9 de la noche · de 16:00 a 18:00'],
  ['antes del 20', 'fecha tope: antes del viernes · hasta el 15 · tope el 3 de febrero'],
  ['2 horas', 'cuánto dura: media hora · 45 minutos · hora y media'],
  ['los martes', 'se repite: cada día · cada 3 días · de lunes a viernes · el 1 de cada mes'],
];

const SINTAXIS = [
  ['@casa', 'contexto: dónde o con qué puedes hacerlo'],
  ['#P04', 'proyecto, por código o por nombre (#mudanza); lo crea si no existe'],
  ['!mañana', 'cuándo lo haces: hoy · mañana · lun · +3d · 12/09'],
  ['^20/09', 'fecha tope: el día en que deja de servir'],
  ['%18:00', 'aviso: %9 · %mañana-9 · %lun-18:30'],
  ['*lun,jue', 'repetición: diario · 3d · lun,jue · mes-1'],
  ['!!', 'no negociar: compromiso del día'],
  ['30min', 'cuánto dura: 30min · 1h · 1h30'],
];

const EJEMPLOS = [
  'Dentista el 12 de enero a las 17:30',
  'Comprar cajas @calle !mañana 30min',
  'Enviar el borrador #P04 ^20/09 %mañana-9',
  'Sacar la basura *lun,mie,vie',
];

const sinTildes = (x) => String(x).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');

export function openHelp() {
  const lista = h('div', { class: 'help-cols' });
  const sintaxis = h('div', { class: 'help-syntax' });
  const vacio = h('div', { class: 'empty', text: 'Nada con esa palabra. Prueba con: hoy, aviso, proyecto, hábito, anotación.' });
  vacio.hidden = true;

  const pintar = (q = '') => {
    const busca = sinTildes(q.trim());
    const encaja = (k, d) => !busca || sinTildes(`${k} ${d}`).includes(busca);
    lista.textContent = '';
    let hay = 0;

    for (const { grupo, items } of ATAJOS) {
      const filas = items.filter(([k, d]) => encaja(k, d));
      if (!filas.length) continue;
      hay += filas.length;
      add(lista, h('section', { class: 'help-group' },
        h('div', { class: 'help-group-title', text: grupo }),
        filas.map(([k, d, hash]) => {
          const fila = h(hash ? 'button' : 'div', {
            class: `help-row${hash ? ' link' : ''}`,
            type: hash ? 'button' : null,
            title: hash ? 'Ir ahí ahora' : null,
            onclick: hash ? () => { closeTop(); location.hash = hash; } : null,
          }, h('kbd', { text: k }), h('span', { text: d }));
          return fila;
        })));
    }

    const hablando = HABLANDO.filter(([k, d]) => encaja(k, d));
    const marcas = SINTAXIS.filter(([k, d]) => encaja(k, d));
    const tabla = (titulo, filas) => (filas.length ? [h('div', { class: 'help-group-title', text: titulo }),
      h('div', { class: 'help-syntax-grid' }, filas.map(([k, d]) => h('div', { class: 'help-row' }, h('kbd', { text: k }), h('span', { text: d }))))] : null);
    sintaxis.textContent = '';
    if (hablando.length + marcas.length) {
      hay += hablando.length + marcas.length;
      add(sintaxis,
        tabla('ESCRIBIR NORMAL AL CAPTURAR', hablando),
        tabla('O CON MARCAS', marcas),
        !busca
          ? h('div', { class: 'help-examples' }, EJEMPLOS.map((e) => h('code', { text: e })))
          : null,
        !busca
          ? h('div', { class: 'micro', style: 'margin-top:10px', text: 'NO HACE FALTA APRENDÉRSELO: LO ENTENDIDO SALE DEBAJO ANTES DE GUARDAR, Y SE QUITA CON UN TOQUE.' })
          : null);
    }
    vacio.hidden = hay > 0;
  };

  const busca = h('input', {
    class: 'help-search', type: 'search', placeholder: 'Buscar: «posponer», «calendario», «aviso»…',
    autocomplete: 'off', 'data-autofocus': '',
  });
  busca.addEventListener('input', () => pintar(busca.value));
  busca.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && busca.value) { e.stopPropagation(); busca.value = ''; pintar(); }
  });

  pintar();

  openSheet(sheet({
    title: 'Atajos y captura',
    wide: true,
    body: h('div', { class: 'help' },
      busca,
      lista,
      vacio,
      sintaxis,
      h('div', { class: 'help-foot' },
        h('span', { text: 'Con una sesión en marcha, Hoy es solo la sesión: trabajar o terminar.' }),
        h('span', { text: 'La ficha de una tarea se guarda sola; ESC la cierra.' }))),
  }));
}
