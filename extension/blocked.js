// Página de bloqueo de STAY HARD. Los datos llegan en la dirección (?u=…&k=…).
"use strict";

const params = new URLSearchParams(location.search);
const kind = params.get("k") || "prohibido";
const domain = params.get("d") || "";
const reason = params.get("r") || "";
const used = Number(params.get("used"));
const total = Number(params.get("total"));

function show(id, text) {
  document.getElementById(id).textContent = text;
}

const KICKERS = { presupuesto: "PRESUPUESTO AGOTADO", horario: "HORARIO EN MARCHA", sesion: "SESIÓN DE FOCUS EN MARCHA" };
show("kicker", KICKERS[kind] || "PROHIBIDO");
show("what", domain || params.get("u") || "");
show("why", reason ? `${reason.charAt(0).toUpperCase()}${reason.slice(1)}.` : "");

if (kind === "presupuesto" && Number.isFinite(used) && Number.isFinite(total)) {
  document.getElementById("meter").hidden = false;
  const percent = total > 0 ? Math.min(100, Math.round((used / total) * 100)) : 100;
  document.getElementById("meter-fill").style.width = `${percent}%`;
  show("meter-text", `${used} de ${total} min de distracción gastados hoy. Trabaja y ganarás minutos.`);
}

fetch(browser.runtime.getURL("quotes.json"))
  .then((response) => response.json())
  .then((quotes) => show("quote", quotes[Math.floor(Math.random() * quotes.length)]))
  .catch(() => show("quote", "Nadie va a venir a salvarte. Ponte a trabajar."));

document.getElementById("close").addEventListener("click", async () => {
  const tab = await browser.tabs.getCurrent();
  browser.tabs.remove(tab.id);
});

// ---- la sesión de focus: solo si hay una en marcha -------------------------------------
function sessionText(session) {
  const phase = session.phase;
  const left = Math.max(1, Math.round((phase.left_s || 0) / 60));
  if (phase.kind === "paused") return `«${session.name}» está en pausa.`;
  if (session.mode === "stopwatch") return `«${session.name}»: llevas ${Math.round(session.elapsed_s / 60)} min. No lo tires ahora.`;
  if (phase.kind === "break") return `Descanso de «${session.name}» (${left} min): levántate de la silla.`;
  if (session.mode === "pomodoro") {
    return `«${session.name}», pomodoro ${phase.number} de ${phase.total}: quedan ${left} min. Vuelve al trabajo.`;
  }
  return `«${session.name}»: quedan ${left} min. Vuelve al trabajo.`;
}

async function refresh() {
  let data = null;
  try {
    data = await browser.runtime.sendMessage({ type: "sesion" });
  } catch (e) {
    data = null;
  }
  const box = document.getElementById("session");
  if (!data || !data.ok || !data.session) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.textContent = sessionText(data.session);
}

refresh();
setInterval(refresh, 30000);
