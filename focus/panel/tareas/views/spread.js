/*
 * Repartir la semana: propone un día para cada tarea que no lo tiene. Antes lo que antes se entrega, sin pasar de lo
 * que rindes al día. Se ve, se cambia y solo se guarda al aceptar. Las cuentas están en week.js y plan.js.
 */

import { add, h, toast, plural, today, daysBetween, dayLong, dayShort, fmtLong } from '../util.js';
import * as S from '../store.js';
import { closeTop, openSheet, sheet } from '../components.js';
import { minutesText, spread } from '../plan.js';
import { waitsForDay, weekToSpread } from '../week.js';

const A_LA_VISTA = 8; // de las que se quedan sin día

export function openSpread() {
  const { items, days } = weekToSpread();
  if (!items.length) { toast('Todo lo que tienes pendiente ya tiene su día.'); return; }
  const urge = items.filter((x) => x.last || x.late);
  let todas = !urge.length; // sin entregas a la vista se reparte lo que haya
  let desplegado = false;
  let sitio = new Map();
  const mano = new Map(); // lo que la persona ha puesto donde quería: al recalcular no se mueve

  const entran = () => (todas ? items : urge);
  const repartir = () => {
    const libres = days.map((d) => ({ ...d, room: d.room - items.reduce((n, x) => n + (mano.get(x.id) === d.date ? x.minutes : 0), 0) }));
    sitio = new Map([...spread(entran().filter((x) => !mano.has(x.id)), libres), ...mano]);
  };
  const puestas = () => entran().filter((x) => sitio.get(x.id));

  const cuerpo = h('div', { class: 'reparto' });
  const aceptar = h('button', { class: 'btn btn-primary', type: 'button', onclick: () => guardar() });

  /** Por qué va donde va: hasta cuándo vale, o desde cuándo se arrastra. */
  const motivo = ({ task: t, last, late }) => [
    (S.projectById(t.projectId) || { name: 'Sin proyecto' }).name,
    last ? `${last === t.deadline ? 'vence' : 'se entrega'} ${dayLong(last)}` : null,
    late ? `era para ${dayLong(t.dueDate)}` : null,
  ].filter(Boolean).join(' · ');

  const fila = (x) => {
    const dia = sitio.get(x.id) || '';
    const elegir = h('select', {
      class: 'select', 'aria-label': `Día para ${x.task.title}`, dataset: { tarea: x.id },
      onchange: () => { mano.set(x.id, elegir.value || null); sitio.set(x.id, elegir.value || null); pintar(); cuerpo.querySelector(`[data-tarea="${CSS.escape(x.id)}"]`)?.focus(); },
    }, days.map((d) => h('option', { value: d.date, text: dayShort(d.date), selected: d.date === dia })),
    h('option', { value: '', text: x.late ? 'como está' : 'sin día', selected: !dia }));
    return h('li', { class: 'reparto-fila' },
      h('span', { class: 'plan-que' }, h('span', { class: 'reparto-nombre', text: x.task.title }), h('span', { class: `nota${dia && x.last && dia > x.last ? ' tarde' : ''}`, text: motivo(x) })),
      h('strong', { title: x.guessed ? 'Sin duración: cuento media hora' : null, text: `${x.guessed ? 'unos ' : ''}${minutesText(x.minutes)}` }),
      elegir);
  };

  const dia = (d) => {
    const suyas = puestas().filter((x) => sitio.get(x.id) === d.date);
    const total = d.busy + suyas.reduce((n, x) => n + x.minutes, 0);
    const sobra = total - d.size;
    const esHoy = d.date === today();
    return h('section', { class: 'reparto-dia', dataset: { date: d.date } },
      h('div', { class: 'reparto-cabeza' },
        h('h3', { text: `${{ 0: 'Hoy, ', 1: 'Mañana, ' }[daysBetween(today(), d.date)] || ''}${fmtLong(d.date)}` }),
        h('span', { class: `nota${sobra > 0 ? ' tarde' : ''}`, text: `${minutesText(total)} de ${minutesText(d.size)}${esHoy ? ' que te quedan' : ''}${sobra > 0 ? `: te pasas ${minutesText(sobra)}` : ''}` })),
      suyas.length ? h('ul', {}, suyas.map(fila)) : null,
      d.busy ? h('p', { class: 'nota', text: `${suyas.length ? 'Y lo' : 'Lo'} que ya tenías: ${minutesText(d.busy)}.` }) : suyas.length ? null : h('p', { class: 'nota', text: 'Libre.' }));
  };

  const pintar = () => {
    const n = puestas().length;
    const sin = entran().filter((x) => !sitio.get(x.id));
    const media = days.at(-1).size;
    const resto = items.length - urge.length;
    cuerpo.replaceChildren();
    add(cuerpo,
      h('p', { text: `Antes lo que antes se entrega, sin pasar de ${minutesText(media)} al día, que es ${(S.state.hours.capacity || {}).days ? 'lo que rindes de media' : 'tu objetivo'}. Cambia el día que quieras. Nada se guarda hasta que aceptas.` }),
      urge.length && resto ? h('button', {
        class: `chip${todas ? ' on' : ''}`, type: 'button', 'aria-pressed': String(todas), text: `También ${resto === 1 ? 'la que no tiene' : `las ${resto} que no tienen`} entrega`,
        onclick: () => { todas = !todas; repartir(); pintar(); },
      }) : null,
      days.map(dia),
      sin.length ? h('section', { class: 'reparto-dia reparto-sin' },
        h('div', { class: 'reparto-cabeza' }, h('h3', { text: 'Se quedan como están' }), h('span', { class: 'nota', text: `${plural(sin.length, 'tarea', 'tareas')}. No caben en estos ${days.length} días` })),
        h('ul', {}, (desplegado ? sin : sin.slice(0, A_LA_VISTA)).map(fila)),
        sin.length > A_LA_VISTA ? h('button', { class: 'enlace', type: 'button', 'aria-expanded': String(desplegado), text: desplegado ? 'Ver menos' : `Ver las ${sin.length}`, onclick: () => { desplegado = !desplegado; pintar(); } }) : null) : null,
      puestas().some((x) => x.late && sitio.get(x.id) > today()) ? h('p', { class: 'nota', text: 'Mover lo que ya se te había pasado cuenta como aplazarlo.' }) : null);
    aceptar.textContent = n === 1 ? 'ACEPTAR 1 TAREA' : `ACEPTAR ${n} TAREAS`;
    aceptar.disabled = !n;
  };

  const guardar = async () => {
    // Con la ventana abierta ha podido cambiar algo en otro sitio: solo las que siguen sin día.
    const van = puestas().filter((x) => { const t = S.byId(x.id); return t && waitsForDay(t); });
    closeTop();
    if (!van.length) return;
    const destino = new Map(sitio);
    const deshacer = await S.toMany(van.map((x) => x.id), (id) => S.setDay(id, destino.get(id)));
    toast(`Semana repartida: ${plural(van.length, 'tarea con su día', 'tareas con su día')}.`, deshacer, 10000);
  };

  repartir();
  pintar();
  openSheet(sheet({
    title: 'Repartir la semana', wide: true, body: cuerpo,
    foot: [h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }), h('div', { class: 'spacer' }), aceptar],
  }));
}
