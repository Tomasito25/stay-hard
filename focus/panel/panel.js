// Panel web de STAY HARD. Lo sirve el vigilante en http://127.0.0.1:<puerto>/panel/.
// Sin librerías ni nada de fuera: el navegador pide los datos a la API local con la
// cookie del panel, y todo lo que relaja pasa por los mismos desafíos que en la terminal.
"use strict";

// ---- utilidades ------------------------------------------------------------------------
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const SVG_NS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  setAttrs(node, attrs);
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  setAttrs(node, attrs);
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

function setAttrs(node, attrs) {
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "class") node.setAttribute("class", value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
}

// Sustituye el contenido de `node` sin pintar los huecos (null, false…) como texto.
function fill(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
}

function icon(name, cls = "icon") {
  return svg("svg", { class: cls, "aria-hidden": "true" }, svg("use", { href: `#i-${name}` }));
}

// Lo secundario, plegado. Lo que abres o cierras sigue así aunque la pantalla se redibuje.
const abiertos = {};
function fold(key, title, open, ...children) {
  const box = el("details", { class: "plegable", open: abiertos[key] ?? open }, el("summary", { text: title }), ...children);
  box.addEventListener("toggle", () => (abiertos[key] = box.open));
  return box;
}

const small = () => matchMedia("(max-width: 760px)").matches;

// Un campo que no vale, dentro de algo plegado, no se vería: se abre.
document.addEventListener("invalid", (event) => {
  const box = event.target.closest("details");
  if (box) box.open = true;
}, true);

// Duraciones como en la terminal: «1 h 05 min», «12 min», «40 s».
function duration(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  if (s < 60) return `${s} s`;
  const minutes = Math.floor(s / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${String(minutes % 60).padStart(2, "0")} min` : `${minutes} min`;
}

// Reloj de cuenta atrás: «07:05» o «1:02:05».
function clock(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(sec).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function hhmm(ts) {
  return new Date(ts * 1000).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
}

const LONG_DAYS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

// «hoy a las 18:43», «mañana a las…», «el lunes 2 a las…»
function whenText(ts) {
  const date = new Date(ts * 1000);
  const today = new Date(serverNow() * 1000);
  const tomorrow = new Date(today);
  tomorrow.setDate(today.getDate() + 1);
  const same = (a, b) => a.toDateString() === b.toDateString();
  const day = same(date, today) ? "hoy" : same(date, tomorrow) ? "mañana" : `el ${LONG_DAYS[date.getDay()]} ${date.getDate()}`;
  return `${day} a las ${hhmm(ts)}`;
}

const WEEKDAYS = ["LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB", "DOM"];
const CATEGORIES = {
  productive: { label: "Productivo", icon: "check" },
  neutral: { label: "Neutral", icon: "dot" },
  distracting: { label: "Distracción", icon: "alert" },
  blocked: { label: "Prohibido", icon: "cross" },
  idle: { label: "Inactivo", icon: "pause" },
};
const COUNTED = ["productive", "neutral", "distracting", "blocked"];
const MODE_NAMES = { timer: "temporizador", pomodoro: "pomodoro", stopwatch: "cronómetro" };
const CHOICES = [
  ["productive", "Productivo", "check"],
  ["neutral", "Neutral", "dot"],
  ["distracting", "Distracción", "alert"],
  ["blocked", "Prohibir", "cross"],
];
const RIGIDITY_TEXT = { none: "rendirse gratis", delay: "rendirse: esperar", challenge: "rendirse: desafío", locked: "sin rendirse (locked)" };

// ---- API ---------------------------------------------------------------------------------
class SessionExpired extends Error {}

const app = window.StayHardApp; // la app del móvil, que sabe seguir sin el ordenador (sin-ordenador.js)

async function api(method, path, body) {
  if (!app) return ask(method, path, body);
  const own = await sinOrdenador.answer(app, method, path, body);
  if (own !== undefined) return own;
  try {
    const answer = await ask(method, path, body);
    if (method === "POST") app.hurry(); // que la copia del móvil lo tenga ya, por si el ordenador se apaga ahora
    return answer;
  } catch (error) {
    if (error instanceof SessionExpired) throw error;
    app.lost();
    const instead = method === "GET" ? await sinOrdenador.answer(app, method, path, body) : undefined;
    if (instead === undefined) throw error; // no se sabe si llegó a hacerse: que lo decida quien lo pidió
    return instead;
  }
}

async function ask(method, path, body) {
  // Con el ordenador apagado, el móvil no recibe un «no»: se queda esperando. A los 20 s se da por caído.
  const options = { method, credentials: "same-origin", cache: "no-store", headers: {}, signal: AbortSignal.timeout(app ? 8000 : 20000) };
  if (method === "POST") {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body || {});
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    throw new Error("el vigilante no responde");
  }
  if (response.status === 401) throw new SessionExpired();
  if (response.status === 502) throw new Error("el vigilante no responde"); // lo dice Tailscale, desde el móvil
  if (response.status === 500) throw new Error("el vigilante ha fallado al atenderlo");
  let data;
  try {
    data = await response.json();
  } catch (error) {
    throw new Error(`respuesta rara del vigilante (${response.status})`);
  }
  return data;
}

// ---- estado de la página -------------------------------------------------------------------
const state = {
  status: null,
  sessionInfo: null,
  day: null,
  week: null,
  schedules: null,
  config: null,
  settings: null,
  unclassified: null,
  prefs: null,
  prefsMeta: null,
  extra: null,
  offset: 0, // reloj del vigilante menos el del navegador (segundos)
  down: false,
  expired: false,
  plan: null, // lo que pone el plan de hoy en la tira: {list, cut, left} (tareas/views/hoy.js)
  taskPlace: null, // «Puente», el proyecto de la tarea de la sesión
};

function serverNow() {
  return Date.now() / 1000 + state.offset;
}

// ---- avisos ------------------------------------------------------------------------------------
function toast(message, kind = "ok", action = null, ms = 5200) {
  const box = $("#avisos");
  if (!box) return;
  const item = el("p", { class: `aviso aviso-${kind}`, role: kind === "error" ? "alert" : "status" });
  item.append(icon(kind === "error" ? "cross" : kind === "warn" ? "alert" : "check"), el("span", { text: message }));
  if (action) item.append(el("button", { type: "button", class: "mini", text: action.label, onclick: () => { item.remove(); action.fn(); } }));
  box.append(item);
  setTimeout(() => item.classList.add("fuera"), ms);
  setTimeout(() => item.remove(), ms + 400);
  return item;
}

function showExpired() {
  if (state.expired) return;
  state.expired = true;
  const dialog = $("#caducada");
  if (dialog && !dialog.open) dialog.showModal();
}

async function guarded(promise) {
  try {
    return await promise;
  } catch (error) {
    if (error instanceof SessionExpired) showExpired();
    else toast(error.message, "error");
    return null;
  }
}

// ---- tooltips (uno para toda la página) ------------------------------------------------------
const tip = {
  node: null,
  show(rows, x, y) {
    if (!this.node) this.node = $("#tooltip");
    const node = this.node;
    node.replaceChildren(
      ...rows.map((row) => {
        if (row.title) return el("p", { class: "tip-title", text: row.title });
        const line = el("p", { class: "tip-row" });
        if (row.category) line.append(el("i", { class: `key key-${row.category}` }));
        line.append(el("strong", { text: row.value }), el("span", { text: row.label }));
        return line;
      }),
    );
    node.hidden = false;
    const box = node.getBoundingClientRect();
    const left = Math.min(window.innerWidth - box.width - 12, Math.max(12, x + 14));
    const top = y - box.height - 14 < 8 ? y + 18 : y - box.height - 14;
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
  },
  hide() {
    if (this.node) this.node.hidden = true;
  },
};

function hoverable(target, rows) {
  const show = (event) => {
    const r = target.getBoundingClientRect();
    const x = event && event.clientX !== undefined ? event.clientX : r.left + r.width / 2;
    const y = event && event.clientY !== undefined ? event.clientY : r.top;
    target.classList.add("hover");
    tip.show(typeof rows === "function" ? rows() : rows, x, y);
  };
  const hide = () => {
    target.classList.remove("hover");
    tip.hide();
  };
  target.addEventListener("pointermove", show);
  target.addEventListener("pointerleave", hide);
  target.addEventListener("focus", () => show());
  target.addEventListener("blur", hide);
}

// ---- piezas comunes de las gráficas -----------------------------------------------------------
function legend(categories, withIdle = false) {
  return el(
    "ul",
    { class: "leyenda", "aria-label": "Leyenda" },
    categories.map((c) => el("li", {}, el("i", { class: `key key-${c}` }), icon(CATEGORIES[c].icon, "icon icon-s"), CATEGORIES[c].label)),
    withIdle ? el("li", {}, el("i", { class: "key key-vacio" }), "Sin uso") : null,
  );
}

// Una tarjeta con su gráfica y, al lado, el botón para verla como tabla (la versión accesible).
function chartFrame(container, title, chart, table, extra) {
  const showTable = container.dataset.table === "1";
  const toggle = el("button", {
    type: "button",
    class: "boton-tabla",
    "aria-pressed": showTable ? "true" : "false",
    text: showTable ? "Ver gráfica" : "Ver tabla",
    onclick: () => {
      container.dataset.table = showTable ? "0" : "1";
      render();
    },
  });
  fill(container,
    el("div", { class: "carta-cabeza" }, el("h2", { text: title }), toggle),
    ...(extra ? [extra] : []),
    showTable ? table : chart,
  );
}

function table(headers, rows) {
  return el(
    "table",
    { class: "tabla" },
    el("thead", {}, el("tr", {}, headers.map((h) => el("th", { scope: "col", text: h })))),
    el("tbody", {}, rows.map((row) => el("tr", {}, row.map((cell, i) => el(i === 0 ? "th" : "td", i === 0 ? { scope: "row", text: cell } : { text: cell }))))),
  );
}

function pathTopRounded(x, y, w, h, r) {
  // Rectángulo con las esquinas de arriba redondeadas y la base recta (la barra crece desde ahí).
  const rr = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

function niceHours(maxSeconds) {
  const hours = Math.max(1, Math.ceil(maxSeconds / 3600));
  const step = hours <= 4 ? 1 : hours <= 8 ? 2 : hours <= 16 ? 4 : 6;
  const top = Math.ceil(hours / step) * step;
  const ticks = [];
  for (let h = 0; h <= top; h += step) ticks.push(h);
  return { top: top * 3600, ticks };
}

// ---- ahora y resumen del día (cabecera de la jornada) ----------------------------------------
const DAY_NAMES = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

function renderNow() {
  const title = $("#t-hoy");
  const box = $("#resumen-dia");
  if (!box) return;
  if (state.day) {
    const date = new Date(`${state.day.day}T12:00:00`);
    if (title) title.textContent = `${DAY_NAMES[date.getDay()]} ${date.getDate()}`;
  }
  const status = state.status;
  const parts = [];
  if (state.day) {
    const t = state.day.totals;
    const lost = t.distracting || 0;
    parts.push(el("strong", { text: duration(t.productive || 0) }), " productivas · ", lost >= 60 ? el("strong", { text: duration(lost) }) : null, lost >= 60 ? " de distracción" : "nada de distracción");
  }
  const activity = status && status.activity;
  if (activity) {
    const known = CATEGORIES[activity.category];
    const what = activity.domain || activity.app_label || activity.app;
    parts.push(
      " · ahora ",
      el("span", { class: `chip cat-${activity.category}` }, known ? icon(known.icon, "icon icon-s") : null, activity.label),
      known ? ` en ${what}` : "",
    );
  } else if (!status) {
    parts.push(" · esperando al vigilante…");
  }
  for (const s of (status && status.schedules && status.schedules.active) || []) parts.push(` · horario «${s.name}» hasta las ${hhmm(s.until)}`);
  fill(box, ...parts);
}

function budgetLevel(budget) {
  if (budget.exhausted) return "critical";
  if (budget.percent >= 80) return "serious";
  if (budget.percent >= 50) return "warning";
  return "calm";
}

function earnNote() {
  const rules = state.config && state.config.budget;
  if (!rules || !rules.earn_every_productive_minutes) return null;
  return el(
    "p",
    { class: "nota" },
    `Ganas 1 min por cada ${rules.earn_every_productive_minutes} productivos, hasta ${rules.max_earned_minutes}.`,
  );
}

function renderBudget() {
  const box = $("#presupuesto");
  if (!box) return;
  const budget = (state.status && state.status.budget) || (state.day && state.day.budget);
  if (!budget) {
    fill(box, el("h2", { text: "Ocio de hoy" }), el("p", { class: "vacio", text: "Sin datos todavía." }));
    return;
  }
  const level = budgetLevel(budget);
  const percent = Math.min(100, budget.total_s > 0 ? (budget.used_s / budget.total_s) * 100 : 100);
  const earned = budget.earned_s ? `, ${duration(budget.earned_s)} ganados` : "";
  const nothingYet = budget.total_s <= 0 && budget.used_s <= 0;
  const headline = nothingYet
    ? el("p", { class: "cifra" }, el("span", { class: "cifra-num", text: "0 min" }), el("span", { class: "cifra-txt", text: " por ahora" }))
    : budget.exhausted
      ? el("p", { class: "cifra cifra-agotado" }, icon("cross", "icon icon-l"), el("span", { text: "AGOTADO" }))
      : el("p", { class: "cifra" }, el("span", { class: "cifra-num", text: duration(budget.remaining_s) }), el("span", { class: "cifra-txt", text: " quedan" }));
  fill(box,
    el("h2", { text: "Ocio de hoy" }),
    headline,
    el(
      "div",
      { class: `medidor medidor-${level}`, role: "meter", "aria-valuemin": "0", "aria-valuemax": String(Math.round(budget.total_s / 60)), "aria-valuenow": String(Math.round(budget.used_s / 60)), "aria-label": "Distracción gastada hoy, en minutos" },
      el("span", { class: "medidor-lleno" }),
    ),
    el("p", { class: "medidor-txt", text: nothingYet ? "Hoy empiezas sin ocio: la distracción está bloqueada hasta que te la ganes." : `${budget.used_s >= 60 ? `${duration(budget.used_s)} gastados` : "Nada gastado"} de ${duration(budget.total_s)}${earned}` }),
    earnNote(),
  );
  $(".medidor-lleno", box).style.width = `${percent}%`;
}

// ---- el día: reparto y tira de 24 horas ------------------------------------------------------
function renderSplit() {
  const box = $("#reparto");
  if (!box || !state.day) return;
  const totals = state.day.totals;
  const parts = COUNTED.filter((c) => (totals[c] || 0) >= 1);
  const sum = parts.reduce((acc, c) => acc + totals[c], 0);
  const bar = el("div", { class: "segmentos", role: "img", "aria-label": parts.map((c) => `${CATEGORIES[c].label}: ${duration(totals[c])}`).join(", ") || "Sin uso hoy" });
  for (const c of parts) {
    const share = totals[c] / sum;
    const block = el("div", { class: `segmento seg-${c}`, tabindex: "0", "aria-label": `${CATEGORIES[c].label}: ${duration(totals[c])}` });
    block.style.flexGrow = String(totals[c]);
    const label = share >= 0.14 ? duration(totals[c]) : share >= 0.07 ? `${Math.round(share * 100)} %` : "";
    if (label) block.append(el("span", { text: label }));
    hoverable(block, [{ category: c, value: duration(totals[c]), label: `${CATEGORIES[c].label} · ${Math.round(share * 100)} %` }]);
    bar.append(block);
  }
  const counted = sum;
  chartFrame(
    box,
    "El día",
    el("div", { class: "reparto-cuerpo" }, parts.length ? bar : el("p", { class: "vacio", text: "Hoy todavía no has usado el ordenador." }), parts.length ? legend(parts) : null),
    table(["Categoría", "Tiempo", "Parte"], parts.map((c) => [CATEGORIES[c].label, duration(totals[c]), `${Math.round((totals[c] / sum) * 100)} %`])),
    el("p", { class: "total-dia", text: `${duration(counted)} de uso${totals.idle >= 60 ? ` · ${duration(totals.idle)} inactivo, que no cuenta` : ""}` }),
  );
}

let stripRevealed = false;

function renderStrip() {
  const box = $("[data-tira]");
  if (!box || !state.day || box.offsetParent === null) return;
  const day = state.day;
  const width = Math.max(300, box.clientWidth - parseFloat(getComputedStyle(box).paddingLeft) * 2);
  const narrow = width < 600;
  const stripH = narrow ? 48 : 64;
  // Arriba: AHORA y, si hay sesiones, sus corchetes con el nombre (en estrecho, solo el de la que está en marcha).
  const top = !day.sessions.length ? 20 : narrow && !(state.sessionInfo && state.sessionInfo.session) ? 32 : 50;
  const height = top + stripH + 28;
  const span = day.end - day.start;
  const x = (t) => ((t - day.start) / span) * width;
  const chart = svg("svg", { class: stripRevealed ? "tira-svg" : "tira-svg revela", viewBox: `0 0 ${width} ${height}`, width, height, role: "img", "aria-label": "Tu día de 0 a 24 h: cada tramo con su categoría" });
  stripRevealed = true;
  chart.append(svg("rect", { x: 0, y: top, width, height: stripH, rx: 4, class: "tira-fondo" }));
  for (let h = 0; h <= 24; h += narrow ? 6 : 3) {
    const tx = Math.min(width - 1, Math.max(1, (h / 24) * width));
    chart.append(svg("line", { x1: tx, x2: tx, y1: top + stripH, y2: top + stripH + 6, class: "eje" }));
    chart.append(svg("text", { x: tx, y: height - 4, class: "eje-txt", "text-anchor": h === 0 ? "start" : h === 24 ? "end" : "middle", text: `${h} h` }));
  }
  const blocks = day.timeline;
  const group = svg("g", { class: "tramos" });
  // Lo inactivo, debajo: mientras el ordenador está quieto puedes estar con el móvil.
  const idleFirst = [...blocks].sort((a, b) => Number(b.category === "idle") - Number(a.category === "idle"));
  for (const b of idleFirst) {
    const bx = x(b.start);
    const bw = Math.max(1.5, x(b.end) - bx);
    group.append(svg("rect", { x: bx, y: top, width: bw, height: stripH, class: `tramo seg-${b.category}` }));
  }
  chart.append(group);
  const plan = day.today && state.plan ? state.plan : { list: [], cut: null };
  for (const b of plan.list) {
    const bx = x(b.start);
    const bw = Math.max(3, x(b.end) - bx - 1);
    chart.append(svg("rect", { x: bx + (b.fits ? 0 : 1), y: top + (b.fits ? 0 : 1), width: Math.max(1, bw - (b.fits ? 0 : 2)), height: stripH - (b.fits ? 0 : 2), rx: 2, class: b.fits ? "plan-cabe" : "plan-sobra" }));
    if (bw >= 18) chart.append(svg("text", { x: bx + bw / 2, y: top + stripH / 2 + 5, class: b.fits ? "plan-n" : "plan-n plan-n-sobra", "text-anchor": "middle", text: String(b.n) }));
  }
  if (plan.cut) chart.append(svg("line", { x1: x(plan.cut) + 1.5, x2: x(plan.cut) + 1.5, y1: top - 6, y2: top + stripH + 6, class: "plan-corte" }));
  // Las sesiones, como corchetes encima: la que está en marcha, hasta la hora a la que acaba.
  // Los nombres, sin pisarse: primero el de la sesión en marcha, luego los de las más largas.
  const live = state.sessionInfo && state.sessionInfo.session;
  const drawn = [];
  const spans = day.sessions.map((s) => {
    const planned = !s.ended_at && live && live.id === s.id && live.ends_at ? live.ends_at : null;
    const sx = x(s.started_at);
    const ex = Math.min(width, Math.max(sx + 3, x(s.ended_at || planned || serverNow())));
    chart.append(svg("path", { d: `M${sx},${top - 3}V${top - 14}H${ex}V${top - 3}`, class: "corchete" }));
    return { s, sx, ex, live: Boolean(planned) };
  });
  spans.sort((a, b) => Number(b.live) - Number(a.live) || b.ex - b.sx - (a.ex - a.sx));
  for (const { s, sx, live: isLive } of spans) {
    if (narrow && !isLive) continue;
    const label = s.name.toUpperCase();
    const labelWidth = label.length * 8.2;
    const lx = Math.max(0, Math.min(sx, width - labelWidth));
    if (drawn.some(([a, b]) => lx < b + 10 && lx + labelWidth > a - 10)) continue;
    chart.append(svg("text", { x: lx, y: top - 21, class: "corchete-txt", text: label }));
    drawn.push([lx, lx + labelWidth]);
  }
  if (day.today) {
    const nx = x(serverNow());
    chart.append(svg("line", { x1: nx, x2: nx, y1: 0, y2: top + stripH + 10, class: "ahora-linea" }));
    const nowText = narrow ? "AHORA" : `AHORA ${hhmm(serverNow())}`;
    chart.append(svg("text", { x: nx > width - 110 ? nx - 8 : nx + 8, y: 11, class: "ahora-txt", "text-anchor": nx > width - 110 ? "end" : "start", text: nowText }));
  }
  // Puntería generosa: el ratón no tiene que caer justo en un tramo de 1 píxel.
  const hit = svg("rect", { x: 0, y: top - 14, width, height: stripH + 22, class: "tira-hit", tabindex: "0", "aria-label": "Tramos del día; usa las flechas para recorrerlos" });
  let focusIndex = -1;
  const planned = (px) => plan.list.find((b) => px >= x(b.start) && px <= x(b.end));
  const planRows = (b) => [{ title: `${hhmm(b.start)}–${hhmm(b.end)}` }, { value: duration(b.minutes * 60), label: b.title }, { value: "", label: b.fits ? "Tu plan" : "No cabe hoy" }];
  const nearest = (px) => {
    let best = -1;
    let bestDistance = 8;
    blocks.forEach((b, i) => {
      const a = x(b.start);
      const e = Math.max(a + 1.5, x(b.end));
      const d = px < a ? a - px : px > e ? px - e : 0;
      if (d < bestDistance || (d === bestDistance && best >= 0 && blocks[best].category === "idle")) {
        bestDistance = d;
        best = i;
      }
    });
    return best;
  };
  const blockRows = (b) => [
    { title: `${hhmm(b.start)}–${hhmm(b.end)}` },
    { category: b.category, value: duration(b.seconds), label: b.category === "idle" ? "Inactivo: sin tocar el ordenador (no cuenta)" : CATEGORIES[b.category].label },
    ...b.top.map((name) => ({ value: "", label: name })),
  ];
  hit.addEventListener("pointermove", (event) => {
    const rect = chart.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / rect.width) * width;
    const later = planned(px);
    if (later) return tip.show(planRows(later), event.clientX, rect.top + (top / height) * rect.height);
    const i = nearest(px);
    if (i < 0) return tip.hide();
    tip.show(blockRows(blocks[i]), event.clientX, rect.top + (top / height) * rect.height);
  });
  hit.addEventListener("pointerleave", () => tip.hide());
  hit.addEventListener("keydown", (event) => {
    if (!blocks.length || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    focusIndex = Math.max(0, Math.min(blocks.length - 1, focusIndex + (event.key === "ArrowRight" ? 1 : -1)));
    const rect = chart.getBoundingClientRect();
    const b = blocks[focusIndex];
    tip.show(blockRows(b), rect.left + (x((b.start + b.end) / 2) / width) * rect.width, rect.top + 20);
  });
  hit.addEventListener("blur", () => tip.hide());
  chart.append(hit);
  const present = [...COUNTED, "idle"].filter((c) => blocks.some((b) => b.category === c));
  const legends = el(
        "div",
        { class: "leyendas" },
        present.length ? el("div", {}, el("span", { class: "leyenda-grupo", text: "Hecho" }), legend(present, true)) : el("p", { class: "vacio", text: "Todavía no hay tramos hoy." }),
        plan.list.length
          ? el(
              "div",
              {},
              el("span", { class: "leyenda-grupo", text: "Por hacer" }),
              el(
                "ul",
                { class: "leyenda", "aria-label": "Leyenda del plan" },
                el("li", {}, el("i", { class: "key key-plan" }), "Tu plan"),
                plan.cut ? el("li", {}, el("i", { class: "key key-sobra" }), "No cabe hoy") : null,
                plan.cut ? el("li", {}, el("i", { class: "key key-corte" }), "Hasta aquí llegas") : null,
              ),
            )
          : null,
  );
  chartFrame(
    box,
    "Tu día, hora a hora",
    el("div", {}, chart, narrow ? fold("leyenda", "Qué es cada color", false, legends) : legends),
    table(
      ["Desde", "Hasta", "Categoría", "Tiempo", "Lo que más"],
      [
        ...blocks.map((b) => [hhmm(b.start), hhmm(b.end), CATEGORIES[b.category].label, duration(b.seconds), b.top.join(", ")]),
        ...plan.list.map((b) => [hhmm(b.start), hhmm(b.end), b.fits ? "Tu plan" : "No cabe hoy", duration(b.minutes * 60), b.title]),
      ],
    ),
  );
}

// ---- la semana -------------------------------------------------------------------------------
function renderWeek() {
  for (const box of $$("[data-semana]")) {
    if (box.offsetParent !== null) renderWeekInto(box, box.dataset.semana === "grande");
  }
}

function renderWeekInto(box, big) {
  if (!state.week) return;
  const days = state.week.days;
  const padding = parseFloat(getComputedStyle(box).paddingLeft) || 0;
  const width = Math.max(260, box.clientWidth - padding * 2);
  const plotH = big ? 280 : 104;
  const axisH = big ? 44 : 24;
  const left = 40;
  const totalOf = (d) => COUNTED.reduce((acc, c) => acc + (d.totals[c] || 0), 0);
  const { top, ticks } = niceHours(Math.max(...days.map(totalOf), 3600));
  const band = (width - left) / days.length;
  const barW = Math.min(big ? 24 : 20, band * 0.55);
  const y = (s) => plotH - (s / top) * (plotH - 8);
  const chart = svg("svg", { class: "semana-svg", viewBox: `0 0 ${width} ${plotH + axisH}`, width, height: plotH + axisH, role: "img", "aria-label": "Horas de uso por día de los últimos 7 días" });
  for (const h of ticks) {
    chart.append(svg("line", { x1: left, x2: width, y1: y(h * 3600), y2: y(h * 3600), class: h === 0 ? "base" : "rejilla" }));
    chart.append(svg("text", { x: left - 8, y: y(h * 3600) + 4, class: "eje-txt", "text-anchor": "end", text: `${h} h` }));
  }
  days.forEach((d, i) => {
    const cx = left + band * i + band / 2;
    let acc = 0;
    const present = COUNTED.filter((c) => (d.totals[c] || 0) > 0);
    present.forEach((c, k) => {
      const value = d.totals[c];
      const y0 = y(acc);
      const y1 = y(acc + value);
      const gap = k > 0 ? 2 : 0; // hueco del color del fondo entre trozos
      const h = Math.max(0, y0 - y1 - gap);
      if (h > 0.5) {
        const isTop = k === present.length - 1;
        chart.append(isTop ? svg("path", { d: pathTopRounded(cx - barW / 2, y1, barW, h, 4), class: `seg-${c}` }) : svg("rect", { x: cx - barW / 2, y: y1, width: barW, height: h, class: `seg-${c}` }));
      }
      acc += value;
    });
    const label = d.today ? "HOY" : WEEKDAYS[d.weekday];
    chart.append(svg("text", { x: cx, y: plotH + 18, class: d.today ? "eje-txt eje-hoy" : "eje-txt", "text-anchor": "middle", text: label }));
    const over = d.budget.used_s - d.budget.total_s;
    if (big && over > 59) chart.append(svg("text", { x: cx, y: plotH + 36, class: "eje-txt eje-pasado", "text-anchor": "middle", text: `+${Math.round(over / 60)} min` }));
    const hit = svg("rect", { x: left + band * i, y: 0, width: band, height: plotH + axisH, class: "hit", tabindex: "0", "aria-label": `${label}: ${duration(d.totals.productive || 0)} productivo` });
    hoverable(hit, () => [
      { title: `${label} ${d.day.slice(8)}/${d.day.slice(5, 7)}` },
      ...COUNTED.filter((c) => d.totals[c]).map((c) => ({ category: c, value: duration(d.totals[c]), label: CATEGORIES[c].label })),
      ...(d.totals.idle >= 60 ? [{ category: "idle", value: duration(d.totals.idle), label: "Inactivo (no cuenta)" }] : []),
      { value: over > 59 ? `+${duration(over)}` : "dentro", label: "del presupuesto" },
      { value: String(d.sessions), label: d.sessions === 1 ? "sesión de focus" : "sesiones de focus" },
    ]);
    chart.append(hit);
  });
  const present = COUNTED.filter((c) => days.some((d) => d.totals[c]));
  const productive = days.reduce((acc, d) => acc + (d.totals.productive || 0), 0);
  const inside = days.filter((d) => !d.future && d.budget.used_s <= d.budget.total_s).length;
  const counted = days.filter((d) => !d.future).length;
  chartFrame(
    box,
    big ? "Horas de cada día" : "La semana",
    el("div", {}, big && present.length ? legend(present) : null, chart),
    table(
      ["Día", "Productivo", "Neutral", "Distracción", "Prohibido", "Inactivo", "Presupuesto", "Sesiones"],
      days.map((d) => [
        `${d.today ? "Hoy" : WEEKDAYS[d.weekday]} ${d.day.slice(8)}/${d.day.slice(5, 7)}`,
        duration(d.totals.productive || 0),
        duration(d.totals.neutral || 0),
        duration(d.totals.distracting || 0),
        duration(d.totals.blocked || 0),
        duration(d.totals.idle || 0),
        d.budget.used_s > d.budget.total_s ? `pasado ${duration(d.budget.used_s - d.budget.total_s)}` : "dentro",
        String(d.sessions),
      ]),
    ),
    el(
      "p",
      { class: "semana-resumen" },
      el("strong", { text: duration(productive) }),
      ` productivas · ${inside} de ${counted} días dentro del ocio`,
      big && (() => {
        const idle = days.reduce((acc, d) => acc + (d.totals.idle || 0), 0);
        return idle >= 60 ? ` · ${duration(idle)} inactivo` : "";
      })(),
    ),
  );
  if (!big) $(".boton-tabla", box).before(el("a", { class: "boton-tabla", href: "#semana", text: "Ver más" }));
}

function renderTop(containerId, title, items) {
  const box = $(containerId);
  if (!box) return;
  if (!items || !items.length) {
    fill(box, el("h2", { text: title }), el("p", { class: "vacio", text: "Nada todavía." }));
    return;
  }
  items = items.filter((i) => i.seconds >= 30); // lo de unos segundos no aporta nada
  if (!items.length) {
    fill(box, el("h2", { text: title }), el("p", { class: "vacio", text: "Nada todavía." }));
    return;
  }
  const max = Math.max(...items.map((i) => i.seconds));
  const list = el(
    "ol",
    { class: "ranking" },
    items.map((item) =>
      el(
        "li",
        {},
        el("span", { class: "rk-nombre", text: item.label || item.name, title: item.name }),
        el("span", { class: "rk-cat" }, icon(CATEGORIES[item.category].icon, "icon icon-s"), CATEGORIES[item.category].label),
        el("span", { class: "rk-tiempo", text: duration(item.seconds) }),
        (() => {
          const bar = el("span", { class: `rk-barra seg-${item.category}` });
          bar.style.width = `${Math.max(2, (item.seconds / max) * 100)}%`;
          return el("span", { class: "rk-pista" }, bar);
        })(),
      ),
    ),
  );
  chartFrame(box, title, list, table(["Qué", "Categoría", "Tiempo"], items.map((i) => [i.label || i.name, CATEGORIES[i.category].label, duration(i.seconds)])));
}

// ---- sesión de focus ---------------------------------------------------------------------------
// Terminar lo que te comprometiste a hacer es gratis; rendirse antes, no.
function stopCost(stop, session) {
  if (!stop) return "";
  if (stop.kind === "free") return session.mode === "stopwatch" ? "Mínimo cumplido: terminar es gratis." : "Rendirse: gratis (rigidez none).";
  if (stop.kind === "refused") return `${stop.reason.charAt(0).toUpperCase()}${stop.reason.slice(1)}.`;
  if (stop.kind === "wait") return `Rendirse: esperar ${duration(stop.seconds)} sin cerrar la ventana.`;
  return `Rendirse: desafío «${stop.challenge}».`;
}

function renderSession() {
  const active = Boolean(state.sessionInfo && state.sessionInfo.session);
  const hoy = $('[data-tab="hoy"]');
  if (hoy) hoy.classList.toggle("en-sesion", active); // durante una sesión, Hoy es solo la sesión
  for (const box of $$("[data-sesion]")) renderSessionInto(box, box.dataset.sesion === "corta");
  tickSession();
}

function renderSessionInto(box, compact) {
  const info = state.sessionInfo;
  const session = info && info.session;
  if (!session) {
    const key = `form:${compact}`;
    if (box.dataset.pinta === key && box.contains(document.activeElement)) return; // no borrar lo que estás escribiendo
    box.dataset.pinta = key;
    if (compact) renderQuickStart(box, info);
    else renderSessionForm(box, info, compact);
    return;
  }
  box.dataset.pinta = "sesion";
  const phase = session.phase;
  const kind = phase.kind;
  const limits = info.limits || {};
  const title = el("h2", {}, "Sesión ", el("span", { class: "sesion-nombre", text: `«${session.name}»` }));
  const clockNode = el("p", { class: "reloj reloj-sesion", "aria-live": "off" });
  const sub = el("p", { class: "sesion-sub" });
  const bar = el("div", { class: "progreso", role: "progressbar", "aria-label": "Progreso de la sesión" }, el("span", { class: "progreso-lleno" }));
  const buttons = el("div", { class: "botones" });
  if (kind === "paused") {
    buttons.append(el("button", { type: "button", class: "boton", onclick: () => runAction({ kind: "session_resume" }), text: "Volver ya" }));
  } else if ((session.pauses_used || 0) < (limits.max_pauses || 0)) {
    buttons.append(el("button", { type: "button", class: "boton", onclick: () => runAction({ kind: "session_pause", minutes: Math.min(5, limits.max_pause_minutes || 5) }), text: `Pausar ${Math.min(5, limits.max_pause_minutes || 5)} min` }));
  }
  if (session.mode === "timer") buttons.append(el("button", { type: "button", class: "boton", onclick: () => runAction({ kind: "session_extend", minutes: 10 }), text: "+10 min" }));
  const stop = info.stop || {};
  if (session.mode === "stopwatch") {
    // Cumplido el mínimo, terminar es la acción principal (y gratis); antes, ni se puede.
    buttons.append(el("button", { type: "button", class: "boton boton-fuerte", disabled: stop.kind !== "free", onclick: () => runAction({ kind: "session_stop" }), text: "Terminar" }));
  } else if (stop.kind && stop.kind !== "refused") {
    buttons.append(el("button", { type: "button", class: "boton boton-rendirse", onclick: () => runAction({ kind: "session_stop" }), text: stop.kind === "free" ? "Terminar antes" : "Rendirse" }));
  }
  const phaseLine =
    kind === "frozen"
      ? el("p", { class: "fase fase-congelada", text: "CONGELADA · no estabas: sigue sola cuando vuelvas" })
      : kind === "paused"
      ? el("p", { class: "fase fase-pausa", text: "EN PAUSA · no bloquea mientras dura" })
      : kind === "break"
        ? el("p", { class: "fase fase-descanso", text: `DESCANSO ${phase.long ? "LARGO" : "CORTO"} · levántate de la silla` })
        : session.mode === "pomodoro"
          ? el("p", { class: "fase", text: `POMODORO ${phase.number} DE ${phase.total}` })
          : null;
  const resting = kind === "break" || kind === "paused";
  fill(box,
    title,
    phaseLine,
    clockNode,
    sub,
    bar,
    buttons,
    resting ? el("p", { class: "sugerencia", text: "Aléjate de la pantalla." }) : null,
    el("p", { class: "sesion-letra", text: `Pausas: ${session.pauses_used} de ${limits.max_pauses ?? "?"} · ${stopCost(info.stop, session)}` }),
  );
}

// Desde el móvil lo normal es estar lejos del ordenador: si no, la sesión se congelaría a los pocos minutos.
const onPhone = () => matchMedia("(pointer: coarse)").matches;
const awayInput = (id) => el("input", { type: "checkbox", id, checked: onPhone() });
const awayField = (input) => el("label", { class: "lejos", for: input.id }, input, el("span", { text: "Lejos del ordenador: el reloj no se para aunque no lo toques" }));

// En Hoy, empezar es un clic: el nombre es opcional y lo demás sale de config.yaml.
function renderQuickStart(box, info) {
  const config = state.config;
  const defaults = (config && config.sessions) || { default_minutes: 50, default_profile: "estudio", default_rigidity: "challenge", stopwatch_min_minutes: 25 };
  const name = el("input", { name: "name", id: "f-rapida-nombre", type: "text", maxlength: "60", placeholder: "¿En qué? (si quieres)", "aria-label": "En qué vas a trabajar (si quieres)", autocomplete: "off" });
  const away = awayInput("f-rapida-lejos");
  const start = (session) => {
    const named = name.value.trim();
    runAction({ kind: "session_start", session: { ...session, ...(named && { name: named }), away: away.checked } });
  };
  const main = [25, 50, 90].includes(defaults.default_minutes) ? defaults.default_minutes : 50;
  const presets = [25, 50, 90].map((minutes) =>
    el("button", { type: "button", class: minutes === main ? "boton boton-fuerte" : "boton", "data-minutos": String(minutes), onclick: () => start({ mode: "timer", minutes }), text: `${minutes} min` }),
  );
  const stopwatch = el("button", { type: "button", class: "boton", "data-minutos": "cronometro", onclick: () => start({ mode: "stopwatch", min_minutes: defaults.stopwatch_min_minutes }), text: "Cronómetro" });
  const last = info && info.last;
  fill(box,
    el("h2", { text: "Sesión libre" }),
    name,
    el("div", { class: "arranque", role: "group", "aria-label": "Duración" }, ...presets, stopwatch),
    fold(
      "sesion-corta",
      "Más opciones",
      false,
      awayField(away),
      el("p", { class: "sesion-letra" }, `Perfil ${defaults.default_profile} · ${RIGIDITY_TEXT[defaults.default_rigidity] || defaults.default_rigidity} · el cronómetro se termina gratis pasados ${defaults.stopwatch_min_minutes} min. `, el("a", { href: "#sesiones", text: "Elegir otro perfil o pomodoro" })),
      last ? el("p", { class: "ultima" }, el("strong", { text: `Última: «${last.name}» ` }), `${lastText(last)} · ${duration(last.active_s)}${last.summary_text ? ` · ${last.summary_text}` : ""}`) : null,
    ),
  );
}

function lastText(s) {
  if (s.end_reason === "completada") return "hecha";
  if (s.end_reason === "juntada") return "seguiste con la del ordenador";
  if (s.end_reason === "limite") return "parada sola (12 h)";
  return s.mode === "stopwatch" ? "terminada" : "te rendiste";
}

// Cada segundo, sin esperar al vigilante: el reloj de la sesión y la línea de AHORA.
function tickSession() {
  const info = state.sessionInfo;
  const session = info && info.session;
  if (!session) {
    document.title = "STAY HARD";
    return;
  }
  const now = serverNow();
  const elapsedAtPoll = session.elapsed_s;
  const drift = Math.max(0, now - info.now);
  const phase = session.phase;
  let text;
  let sub;
  let progress = 0;
  if (phase.kind === "paused") {
    const left = (session.pause_until || now) - now;
    text = clock(left);
    sub = "para que se acabe la pausa";
  } else if (phase.kind === "frozen") {
    text = clock(session.mode === "stopwatch" ? elapsedAtPoll : phase.left_s || 0); // el reloj, parado
    sub = `congelada desde las ${hhmm(session.frozen_since || info.now)}: no estabas`;
    progress = session.planned_s ? Math.min(1, elapsedAtPoll / session.planned_s) : 0;
  } else if (session.mode === "stopwatch") {
    const elapsed = elapsedAtPoll + drift;
    text = clock(elapsed);
    sub = session.min_s && elapsed < session.min_s ? `mínimo ${duration(session.min_s)}: faltan ${clock(session.min_s - elapsed)}` : "sin final: la terminas tú";
    progress = session.min_s ? Math.min(1, elapsed / session.min_s) : 1;
  } else {
    const left = Math.max(0, (phase.left_s || 0) - drift);
    text = clock(left);
    const place = session.task_id && state.taskPlace ? state.taskPlace : MODE_NAMES[session.mode];
    sub = `${place} · acaba a las ${hhmm(session.ends_at)} · perfil ${session.profile}`;
    progress = Math.min(1, (elapsedAtPoll + drift) / (session.planned_s || 1));
  }
  for (const node of $$(".reloj-sesion")) node.textContent = text;
  for (const node of $$(".sesion-sub")) node.textContent = sub;
  for (const node of $$(".progreso-lleno")) node.style.width = `${Math.round(progress * 1000) / 10}%`;
  document.title = `${text} · STAY HARD`;
}

function renderSessionForm(box, info, compact = false) {
  const config = state.config;
  const profiles = config ? config.profiles.map((p) => p.name) : ["estudio", "solo_productivo"];
  const defaults = (config && config.sessions) || { default_mode: "timer", default_minutes: 50, default_profile: "estudio", default_rigidity: "challenge", stopwatch_min_minutes: 25, pomodoro: { cycles: 4, work_minutes: 25 } };
  const form = el("form", { class: "form-sesion", "aria-label": "Empezar una sesión de focus" });
  const modeSelect = el("select", { name: "mode", id: `f-modo-${compact}` }, Object.entries(MODE_NAMES).map(([value, label]) => el("option", { value, selected: value === defaults.default_mode, text: label })));
  const minutes = el("input", { name: "minutes", id: `f-min-${compact}`, type: "number", min: "1", max: "720", step: "1", value: String(defaults.default_minutes) });
  const cycles = el("input", { name: "cycles", id: `f-ciclos-${compact}`, type: "number", min: "1", max: "20", value: String(defaults.pomodoro.cycles) });
  const minimum = el("input", { name: "min_minutes", id: `f-minimo-${compact}`, type: "number", min: "0", max: "720", value: String(defaults.stopwatch_min_minutes) });
  const rigidity = el("select", { name: "rigidity", id: `f-rigidez-${compact}` }, ["none", "delay", "challenge", "locked"].map((r) => el("option", { value: r, selected: r === defaults.default_rigidity, text: r })));
  const field = (label, input, id, hint) => el("label", { class: "campo", for: id }, el("span", { text: label }), input, hint ? el("small", { text: hint }) : null);
  const away = awayInput(`f-lejos-${compact}`);
  const minutesField = field("Minutos", minutes, `f-min-${compact}`);
  const cyclesField = field("Pomodoros", cycles, `f-ciclos-${compact}`);
  const minimumField = field("Mínimo (min)", minimum, `f-minimo-${compact}`, compact ? null : "antes no se puede terminar; después, gratis");
  const sync = () => {
    const mode = modeSelect.value;
    minutesField.hidden = mode === "stopwatch";
    $("span", minutesField).textContent = mode === "pomodoro" ? "Minutos por pomodoro" : "Minutos";
    if (mode === "pomodoro" && minutes.value === String(defaults.default_minutes)) minutes.value = String(defaults.pomodoro.work_minutes);
    if (mode === "timer" && minutes.value === String(defaults.pomodoro.work_minutes)) minutes.value = String(defaults.default_minutes);
    cyclesField.hidden = mode !== "pomodoro";
    minimumField.hidden = mode !== "stopwatch";
  };
  modeSelect.addEventListener("change", sync);
  const profileField = field("Perfil", el("select", { name: "profile", id: `f-perfil-${compact}` }, profiles.map((p) => el("option", { value: p, selected: p === defaults.default_profile, text: p }))), `f-perfil-${compact}`);
  if (compact) profileField.hidden = true;
  form.append(
    el("h2", { text: "Empieza una sesión" }),
    compact ? null : el("p", { class: "form-intro", text: "Mientras dura, se bloquea lo que diga su perfil. Empezar y terminar son gratis; rendirse antes de tiempo cuesta lo que diga la rigidez." }),
    el(
      "div",
      { class: "campos" },
      field("Nombre", el("input", { name: "name", id: `f-nombre-${compact}`, type: "text", maxlength: "60", placeholder: "Tema 4 · Física", autocomplete: "off" }), `f-nombre-${compact}`),
      field("Modo", modeSelect, `f-modo-${compact}`),
      minutesField,
      cyclesField,
      minimumField,
    ),
    fold(
      "sesion-larga",
      "Más opciones",
      false,
      el(
        "div",
        { class: "campos" },
        profileField,
        field("Rigidez", rigidity, `f-rigidez-${compact}`, compact ? null : "rendirse: none gratis · delay esperar · challenge desafío · locked imposible"),
      ),
      awayField(away),
    ),
    el("button", { type: "submit", class: "boton boton-fuerte boton-ancho", text: "Empezar" }),
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const mode = data.get("mode");
    const session = { mode, away: away.checked, profile: data.get("profile"), rigidity: data.get("rigidity") };
    if (data.get("name")) session.name = data.get("name");
    if (mode !== "stopwatch") session.minutes = Number(data.get("minutes"));
    if (mode === "pomodoro") session.cycles = Number(data.get("cycles"));
    if (mode === "stopwatch") session.min_minutes = Number(data.get("min_minutes"));
    runAction({ kind: "session_start", session });
  });
  sync();
  const last = info && info.last;
  fill(box,
    form,
    last
      ? el("p", { class: "ultima" }, el("strong", { text: `Última: «${last.name}» ` }), `${lastText(last)} · ${duration(last.active_s)}${last.summary_text ? ` · ${last.summary_text}` : ""}`)
      : null,
  );
}

// ---- sesiones del día ---------------------------------------------------------------------------
function renderSessionsList() {
  const box = $("#sesiones-lista");
  if (!box || !state.day) return;
  const sessions = state.day.sessions;
  const reasonText = (s) => (!s.ended_at ? "en marcha" : lastText(s));
  fill(box,
    el("h2", { text: "Sesiones de hoy" }),
    sessions.length
      ? table(["Empezó", "Nombre", "Modo", "Duración", "Cómo acabó", "Resumen"], sessions.map((s) => [hhmm(s.started_at), s.name, MODE_NAMES[s.mode], duration(s.active_s), reasonText(s), s.summary_text || "—"]))
      : el("p", { class: "vacio", text: "Hoy no has hecho ninguna. La primera es la que más cuesta." }),
  );
}

// ---- horarios ------------------------------------------------------------------------------------
function renderSchedules() {
  const box = $("#horarios-lista");
  if (!box || !state.schedules) return;
  const items = state.schedules;
  const list = items.length
    ? el(
        "ul",
        { class: "horarios" },
        items.map((s) =>
          el(
            "li",
            { class: s.active_until ? "activo" : "" },
            el("span", { class: "h-nombre", text: s.name }),
            el("span", { class: "h-cuando", text: `${s.days.join(", ")} · ${s.start}–${s.end}` }),
            el("span", { class: "h-perfil", text: `perfil ${s.profile} · ${s.rigidity}` }),
            el("span", { class: "h-estado", text: s.active_until ? `ACTIVO hasta las ${hhmm(s.active_until)}` : s.skipped ? "saltado esta vez" : s.next_start ? `empieza el ${new Date(s.next_start * 1000).toLocaleString("es-ES", { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : "" }),
            el(
              "span",
              { class: "h-acciones" },
              s.active_until ? el("button", { type: "button", class: "mini", onclick: () => runAction({ kind: "schedule_skip", id: s.id }), text: "Saltar esta vez" }) : null,
              el("button", { type: "button", class: "mini mini-quitar", onclick: () => runAction({ kind: "schedule_rm", id: s.id }), text: "Borrar" }),
            ),
          ),
        ),
      )
    : el("p", { class: "vacio", text: "No tienes horarios. Crea uno: bloquean solos a su hora, sin que hagas nada." });
  const profiles = state.config ? state.config.profiles.map((p) => p.name) : ["estudio", "solo_productivo"];
  const form = el(
    "form",
    { class: "form-horario", "aria-label": "Crear un horario" },
    el(
      "div",
      { class: "campos" },
      el("label", { class: "campo" }, el("span", { text: "Nombre" }), el("input", { name: "name", required: true, maxlength: "60", placeholder: "Estudio" })),
      el("label", { class: "campo" }, el("span", { text: "Días" }), el("input", { name: "days", required: true, placeholder: "lun-vie", value: "lun-vie" })),
      el("label", { class: "campo" }, el("span", { text: "Desde" }), el("input", { name: "start", type: "time", required: true, value: "16:00" })),
      el("label", { class: "campo" }, el("span", { text: "Hasta" }), el("input", { name: "end", type: "time", required: true, value: "19:00" })),
      el("label", { class: "campo" }, el("span", { text: "Perfil" }), el("select", { name: "profile" }, profiles.map((p) => el("option", { value: p, text: p })))),
      el("label", { class: "campo" }, el("span", { text: "Rigidez" }), el("select", { name: "rigidity" }, ["none", "delay", "challenge", "locked"].map((r) => el("option", { value: r, text: r })))),
    ),
    el("p", { class: "nota", text: "Días: lun-vie, lun,mie,vie, finde o todos. Si «hasta» es antes que «desde», cruza la medianoche." }),
    el("button", { type: "submit", class: "boton boton-fuerte", text: "Crear horario" }),
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form).entries());
    runAction({ kind: "schedule_add", schedule: data }).then((ok) => ok && form.reset());
  });
  fill(box, el("h2", { text: "Horarios" }), list, fold("horario-nuevo", "Nuevo horario", !items.length, form));
}

// ---- reglas y config.yaml ---------------------------------------------------------------------
// «2 d 23 h» para esperas de días (la cuarentena); lo demás, como siempre.
function longDuration(seconds) {
  if (seconds < 86400) return duration(seconds);
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  return hours ? `${days} d ${hours} h` : `${days} d`;
}

// ---- lo pendiente: lo que relaja espera al desafío; lo que quita una distracción, a la cuarentena ----
function pendingBanner(detail) {
  if (!detail || !detail.items || !detail.items.length) return null;
  const now = serverNow();
  const hard = detail.hard.length > 0;
  const ready = !detail.ready_at || detail.ready_at <= now;
  const head = !hard
    ? el("p", { class: "pendiente-cabeza" }, icon("alert", "icon"), el("strong", { text: "Pendiente." }), " Relaja: no vale hasta superar el desafío.")
    : ready
      ? el("p", { class: "pendiente-cabeza" }, icon("alert", "icon"), el("strong", { text: "Cuarentena cumplida." }), " Si sigues queriéndolo, cuesta el desafío duro.")
      : el("p", { class: "pendiente-cabeza" }, icon("alert", "icon"), el("strong", { text: "En cuarentena." }), ` Podrás aplicarlo ${whenText(detail.ready_at)} (quedan ${longDuration(detail.ready_at - now)}).`);
  return el(
    "div",
    { class: hard ? "pendiente pendiente-cuarentena" : "pendiente", role: "status" },
    head,
    el("ul", { class: "pendiente-lista" }, detail.items.map((item) => el("li", {}, item.hard ? el("span", { class: "marca-dura", text: "3 días" }) : null, item.text))),
    hard ? el("p", { class: "nota", text: "Sacar algo de distracción o bajar la fricción no se decide en caliente. Si lo deshaces antes, no pasa nada." }) : null,
    el(
      "div",
      { class: "botones pendiente-botones" },
      el("button", { type: "button", class: "boton", onclick: revertPending, text: "Deshacer" }),
      el("button", {
        type: "button",
        class: "boton boton-fuerte",
        disabled: hard && !ready,
        onclick: () => runAction({ kind: "config_apply" }),
        text: !hard ? "Aplicar (desafío)" : ready ? "Aplicar (desafío duro)" : "En cuarentena",
      }),
    ),
  );
}

// Volver a como está aplicado endurece: gratis y al momento.
async function revertPending() {
  const answer = await guarded(api("POST", "/api/config/revert", {}));
  if (!answer) return;
  toast(answer.ok ? answer.message : answer.error, answer.ok ? "ok" : "error");
  await Promise.all([refreshConfig(), refreshSettings(true), refreshStatus()]);
}

// ---- clasificar de un clic --------------------------------------------------------------------------------
async function classifyThing(kind, value, category) {
  const answer = await guarded(api("POST", "/api/classify", { kind, value, category }));
  if (!answer) return null;
  toast(answer.ok ? answer.message : answer.error, answer.ok ? (answer.quarantine || answer.pending ? "warn" : "ok") : "error");
  await Promise.all([refreshUnclassified(), refreshDay(), refreshConfig(), refreshStatus(), refreshSettings(true)]);
  if (answer.ok && (answer.quarantine || answer.pending)) setTimeout(() => { refreshConfig(); refreshSettings(true); }, 1500);
  return answer;
}

function choiceButtons(onPick, label, suggested = null) {
  return el(
    "div",
    { class: "clasif-botones", role: "group", "aria-label": label },
    CHOICES.map(([category, text, iconName]) =>
      el(
        "button",
        {
          type: "button",
          class: `mini clasif-boton clasif-${category}${category === suggested ? " sugerida" : ""}`,
          "data-categoria": category,
          title: category === suggested ? "La sugerencia" : null,
          onclick: () => onPick(category),
        },
        icon(iconName, "icon icon-s"),
        el("span", { text }),
      ),
    ),
  );
}

async function refreshUnclassified() {
  const data = await guarded(api("GET", "/api/unclassified?limit=40"));
  if (data && data.ok) state.unclassified = data;
  renderUnclassified();
}

// ---- clasificar rápido: teclado, marcar varias, sugerencias y dominio entero -----------------------
const KEYS = { p: "productive", n: "neutral", d: "distracting", x: "blocked" };
const SHOWN_UNCLASSIFIED = 15;
const clasif = { active: 0, checked: new Set(), whole: new Set(), busy: false };

function itemKey(item) {
  return `${item.kind}:${item.value}`;
}

// Lo que se manda al vigilante: con «todo el dominio» marcado, la web entera (google.com y no mail.google.com).
function target(item) {
  const value = item.base && clasif.whole.has(itemKey(item)) ? item.base : item.value;
  return { kind: item.kind, value };
}

function shownItems() {
  const data = state.unclassified;
  return data ? data.items.slice(0, SHOWN_UNCLASSIFIED) : [];
}

// Prohibir no tiene vuelta atrás fácil (3 días de cuarentena): siempre se confirma.
function confirmBlock(names) {
  return window.confirm(`¿Prohibir ${names}? Desprohibirlo luego cuesta 3 días de cuarentena y un desafío duro.`);
}

async function classifyMany(items, category) {
  if (clasif.busy || !items.length) return;
  if (category === "blocked" && !confirmBlock(items.length === 1 ? items[0].label : `${items.length} cosas`)) return;
  clasif.busy = true;
  try {
    if (items.length === 1) {
      const t = target(items[0]);
      await classifyThing(t.kind, t.value, category || items[0].suggested);
    } else {
      const answer = await guarded(api("POST", "/api/classify/many", { items: items.map((i) => ({ ...target(i), category: category || i.suggested })) }));
      if (answer) {
        const waiting = answer.results && answer.results.some((r) => r.pending || r.quarantine);
        toast(answer.message || answer.error, !answer.ok ? "error" : waiting ? "warn" : "ok");
      }
      await Promise.all([refreshUnclassified(), refreshDay(), refreshConfig(), refreshStatus(), refreshSettings(true)]);
    }
  } finally {
    clasif.busy = false;
  }
  for (const item of items) clasif.checked.delete(itemKey(item));
  clasif.active = Math.min(clasif.active, Math.max(0, shownItems().length - 1));
  renderUnclassified();
  focusActive();
}

function acceptSuggestions() {
  const items = shownItems().filter((i) => i.suggested);
  const all = (state.unclassified.items || []).filter((i) => i.suggested);
  classifyMany(all.length ? all : items, null);
}

function focusActive() {
  const row = $(`#sin-clasificar .clasif[data-i="${clasif.active}"]`);
  if (row && $("#sin-clasificar").contains(document.activeElement)) row.focus();
}

function renderUnclassified() {
  const box = $("#sin-clasificar");
  if (!box) return;
  const data = state.unclassified;
  if (!data || !data.items.length) {
    box.hidden = true;
    box.replaceChildren();
    return;
  }
  box.hidden = false;
  const shown = shownItems();
  const keys = new Set(data.items.map(itemKey));
  for (const key of [...clasif.checked]) if (!keys.has(key)) clasif.checked.delete(key);
  clasif.active = Math.min(clasif.active, shown.length - 1);
  const suggested = data.items.filter((i) => i.suggested).length;
  const marked = data.items.filter((i) => clasif.checked.has(itemKey(i)));
  const rows = shown.map((item, index) => {
    const key = itemKey(item);
    const check = el("input", { type: "checkbox", checked: clasif.checked.has(key), "aria-label": `Marcar ${item.label}`, tabindex: "-1" });
    check.addEventListener("change", () => {
      if (check.checked) clasif.checked.add(key);
      else clasif.checked.delete(key);
      renderUnclassified();
    });
    const whole = item.base
      ? (() => {
          const box2 = el("input", { type: "checkbox", checked: clasif.whole.has(key), tabindex: "-1" });
          box2.addEventListener("change", () => {
            if (box2.checked) clasif.whole.add(key);
            else clasif.whole.delete(key);
          });
          return el("label", { class: "clasif-entero" }, box2, `todo ${item.base}`);
        })()
      : null;
    const buttons = choiceButtons((category) => { clasif.active = index; classifyMany([item], category); }, `Qué es ${item.label}`, item.suggested);
    const row = el(
      "li",
      { class: index === clasif.active ? "clasif activa" : "clasif", "data-valor": item.value, "data-i": String(index), tabindex: index === clasif.active ? "0" : "-1" },
      check,
      el(
        "div",
        { class: "clasif-que" },
        el("strong", { text: item.label }),
        el("span", { class: "clasif-tipo", text: item.kind === "domain" ? "web" : "app" }),
        item.suggested ? el("span", { class: "clasif-sugerida", text: `· sugerido: ${CATEGORIES[item.suggested].label.toLowerCase()}` }) : null,
        whole ? el("br") : null,
        whole,
      ),
      el("p", { class: "clasif-tiempo", text: `${duration(item.seconds)} en 7 días${item.today >= 60 ? ` · ${duration(item.today)} hoy` : ""}` }),
      buttons,
    );
    row.addEventListener("focus", () => {
      if (clasif.active !== index) {
        clasif.active = index;
        for (const other of $$(".clasif", box)) {
          const on = other === row;
          other.classList.toggle("activa", on);
          other.tabIndex = on ? 0 : -1;
        }
      }
    });
    return row;
  });
  const bar = marked.length
    ? el(
        "div",
        { class: "clasif-barra", role: "group", "aria-label": "Clasificar las marcadas" },
        el("strong", { text: `${marked.length} marcada${marked.length === 1 ? "" : "s"}:` }),
        choiceButtons((category) => classifyMany(marked, category), "Qué son las marcadas"),
        el("button", { type: "button", class: "mini mini-quitar", onclick: () => { clasif.checked.clear(); renderUnclassified(); }, text: "Desmarcar" }),
      )
    : null;
  fill(
    box,
    el(
      "div",
      { class: "clasif-cabeza" },
      el("h2", { text: `Sin clasificar (${data.count})` }),
      suggested
        ? el("button", { type: "button", class: "boton boton-fuerte", onclick: acceptSuggestions, text: `Aceptar ${suggested} sugerencia${suggested === 1 ? "" : "s"}` })
        : null,
    ),
    el("p", { class: "nota", text: `${duration(data.total_s)} esta semana sin etiqueta: cuenta como ${data.default === "neutral" ? "neutral" : data.default}. La primera vez es gratis.` }),
    fold("sin-clasificar", "Verlas una a una", false,
    el("ul", { class: "clasif-lista", "aria-label": "Lo que falta por clasificar" }, rows),
    data.count > shown.length ? el("p", { class: "nota", text: `Y ${data.count - shown.length} más: salen según clasificas estas.` }) : null,
    bar,
    el(
      "p",
      { class: "teclas" },
      "Teclado: ",
      el("kbd", { text: "P" }), " productivo · ",
      el("kbd", { text: "N" }), " neutral · ",
      el("kbd", { text: "D" }), " distracción · ",
      el("kbd", { text: "X" }), " prohibir · ",
      el("kbd", { text: "A" }), " aceptar la sugerencia · ",
      el("kbd", { text: "↑" }), el("kbd", { text: "↓" }), " moverse · ",
      el("kbd", { text: "Espacio" }), " marcar · ",
      el("kbd", { text: "E" }), " todo el dominio",
    )),
  );
}

// Las teclas valen con el foco dentro del panel: fuera de él, las mismas letras llevan a las secciones.
document.addEventListener("keydown", (event) => {
  if (currentTab() !== "hoy" || !abiertos["sin-clasificar"] || event.ctrlKey || event.metaKey || event.altKey) return;
  const tag = (event.target && event.target.tagName) || "";
  if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) && event.target.type !== "checkbox") return;
  if (document.querySelector("dialog[open]")) return;
  const box = $("#sin-clasificar");
  const items = shownItems();
  if (!box || box.hidden || !items.length || !box.contains(event.target)) return;
  const key = event.key.toLowerCase();
  const item = items[Math.min(clasif.active, items.length - 1)];
  let handled = true;
  if (key === "arrowdown" || key === "j") clasif.active = Math.min(items.length - 1, clasif.active + 1);
  else if (key === "arrowup" || key === "k") clasif.active = Math.max(0, clasif.active - 1);
  else if (key === " " && !["BUTTON", "INPUT", "SUMMARY"].includes(tag)) {
    const k = itemKey(item);
    if (clasif.checked.has(k)) clasif.checked.delete(k);
    else clasif.checked.add(k);
  } else if (key === "e" && item.base) {
    const k = itemKey(item);
    if (clasif.whole.has(k)) clasif.whole.delete(k);
    else clasif.whole.add(k);
  } else if (KEYS[key]) {
    const marked = (state.unclassified.items || []).filter((i) => clasif.checked.has(itemKey(i)));
    event.preventDefault();
    classifyMany(marked.length ? marked : [item], KEYS[key]);
    return;
  } else if (key === "a" && item.suggested) {
    event.preventDefault();
    classifyMany([item], item.suggested);
    return;
  } else handled = false;
  if (!handled) return;
  event.preventDefault();
  renderUnclassified();
  const row = $(`#sin-clasificar .clasif[data-i="${clasif.active}"]`);
  if (row) {
    row.focus();
    row.scrollIntoView({ block: "nearest" });
  }
});

function renderRules() {
  const box = $("#reglas-cuerpo");
  if (!box || !state.config) return;
  const config = state.config;
  const blocked = el(
    "section",
    { class: "bloque" },
    el("h2", { text: "Lista prohibida" }),
    el("p", { class: "nota", text: "Siempre bloqueado, tengas o no presupuesto. Añadir es gratis y vale al momento. Quitar es lo más caro: 3 días de cuarentena y un desafío duro." }),
    el("ul", { class: "etiquetas" }, config.blocked.domains.map((d) => el("li", { text: d })), config.blocked.apps.map((a) => el("li", { text: `app: ${a}` }))),
    (() => {
      const form = el(
        "form",
        { class: "fila-form", "aria-label": "Añadir a la lista prohibida" },
        el("input", { name: "domain", required: true, placeholder: "youtube.com", "aria-label": "Dominio", autocomplete: "off" }),
        el("button", { type: "submit", class: "boton boton-fuerte", text: "Prohibir" }),
      );
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const answer = await guarded(api("POST", "/api/block/add", { domain: new FormData(form).get("domain") }));
        if (!answer) return;
        toast(answer.ok ? answer.message : answer.error, answer.ok ? "ok" : "error");
        if (answer.ok) form.reset();
        await refreshConfig();
      });
      return form;
    })(),
  );
  const kindName = "clasificar-tipo";
  const what = el("input", { name: "value", id: "clasificar-que", required: true, placeholder: "chatgpt.com", "aria-label": "Web o app", autocomplete: "off" });
  const kinds = el(
    "div",
    { class: "tipos", role: "radiogroup", "aria-label": "Qué es" },
    [["domain", "Web"], ["app", "App"]].map(([value, text], i) =>
      el("label", { class: "tipo" }, el("input", { type: "radio", name: kindName, value, checked: i === 0, onchange: () => { what.placeholder = value === "domain" ? "chatgpt.com" : "org.gnome.Papers"; } }), el("span", { text })),
    ),
  );
  const classify = el(
    "section",
    { class: "bloque" },
    el("h2", { text: "Clasificar" }),
    el("p", { class: "nota", text: "Lo nuevo y lo que endurece vale al momento. Neutral a productivo cuesta el desafío; sacar algo de distracción o de la lista prohibida, 3 días de cuarentena y un desafío duro." }),
    el("div", { class: "fila-form" }, kinds, what),
    choiceButtons(async (category) => {
      const value = what.value.trim();
      if (!value) {
        toast("Escribe primero la web o la app.", "warn");
        what.focus();
        return;
      }
      const kind = $(`input[name=${kindName}]:checked`).value;
      const answer = await classifyThing(kind, value, category);
      if (answer && answer.ok) what.value = "";
    }, "Qué es"),
  );
  const profiles = fold(
    "perfiles",
    `Perfiles (${config.profiles.length})`,
    false,
    el("p", { class: "nota", text: "Lo que bloquea un horario o una sesión mientras dura." }),
    table(
      ["Perfil", "Bloquea", "Distracción"],
      config.profiles.map((p) => [
        p.name,
        [p.only_productive ? "todo lo que no sea productivo" : p.block_categories.map((c) => (CATEGORIES[c] ? CATEGORIES[c].label.toLowerCase() : c)).join(", "), ...p.block_domains, ...p.block_apps.map((a) => `app ${a}`)].filter(Boolean).join(", ") || "—",
        p.budget_zero ? "a 0" : "la de siempre",
      ]),
    ),
  );
  const rules = fold(
    "reglas",
    `Reglas (${config.rules.length})`,
    false,
    el("p", { class: "nota", text: "En orden: la primera que encaja decide la categoría." }),
    table(
      ["Regla", "Categoría", "Si…"],
      config.rules.map((r) => [
        r.name,
        CATEGORIES[r.category] ? CATEGORIES[r.category].label : r.category,
        [r.apps.length ? `app ${r.apps.join(", ")}` : null, r.domains.length ? `web ${r.domains.join(", ")}` : null, r.title ? `título /${r.title}/` : null, r.url ? `dirección /${r.url}/` : null].filter(Boolean).join(" y "),
      ]),
    ),
  );
  const challenges = fold(
    "desafios",
    `Desafíos (${config.challenges.length})`,
    false,
    table(["Desafío", "Qué es"], config.challenges.map((c) => [c.name, c.describe])),
    el("button", { type: "button", class: "boton", onclick: () => runAction({ kind: "practice" }), text: "Practicar uno (sin consecuencias)" }),
  );
  const editor = el("textarea", { class: "editor", id: "editor", spellcheck: "false", "aria-label": "config.yaml", rows: "24" });
  editor.value = config.text;
  const pending = pendingBanner(config.pending_detail);
  const problems = el("ul", { class: "problemas", id: "problemas" });
  const save = el("button", {
    type: "button",
    class: "boton boton-fuerte",
    text: "Guardar config.yaml",
    onclick: async () => {
      const answer = await guarded(api("POST", "/api/config/save", { text: editor.value }));
      if (!answer) return;
      problems.replaceChildren(...(answer.problems || []).map((p) => el("li", { text: p })));
      toast(answer.ok ? answer.message : answer.error, answer.ok ? (answer.pending ? "warn" : "ok") : "error");
      setTimeout(refreshConfig, 1500);
    },
  });
  const file = fold(
    "config",
    "config.yaml, a mano",
    false,
    el("p", { class: "nota", text: `${config.path} · lo que endurece se aplica al momento; lo que relaja espera al desafío, y lo que quita una distracción, a la cuarentena.` }),
    editor,
    problems,
    el("div", { class: "botones" }, save),
  );
  fill(box, pending, el("div", { class: "reglas-rejilla" }, classify, blocked), el("div", { class: "plegables" }, rules, profiles, challenges, file));
}

// ---- ajustes: los valores de config.yaml, con un formulario ---------------------------------------
function settingInput(item) {
  const id = `aj-${item.key.replace(/\./g, "-")}`;
  let input;
  if (item.kind === "bool") {
    input = el("input", { type: "checkbox", id, name: item.key, checked: item.value });
  } else if (item.kind === "choice") {
    input = el("select", { id, name: item.key }, item.choices.map((c) => el("option", { value: c, selected: c === item.value, text: c })));
  } else {
    input = el("input", { type: "number", id, name: item.key, min: String(item.min), max: String(item.max), step: item.integer ? "1" : "any", value: String(item.value), required: true });
  }
  input.dataset.original = item.kind === "bool" ? String(item.value) : String(item.value);
  const row = el(
    "label",
    { class: item.kind === "bool" ? "ajuste ajuste-si" : "ajuste", for: id },
    el("span", { class: "ajuste-nombre", text: item.label }),
    input,
    item.help ? el("small", { text: item.help }) : null,
  );
  return row;
}

function renderSettings() {
  const box = $("#ajustes-cuerpo");
  if (!box || !state.settings) return;
  const data = state.settings;
  const form = el("form", { class: "ajustes", "aria-label": "Límites" });
  for (const group of data.groups) {
    form.append(fold(`limites:${group.name}`, group.name, !small(), group.settings.map(settingInput)));
  }
  const pending = pendingBanner(data.pending_detail);
  const save = el("button", { type: "submit", class: "boton boton-fuerte", text: "Guardar ajustes" });
  form.append(el("div", { class: "ajustes-pie" }, el("p", { class: "nota", text: "Endurecer es gratis y vale al momento. Lo que relaja espera al desafío; bajar la fricción, 3 días de cuarentena. Para reglas, perfiles y clasificar, la pestaña Reglas." }), save));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const changes = {};
    for (const input of $$("input, select", form)) {
      const value = input.type === "checkbox" ? input.checked : input.value;
      if (String(value) !== input.dataset.original) changes[input.name] = input.type === "number" ? Number(value) : value;
    }
    if (!Object.keys(changes).length) {
      toast("No has cambiado nada.", "warn");
      return;
    }
    const answer = await guarded(api("POST", "/api/settings/save", { changes }));
    if (!answer) return;
    toast(answer.ok ? answer.message : [answer.error, ...(answer.problems || [])].join(" · "), answer.ok ? (answer.pending ? "warn" : "ok") : "error");
    setTimeout(() => {
      refreshSettings(true); // ya guardado: se vuelve a pintar con lo nuevo (y lo pendiente)
      refreshStatus();
    }, 1500);
  });
  fill(box, pending, form);
}

async function refreshSettings(force = false) {
  const data = await guarded(api("GET", "/api/settings"));
  if (data && data.ok) {
    // No se borra lo que estás escribiendo: solo cuenta un campo, no un botón.
    const active = document.activeElement;
    const editing = active && active.matches && active.matches("input, select, textarea") && active.closest("#ajustes-cuerpo");
    state.settings = data;
    if (force || !editing) renderSettings();
  }
}

// ---- acciones con fricción (los desafíos, en el navegador) ---------------------------------------
async function runAction(action) {
  if (action.kind === "session_start") action.session = { away: onPhone(), ...action.session };
  const answer = await guarded(api("POST", "/api/action/start", { action }));
  if (!answer) return false;
  if (!answer.ok) {
    toast(answer.error || "no se pudo", answer.refused ? "warn" : "error");
    return false;
  }
  if (answer.done) {
    toast(answer.message);
    await refreshAll();
    return true;
  }
  return challenge(answer.session);
}

function challenge(first) {
  return new Promise((resolve) => {
    const dialog = $("#friccion");
    let session = first;
    let beat = null;
    let finished = false;
    const close = async (ok) => {
      if (finished) return;
      finished = true;
      clearInterval(beat);
      if (!ok) {
        await guarded(api("POST", "/api/action/cancel", { id: session.id }));
        toast("Te has echado atrás. Todo sigue como estaba.", "warn");
      }
      dialog.close();
      await refreshAll();
      resolve(ok);
    };
    const handle = async (result) => {
      if (!result) return;
      if (result.done) {
        toast(result.message);
        await close(true);
      } else if (result.ok && result.session) {
        session = result.session;
        draw();
      } else if (result.ok && result.wait_s !== undefined) {
        const left = $("#espera");
        if (left) left.textContent = clock(result.wait_s);
      } else if (result.retry) {
        $("#friccion-error").textContent = result.error;
      } else {
        clearInterval(beat);
        finished = true;
        $("#friccion-error").textContent = result.error || "desafío perdido";
        fill($("#friccion-cuerpo"), el("button", { type: "button", class: "boton", text: "Cerrar", onclick: () => { dialog.close(); refreshAll(); resolve(false); } }));
      }
    };
    const step = (answer) => guarded(api("POST", "/api/action/step", { id: session.id, answer })).then(handle);
    const draw = () => {
      clearInterval(beat);
      const s = session.step;
      $("#friccion-error").textContent = "";
      $("#friccion-paso").textContent = `Paso ${s.number} de ${s.total}`;
      const body = $("#friccion-cuerpo");
      if (s.kind === "wait") {
        fill(body,
          el("p", { class: "friccion-txt", text: "Espera con esta ventana abierta. Si la cierras o te vas, empiezas de cero." }),
          el("p", { class: "reloj", id: "espera", text: clock(s.seconds) }),
        );
        beat = setInterval(() => step(null), 1000); // «sigo aquí»
      } else if (s.kind === "copy_text") {
        const area = el("textarea", { class: "copia", rows: "6", spellcheck: "false", autocomplete: "off", "aria-label": "Escribe aquí el texto" });
        for (const type of ["paste", "drop"]) area.addEventListener(type, (event) => { event.preventDefault(); $("#friccion-error").textContent = "Pegar no vale. A mano."; });
        area.addEventListener("beforeinput", (event) => {
          if (event.inputType === "insertFromPaste" || event.inputType === "insertFromDrop") event.preventDefault();
        });
        const form = el("form", {}, area, el("button", { type: "submit", class: "boton boton-fuerte", text: "Enviar" }));
        form.addEventListener("submit", (event) => { event.preventDefault(); step(area.value); });
        fill(body, el("p", { class: "friccion-txt", text: "Cópialo a mano. Pegar no vale y se nota si vas demasiado rápido." }), el("blockquote", { class: "a-copiar", text: s.text }), form);
        area.focus();
      } else {
        const inputs = s.questions.map((q, i) => el("label", { class: "cuenta" }, el("span", { text: `${q} =` }), el("input", { type: "number", required: true, name: `q${i}`, inputmode: "numeric" })));
        const form = el("form", {}, el("div", { class: "cuentas" }, inputs), el("button", { type: "submit", class: "boton boton-fuerte", text: "Comprobar" }));
        form.addEventListener("submit", (event) => { event.preventDefault(); step(inputs.map((label) => $("input", label).value)); });
        fill(body, el("p", { class: "friccion-txt", text: "Resuélvelas. Sin prisas: nadie hace cuentas a la velocidad de un copia-pega." }), form);
        $("input", inputs[0]).focus();
      }
    };
    $("#friccion-que").textContent = `Para ${session.description} tienes que ganártelo.`;
    $("#friccion-desafio").textContent = `Desafío: ${session.challenge}${session.factor > 1 ? ` (×${session.factor} por la escalada de hoy)` : ""}`;
    $("#friccion-rendirse").onclick = () => close(false);
    dialog.onclose = () => { if (!finished) close(false); };
    dialog.showModal();
    draw();
  });
}

// ---- cabecera ---------------------------------------------------------------------------------
const PHONE_PERMITS = { usage: "ver qué app tienes delante", overlay: "ponerse encima de otras apps" };

function phoneNotice(phone) {
  if (!phone) return "";
  if (phone.silent) return `El móvil (${phone.name}) no da señales desde ${whenText(phone.seen)}: puede que ahí no se esté contando ni bloqueando nada. Abre Stay Hard en él.`;
  const lost = phone.lost.map((what) => PHONE_PERMITS[what]).filter(Boolean);
  return lost.length ? `El móvil (${phone.name}) no puede bloquear: le falta el permiso para ${lost.join(" y ")}. Abre Stay Hard en él.` : "";
}

function renderHeader() {
  const pill = $("#estado");
  if (!pill) return;
  if (state.down || !state.status) {
    pill.className = "estado estado-caido";
    fill(pill, icon("cross", "icon icon-s"), el("span", { text: "El vigilante no responde" }));
    return;
  }
  if (state.status.alone) {
    pill.className = "estado estado-aviso";
    pill.title = `Vas con la copia del móvil (${whenText(state.status.alone.since)}). Lo que hagas se junta solo cuando vuelva el ordenador.`;
    fill(pill, icon("alert", "icon icon-s"), el("span", { text: "Sin el ordenador" }));
    return;
  }
  const b = state.status.browser || {};
  const zen = !b.seen ? "Zen sin extensión" : b.fresh ? "Zen conectado" : "Zen callado";
  const fine = b.seen && b.fresh;
  pill.className = fine ? "estado" : "estado estado-aviso";
  pill.title = `Vigilando · ${zen}`;
  fill(pill, el("i", { class: "pulso", "aria-hidden": "true" }), el("span", { text: fine ? "Vigilando" : zen }));
  const phone = $("#aviso-movil");
  if (phone) {
    const notice = phoneNotice(state.status.phone);
    if (phone.textContent !== notice) phone.textContent = notice;
    phone.hidden = !notice;
  }
  const pending = $("#aviso-pendiente");
  const detail = state.status.pending_detail;
  if (pending) pending.hidden = !(detail && detail.items && detail.items.length);
  const text = $("#aviso-pendiente-texto");
  if (text && detail) {
    text.textContent = !detail.hard.length
      ? "Hay un cambio de config.yaml pendiente: relaja algo y no se aplica hasta superar el desafío."
      : detail.ready_at > serverNow()
        ? `En cuarentena: ${detail.hard[0]}. No se decide en caliente: podrás aplicarlo ${whenText(detail.ready_at)}.`
        : `Cuarentena cumplida: ${detail.hard[0]}. Si sigues queriéndolo, cuesta el desafío duro.`;
  }
}

// ---- preferencias del panel (sin fricción) ---------------------------------------------------------
const ZOOM = { "pequeña": 0.9, normal: 1, grande: 1.15, enorme: 1.3 };

async function refreshPrefs() {
  const data = await guarded(api("GET", "/api/prefs"));
  if (data && data.ok) {
    state.prefs = data.prefs;
    state.prefsMeta = data;
  }
  applyPrefs();
  renderPrefs();
  renderHoyExtra();
}

function applyPrefs() {
  const prefs = state.prefs;
  if (!prefs) return;
  document.documentElement.dataset.acento = prefs.accent;
  document.documentElement.style.zoom = ZOOM[prefs.text_size] && ZOOM[prefs.text_size] !== 1 ? String(ZOOM[prefs.text_size]) : "";
  const hoy = $("#hoy-rejilla");
  const dia = $("#dia-rejilla");
  if (!hoy || !dia) return;
  prefs.hoy_panels.forEach((panel, index) => {
    const node = $(`[data-hoy="${panel.id}"]`);
    if (!node) return;
    const toDay = !panel.on && node.hasAttribute("data-dia"); // lo que quitas de Hoy no se pierde: está en Tiempo → Día
    const home = toDay ? dia : hoy;
    if (node.parentNode !== home) home.append(node);
    node.style.order = String(index);
    node.classList.toggle("oculto-pref", !panel.on && !toDay);
  });
  $("#dia-vacio").hidden = dia.childElementCount > 0;
}

async function savePrefs(changes, message) {
  const answer = await guarded(api("POST", "/api/prefs", { prefs: changes }));
  if (!answer) return false;
  if (!answer.ok) {
    toast(answer.error || "no se pudo", "error");
    return false;
  }
  state.prefs = answer.prefs;
  applyPrefs();
  if (message) toast(message);
  renderHoyExtra();
  refreshExtra();
  return true;
}

function renderPrefs() {
  const box = $("#prefs-cuerpo");
  const meta = state.prefsMeta;
  if (!box || !state.prefs || !meta) return;
  if (box.contains(document.activeElement) && box.dataset.pintado === "1") return; // no pisar lo que estás tocando
  box.dataset.pintado = "1";
  const prefs = state.prefs;
  let panels = prefs.hoy_panels.map((p) => ({ ...p }));
  const labels = Object.fromEntries(meta.panels.map((p) => [p.id, p.label]));
  const list = el("ul", { class: "paneles-lista", "aria-label": "Paneles de Hoy, en orden" });
  const drawList = (focusId, focusDir) => {
    list.replaceChildren(
      ...panels.map((panel, index) => {
        const check = el("input", { type: "checkbox", checked: panel.on });
        check.addEventListener("change", () => (panel.on = check.checked));
        const move = (dir) => {
          const other = index + dir;
          if (other < 0 || other >= panels.length) return;
          [panels[index], panels[other]] = [panels[other], panels[index]];
          drawList(panel.id, dir);
        };
        return el(
          "li",
          { "data-panel": panel.id },
          el("label", {}, check, labels[panel.id] || panel.id),
          el("button", { type: "button", class: "mini", "data-dir": "-1", disabled: index === 0, "aria-label": `Subir ${labels[panel.id]}`, onclick: () => move(-1), text: "↑" }),
          el("button", { type: "button", class: "mini", "data-dir": "1", disabled: index === panels.length - 1, "aria-label": `Bajar ${labels[panel.id]}`, onclick: () => move(1), text: "↓" }),
        );
      }),
    );
    if (focusId) {
      const button = $(`[data-panel="${focusId}"] [data-dir="${focusDir}"]`, list) || $(`[data-panel="${focusId}"] .mini:not([disabled])`, list);
      if (button) button.focus();
    }
  };
  drawList();
  const accents = el(
    "div",
    { class: "muestras", role: "radiogroup", "aria-label": "Color de acento" },
    meta.accents.map((name) =>
      el("label", { class: "muestra" }, el("input", { type: "radio", name: "accent", value: name, checked: prefs.accent === name }), el("i", { class: `muestra-${name}` }), name),
    ),
  );
  const size = el("select", { name: "text_size", id: "pref-letra" }, meta.text_sizes.map((s) => el("option", { value: s, selected: prefs.text_size === s, text: s })));
  const goal = el("input", { type: "number", id: "pref-objetivo", name: "goal_hours", min: "0.5", max: "16", step: "0.25", value: String(prefs.goal_hours) });
  const sounds = el("input", { type: "checkbox", id: "pref-sonidos", checked: prefs.sounds });
  const askNew = el("input", { type: "checkbox", id: "pref-preguntar", checked: prefs.ask_new });
  const phrases = el("textarea", { id: "pref-frases", rows: "8", placeholder: "Una frase por línea. Sale una cada día debajo de la fecha, en Hoy." });
  phrases.value = prefs.phrases.join("\n");
  // Probar el color y la letra al momento, antes de guardar.
  accents.addEventListener("change", () => (document.documentElement.dataset.acento = $("input:checked", accents).value));
  size.addEventListener("change", () => (document.documentElement.style.zoom = ZOOM[size.value] !== 1 ? String(ZOOM[size.value]) : ""));
  const form = el(
    "form",
    { class: "prefs", "aria-label": "Preferencias del panel" },
    fold("pref-aspecto", "Aspecto", true, el("p", { class: "ajuste-nombre", text: "Color de acento" }), accents, el("label", { class: "ajuste", for: "pref-letra" }, el("span", { class: "ajuste-nombre", text: "Tamaño de letra" }), size)),
    fold(
      "pref-avisos",
      "Avisos y objetivo",
      true,
      el("label", { class: "ajuste ajuste-si", for: "pref-sonidos" }, el("span", { class: "ajuste-nombre", text: "Sonidos de aviso" }), sounds, el("small", { text: "Al terminar una sesión, al empezar un descanso o un pomodoro y al 50, 80 y 100 % del ocio." })),
      el("label", { class: "ajuste ajuste-si", for: "pref-preguntar" }, el("span", { class: "ajuste-nombre", text: "Preguntar al momento por lo nuevo" }), askNew, el("small", { text: "Cuando llevas 20 s con una web o app sin etiqueta, un aviso con botones te pregunta qué es." })),
      el("label", { class: "ajuste", for: "pref-objetivo" }, el("span", { class: "ajuste-nombre", text: "Objetivo diario (horas productivas)" }), goal),
    ),
    fold("pref-paneles", "Paneles de Hoy", !small(), el("p", { class: "nota", text: "Marca los que quieres ver y ordénalos con las flechas. Los del día que quites siguen en Tiempo." }), list),
    fold("pref-frases", "Tus frases", !small(), phrases, el("p", { class: "nota", text: "Escribe las tuyas. Si no hay ninguna, no sale nada." })),
    el("div", { class: "prefs-pie" }, el("p", { class: "nota", text: "Nada de esto relaja tus reglas, así que se guarda al momento." }), el("button", { type: "submit", class: "boton boton-fuerte", text: "Guardar el panel" })),
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const ok = await savePrefs(
      {
        accent: $("input[name=accent]:checked", form).value,
        text_size: size.value,
        goal_hours: Number(goal.value),
        sounds: sounds.checked,
        ask_new: askNew.checked,
        hoy_panels: panels,
        phrases: phrases.value.split("\n"),
      },
      "Panel guardado.",
    );
    if (ok) {
      box.dataset.pintado = "0";
      document.activeElement && document.activeElement.blur();
      renderPrefs();
    }
  });
  fill(box, form);
}

// ---- lo de más en Hoy ------------------------------------------------------------------------------
async function refreshExtra() {
  const data = await guarded(api("GET", "/api/stats/extra"));
  if (data && data.ok) state.extra = data;
  renderHoyExtra();
}

function renderHoyExtra() {
  renderPhrase();
  renderIntention();
  renderGoal();
  renderStreak();
  renderCompare();
  renderNext();
  renderBestHour();
}

function todayKey() {
  return (state.extra && state.extra.day) || (state.day && state.day.day) || (state.prefsMeta && state.prefsMeta.today);
}

function renderPhrase() {
  const node = $("#frase");
  if (!node) return;
  const phrases = (state.prefs && state.prefs.phrases) || [];
  const day = todayKey();
  if (!phrases.length || !day) {
    node.hidden = true;
    return;
  }
  // Una al día, siempre la misma ese día.
  const n = Math.floor(Date.parse(`${day}T12:00:00Z`) / 86400000);
  node.textContent = phrases[n % phrases.length];
  node.hidden = false;
}

function renderIntention() {
  const box = $("#intencion");
  if (!box || !state.prefs) return;
  if (box.contains(document.activeElement) && box.dataset.editando === "1") return;
  const day = todayKey();
  const current = state.prefs.intention && state.prefs.intention.day === day ? state.prefs.intention.text : "";
  const editing = !current || box.dataset.editando === "1";
  if (!editing) {
    box.dataset.editando = "0";
    fill(
      box,
      el(
        "div",
        { class: "intencion-fila" },
        el("h2", { text: "Hoy vas a" }),
        el("p", { class: "intencion-txt", text: current }),
        el("button", { type: "button", class: "mini", onclick: () => { box.dataset.editando = "1"; renderIntention(); $("input", box).focus(); }, text: "Cambiar" }),
      ),
    );
    return;
  }
  const input = el("input", { type: "text", name: "intencion", maxlength: "200", value: current, placeholder: "Terminar el tema 5 de Física", "aria-label": "Qué vas a conseguir hoy", autocomplete: "off" });
  const form = el("form", { class: "intencion-form" }, el("h2", { text: "¿Qué vas a conseguir hoy?" }), input, el("button", { type: "submit", class: "boton", text: "Comprometerse" }));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    box.dataset.editando = "0";
    if (await savePrefs({ intention: { day, text } }, "Dicho. Ahora cúmplelo.")) {
      input.blur();
      renderIntention();
    }
  });
  box.dataset.editando = current ? "1" : "0";
  fill(box, form);
}

function renderGoal() {
  const box = $("#objetivo");
  if (!box || !state.prefs) return;
  const goal = state.prefs.goal_hours * 3600;
  const done = (state.day && state.day.totals.productive) || (state.extra && state.extra.productive_s) || 0;
  const percent = Math.min(100, (done / goal) * 100);
  const met = done >= goal;
  const streak = state.extra && state.extra.streak;
  fill(
    box,
    el("div", { class: "carta-cabeza" }, el("h2", { text: "Objetivo de hoy" }), el("a", { class: "boton-tabla", href: "#ajustes", text: "Cambiar" })),
    met
      ? el("p", { class: "cifra" }, el("span", { class: "cifra-num cifra-media", text: "CUMPLIDO" }))
      : el("p", { class: "cifra" }, el("span", { class: "cifra-num cifra-media", text: duration(goal - done) }), el("span", { class: "cifra-txt", text: " faltan" })),
    el(
      "div",
      { class: `medidor${met ? " medidor-hecho" : ""}`, role: "meter", "aria-valuemin": "0", "aria-valuemax": String(Math.round(goal / 60)), "aria-valuenow": String(Math.round(done / 60)), "aria-label": "Minutos productivos de hoy" },
      el("span", { class: "medidor-lleno" }),
    ),
    el("p", { class: "medidor-txt", text: `${duration(done)} productivas de ${duration(goal)}${met ? ". Lo que venga ahora es de más." : "."}` }),
    streak ? el("p", { class: "nota", text: `Racha de ${days(streak.goal)}${streak.goal_today || !streak.goal ? "" : ". Hoy aún no cuenta"}.` }) : null,
  );
  $(".medidor-lleno", box).style.width = `${percent}%`;
}

function days(n) {
  return `${n} día${n === 1 ? "" : "s"}`;
}

function renderStreak() {
  const box = $("#racha");
  if (!box) return;
  const extra = state.extra;
  if (!extra) {
    fill(box, el("h2", { text: "Racha" }), el("p", { class: "vacio", text: "Calculando…" }));
    return;
  }
  const s = extra.streak;
  fill(
    box,
    el("h2", { text: "Racha" }),
    el("p", { class: "cifra" }, el("span", { class: "racha-num", text: String(s.goal) }), el("span", { class: "cifra-txt", text: s.goal === 1 ? " día cumpliendo" : " días cumpliendo" })),
    el(
      "ul",
      { class: "racha-lista" },
      el("li", { text: s.goal_today ? "Hoy ya cuenta: objetivo cumplido." : s.goal ? "Hoy aún no cuenta: cumple el objetivo para alargarla." : "Cumple el objetivo hoy y empieza una." }),
      el("li", {}, el("strong", { text: days(s.budget) }), " seguidos dentro del ocio", s.budget_today ? "" : " (hoy te has pasado)"),
      el("li", {}, "Tu récord: ", el("strong", { text: days(s.goal_best) }), " (último año)"),
    ),
  );
}

function delta(seconds) {
  if (Math.abs(seconds) < 60) return el("span", { class: "delta", text: "igual" });
  return el("span", { class: `delta ${seconds > 0 ? "delta-mas" : "delta-menos"}`, text: `${seconds > 0 ? "+" : "−"}${duration(Math.abs(seconds))}` });
}

function renderCompare() {
  const box = $("#comparar");
  if (!box) return;
  const extra = state.extra;
  if (!extra) {
    fill(box, el("h2", { text: "Hoy contra…" }), el("p", { class: "vacio", text: "Calculando…" }));
    return;
  }
  const c = extra.compare;
  const today = (state.day && state.day.totals.productive) || c.today_s;
  const rows = [el("li", {}, "Hoy", el("strong", { text: duration(today) }))];
  if (c.yesterday_data) rows.push(el("li", {}, "Ayer a esta hora", el("span", {}, el("strong", { text: duration(c.yesterday_s) }), " ", delta(today - c.yesterday_s))));
  if (c.avg_s !== null) rows.push(el("li", {}, `Tu media (${days(c.avg_days)})`, el("span", {}, el("strong", { text: duration(c.avg_s) }), " ", delta(today - c.avg_s))));
  const gap = c.avg_s === null ? 0 : today - c.avg_s;
  const verdict =
    c.avg_s === null ? "Aún no hay días con que comparar." : Math.abs(gap) < 60 ? "Vas igual que tu media. Apriétale." : gap > 0 ? "Vas por encima de tu media. Sigue." : "Vas por debajo de tu media. Recupera.";
  fill(box, el("h2", { text: "Hoy contra ayer y tu media" }), el("p", { class: "medidor-txt", text: "Tiempo productivo hasta esta hora del día." }), el("ul", { class: "comparar-lista" }, rows), el("p", { class: "nota", text: verdict }));
}

function renderNext() {
  const box = $("#proximo");
  if (!box) return;
  const sched = state.status && state.status.schedules;
  if (!sched) {
    fill(box, el("h2", { text: "Horarios" }), el("p", { class: "vacio", text: "Esperando al vigilante…" }));
    return;
  }
  const items = [];
  for (const a of sched.active || []) {
    items.push(el("p", { class: "cifra" }, el("span", { class: "cifra-txt", text: "EN MARCHA " }), el("strong", { text: a.name })), el("p", { class: "medidor-txt", text: `Hasta las ${hhmm(a.until)} · perfil ${a.profile} · ${RIGIDITY_TEXT[a.rigidity] || a.rigidity}.` }));
  }
  if (sched.next) {
    const left = sched.next.start - serverNow();
    items.push(
      el("p", { class: (sched.active || []).length ? "medidor-txt" : "cifra" }, (sched.active || []).length ? "Luego: " : null, el("strong", { text: sched.next.name })),
      el("p", { class: "medidor-txt", text: `Empieza ${whenText(sched.next.start)}${left > 0 && left < 86400 ? ` (en ${duration(left)})` : ""}.` }),
    );
  }
  if (!items.length) items.push(el("p", { class: "vacio" }, sched.count ? "Ningún horario pendiente." : "No tienes horarios. ", sched.count ? null : el("a", { href: "#horarios", text: "Crea uno" })));
  fill(box, el("h2", { text: (sched.active || []).length ? "Horario" : "Próximo horario" }), ...items);
}

function renderBestHour() {
  const box = $("#mejor-hora");
  if (!box) return;
  const extra = state.extra;
  if (!extra || extra.best_hour === null) {
    fill(box, el("h2", { text: "Tu mejor hora" }), el("p", { class: "vacio", text: extra ? "Aún no hay tiempo productivo en las últimas 4 semanas." : "Calculando…" }));
    return;
  }
  const top = Math.max(...extra.hours, 1);
  const h = extra.best_hour;
  const bars = el(
    "div",
    { class: "horas", role: "img", "aria-label": `Minutos productivos de media por hora. La mejor: de ${h} a ${h + 1}.` },
    extra.hours.map((sec, hour) => {
      const bar = el("span", { class: hour === h ? "mejor" : "", tabindex: "0", "aria-label": `${hour}:00, ${duration(sec)}` });
      bar.style.height = `${Math.max(3, (sec / top) * 100)}%`;
      hoverable(bar, [{ title: `${String(hour).padStart(2, "0")}:00 – ${String((hour + 1) % 24).padStart(2, "0")}:00` }, { category: "productive", value: duration(sec), label: "productivo de media" }]);
      return bar;
    }),
  );
  fill(
    box,
    el("h2", { text: "Tu mejor hora" }),
    el("p", { class: "cifra" }, el("span", { class: "cifra-num", text: `${String(h).padStart(2, "0")}:00` })),
    el("p", { class: "medidor-txt", text: `${duration(extra.hours[h])} productivos de media a esa hora (4 semanas). Guárdala para lo difícil.` }),
    bars,
    el("div", { class: "horas-eje", "aria-hidden": "true" }, ["0", "6", "12", "18", "24"].map((t) => el("span", { text: t }))),
  );
}

// ---- pestañas -----------------------------------------------------------------------------------
// Siete pestañas y lo que vive en cada una. El nombre de la pestaña abre su primera sección.
// Las cinco primeras son el menú (en el móvil, la barra de abajo); Claude y Ajustes van aparte.
// Las secciones con [data-tab] están en index.html; las demás las dibuja tareas/app.js.
const TABS = {
  hoy: ["hoy"],
  tareas: ["tablero", "proyectos", "inbox", "next", "waiting", "someday", "notas"],
  calendario: ["calendario", "habitos"],
  tiempo: ["dia", "semana", "sesiones", "review"],
  reglas: ["reglas", "horarios"],
  claude: ["claude"],
  ajustes: ["ajustes", "limites", "config", "datos"],
};
// Cuatro listas de tareas que en el submenú son una sola entrada, «Listas», con su fila debajo.
const LISTS = ["inbox", "next", "waiting", "someday"];
const SECTION_NAMES = {
  tablero: "Tablero", proyectos: "Proyectos", inbox: "Bandeja", next: "Siguientes", waiting: "En espera", someday: "Algún día", notas: "Notas",
  calendario: "Calendario", habitos: "Hábitos",
  dia: "Día", semana: "Semana", sesiones: "Sesiones", review: "Revisión",
  reglas: "Qué se bloquea", horarios: "Horarios",
  ajustes: "Panel", limites: "Límites", config: "Tareas", datos: "Datos y copias",
};

// «#proyectos/abc» y «#/proyectos/abc» son la misma dirección.
function route() {
  const [name, ...rest] = location.hash.replace(/^#\/?/, "").split("/");
  const owner = Object.keys(TABS).find((tab) => TABS[tab].includes(name));
  const tab = owner || (Object.hasOwn(TABS, name) ? name : "hoy");
  let arg = "";
  try {
    arg = decodeURIComponent(rest.join("/"));
  } catch (error) {
    // dirección escrita a mano y mal: se abre la sección sin más
  }
  return { tab, section: owner ? name : TABS[tab][0], arg };
}

function currentTab() {
  return route().section;
}

// Las secciones hermanas de una pestaña, para ponerlas junto al título. null si está sola.
function submenu() {
  const { tab, section } = route();
  if (TABS[tab].length < 2) return null;
  const inList = LISTS.includes(section);
  const row = (label, sections) =>
    el("nav", { class: "submenu", "aria-label": label }, sections.map((s) => el("a", { href: `#${s}`, "aria-current": s === section ? "page" : null, text: SECTION_NAMES[s] })));
  const main = row(`Dentro de ${$(`.barra a[href="#${tab}"]`).textContent}`, TABS[tab].filter((s) => s === LISTS[0] || !LISTS.includes(s)));
  const lists = $(`a[href="#${LISTS[0]}"]`, main);
  if (lists) {
    lists.textContent = "Listas";
    if (inList) lists.setAttribute("aria-current", "true");
  }
  return el("div", { class: "submenus" }, main, inList ? row("Las listas", LISTS) : null);
}

function showTab() {
  const { tab, section } = route();
  let fixed = false;
  for (const panel of $$("[data-tab]")) {
    panel.hidden = panel.dataset.tab !== section;
    if (panel.hidden) continue;
    fixed = true;
    const head = $(".vista-cabeza", panel);
    const menu = head && submenu();
    if (menu) ($(".submenus", head) || head.appendChild(el("div"))).replaceWith(menu);
  }
  $("#modulo").hidden = fixed;
  for (const link of $$(".barra nav a")) {
    if (link.getAttribute("href") === `#${tab}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (section === "horarios") refreshSchedules();
  if (section === "reglas") refreshConfig();
  if (section === "limites") refreshSettings();
  if (section === "ajustes") refreshPrefs();
  render();
  document.dispatchEvent(new Event("panel:vista"));
}

// ---- refrescos -----------------------------------------------------------------------------------
async function refreshStatus() {
  try {
    const [status, sessionInfo] = await Promise.all([api("GET", "/api/status"), api("GET", "/api/session")]);
    state.offset = status.now - Date.now() / 1000;
    const moved = state.status && Boolean(state.status.alone) !== Boolean(status.alone); // ahora contesta otro
    const hadSession = Boolean(state.sessionInfo && state.sessionInfo.session);
    state.status = status;
    state.sessionInfo = sessionInfo;
    state.down = false;
    if (moved) refreshAll();
    else if (hadSession !== Boolean(sessionInfo.session)) refreshDay();
    if (app && !status.alone) tellJoined();
  } catch (error) {
    if (error instanceof SessionExpired) showExpired();
    state.down = true;
  }
  renderHeader();
  renderNow();
  renderBudget();
  renderSession();
  renderNext();
  document.dispatchEvent(new Event("panel:estado"));
}

/** Lo que no ha podido quedar al juntar los cambios del móvil con los del ordenador: hasta que lo leas. */
function tellJoined() {
  const said = JSON.parse(app.said());
  const box = $("#aviso-juntado");
  box.hidden = !said.length;
  if (said.length && box.dataset.n !== String(said.length)) {
    box.dataset.n = said.length;
    fill(box, el("span", { text: `${said.join(" ")} ` }), el("button", { type: "button", class: "mini", text: "Entendido", onclick: () => { app.read(); box.hidden = true; box.dataset.n = 0; } }));
  }
}

async function refreshDay() {
  const day = await guarded(api("GET", "/api/stats/day"));
  if (day && day.ok) state.day = day;
  renderNow();
  renderSplit();
  renderStrip();
  renderTop("#top-webs", "Webs de hoy", state.day && state.day.top_domains);
  renderTop("#top-apps", "Apps de hoy", state.day && state.day.top_apps);
  renderSessionsList();
  renderGoal();
  renderCompare();
}

async function refreshWeek() {
  const week = await guarded(api("GET", "/api/stats/week"));
  if (week && week.ok) state.week = week;
  renderWeek();
  renderTop("#top-webs-semana", "Webs de la semana", state.week && state.week.top_domains);
  renderTop("#top-apps-semana", "Apps de la semana", state.week && state.week.top_apps);
}

async function refreshSchedules() {
  const data = await guarded(api("GET", "/api/schedules"));
  if (data && data.ok) state.schedules = data.schedules;
  renderSchedules();
}

async function refreshConfig() {
  const data = await guarded(api("GET", "/api/config"));
  if (data && data.ok) {
    const here = document.activeElement;
    const editing = here && (here.id === "editor" || (here.closest("#reglas-cuerpo") && here.value)); // no llevarse lo que se está escribiendo
    state.config = data;
    if (!editing) renderRules();
  }
}

async function refreshAll() {
  await Promise.all([refreshStatus(), refreshDay(), refreshWeek(), refreshSchedules(), refreshConfig(), refreshSettings(true), refreshUnclassified(), refreshPrefs(), refreshExtra()]);
}

function render() {
  renderHeader();
  renderNow();
  renderBudget();
  renderSession();
  renderSplit();
  renderStrip();
  renderWeek();
  renderTop("#top-webs", "Webs de hoy", state.day && state.day.top_domains);
  renderTop("#top-apps", "Apps de hoy", state.day && state.day.top_apps);
  renderTop("#top-webs-semana", "Webs de la semana", state.week && state.week.top_domains);
  renderTop("#top-apps-semana", "Apps de la semana", state.week && state.week.top_apps);
  renderSessionsList();
  renderSchedules();
  renderRules();
  renderUnclassified();
  renderHoyExtra();
}

// ---- lo que usan los módulos de tareas/ ---------------------------------------------------------------
window.panel = { api, SessionExpired, showExpired, state, runAction, toast, icon, duration, hhmm, serverNow, route, submenu, renderStrip, renderNow };

// ---- arranque ---------------------------------------------------------------------------------------
window.addEventListener("hashchange", showTab);
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { renderStrip(); renderWeek(); }, 120);
});

(async function start() {
  await refreshConfig();
  await refreshAll();
  showTab();
  setInterval(refreshStatus, 2000);
  setInterval(tickSession, 1000);
  setInterval(refreshDay, 30000);
  setInterval(refreshWeek, 300000);
  setInterval(refreshUnclassified, 60000);
  setInterval(refreshExtra, 60000);
  setInterval(() => { if (state.day && state.day.today) renderStrip(); }, 60000);
})();
