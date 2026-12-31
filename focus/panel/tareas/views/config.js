/*
 * CONFIGURACIÓN.
 *
 * Lo justo para que el sistema sea tuyo: contextos, columnas, los dos topes
 * que aprietan y el aspecto. Nada de preferencias por tener preferencias:
 * cada opcion de aqui cambia como te comporta la aplicacion, no como se ve.
 */

import { add, h, icon, toast, plural, today, addDays } from '../util.js';
import * as S from '../store.js';
import { pageHead, section, openSheet, closeTop, sheet, confirmSheet } from '../components.js';
import { openColumnEditor, taskCard } from './board.js';
import { openFolderSheet } from './projects.js';

export function render() {
  const wrap = h('div', { class: 'wrap' });
  add(wrap, pageHead('Ajustes'));

  /* -------------------------------- Contextos ---------------------------- */

  const lista = h('div', { class: 'rows' });
  const pintar = () => {
    lista.textContent = '';
    const ctxs = S.allContexts();
    if (!ctxs.length) {
      add(lista, h('div', { class: 'empty', text: 'Ningún contexto.' }));
      return;
    }
    for (const c of ctxs) {
      const uso = S.contextUsage(c);
      add(lista, h('div', { class: 'row' },
        h('div', { class: 'row-body' },
          h('div', { class: 'row-title', text: c }),
          h('div', { class: 'row-sub' },
            h('span', { text: uso ? `${uso} ${uso === 1 ? 'acción abierta' : 'acciones abiertas'}` : 'sin usar' }))),
        h('div', { class: 'row-acts fijas' },
          h('button', { class: 'row-act', type: 'button', text: 'RENOMBRAR', onclick: () => renombrar(c) }),
          h('button', { class: 'row-act warn', type: 'button', text: 'ELIMINAR', onclick: () => eliminar(c, uso) }))));
    }
  };

  const renombrar = (c) => {
    const campo = h('input', { class: 'input', type: 'text', value: c, 'data-autofocus': '' });
    const guardar = async () => {
      const nuevo = await S.renameContext(c, campo.value);
      closeTop();
      if (nuevo) toast(`Ahora es ${nuevo}.`);
    };
    const body = h('div', {},
      h('div', { class: 'field' }, h('label', { class: 'label', text: 'Nombre del contexto' }), campo),
      h('div', { class: 'check-note', text: 'Las tareas que lo usan pasan solas al nombre nuevo.' }));
    body.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); guardar(); } });
    openSheet(sheet({
      title: 'Renombrar contexto',
      body,
      foot: [h('button', { class: 'btn btn-ghost', type: 'button', text: 'CANCELAR', onclick: closeTop }),
        h('div', { class: 'spacer' }),
        h('button', { class: 'btn', type: 'button', text: 'GUARDAR', onclick: guardar })],
    }));
  };

  const eliminar = (c, uso) => confirmSheet({
    title: 'Eliminar contexto',
    body: uso
      ? `${uso} ${uso === 1 ? 'acción se queda' : 'acciones se quedan'} sin contexto. No se borra ninguna tarea.`
      : 'No lo usa ninguna tarea.',
    confirmText: 'ELIMINAR',
    warn: true,
    onConfirm: async () => {
      const n = await S.removeContext(c);
      toast(n ? `${n} tareas sin contexto.` : 'Contexto eliminado.');
    },
  });

  const nuevo = h('input', {
    class: 'input', type: 'text', placeholder: '@taller', 'aria-label': 'Contexto nuevo', autocomplete: 'off',
    dataset: { keepFocus: 'ctx-nuevo' },
  });
  nuevo.addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter') return;
    const v = nuevo.value.trim();
    if (!v) return;
    e.preventDefault();
    nuevo.value = '';
    const hecho = await S.addContext(v);
    if (hecho) toast(`${hecho} añadido.`);
  });

  pintar();
  add(wrap, section('CONTEXTOS', {
    meta: `${S.allContexts().length}`,
    body: h('div', {}, lista, h('div', { style: 'margin-top:14px' }, nuevo)),
    micro: 'DÓNDE O CON QUÉ PUEDES HACER ALGO. SI NO CAMBIA LO QUE HACES, NO ES UN CONTEXTO.',
  }));

  /* -------------------------------- Carpetas ------------------------------ */

  const carpetas = S.folders();
  const filasCarpetas = carpetas.length
    ? h('div', { class: 'rows' }, carpetas.map((f) => {
      const st = S.folderStats(f.id);
      return h('div', { class: 'row' },
        h('div', { class: 'row-body' },
          h('div', { class: 'row-title', text: f.name }),
          h('div', { class: 'row-sub' },
            h('span', { text: plural(st.projects, 'proyecto', 'proyectos') }),
            h('span', { text: `${plural(st.open, 'acción abierta', 'acciones abiertas')}` }),
            st.stalled ? h('span', { class: 'tag tag-warn', text: `${st.stalled} SIN SIGUIENTE ACCIÓN` }) : null)),
        h('div', { class: 'row-acts fijas' },
          h('button', {
            class: 'row-act', type: 'button', 'aria-label': `Subir ${f.name}`, title: 'Subir',
            onclick: () => S.moveFolder(f.id, -1),
          }, icon('up')),
          h('button', {
            class: 'row-act', type: 'button', 'aria-label': `Bajar ${f.name}`, title: 'Bajar',
            onclick: () => S.moveFolder(f.id, 1),
          }, icon('down')),
          h('button', { class: 'row-act', type: 'button', text: 'ABRIR', onclick: () => openFolderSheet(f) })));
    }))
    : h('div', { class: 'empty', text: 'Ninguna carpeta. Los proyectos van todos juntos.' });

  const carpetaNueva = h('input', {
    class: 'input', type: 'text', placeholder: 'ESTUDIOS', 'aria-label': 'Carpeta nueva', autocomplete: 'off',
    dataset: { keepFocus: 'carpeta-nueva' },
  });
  carpetaNueva.addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter') return;
    const v = carpetaNueva.value.trim();
    if (!v) return;
    e.preventDefault();
    carpetaNueva.value = '';
    const f = await S.createFolder(v);
    if (f) toast(`Carpeta ${f.name} creada.`);
  });

  add(wrap, section('CARPETAS DE PROYECTOS', {
    meta: `${carpetas.length}`,
    body: h('div', {}, filasCarpetas, h('div', { style: 'margin-top:14px' }, carpetaNueva)),
    micro: 'UN ÁREA DE RESPONSABILIDAD, NO UNA FASE. AGRUPAN LA GALERÍA; NO CAMBIAN NADA DEL TRABAJO.',
  }));

  /* --------------------------------- Topes ------------------------------- */

  const cap = h('input', {
    class: 'input', type: 'number', min: '1', max: '20', value: String(S.commitCap()),
  });
  cap.addEventListener('change', () => S.saveSettings({ commitCap: Number(cap.value) || 5 }));

  const alerta = h('input', {
    class: 'input', type: 'number', min: '1', max: '20', value: String(S.postponeAlert()),
  });
  alerta.addEventListener('change', () => S.saveSettings({ postponeAlert: Number(alerta.value) || 3 }));

  add(wrap, section('LO QUE TE APRIETA', {
    body: h('div', { class: 'row2' },
      h('div', { class: 'field' },
        h('label', { class: 'label', text: 'Compromisos máximos por día' }), cap,
        h('div', { class: 'check-note', style: 'margin-top:6px', text: 'Al pasarte, la aplicación te lo dice y te obliga a confirmar.' })),
      h('div', { class: 'field' },
        h('label', { class: 'label', text: 'Aplazamientos antes de exigir decisión' }), alerta,
        h('div', { class: 'check-note', style: 'margin-top:6px', text: 'A partir de ahí la tarea deja de pedir fecha y pide una decisión.' }))),
    micro: 'SUBIRLOS ES MÁS FÁCIL QUE CUMPLIRLOS. PIÉNSALO.',
  }));

  /* -------------------------------- Tarjetas ----------------------------- */

  add(wrap, seccionTarjetas());

  /* -------------------------------- Tablero ------------------------------ */

  const grupo = (S.state.settings && S.state.settings.boardGroup) || 'none';
  add(wrap, section('TABLERO', {
    body: h('div', {},
      h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;align-items:center' },
        h('button', { class: 'btn', type: 'button', text: 'EDITAR COLUMNAS', onclick: openColumnEditor }),
        h('span', { class: 'micro', text: S.visibleColumns().map((c) => c.label).join('  ·  ') })),
      h('div', { class: 'filters', style: 'margin-top:14px' },
        h('span', { class: 'filters-l', text: 'AGRUPAR TARJETAS' }),
        [['none', 'SIN AGRUPAR'], ['project', 'POR PROYECTO'], ['context', 'POR CONTEXTO']].map(([k, l]) => h('button', {
          class: `chip${grupo === k ? ' on' : ''}`, type: 'button', text: l,
          onclick: () => S.saveSettings({ boardGroup: k }),
        })))),
    micro: 'SIN AGRUPAR, LA COLUMNA SIGUIENTE SEPARA LO QUE ES PARA HOY DE LO QUE ESPERA TURNO.',
  }));

  return wrap;
}

/* ------------------------------- Tarjetas --------------------------------- */

/**
 * Cómo se ven las tarjetas del tablero. La vista previa usa una tarea de
 * mentira: se ve el cambio al instante sin tocar ninguna tarea real.
 */
function seccionTarjetas() {
  const pref = S.cardPrefs();
  const proyecto = S.activeProjects()[0] || null;
  const muestra = S.newTask('Llamar a la imprenta para cerrar el presupuesto', {
    id: 'muestra-tarjeta',
    status: S.STATUS.NEXT,
    projectId: proyecto ? proyecto.id : null,
    context: '@teléfono',
    dueDate: today(),
    deadline: addDays(today(), 2),
    reminder: `${addDays(today(), 1)}T09:00`,
    recurrence: { kind: 'weekdays', days: [1, 4] },
    notes: 'Pedir dos opciones: papel reciclado y estucado.',
    isCommitment: true,
    postponeCount: S.postponeAlert(),
    createdAt: new Date(Date.now() - 25 * 86400000).toISOString(),
  });

  const chip = (texto, activo, fn) => h('button', { class: `chip${activo ? ' on' : ''}`, type: 'button', text: texto, onclick: fn });

  const campos = h('div', { class: 'cardcfg-fields' }, S.CARD_FIELDS.map((f) => {
    const c = h('input', { type: 'checkbox' });
    c.checked = !!pref.show[f.key];
    c.addEventListener('change', () => S.saveCardPrefs({ show: { [f.key]: c.checked } }));
    return h('label', { class: 'check' }, c,
      h('span', { class: 'check-text' }, f.label, h('span', { class: 'check-note', text: f.hint })));
  }));

  return section('TARJETAS', {
    body: h('div', { class: 'cardcfg' },
      h('div', { class: 'cardcfg-controls' },
        h('div', { class: 'filters' },
          h('span', { class: 'filters-l', text: 'TAMAÑO' }),
          chip('NORMAL', pref.density === 'normal', () => S.saveCardPrefs({ density: 'normal' })),
          chip('COMPACTA', pref.density === 'compact', () => S.saveCardPrefs({ density: 'compact' }))),
        h('div', { class: 'filters' },
          h('span', { class: 'filters-l', text: 'BOTONES' }),
          chip('AL PASAR EL RATÓN', pref.actions === 'hover', () => S.saveCardPrefs({ actions: 'hover' })),
          chip('SIEMPRE VISIBLES', pref.actions === 'always', () => S.saveCardPrefs({ actions: 'always' }))),
        h('div', { class: 'label', style: 'margin-top:14px', text: 'Qué enseñan' }),
        campos,
        h('button', { class: 'btn btn-sm btn-ghost', type: 'button', text: 'VALORES DE FÁBRICA', onclick: () => S.resetCardPrefs() })),
      h('div', { class: 'cardcfg-preview' },
        h('div', { class: 'label', text: 'Así se ve' }),
        h('div', { class: 'cardcfg-stage' }, taskCard(muestra, { preview: true })),
        h('div', { class: 'check-note', style: 'margin-top:8px', text: 'Lo único y lo que no se negocia se marcan siempre: eso no se esconde.' }))),
    micro: 'UNA TARJETA QUE LO DICE TODO NO DICE NADA.',
  });
}
