// El panel en el móvil cuando no hay ordenador. La app Android guarda la última copia de todo y un
// diario de lo que haces mientras; aquí se contesta con las dos cosas lo mismo que contestaría el
// vigilante, y al volver él junta el diario con lo suyo (focus/reunite.py).
//
// Las sesiones siguen las reglas de focus/sessions.py y focus/actions.py: si cambias una, cambia la otra.
"use strict";

(() => {
  const NEEDS = "Eso solo se puede con el ordenador encendido y conectado.";
  const FULL = "el móvil no ha podido guardarlo: puede que no le quede sitio";
  const COUNTED = ["productive", "neutral", "distracting", "blocked"];
  const RANK = { productive: 0, neutral: 1, distracting: 2, blocked: 3 };
  const WORDS = { productive: "productivo", neutral: "neutral", distracting: "distracción", blocked: "prohibido" };
  const STOPWATCH_MAX_S = 12 * 3600;
  const SESSION = "tu sesión «";
  const SCHEDULE = "el horario «";
  const nap = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const no = (error, more) => ({ ok: false, error, ...more });
  const two = (n) => String(n).padStart(2, "0");
  const dayOf = (date) => `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
  const shift = (key, days) => { const d = new Date(`${key}T12:00:00`); d.setDate(d.getDate() + days); return dayOf(d); };
  const hhmm = (ts) => { const d = new Date(ts * 1000); return `${two(d.getHours())}:${two(d.getMinutes())}`; };
  const round1 = (x) => String(Math.round(x * 100) / 100);
  function duration(seconds) { // como format_duration
    const s = Math.max(0, Math.round(seconds));
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60);
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${two(m % 60)} min`;
  }

  // ---- lo que se sabe ------------------------------------------------------------------------------
  let kept = null; // la copia, que solo se vuelve a leer si ha cambiado

  function look(app) {
    const text = app.look(kept ? kept.stamp : "");
    if (!text) return null;
    const { stamp, live, copy } = JSON.parse(text);
    if (copy) kept = { ...copy, stamp };
    return { app, now: Date.now() / 1000 + live.skew, ...kept, live }; // las horas, con el reloj del ordenador
  }

  // ---- tareas ----------------------------------------------------------------------------------------
  function docs(c) {
    const data = clone(c.data);
    for (const [store, id, mine] of c.live.docs) {
      data[store] = data[store].filter((d) => d.id !== id);
      if (mine) data[store].push(clone(mine));
    }
    return data;
  }

  function saveDocs(c, body) {
    if (body.base < c.rev) return { ok: false, conflict: true, rev: c.rev }; // la copia es más nueva que lo que se ve
    const was = (store, id) => c.data[store].find((d) => d.id === id) || null;
    const rows = [...(body.puts || []).map(({ store, value }) => [store, value.id, value, was(store, value.id)]), ...(body.dels || []).map(({ store, id }) => [store, id, null, was(store, id)])];
    if (!c.app.saveDocs(JSON.stringify(rows))) return no(FULL);
    const after = look(c.app);
    c.app.today(JSON.stringify(pending(docs(after), hours(after).tasks, after.now)));
    return { ok: true, rev: c.rev, stale: false };
  }

  // Lo de hoy y los próximos días para los widgets: `pending` de focus/agenda.py, con los mismos ejemplos (hoy.json).
  function pending(data, spent, now) {
    const DAY = /^\d{4}-\d\d-\d\d$/;
    const MOMENT = /^\d{4}-\d\d-\d\dT\d\d:\d\d$/;
    const only = (pattern, value) => (typeof value === "string" && pattern.test(value) ? value : null);
    const count = (value) => (Number.isInteger(value) && value > 0 ? value : 0);
    const today = dayOf(new Date(now * 1000));
    const last = shift(today, 6);
    const first = (rule) => { // `firstDate` de store.js, para lo que se repite ciertos días
      const days = [0, 1, 2, 3, 4, 5, 6].map((n) => shift(today, n));
      if (rule && rule.kind === "weekdays" && Array.isArray(rule.days)) return days.find((d) => rule.days.includes(new Date(`${d}T12:00:00`).getDay())) || null;
      if (!rule || rule.kind !== "monthly") return null;
      const day = two(Math.max(1, Math.min(28, count(rule.day))));
      return `${(today.slice(8) <= day ? today : shift(`${today.slice(0, 8)}28`, 4)).slice(0, 8)}${day}`;
    };
    const projects = new Map(data.projects.map((p) => [p.id, p]));
    const paused = (p) => p && p.status === "paused" && (only(DAY, p.pausedUntil) || "9999") > today;
    const tasks = data.tasks.filter((t) => !t.completed && t.status !== "done");
    const plan = data.meta.find((m) => m.id === "plan" && m.day === today);
    const order = ((plan && plan.items) || []).map((item) => item.id);
    const turn = new Map();
    for (const t of tasks) {
      const step = count(t.step);
      if (t.projectId && step && t.status !== "someday" && t.status !== "reference") turn.set(t.projectId, Math.min(step, turn.get(t.projectId) || step));
    }
    const rows = [];
    for (const t of tasks) {
      if (!["inbox", "next", "scheduled"].includes(t.status) || paused(projects.get(t.projectId))) continue;
      const one = !!t.isOneThing;
      const promised = !!t.isCommitment;
      const due = only(DAY, t.dueDate);
      const at = only(MOMENT, t.reminder);
      if (t.projectId && count(t.step) > (turn.get(t.projectId) || 0) && !one && !(promised && due)) continue;
      const limit = only(DAY, t.deadline);
      const rule = t.recurrence;
      const always = !due && (promised || (!!rule && ["daily", "interval"].includes(rule.kind)));
      const given = [limit, at && at.slice(0, 10) >= today ? at.slice(0, 10) : null, first(rule)].filter(Boolean).sort();
      const day = due || (always ? null : given[0] || null);
      if ((!always && !day) || (day || today) > last) continue;
      const when = day && day > today ? day : today;
      const pressing = (due && due < today) || (limit && limit <= when);
      const total = count(t.minutes) || 30;
      const left = total - Math.floor((spent[t.id] || 0) / 60 + 0.5);
      const place = one ? -1 : order.includes(t.id) ? order.indexOf(t.id) : order.length;
      const key = [when, place, one ? 0 : 1, pressing ? 0 : 1, promised ? 0 : 1, String(t.createdAt || "")];
      rows.push([key, {
        id: t.id, title: String(t.title || "").slice(0, 200), project: String((projects.get(t.projectId) || {}).name || "").slice(0, 80),
        day, only: !due && !always && day !== limit, at, minutes: left >= 5 ? left : Math.min(total, 15), guessed: !count(t.minutes),
      }]);
    }
    const before = (a, b) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; return 0; };
    rows.sort((a, b) => before(a[0], b[0]));
    const done = data.tasks.filter((t) => t.completed && t.completedAt && dayOf(new Date(t.completedAt)) === today).length;
    return { day: today, done, tasks: rows.map(([, row]) => row) };
  }

  // ---- sesiones -----------------------------------------------------------------------------------------
  function blocks(p) {
    const out = [];
    for (let i = 1; i <= p.cycles; i++) {
      out.push({ kind: "work", seconds: p.work_minutes * 60, number: i, long: false });
      if (i === p.cycles) break;
      const long = i % p.long_break_every === 0;
      out.push({ kind: "break", seconds: (long ? p.long_break_minutes : p.short_break_minutes) * 60, number: i, long });
    }
    return out;
  }

  const pausedFor = (s, now) => s.paused_s + (s.pause_started === null ? 0 : Math.max(0, Math.min(now, s.pause_until ?? now) - s.pause_started));
  const active = (s, now) => Math.max(0, now - s.started_at - pausedFor(s, now));
  const limit = (s) => s.planned_s ?? STOPWATCH_MAX_S;
  const naturalEnd = (s, now) => s.started_at + limit(s) + pausedFor(s, now);
  const endsAt = (s, now) => (s.planned_s === null ? null : naturalEnd(s, now));

  function phase(s, now) {
    const made = (kind, left_s, number = 1, total = 1, long = false) => ({ kind, number, total, left_s, long });
    if (s.pause_started !== null && !s.pause_auto) return made("paused", Math.max(0, (s.pause_until ?? now) - now));
    const frozen = s.pause_started !== null;
    const elapsed = active(s, now);
    if (s.mode === "pomodoro" && s.pomodoro) {
      let offset = 0;
      for (const b of blocks(s.pomodoro)) {
        if (elapsed < offset + b.seconds) return made(frozen ? "frozen" : b.kind, offset + b.seconds - elapsed, b.number, s.pomodoro.cycles, b.long);
        offset += b.seconds;
      }
      return made("done", 0, s.pomodoro.cycles, s.pomodoro.cycles);
    }
    if (s.planned_s !== null) return made(frozen ? "frozen" : s.planned_s > elapsed ? "work" : "done", Math.max(0, s.planned_s - elapsed));
    return made(frozen ? "frozen" : "work", null);
  }

  function describe(s) {
    const what = s.mode === "timer" ? `temporizador de ${round1(s.planned_s / 60)} min`
      : s.mode === "pomodoro" ? `pomodoro ${s.pomodoro.cycles}×${round1(s.pomodoro.work_minutes)} min`
        : `cronómetro${s.min_s ? ` (mínimo ${round1(s.min_s / 60)} min)` : ""}`;
    return `«${s.name}»: ${what}, perfil ${s.profile}, ${s.rigidity}${s.away ? ", lejos del ordenador" : ""}`;
  }

  const shown = (s, now) => ({
    ...s, elapsed_s: Math.round(active(s, now)), ends_at: endsAt(s, now), phase: phase(s, now),
    frozen_since: s.pause_auto ? s.pause_started : null, description: describe(s),
  });

  function row(s, now) {
    const end = s.ended_at ?? now;
    return {
      id: s.id, task_id: s.task_id, name: s.name, mode: s.mode, profile: s.profile, rigidity: s.rigidity, started_at: s.started_at,
      ended_at: s.ended_at, end_reason: s.end_reason, active_s: Math.max(0, end - s.started_at - s.paused_s), pauses: s.pauses_used, summary: null, summary_text: null,
    };
  }

  /** Lo que ha pasado solo desde la última vez: se acabó la pausa, se acabó la sesión. */
  function settle(s, now) {
    if (s.ended_at !== null) return s;
    const out = { ...s, pauses: [...(s.pauses || [])] };
    if (out.pause_started !== null && out.pause_until !== null && out.pause_until <= now) endPause(out, out.pause_until);
    if (out.pause_started === null && active(out, now) >= limit(out)) {
      out.ended_at = naturalEnd(out, now);
      out.end_reason = out.planned_s !== null ? "completada" : "limite";
    }
    return out;
  }

  function endPause(s, at) {
    s.paused_s += Math.max(0, at - s.pause_started);
    if (!s.pause_auto) s.pauses = s.pauses.map((p) => (p[1] === null ? [p[0], at, p[2]] : p));
    Object.assign(s, { pause_started: null, pause_until: null, pause_auto: false });
  }

  /** Las que hay en el móvil: las del diario y, si no la ha tocado, la que estaba en marcha en el ordenador. */
  function sessions(c) {
    const mine = c.live.sessions.map((s) => settle(s, c.now));
    const his = c.copy["/api/session"].session;
    if (his && !mine.some((s) => s.pc === his.id || Math.abs(s.started_at - his.started_at) < 0.001)) {
      const s = { ...his, pc: his.id, pause_auto: his.frozen_since !== null, ended_at: null, end_reason: null, pauses: [] };
      mine.unshift(settle(s, c.now));
    }
    return mine;
  }

  const current = (c) => sessions(c).find((s) => s.ended_at === null) || null;

  function keep(c, s) {
    // En pausa no bloquea; al acabarse la pausa, sigue sola aunque el panel esté cerrado.
    const from = s.pause_started !== null && !s.pause_auto ? Math.max(c.now, s.pause_until) : s.started_at;
    const window = s.ended_at === null ? { label: `${SESSION}${s.name}»`, profile: s.profile, start: from, end: naturalEnd(s, Math.max(c.now, from)) } : null;
    if (!c.app.saveSession(JSON.stringify({ ...s, window }))) throw new Error(FULL);
  }

  function build(params, c) {
    const config = c.copy["/api/config"];
    const d = config.sessions;
    const number = (key, fallback) => {
      const value = params[key] === undefined || params[key] === null || params[key] === "" ? fallback : Number(params[key]);
      if (!Number.isFinite(value)) throw new Error(`«${params[key]}» no es un número`);
      return value;
    };
    const mode = params.mode || d.default_mode;
    const profile = params.profile || d.default_profile;
    if (!config.profiles.some((p) => p.name === profile)) throw new Error(`no existe el perfil «${profile}»`);
    const s = {
      id: `movil-${Math.round(c.now * 1000)}`, pc: null, mode, profile, rigidity: params.rigidity || d.default_rigidity, started_at: c.now, planned_s: null, min_s: 0,
      delay_minutes: number("delay_minutes", d.delay_minutes), challenge: params.challenge || d.challenge || null, pomodoro: null, paused_s: 0, pause_started: null,
      pause_until: null, pause_auto: false, pauses_used: 0, pauses: [], ended_at: null, end_reason: null, task_id: params.task_id || null, away: params.away === true,
      name: String(params.name || { timer: "Focus", stopwatch: "Cronómetro", pomodoro: "Pomodoro" }[mode]).trim().slice(0, 60),
    };
    if (mode === "timer") {
      const minutes = number("minutes", d.default_minutes);
      if (minutes < 1 || minutes > 720) throw new Error("el temporizador debe durar entre 1 y 720 minutos");
      s.planned_s = minutes * 60;
    } else if (mode === "pomodoro") {
      const cycles = number("cycles", d.pomodoro.cycles);
      const work = number("minutes", d.pomodoro.work_minutes);
      if (!Number.isInteger(cycles)) throw new Error("el número de pomodoros tiene que ser entero");
      if (cycles < 1 || cycles > 20 || work < 1 || work > 240) throw new Error("un pomodoro tiene de 1 a 20 ciclos de 1 a 240 minutos");
      s.pomodoro = { ...d.pomodoro, cycles, work_minutes: work };
      s.planned_s = sum(blocks(s.pomodoro).map((b) => b.seconds));
    } else {
      s.min_s = number("min_minutes", d.stopwatch_min_minutes) * 60;
      if (s.min_s < 0 || s.min_s > 720 * 60) throw new Error("el mínimo del cronómetro debe estar entre 0 y 720 minutos");
    }
    return s;
  }

  /** Lo que cuesta terminarla ahora. */
  function cost(s, c) {
    const made = (kind, more) => ({ kind, reason: "", seconds: 0, challenge: null, ...more });
    if (s.mode === "stopwatch") {
      const done = active(s, c.now);
      return done < s.min_s ? made("refused", { reason: `te comprometiste a ${duration(s.min_s)} como mínimo: faltan ${duration(s.min_s - done)}` }) : made("free");
    }
    if (s.rigidity === "locked") return made("refused", { reason: `«${s.name}» es locked: acaba a las ${hhmm(endsAt(s, c.now))}, no antes` });
    if (s.rigidity === "none") return made("free");
    if (s.rigidity === "delay") return made("wait", { seconds: s.delay_minutes * 60 });
    return made("challenge", { challenge: s.challenge || c.copy["/api/config"].friction.config_challenge });
  }

  function sessionInfo(c) {
    const s = current(c);
    const { max_pauses, max_pause_minutes } = c.copy["/api/config"].sessions;
    const ended = sessions(c).filter((x) => x.ended_at !== null).sort((a, b) => b.ended_at - a.ended_at)[0];
    return {
      ok: true, now: c.now, session: s && shown(s, c.now), stop: s && cost(s, c), last: ended ? row(ended, c.now) : c.copy["/api/session"].last,
      limits: { max_pauses, max_pause_minutes },
    };
  }

  function stop(c, s, challenged) {
    const done = s.mode === "stopwatch" && active(s, c.now) >= s.min_s;
    if (s.pause_started !== null) endPause(s, Math.min(c.now, s.pause_until ?? c.now));
    Object.assign(s, { ended_at: c.now, end_reason: done ? "completada" : "parada", ...(challenged && { challenged }) });
    keep(c, s);
    const lasted = duration(active(s, c.now));
    return done ? `Hecho: «${s.name}», ${lasted}. Eso ya no te lo quita nadie.` : `Te has rendido en «${s.name}» a los ${lasted}. Queda registrado.`;
  }

  function start(c, action) {
    const did = (message) => ({ ok: true, done: true, message });
    const s = current(c);
    if (action.kind === "session_start") {
      if (s) return no(`ya hay una sesión en marcha (${describe(s)}): párala o espera a que acabe`);
      const made = build(action.session || {}, c);
      keep(c, made);
      return did(`Sesión en marcha: ${describe(made)}.${made.planned_s === null ? "" : ` Acaba a las ${hhmm(endsAt(made, c.now))}.`}`);
    }
    if (!String(action.kind).startsWith("session_")) return no(NEEDS);
    if (!s) return no("no hay ninguna sesión en marcha");
    if (action.kind === "session_extend") {
      if (s.mode !== "timer") return no("solo se puede alargar un temporizador");
      const minutes = Number(action.minutes) || 10;
      s.planned_s += minutes * 60;
      keep(c, s);
      return did(`«${s.name}» alargada ${round1(minutes)} min: acaba a las ${hhmm(endsAt(s, c.now))}.`);
    }
    if (action.kind === "session_resume") {
      if (s.pause_started === null) return no("la sesión no está en pausa");
      endPause(s, c.now);
      keep(c, s);
      return did(`De vuelta a «${s.name}».`);
    }
    if (action.kind === "session_pause") {
      const { max_pauses: most, max_pause_minutes: longest } = c.copy["/api/config"].sessions;
      if (s.pause_started !== null && !s.pause_auto) return no("la sesión ya está en pausa");
      if (!most) return no("config.yaml no permite pausas (sessions.max_pauses: 0)");
      if (s.pauses_used >= most) return no(`ya has gastado ${most === 1 ? "la única pausa" : `las ${most} pausas`} de esta sesión`);
      const minutes = Number(action.minutes) || longest;
      if (minutes <= 0 || minutes > longest) return no(`una pausa dura como mucho ${round1(longest)} minutos`);
      if (s.pause_auto) endPause(s, c.now);
      Object.assign(s, { pause_started: c.now, pause_until: c.now + minutes * 60, pauses_used: s.pauses_used + 1, pauses: [...s.pauses, [c.now, null, minutes]] });
      keep(c, s);
      const left = most - s.pauses_used;
      return did(`Pausa de ${round1(minutes)} min (${left === 0 ? "no te quedan más" : left === 1 ? "te queda 1" : `te quedan ${left}`}). Mientras dura, la sesión no bloquea.`);
    }
    if (action.kind !== "session_stop") return no(NEEDS);
    const price = cost(s, c);
    if (price.kind === "refused") return no(price.reason, { refused: true });
    if (price.kind === "free") return did(stop(c, s));
    let steps = [{ kind: "wait", seconds: price.seconds }];
    if (price.kind === "challenge") {
      const dearer = c.copy.surrender || [];
      if (!dearer.length) return no(NEEDS);
      steps = dearer[Math.min(dearer.length - 1, c.live.sessions.filter((x) => x.challenged).length)];
    }
    const t = performance.now() / 1000;
    trial = {
      id: `movil-${Math.round(t * 1000)}`, session: s.started_at, steps, index: 0, tries: 0, since: t, seen: t, challenged: price.kind === "challenge",
      description: `rendirte en «${s.name}» antes de tiempo`, challenge: price.challenge || `espera de ${round1(price.seconds / 60)} min`,
    };
    return { ok: true, session: trialShown() };
  }

  // ---- los desafíos, como en focus/actions.py ------------------------------------------------------------
  let trial = null;

  function trialShown() {
    const { answers, min_s, ...step } = trial.steps[trial.index];
    return { id: trial.id, description: trial.description, challenge: trial.challenge, step: { ...step, number: trial.index + 1, total: trial.steps.length } };
  }

  function distance(a, b) {
    let previous = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      const now = [i];
      for (let j = 1; j <= b.length; j++) now.push(Math.min(previous[j] + 1, now[j - 1] + 1, previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)));
      previous = now;
    }
    return previous[b.length];
  }

  /** Qué está mal en la respuesta, o null si está bien. */
  function wrong(step, answer) {
    if (step.kind === "copy_text") {
      const [want, got] = [step.text, String(answer || "")].map((t) => t.trim().split(/\s+/).join(" "));
      const errors = distance(want, got);
      const allowed = Math.max(2, Math.floor(want.length * 0.02));
      return errors <= allowed ? null : `hay ${errors} letras distintas al original (se perdonan ${allowed})`;
    }
    const given = Array.isArray(answer) ? answer : [];
    if (given.length !== step.answers.length) return `faltan respuestas (${given.length} de ${step.answers.length})`;
    const bad = step.answers.filter((want, i) => String(given[i]).trim() === "" || Number(given[i]) !== want).length;
    return bad ? `${bad} de ${step.answers.length} cuentas están mal` : null;
  }

  function step(c, body) {
    if (!trial || body.id !== trial.id) return no("no hay ningún desafío en curso con ese número: empieza otra vez");
    const t = performance.now() / 1000;
    const s = trial.steps[trial.index];
    const waiting = s.kind === "wait";
    const lose = (why) => { trial = null; return no(why, { failed: true }); };
    if (t - trial.seen > (waiting ? 20 : 300)) return lose(`desafío perdido: ${waiting ? "dejaste de estar en la ventana durante la espera" : "pasó demasiado tiempo"}. Empieza otra vez.`);
    trial.seen = t;
    const elapsed = t - trial.since;
    if (waiting) {
      if (elapsed < s.seconds) return { ok: true, wait_s: Math.round((s.seconds - elapsed) * 10) / 10 };
    } else {
      const bad = elapsed >= s.min_s ? wrong(s, body.answer) : s.kind === "copy_text" ? "demasiado rápido: eso es pegar, no escribir" : "demasiado rápido: nadie resuelve las cuentas tan deprisa";
      if (bad) {
        trial.tries += 1;
        return trial.tries >= 3 ? lose(`${bad}. Tres fallos: desafío perdido.`) : no(`${bad}. Te quedan ${3 - trial.tries} intentos.`, { retry: true });
      }
    }
    Object.assign(trial, { index: trial.index + 1, tries: 0, since: t });
    if (trial.index < trial.steps.length) return { ok: true, session: trialShown() };
    const { session, challenged } = trial;
    trial = null;
    const running = current(c);
    if (!running || running.started_at !== session) return no("desafío superado, pero esa sesión ya terminó", { failed: true });
    return { ok: true, done: true, message: stop(c, running, challenged) };
  }

  // ---- el tiempo ---------------------------------------------------------------------------------------------
  /** Hoy: de cuándo a cuándo va y cuántos días han pasado desde la copia. */
  function today(c) {
    const { day, start: from, end } = c.copy["/api/stats/day"];
    const at = new Date(from * 1000);
    const next = () => { const d = new Date(at); d.setDate(d.getDate() + 1); return d; };
    let passed = 0;
    while (next() / 1000 <= c.now && passed < 4000) { at.setDate(at.getDate() + 1); passed += 1; }
    return { key: shift(day, passed), start: passed ? at / 1000 : from, end: passed ? next() / 1000 : end, passed };
  }

  /** Lo usado en el móvil desde la copia, dentro de ese rato. */
  const used = (c, from, to) => c.live.use.map(([a, b, app, what]) => [Math.max(a, from), Math.min(b, to), app, what]).filter(([a, b]) => b > a);

  function addUp(totals, pieces) {
    const out = { ...totals };
    for (const [a, b, , what] of pieces) out[what] = (out[what] || 0) + b - a;
    return out;
  }

  const labelOf = (c, app) => `${c.live.apps[app] || app} (móvil)`;

  function top(c, was, pieces) {
    const rows = new Map(was.map((r) => [`${r.name}|${r.category}`, { ...r }]));
    for (const [a, b, app, what] of pieces) {
      const key = `${app}|${what}`;
      const found = rows.get(key) || { name: app, label: labelOf(c, app), category: what, seconds: 0 };
      rows.set(key, { ...found, seconds: found.seconds + b - a });
    }
    return [...rows.values()].map((r) => ({ ...r, seconds: Math.round(r.seconds) })).sort((a, b) => b.seconds - a.seconds).slice(0, 8);
  }

  function budgetOf(c, key, totals) {
    const b = c.live.budget;
    const spent = totals.distracting || 0;
    const worked = totals.productive || 0;
    const earned = b.earn_every_s > 0 ? Math.min(b.max_earned_s, Math.floor(worked / b.earn_every_s) * 60) : 0;
    const total = b.daily_s + earned;
    return {
      day: key, used_s: Math.round(spent), productive_s: Math.round(worked), earned_s: Math.round(earned), total_s: Math.round(total), remaining_s: Math.round(Math.max(0, total - spent)),
      percent: spent <= 0 ? 0 : total <= 0 ? 100 : Math.round((spent / total) * 1000) / 10, exhausted: spent >= total, nothing_yet: total <= 0 && spent <= 0,
    };
  }

  /** El ocio de hoy lo lleva la app, que es quien bloquea con él. */
  const budget = (c) => budgetOf(c, today(c).key, { distracting: c.live.budget.used_s, productive: c.live.budget.productive_s });

  function sessionsOf(c, from, to, was) {
    const mine = sessions(c).filter((s) => s.started_at >= from && s.started_at < to);
    return [...was.filter((r) => !mine.some((s) => s.pc === r.id)), ...mine.map((s) => row(s, c.now))].sort((a, b) => a.started_at - b.started_at);
  }

  function statsDay(c) {
    const t = today(c);
    const was = c.copy["/api/stats/day"];
    const base = t.passed ? { totals: {}, timeline: [], top_apps: [], top_domains: [], sessions: [] } : was;
    const pieces = used(c, t.start, t.end);
    const timeline = clone(base.timeline);
    for (const [a, b, app, what] of pieces.filter(([, , , w]) => COUNTED.includes(w))) {
      const last = timeline.at(-1);
      if (last && last.category === what && a - last.end < 60) Object.assign(last, { end: Math.max(last.end, b), seconds: Math.round(last.seconds + b - a) });
      else timeline.push({ start: a, end: b, category: what, seconds: Math.round(b - a), top: [labelOf(c, app)] });
    }
    return {
      ok: true, day: t.key, today: true, start: t.start, end: t.end, now: c.now, totals: addUp(base.totals, pieces), budget: budget(c), timeline,
      top_apps: top(c, base.top_apps, pieces), top_domains: base.top_domains, sessions: sessionsOf(c, t.start, t.end, base.sessions),
    };
  }

  function statsWeek(c) {
    const t = today(c);
    const was = c.copy["/api/stats/week"];
    const known = new Map(was.days.map((d) => [d.day, d]));
    const days = [];
    for (let back = 6; back >= 0; back--) {
      const key = shift(t.key, -back);
      const old = known.get(key);
      const from = new Date(t.start * 1000);
      from.setDate(from.getDate() - back);
      const to = new Date(from);
      to.setDate(to.getDate() + 1);
      const totals = addUp(old ? old.totals : {}, used(c, from / 1000, to / 1000));
      const mine = sessions(c).filter((s) => s.started_at >= from / 1000 && s.started_at < to / 1000 && !(s.pc !== null && old));
      days.push({
        day: key, weekday: (new Date(`${key}T12:00:00`).getDay() + 6) % 7, today: !back, future: false, totals, budget: back ? budgetOf(c, key, totals) : budget(c),
        sessions: (old ? old.sessions : 0) + mine.length, sessions_done: (old ? old.sessions_done : 0) + mine.filter((s) => s.end_reason === "completada").length,
        focus_s: Math.round((old ? old.focus_s : 0) + sum(mine.map((s) => row(s, c.now).active_s))),
      });
    }
    return { ok: true, days, top_apps: top(c, was.top_apps, used(c, 0, c.now)), top_domains: was.top_domains };
  }

  function statsExtra(c) {
    const t = today(c);
    const was = c.copy["/api/stats/extra"];
    const week = statsWeek(c).days;
    const goal_s = prefs(c).prefs.goal_hours * 3600;
    const streak = { ...was.streak, goal: was.streak.goal - (was.streak.goal_today ? 1 : 0), budget: was.streak.budget - (was.streak.budget_today ? 1 : 0) };
    let productive = 0;
    for (const d of week.slice(-1 - Math.min(6, t.passed))) { // desde el día de la copia hasta hoy
      productive = d.totals.productive || 0;
      const met = productive >= goal_s;
      const inside = d.budget.used_s <= d.budget.total_s;
      Object.assign(streak, { goal: met ? streak.goal + 1 : d.today ? streak.goal : 0, budget: inside ? streak.budget + 1 : d.today ? streak.budget : 0, goal_today: met, budget_today: inside });
      streak.goal_best = Math.max(streak.goal_best, streak.goal);
    }
    const compare = t.passed ? { yesterday_s: 0, yesterday_data: false, avg_s: null, avg_days: 0 } : was.compare;
    return { ...was, day: t.key, goal_s, productive_s: Math.round(productive), streak, compare: { ...compare, elapsed_s: Math.round(c.now - t.start), today_s: Math.round(productive) } };
  }

  function hours(c) {
    const was = c.copy["/api/tasks/hours"];
    const tasks = { ...was.tasks };
    const days = { ...was.days };
    const then = c.copy["/api/session"].now;
    for (const s of sessions(c)) {
      const more = active(s, s.ended_at ?? c.now) - (s.pc === null ? 0 : active(c.copy["/api/session"].session || s, then));
      const key = dayOf(new Date(s.started_at * 1000));
      days[key] = Math.max(0, (days[key] || 0) + more);
      if (s.task_id) tasks[s.task_id] = Math.max(0, (tasks[s.task_id] || 0) + more);
    }
    const t = today(c);
    const done_s = c.live.budget.productive_s;
    return { ok: true, tasks, days, capacity: { ...was.capacity, done_s, left_s: Math.round(Math.max(0, Math.min(was.capacity.avg_s - done_s, t.end - c.now))) } };
  }

  // ---- reglas ---------------------------------------------------------------------------------------------------
  const nameIn = (label, before) => label.slice(before.length, -1);

  function scheduleList(c) {
    const windows = c.live.windows.filter((w) => w.label.startsWith(SCHEDULE));
    return c.copy["/api/schedules"].schedules.map((s) => {
      const mine = windows.filter((w) => nameIn(w.label, SCHEDULE) === s.name);
      const on = mine.find((w) => w.start <= c.now && c.now < w.end);
      const next = mine.find((w) => w.start > c.now);
      return { ...s, active_until: on ? on.end : null, skipped: s.skipped && !on, next_start: next ? next.start : null };
    });
  }

  function status(c) {
    const list = scheduleList(c);
    const next = list.filter((s) => s.next_start !== null).sort((a, b) => a.next_start - b.next_start)[0];
    const s = current(c);
    return {
      ...c.copy["/api/status"], now: c.now, activity: null, phone: null, budget: budget(c), session: s && shown(s, c.now), tasks_rev: c.rev,
      schedules: {
        active: list.filter((x) => x.active_until !== null).map(({ id, name, active_until: until, rigidity, profile }) => ({ id, name, until, rigidity, profile })),
        next: next ? { id: next.id, name: next.name, start: next.next_start } : null, count: list.length,
      },
      alone: { since: c.asOf, trying: c.app.link() === "probando" },
    };
  }

  const asked = (c, path) => c.live.posts.filter((p) => p.path === path).map((p) => p.body);
  const labelled = (c) => [...asked(c, "/api/classify"), ...asked(c, "/api/classify/many").flatMap((b) => b.items)];

  function config(c) {
    const was = c.copy["/api/config"];
    const more = (kind, list) => [...new Set([...list, ...labelled(c).filter((x) => x.kind === kind && x.category === "blocked").map((x) => x.value)])];
    return { ...was, blocked: { domains: [...new Set([...more("domain", was.blocked.domains), ...asked(c, "/api/block/add").map((b) => b.domain)])], apps: more("app", was.blocked.apps) } };
  }

  function prefs(c) {
    const was = c.copy["/api/prefs"];
    return { ...was, prefs: Object.assign({}, was.prefs, ...asked(c, "/api/prefs").map((b) => b.prefs)), today: today(c).key };
  }

  function unclassified(c) {
    const was = c.copy["/api/unclassified"];
    const t = today(c);
    const gone = new Set(labelled(c).map((x) => `${x.kind}:${String(x.value).toLowerCase()}`));
    const items = new Map(was.items.map((i) => [`${i.kind}:${i.value.toLowerCase()}`, { ...i, today: t.passed ? 0 : i.today }]));
    for (const [a, b, app] of used(c, 0, c.now)) {
      if (!c.live.unruled.includes(app)) continue;
      const key = `app:${app.toLowerCase()}`;
      const item = items.get(key) || { kind: "app", value: app, label: labelOf(c, app), seconds: 0, today: 0, last: 0, suggested: null, base: null };
      items.set(key, { ...item, seconds: Math.round(item.seconds + b - a), today: Math.round(item.today + Math.max(0, b - Math.max(a, t.start))), last: Math.max(item.last, b) });
    }
    const left = [...items].filter(([key, i]) => !gone.has(key) && i.seconds >= 60).map(([, i]) => i).sort((a, b) => b.seconds - a.seconds);
    return { ...was, items: left, count: left.length, total_s: sum(left.map((i) => i.seconds)), suggested: left.filter((i) => i.suggested).length };
  }

  /** Lo nuevo y lo que endurece, desde ya; lo que relaja lo decide el ordenador, con su coste de siempre. */
  function classify(c, items, path, body) {
    const now = {};
    let waits = 0;
    const said = items.map(({ kind, value, category }) => {
      if (!(category in RANK)) throw new Error("no entiendo esa categoría");
      if (kind !== "app") return `${value}: ${WORDS[category]}. Se aplica en cuanto vuelva el ordenador.`;
      const app = Object.keys(c.live.what).find((a) => a.toLowerCase() === String(value).toLowerCase());
      const fresh = app && c.live.unruled.includes(app) && !labelled(c).some((x) => String(x.value).toLowerCase() === app.toLowerCase());
      if (app && !fresh && c.live.what[app] === category) return `${labelOf(c, app)} ya es ${WORDS[category]}.`;
      if (app && (fresh || RANK[category] > RANK[c.live.what[app]])) {
        now[app] = category;
        return `${labelOf(c, app)}: ${WORDS[category]} desde ya.`;
      }
      waits += 1;
      return `${app ? labelOf(c, app) : value} a ${WORDS[category]}: eso relaja. Lo pedirá el ordenador cuando vuelva, con su coste de siempre.`;
    });
    if (!save(c, path, body, now)) return no(FULL);
    return { ok: true, pending: waits > 0, message: said.length === 1 ? said[0] : `${said.length - waits} clasificadas${waits ? `; ${waits} esperan al ordenador` : ""}.` };
  }

  /** Al diario: el ordenador lo hará cuando vuelva. `apps`: lo que ya vale aquí. */
  const save = (c, path, body, apps) => c.app.savePost(JSON.stringify({ id: `movil-${Math.round(c.now * 1000)}-${c.live.posts.length}`, path, body, at: c.now, apps }));

  function post(c, path, body, message) {
    return save(c, path, body, {}) ? { ok: true, message } : no(FULL);
  }

  // ---- qué contesta a cada cosa ------------------------------------------------------------------------------------
  const ANSWERS = {
    "GET /api/tasks": (c) => ({ ok: true, rev: c.rev, data: docs(c), hours: hours(c) }),
    "GET /api/tasks/hours": hours,
    "GET /api/status": status,
    "GET /api/session": sessionInfo,
    "GET /api/stats/day": statsDay,
    "GET /api/stats/week": statsWeek,
    "GET /api/stats/extra": statsExtra,
    "GET /api/schedules": (c) => ({ ok: true, schedules: scheduleList(c) }),
    "GET /api/config": config,
    "GET /api/settings": (c) => c.copy["/api/settings"],
    "GET /api/unclassified": unclassified,
    "GET /api/prefs": prefs,
    "GET /api/claude": () => ({ ok: true, ready: false, alone: true, job: null }),
    "POST /api/tasks/save": saveDocs,
    "POST /api/action/start": (c, body) => start(c, body.action || {}),
    "POST /api/action/step": step,
    "POST /api/action/cancel": () => { trial = null; return { ok: true, cancelled: true }; },
    "POST /api/classify": (c, body) => classify(c, [body], "/api/classify", body),
    "POST /api/classify/many": (c, body) => classify(c, body.items, "/api/classify/many", body),
    "POST /api/block/add": (c, body) => post(c, "/api/block/add", { domain: String(body.domain).trim().toLowerCase() }, `${body.domain}: prohibida. En el ordenador, en cuanto vuelva.`),
    "POST /api/prefs": (c, body) => ({ ...post(c, "/api/prefs", body, "Guardado."), prefs: prefs(look(c.app)).prefs }),
  };
  const HERE = ["session_start", "session_extend", "session_pause", "session_resume", "session_stop"];

  /** La respuesta del móvil, o undefined si hay ordenador y es él quien tiene que contestar. */
  async function answer(app, method, path, body) {
    const what = `${method} ${path.split("?")[0]}`;
    const mine = ANSWERS[what] && !(what === "POST /api/action/start" && !HERE.includes((body.action || {}).kind));
    // Un desafío empezado aquí se acaba aquí, aunque mientras vuelva el ordenador.
    if (trial && what.startsWith("POST /api/action/")) {
      const c = look(app);
      if (c) return ANSWERS[what](c, body);
    }
    for (let i = 0; !mine && app.link() === "probando" && i < 50; i++) await nap(200);
    if (app.link() === "si") return undefined;
    const c = look(app);
    if (!c) throw new Error("aún no tengo la copia del ordenador");
    if (!mine) return no(NEEDS);
    try {
      return ANSWERS[what](c, body || {});
    } catch (error) {
      return no(error.message);
    }
  }

  globalThis.sinOrdenador = { answer, pending };
})();
