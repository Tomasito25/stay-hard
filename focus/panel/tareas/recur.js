/* Lo que se repite: la regla, cuándo toca y cómo se dice. Solo cuentas: ni pantalla ni almacén. */

import { today, iso, addDays, parseISO } from './util.js';

const DIAS_CORTO = ['DOM', 'LUN', 'MAR', 'MIÉ', 'JUE', 'VIE', 'SÁB'];

/** Una regla o nada. Nada de recurrencias a medias en el almacén. */
export function normRecurrence(r) {
  if (!r || typeof r !== 'object') return null;
  if (r.kind === 'daily') return { kind: 'daily' };
  if (r.kind === 'interval') {
    const n = Math.max(1, Math.min(365, Number(r.n) || 1));
    return { kind: 'interval', n };
  }
  if (r.kind === 'weekdays') {
    const days = [...new Set((r.days || []).map(Number).filter((d) => d >= 0 && d <= 6))].sort();
    return days.length ? { kind: 'weekdays', days } : null;
  }
  if (r.kind === 'monthly') {
    const day = Math.max(1, Math.min(28, Number(r.day) || 1));
    return { kind: 'monthly', day };
  }
  return null;
}

/** Siguiente fecha estrictamente posterior a `from`. */
export function nextDate(rule, from = today()) {
  const r = normRecurrence(rule);
  if (!r) return null;
  if (r.kind === 'daily') return addDays(from, 1);
  if (r.kind === 'interval') return addDays(from, r.n);
  if (r.kind === 'weekdays') {
    for (let i = 1; i <= 7; i += 1) {
      const d = addDays(from, i);
      if (r.days.includes(parseISO(d).getDay())) return d;
    }
    return addDays(from, 7);
  }
  const d = parseISO(from);
  const target = new Date(d.getFullYear(), d.getMonth(), r.day);
  if (target <= d) target.setMonth(target.getMonth() + 1);
  return iso(target);
}

/** La primera vez que toca, contando el propio día. Lo de cada día o cada tantos empieza cuando quieras: ya. */
export function firstDate(rule, from = today()) {
  const r = normRecurrence(rule);
  if (!r) return null;
  return r.kind === 'daily' || r.kind === 'interval' ? from : nextDate(r, addDays(from, -1));
}

export function recurrenceLabel(rule) {
  const r = normRecurrence(rule);
  if (!r) return '';
  if (r.kind === 'daily') return 'CADA DÍA';
  if (r.kind === 'interval') return r.n === 7 ? 'CADA SEMANA' : `CADA ${r.n} DÍAS`;
  if (r.kind === 'weekdays') return r.days.map((d) => DIAS_CORTO[d]).join('·');
  return `DÍA ${r.day} DE CADA MES`;
}
