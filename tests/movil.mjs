/*
 * El móvil sin ordenador, sin móvil: lo que hacen Local.java y WatchService.java para el panel, en pequeño.
 * Lo mueve tests/test_alone.py: por la entrada le llegan lo que contestó el vigilante de verdad y una lista
 * de pasos, y por la salida devuelve qué ha contestado el panel a cada uno y el diario que mandaría la app.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const { answer, steps } = JSON.parse(readFileSync(0, 'utf8'));
let now = answer.now * 1000;
Date.now = () => now;
performance.now = () => now;
const RealDate = Date;
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [now])); } static now() { return now; } };

const copy = { rev: answer.tasks.rev, data: answer.tasks.data, asOf: answer.now, copy: Object.fromEntries(Object.entries(answer.copy).map(([k, v]) => [k, v.answer])) };
const diary = { docs: new Map(), sessions: new Map(), posts: [] };
const what = { ...answer.apps };
const use = [];
let widgets = null;
const live = () => {
  const spent = (cat) => use.filter((u) => u[3] === cat).reduce((s, [a, b]) => s + b - a, 0);
  const { daily_s, earn_every_s, max_earned_s, used_s, productive_s } = answer.budget;
  return {
    skew: 0, docs: [...diary.docs.values()], sessions: [...diary.sessions.values()], posts: diary.posts, use, windows: answer.windows, unruled: answer.unruled, what,
    apps: { 'com.instagram.android': 'Instagram', 'com.ichi2.anki': 'Anki', 'com.android.chrome': 'Chrome', 'com.whatsapp': 'WhatsApp' },
    budget: { daily_s, earn_every_s, max_earned_s, used_s: used_s + spent('distracting'), productive_s: productive_s + spent('productive') },
  };
};
const app = {
  link: () => 'no', lost() {}, hurry() {}, today(json) { widgets = JSON.parse(json); },
  look: (held) => JSON.stringify({ stamp: '1', live: live(), ...(held === '1' ? {} : { copy }) }),
  saveDocs(json) {
    for (const row of JSON.parse(json)) {
      const key = `${row[0]}/${row[1]}`;
      if (diary.docs.has(key)) row[3] = diary.docs.get(key)[3];
      diary.docs.set(key, row);
    }
    return true;
  },
  saveSession(json) { const s = JSON.parse(json); diary.sessions.set(String(s.id), s); return true; },
  savePost(json) { const p = JSON.parse(json); diary.posts.push(p); Object.assign(what, p.apps); return true; },
};

(0, eval)(readFileSync(fileURLToPath(new URL('../focus/panel/sin-ordenador.js', import.meta.url)), 'utf8'));
const out = [];
for (const [kind, ...args] of steps) {
  if (kind === 'espera') { now += args[0] * 1000; out.push(null); }
  else if (kind === 'usa') { use.push([now / 1000, now / 1000 + args[1], args[0], what[args[0]]]); now += args[1] * 1000; out.push(null); }
  else if (kind === 'widgets') out.push(widgets);
  else if (kind === 'hoy') out.push(globalThis.sinOrdenador.pending(args[0], args[1], args[2]));
  else out.push(await globalThis.sinOrdenador.answer(app, kind, args[0], args[1]) ?? 'el ordenador');
}
process.stdout.write(JSON.stringify({ out, now: now / 1000, use, diary: { now: now / 1000, docs: [...diary.docs.values()], sessions: [...diary.sessions.values()], posts: diary.posts } }));
