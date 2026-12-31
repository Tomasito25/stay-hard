// La ventanita que sale al pulsar el icono de STAY HARD en la barra de Zen.
"use strict";

const LABELS = {
  productive: ["PRODUCTIVO", "#2fd15a"],
  neutral: ["NEUTRAL", "#b5b5bb"],
  distracting: ["DISTRACCIÓN", "#ff9d00"],
  blocked: ["PROHIBIDO", "#ff2a1a"],
};

function show(id, text, color) {
  const element = document.getElementById(id);
  element.textContent = text;
  if (color) element.style.color = color;
}

function render(state) {
  if (!state) return;
  if (!state.connected) {
    show("label", "SIN CONEXIÓN", "#c46bff");
    show("rule", state.error || "");
  } else if (state.answer && state.answer.block) {
    show("label", "BLOQUEADO", "#ff2a1a");
    show("rule", state.answer.block.reason || "");
  } else if (state.answer && LABELS[state.answer.category]) {
    const [label, color] = LABELS[state.answer.category];
    show("label", label, color);
    show("rule", `Regla: ${state.answer.rule}`);
  } else {
    show("label", "CONECTADO", "#f2f2f2");
    show("rule", "Esta pestaña no tiene dirección web.");
  }
  show("where", state.tab ? state.tab.title || state.tab.url || "" : "");
  const budget = state.answer && state.answer.budget;
  if (budget) {
    const minutes = (seconds) => Math.round(seconds / 60);
    const text = budget.exhausted
      ? `Distracción: AGOTADA (${minutes(budget.used_s)} de ${minutes(budget.total_s)} min)`
      : `Distracción: ${minutes(budget.used_s)} de ${minutes(budget.total_s)} min · quedan ${minutes(budget.remaining_s)}`;
    show("budget", text, budget.exhausted || budget.percent >= 80 ? "#ff2a1a" : budget.percent >= 50 ? "#ff9d00" : "#2fd15a");
  }
  const session = state.answer && state.answer.session;
  if (session) {
    const phase = session.phase;
    const left = Math.max(1, Math.round((phase.left_s || 0) / 60));
    let text = `Sesión «${session.name}»: quedan ${left} min`;
    if (phase.kind === "paused") text = `Sesión «${session.name}»: EN PAUSA`;
    else if (session.mode === "stopwatch") text = `Sesión «${session.name}»: llevas ${Math.round(session.elapsed_s / 60)} min`;
    else if (phase.kind === "break") text = `Sesión «${session.name}»: DESCANSO (${left} min). Levántate.`;
    show("session", text, "#ff2a1a");
  } else {
    show("session", "");
  }
  const when = state.at ? new Date(state.at).toLocaleTimeString() : "nunca";
  let connection = `Última respuesta del vigilante: ${when}`;
  if (state.tab && state.tab.privateOk === false) {
    connection += " · ¡Sin permiso en ventanas privadas! Dáselo en about:addons → STAY HARD.";
  }
  show("conn", connection);
}

browser.runtime.sendMessage("estado").then(render);
document.getElementById("refresh").addEventListener("click", () => {
  browser.runtime.sendMessage("actualizar").then(render);
});
