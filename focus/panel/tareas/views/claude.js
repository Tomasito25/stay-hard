/* La pestaña de Claude: vaciar la cabeza de un tirón, preguntarle, y qué ve y qué gasta. */

import { h, plural, dayShort } from '../util.js';
import * as S from '../store.js';
import * as claude from '../claude.js';
import { minutesText } from '../plan.js';
import { pageHead } from '../components.js';

const MAX_TEXTO = 8000;
const PREGUNTAS = ['Esta tarde solo tengo una hora. ¿Qué hago?', '¿Llego a mis entregas?', '¿Qué tengo parado?'];

export function render() {
  const nota = (titulo, texto) => h('p', {}, h('strong', { text: `${titulo}. ` }), texto);
  return h('div', { class: 'wrap' },
    pageHead('Claude', ['Propone. ', h('strong', { text: 'Nada cambia hasta que aceptas.' })]),
    claude.ready() ? null : h('p', { class: 'notice', role: 'status', text: `${claude.falta()} Lo demás funciona igual.` }),
    h('div', { class: 'pareja pareja-igual' }, sueltalo(), preguntale()),
    h('details', { class: 'plegable' },
      h('summary', { text: 'Qué ve, qué no ve y qué gasta' }),
      nota('Lo que ve', 'Tus tareas, tus proyectos y tus horas de cada día. Y solo cuando pulsas un botón.'),
      nota('Lo que no ve', 'Tus archivos, tus anotaciones y las páginas que visitas. Tampoco puede tocar tus reglas ni tus horarios.'),
      nota('Lo que gasta', 'Va con tu plan Pro. No se paga aparte, pero cada respuesta gasta del límite de uso de tu plan.')));
}

/* ------------------------------ Suéltalo todo ----------------------------- */

function sueltalo() {
  const texto = h('textarea', { id: 'suelto', class: 'textarea', rows: '4', maxlength: String(MAX_TEXTO), dataset: { keepFocus: 'suelto' }, placeholder: 'el jueves a las 5 dentista, comprar pegamento para el puente, preguntar a Lucía si ya tiene sus diapositivas…' });
  const pedir = () => { if (texto.value.trim()) claude.start('texto', { texto: texto.value }); else texto.focus(); };
  const j = claude.job('texto');
  return h('section', { class: 'panel', 'aria-label': 'Suéltalo todo' },
    h('h2', { text: 'Suéltalo todo' }),
    h('label', { class: 'panel-texto', for: 'suelto', text: 'Escribe lo que tengas en la cabeza, sin orden:' }),
    texto,
    h('div', { class: 'botones' }, h('button', { class: 'boton boton-fuerte', type: 'button', text: 'Convertir en tareas', disabled: claude.busy() || !claude.ready(), onclick: pedir })),
    j && j.state === 'listo' ? tareas(j) : claude.status(j, pedir));
}

function tareas(j) {
  const filas = j.result.tareas.map((x, i) => {
    const p = S.projectById(x.proyecto);
    const dia = [x.para ? dayShort(x.para) : '', x.hora].filter(Boolean).join(', ');
    return {
      i, nombre: x.titulo,
      cuerpo: [
        h('span', { class: 'propuesta-que' }, h('strong', { text: x.titulo }), h('span', { class: 'nota', text: [p ? p.name : 'Sin proyecto', x.espera_a ? `esperas a ${x.espera_a}` : ''].filter(Boolean).join(' · ') })),
        h('span', { class: 'propuesta-cuando' }, h('span', { text: dia || 'Sin día' }), x.tope && x.tope !== x.para ? h('span', { text: `tope ${dayShort(x.tope)}` }) : null, x.min ? h('span', { text: minutesText(x.min) }) : null),
      ],
      si: async () => {
        const t = await S.addTask({ title: x.titulo, projectId: p ? p.id : null, dueDate: x.para, deadline: x.tope, reminder: x.para && x.hora ? `${x.para}T${x.hora}` : null, minutes: x.min, person: x.espera_a });
        return () => S.remove(t.id);
      },
    };
  });
  return h('div', { class: 'claude-tareas' },
    h('h3', { class: 'horas-titulo', text: filas.length ? `Claude propone ${plural(filas.length, 'tarea', 'tareas')}` : 'No he visto ninguna tarea en ese texto' }),
    claude.proposal(j, filas, { verbo: 'Añadir', hecho: 'Añadida', dejado: 'Descartada' }));
}

/* -------------------------------- Pregúntale ------------------------------ */

function preguntale() {
  const charla = claude.chat();
  const j = claude.job('pregunta');
  const campo = h('input', { class: 'input', type: 'text', id: 'pregunta', maxlength: '2000', autocomplete: 'off', placeholder: '¿Qué hago primero?', dataset: { keepFocus: 'pregunta' } });
  const enviar = (e) => {
    e.preventDefault();
    const texto = campo.value.trim();
    if (!texto || claude.busy()) { campo.focus(); return; }
    campo.value = '';
    claude.ask(texto);
  };
  const ultima = charla.length && charla.at(-1).quien === 'tu' ? charla.at(-1).texto : null;
  const repetir = () => claude.start('pregunta', { charla });

  return h('section', { class: 'panel panel-charla', 'aria-label': 'Pregúntale' },
    h('div', { class: 'carta-cabeza' }, h('h2', { text: 'Pregúntale' }), charla.length ? h('button', { class: 'enlace', type: 'button', text: 'Empezar de cero', onclick: claude.clearChat }) : null),
    h('div', { class: 'charla', 'aria-live': 'polite' },
      charla.map((m) => h('div', { class: m.quien === 'tu' ? 'globo globo-tu' : 'globo' }, h('p', { class: 'globo-quien', text: m.quien === 'tu' ? 'Tú' : 'Claude' }), h('p', { text: m.texto }))),
      j && j.state !== 'listo' ? claude.status(j, repetir) : null,
      !j && ultima && !claude.busy() ? h('div', { class: 'claude-estado' }, h('p', { text: 'Esa se quedó sin contestar.' }), h('button', { class: 'mini', type: 'button', text: 'Preguntar otra vez', onclick: repetir })) : null,
      j && j.state === 'listo' && j.result.cambio ? cambio(j.result.cambio) : null),
    h('div', { class: 'charla-pie' },
      h('form', { class: 'linea', onsubmit: enviar },
        h('label', { for: 'pregunta', text: 'Tu pregunta' }),
        h('div', { class: 'linea-fila' }, campo, h('button', { class: 'mini', type: 'submit', text: 'Preguntar', disabled: claude.busy() || !claude.ready() }))),
      h('div', { class: 'charla-ideas' }, PREGUNTAS.filter((q) => !charla.some((m) => m.texto === q)).map((q) => h('button', {
        class: 'mini mini-frase', type: 'button', text: q, disabled: claude.busy() || !claude.ready(), onclick: () => claude.ask(q),
      })))));
}

/** El plan de hoy que propone la respuesta, para aceptarlo o dejarlo como está. */
function cambio({ hoy, manana }) {
  const nombre = (id) => (S.byId(id) || {}).title;
  const dentro = hoy.map(nombre).filter(Boolean);
  const fuera = manana.map(nombre).filter(Boolean);
  if (!dentro.length) return null;
  const aplicar = async () => {
    const deshacer = await S.applyPlan({ hoy: hoy.map((tarea) => ({ tarea, min: null, porque: '' })), manana });
    claude.close();
    globalThis.panel.toast(`Plan de hoy cambiado: ${dentro.length === 1 ? `queda «${dentro[0]}»` : `quedan ${dentro.length} tareas`}${fuera.length ? ' y lo demás pasa a mañana' : ''}.`, 'ok', { label: 'Deshacer', fn: deshacer }, 9000);
  };
  return h('div', { class: 'propuesta-caja' },
    h('h3', { class: 'rotulo', text: 'Tu plan quedaría así' }),
    h('ol', {}, dentro.map((n) => h('li', { text: n }))),
    fuera.length ? h('p', { class: 'nota', text: `A mañana: ${fuera.join(', ')}.` }) : null,
    h('div', { class: 'botones' },
      h('button', { class: 'boton boton-fuerte', type: 'button', text: 'Cambiar el plan así', onclick: aplicar }),
      h('button', { class: 'boton boton-gris', type: 'button', text: 'Dejarlo como está', onclick: claude.close })));
}
