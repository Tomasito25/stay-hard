// DOM mínimo para ejecutar app.js y components.js tal cual, sin navegador.
const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
export class Ev {
  constructor(type, init = {}) { this.type = type; this.bubbles = !!init.bubbles; this.detail = init.detail; this.defaultPrevented = false; }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stop = true; }
  stopImmediatePropagation() { this.stop = this.now = true; }
}
class Target {
  constructor() { this.l = new Map(); this.parentNode = null; }
  addEventListener(t, fn) { if (!this.l.has(t)) this.l.set(t, []); this.l.get(t).push(fn); }
  removeEventListener(t, fn) { this.l.set(t, (this.l.get(t) || []).filter((x) => x !== fn)); }
  dispatchEvent(ev) {
    if (!ev.target) ev.target = this;
    for (let n = this; n; n = ev.bubbles ? n.parentNode : null) {
      for (const fn of [...(n.l.get(ev.type) || [])]) { fn.call(n, ev); if (ev.now) break; }
      if (ev.stop) break;
    }
    return !ev.defaultPrevented;
  }
}
class Nodo extends Target { remove() { const p = this.parentNode; if (p) { p.childNodes = p.childNodes.filter((x) => x !== this); this.parentNode = null; suelta(); } } }
class Texto extends Nodo { constructor(t) { super(); this.data = String(t); } get textContent() { return this.data; } }
const suelta = () => { const a = document.activeElement; if (a && a !== document.body && !a.isConnected) document.activeElement = document.body; };
function simple(el, sel) {
  let r = sel; let m;
  while (r) {
    if ((m = /^\*/.exec(r))) { /* todo */ }
    else if ((m = /^[a-zA-Z][\w-]*/.exec(r))) { if (el.tagName !== m[0].toUpperCase()) return false; }
    else if ((m = /^#([\w-]+)/.exec(r))) { if (el.id !== m[1]) return false; }
    else if ((m = /^\.([\w-]+)/.exec(r))) { if (!el.classList.contains(m[1])) return false; }
    else if ((m = /^\[([\w-]+)(?:="([^"]*)")?\]/.exec(r))) {
      const v = m[1].startsWith('data-') ? el.dataset[camel(m[1].slice(5))] : el.attrs.get(m[1]);
      if (v === undefined || (m[2] !== undefined && String(v) !== m[2])) return false;
    } else throw new Error(`selector: ${sel}`);
    r = r.slice(m[0].length);
  }
  return true;
}
const casa = (el, sel) => sel.split(',').some((g) => {
  const parts = g.trim().split(/\s+/); if (!simple(el, parts.pop())) return false;
  let n = el.parentNode;
  while (parts.length) { while (n && !(n instanceof El && simple(n, parts.at(-1)))) n = n.parentNode; if (!n) return false; parts.pop(); n = n.parentNode; }
  return true;
});
export class El extends Nodo {
  constructor(tag) { super(); this.tagName = tag.toUpperCase(); this.childNodes = []; this.attrs = new Map(); this.dataset = {}; this.className = ''; this.style = { cssText: '', setProperty() {} }; this.v = ''; this.id = ''; this.hidden = false; this.checked = false; this.selectionStart = 0; this.scrollHeight = 40; }
  get classList() { const s = () => new Set(this.className.split(/\s+/).filter(Boolean)); const w = (x) => { this.className = [...x].join(' '); };
    return { add: (...c) => { const x = s(); c.forEach((k) => x.add(k)); w(x); }, remove: (...c) => { const x = s(); c.forEach((k) => x.delete(k)); w(x); }, toggle: (c, on) => { const x = s(); const si = on === undefined ? !x.has(c) : on; if (si) x.add(c); else x.delete(c); w(x); return si; }, contains: (c) => s().has(c) }; }
  get children() { return this.childNodes.filter((n) => n instanceof El); }
  get firstChild() { return this.childNodes[0] || null; } get lastChild() { return this.childNodes.at(-1) || null; }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  set textContent(t) { for (const c of this.childNodes) c.parentNode = null; this.childNodes = []; if (t !== '' && t !== null && t !== undefined) this.append(String(t)); suelta(); }
  append(...ns) { for (const n of ns) { const x = n instanceof Nodo ? n : new Texto(n); x.remove(); x.parentNode = this; this.childNodes.push(x); } }
  appendChild(n) { this.append(n); return n; }
  prepend(...ns) { const old = this.childNodes; this.childNodes = []; this.append(...ns); this.childNodes.push(...old); }
  replaceChildren(...ns) { this.textContent = ''; this.append(...ns); }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === document.documentElement; }
  contains(o) { for (let n = o; n; n = n.parentNode) if (n === this) return true; return false; }
  setAttribute(k, v) { if (k === 'id') this.id = String(v); if (k.startsWith('data-')) this.dataset[camel(k.slice(5))] = String(v); this.attrs.set(k, String(v)); }
  getAttribute(k) { return this.attrs.get(k) ?? null; } removeAttribute(k) { this.attrs.delete(k); } hasAttribute(k) { return this.attrs.has(k); }
  get value() { return this.v; } set value(x) { this.v = String(x ?? ''); }
  focus() { const a = document.activeElement; if (a === this) return; if (a && a !== document.body) a.blur(); document.activeElement = this; this.dispatchEvent(new Ev('focus')); }
  blur() { if (document.activeElement !== this) return; document.activeElement = document.body; this.dispatchEvent(new Ev('blur')); }
  select() {} setSelectionRange(a) { this.selectionStart = a; } scrollIntoView() {} getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 10, right: 0, bottom: 0 }; }
  click() { this.dispatchEvent(new Ev('click', { bubbles: true })); }
  matches(s) { return casa(this, s); } closest(s) { for (let n = this; n instanceof El; n = n.parentNode) if (casa(n, s)) return n; return null; }
  todos() { return this.children.flatMap((c) => [c, ...c.todos()]); }
  querySelectorAll(s) { return this.todos().filter((e) => casa(e, s)); } querySelector(s) { return this.querySelectorAll(s)[0] || null; }
}
const html = new El('html'); const body = new El('body');
const doc = new Target();
Object.assign(doc, { documentElement: html, body, activeElement: body, hidden: false, createElement: (t) => new El(t), createElementNS: (_, t) => new El(t), createTextNode: (t) => new Texto(t),
  querySelector: (s) => html.querySelector(s), querySelectorAll: (s) => html.querySelectorAll(s), getElementById: (id) => html.todos().find((e) => e.id === id) || null });
const win = new Target();
const pon = (k, v) => Object.defineProperty(globalThis, k, { value: v, writable: true, configurable: true });
pon('document', doc); pon('Node', Nodo); pon('Event', Ev); pon('CustomEvent', Ev); pon('window', globalThis);
pon('addEventListener', (t, f) => win.addEventListener(t, f)); pon('dispatchEvent', (e) => win.dispatchEvent(e));
pon('location', { hash: '#notas' }); pon('CSS', { escape: (x) => x }); pon('requestAnimationFrame', (f) => setTimeout(f, 0)); pon('scrollTo', () => {}); pon('scrollY', 0);
const ls = new Map(); pon('localStorage', { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)), removeItem: (k) => ls.delete(k) });
html.append(body);
const barra = new El('header'); barra.className = 'barra'; const main = new El('main');
for (const id of ['hoy-tareas', 'viene', 'modulo']) { const e = new El('section'); e.id = id; main.append(e); }
const ov = new El('div'); ov.id = 'overlay'; body.append(barra, main, ov);
