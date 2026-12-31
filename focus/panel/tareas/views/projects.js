/*
 * Proyectos. Un proyecto es un resultado que pide varias acciones: cada fila dice qué le toca
 * ahora, cuánto lleva y si llega a su entrega. Las carpetas los agrupan por área (ESTUDIOS, CASA).
 *
 * Aquí también viven las tareas sueltas, porque la pregunta es la misma: de qué forman parte.
 */

import { add, h, icon, toast, plural, today, addDays, fmtDate, relDate, dayLong, dayShort, daysBetween, iso, parseISO, edited, settle } from '../util.js';
import * as S from '../store.js';
import * as claude from '../claude.js';
import { minutesText } from '../plan.js';
import { pageHead, foldSection, openSheet, closeTop, sheet, confirmSheet, savedMark } from '../components.js';

const { INBOX, NEXT, SCHEDULED, WAITING } = S.STATUS;

/* ---------------------------------- Vista --------------------------------- */

export function render() {
  const n = (cuantas, uno, varios) => [h('strong', { text: String(cuantas) }), ` ${cuantas === 1 ? uno : varios}`];
  const activos = S.activeProjects();
  const wrap = h('div', { class: 'wrap' }, pageHead('Tareas', [
    ...n(activos.length, 'activo', 'activos'), ' · ', ...n(S.stalledProjects().length, 'sin siguiente paso', 'sin siguiente paso'), ' · ',
    ...n(S.looseTasks().length, 'tarea suelta', 'tareas sueltas'),
  ], h('div', { class: 'botones cabeza-botones' },
    h('button', { class: 'boton', type: 'button', text: 'Nuevo proyecto', onclick: () => openProjectForm() }),
    h('button', { class: 'mini', type: 'button', text: 'Nueva carpeta', onclick: () => nuevaCarpeta() }))));

  if (!activos.length) add(wrap, h('p', { class: 'intro', text: 'Ningún proyecto. Si algo te pide más de una acción, es un proyecto: dale nombre y di cómo sabrás que está terminado.' }));
  for (const grupo of S.folderGroups({ status: 'active' })) {
    if (grupo.projects.length || grupo.folder) add(wrap, carpeta(grupo));
  }
  add(wrap, sueltas());

  const pausados = S.pausedProjects();
  if (pausados.length) add(wrap, seccionPausados(pausados));
  const terminados = S.state.projects.filter((p) => p.status === 'done');
  if (terminados.length) add(wrap, seccionTerminados(terminados));
  return wrap;
}

/** Lo que antes se entrega, antes; lo que no tiene entrega, por su código. */
const ordenar = (proyectos) => [...proyectos].sort((a, b) => (a.deadline || '9999').localeCompare(b.deadline || '9999'));

function carpeta({ folder, projects }) {
  const plegada = !!folder && S.isFolderCollapsed(folder.id);
  const cuantos = h('span', { class: 'nota', text: plural(projects.length, 'proyecto', 'proyectos') });
  // Sin carpetas no hace falta rótulo: es la lista entera.
  if (!folder && !S.folders().length) return h('section', { class: 'carpeta', 'aria-label': 'Proyectos activos' }, ordenar(projects).map(fila));
  return h('section', { class: 'carpeta' },
    h('div', { class: 'carpeta-cabeza' },
      h('h2', {}, folder
        ? h('button', { type: 'button', 'aria-expanded': String(!plegada), onclick: () => S.toggleFolderCollapsed(folder.id) }, icon(plegada ? 'plus' : 'minus'), folder.name)
        : 'Sin carpeta', ' ', cuantos),
      folder ? h('button', { class: 'enlace', type: 'button', 'aria-label': `Cambiar la carpeta ${folder.name}`, text: 'Cambiar', onclick: () => openFolderSheet(folder) }) : null),
    plegada ? null : projects.length ? ordenar(projects).map(fila) : h('p', { class: 'nota', text: 'Vacía. Un proyecto se mete aquí desde su ficha.' }));
}

/* ----------------------------------- Fila --------------------------------- */

const ROTULO = {
  now: () => 'Ahora toca',
  scheduled: () => 'Siguiente paso',
  waiting: (t) => `Esperas a ${t.waitingFor || 'alguien'}`,
};

function fila(p) {
  const est = S.projectStatus(p.id);
  const w = S.projectWork(p.id);
  const parado = !ROTULO[est.kind];
  const falta = {
    inbox: `${plural(est.count, 'cosa apuntada', 'cosas apuntadas')} sin decidir qué ${est.count === 1 ? 'es' : 'son'}.`,
    someday: 'Todo lo suyo está aparcado en algún día.',
    none: 'Sin siguiente paso. Eso no es un plan, es un deseo.',
  }[est.kind];
  const toca = parado ? null : [
    est.task.minutes ? minutesText(S.minutesToGo(est.task)) : '',
    est.task.dueDate ? dayShort(est.task.dueDate < today() ? today() : est.task.dueDate) : '',
  ].filter(Boolean).join(' · ');

  return h('article', { class: 'proyecto' },
    h('div', { class: 'proyecto-fila' },
      h('div', {},
        h('h3', {}, h('a', { href: `#proyectos/${p.id}`, text: p.name })),
        p.outcome ? h('p', { class: 'nota', text: p.outcome }) : h('button', { class: 'enlace', type: 'button', text: 'Di cómo sabrás que está terminado', onclick: () => openProjectForm(p) })),
      parado
        ? h('div', { class: 'proyecto-parado' }, h('p', { text: falta }), claude.askButton('Partirlo en pasos', 'pasos', () => ({ proyecto: p.id }), 'boton boton-fuerte'))
        : h('div', {},
          h('p', { class: 'nota', text: ROTULO[est.kind](est.task) }),
          h('p', { class: 'proyecto-toca', text: est.task.title }),
          toca ? h('p', { class: 'proyecto-dato', text: toca }) : null),
      w.total ? h('div', {}, avance(w), h('p', { class: 'proyecto-dato', text: `${w.done} de ${plural(w.total, 'paso', 'pasos')}` })) : null,
      h('div', {},
        p.deadline ? h('p', { class: 'proyecto-entrega' }, plazo(p.deadline), ' ', h('span', { class: 'nota', text: dayShort(p.deadline) })) : h('p', { class: 'nota', text: 'Sin entrega' }),
        w.real || w.left ? h('p', { class: 'proyecto-dato', text: [w.real ? `${minutesText(w.real)} hechas` : '', w.left ? `faltan ${minutesText(w.left)}` : ''].filter(Boolean).join(' · ') }) : null)),
    stepsBox(p));
}

/** «3 días», «hoy», «hace 2 días»: lo primero que se lee de una entrega. */
export function plazo(isoDate) {
  const d = daysBetween(today(), isoDate);
  if (d === 0) return 'Hoy';
  return d > 0 ? plural(d, 'día', 'días') : `Hace ${plural(-d, 'día', 'días')}`;
}

/** Un cuadro por paso. Con muchos no se cuentan: una sola barra. */
export function avance({ done, total }) {
  if (total > 12) return h('div', { class: 'avance', 'aria-hidden': 'true' }, h('span', { class: 'hecho', style: `flex:${done}` }), h('span', { style: `flex:${total - done}` }));
  return h('div', { class: 'avance', 'aria-hidden': 'true' }, Array.from({ length: total }, (_, i) => h('span', { class: i < done ? 'hecho' : '' })));
}

/* -------------------------------- Con Claude ------------------------------ */

/** Los pasos que propone Claude para este proyecto, o que está en ello. null si no se le han pedido. */
export function stepsBox(p) {
  const j = claude.job('pasos');
  if (!j || j.params.proyecto !== p.id) return null;
  if (j.state !== 'listo') return claude.status(j, () => claude.start('pasos', { proyecto: p.id }));
  const pasos = j.result.pasos.map((x) => ({ ...x, t: x.tarea ? S.byId(x.tarea) : null }));
  const nombradas = new Set(pasos.filter((x) => x.t).map((x) => x.t.id));
  const detras = S.projectSteps(p.id).filter((t) => !t.completed && !nombradas.has(t.id)).length;
  const aceptar = async () => {
    const deshacer = await S.applySteps(p.id, pasos);
    claude.close();
    toast(`Pasos de ${p.name} puestos en orden.`, deshacer, 9000);
  };
  return h('div', { class: 'propuesta-caja' },
    h('h4', { class: 'rotulo', text: pasos.length ? `Claude propone ${plural(pasos.length, 'paso', 'pasos')}` : 'Claude no ve qué pasos dar' }),
    pasos.length
      ? h('ol', {}, pasos.map((x) => h('li', {}, x.t ? x.t.title : x.titulo,
        h('span', { class: 'nota', text: [x.t ? ' · ya la tenías' : '', x.min ? ` · ${minutesText(x.min)}` : '', x.para ? ` · ${dayShort(x.para)}` : ''].join('') }))))
      : h('p', { class: 'nota', text: 'Escribe en el proyecto cómo sabrás que está terminado y pídeselo otra vez.' }),
    pasos.length && detras ? h('p', { class: 'nota', text: `${plural(detras, 'tarea que ya tenías se queda', 'tareas que ya tenías se quedan')} detrás. No se borra nada.` }) : null,
    h('div', { class: 'botones' },
      pasos.length ? h('button', { class: 'boton boton-fuerte', type: 'button', text: pasos.length === 1 ? 'Aceptarlo' : `Aceptar los ${pasos.length}`, onclick: aceptar }) : null,
      h('button', { class: 'boton boton-gris', type: 'button', text: pasos.length ? 'Descartar' : 'Cerrar', onclick: claude.close })));
}

function sueltas() {
  const todas = S.looseTasks();
  const j = claude.job('sueltas');
  if (!todas.length && !j) return null;
  const pedir = () => claude.start('sueltas');
  const caja = h('section', { class: 'panel sueltas', 'aria-label': 'Tareas sueltas' },
    h('h2', { text: 'Tareas sueltas' }),
    h('p', { class: 'cifra' }, h('span', { class: 'cifra-num', text: String(todas.length) }), h('span', { class: 'cifra-txt', text: j && j.state === 'listo' ? 'sin proyecto. Claude propone sitio para estas:' : 'sin proyecto ni orden.' })));
  if (!j) return add(caja, h('div', { class: 'botones' }, claude.askButton('Que Claude les busque sitio', 'sueltas'), h('span', { class: 'nota', text: 'Propone un proyecto o un día para cada una. Nada cambia hasta que aceptas.' })));
  if (j.state !== 'listo') return add(caja, claude.status(j, pedir));

  // Solo se pregunta por lo que cambia algo: un «Sí» que no hace nada es ruido. Lo ya contestado sigue a la vista.
  const sitios = j.result.sitios.map((x, i) => ({ ...x, i, t: S.byId(x.tarea), p: S.projectById(x.proyecto) })).filter((x) => x.t);
  const cambian = sitios.filter((x) => x.p || (x.para && x.para !== x.t.dueDate) || x.t.status === INBOX || claude.answered(j, x.i));
  const igual = sitios.length - cambian.length;
  const filas = cambian.map(({ i, t, p, para, porque }) => ({
    i, nombre: t.title,
    cuerpo: [
      h('span', { class: 'propuesta-que', text: t.title }),
      h('span', { class: 'propuesta-donde' }, h('strong', { text: [p ? p.name : 'Sin proyecto', para ? dayLong(para) : t.status === INBOX ? 'pasa a Siguientes' : ''].filter(Boolean).join(' · ') }), h('span', { class: 'nota', text: porque })),
    ],
    si: () => S.undoable([t.id], () => {
      const dueDate = para || t.dueDate;
      const decide = t.status !== WAITING && (t.status === INBOX || para);
      return S.updateTask(t.id, { projectId: p ? p.id : null, dueDate, status: decide ? (dueDate && dueDate > today() ? SCHEDULED : NEXT) : undefined });
    }),
  }));
  return add(caja, filas.length
    ? [claude.proposal(j, filas, { hecho: 'Colocada', dejado: 'Se queda suelta' }), igual ? h('p', { class: 'nota', text: igual === 1 ? 'La otra está bien como está.' : `Las otras ${igual} están bien como están.` }) : null]
    : h('div', { class: 'botones' }, h('p', { class: 'nota', text: 'Claude no ve un sitio claro para ninguna.' }), h('button', { class: 'mini', type: 'button', text: 'Cerrar', onclick: claude.close })));
}

/* -------------------------------- Carpetas -------------------------------- */

function nuevaCarpeta() {
  const campo = h('input', { class: 'input', type: 'text', placeholder: 'ESTUDIOS', 'data-autofocus': '' });
  const crear = async () => {
    const f = await S.createFolder(campo.value);
    closeTop();
    if (f) toast(`Carpeta ${f.name} creada.`);
  };
  const body = h('div', {},
    h('div', { class: 'field' }, h('label', { class: 'label', text: 'Nombre de la carpeta' }), campo),
    h('div', { class: 'check-note', text: 'Un área de responsabilidad: ESTUDIOS, CLUB, CASA. No es un proyecto ni una etiqueta de estado.' }));
  body.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); crear(); } });
  openSheet(sheet({
    title: 'Nueva carpeta',
    body,
    foot: [h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn', type: 'button', text: 'CREAR', onclick: crear })],
  }));
}

/** Todo lo que se hace con una carpeta, en un sitio. */
export function openFolderSheet(f) {
  const st = S.folderStats(f.id);
  // Para borrar cuenta todo lo que hay dentro, tambien lo pausado y lo terminado.
  const dentro = S.state.projects.filter((p) => p.folderId === f.id).length;
  const nombre = h('input', { class: 'input', type: 'text', value: f.name, 'data-autofocus': '' });
  const guardarNombre = async () => {
    if (!nombre.value.trim() || nombre.value.trim() === f.name) return;
    await S.renameFolder(f.id, nombre.value);
    toast('Carpeta renombrada.');
  };
  nombre.addEventListener('blur', guardarNombre);
  nombre.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); guardarNombre().then(closeTop); } });

  const orden = S.folders().findIndex((x) => x.id === f.id);

  const body = h('div', {},
    h('div', { class: 'field' }, h('label', { class: 'label', text: 'Nombre' }), nombre),
    h('div', { class: 'micro', style: 'margin-bottom:18px' },
      `${plural(st.projects, 'PROYECTO', 'PROYECTOS')} · ${plural(st.open, 'ACCIÓN ABIERTA', 'ACCIONES ABIERTAS')}${st.paused ? ` · ${st.paused} EN PAUSA` : ''}${st.stalled ? ` · ${st.stalled} SIN SIGUIENTE ACCIÓN` : ''}`),
    h('div', { class: 'label', text: 'Orden en la lista' }),
    h('div', { style: 'display:flex;gap:6px;margin-bottom:20px' },
      h('button', {
        class: 'btn btn-sm', type: 'button', text: 'SUBIR', disabled: orden <= 0,
        onclick: async () => { await S.moveFolder(f.id, -1); closeTop(); },
      }),
      h('button', {
        class: 'btn btn-sm', type: 'button', text: 'BAJAR', disabled: orden < 0 || orden >= S.folders().length - 1,
        onclick: async () => { await S.moveFolder(f.id, 1); closeTop(); },
      })),
    h('div', { class: 'label', text: 'El área entera' }),
    h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' },
      h('button', {
        class: 'btn btn-sm', type: 'button', text: 'PAUSAR TODOS',
        onclick: () => {
          closeTop();
          confirmSheet({
            title: `Pausar ${f.name}`,
            body: `${plural(st.projects, 'proyecto activo sale', 'proyectos activos salen')} de Hoy y del tablero. Nada se borra y vuelve entero.`,
            confirmText: 'PAUSAR EL ÁREA',
            onConfirm: async () => {
              const n = await S.pauseFolder(f.id, null);
              toast(`${n} ${n === 1 ? 'proyecto en pausa' : 'proyectos en pausa'}.`);
            },
          });
        },
      }),
      st.paused
        ? h('button', {
          class: 'btn btn-sm', type: 'button', text: 'REANUDAR TODOS',
          onclick: async () => { const n = await S.resumeFolder(f.id); closeTop(); toast(`${n} de vuelta.`); },
        })
        : null),
    h('div', { class: 'micro', style: 'margin-top:20px', text: 'PLEGAR UNA CARPETA NO PAUSA NADA: LO SUYO SIGUE EN HOY Y EN EL TABLERO.' }));

  openSheet(sheet({
    title: `Carpeta ${f.name}`,
    body,
    foot: [
      h('button', {
        class: 'btn btn-ghost btn-warn', type: 'button', text: 'ELIMINAR CARPETA',
        onclick: () => {
          closeTop();
          confirmSheet({
            title: 'Eliminar la carpeta',
            body: dentro
              ? `${plural(dentro, 'proyecto no se borra', 'proyectos no se borran')}: se ${dentro === 1 ? 'queda' : 'quedan'} sin carpeta.`
              : 'La carpeta está vacía.',
            confirmText: 'ELIMINAR',
            warn: true,
            onConfirm: async () => {
              const n = await S.removeFolder(f.id);
              toast(n ? `${n} proyectos sin carpeta.` : 'Carpeta eliminada.');
            },
          });
        },
      }),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn', type: 'button', text: 'CERRAR', onclick: async () => { await guardarNombre(); closeTop(); } }),
    ],
  }), { onClose: guardarNombre });
}

/** Elegir carpeta para un proyecto, o crear una nueva sin salir de aquí. */
export function openMoveToFolder(p) {
  const actual = p.folderId || null;
  const opcion = (id, etiqueta, nota) => h('button', {
    class: `btn btn-block${actual === id ? ' btn-primary' : ''}`,
    type: 'button',
    style: 'justify-content:flex-start;padding:11px 14px',
    onclick: async () => { await S.setProjectFolder(p.id, id); closeTop(); toast(id ? `${p.name} está ahora en ${S.folderById(id).name}.` : `${p.name} ya no está en ninguna carpeta.`); },
  },
    h('span', { text: etiqueta }),
    nota ? h('span', { class: 'micro', style: 'margin-left:auto;text-transform:none', text: nota }) : null);

  openSheet(sheet({
    title: 'Mover a carpeta',
    body: h('div', {},
      h('div', { class: 'hard-line' }, h('span', { class: 'proj-code', text: p.code || '' }), p.name),
      h('div', { style: 'display:flex;flex-direction:column;gap:6px;margin-top:18px' },
        S.folders().map((f) => {
          const st = S.folderStats(f.id);
          return opcion(f.id, f.name, `${st.projects} proyectos`);
        }),
        opcion(null, 'Sin carpeta', null)),
      h('div', { style: 'margin-top:16px' },
        h('button', { class: 'btn btn-sm', type: 'button', text: 'NUEVA CARPETA', onclick: () => { closeTop(); nuevaCarpeta(); } }))),
  }));
}

/* --------------------------------- Pausa ---------------------------------- */

function seccionPausados(pausados) {
  const filas = pausados.map((p) => {
    const abiertas = S.projectTasks(p.id).length;
    const carpeta = S.folderById(p.folderId);
    return h('div', { class: 'row' },
      h('div', { class: 'row-body' },
        h('button', {
          class: 'row-title', type: 'button',
          onclick: () => { location.hash = `#proyectos/${p.id}`; },
        }, h('span', { class: 'proj-code', text: p.code || '' }), p.name),
        h('div', { class: 'row-sub' },
          h('span', { class: 'tag', text: p.pausedUntil ? `VUELVE ${relDate(p.pausedUntil)}` : 'SIN FECHA DE VUELTA' }),
          carpeta ? h('span', { text: carpeta.name }) : null,
          h('span', { text: `${abiertas} ${abiertas === 1 ? 'acción parada' : 'acciones paradas'}` }))),
      h('div', { class: 'row-acts fijas' },
        h('button', { class: 'row-act', type: 'button', text: 'CAMBIAR FECHA', onclick: () => openPauseSheet(p) }),
        h('button', {
          class: 'row-act', type: 'button', text: 'REANUDAR',
          onclick: async () => { await S.resumeProject(p.id); toast(`${S.projectLabel(p)} vuelve a estar activo.`); },
        })));
  });

  return foldSection('proyectos-pausa', 'En pausa', {
    meta: String(pausados.length), body: h('div', { class: 'rows' }, filas), abierta: true,
    micro: 'PAUSADO NO ES OLVIDADO. SIN FECHA DE VUELTA, DECÍDELO EN CADA REVISIÓN SEMANAL.',
  });
}

/**
 * Pausar es decidirlo. Dejar un proyecto parado sin decir nada no lo es.
 * Sus acciones salen de HOY y del tablero general hasta que vuelva.
 */
export function openPauseSheet(p) {
  const abiertas = S.projectTasks(p.id);
  const unico = abiertas.find((t) => t.isOneThing);
  const compromisos = abiertas.filter((t) => t.isCommitment && !t.isOneThing && S.isDue(t)).length;

  const enUnMes = () => { const d = parseISO(today()); d.setMonth(d.getMonth() + 1); return iso(d); };
  const fecha = h('input', { class: 'input', type: 'date', value: p.pausedUntil || addDays(today(), 14) });

  const pausar = async (hasta) => {
    await S.pauseProject(p.id, hasta);
    closeTop();
    toast(hasta ? `${S.projectLabel(p)} en pausa hasta el ${fmtDate(hasta)}.` : `${S.projectLabel(p)} en pausa.`);
  };

  const aviso = [];
  if (unico) aviso.push('contiene LO ÚNICO de hoy');
  if (compromisos) aviso.push(`tiene ${compromisos} ${compromisos === 1 ? 'compromiso' : 'compromisos'} para hoy`);

  openSheet(sheet({
    title: p.status === 'paused' ? 'Cambiar la pausa' : 'Pausar proyecto',
    body: h('div', {},
      h('div', { class: 'hard-line' }, h('span', { class: 'proj-code', text: p.code || '' }), p.name),
      h('div', { class: 'notice-body', style: 'margin-top:12px', text: `Sus ${abiertas.length} acciones abiertas saldrán de Hoy y del tablero. Nada se borra y vuelve entero.` }),
      aviso.length
        ? h('div', { class: 'notice notice-warn', style: 'margin-top:14px' },
          h('div', { class: 'notice-body', text: `Ojo: ${aviso.join(' y ')}. Saldrá de tu día mientras esté en pausa.` }))
        : null,
      h('div', { class: 'label', style: 'margin-top:18px', text: 'Vuelve solo' }),
      h('div', { class: 'pause-opts' },
        h('button', { class: 'btn btn-sm', type: 'button', text: 'EN 1 SEMANA', onclick: () => pausar(addDays(today(), 7)) }),
        h('button', { class: 'btn btn-sm', type: 'button', text: 'EN 2 SEMANAS', onclick: () => pausar(addDays(today(), 14)) }),
        h('button', { class: 'btn btn-sm', type: 'button', text: 'EN 1 MES', onclick: () => pausar(enUnMes()) })),
      h('div', { class: 'field', style: 'margin-top:16px' },
        h('label', { class: 'label', text: 'O una fecha concreta' }),
        h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' },
          h('div', { style: 'flex:1;min-width:160px' }, fecha),
          h('button', { class: 'btn', type: 'button', text: 'PAUSAR HASTA ESA FECHA', onclick: () => { if (fecha.value) pausar(fecha.value); } }))),
      h('div', { class: 'micro', style: 'margin-top:14px', text: 'PAUSAR ES DECIDIRLO. DEJARLO PARADO SIN DECIR NADA NO LO ES.' })),
    foot: [
      h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn', type: 'button', text: 'PAUSAR SIN FECHA', onclick: () => pausar(null) }),
    ],
  }));
}

/* ------------------------------- Terminados ------------------------------- */

function seccionTerminados(terminados) {
  const filas = terminados.map((p) => h('div', { class: 'row' },
    h('div', { class: 'row-body' },
      h('a', { class: 'row-title', href: `#proyectos/${p.id}` }, h('span', { class: 'proj-code', text: p.code || '' }), p.name)),
    h('div', { class: 'row-acts' },
      h('button', {
        class: 'row-act', type: 'button', text: 'REABRIR',
        onclick: () => S.updateProject(p.id, { status: 'active' }),
      }),
      h('button', {
        class: 'row-act warn', type: 'button', text: 'ELIMINAR',
        onclick: () => confirmSheet({
          title: 'Eliminar proyecto',
          body: 'Las acciones no se borran: quedan sueltas.',
          confirmText: 'ELIMINAR',
          warn: true,
          onConfirm: () => S.removeProject(p.id),
        }),
      }))));

  return foldSection('proyectos-terminados', 'Terminados', { meta: String(terminados.length), body: h('div', { class: 'rows' }, filas) });
}

/* ------------------------------- Formulario ------------------------------- */

export function openProjectForm(existing = null) {
  const codigo = existing ? existing.code : S.nextProjectCode();
  const name = h('input', {
    class: 'input', type: 'text', value: existing ? existing.name : '',
    placeholder: 'Terminar EI de Física', 'data-autofocus': '',
  });
  const outcome = h('textarea', {
    class: 'textarea', placeholder: 'EI terminada, revisada y entregada',
    style: 'min-height:88px', value: existing ? existing.outcome : '',
  });

  const entrega = h('input', { class: 'input', type: 'date', value: (existing && existing.deadline) || '' });
  const carpeta = h('select', { class: 'select' });
  const pintarCarpetas = (elegida) => {
    carpeta.replaceChildren(
      h('option', { value: '', text: 'Sin carpeta' }),
      ...S.folders().map((f) => h('option', { value: f.id, text: f.name })),
      h('option', { value: '__new', text: 'Carpeta nueva…' }));
    carpeta.value = elegida || '';
  };
  pintarCarpetas(existing && existing.folderId);
  const carpetaNueva = h('input', { class: 'input', type: 'text', placeholder: 'ESTUDIOS y ENTER', 'aria-label': 'Nombre de la carpeta nueva' });
  carpetaNueva.hidden = true;

  const [avisoGuardado, marcar] = savedMark();

  /** Quita un «P04-» escrito a mano si coincide con su propio código. */
  const nombreLimpio = () => {
    const v = name.value.trim();
    if (!codigo) return v;
    return v.replace(new RegExp(`^${codigo}\\s*[-–—_:.]\\s*`, 'i'), '').trim() || v;
  };

  const guardarCarpeta = async () => {
    if (existing) { await S.setProjectFolder(existing.id, carpeta.value || null); marcar(); }
  };
  carpeta.addEventListener('change', () => {
    carpetaNueva.hidden = carpeta.value !== '__new';
    if (carpetaNueva.hidden) guardarCarpeta(); else carpetaNueva.focus();
  });
  carpetaNueva.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); carpetaNueva.blur(); } });
  carpetaNueva.addEventListener('blur', async () => {
    const f = carpetaNueva.value.trim() ? await S.createFolder(carpetaNueva.value) : null;
    carpetaNueva.value = '';
    carpetaNueva.hidden = true;
    pintarCarpetas(f ? f.id : existing && existing.folderId);
    if (f) await guardarCarpeta();
  });

  /* Editar guarda solo; crear necesita un acto explícito. */
  const autoguardar = () => {
    if (!existing || !name.value.trim()) return;
    const cambios = {};
    if (edited(name)) cambios.name = nombreLimpio();
    if (edited(outcome)) cambios.outcome = outcome.value.trim();
    if (edited(entrega)) cambios.deadline = entrega.value || null;
    if (!Object.keys(cambios).length) return;
    for (const campo of [name, outcome, entrega]) settle(campo);
    S.updateProject(existing.id, cambios).then(marcar);
  };
  if (existing) {
    let timer = null;
    const alEscribir = () => { clearTimeout(timer); timer = setTimeout(autoguardar, 500); };
    name.addEventListener('input', alEscribir);
    outcome.addEventListener('input', alEscribir);
    name.addEventListener('blur', () => { clearTimeout(timer); autoguardar(); });
    outcome.addEventListener('blur', () => { clearTimeout(timer); autoguardar(); });
    entrega.addEventListener('change', autoguardar);
  }

  const save = async () => {
    if (!name.value.trim()) { name.focus(); return; }
    if (existing) { autoguardar(); closeTop(); return; }
    const p = await S.createProject({ name: name.value.trim(), outcome: outcome.value.trim(), deadline: entrega.value || null });
    if (p && carpeta.value && carpeta.value !== '__new') await S.setProjectFolder(p.id, carpeta.value);
    closeTop();
    if (p) location.hash = `#proyectos/${p.id}`;
  };

  const body = h('div', {},
    h('div', { class: 'field' },
      h('label', { class: 'label', text: 'Nombre' }),
      h('div', { class: 'name-with-code' }, h('span', { class: 'proj-code', text: codigo || '' }), name),
      h('div', { class: 'check-note', style: 'margin-top:6px', text: 'El código lo asigna la aplicación y no cambia. Se cita al capturar como #' + (codigo || 'P01') + '.' })),
    h('div', { class: 'field' },
      h('label', { class: 'label', text: '¿Cuál es el resultado?' }),
      outcome,
      h('div', { class: 'check-note', style: 'margin-top:6px', text: 'Escríbelo como si ya estuviera hecho. Si no sabes cómo termina, no es un proyecto: es una idea.' })),
    h('div', { class: 'field' },
      h('label', { class: 'label', text: 'Fecha de entrega' }),
      entrega,
      h('div', { class: 'check-note', text: 'Si la tiene. Con ella te digo cuánto hay que hacer cada día para llegar.' })),
    h('div', { class: 'field' },
      h('label', { class: 'label', text: 'Carpeta' }),
      carpeta, carpetaNueva,
      h('div', { class: 'check-note', text: 'El área a la que pertenece. Sirve para ordenar la lista, no cambia nada del trabajo.' })));

  name.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); outcome.focus(); } });
  body.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
  });

  const pie = [
    existing
      ? h('button', {
        class: 'btn btn-ghost btn-warn', type: 'button', text: 'ELIMINAR',
        onclick: () => {
          closeTop();
          confirmSheet({
            title: 'Eliminar proyecto',
            body: 'Las acciones no se borran: quedan sueltas.',
            confirmText: 'ELIMINAR',
            warn: true,
            hold: true,
            onConfirm: async () => {
              await S.removeProject(existing.id);
              toast('Proyecto eliminado. Sus acciones siguen vivas.');
              if (location.hash.includes(existing.id)) location.hash = '#proyectos';
            },
          });
        },
      })
      : null,
    existing ? h('span', { class: 'micro', text: 'SE GUARDA SOLO' }) : null,
    avisoGuardado,
    h('div', { class: 'spacer' }),
    existing
      ? h('button', { class: 'btn', type: 'button', text: 'CERRAR', onclick: save })
      : h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }),
    existing ? null : h('button', { class: 'btn', type: 'button', text: 'CREAR', onclick: save }),
  ];

  openSheet(sheet({ title: existing ? 'Editar proyecto' : 'Nuevo proyecto', body, foot: pie }),
    { onClose: autoguardar });
}
