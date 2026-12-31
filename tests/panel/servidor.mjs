/* Un vigilante de mentira con las mismas reglas que focus/tasks.py: revisiones, conflicto y «stale». */
export function servidor(data = {}) {
  const docs = new Map();
  let rev = 1;
  for (const [store, list] of Object.entries(data)) for (const doc of list) docs.set(`${store}/${doc.id}`, { doc: structuredClone(doc), rev });
  const s = {
    posts: [], avisos: [], caido: false,
    hours: { ok: true, tasks: {}, days: {}, capacity: { avg_s: 0, days: 0, done_s: 0, left_s: 0 } },
    get rev() { return rev; },
    doc: (store, id) => docs.get(`${store}/${id}`)?.doc ?? null,
    /** Lo que haría otra ventana. */
    otra(store, doc) { rev += 1; docs.set(`${store}/${doc.id}`, { doc: structuredClone(doc), rev }); },
    async api(method, path, body) {
      if (s.caido) throw new Error('el vigilante no responde');
      if (path === '/api/tasks/hours') return structuredClone(s.hours);
      if (method === 'GET') {
        const out = { tasks: [], projects: [], waitings: [], sessions: [], meta: [] };
        for (const [key, { doc }] of docs) if (doc) out[key.split('/')[0]].push(structuredClone(doc));
        return { ok: true, rev, data: out, hours: structuredClone(s.hours) };
      }
      const { base, puts, dels } = structuredClone(body);
      s.posts.push({ base, puts, dels });
      const filas = [...puts.map((p) => [`${p.store}/${p.value.id}`, p.value]), ...dels.map((d) => [`${d.store}/${d.id}`, null])];
      if (filas.some(([k]) => (docs.get(k)?.rev ?? 0) > base)) return { ok: false, conflict: true, rev, error: 'cambió en otra ventana' };
      const stale = rev > base;
      rev += 1;
      for (const [k, doc] of filas) docs.set(k, { doc, rev });
      return { ok: true, rev, stale };
    },
  };
  globalThis.panel = { api: s.api, toast: (texto, tipo) => { const aviso = [tipo || 'ok', texto]; s.avisos.push(aviso); return { remove: () => aviso.push('quitado') }; }, state: { status: null }, showExpired() {}, SessionExpired: class extends Error {} };
  return s;
}
export const espera = (ms = 5) => new Promise((ok) => { setTimeout(ok, ms); });
