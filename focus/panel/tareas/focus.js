/* Empezar una tarea es empezar una sesión de STAY HARD: bloquea la distracción y apunta las horas sola. */

import * as S from './store.js';

/** Devuelve si ha empezado. Si ya hay otra en marcha, el vigilante lo dice y aquí no pasa nada. */
export async function open(id) {
  const t = S.byId(id);
  if (!t) return false;
  const session = { mode: 'timer', minutes: S.minutesToGo(t), name: t.title.slice(0, 60), task_id: t.id };
  const ok = await globalThis.panel.runAction({ kind: 'session_start', session });
  if (ok) location.hash = '#hoy';
  return ok;
}

/** La sesión en marcha, o null. */
export const session = () => {
  const info = globalThis.panel.state.sessionInfo;
  return (info && info.session) || null;
};
