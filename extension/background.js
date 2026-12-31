// STAY HARD — extensión para Zen (vale también para Firefox).
//
// 1. Le cuenta al vigilante de tu ordenador (http://127.0.0.1) qué pestaña
//    tienes delante: dirección, título y si está sonando. No manda nada a
//    ningún otro sitio. El vigilante contesta cómo la clasifica y eso se ve en
//    el icono de la barra: ✓ productivo, · neutral, ! distracción, ✕ prohibido,
//    ? sin conexión.
// 2. Bloquea lo que el vigilante diga (fase 3):
//    - ANTES de cargar una web le pregunta si se puede decidir ya, sin título
//      (la lista prohibida, o una web de distracción con el presupuesto
//      agotado). Si sí, ni se carga: sale la página de bloqueo.
//    - Si la regla depende del título (p. ej. «YouTube de estudio»), espera a
//      que la página tenga SU título y entonces decide.
//    Si el vigilante no responde, sigue bloqueando la lista prohibida que
//    recuerda de la última vez.
//
// config.json (puerto y token) y quotes.json los mete `focus extension build`.
"use strict";

const VERSION = browser.runtime.getManifest().version;
const HEARTBEAT_MS = 15000; // aunque no cambies nada, avisa cada 15 s de que sigue viva
const DEBOUNCE_MS = 200; // agrupa las ráfagas de cambios al cargar una página
const TITLE_GRACE_MS = 1500; // si una página no cambia de título, se da por bueno pasado este tiempo
const CHECK_TIMEOUT_MS = 800; // lo que se espera al vigilante antes de cargar una web
const BLOCK_PAGE = browser.runtime.getURL("blocked.html");

const BADGES = {
  productive: { text: "✓", color: "#1f9d3a", label: "PRODUCTIVO" },
  neutral: { text: "·", color: "#5c5c5c", label: "NEUTRAL" },
  distracting: { text: "!", color: "#d98a00", label: "DISTRACCIÓN" },
  blocked: { text: "✕", color: "#e10600", label: "PROHIBIDO" },
};

let config = null;
let timer = null;
let alwaysBlocked = []; // la lista prohibida, por si el vigilante deja de responder
let state = { connected: false, error: "arrancando…", at: 0, answer: null, tab: null };
const titles = new Map(); // pestaña → { fresh, timer }: ¿el título ya es el de la página actual?

async function loadConfig() {
  const response = await fetch(browser.runtime.getURL("config.json"));
  config = await response.json();
}

async function ensureConfig() {
  if (config) return true;
  try {
    await loadConfig();
    return true;
  } catch (e) {
    setState(false, "falta config.json: vuelve a empaquetar con «focus extension build»", null, null);
    return false;
  }
}

async function api(path, body, timeoutMs, method = "POST") {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`http://127.0.0.1:${config.port}${path}`, {
      method,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${config.token}` },
      body: method === "GET" ? undefined : JSON.stringify(body),
      cache: "no-store",
      credentials: "omit",
      signal: controller.signal,
    });
    const data = await response.json();
    return { ok: response.ok && Boolean(data.ok), status: response.status, data };
  } finally {
    clearTimeout(timeout);
  }
}

// ---- bloqueo -------------------------------------------------------------------------
function hostOf(url) {
  try {
    const parsed = new URL(url);
    if (!/^https?:$/.test(parsed.protocol)) return "";
    return parsed.hostname.toLowerCase().replace(/\.$/, "").replace(/^www\./, "");
  } catch (e) {
    return "";
  }
}

function matchesDomain(host, pattern) {
  if (/[*?]/.test(pattern)) {
    const regex = new RegExp(`^${pattern.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`);
    return regex.test(host);
  }
  return host === pattern || host.endsWith(`.${pattern}`);
}

function blockPageUrl(url, block) {
  const params = new URLSearchParams({
    u: url,
    k: block.kind || "prohibido",
    r: block.reason || "",
    d: block.domain || hostOf(url),
  });
  if (block.rule) params.set("rule", block.rule);
  if (block.used_min != null) params.set("used", block.used_min);
  if (block.total_min != null) params.set("total", block.total_min);
  return `${BLOCK_PAGE}?${params}`;
}

// Antes de cargar una página entera (no imágenes ni vídeos sueltos).
async function checkNavigation(details) {
  if (details.url.startsWith(BLOCK_PAGE) || !/^https?:/i.test(details.url)) return {};
  if (!(await ensureConfig())) return {};
  try {
    const { ok, data } = await api("/api/ext/check", { url: details.url }, CHECK_TIMEOUT_MS);
    if (ok) return data.block ? { redirectUrl: blockPageUrl(details.url, data.block) } : {};
  } catch (e) {
    // el vigilante no responde: se usa la lista prohibida que recordamos
  }
  const host = hostOf(details.url);
  if (host && alwaysBlocked.some((pattern) => matchesDomain(host, pattern))) {
    return { redirectUrl: blockPageUrl(details.url, { kind: "prohibido", reason: "está en tu lista prohibida", domain: host }) };
  }
  return {};
}

browser.webRequest.onBeforeRequest.addListener(checkNavigation, { urls: ["<all_urls>"], types: ["main_frame"] }, [
  "blocking",
]);

// ---- ¿el título ya es el de esta página? ------------------------------------------------
function titleFresh(tabId) {
  const entry = titles.get(tabId);
  return !entry || entry.fresh;
}

function markStale(tabId) {
  const entry = titles.get(tabId);
  if (entry && entry.timer) clearTimeout(entry.timer);
  titles.set(tabId, { fresh: false, timer: null });
}

function markFresh(tabId) {
  const entry = titles.get(tabId);
  if (entry && entry.timer) clearTimeout(entry.timer);
  titles.set(tabId, { fresh: true, timer: null });
}

// ---- informar al vigilante -----------------------------------------------------------
// ¿Le has dado permiso para ventanas privadas? Si no, el vigilante es más estricto.
async function privateAllowed() {
  try {
    return await browser.extension.isAllowedIncognitoAccess();
  } catch (e) {
    return null;
  }
}

// La pestaña activa de la última ventana de Zen que tuvo el foco.
async function activeTab() {
  let win;
  try {
    win = await browser.windows.getLastFocused();
  } catch (e) {
    return { focused: false, tab: null };
  }
  const [tab] = await browser.tabs.query({ active: true, windowId: win.id });
  return { focused: Boolean(win.focused), tab: tab || null };
}

function setState(connected, error, answer, tab) {
  state = { connected, error, at: Date.now(), answer, tab };
  const badge = connected && answer ? BADGES[answer.block ? "blocked" : answer.category] : null;
  if (!connected) {
    browser.browserAction.setBadgeText({ text: "?" });
    browser.browserAction.setBadgeBackgroundColor({ color: "#7a1fa2" });
    browser.browserAction.setTitle({ title: `STAY HARD: ${error}` });
  } else if (badge) {
    browser.browserAction.setBadgeText({ text: badge.text });
    browser.browserAction.setBadgeBackgroundColor({ color: badge.color });
    browser.browserAction.setTitle({ title: `STAY HARD: ${badge.label} · ${answer.rule}` });
  } else {
    browser.browserAction.setBadgeText({ text: "" });
    browser.browserAction.setTitle({ title: "STAY HARD: conectado" });
  }
}

async function send(reason) {
  if (!(await ensureConfig())) return;
  const { focused, tab } = await activeTab();
  const privateOk = await privateAllowed();
  const payload = {
    v: VERSION,
    reason,
    focused,
    private_ok: privateOk,
    title_fresh: tab ? titleFresh(tab.id) : true,
    tab: tab
      ? {
          url: tab.url || "",
          title: tab.title || "",
          audible: Boolean(tab.audible),
          muted: Boolean(tab.mutedInfo && tab.mutedInfo.muted),
          incognito: Boolean(tab.incognito),
          status: tab.status || "",
        }
      : null,
  };
  const shownTab = payload.tab ? { title: payload.tab.title, url: payload.tab.url, privateOk } : { privateOk };
  try {
    const { ok, status, data } = await api("/api/ext/report", payload, 5000);
    if (!ok) {
      setState(false, data.error || `respuesta ${status}`, null, shownTab);
      return;
    }
    if (Array.isArray(data.always_blocked)) alwaysBlocked = data.always_blocked;
    setState(true, null, data, shownTab);
    if (data.block && tab && tab.url && !tab.url.startsWith(BLOCK_PAGE)) {
      browser.tabs.update(tab.id, { url: blockPageUrl(tab.url, data.block) });
    } else if (data.recheck_in_s) {
      // Se te acaba el presupuesto mientras estás aquí: volver a preguntar justo entonces.
      schedule("presupuesto", data.recheck_in_s * 1000);
    }
  } catch (e) {
    setState(false, "el vigilante no responde (¿está parado?)", null, shownTab);
  }
}

function schedule(reason, delay = DEBOUNCE_MS) {
  clearTimeout(timer);
  timer = setTimeout(() => send(reason), delay);
}

browser.tabs.onActivated.addListener(() => schedule("pestaña"));
browser.tabs.onUpdated.addListener(
  (tabId, change, tab) => {
    if (change.url) markStale(tabId);
    if (change.title && !titleFresh(tabId)) markFresh(tabId);
    if (change.status === "complete" && !titleFresh(tabId)) {
      // Hay páginas que no cambian de título: pasado un momento, se da por bueno.
      const entry = titles.get(tabId);
      entry.timer = setTimeout(() => {
        markFresh(tabId);
        if (tab.active) schedule("título");
      }, TITLE_GRACE_MS);
    }
    if (tab.active) schedule("cambio");
  },
  { properties: ["url", "title", "audible", "mutedInfo", "status"] },
);
browser.tabs.onRemoved.addListener((tabId) => {
  titles.delete(tabId);
  schedule("cerrada");
});
// Al cambiar de ventana se avisa sin esperar: así el vigilante no confunde un segundo de otra app.
browser.windows.onFocusChanged.addListener(() => schedule("foco", 0));
setInterval(() => send("latido"), HEARTBEAT_MS);

// ---- la sesión de focus en marcha (la enseña la página de bloqueo) ---------------------
async function sessionInfo() {
  if (!(await ensureConfig())) return { ok: false, error: "falta config.json" };
  try {
    const { data } = await api("/api/session", null, 5000, "GET");
    return data;
  } catch (e) {
    return { ok: false, error: "el vigilante no responde" };
  }
}

browser.runtime.onMessage.addListener((message) => {
  if (message === "estado") return Promise.resolve(state);
  if (message === "actualizar") return send("ventanita").then(() => state);
  if (message && message.type === "sesion") return sessionInfo();
  return undefined;
});

send("inicio");
