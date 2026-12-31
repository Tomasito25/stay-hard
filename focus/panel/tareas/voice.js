/*
 * La voz de las tareas.
 *
 * Regla única: nunca una frase al azar. Cada línea se deduce de lo que estás haciendo o dejando de
 * hacer. Una frase genérica se vuelve ruido de fondo en tres días; una frase que te ha pillado, no.
 *
 * Y un tema que atraviesa todo: si algo cuesta, es que estás aprendiendo.
 */

import { plural } from './util.js';

/* --------------------------------- Listas -------------------------------- */

export function inboxLine(n) {
  if (n === 0) return 'Nada por decidir. Cabeza despejada.';
  if (n === 1) return 'Una decisión pendiente. Tómala.';
  if (n > 15) return `${n} decisiones sin tomar. Capturar no es trabajar.`;
  if (n > 6) return `${n} cosas esperando a que decidas qué son.`;
  return `${plural(n, 'cosa', 'cosas')} sin ordenar.`;
}

export function nextLine(n) {
  if (n === 0) return 'Ninguna acción definida. Nada avanza solo.';
  if (n > 30) return `${n} acciones. Tener la lista larga no es tenerlo controlado.`;
  if (n > 15) return `${n} acciones. Solo una importa ahora.`;
  return '¿Cuál es la siguiente acción física y concreta?';
}

export function waitingLine(total, vencidas) {
  if (total === 0) return 'No dependes de nadie. Ninguna excusa prestada.';
  if (vencidas > 0) return `${plural(vencidas, 'seguimiento vencido', 'seguimientos vencidos')}. Delegar no es olvidar.`;
  return 'Lo que no depende de ti sigue siendo responsabilidad tuya.';
}

export function somedayLine(n) {
  if (n === 0) return 'Nada aparcado. Todo lo que tienes, lo tienes delante.';
  if (n > 25) return `${n} cosas que dijiste que quizá. Casi todas son un no.`;
  if (n > 10) return `${n} ideas guardadas. Guardar no cuesta nada; por eso se acumulan.`;
  return 'Ideas que no reclaman acción hoy.';
}

export function notesLine(total, fijadas) {
  if (total === 0) return 'El archivo está vacío. Lo que no es acción también necesita un sitio.';
  if (fijadas > 0) return `${fijadas} fijada${fijadas === 1 ? '' : 's'} de ${total}. Lo que consultas, arriba.`;
  if (total > 40) return `${total} anotaciones. Guardar es fácil; consultar es lo que cuenta.`;
  return 'Información, no trabajo. Aquí no hay nada que hacer.';
}

export const emptyBoard = () => 'Tablero vacío. Captura algo y decide qué es.';

/* -------------------------------- Revisión ------------------------------- */

export function reviewLine(rate) {
  if (rate === null) return 'Todavía no te has comprometido a nada medible.';
  if (rate === 100) return 'Cumpliste todo lo que dijiste. Sube el listón.';
  if (rate >= 80) return 'Casi todo. La diferencia está en lo que evitaste.';
  if (rate >= 50) return 'La mitad de tu palabra vale. La otra mitad, no.';
  return 'Dijiste una cosa e hiciste otra. Ese es el dato.';
}

/* ------------------------------- Lo que cuesta ---------------------------- */

/** Al cerrar una tarea. Lo que costó se nombra; lo fácil, no se celebra. */
export function doneLine(t, hechasHoy = 0) {
  const veces = (t && t.postponeCount) || 0;
  if (t && t.isOneThing) return 'Era lo único. Hecho.';
  if (veces >= 3) return 'Llevabas tiempo huyendo de ella. Ya no está.';
  if (veces >= 1) return 'La esquivaste y aun así la has terminado.';
  if (hechasHoy === 1) return 'La primera del día.';
  if (hechasHoy >= 5) return `Van ${hechasHoy}. No aflojes.`;
  return '';
}

/** Al intentar mover una fecha. Cuanto más se ha movido, menos se escucha. */
export function postponeLine(t) {
  const veces = (t && t.postponeCount) || 0;
  if (veces >= 3) return 'Esto ya lo has negociado antes. Perdiste todas las veces.';
  if (veces >= 1) return 'Moverla otra vez no la hace más pequeña.';
  if (t && (t.isCommitment || t.isOneThing)) return 'Esto ya lo habías decidido.';
  return 'Luego es donde van a morir las cosas.';
}

/** La antigüedad de una tarjeta, en voz alta cuando ya pesa. */
export function ageLine(dias) {
  if (dias >= 60) return 'SE PUDRE';
  if (dias >= 21) return 'SE ENFRÍA';
  return '';
}

/* -------------------------------- Hábitos -------------------------------- */

export function habitDoneLine(racha) {
  if (racha >= 30) return `${racha} días. Esto ya eres tú.`;
  if (racha >= 7) return `${racha} seguidos. No te acomodes.`;
  if (racha >= 2) return `${racha} seguidos. Mañana otra vez.`;
  return 'Mañana, otra vez.';
}

export const habitSlipLine = () => 'Has caído. Vale. No caigas dos veces.';
