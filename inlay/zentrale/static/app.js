/* INLAY Steuerzentrale: Fenster-Oberfläche mit eingebautem Claude.
   Ohne Build-Schritt und ohne externe Bibliotheken. */
"use strict";

// ------------------------------------------------------------------ Helfer
// append/replaceChildren schreiben sonst "null" als Text, wenn ein Teil fehlt.
for (const proto of [Element.prototype, DocumentFragment.prototype]) {
  for (const name of ["append", "replaceChildren", "prepend"]) {
    const orig = proto[name];
    proto[name] = function (...nodes) { return orig.apply(this, nodes.filter((n) => n !== null && n !== undefined && n !== false)); };
  }
}
const $ = (sel, root = document) => root.querySelector(sel);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "value") node.value = v;
    else if (k === "checked") node.checked = !!v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === undefined || c === null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

const ICONS = {
  home: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.8c1.9.7 3.1 2.4 3.5 5.2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  phone: '<path d="M5 3h4l2 5-2.5 1.5a11 11 0 0 0 6 6L16 13l5 2v4a2 2 0 0 1-2 2A17 17 0 0 1 3 5a2 2 0 0 1 2-2z"/>',
  euro: '<path d="M17 6.5A7 7 0 1 0 17 17.5"/><path d="M4 10h9M4 14h9"/>',
  pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  spark: '<path d="M12 2l2.2 6.6L21 11l-6.8 2.4L12 20l-2.2-6.6L3 11l6.8-2.4z"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  store: '<path d="M4 9l1.5-5h13L20 9M4 9v11h16V9M4 9h16"/><path d="M9 20v-6h6v6"/>',
  logout: '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/>',
  min: '<path d="M6 12h12"/>',
  max: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  dots: '<circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
  plug: '<path d="M9 7V3M15 7V3M6 7h12v4a6 6 0 0 1-12 0zM12 17v4"/>',
};
function icon(name) {
  const span = el("span", { class: "ico" });
  span.innerHTML = `<svg viewBox="0 0 24 24">${ICONS[name] || ICONS.spark}</svg>`;
  return span;
}

// Kein Klick soll still scheitern: unerwartete Fehler erscheinen als Hinweis.
window.addEventListener("unhandledrejection", (e) => { const m = e.reason && (e.reason.message || e.reason.code); if (m) toast(`Das hat nicht geklappt: ${m}`, "bad"); });
window.addEventListener("error", (e) => { if (e.message && !/ResizeObserver|Script error/.test(e.message)) toast(`Fehler: ${e.message}`, "bad"); });
// Wartet höchstens ms Millisekunden, dann gibt es eine verständliche Meldung.
function withTimeout(promise, ms, text) {
  let timer;
  return Promise.race([promise, new Promise((_, no) => { timer = setTimeout(() => no(new Error(text)), ms); })]).finally(() => clearTimeout(timer));
}
function toast(text, kind = "") {
  const t = el("div", { class: `toast ${kind}` }, text);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 4800);
}

const euro = (v) => Number(v || 0).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
const num = (v) => Number(v || 0).toLocaleString("de-DE");
const dur = (s) => `${Math.floor((s || 0) / 60)}:${String((s || 0) % 60).padStart(2, "0")}`;
const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
};
const lines = (text) => String(text || "").split("\n").map((s) => s.trim()).filter(Boolean);

class ApiError extends Error {}
async function api(path, options = {}) {
  const opts = { credentials: "same-origin", headers: {}, ...options };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
    opts.headers["Content-Type"] = "application/json";
  }
  const res = await fetch(`/zentrale/api${path}`, opts);
  if (res.status === 401 && path !== "/anmelden") { showLogin(); throw new ApiError("Bitte anmelden"); }
  let data = null;
  try { data = await res.json(); } catch { /* leer */ }
  if (!res.ok) {
    let detail = data && data.detail;
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join(", ");
    throw new ApiError(detail || `Fehler ${res.status}`);
  }
  return data;
}

// Ganz einfaches Markdown für Claude-Antworten (sicher: baut DOM, kein innerHTML mit Daten).
function renderMarkdown(text) {
  const root = el("div");
  let list = null;
  const inline = (s) => {
    const frag = document.createDocumentFragment();
    const parts = String(s).split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
    for (const p of parts) {
      if (/^\*\*[^*]+\*\*$/.test(p)) frag.append(el("b", {}, p.slice(2, -2)));
      else if (/^`[^`]+`$/.test(p)) frag.append(el("code", {}, p.slice(1, -1)));
      else if (p) frag.append(p);
    }
    return frag;
  };
  for (const raw of String(text).split("\n")) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*•]\s+(.*)/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)/);
    if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      if (!list || list.tagName.toLowerCase() !== type) { list = el(type); root.append(list); }
      list.append(el("li", {}, inline((bullet || numbered)[1])));
      continue;
    }
    list = null;
    if (!line.trim()) continue;
    const head = line.match(/^#{1,4}\s+(.*)/);
    root.append(head ? el("h4", {}, inline(head[1])) : el("p", {}, inline(line)));
  }
  return root;
}

// --------------------------------------------------------------- Zustand
const state = { me: null, tenants: [], z: 10, windows: new Map(), seq: 0, focused: null };

// ------------------------------------------------------------ Fenster-Manager
const WM = {
  open(type, params = {}) {
    const app = APPS[type];
    if (!app) return;
    const key = app.single ? type : app.keyed ? `${type}:${params.id || ""}` : `${type}:${++state.seq}`;
    const existing = state.windows.get(key);
    if (existing) { this.restore(existing); this.focus(existing); if (params.tab && existing.api.tab) existing.api.tab(params.tab); if (existing.api.setParams) existing.api.setParams(params); return existing; }
    $("#desk-hint").hidden = true;

    const desk = $("#desktop").getBoundingClientRect();
    const w = Math.min(app.w || 640, desk.width - 24);
    const h = Math.min(app.h || 520, desk.height - 24);
    const n = state.windows.size;
    const x = Math.max(8, Math.min(24 + (n % 6) * 34, desk.width - w - 8));
    const y = Math.max(8, Math.min(16 + (n % 6) * 30, desk.height - h - 8));

    const titleEl = el("div", { class: "win-title" }, app.title(params));
    const body = el("div", { class: `win-body ${app.flush ? "flush" : ""}` });
    const node = el("section", { class: "win", style: `left:${x}px;top:${y}px;width:${w}px;height:${h}px`, role: "dialog", "aria-label": app.title(params) },
      el("div", { class: "win-head" }, icon(app.icon), titleEl,
        el("div", { class: "win-btns" },
          el("button", { type: "button", title: "Minimieren", onclick: (e) => { e.stopPropagation(); this.minimize(win); } }, icon("min")),
          el("button", { type: "button", title: "Maximieren", onclick: (e) => { e.stopPropagation(); node.classList.toggle("max"); } }, icon("max")),
          el("button", { type: "button", class: "close", title: "Schließen", onclick: (e) => { e.stopPropagation(); this.close(win); } }, icon("x")))),
      body, el("div", { class: "win-resize" }));
    // Seiten-Ansicht (Standard): jeder Bereich füllt den Platz, nichts überlappt.
    if (WM.pages()) node.classList.add("max");
    const win = { key, type, params, node, body, titleEl, api: {}, busy: false, min: false };
    win.setTitle = (t) => { titleEl.textContent = t; this.renderTasks(); };
    win.setBusy = (b) => { win.busy = b; this.renderTasks(); };
    state.windows.set(key, win);
    $("#desktop").append(node);
    this.makeDraggable(win);
    node.addEventListener("pointerdown", () => this.focus(win), true);
    this.focus(win);
    try {
      win.api = app.render(body, params, win) || {};
    } catch (err) {
      body.append(el("p", { class: "error" }, String(err)));
    }
    this.renderTasks();
    return win;
  },
  pages() { return localStorage.getItem("inlay-ansicht") !== "fenster"; },
  setPages(on) {
    localStorage.setItem("inlay-ansicht", on ? "seiten" : "fenster");
    for (const w of state.windows.values()) w.node.classList.toggle("max", on);
    $("#viewmode").textContent = on ? "Fenster frei" : "Seiten-Ansicht";
    $("#tile").hidden = on;
    if (!on) this.tile();
  },
  focus(win) {
    state.focused = win;
    win.node.style.zIndex = ++state.z;
    for (const w of state.windows.values()) w.node.classList.toggle("focused", w === win);
    this.renderTasks();
  },
  close(win) {
    if (win.api.close) win.api.close();
    win.node.remove();
    state.windows.delete(win.key);
    if (!state.windows.size) $("#desk-hint").hidden = false;
    this.focusTop();
    this.renderTasks();
  },
  // Nach Schließen oder Minimieren das oberste übrige Fenster nach vorne holen (wichtig am Handy)
  focusTop() {
    const rest = [...state.windows.values()].filter((w) => !w.min).sort((a, b) => (+b.node.style.zIndex || 0) - (+a.node.style.zIndex || 0));
    if (rest.length) this.focus(rest[0]); else state.focused = null;
  },
  minimize(win) { win.min = true; win.node.hidden = true; if (state.focused === win) this.focusTop(); this.renderTasks(); },
  restore(win) { win.min = false; win.node.hidden = false; },
  refreshAll() {
    for (const w of state.windows.values()) if (w.api.refresh) w.api.refresh();
  },
  tile() {
    if (this.pages()) { localStorage.setItem("inlay-ansicht", "fenster"); $("#viewmode").textContent = "Seiten-Ansicht"; $("#tile").hidden = false; }
    let wins = [...state.windows.values()].filter((w) => !w.min);
    if (!wins.length) return;
    const desk = $("#desktop").getBoundingClientRect();
    // Nur so viele Fenster nebeneinander, wie lesbar hineinpassen; die ältesten wandern in die Taskleiste.
    const maxCols = Math.max(1, Math.floor((desk.width - 8) / 348)), maxRows = Math.max(1, Math.floor((desk.height - 8) / 240));
    if (wins.length > maxCols * maxRows) {
      const keep = wins.sort((a, b) => (+b.node.style.zIndex || 0) - (+a.node.style.zIndex || 0)).slice(0, maxCols * maxRows);
      for (const w of wins) if (!keep.includes(w)) this.minimize(w);
      toast(`${wins.length - keep.length} Fenster liegen unten in der Taskleiste.`);
      wins = keep;
    }
    const cols = Math.min(maxCols, Math.ceil(Math.sqrt(wins.length)));
    const rows = Math.ceil(wins.length / cols);
    const gap = 8, cw = (desk.width - gap * (cols + 1)) / cols, ch = (desk.height - gap * (rows + 1)) / rows;
    wins.forEach((w, i) => {
      const c = i % cols, r = Math.floor(i / cols);
      w.node.classList.remove("max");
      Object.assign(w.node.style, { left: `${gap + c * (cw + gap)}px`, top: `${gap + r * (ch + gap)}px`, width: `${cw}px`, height: `${ch}px` });
    });
  },
  makeDraggable(win) {
    const head = $(".win-head", win.node), grip = $(".win-resize", win.node), node = win.node;
    const drag = (e, mode) => {
      if (e.button !== 0 || e.target.closest(".win-btns") || node.classList.contains("max")) return;
      if (window.matchMedia("(max-width: 760px)").matches) return;
      e.preventDefault();
      const sx = e.clientX, sy = e.clientY, r = node.getBoundingClientRect(), d = $("#desktop").getBoundingClientRect();
      const move = (ev) => {
        const dx = ev.clientX - sx, dy = ev.clientY - sy;
        if (mode === "move") {
          node.style.left = `${Math.min(Math.max(r.left - d.left + dx, -r.width + 80), d.width - 80)}px`;
          node.style.top = `${Math.min(Math.max(r.top - d.top + dy, 0), d.height - 44)}px`;
        } else {
          node.style.width = `${Math.max(320, r.width + dx)}px`;
          node.style.height = `${Math.max(220, r.height + dy)}px`;
        }
      };
      const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    };
    head.addEventListener("pointerdown", (e) => drag(e, "move"));
    head.addEventListener("dblclick", (e) => { if (!e.target.closest(".win-btns")) node.classList.toggle("max"); });
    grip.addEventListener("pointerdown", (e) => drag(e, "size"));
  },
  renderTasks() {
    const box = $("#tasks");
    box.replaceChildren(...[...state.windows.values()].map((w) =>
      el("button", { type: "button", class: `task ${w === state.focused && !w.min ? "active" : ""} ${w.min ? "min" : ""}`,
        onclick: () => { if (w.min) { this.restore(w); this.focus(w); } else if (w === state.focused) this.minimize(w); else this.focus(w); } },
        icon(APPS[w.type].icon), w.busy ? el("span", { class: "busy" }) : null, el("span", { class: "t" }, w.titleEl.textContent))));
    const busy = [...state.windows.values()].filter((w) => w.busy).length;
    const calling = [...state.windows.values()].some((w) => w.busy && w.type === "live");
    markNav();
    $("#live").textContent = calling ? "Testanruf läuft" : busy ? `Claude arbeitet in ${busy} Fenster${busy > 1 ? "n" : ""}` : `${state.windows.size} Fenster offen`;
  },
};

// Kleine Tab-Leiste für Fenster mit mehreren Bereichen.
function tabs(root, defs, initial) {
  const bar = el("div", { class: "tabs" });
  const body = el("div", { class: "tab-body" });
  root.append(bar, body);
  let current = null;
  const show = (key) => {
    current = key;
    for (const b of bar.children) b.classList.toggle("active", b.dataset.k === key);
    body.replaceChildren();
    defs.find((d) => d.key === key).render(body);
  };
  for (const d of defs) bar.append(el("button", { type: "button", class: "tab", "data-k": d.key, onclick: () => show(d.key) }, d.label));
  show(initial || defs[0].key);
  return { show, get current() { return current; } };
}

function loading(box) { box.replaceChildren(el("div", { class: "typing" }, el("i"), el("i"), el("i"))); }
function failed(box, err) { box.replaceChildren(el("p", { class: "error" }, err.message || String(err))); }
function statusBadge(s) {
  return s.bereit ? el("span", { class: "badge ok" }, "Bereit") : el("span", { class: "badge warn" }, `${s.fortschritt}% eingerichtet`);
}
function progress(p) { return el("div", { class: "progress" }, el("i", { style: `width:${p}%` })); }

// ------------------------------------------------------------------ Apps
const APPS = {};

APPS.uebersicht = {
  title: () => "Übersicht", icon: "home", single: true, w: 820, h: 680,
  render(body) {
    const load = async () => {
      loading(body);
      try {
        const d = await api("/uebersicht");
        state.tenants = d.liste;
        const warn = [];
        if (!d.claude_bereit) warn.push("ANTHROPIC_API_KEY fehlt: Claude und Testgespräche gehen erst mit Schlüssel.");
        if (d.fehlende_variablen.length) warn.push(`Für echte Anrufe fehlen noch: ${d.fehlende_variablen.join(", ")}`);
        body.replaceChildren(
          el("div", { class: "stack" },
            el("div", { class: "hero" },
              el("div", { class: "hero-text" },
                el("div", { class: "eyebrow" }, "INLAY Live-Test"),
                el("h2", {}, "Ruf deinen Agenten an, direkt hier im Browser."),
                el("p", {}, "Echte Stimme, reinsprechen wie am Telefon, Bestellung live im Warenkorb. Mit Beispiel-Pizzeria oder deinem eigenen Unternehmen aus einer kurzen Beschreibung."),
                el("div", { class: "row" },
                  el("button", { class: "btn primary", type: "button", onclick: () => WM.open("live") }, icon("mic"), "Live-Test starten"),
                  el("button", { class: "btn", type: "button", onclick: () => askClaude("Leg die Beispiel-Pizzeria an, falls sie fehlt, und erklär mir kurz, was der Agent dort alles kann.") }, icon("spark"), "Claude erklären lassen"))),
              el("div", { class: "hero-orb", "aria-hidden": "true" }, el("div", { class: "orb speaking" }, el("i"), el("i"), el("i"), el("b")))),
            el("div", { class: "kpis" },
              kpi(num(d.betriebe), "Betriebe"), kpi(num(d.anrufe_heute), "Anrufe heute"),
              kpi(num(d.minuten_monat), `Minuten ${d.monat}`), kpi(euro(d.umsatz_monat), "Umsatz netto im Monat")),
            d.tage ? el("div", { class: "card" }, callsChart(d.tage)) : null,
            warn.length ? el("div", { class: "card", style: "border-color:rgba(251,191,36,.35)" },
              el("div", { class: "h", style: "color:var(--warn)" }, "Noch offen"), ...warn.map((w) => el("div", {}, "• ", w)),
              el("div", { class: "row", style: "margin-top:10px" }, el("button", { class: "btn small", type: "button", onclick: () => WM.open("system") }, "Systemcheck öffnen"))) : null,
            el("div", { class: "row" }, el("div", { class: "h", style: "margin:0" }, "Deine Betriebe"), el("span", { class: "spacer" }),
              el("button", { class: "btn small", type: "button", onclick: () => WM.open("neu") }, icon("plus"), "Neuer Kunde"),
              el("button", { class: "btn small primary", type: "button", onclick: () => askClaude("Schau dir alle Betriebe an und sag mir, was bei jedem noch fehlt, damit er live gehen kann.") }, icon("spark"), "Claude prüfen lassen")),
            d.liste.length ? el("div", { class: "grid2" }, ...d.liste.map(tenantCard))
              : el("div", { class: "empty" }, "Noch keine Betriebe. Lege den ersten mit „Neuer Kunde“ an oder sag Claude, welchen Kunden du anlegen willst.")));
      } catch (err) { failed(body, err); }
    };
    load();
    return { refresh: load };
  },
};
function kpi(v, l) { return el("div", { class: "kpi" }, el("div", { class: "v" }, v), el("div", { class: "l" }, l)); }
function tenantCard(t) {
  return el("div", { class: "card click", onclick: () => WM.open("kunde", { id: t.id }) },
    el("div", { class: "row" }, el("h3", {}, t.name), el("span", { class: "spacer" }), el("span", { class: "badge plan" }, t.paket)),
    el("div", { class: "sub" }, [t.branche, t.telefonnummern.join(", ")].filter(Boolean).join(" · ")),
    el("div", { style: "margin:10px 0 6px" }, progress(t.status.fortschritt)),
    el("div", { class: "row" }, statusBadge(t.status),
      el("span", { class: `badge ${t.geoeffnet ? "ok" : ""}` }, t.geoeffnet ? "Jetzt geöffnet" : "Geschlossen"),
      el("span", { class: "spacer" }),
      el("span", { class: "sub" }, `${num(t.minuten_monat)} / ${num(t.inklusiv_minuten)} Min`)));
}

APPS.kunden = {
  title: () => "Kunden", icon: "users", single: true, w: 720, h: 560,
  render(body) {
    let all = [], q = "";
    const grid = el("div", { class: "grid2" });
    const search = el("input", { placeholder: "Suchen nach Name, Branche, Nummer…", oninput: (e) => { q = e.target.value.toLowerCase(); draw(); } });
    body.append(el("div", { class: "stack" },
      el("div", { class: "row" }, el("div", { style: "flex:1;min-width:200px" }, search),
        el("button", { class: "btn primary", type: "button", onclick: () => WM.open("neu") }, icon("plus"), "Neuer Kunde")), grid));
    const draw = () => {
      const list = all.filter((t) => !q || `${t.name} ${t.branche} ${t.id} ${t.telefonnummern}`.toLowerCase().includes(q));
      grid.replaceChildren(...(list.length ? list.map(tenantCard) : [el("div", { class: "empty" }, all.length ? "Nichts gefunden." : "Noch keine Kunden.")]));
    };
    const load = async () => {
      try { all = await api("/betriebe"); state.tenants = all; draw(); } catch (err) { failed(grid, err); }
    };
    load();
    return { refresh: load };
  },
};

APPS.kunde = {
  title: (p) => `Kunde: ${p.id}`, icon: "store", keyed: true, flush: true, w: 820, h: 640,
  render(body, params, win) {
    let data = null, tabCtl = null, dirty = {};
    const id = params.id;
    const shell = el("div", { style: "display:flex;flex-direction:column;height:100%;min-height:0" });
    const saveBtn = el("button", { class: "btn primary", type: "button", onclick: () => save() }, "Speichern");
    const info = el("span", { class: "muted", style: "font-size:12.5px" });
    const savebar = el("div", { class: "savebar" }, info, el("span", { class: "spacer" }),
      el("button", { class: "btn ghost small", type: "button", onclick: () => WM.open("live", { id }) }, icon("phone"), "Testgespräch"),
      el("button", { class: "btn ghost small", type: "button", onclick: () => askClaude(`Prüf den Betrieb ${id}: Was fehlt noch, was kann man verbessern? Mach Vorschläge und setz sie um, wenn ich zustimme.`) }, icon("spark"), "Claude fragen"),
      saveBtn);
    body.append(shell);

    const mark = (key, value) => { dirty[key] = value; info.textContent = "Ungespeicherte Änderungen"; };
    const save = async () => {
      if (!Object.keys(dirty).length) { toast("Nichts geändert"); return; }
      saveBtn.disabled = true;
      try {
        const r = await api(`/betriebe/${encodeURIComponent(id)}`, { method: "PATCH", body: dirty });
        dirty = {};
        toast("Gespeichert und sofort live", "ok");
        if (r.hinweis) toast(r.hinweis);
        WM.refreshAll();
      } catch (err) { toast(err.message, "bad"); } finally { saveBtn.disabled = false; }
    };

    const field = (label, key, opts = {}) => {
      const val = opts.get ? opts.get(data.daten) : data.daten[key];
      const input = opts.area ? el("textarea", { rows: opts.rows || 3 }) : el("input", { type: opts.type || "text" });
      input.value = val == null ? "" : val;
      input.addEventListener("input", () => mark(key, opts.set ? opts.set(input.value, data.daten) : input.value));
      return el("label", { class: "field" }, el("span", {}, label), input, opts.hint ? el("small", {}, opts.hint) : null);
    };

    const sections = [
      { key: "status", label: "Überblick", render(b) {
        const s = data.status;
        b.append(el("div", { class: "stack" },
          el("div", { class: "row" }, el("h3", { style: "margin:0;font-size:20px" }, data.daten.name), statusBadge(s),
            el("span", { class: `badge ${data.geoeffnet ? "ok" : ""}` }, data.geoeffnet ? "Jetzt geöffnet" : "Geschlossen")),
          progress(s.fortschritt),
          el("ul", { class: "steps" }, ...s.schritte.map((st) => el("li", { class: `${st.erledigt ? "done" : ""} ${st.optional ? "opt" : ""}` }, el("span", { class: "tick" }, st.erledigt ? "✓" : ""), st.text))),
          el("div", { class: "card" }, el("div", { class: "h" }, "Begrüßung am Telefon"), el("div", {}, data.daten.begruessung)),
          el("div", { class: "card" }, el("div", { class: "h" }, "Öffnungszeiten"), el("div", { style: "white-space:pre-line" }, data.oeffnungszeiten_text)),
          el("div", { class: "row" },
            el("button", { class: "btn", type: "button", onclick: () => WM.open("anrufe", { id }) }, icon("phone"), "Anrufe ansehen"),
            el("span", { class: "spacer" }),
            el("button", { class: "btn danger small", type: "button", onclick: remove }, "In den Papierkorb"))));
      } },
      { key: "allgemein", label: "Allgemein", render(b) {
        const plan = el("select", {}, ...state.me.pakete.map((p) => el("option", { value: p }, p)));
        plan.value = data.daten.paket || "basic";
        plan.addEventListener("change", () => mark("paket", plan.value));
        b.append(el("div", { class: "stack" },
          el("div", { class: "grid2" },
            field("Name (so sagt ihn der Agent)", "name"), field("Branche", "branche"),
            field("Adresse", "adresse"),
            el("label", { class: "field" }, el("span", {}, "Paket"), plan),
            field("INLAY-Nummer(n) bei Telnyx", "telefonnummern", { get: (d) => (d.telefonnummern || []).join(", "), set: (v) => v.split(",").map((s) => s.trim()).filter(Boolean), hint: "Format +49…, mehrere mit Komma" }),
            field("Zeitzone", "zeitzone", { get: (d) => d.zeitzone || "Europe/Berlin" })),
          field("Begrüßung", "begruessung", { area: true, hint: "Muss sagen, dass eine KI spricht (EU AI Act)." }),
          field("Ton und Persönlichkeit", "ton", { area: true, hint: "z. B. herzlich und locker, kurz halten" }),
          field("Leistungen (eine pro Zeile)", "leistungen", { area: true, rows: 5, get: (d) => (d.leistungen || []).join("\n"), set: (v) => lines(v) })));
      } },
      { key: "zeiten", label: "Öffnungszeiten", render(b) {
        const names = { mo: "Montag", di: "Dienstag", mi: "Mittwoch", do: "Donnerstag", fr: "Freitag", sa: "Samstag", so: "Sonntag" };
        const hours = { ...(data.daten.oeffnungszeiten || {}) };
        b.append(el("p", { class: "muted", style: "margin-top:0" }, "Format 08:00-12:00, 14:00-18:00 oder „geschlossen“."),
          el("div", { class: "grid2" }, ...state.me.wochentage.map((d) => {
            const inp = el("input", { value: hours[d] || "geschlossen" });
            inp.addEventListener("input", () => { hours[d] = inp.value; mark("oeffnungszeiten", { ...hours }); });
            return el("label", { class: "field" }, el("span", {}, names[d]), inp);
          })));
      } },
      { key: "faq", label: "Häufige Fragen", render(b) {
        const items = (data.daten.faq || []).map((f) => ({ ...f }));
        const box = el("div", { class: "list-edit" });
        const sync = () => mark("faq", items.filter((f) => f.frage && f.antwort));
        const draw = () => box.replaceChildren(...items.map((f, i) => {
          const q = el("input", { value: f.frage || "", placeholder: "Frage" });
          const a = el("textarea", { rows: 2, placeholder: "Freigegebene Antwort" }); a.value = f.antwort || "";
          q.addEventListener("input", () => { f.frage = q.value; sync(); });
          a.addEventListener("input", () => { f.antwort = a.value; sync(); });
          return el("div", { class: "faq-item" }, el("div", { class: "row" }, el("div", { style: "flex:1" }, q),
            el("button", { class: "icon-btn", type: "button", title: "Entfernen", onclick: () => { items.splice(i, 1); sync(); draw(); } }, icon("x"))), a);
        }));
        draw();
        b.append(el("div", { class: "stack" }, el("p", { class: "muted", style: "margin:0" }, "Nur was hier steht, darf der Agent als Antwort sagen."), box,
          el("div", { class: "row" },
            el("button", { class: "btn small", type: "button", onclick: () => { items.push({ frage: "", antwort: "" }); draw(); } }, icon("plus"), "Frage hinzufügen"),
            el("button", { class: "btn small ghost", type: "button", onclick: () => askClaude(`Schlag für den Betrieb ${id} 5 weitere typische Anruferfragen vor, die zur Branche passen. Frag mich nach den richtigen Antworten, bevor du sie speicherst.`) }, icon("spark"), "Claude Vorschläge machen lassen"))));
      } },
      { key: "regeln", label: "Regeln & Zusatzfragen", render(b) {
        const kinds = state.me.anliegen_arten;
        const ab = { ...(data.daten.abfragen || {}) };
        b.append(el("div", { class: "stack" },
          field("Eigene Regeln (eine pro Zeile)", "regeln", { area: true, rows: 5, get: (d) => (d.regeln || []).join("\n"), set: (v) => lines(v), hint: "z. B. „Keine Preise für Reparaturen nennen.“" }),
          el("div", { class: "h", style: "margin-top:8px" }, "Pflichtfragen je Anliegen"),
          el("div", { class: "grid2" }, ...kinds.map((k) => {
            const t = el("textarea", { rows: 3, placeholder: "Eine Frage pro Zeile" }); t.value = (ab[k] || []).join("\n");
            t.addEventListener("input", () => { const v = lines(t.value); if (v.length) ab[k] = v; else delete ab[k]; mark("abfragen", { ...ab }); });
            return el("label", { class: "field" }, el("span", {}, k), t);
          }))));
      } },
      { key: "wissen", label: "Wissen", render(b) {
        const t = el("textarea", { class: "code", placeholder: "Speisekarte, Preisliste, Anfahrt, Allergene … (Markdown)" });
        t.value = data.wissen || "";
        const count = el("small", { class: "muted" });
        const upd = () => { count.textContent = `${t.value.length.toLocaleString("de-DE")} / 40.000 Zeichen`; };
        t.addEventListener("input", upd); upd();
        const btn = el("button", { class: "btn primary small", type: "button", onclick: async () => {
          btn.disabled = true;
          try { await api(`/betriebe/${encodeURIComponent(id)}/wissen`, { method: "PUT", body: { text: t.value } }); toast("Wissen gespeichert und live", "ok"); WM.refreshAll(); }
          catch (err) { toast(err.message, "bad"); } finally { btn.disabled = false; }
        } }, "Wissen speichern");
        b.append(el("div", { class: "stack" }, el("p", { class: "muted", style: "margin:0" }, "Zusatzwissen, aus dem der Agent antworten darf. Wird separat gespeichert."), t,
          el("div", { class: "row" }, count, el("span", { class: "spacer" }),
            el("button", { class: "btn small ghost", type: "button", onclick: () => askClaude(`Ich füge dir gleich Text (z. B. Speisekarte oder Preisliste) für den Betrieb ${id} ein. Mach daraus sauberes Zusatzwissen und speichere es.`) }, icon("spark"), "Mit Claude aufbereiten"), btn)));
      } },
      { key: "anbindungen", label: "Anbindungen", render(b) {
        const n = { ...(data.daten.benachrichtigung || {}) };
        const u = { nur_waehrend_oeffnungszeiten: true, ...(data.daten.uebergabe || {}) };
        const k = data.daten.kalender ? { ...data.daten.kalender } : null;
        const listField = (label, key, hint) => {
          const t = el("textarea", { rows: 2 }); t.value = (n[key] || []).join("\n");
          t.addEventListener("input", () => { const v = lines(t.value); if (v.length) n[key] = v; else delete n[key]; mark("benachrichtigung", { ...n }); });
          return el("label", { class: "field" }, el("span", {}, label), t, el("small", {}, hint));
        };
        const secret = el("input", { value: n.webhook_geheimnis_variable || "", placeholder: "z. B. ROMA_WEBHOOK_SECRET" });
        secret.addEventListener("input", () => { if (secret.value) n.webhook_geheimnis_variable = secret.value; else delete n.webhook_geheimnis_variable; mark("benachrichtigung", { ...n }); });
        const hn = el("input", { value: u.nummer || "", placeholder: "+49…" });
        const hOnly = el("input", { type: "checkbox", checked: u.nur_waehrend_oeffnungszeiten !== false });
        const syncU = () => mark("uebergabe", hn.value.trim() ? { nummer: hn.value.trim(), nur_waehrend_oeffnungszeiten: hOnly.checked } : null);
        hn.addEventListener("input", syncU); hOnly.addEventListener("change", syncU);
        const calId = el("input", { value: k ? k.kalender_id : "", placeholder: "kalender@group.calendar.google.com" });
        const calBook = el("input", { type: "checkbox", checked: k ? k.buchen !== false : true });
        const calDur = el("input", { value: k ? k.termin_dauer_minuten || 60 : 60 });
        const syncK = () => mark("kalender", calId.value.trim() ? { typ: "google", ...(k || {}), kalender_id: calId.value.trim(), buchen: calBook.checked, termin_dauer_minuten: parseInt(calDur.value, 10) || 60 } : null);
        calId.addEventListener("input", syncK); calBook.addEventListener("change", syncK); calDur.addEventListener("input", syncK);
        const testBtn = el("button", { class: "btn small", type: "button", onclick: async () => {
          testBtn.disabled = true;
          try { const r = await api(`/betriebe/${encodeURIComponent(id)}/webhook-test`, { method: "POST" }); toast(r.ok ? "Webhook hat geantwortet ✓" : r.hinweis, r.ok ? "ok" : "bad"); }
          catch (err) { toast(err.message, "bad"); } finally { testBtn.disabled = false; }
        } }, "Webhook jetzt testen");
        b.append(el("div", { class: "stack" },
          el("div", { class: "card stack" }, el("div", { class: "h", style: "margin:0" }, "Zusammenfassungen nach jedem Anruf"),
            listField("E-Mail-Adressen (eine pro Zeile)", "email", "Bekommt nach jedem Anruf eine Zusammenfassung."),
            listField("Webhooks (eine URL pro Zeile)", "webhook", "Make, n8n, Zapier oder CRM. Empfängt JSON mit Anliegen und Verlauf."),
            el("label", { class: "field" }, el("span", {}, "Name der Geheimnis-Variable (optional)"), secret, el("small", {}, "Das Geheimnis selbst steht in der .env auf dem Server, nie hier.")),
            el("div", { class: "row" }, testBtn, el("small", { class: "muted" }, "Erst speichern, dann testen."))),
          el("div", { class: "card stack" }, el("div", { class: "h", style: "margin:0" }, "Weiterleitung an einen Menschen"),
            el("label", { class: "field" }, el("span", {}, "Nummer"), hn), el("label", { class: "check" }, hOnly, "Nur während der Öffnungszeiten")),
          el("div", { class: "card stack" }, el("div", { class: "h", style: "margin:0" }, "Google Kalender (optional)"),
            el("div", { class: "grid2" }, el("label", { class: "field" }, el("span", {}, "Kalender-ID"), calId), el("label", { class: "field" }, el("span", {}, "Termindauer (Minuten)"), calDur)),
            el("label", { class: "check" }, calBook, "Termine fest buchen (sonst nur als Wunsch notieren)"),
            el("small", { class: "muted" }, "Der Kalender muss für das Google-Dienstkonto freigegeben sein (docs/kalender.md)."))));
      } },
      { key: "yaml", label: "YAML (Profi)", render(b) {
        const t = el("textarea", { class: "code", spellcheck: "false" }); t.value = data.yaml;
        const btn = el("button", { class: "btn primary small", type: "button", onclick: async () => {
          btn.disabled = true;
          try { await api(`/betriebe/${encodeURIComponent(id)}/yaml`, { method: "PUT", body: { yaml: t.value } }); toast("Datei gespeichert und live", "ok"); WM.refreshAll(); }
          catch (err) { toast(err.message, "bad"); } finally { btn.disabled = false; }
        } }, "Datei speichern");
        b.append(el("div", { class: "stack" }, el("p", { class: "muted", style: "margin:0" }, "Die komplette Datei. Wird vor dem Speichern geprüft; eine Sicherung bleibt in tenants/.sicherung."), t, el("div", { class: "row end" }, btn)));
      } },
    ];

    async function remove() {
      if (!confirm(`Betrieb „${data.daten.name}“ wirklich in den Papierkorb verschieben? Anrufe an seine Nummer werden dann nicht mehr angenommen.`)) return;
      try { await api(`/betriebe/${encodeURIComponent(id)}`, { method: "DELETE" }); toast("Im Papierkorb", "ok"); WM.close(win); WM.refreshAll(); }
      catch (err) { toast(err.message, "bad"); }
    }

    const load = async (keepTab) => {
      if (Object.keys(dirty).length && keepTab) return; // nicht über ungespeicherte Eingaben drüberladen
      loading(shell);
      try {
        data = await api(`/betriebe/${encodeURIComponent(id)}`);
        win.setTitle(data.daten.name);
        dirty = {}; info.textContent = "";
        shell.replaceChildren();
        tabCtl = tabs(shell, sections, keepTab || params.tab);
        shell.append(savebar);
      } catch (err) { failed(shell, err); }
    };
    load();
    return { refresh: () => load(tabCtl ? tabCtl.current : undefined), tab: (t) => tabCtl && tabCtl.show(t) };
  },
};

APPS.neu = {
  title: () => "Neuer Kunde", icon: "plus", single: true, w: 760, h: 640,
  async render(body, params, win) {
    loading(body);
    let templates;
    try { templates = await api("/vorlagen"); } catch (err) { failed(body, err); return; }
    let chosen = templates[0] && templates[0].name;
    const cards = el("div", { class: "grid2" });
    const drawCards = () => cards.replaceChildren(...templates.map((t) =>
      el("div", { class: "card click", style: t.name === chosen ? "border-color:var(--accent);background:rgba(139,123,255,.1)" : "", onclick: () => { chosen = t.name; drawCards(); } },
        el("h3", {}, t.branche || t.name), el("div", { class: "sub" }, t.leistungen.slice(0, 3).join(" · ")), el("div", { class: "sub", style: "margin-top:6px" }, `${t.faq_anzahl} Beispiel-Fragen`))));
    drawCards();
    const f = {};
    const inp = (key, label, ph, hint) => { f[key] = el("input", { placeholder: ph || "" }); return el("label", { class: "field" }, el("span", {}, label), f[key], hint ? el("small", {}, hint) : null); };
    const plan = el("select", {}, ...state.me.pakete.map((p) => el("option", { value: p }, p)));
    const err = el("p", { class: "error" });
    const btn = el("button", { class: "btn primary", type: "submit" }, "Kunden anlegen");
    const form = el("form", { class: "stack", onsubmit: async (e) => {
      e.preventDefault(); err.textContent = ""; btn.disabled = true;
      const angaben = { paket: plan.value };
      for (const [k, i] of Object.entries(f)) if (i.value.trim()) angaben[k] = i.value.trim();
      try {
        const r = await api("/betriebe", { method: "POST", body: { vorlage: chosen, angaben } });
        toast(`Angelegt: ${r.id}`, "ok"); if (r.hinweis) toast(r.hinweis);
        WM.refreshAll(); WM.close(win); WM.open("kunde", { id: r.id });
      } catch (ex) { err.textContent = ex.message; } finally { btn.disabled = false; }
    } },
      el("div", { class: "h" }, "1. Branche wählen"), cards,
      el("div", { class: "h", style: "margin-top:8px" }, "2. Das Wichtigste"),
      el("div", { class: "grid2" },
        inp("name", "Name des Betriebs *", "z. B. Pizzeria Roma"),
        inp("telefonnummer", "INLAY-Nummer bei Telnyx", "030 1234567", "Leer = Platzhalter, später eintragen"),
        inp("adresse", "Adresse", "Straße, PLZ Ort"),
        inp("email", "E-Mail für Zusammenfassungen", "chef@betrieb.de"),
        inp("webhook", "Webhook (Make, n8n, Zapier)", "https://…"),
        inp("uebergabe", "Weiterleitung an Mitarbeiter", "+49…"),
        el("label", { class: "field" }, el("span", {}, "Paket"), plan)),
      el("p", { class: "muted", style: "margin:0" }, "Öffnungszeiten, Fragen und Leistungen kommen erst aus der Vorlage. Danach im Kunden-Fenster anpassen oder Claude machen lassen."),
      err, el("div", { class: "row end" },
        el("button", { class: "btn ghost", type: "button", onclick: () => askClaude("Ich möchte einen neuen Kunden anlegen. Frag mich Schritt für Schritt alles Nötige und leg ihn dann an.") }, icon("spark"), "Lieber mit Claude im Gespräch"), btn));
    body.replaceChildren(form);
    f.name.focus();
  },
};

function tenantSelect(selected, onchange) {
  const s = el("select", {}, el("option", { value: "" }, "Betrieb wählen…"), ...state.tenants.map((t) => el("option", { value: t.id }, t.name)));
  s.value = selected || "";
  s.addEventListener("change", () => onchange(s.value));
  return s;
}
async function ensureTenants() { if (!state.tenants.length) { try { state.tenants = await api("/betriebe"); } catch { /* egal */ } } }

APPS.anrufe = {
  title: (p) => (p.id ? `Anrufe: ${p.id}` : "Anrufe"), icon: "phone", keyed: true, flush: true, w: 860, h: 580,
  render(body, params, win) {
    let id = params.id, calls = [];
    const listBox = el("div"), detail = el("div", { style: "padding:16px" }, el("div", { class: "empty" }, "Anruf links auswählen."));
    const head = el("div", { class: "row", style: "padding:12px 16px;border-bottom:1px solid var(--line)" });
    body.append(head, el("div", { class: "split", style: "flex:1" }, listBox, detail));
    const show = (c) => {
      detail.replaceChildren(el("div", { class: "stack" },
        el("div", { class: "row" }, el("b", {}, when(c.beginn)), el("span", { class: "badge" }, dur(c.dauer_sekunden)), el("span", { class: "muted" }, c.anrufer)),
        c.zusammenfassung ? el("div", { class: "card" }, el("div", { class: "h" }, "Zusammenfassung"), el("div", { style: "white-space:pre-line" }, c.zusammenfassung)) : null,
        c.anliegen.length ? el("div", { class: "card" }, el("div", { class: "h" }, "Anliegen"), ...c.anliegen.map((a) =>
          el("div", { style: "margin-bottom:6px" }, el("b", {}, a.art), `: ${a.name}, ${a.telefon} – ${a.beschreibung}`, a.wunschtermin ? ` (Wunsch: ${a.wunschtermin})` : "",
            ...Object.entries(a.details || {}).map(([k, v]) => el("div", { class: "muted" }, `${k}: ${v}`))))) : null,
        c.uebergeben_an ? el("div", { class: "badge" }, `Weitergeleitet an ${c.uebergeben_an}`) : null,
        el("div", { class: "h" }, "Gesprächsverlauf"),
        el("div", { class: "stack", style: "gap:8px" }, ...(c.verlauf.length ? c.verlauf.map((v) => el("div", { class: `msg ${v.rolle === "anrufer" ? "me" : "agent"}` }, v.text)) : [el("div", { class: "muted" }, "Kein Verlauf gespeichert.")]))));
    };
    const load = async () => {
      await ensureTenants();
      // Nur ein Betrieb da: gleich den nehmen, statt erst wählen zu lassen
      if (!id && state.tenants.length === 1) id = state.tenants[0].id;
      head.replaceChildren(tenantSelect(id, (v) => { id = v; win.setTitle(v ? `Anrufe: ${v}` : "Anrufe"); load(); }), el("span", { class: "spacer" }),
        id ? el("button", { class: "btn small ghost", type: "button", onclick: () => askClaude(`Werte die letzten Anrufe von ${id} aus: Was wollen die Anrufer am häufigsten, wo hatte der Agent Probleme, welche FAQ fehlen?`) }, icon("spark"), "Von Claude auswerten lassen") : null);
      if (!id) { listBox.replaceChildren(el("div", { class: "empty", style: "margin:16px" }, "Bitte einen Betrieb wählen.")); return; }
      loading(listBox);
      try {
        calls = await api(`/betriebe/${encodeURIComponent(id)}/anrufe?limit=200`);
        listBox.replaceChildren(calls.length ? el("table", { class: "tbl" }, el("thead", {}, el("tr", {}, el("th", {}, "Zeit"), el("th", {}, "Anrufer"), el("th", { class: "num" }, "Dauer"))),
          el("tbody", {}, ...calls.map((c) => el("tr", { class: "click", onclick: () => show(c) }, el("td", {}, when(c.beginn)), el("td", {}, c.anrufer), el("td", { class: "num" }, dur(c.dauer_sekunden))))))
          : el("div", { class: "empty", style: "margin:16px" }, "Noch keine echten Anrufe. Testanrufe im Live-Test werden hier nicht gespeichert."));
      } catch (err) { failed(listBox, err); }
    };
    load();
    return { refresh: load };
  },
};

APPS.abrechnung = {
  title: () => "Abrechnung", icon: "euro", single: true, w: 820, h: 520,
  render(body) {
    const month = el("input", { type: "month", value: new Date().toISOString().slice(0, 7), style: "width:auto" });
    const out = el("div");
    month.addEventListener("change", () => load());
    body.append(el("div", { class: "stack" }, el("div", { class: "row" }, el("label", { class: "field" }, el("span", {}, "Monat"), month), el("span", { class: "spacer" }),
      el("button", { class: "btn small ghost", type: "button", onclick: () => askClaude(`Erstelle mir eine Übersicht der Abrechnung für ${month.value}: wer liegt über seinen Inklusivminuten und für wen lohnt sich ein größeres Paket?`) }, icon("spark"), "Claude analysieren lassen")), out));
    const load = async () => {
      loading(out);
      try {
        const d = await api(`/abrechnung?monat=${encodeURIComponent(month.value)}`);
        out.replaceChildren(
          el("div", { class: "kpis" }, kpi(euro(d.summe_netto), "Summe netto"), kpi(num(d.zeilen.reduce((a, r) => a + r.minuten, 0)), "Minuten gesamt"), kpi(num(d.zeilen.reduce((a, r) => a + r.anrufe, 0)), "Anrufe")),
          el("div", { class: "scroll-x", style: "margin-top:14px" }, el("table", { class: "tbl" },
            el("thead", {}, el("tr", {}, ...["Betrieb", "Paket", "Anrufe", "Minuten", "Inklusive", "Zusatz-Min.", "Grundpreis", "Zusatz", "Netto"].map((h, i) => el("th", { class: i > 1 ? "num" : "" }, h)))),
            el("tbody", {}, ...d.zeilen.map((r) => el("tr", { class: "click", onclick: () => WM.open("kunde", { id: r.tenant_id }) },
              el("td", {}, r.tenant_name), el("td", {}, el("span", { class: "badge plan" }, r.paket)), el("td", { class: "num" }, num(r.anrufe)), el("td", { class: "num" }, num(r.minuten)),
              el("td", { class: "num" }, num(r.inklusiv_minuten)), el("td", { class: "num" }, r.zusatz_minuten ? el("span", { class: "badge warn" }, num(r.zusatz_minuten)) : "0"),
              el("td", { class: "num" }, euro(r.grundpreis)), el("td", { class: "num" }, euro(r.zusatzkosten)), el("td", { class: "num" }, el("b", {}, euro(r.summe_netto)))))),
            el("tfoot", {}, el("tr", {}, el("td", { colspan: 8 }, "Summe"), el("td", { class: "num" }, euro(d.summe_netto)))))),
          el("p", { class: "muted" }, "Pakete: ", Object.values(d.pakete).map((p) => `${p.name} ${euro(p.grundpreis)} / ${p.inklusiv_minuten} Min (+${euro(p.minutenpreis)}/Min)`).join(" · ")));
      } catch (err) { failed(out, err); }
    };
    load();
    return { refresh: load };
  },
};

APPS.system = {
  title: () => "Systemcheck", icon: "shield", single: true, w: 620, h: 520,
  render(body) {
    const out = el("div", { class: "stack" });
    const btn = el("button", { class: "btn primary", type: "button", onclick: () => run() }, "Jetzt prüfen");
    body.append(el("div", { class: "stack" }, el("p", { class: "muted", style: "margin:0" }, "Prüft alle Schlüssel, Telefonnummern, Kalender und den Mailversand. Kostenlos, es wird niemand angerufen."), el("div", { class: "row" }, btn,
      el("button", { class: "btn ghost", type: "button", onclick: () => askClaude("Führ den Systemcheck aus und erklär mir Schritt für Schritt, wie ich jeden offenen Punkt behebe.") }, icon("spark"), "Claude erklären lassen")), out));
    const run = async () => {
      btn.disabled = true; loading(out);
      try {
        const r = await api("/system");
        out.replaceChildren(...r.map((x) => el("div", { class: "row card", style: "padding:10px 12px" },
          el("span", { class: `badge ${x.ok === true ? "ok" : x.ok === false ? "bad" : ""}` }, x.ok === true ? "OK" : x.ok === false ? "Fehler" : "–"),
          el("b", {}, x.name), el("span", { class: "muted" }, x.detail))));
      } catch (err) { failed(out, err); } finally { btn.disabled = false; }
    };
    run();
  },
};

APPS.aktivitaet = {
  title: () => "Live-Aktivität", icon: "pulse", single: true, w: 460, h: 520,
  render(body) {
    const feed = el("div", { class: "feed" });
    let since = 0, items = [];
    body.append(el("p", { class: "muted", style: "margin-top:0" }, "Alles, was Claude in allen Chats gerade tut."), feed);
    const tick = async () => {
      try {
        const fresh = await api(`/claude/aktivitaet?seit=${since}`);
        if (fresh.length) {
          since = fresh[fresh.length - 1].zeit; items = [...fresh.reverse(), ...items].slice(0, 200);
          feed.replaceChildren(...items.map((a) => el("div", { class: "it" },
            el("span", { class: `dot ${a.ok === false ? "off" : a.ok ? "on" : ""}`, style: "margin-top:6px" }),
            el("div", {}, el("div", {}, a.text), el("div", { class: "when" }, `${new Date(a.zeit * 1000).toLocaleTimeString("de-DE")} · ${a.titel}`)))));
        } else if (!items.length) feed.replaceChildren(el("div", { class: "empty" }, "Noch keine Aktivität."));
      } catch { /* nächster Versuch */ }
    };
    tick();
    const timer = setInterval(tick, 2500);
    return { close: () => clearInterval(timer) };
  },
};

// ------------------------------------------------------------------ Claude
const TOOL_LABELS = {
  uebersicht: "Übersicht lesen", betriebe_auflisten: "Betriebe auflisten", betrieb_lesen: "Betrieb lesen",
  vorlagen_auflisten: "Vorlagen ansehen", betrieb_anlegen: "Betrieb anlegen", betrieb_aendern: "Betrieb ändern",
  betrieb_loeschen: "Betrieb löschen", wissen_lesen: "Wissen lesen", wissen_speichern: "Wissen speichern",
  anrufe_auflisten: "Anrufe lesen", abrechnung: "Abrechnung lesen", webhook_testen: "Webhook testen",
  systemcheck: "Systemcheck", testgespraech: "Testgespräch führen", neu_laden: "Neu laden", fenster_oeffnen: "Fenster öffnen",
};

APPS.claude = {
  title: () => "Claude", icon: "spark", flush: true, w: 560, h: 640,
  render(body, params, win) {
    let sid = params.sid || null, running = false, aiMsg = null, aiText = "", statusEl = null;
    const cards = new Map();
    const log = el("div", { class: "chat-log" });
    const input = el("textarea", { placeholder: "Auftrag an Claude… (Enter senden, Shift+Enter neue Zeile)" });
    const sendBtn = el("button", { class: "btn primary", type: "button", onclick: () => send() }, "Senden");
    const meta = el("div", { class: "chat-meta" }, `${state.me.modell} · arbeitet direkt in deiner Steuerzentrale`);
    const chips = el("div", { class: "chips" }, ...[
      "Wie ist der Stand bei allen Kunden?",
      "Leg einen neuen Friseursalon an",
      "Prüf alle Anbindungen und Webhooks",
      "Teste den Telefon-Agenten mit 3 typischen Anrufen",
    ].map((t) => el("button", { type: "button", onclick: () => { input.value = t; send(); } }, t)));
    const scroll = () => { log.scrollTop = log.scrollHeight; };
    log.append(el("div", { class: "msg ai" }, renderMarkdown("Hallo! Ich bin Claude und arbeite direkt in deiner Steuerzentrale. Ich kann Kunden anlegen und ändern, Wissen pflegen, Webhooks testen, Abrechnungen auswerten, den Telefon-Agenten testen und dir dabei Fenster öffnen.\n\n**Was soll ich erledigen?**")));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
    input.addEventListener("input", () => { input.style.height = "42px"; input.style.height = `${Math.min(160, input.scrollHeight)}px`; });

    const handle = (ev) => {
      if (ev.type === "text") {
        if (statusEl) { statusEl = null; }
        if (!aiMsg) { aiMsg = el("div", { class: "msg ai" }); aiText = ""; log.append(aiMsg); }
        aiText += ev.text; aiMsg.replaceChildren(renderMarkdown(aiText));
      } else if (ev.type === "status") {
        aiMsg = null;
        if (!statusEl) { statusEl = el("div", { class: "status-line" }, ""); log.append(statusEl); }
        statusEl.textContent += ev.text;
      } else if (ev.type === "tool_wait" || ev.type === "tool_start") {
        aiMsg = null; statusEl = null;
        let c = cards.get(ev.id);
        if (!c) { c = el("div", { class: "toolcard run" }, el("span", { class: "st" }), el("b", {}, TOOL_LABELS[ev.name] || ev.name), el("span", { class: "d" }, "…")); cards.set(ev.id, c); log.append(c); }
        if (ev.input) { const d = ev.input.id || ev.input.vorlage || ev.input.fenster || ev.input.monat || ""; $(".d", c).textContent = d ? String(d) : "läuft…"; }
      } else if (ev.type === "tool_end") {
        const c = cards.get(ev.id);
        if (c) { c.className = `toolcard ${ev.ok ? "ok" : "bad"}`; $(".st", c).textContent = ev.ok ? "✓" : "!"; $(".d", c).textContent = ev.summary; }
      } else if (ev.type === "ui") {
        if (ev.action === "refresh") WM.refreshAll();
        if (ev.action === "open") { const w = WM.open(ev.window, { id: ev.id }); if (w) { setTimeout(() => WM.focus(win), 50); } }
      } else if (ev.type === "error") {
        log.append(el("div", { class: "msg err" }, ev.text)); aiMsg = null;
      } else if (ev.type === "done") {
        const t = ev.tokens || {};
        meta.textContent = `${state.me.modell} · bisher ${num(t.input)} Eingabe- und ${num(t.output)} Ausgabe-Tokens in diesem Chat`;
      }
      scroll();
    };

    async function send(textArg) {
      const text = (textArg ?? input.value).trim();
      if (!text || running) return;
      input.value = ""; input.style.height = "42px"; chips.remove();
      running = true; sendBtn.disabled = true; win.setBusy(true);
      if (!sid) { try { sid = (await api("/claude/sitzungen", { method: "POST" })).id; } catch (err) { handle({ type: "error", text: err.message }); done(); return; } }
      if (log.children.length <= 1) win.setTitle(`Claude: ${text.slice(0, 32)}`);
      log.append(el("div", { class: "msg me" }, text));
      const typing = el("div", { class: "typing" }, el("i"), el("i"), el("i")); log.append(typing); scroll();
      aiMsg = null; statusEl = null;
      try {
        const res = await fetch(`/zentrale/api/claude/sitzungen/${sid}/nachricht`, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
        if (!res.ok) { let d = ""; try { d = (await res.json()).detail; } catch { /* leer */ } throw new Error(d || `Fehler ${res.status}`); }
        const reader = res.body.getReader(), dec = new TextDecoder();
        let buf = "";
        for (;;) {
          const { value, done: end } = await reader.read();
          if (end) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
            const line = chunk.split("\n").find((l) => l.startsWith("data: "));
            if (!line) continue;
            typing.remove();
            try { handle(JSON.parse(line.slice(6))); } catch { /* kaputtes Ereignis überspringen */ }
            log.append(typing); scroll();
          }
        }
      } catch (err) { handle({ type: "error", text: err.message }); }
      typing.remove();
      done();
    }
    function done() { running = false; sendBtn.disabled = false; win.setBusy(false); input.focus(); }

    body.append(el("div", { class: "chat" }, log, chips, el("div", { class: "chat-input" }, input, sendBtn), meta));
    if (params.prompt) setTimeout(() => send(params.prompt), 50); else setTimeout(() => input.focus(), 50);
    return {};
  },
};

// ------------------------------------------------------------- Live-Test
// ------------------------------------------------------------------ Stimme
// Sprechen: 1. ElevenLabs über den Server (wie am Telefon), 2. Claude-Stimme der Vorschau,
// 3. Stimme des Browsers. Zuhören: 1. Diktat der Vorschau, 2. Spracherkennung des Browsers.
// Ein Mikrofon für das ganze Gespräch: zum Zuhören (Aufnahme) und um Reinreden zu erkennen.
const Mic = {
  stream: null, ctx: null, src: null, an: null, buf: null,
  // Muss direkt aus einem Antippen kommen (iPhone), sonst bleibt der Audio-Kontext stumm.
  unlock() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try { if (!this.ctx) this.ctx = new AC(); if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {}); } catch { /* egal */ }
  },
  live() { return !!(this.stream && this.stream.getAudioTracks().some((t) => t.readyState === "live")); },
  async open() {
    if (this.live()) return this.stream;
    if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) throw new Error("kein Mikrofon");
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.unlock();
    if (this.ctx) {
      try { if (this.src) this.src.disconnect(); } catch { /* egal */ }
      this.src = this.ctx.createMediaStreamSource(this.stream);
      this.an = this.ctx.createAnalyser(); this.an.fftSize = 1024; this.src.connect(this.an);
      this.buf = new Uint8Array(this.an.fftSize);
    }
    return this.stream;
  },
  // Lautstärke 0…1 (RMS)
  level() {
    if (!this.an) return 0;
    if (this.ctx && this.ctx.state !== "running") this.ctx.resume().catch(() => {});
    this.an.getByteTimeDomainData(this.buf);
    let s = 0; for (const v of this.buf) { const x = (v - 128) / 128; s += x * x; }
    return Math.sqrt(s / this.buf.length);
  },
  close() {
    if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
    try { if (this.src) this.src.disconnect(); } catch { /* egal */ }
    this.stream = null; this.src = null; this.an = null;
  },
};

const Voice = {
  audio: null, player: null, ttsCap: undefined, dictCap: undefined, rec: null, cache: new Map(),
  isTouch: matchMedia("(pointer: coarse)").matches,
  isIOS: /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1),
  async cap(name) {
    if (!(window.claude && window.claude.use)) return null;
    try { return await window.claude.use(name); } catch { return null; }
  },
  // Handys spielen Ton nur nach einem Antippen ab. Beim Anrufen einmal „freischalten“.
  unlock() {
    Mic.unlock();
    try {
      if (!this.player) { this.player = new Audio(); this.player.playsInline = true; }
      this.player.src = "data:audio/mp3;base64,SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjU4Ljc2LjEwMAAAAAAAAAAAAAAA//tQxAADB8AhSmxhIIEVCSiJrDCQBTcu3UrAIwUdkRgQbFAZC1CQEwTJ9mjRvBA4UOLD8nKVOWfh+UlK3z/177OXrfOdKl7pyn3Xf//WreyTRUoAWgBgkOAGbZHBgG1OF6zM82DWbZaUmMBptgQhGjsyYqc9ae9XFz280948NMBWInljyzsNRFLPWdnZGWrddDsjK1unuSrVN9jJsK8KuQtQCtMBjCEtImISdNKJOopIpBFpNSMbIHCSRpRR5iakjTiyzLhchUUBwCgyKiweBv/7UsQbg8isVNoMPMjAAAA0gAAABEVFGmgqK////9bP/6XCykxBTUUzLjEwMKqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq";
      this.player.play().catch(() => {});
      if (window.speechSynthesis) { const u = new SpeechSynthesisUtterance(" "); u.volume = 0; speechSynthesis.speak(u); }
    } catch { /* egal */ }
  },
  stop() {
    this.token = (this.token || 0) + 1;
    if (this.audio) { this.audio.pause(); this.audio = null; }
    if (this.ttsCap) { try { this.ttsCap.stop(); } catch { /* egal */ } }
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    if (this.fallbackDone) { const f = this.fallbackDone; this.fallbackDone = null; f(); }
  },
  // Stimme vom Server laden (mit kleinem Zwischenspeicher, z. B. für die Begrüßung).
  // Geht es nicht, steht der Grund in lastError (wird im Gespräch angezeigt).
  load(text, tenantId, voiceId) {
    const trial = voiceId || localStorage.getItem("inlay-stimme") || "";
    const klang = localStorage.getItem("inlay-klang") === "studio" ? "studio" : "telefon";
    const key = `${tenantId}|${trial}|${klang}|${text}`;
    if (this.cache.has(key)) return this.cache.get(key);
    const once = async () => {
      const r = await fetch("/zentrale/api/stimme", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, id: tenantId, stimme: trial, klang }) });
      if (r.ok) { if (r.headers.get("X-Inlay-Ersatzstimme")) this.ersatz = true; const b = await r.blob(); if (b.size > 200) return b; throw new Error("Leere Antwort von der Stimme"); }
      const d = await r.json().catch(() => ({}));
      const err = new Error(d.detail || `Fehler ${r.status}`); err.status = r.status; throw err;
    };
    const p = once().catch(async (e) => {
      if (e.status === 400 && !/ausgelastet/.test(e.message)) throw e; // Schlüssel/Voice-ID falsch: nochmal bringt nichts
      await new Promise((ok) => setTimeout(ok, 500));
      return once();
    }).catch((e) => { this.lastError = e.message || String(e); this.cache.delete(key); return null; });
    this.cache.set(key, p);
    if (this.cache.size > 30) this.cache.delete(this.cache.keys().next().value);
    return p;
  },
  prefetch(text, tenantId) { if (text && state.me && state.me.stimme_bereit) this.load(text, tenantId); },
  // Audio-Kontext wieder anwerfen (iPhone hält ihn sonst manchmal an)
  wake() { if (Mic.ctx && Mic.ctx.state !== "running") Mic.ctx.resume().catch(() => {}); },
  async playBlob(blob, token) {
    const url = URL.createObjectURL(blob);
    // dasselbe (freigeschaltete) Audio-Element wiederverwenden, sonst bleibt das iPhone stumm
    const a = this.player || (this.player = new Audio()); a.playsInline = true; a.src = url; this.audio = a;
    await new Promise((ok) => { a.onended = ok; a.onerror = ok; a.onpause = ok; a.play().catch(ok); });
    URL.revokeObjectURL(url);
    if (token === this.token) this.audio = null;
  },
  async speakFallback(text, token) {
    if (this.ttsCap === undefined) this.ttsCap = await this.cap("tts");
    if (token !== this.token) return;
    if (this.ttsCap) {
      try { await this.ttsCap.speak(text.slice(0, 1990), { voice: "airy", language: "de" }); return; } catch { /* weiter */ }
    }
    if (!window.speechSynthesis) return;
    await new Promise((ok) => {
      this.fallbackDone = ok;
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "de-DE"; u.rate = 1.0;
      const voices = speechSynthesis.getVoices().filter((v) => v.lang && v.lang.startsWith("de"));
      u.voice = voices.find((v) => /natural|neural|online|google|anna|petra|katja|helena|martin/i.test(v.name)) || voices[0] || null;
      u.onend = ok; u.onerror = ok;
      // Manche Browser melden das Ende nie. Dann nach geschätzter Sprechdauer weiter.
      setTimeout(ok, 2000 + text.length * 80);
      speechSynthesis.speak(u);
    });
  },
  // Warteschlange: Sätze kommen nacheinander vom Server und werden sofort gesprochen.
  // Der nächste Satz lädt schon, während der vorige klingt. q.spoken = was der Anrufer gehört hat.
  queue(tenantId) {
    this.stop();
    const token = this.token;
    const items = []; let closed = false, wake = null, idx = 0;
    const q = { spoken: [], onStart: null, onError: null };
    const eleven = !!(state.me && state.me.stimme_bereit);
    const poke = () => { const w = wake; wake = null; if (w) w(); };
    // Nur den aktuellen und den nächsten Satz laden: kleine ElevenLabs-Pakete erlauben
    // nur 2 bis 3 Anfragen gleichzeitig, sonst kommt „ausgelastet“ und die Robo-Stimme.
    const get = (i) => { const it = items[i]; if (it && eleven && !it.blob) it.blob = this.load(it.text, tenantId); return it && it.blob; };
    q.push = (text) => { if (text && token === this.token) { items.push({ text, blob: null }); if (items.length - idx <= 2) get(items.length - 1); poke(); } };
    q.close = () => { closed = true; poke(); };
    q.cancel = () => { if (token === this.token) this.stop(); poke(); };
    q.done = (async () => {
      for (;;) {
        if (token !== this.token) return;
        if (idx >= items.length) { if (closed) return; await new Promise((r) => { wake = r; }); continue; }
        const it = items[idx++];
        if (eleven) {
          const blob = await get(idx - 1);
          get(idx);
          if (token !== this.token) return;
          if (blob) { q.spoken.push(it.text); if (q.onStart) q.onStart(it.text); await this.playBlob(blob, token); continue; }
          if (q.onError) q.onError(this.lastError || "Die ElevenLabs-Stimme ging nicht.");
        }
        q.spoken.push(it.text); if (q.onStart) q.onStart(it.text);
        await this.speakFallback(it.text, token);
      }
    })();
    return q;
  },
  async speak(text, tenantId) {
    const q = this.queue(tenantId);
    if (text) splitSentences(text).forEach((s) => q.push(s));
    q.close();
    await q.done;
  },
  canRecord() {
    return !!(state.me.hoeren_bereit && navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  },
  // Wie wird zugehört? "diktat" (Vorschau), "live" (Spracherkennung des Browsers), "aufnahme" (Server), "" (nur tippen)
  async mode() {
    if (this.dictCap === undefined) this.dictCap = await this.cap("dictation");
    if (this.dictCap) return "diktat";
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (this.srBroken) return this.canRecord() ? "aufnahme" : "";
    if (SR && !(this.isIOS && this.canRecord())) return "live";
    if (this.canRecord()) return "aufnahme";
    return SR ? "live" : "";
  },
  async canListen() { return !!(await this.mode()); },
  // Startet das Zuhören. Muss direkt aus einem Klick kommen.
  listen(handlers) {
    const m = this.modeNow;
    if (m === "diktat") return this.listenDictation(handlers);
    if (m === "aufnahme") return this.listenRecording(handlers);
    if (m === "live") return this.listenLive(handlers);
    handlers.onError(this.isTouch ? "Hier kann der Browser nicht zuhören. Tipp unten ins Feld und nutz das Mikrofon deiner Handy-Tastatur." : "Dieser Browser kann nicht zuhören. Nimm Chrome oder Edge, oder tippe unten.");
    handlers.onEnd("error");
    return { stop() {} };
  },
  listenDictation({ onPartial, onFinal, onEnd, onError }) {
    const d = this.dictCap;
    const offs = [d.onPartial(({ text }) => onPartial(text)), d.onFinal(({ text }) => onFinal(text)),
      d.onState(({ state: s, reason }) => { if (s === "idle") { offs.forEach((f) => typeof f === "function" && f()); onEnd(reason); } })];
    d.start().catch((e) => { onError(e && e.code === "not_granted" ? "Mikrofon nicht erlaubt. Du kannst unten tippen." : "Mikrofon ging nicht an. Du kannst unten tippen."); onEnd("error"); });
    return { stop: () => d.stop().catch(() => {}) };
  },
  listenLive({ onPartial, onFinal, onEnd, onError }) {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    let stopped = false, r = null;
    // iPhone und Android beenden die Erkennung nach jedem Satz; dann neu starten, bis gestoppt wird.
    const run = () => {
      r = new SR(); r.lang = "de-DE"; r.interimResults = true; r.continuous = !this.isTouch; r.maxAlternatives = 1;
      r.onresult = (e) => {
        let partial = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const res = e.results[i];
          if (res.isFinal) onFinal(res[0].transcript); else partial += res[0].transcript;
        }
        if (partial) onPartial(partial);
      };
      r.onerror = (e) => {
        if (e.error === "no-speech" || e.error === "aborted") return;
        stopped = true;
        if (["service-not-allowed", "network", "audio-capture", "language-not-supported"].includes(e.error) && this.canRecord()) {
          this.srBroken = true; onError("Live-Erkennung geht hier nicht, ich nehme ab jetzt auf. Tipp nochmal aufs Mikrofon.");
        } else if (this.isTouch) {
          this.srBroken = true; onError("Das Mikrofon ist hier gesperrt. Tipp unten ins Feld und nutz das Mikrofon deiner Handy-Tastatur.");
        } else onError(e.error === "not-allowed" ? "Mikrofon nicht erlaubt. Bitte in den Browser-Einstellungen erlauben oder unten tippen." : `Mikrofon-Fehler: ${e.error}. Du kannst unten tippen.`);
      };
      r.onend = () => { if (stopped) onEnd("stopped"); else { try { run(); } catch { onEnd("error"); } } };
      r.start();
    };
    try { run(); } catch { onEnd("error"); }
    return { stop: () => { stopped = true; try { r && r.stop(); } catch { onEnd("stopped"); } } };
  },
  // Aufnahme: läuft überall mit Mikrofon (auch iPhone). Das Mikrofon bleibt fürs ganze Gespräch offen.
  // Ende: kurz still nach dem Sprechen. Die Schwelle passt sich dem Raum an.
  listenRecording({ onPartial, onFinal, onEnd, onError, silenceMs = 800 }) {
    let rec = null, done = false, timer = 0, vadAlive = false;
    const chunks = [];
    const finish = () => { if (done) return; done = true; clearInterval(timer); try { if (rec && rec.state !== "inactive") rec.stop(); else onEnd("stopped"); } catch { onEnd("stopped"); } };
    Mic.open().then((s) => {
      if (done) { onEnd("stopped"); return; }
      const type = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm", "audio/aac"].find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
      rec = new MediaRecorder(s, type ? { mimeType: type } : undefined);
      rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
      rec.onstop = async () => {
        const blob = new Blob(chunks, { type: rec.mimeType || type || "audio/webm" });
        // Ohne Pegel (manche Handys liefern keinen) trotzdem schicken, sonst geht nichts verloren.
        if (blob.size < 2000 || (!spokeMs && vadAlive)) { onEnd("stopped"); return; }
        onPartial("Verstehe…");
        try {
          const res = await fetch("/zentrale/api/hoeren", { method: "POST", credentials: "same-origin", headers: { "Content-Type": blob.type }, body: blob });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || `Fehler ${res.status}`);
          if (data.text) onFinal(data.text);
        } catch (err) { onError(`Spracherkennung: ${err.message}`); }
        onEnd("stopped");
      };
      rec.start(250);
      const t0 = Date.now(); let floor = 0.004, lastLoud = 0, prev = Date.now(), spokeMs = 0;
      timer = setInterval(() => {
        const now = Date.now(), dt = now - prev; prev = now;
        const lv = Mic.level();
        if (lv > 0.0005) vadAlive = true;
        // Kein Pegel messbar: Aufnahme läuft, Ende per Tippen aufs Mikrofon (spätestens nach 15 s)
        if (!vadAlive) { if (now - t0 > 1500) onPartial("Ich höre zu… tipp aufs Mikrofon, wenn du fertig bist"); if (now - t0 > 15000) finish(); return; }
        if (now - t0 < 250) { floor = Math.max(floor, lv); return; }
        const thr = Math.max(0.02, Math.min(floor * 2.5, 0.08));
        if (lv > thr) { spokeMs += dt; lastLoud = now; if (spokeMs > 150) onPartial("…ich höre zu"); }
        else if (!spokeMs) floor = floor * 0.95 + lv * 0.05;
        if ((spokeMs >= 300 && now - lastLoud > silenceMs) || now - t0 > 25000 || (!spokeMs && now - t0 > 9000)) finish();
      }, 50);
    }).catch((e) => { done = true; onError(e && e.name === "NotAllowedError" ? "Mikrofon nicht erlaubt. Bitte im Browser erlauben (Schloss-Symbol neben der Adresse) oder unten tippen." : "Mikrofon ging nicht an. Du kannst unten tippen."); onEnd("error"); });
    return { stop: finish };
  },
};

// Text in Sätze teilen (für die satzweise Stimme). Kurze Stücke werden zusammengelegt.
function splitSentences(text) {
  const raw = String(text).match(/[^.!?]+[.!?]+["“”»]?\s*|[^.!?]+$/g) || [text];
  const out = [];
  for (const piece of raw.map((x) => x.trim()).filter(Boolean)) {
    if (out.length && (out[out.length - 1].length < 40 || piece.length < 12)) out[out.length - 1] += " " + piece; else out.push(piece);
  }
  return out.length ? out : [String(text)];
}

// Speisekarte aus dem Zusatzwissen lesen: Zeilen "- Name: Beschreibung – 9,50 €" unter "## Kategorie".
function parseMenu(text) {
  const cats = []; let cur = null;
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trim();
    const h = line.match(/^#{2,3}\s+(.+)/);
    if (h) { cur = { name: h[1], items: [] }; cats.push(cur); continue; }
    const m = line.match(/^[-*]\s*(.+?)(?::\s*(.+?))?\s+[–—-]\s+(\d+(?:[.,]\d{1,2})?)\s*(?:€|Euro)\s*$/);
    if (m && cur) cur.items.push({ name: m[1].replace(/\*\*/g, ""), info: m[2] || "", preis: parseFloat(m[3].replace(",", ".")) });
  }
  return cats.filter((c) => c.items.length);
}

// Antwort des Agenten Satz für Satz lesen (Server-Sent Events). Ohne Streaming: alles auf einmal.
async function streamTurn(body, onEvent, signal) {
  const res = await fetch("/zentrale/api/livetest/stream", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (res.status === 401) { showLogin(); throw new Error("Bitte anmelden"); }
  if (res.status === 404 || res.status === 405 || !res.body || !res.body.getReader) {
    const r = await api("/livetest", { method: "POST", body });
    for (const ev of r.ereignisse || []) onEvent({ typ: "ereignis", ereignis: ev });
    for (const x of splitSentences(r.antwort || "")) onEvent({ typ: "satz", text: x });
    return r;
  }
  if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.detail || `Fehler ${res.status}`); }
  const reader = res.body.getReader(); const dec = new TextDecoder();
  let buf = "", done = null;
  for (;;) {
    const { value, done: end } = await reader.read();
    if (value) buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.typ === "fertig") done = ev; else onEvent(ev);
      }
    }
    if (end) break;
  }
  if (!done) throw new Error("Die Antwort brach ab. Bitte nochmal sagen.");
  return done;
}

APPS.live = {
  title: () => "Live-Test", icon: "mic", single: true, flush: true, w: 1180, h: 720,
  render(body, params, win) {
    const L = { stats: { turns: 0, ms: 0 }, tenantId: params.id || "", draft: null, tenant: null, verlauf: [], active: false, busy: false, listening: null, heard: "", sendTimer: 0, startedAt: 0, timer: 0, handsFree: true, cart: null, requests: [] };

    // --- linke Spalte: wer geht ran?
    const pick = el("select", { "aria-label": "Betrieb" });
    const desc = el("textarea", { rows: 7, placeholder: "Beispiel: Blumenladen Lotus in Hamburg-Altona, Mo–Sa 9–19 Uhr. Wir binden Sträuße ab 25 €, liefern im Stadtgebiet für 6,90 €. Der Agent soll Bestellungen und Lieferadressen aufnehmen, Hochzeitsanfragen als Rückruf notieren und bei Beschwerden an Maria weiterleiten." });
    const draftBtn = el("button", { class: "btn primary wide", type: "button" }, icon("spark"), "Agent daraus bauen");
    const draftInfo = el("div", { class: "draft-info" });
    const exampleBtn = el("button", { class: "btn wide", type: "button" }, icon("store"), "Beispiel-Pizzeria laden");
    // Verbindung testen: prüft Claude, ElevenLabs-Stimme und Spracherkennung auf dem Server.
    const checkBox = el("div", { class: "conn" });
    const checkBtn = el("button", { class: "btn wide ghost", type: "button" }, icon("shield"), "Verbindung testen");
    async function runCheck() {
      checkBtn.disabled = true; checkBox.replaceChildren(el("div", { class: "typing" }, el("i"), el("i"), el("i")));
      try {
        const r = await withTimeout(api("/livetest/pruefen", { method: "POST" }), 45000, "Der Server hat nicht geantwortet. Schläft er noch? In einer Minute nochmal.");
        const rows = [["claude", "KI (Claude)"], ["stimme", "Stimme (ElevenLabs)"], ["hoeren", "Zuhören am Handy"]];
        checkBox.replaceChildren(...rows.map(([k, label]) => { const x = r[k] || {}; return el("div", { class: `conn-row ${x.warn ? "warn" : x.ok ? "ok" : "bad"}` }, el("span", { class: `dot ${x.warn ? "warn" : x.ok ? "on" : "off"}` }), el("div", {}, el("b", {}, label), el("small", {}, x.text || "")) ); }));
        sessionStorage.setItem("inlay-check", JSON.stringify(r));
        const bad = rows.filter(([k]) => !(r[k] || {}).ok || (r[k] || {}).warn).map(([, label]) => label);
        if (bad.length) toast(`Problem bei: ${bad.join(", ")}. Details ${Voice.isTouch ? "im Reiter „Betrieb“" : "links"} unter „Verbindung“.`, "bad");
      } catch (err) { checkBox.replaceChildren(el("p", { class: "error" }, err.message)); }
      finally { checkBtn.disabled = false; }
    }
    checkBtn.addEventListener("click", runCheck);

    // Andere Stimme ausprobieren: Voice-ID einfügen, sofort hören, ohne Render umzustellen.
    const voiceInput = el("input", { placeholder: "Voice-ID aus ElevenLabs einfügen", value: localStorage.getItem("inlay-stimme") || "", autocomplete: "off", spellcheck: "false" });
    const voiceInfo = el("small", { class: "muted" }, localStorage.getItem("inlay-stimme") ? "Diese Stimme gilt nur hier im Live-Test, in diesem Browser." : "Leer = die Stimme aus Render (ELEVENLABS_VOICE_ID).");
    const voiceTry = el("button", { class: "btn small", type: "button" }, icon("mic"), "Probehören");
    const voiceReset = el("button", { class: "btn small ghost", type: "button" }, "Zurück zur Standard-Stimme");
    const voiceBox = el("div", { class: "stack", style: "gap:6px" }, voiceInput, el("div", { class: "row" }, voiceTry, voiceReset), voiceInfo);
    voiceTry.addEventListener("click", async () => {
      const id = voiceInput.value.trim();
      if (id && !/^[A-Za-z0-9]{8,40}$/.test(id)) { voiceInfo.textContent = "Die Voice-ID sieht nicht richtig aus: nur Buchstaben und Zahlen, etwa 20 Zeichen."; return; }
      if (id) { localStorage.setItem("inlay-stimme", id); localStorage.removeItem("inlay-stimme-name"); } else localStorage.removeItem("inlay-stimme");
      showVoiceName();
      Voice.unlock(); Voice.cache.clear(); Voice.ersatz = false; Voice.lastError = "";
      voiceTry.disabled = true; voiceInfo.textContent = "Lade Stimme…";
      const name = (L.tenant && L.tenant.name) || "Pizzeria Roma";
      const blob = await Voice.load(`Guten Tag, ${name}, was kann ich für Sie tun? Möchten Sie etwas bestellen?`, L.tenantId);
      voiceTry.disabled = false;
      if (!blob) { voiceInfo.textContent = `Geht nicht: ${Voice.lastError || "unbekannter Fehler"}`; return; }
      voiceInfo.textContent = Voice.ersatz ? "Diese Voice-ID geht mit deinem Konto nicht (oft: Stimme nur mit bezahltem Paket). Du hörst die Standardstimme Sarah." : (id ? "So klingt sie. Gefällt sie dir, trag die ID bei Render als ELEVENLABS_VOICE_ID ein, damit sie auch am Telefon gilt." : "Das ist die Stimme aus Render.");
      Voice.stop(); Voice.playBlob(blob, Voice.token);
    });
    // Stimme wählen: gute, lockere deutsche Stimmen anhören und mit einem Tipp nehmen.
    const pickInfo = el("small", { class: "muted" }, "Lade deutsche Stimmen …");
    const pickList = el("div", { class: "stack voice-pick", style: "gap:4px" });
    // Suche in der ElevenLabs-Bibliothek nach Namen (z. B. Markus, Tony)
    const findInput = el("input", { type: "search", placeholder: "Stimme suchen, z. B. Markus oder Tony", autocomplete: "off" });
    const findList = el("div", { class: "stack voice-pick", style: "gap:4px" });
    const doFind = async () => {
      const q = findInput.value.trim();
      if (q.length < 2) { findList.replaceChildren(); return; }
      findList.replaceChildren(el("small", { class: "muted" }, "Suche …"));
      try {
        const found = await api(`/stimmen/suche?q=${encodeURIComponent(q)}`);
        findList.replaceChildren(...(found.length ? found.map(voiceRow) : [el("small", { class: "muted" }, "Keine Stimme mit diesem Namen gefunden.")]));
      } catch (e) { findList.replaceChildren(el("small", { class: "error" }, e.message)); }
    };
    let findTimer = 0;
    findInput.addEventListener("input", () => { clearTimeout(findTimer); findTimer = setTimeout(doFind, 500); });
    findInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(findTimer); doFind(); } });
    const pickBox = el("div", { class: "stack", style: "gap:6px" }, findInput, findList, pickList, pickInfo);
    let pickAudio = null;
    const playPreview = async (v, btn) => {
      Voice.unlock(); Voice.stop(); if (pickAudio) pickAudio.pause();
      let url = v.preview;
      if (!url) {
        // Standardstimmen: kurze Hörprobe auf Deutsch, so wie sie am Telefon klingt.
        btn.disabled = true; pickInfo.textContent = `Lade ${v.name} …`;
        const blob = await Voice.load(`Ja, hallo! Hier ist ${v.name}. Was darf's denn sein?`, L.tenantId, v.id);
        btn.disabled = false;
        if (!blob) { pickInfo.textContent = `Geht nicht: ${Voice.lastError || "unbekannter Fehler"}`; return; }
        pickInfo.textContent = "▶ zum Anhören, „Nehmen“ zum Übernehmen.";
        url = URL.createObjectURL(blob);
      }
      pickAudio = Voice.player || (Voice.player = new Audio()); pickAudio.playsInline = true; pickAudio.src = url; pickAudio.play().catch(() => {});
    };
    const takeVoice = async (v, btn) => {
      btn.disabled = true; pickInfo.textContent = `Nehme ${v.name} …`;
      try {
        const r = await api("/stimmen/nehmen", { method: "POST", body: { stimme: v.id, owner: v.owner || "", name: v.name, id: L.tenantId } });
        localStorage.setItem("inlay-stimme", r.voice_id); localStorage.setItem("inlay-stimme-name", v.name); showVoiceName(); voiceInput.value = r.voice_id; Voice.cache.clear(); Voice.ersatz = false; Voice.lastError = "";
        // Gleich einmal sprechen lassen: so merken wir, ob das Konto die Stimme wirklich darf.
        const blob = await Voice.load(`Ja, hallo! Hier ist ${v.name}. Was darf's denn sein?`, L.tenantId);
        if (!blob) throw new ApiError(Voice.lastError || "Die Stimme spricht nicht");
        if (Voice.ersatz) {
          pickInfo.textContent = `${v.name} geht mit deinem ElevenLabs-Gratis-Paket nicht, du hörst gerade die Standardstimme. Mit dem Paket Starter (etwa 6 $ im Monat) gehen alle Stimmen hier. Oder nimm eine von „Deine Stimmen“ oder bau dir unten eine eigene, das geht auch gratis.`;
        } else {
          pickInfo.textContent = `Fertig: ${v.name} spricht jetzt im Live-Test. Damit sie auch am Telefon gilt: auf render.com → „Environment“ → ELEVENLABS_VOICE_ID = ${r.voice_id} → „Save Changes“.`;
          pickList.querySelectorAll(".chosen").forEach((x) => x.classList.remove("chosen"));
          btn.closest(".row").classList.add("chosen");
        }
        Voice.stop(); Voice.playBlob(blob, Voice.token);
      } catch (e) { pickInfo.textContent = `Geht nicht: ${e.message}`; }
      btn.disabled = false;
    };
    const voiceRow = (v) => {
      const play = el("button", { class: "btn small ghost", type: "button", title: "Anhören", "aria-label": `${v.name} anhören` }, "▶");
      const take = el("button", { class: "btn small", type: "button" }, "Nehmen");
      play.addEventListener("click", () => playPreview(v, play));
      take.addEventListener("click", () => takeVoice(v, take));
      const tag = v.gratis === false ? el("span", { class: "badge plan", title: "Braucht ein bezahltes ElevenLabs-Paket" }, "Starter") : null;
      return el("div", { class: "row", style: "gap:6px;align-items:center" }, (v.preview || v.standard) ? play : null,
        el("div", { style: "flex:1;min-width:0" }, el("b", {}, v.name, " "), tag, el("div", { class: "muted small" }, v.info || "")), take);
    };
    const loadPicks = async () => {
      try {
        const d = await api("/stimmen/auswahl");
        const women = d.stimmen.filter((v) => v.geschlecht === "female"), men = d.stimmen.filter((v) => v.geschlecht !== "female");
        const std = d.standard || [];
        pickList.replaceChildren(
          ...(d.eigene.length ? [el("div", { class: "muted small" }, "Deine Stimmen"), ...d.eigene.map(voiceRow)] : []),
          ...(std.length ? [el("div", { class: "muted small" }, "Standardstimmen (gehen immer, auch gratis)"), ...std.map(voiceRow)] : []),
          ...(women.length ? [el("div", { class: "muted small" }, "Deutsche Stimmen: Frauen"), ...women.map(voiceRow)] : []),
          ...(men.length ? [el("div", { class: "muted small" }, "Deutsche Stimmen: Männer"), ...men.map(voiceRow)] : []));
        pickInfo.textContent = d.gratis
          ? "▶ zum Anhören, „Nehmen“ zum Übernehmen. Im Gratis-Paket gehen manche Stimmen nicht, das siehst du gleich beim Nehmen. Mit Starter (etwa 6 $ im Monat) gehen alle."
          : "▶ zum Anhören, „Nehmen“ zum Übernehmen.";
        if (d.hinweis) pickInfo.textContent += ` ${d.hinweis}`;
      } catch (e) { pickInfo.textContent = `Stimmen laden geht nicht: ${e.message}`; }
    };
    if (!state.me || state.me.stimme_bereit !== false) loadPicks(); else pickInfo.textContent = "Erst ELEVENLABS_API_KEY bei Render eintragen.";

    // Eigene Stimme bauen: ElevenLabs erzeugt drei neue deutsche Stimmen, du nimmst eine.
    const presets = [["giulia", "Giulia, freundlich, Anfang 30"], ["marco", "Marco, locker, Mitte 40"], ["lena", "Lena, ruhig, Empfang"], ["jonas", "Jonas, jung, gut gelaunt"], ["eigene", "Eigene Beschreibung …"]];
    const presetSel = el("select", {}, ...presets.map(([v, t]) => el("option", { value: v }, t)));
    const descInput = el("textarea", { rows: 2, placeholder: "Wie soll sie klingen? Zum Beispiel: Frau, Mitte 20, aus dem Ruhrpott, herzlich und schnell", style: "display:none" });
    const buildBtn = el("button", { class: "btn small primary", type: "button" }, "3 Stimmen erzeugen");
    const buildInfo = el("small", { class: "muted" }, "Klingt wie ein echter Mensch am Telefon, mit deutscher Muttersprache. Kostet ein paar hundert Zeichen von deinem ElevenLabs-Guthaben.");
    const buildList = el("div", { class: "stack", style: "gap:6px" });
    const buildBox = el("div", { class: "stack", style: "gap:6px" }, presetSel, descInput, buildBtn, buildList, buildInfo);
    presetSel.addEventListener("change", () => { descInput.style.display = presetSel.value === "eigene" ? "" : "none"; });
    let buildAudio = null;
    buildBtn.addEventListener("click", async () => {
      const custom = presetSel.value === "eigene";
      if (custom && descInput.value.trim().length < 20) { buildInfo.textContent = "Beschreib die Stimme bitte etwas genauer (mindestens 20 Zeichen)."; return; }
      Voice.unlock();
      buildBtn.disabled = true; buildList.replaceChildren(); buildInfo.textContent = "ElevenLabs baut drei Stimmen, das dauert etwa 20 Sekunden …";
      try {
        const d = await api("/stimme/entwerfen", { method: "POST", body: { vorlage: custom ? "" : presetSel.value, beschreibung: custom ? descInput.value : "" } });
        if (!d.stimmen.length) throw new ApiError("ElevenLabs hat keine Stimme geliefert. Bitte nochmal.");
        d.stimmen.forEach((s, i) => {
          const play = el("button", { class: "btn small", type: "button" }, icon("mic"), `Stimme ${i + 1} anhören`);
          const take = el("button", { class: "btn small primary", type: "button" }, "Diese nehmen");
          play.addEventListener("click", () => {
            if (buildAudio) buildAudio.pause();
            buildAudio = Voice.player || (Voice.player = new Audio()); buildAudio.playsInline = true; buildAudio.src = s.audio; buildAudio.play().catch(() => {});
          });
          take.addEventListener("click", async () => {
            take.disabled = true; buildInfo.textContent = "Speichere die Stimme in deinem ElevenLabs-Konto …";
            try {
              const r = await api("/stimme/speichern", { method: "POST", body: { stimme: s.id, vorlage: custom ? "" : presetSel.value, beschreibung: custom ? descInput.value : "", name: custom ? "Eigene" : "", id: L.tenantId } });
              localStorage.setItem("inlay-stimme", r.voice_id); localStorage.setItem("inlay-stimme-name", custom ? "eigene" : presetSel.selectedOptions[0].textContent.split(",")[0]); showVoiceName(); voiceInput.value = r.voice_id; Voice.cache.clear(); Voice.ersatz = false;
              buildList.replaceChildren();
              const copy = el("button", { class: "btn small", type: "button" }, "Voice-ID kopieren");
              copy.addEventListener("click", () => { navigator.clipboard && navigator.clipboard.writeText(r.voice_id).then(() => { copy.textContent = "Kopiert"; }).catch(() => {}); });
              buildList.append(el("div", { class: "row" }, el("code", {}, r.voice_id), copy));
              buildInfo.textContent = "Fertig. Der Live-Test spricht jetzt mit dieser Stimme. Damit sie auch am Telefon und nach einem Neustart gilt: auf render.com → dein Dienst → „Environment“ → ELEVENLABS_VOICE_ID durch diese ID ersetzen → „Save Changes“.";
            } catch (e) { take.disabled = false; buildInfo.textContent = `Geht nicht: ${e.message}`; }
          });
          buildList.append(el("div", { class: "row" }, play, take));
        });
        buildInfo.textContent = "Hör dir alle drei an und nimm die beste. Gefällt dir keine, einfach nochmal erzeugen.";
      } catch (e) { buildInfo.textContent = `Geht nicht: ${e.message}`; }
      buildBtn.disabled = false;
    });

    voiceReset.addEventListener("click", () => { voiceInput.value = ""; localStorage.removeItem("inlay-stimme"); localStorage.removeItem("inlay-stimme-name"); showVoiceName(); Voice.cache.clear(); Voice.ersatz = false; voiceInfo.textContent = "Leer = die Stimme aus Render (ELEVENLABS_VOICE_ID)."; });
    const fold = (title, ...kids) => el("details", { class: "fold" }, el("summary", {}, title), el("div", { class: "stack", style: "gap:8px" }, ...kids));
    const betriebPane = el("div", { class: "pane pane-betrieb stack", style: "gap:10px" },
      el("div", { class: "h" }, "Wer geht ran?"),
      el("label", { class: "field" }, el("span", {}, "Vorhandener Betrieb"), pick),
      exampleBtn,
      fold("Eigenes Unternehmen beschreiben",
        el("label", { class: "field" }, desc,
          el("small", {}, "Name, Branche, Zeiten, Preise und was der Agent tun soll. Claude baut daraus den Agenten.")),
        draftBtn),
      draftInfo);
    const checkPane = el("div", { class: "pane pane-betrieb stack", style: "gap:10px" },
      el("div", { class: "h" }, "Verbindung"), checkBox, checkBtn);
    const voicePane = el("div", { class: "pane pane-stimme stack", style: "gap:10px" },
      el("div", { class: "h" }, "Stimme wählen"), pickBox,
      fold("Eigene Stimme bauen", buildBox),
      fold("Voice-ID von Hand eingeben", voiceBox));
    const left = el("aside", { class: "live-left" }, betriebPane, voicePane, checkPane);

    // --- Mitte: Anruf
    const orb = el("div", { class: "orb idle" }, el("i"), el("i"), el("i"), el("b"));
    const who = el("div", { class: "call-who" }, "Kein Betrieb gewählt");
    const stat = el("div", { class: "call-status" }, "Bereit");
    const clock = el("div", { class: "call-clock" }, "00:00");
    const callBtn = el("button", { class: "call-btn start", type: "button", "aria-label": "Anrufen" }, icon("phone"));
    const micBtn = el("button", { class: "mic-btn", type: "button", "aria-label": "Sprechen", disabled: true }, icon("mic"));
    const handsFree = el("input", { type: "checkbox", checked: true });
    // Am Handy ohne Kopfhörer hört das Mikrofon den Lautsprecher: dort Reinreden erst nach Einschalten.
    // Reinreden ist überall an: das Echo des eigenen Lautsprechers wird herausgerechnet.
    const savedBarge = localStorage.getItem("inlay-reinreden3");
    const barge = el("input", { type: "checkbox", checked: savedBarge ? savedBarge === "1" : true });
    barge.addEventListener("change", () => localStorage.setItem("inlay-reinreden3", barge.checked ? "1" : "0"));
    // Telefonklang: klingt wie ein echter Anruf (Telefonleitung, leiser Raum) statt Tonstudio.
    const phoneSound = el("input", { type: "checkbox", checked: localStorage.getItem("inlay-klang") !== "studio" });
    phoneSound.addEventListener("change", () => { localStorage.setItem("inlay-klang", phoneSound.checked ? "telefon" : "studio"); Voice.cache.clear(); });
    const partial = el("div", { class: "partial" });
    const log = el("div", { class: "live-log" });
    const input = el("input", { placeholder: "Oder hier als Anrufer tippen und Enter…", disabled: true });
    // Schnelltest: typische Sätze mit einem Tipp, auch ein Ablenkungsversuch
    const quick = el("div", { class: "quick", title: "Schnelltest: tippt den Satz als Anrufer" });
    const drawQuick = (first) => {
      const lines = [first ? `Einmal ${first} zum Abholen, bitte.` : "Ich würde gern was bestellen.", "Habt ihr heute Abend noch einen Tisch für vier?", "Wie lange habt ihr heute auf?", "Wie wird eigentlich das Wetter morgen?"];
      quick.replaceChildren(...lines.map((t) => el("button", { type: "button", class: "chip", onclick: () => { if (!L.active) { toast("Erst anrufen (grüner Hörer)."); return; } say(t); } }, t)));
    };
    drawQuick("");
    const hint = el("div", { class: "kbd-hint" }, el("kbd", {}, "Leertaste"), " sprechen oder unterbrechen · ", el("kbd", {}, "Enter"), " senden");
    const voiceChip = el("button", { class: "voice-chip", type: "button", title: "Stimme ändern" }, icon("mic"), el("span", {}, ""), el("small", {}, "ändern"));
    const showVoiceName = () => { voiceChip.children[1].textContent = `Stimme: ${localStorage.getItem("inlay-stimme") ? (localStorage.getItem("inlay-stimme-name") || "eigene") : "aus Render"}`; };
    showVoiceName();
    const center = el("section", { class: "live-center pane pane-anruf" },
      el("div", { class: "stage" }, orb, el("div", { class: "call-info" }, who, el("div", { class: "row call-meta" }, stat, el("span", { class: "muted" }, "·"), clock), voiceChip),
        el("div", { class: "controls" }, micBtn, callBtn),
        el("div", { class: "call-opts" },
          el("label", { class: "check small-check", title: "Nach jeder Antwort automatisch zuhören" }, handsFree, "Freisprechen"),
          el("label", { class: "check small-check", title: "Wenn du redest, während der Agent spricht oder überlegt, hört er sofort auf und hört dir zu." }, barge, "Reinreden erlaubt"),
          el("label", { class: "check small-check", title: "Klingt wie ein echter Anruf: Telefonleitung und ganz leiser Raum, statt Tonstudio" }, phoneSound, "Telefonklang")), partial),
      log, hint,
      quick,
      el("div", { class: "live-input" }, input, el("button", { class: "btn", type: "button", onclick: () => sendTyped() }, "Senden")));

    // --- rechte Spalte: was der Agent erfasst + Speisekarte
    const cartBox = el("div", { class: "cart" });
    const reqBox = el("div", { class: "stack", style: "gap:8px" });
    const menuBox = el("div", { class: "menu" });
    const right = el("aside", { class: "live-right pane pane-erfasst" },
      el("div", { class: "h" }, "Was der Agent erfasst"), cartBox, reqBox,
      el("div", { class: "h", style: "margin-top:14px" }, "Speisekarte / Preisliste"), menuBox);

    // Am Handy: Reiter statt drei Spalten, damit nichts unten versteckt ist.
    const paneDefs = [["anruf", "Anruf"], ["stimme", "Stimme"], ["betrieb", "Betrieb"], ["erfasst", "Erfasst"]];
    const live = el("div", { class: "livetest", "data-pane": "anruf" });
    const paneTabs = el("div", { class: "live-tabs", role: "tablist" }, ...paneDefs.map(([k, t]) => {
      const b = el("button", { class: `live-tab${k === "anruf" ? " on" : ""}`, type: "button", role: "tab", "data-k": k }, t);
      b.addEventListener("click", () => showPane(k));
      return b;
    }));
    function showPane(k) {
      live.dataset.pane = k;
      paneTabs.querySelectorAll(".live-tab").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
    }
    voiceChip.addEventListener("click", () => {
      if (getComputedStyle(paneTabs).display !== "none") { showPane("stimme"); return; }
      voicePane.scrollIntoView({ behavior: "smooth", block: "start" }); voicePane.classList.add("flash"); setTimeout(() => voicePane.classList.remove("flash"), 1200);
    });
    live.append(paneTabs, left, center, right);
    body.append(live);

    // --- Hilfen
    const setOrb = (s, text) => { orb.className = `orb ${s}`; stat.textContent = text; };
    const bubble = (role, text) => { const b = el("div", { class: `msg ${role === "anrufer" ? "me" : "agent"}` }, text); log.append(b); log.scrollTop = log.scrollHeight; return b; };
    const note = (text, bad) => { log.append(el("div", { class: `live-note ${bad ? "bad" : ""}` }, text)); log.scrollTop = log.scrollHeight; };
    const current = () => L.draft ? { entwurf: L.draft } : { id: L.tenantId };

    function drawCart() {
      cartBox.replaceChildren();
      const c = L.cart;
      if (!c || !c.positionen.length) { cartBox.append(el("div", { class: "empty small" }, "Noch keine Bestellung. Bestell etwas, dann erscheint sie hier live.")); }
      else {
        cartBox.append(el("div", { class: "row" }, el("b", {}, "Bestellung"), el("span", { class: "spacer" }), el("span", { class: "badge" }, c.lieferart === "lieferung" ? "Lieferung" : c.lieferart === "abholung" ? "Abholung" : "offen"), c.uhrzeit ? el("span", { class: "badge" }, c.uhrzeit) : null),
          ...c.positionen.map((p) => el("div", { class: "cart-row pop-in" }, el("span", { class: "qty" }, `${p.menge}×`), el("div", {}, el("div", {}, p.name), p.hinweis ? el("small", { class: "muted" }, p.hinweis) : null), el("span", { class: "num" }, p.einzelpreis ? euro(p.menge * p.einzelpreis) : ""))),
          el("div", { class: "cart-sum" }, el("span", {}, "Summe"), el("b", {}, euro(c.summe))));
      }
    }
    function drawRequests() {
      reqBox.replaceChildren(...L.requests.map((r) => el("div", { class: "req pop-in" },
        el("div", { class: "row" }, el("span", { class: "badge ok" }, r.typ || r.art), el("b", {}, r.name || "")),
        r.telefon ? el("div", { class: "muted" }, r.telefon) : null, el("div", {}, r.beschreibung || r.text || ""),
        ...Object.entries(r.details || {}).map(([k, v]) => el("div", { class: "muted" }, `${k}: ${v}`)))));
    }
    function drawMenu(text) {
      const cats = parseMenu(text);
      drawQuick(cats.length ? cats[0].items[0].name : "");
      if (!cats.length) { menuBox.replaceChildren(el("div", { class: "empty small" }, "Keine Speisekarte hinterlegt. Leg die Beispiel-Pizzeria an oder beschreib links ein Unternehmen mit Preisen.")); return; }
      menuBox.replaceChildren(...cats.map((c) => el("details", { open: c === cats[0] },
        el("summary", {}, c.name, el("span", { class: "muted" }, ` ${c.items.length}`)),
        ...c.items.map((it) => el("button", { type: "button", class: "menu-item", title: "Als Anrufer bestellen", onclick: () => { if (!L.active) startCall(); else say(`Ich hätte gern eine ${it.name}.`); } },
          el("div", {}, el("b", {}, it.name), it.info ? el("small", {}, it.info) : null), el("span", { class: "price" }, euro(it.preis)))))));
    }
    async function loadTenant() {
      L.cart = null; L.requests = []; L.verlauf = []; log.replaceChildren(); drawCart(); drawRequests();
      if (L.draft) { L.tenant = L.draft; who.textContent = L.draft.name; drawMenu(L.draft.wissen || ""); win.setTitle(`Live-Test: ${L.draft.name}`); prefetchGreeting(); return; }
      if (!L.tenantId) { who.textContent = "Kein Betrieb gewählt"; drawMenu(""); return; }
      try {
        const d = await api(`/betriebe/${encodeURIComponent(L.tenantId)}`);
        L.tenant = d.daten; who.textContent = d.daten.name; drawMenu(d.wissen_gesamt || d.wissen || "");
        win.setTitle(`Live-Test: ${d.daten.name}`); prefetchGreeting();
      } catch (err) { note(err.message, true); }
    }
    // Die Begrüßung schon vorher laden, dann klingt sie sofort nach dem Klingeln.
    function prefetchGreeting() { if (L.tenant && L.tenant.begruessung) splitSentences(L.tenant.begruessung).forEach((x) => Voice.prefetch(x, L.tenantId)); }
    function fillPick() {
      pick.replaceChildren(el("option", { value: "" }, "Betrieb wählen…"), ...state.tenants.map((t) => el("option", { value: t.id }, t.name)));
      if (L.draft) pick.append(el("option", { value: "__entwurf" }, `Entwurf: ${L.draft.name}`));
      pick.value = L.draft ? "__entwurf" : L.tenantId;
      exampleBtn.hidden = state.tenants.some((t) => t.id === "pizzeria-roma");
    }
    pick.addEventListener("change", () => { endCall(true); if (pick.value !== "__entwurf") { L.draft = null; L.tenantId = pick.value; } fillPick(); loadTenant(); });

    exampleBtn.addEventListener("click", async () => {
      exampleBtn.disabled = true;
      try { const r = await api("/beispiel", { method: "POST" }); state.tenants = await api("/betriebe"); L.draft = null; L.tenantId = r.id; fillPick(); await loadTenant(); WM.refreshAll(); toast("Pizzeria Roma ist da. Drück auf den grünen Hörer.", "ok"); }
      catch (err) { toast(err.message, "bad"); } finally { exampleBtn.disabled = false; }
    });
    draftBtn.addEventListener("click", async () => {
      draftBtn.disabled = true; draftInfo.replaceChildren(el("div", { class: "typing" }, el("i"), el("i"), el("i")), el("small", { class: "muted" }, "Claude baut den Agenten…"));
      try {
        const { daten } = await withTimeout(api("/entwurf", { method: "POST", body: { beschreibung: desc.value } }), 120000,
          "Claude hat nach zwei Minuten keinen Entwurf geliefert. Bitte nochmal versuchen.");
        endCall(true); L.draft = daten; fillPick(); await loadTenant();
        const saveBtn = el("button", { class: "btn small", type: "button", onclick: async () => {
          saveBtn.disabled = true;
          try { const r = await api("/entwurf/speichern", { method: "POST", body: { daten: L.draft } }); toast(`Als Kunde gespeichert: ${r.id}`, "ok"); if (r.hinweis) toast(r.hinweis); state.tenants = await api("/betriebe"); L.draft = null; L.tenantId = r.id; fillPick(); loadTenant(); WM.refreshAll(); draftInfo.replaceChildren(); }
          catch (err) { toast(err.message, "bad"); saveBtn.disabled = false; }
        } }, "Als Kunden speichern");
        draftInfo.replaceChildren(el("div", { class: "card stack", style: "gap:6px;padding:12px" },
          el("b", {}, daten.name), el("small", { class: "muted" }, `${(daten.faq || []).length} Fragen · ${(daten.leistungen || []).length} Leistungen · ${(daten.regeln || []).length} Regeln`),
          el("small", {}, daten.begruessung), el("div", { class: "row" }, saveBtn, el("button", { class: "btn small ghost", type: "button", onclick: () => askClaude(`Hier ist ein Agent-Entwurf als JSON. Prüf ihn und schlag Verbesserungen vor:\n${JSON.stringify(L.draft).slice(0, 6000)}`) }, "Von Claude prüfen lassen"))));
        toast("Agent ist fertig. Ruf ihn an!", "ok");
      } catch (err) { draftInfo.replaceChildren(el("p", { class: "error" }, err.message)); }
      finally { draftBtn.disabled = false; }
    });

    // --- Anruf
    async function startCall() {
      if (!L.tenant) { toast("Erst links einen Betrieb wählen oder beschreiben.", "bad"); return; }
      L.active = true; L.voiceWarned = false; L.verlauf = []; L.cart = null; L.requests = []; L.stats = { turns: 0, ms: 0, unterbrochen: 0 }; drawCart(); drawRequests();
      log.replaceChildren(); callBtn.className = "call-btn end"; callBtn.setAttribute("aria-label", "Auflegen");
      micBtn.disabled = false; input.disabled = false; win.setBusy(true);
      L.startedAt = Date.now(); clearInterval(L.timer);
      L.timer = setInterval(() => { const s = Math.floor((Date.now() - L.startedAt) / 1000); clock.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }, 500);
      setOrb("ringing", "Klingelt…");
      // Mikrofon gleich mit freigeben lassen, dann klappt Reinreden ab dem ersten Satz.
      if (Voice.modeNow === "aufnahme" || (barge.checked && Voice.modeNow === "live")) Mic.open().catch(() => {});
      await new Promise((r) => setTimeout(r, 700));
      if (!L.active) return;
      const t = newTurn(); t.greeting = true;
      t.bubble = agentBubble(); t.bubble.txt.textContent = L.tenant.begruessung;
      splitSentences(L.tenant.begruessung).forEach((x) => t.q.push(x));
      t.q.close();
      await t.q.done; t.stopWatch();
      if (L.turn !== t) return;
      L.turn = null;
      afterSpeak();
    }
    function endCall(silent) {
      if (!L.active) return;
      L.active = false; if (L.turn) { L.turn.abort.abort(); L.turn.stopWatch(); L.turn = null; }
      Voice.stop(); stopListening(false); clearInterval(L.timer); Mic.close(); L.busy = false;
      callBtn.className = "call-btn start"; callBtn.setAttribute("aria-label", "Anrufen");
      micBtn.disabled = true; input.disabled = true; win.setBusy(false); partial.textContent = "";
      setOrb("idle", "Aufgelegt");
      if (!silent) {
        const secs = Math.round((Date.now() - L.startedAt) / 1000);
        const sum = el("div", { class: "call-sum pop-in" },
          el("div", { class: "row" }, el("b", {}, "Gespräch beendet"), el("span", { class: "spacer" }), el("span", { class: "badge" }, `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")} Min`)),
          el("div", { class: "sum-grid" },
            el("div", {}, el("b", {}, String(L.stats.turns)), el("small", {}, "Antworten")),
            el("div", {}, el("b", {}, L.stats.turns ? `${(L.stats.ms / L.stats.turns / 1000).toFixed(1).replace(".", ",")} s` : "–"), el("small", {}, "Ø bis zum ersten Wort")),
            el("div", {}, el("b", {}, String(L.requests.length)), el("small", {}, "Anliegen erfasst")),
            el("div", {}, el("b", {}, L.cart && L.cart.summe ? euro(L.cart.summe) : "–"), el("small", {}, "Bestellwert"))),
          el("div", { class: "row", style: "gap:8px;flex-wrap:wrap" },
            el("button", { class: "btn small primary", type: "button", onclick: () => askClaude(`Bewerte diesen Testanruf mit dem Telefonagenten von ${L.tenant ? L.tenant.name : "dem Betrieb"}. Prüf: höflich, kurz, beim Thema geblieben, nichts erfunden, nichts doppelt gefragt, Bestellung oder Anliegen richtig erfasst. Nenn die 3 wichtigsten Verbesserungen und schlag konkrete Änderungen an Begrüßung, Ton, FAQ oder Regeln vor.\n\n${transcript()}`) }, icon("spark"), "Von Claude bewerten lassen"),
            el("button", { class: "btn small", type: "button", onclick: () => { navigator.clipboard && navigator.clipboard.writeText(transcript()).then(() => toast("Gespräch kopiert", "ok")).catch(() => toast("Kopieren ging nicht", "bad")); } }, "Gespräch kopieren")),
          el("small", { class: "muted" }, "So bekommt der Betrieb die Zusammenfassung per E-Mail oder Webhook: rechts die erfassten Anliegen."));
        log.append(sum); log.scrollTop = log.scrollHeight;
      }
    }
    function transcript() {
      return [...log.querySelectorAll(".msg")].map((m) => `${m.classList.contains("me") ? "Anrufer" : "Agent"}: ${(m.querySelector(".txt") || m).textContent.replace(/\d+,\d s$/, "").replace(/unterbrochen$/, " [unterbrochen]").trim()}`).join("\n");
    }
    function afterSpeak() {
      if (!L.active) return;
      setOrb("waiting", "Du bist dran");
      if (handsFree.checked && Voice.modeNow && L.autoOk) startListening(true);
    }
    callBtn.addEventListener("click", () => { if (L.active) endCall(); else { Voice.unlock(); L.autoOk = true; startCall(); } });
    // Ohne Mikrofon im Browser: Textfeld öffnen, das Handy-Tastatur-Mikrofon geht immer.
    function typeHint() {
      input.focus();
      note(Voice.isTouch ? "Tipp auf das Mikrofon-Symbol deiner Handy-Tastatur und sprich. Dann auf Senden." : "Dieser Browser kann nicht zuhören. Nimm Chrome oder Edge, oder tippe unten.");
    }

    // --- Ein Redebeitrag des Agenten: Sätze kommen gestreamt und werden sofort gesprochen.
    function agentBubble() {
      const text = el("span", { class: "txt" });
      const b = el("div", { class: "msg agent" }, text);
      log.append(b); log.scrollTop = log.scrollHeight;
      return Object.assign(b, { txt: text });
    }
    function newTurn() {
      const t = { q: Voice.queue(L.tenantId), abort: new AbortController(), stopWatch: () => {}, bubble: null, speaking: false, greeting: false };
      L.turn = t;
      t.q.onError = (msg) => { if (L.voiceWarned) return; L.voiceWarned = true; note(`Stimme: ${msg} Ich nehme so lange die Browser-Stimme.`, true); };
      t.q.onStart = () => {
        if (Voice.ersatz && !L.ersatzWarned) { L.ersatzWarned = true; note("Deine eigene ElevenLabs-Stimme geht gerade nicht, deshalb spricht die Standardstimme. Warum, steht links unter „Verbindung“."); }
        if (L.turn !== t || t.speaking) return;
        t.speaking = true;
        t.stopWatch();
        setOrb("speaking", barge.checked && Voice.modeNow && Voice.modeNow !== "diktat" ? "Agent spricht · einfach reinreden" : "Agent spricht · zum Unterbrechen tippen");
        t.stopWatch = watchBargeIn(t);
      };
      return t;
    }
    // Reinreden erkennen: Mikrofon-Pegel, solange der Agent spricht. Der Pegel des eigenen
    // Echos am Anfang dient als Messlatte, damit der Agent sich nicht selbst unterbricht.
    function watchBargeIn(t) {
      if (!barge.checked || !Voice.modeNow || Voice.modeNow === "diktat") return () => {};
      let stopped = false, timer = 0, loud = 0, echo = 0, prev = 0;
      const t0 = performance.now();
      const need = Voice.isTouch ? 450 : 320;
      Mic.open().then(() => {
        if (stopped || L.turn !== t) return;
        prev = performance.now();
        timer = setInterval(() => {
          const now = performance.now(), dt = now - prev; prev = now;
          const lv = Mic.level();
          // Wie laut ist das eigene Echo gerade? Gleitender Mittelwert, nur aus ruhigen Momenten.
          if (now - t0 < 500) { echo = Math.max(echo, Math.min(lv, 0.1)); return; }
          const thr = Math.max(Voice.isTouch ? 0.07 : 0.045, echo * 2.4);
          if (lv > thr) loud += dt; else { loud = Math.max(0, loud - dt); echo = echo * 0.97 + Math.min(lv, 0.1) * 0.03; }
          if (loud >= need) { stop(); interrupt(true); }
        }, 40);
      }).catch(() => {});
      const stop = () => { stopped = true; clearInterval(timer); };
      return stop;
    }
    // Anrufer redet weiter, während der Agent noch überlegt: Antwort verwerfen, weiter
    // zuhören und danach alles zusammen neu beantworten. So fällt der Agent niemandem ins Wort.
    function watchResume(t, text, mine) {
      if (!barge.checked || !Voice.modeNow || Voice.modeNow === "diktat") return () => {};
      let stopped = false, timer = 0, loud = 0, floor = 0, prev = 0;
      const t0 = performance.now();
      Mic.open().then(() => {
        if (stopped || L.turn !== t) return;
        prev = performance.now();
        timer = setInterval(() => {
          const now = performance.now(), dt = now - prev; prev = now;
          if (L.turn !== t || t.speaking) { stop(); return; }
          const lv = Mic.level();
          if (now - t0 < 250) { floor = Math.max(floor, Math.min(lv, 0.05)); return; }
          const thr = Math.max(Voice.isTouch ? 0.05 : 0.035, floor * 3);
          if (lv > thr) loud += dt; else { loud = Math.max(0, loud - dt / 2); floor = floor * 0.95 + Math.min(lv, 0.05) * 0.05; }
          if (loud >= 300) {
            stop();
            L.turn = null; t.abort.abort(); t.q.cancel(); L.busy = false;
            log.querySelectorAll(".typing").forEach((x) => x.remove());
            if (t.bubble) t.bubble.remove();
            if (mine) mine.remove();
            const last = L.verlauf[L.verlauf.length - 1];
            if (last && last.rolle === "anrufer" && last.text === text) L.verlauf.pop();
            L.carry = text;
            if (L.active) { L.autoOk = true; startListening(true); }
          }
        }, 40);
      }).catch(() => {});
      const stop = () => { stopped = true; clearInterval(timer); };
      return stop;
    }
    // Anrufer unterbricht: sofort still sein, merken, was schon gesagt war, und zuhören.
    function interrupt(listen) {
      const t = L.turn;
      if (!t) return false;
      L.turn = null; t.abort.abort(); t.stopWatch(); t.q.cancel();
      L.busy = false;
      const heard = t.q.spoken.join(" ").trim();
      if (heard && t.greeting) { /* Begrüßung kennt der Agent schon */ }
      else if (heard) {
        L.verlauf.push({ rolle: "agent", text: heard, unterbrochen: true });
        if (t.bubble) { t.bubble.txt.textContent = heard; t.bubble.classList.add("cut"); t.bubble.append(el("span", { class: "cut-tag" }, "unterbrochen")); }
        L.stats.unterbrochen++;
      } else if (t.bubble) t.bubble.remove();
      log.querySelectorAll(".typing").forEach((x) => x.remove());
      if (listen && L.active && Voice.modeNow) { L.autoOk = true; startListening(true); }
      else if (L.active) setOrb("waiting", "Du bist dran");
      return true;
    }

    // Wann ist der Anrufer fertig? Endet der Satz offen ("und", "äh", "eine"), länger warten.
    function endDelay(text) {
      const t = String(text || "").trim().toLowerCase();
      if (!t) return 1200;
      const last = t.split(/\s+/).pop().replace(/[.,!?…"]+$/, "");
      if (/[.!?]$/.test(t)) return 450;
      if (/^(ja|nein|genau|danke|dankeschön|bitte|tschüss|ciao|okay|ok|richtig|stimmt|passt|gern|gerne|super|perfekt|prima|klar)$/.test(last)) return 500;
      if (/^(und|oder|aber|also|äh|ähm|öhm|hm|ehm|mit|ohne|dann|noch|ein|eine|einen|einem|der|die|das|den|dem|des|für|zum|zur|zu|bei|von|vom|weil|dass|wenn|ich|wir|so|mal|auf|in|im|am|um|wie|was|halt|irgendwie)$/.test(last)) return 1700;
      return 800;
    }
    function startListening(auto) {
      if (!L.active || L.listening || L.busy) return;
      if (L.turn) interrupt(false);
      Voice.stop(); L.heard = L.carry || ""; L.carry = ""; L.part = "";
      if (L.heard) partial.textContent = L.heard;
      // Android: Spracherkennung und offenes Mikrofon vertragen sich nicht immer
      if (Voice.modeNow === "live" && Voice.isTouch) Mic.close();
      setOrb("listening", "Hört zu…"); micBtn.classList.add("on");
      const schedule = (ms) => { clearTimeout(L.sendTimer); L.sendTimer = setTimeout(() => { if (L.part) { L.heard = (L.heard + " " + L.part).trim(); L.part = ""; } stopListening(true); }, ms); };
      L.listening = Voice.listen({
        silenceMs: 700,
        onPartial: (t) => {
          if (Voice.modeNow !== "live") { partial.textContent = t; return; }
          L.part = t; partial.textContent = (L.heard + " " + t).trim();
          // Falls der Browser keinen fertigen Satz meldet: nach einer Pause trotzdem senden.
          schedule(endDelay(partial.textContent) + 700);
        },
        onFinal: (t) => { L.part = ""; L.heard = (L.heard + " " + t).trim(); partial.textContent = L.heard; if (Voice.modeNow === "aufnahme") stopListening(true); else schedule(endDelay(L.heard)); },
        onEnd: () => { const had = L.listening; L.listening = null; micBtn.classList.remove("on"); clearTimeout(L.sendTimer); if (had && L.heard && L.active && !L.busy) { const t = L.heard; L.heard = ""; partial.textContent = ""; say(t); } else if (L.active && !L.busy && !L.turn) { partial.textContent = ""; setOrb("waiting", "Du bist dran"); } },
        onError: (m) => { L.autoOk = false; Voice.mode().then((x) => { Voice.modeNow = x; }); note(auto && !/erlaubt/.test(m) ? "Zum Sprechen aufs Mikrofon tippen, oder unten tippen." : m, !auto); },
      });
    }
    function stopListening(send) {
      clearTimeout(L.sendTimer);
      if (!L.listening) return;
      if (!send) L.heard = "";
      L.listening.stop();
    }
    micBtn.addEventListener("click", async () => {
      if (L.turn) { interrupt(false); }
      else if (L.listening) { stopListening(true); return; }
      L.autoOk = true;
      // nichts abwarten: das Mikrofon darf nur direkt aus dem Antippen starten
      if (Voice.modeNow === undefined) Voice.modeNow = await Voice.mode();
      if (!Voice.modeNow) { typeHint(); return; }
      startListening();
    });
    // Auf den Kreis tippen = Agent unterbrechen (oder anrufen)
    orb.addEventListener("click", () => { if (!L.active) { Voice.unlock(); L.autoOk = true; startCall(); } else if (L.turn) micBtn.click(); });
    function sendTyped() { const t = input.value.trim(); if (!t || !L.active) { if (!L.active) toast("Erst anrufen (grüner Hörer)."); return; } input.value = ""; say(t); }
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); sendTyped(); } });
    // Leertaste = Mikrofon an/aus bzw. unterbrechen, wenn das Fenster vorne ist und kein Textfeld aktiv ist
    const onKey = (e) => {
      if (e.code !== "Space" || state.focused !== win || /INPUT|TEXTAREA|SELECT|BUTTON/.test(document.activeElement.tagName)) return;
      e.preventDefault();
      if (!L.active) { Voice.unlock(); L.autoOk = true; startCall(); } else micBtn.click();
    };
    document.addEventListener("keydown", onKey);

    function handleEvent(ev) {
      if (ev.art === "warenkorb") { L.cart = ev; drawCart(); }
      else if (ev.art === "anliegen") { L.requests.push(ev); drawRequests(); }
      else if (ev.art === "weiterleitung") note(`Würde jetzt an ${ev.nummer} weiterleiten.`);
    }

    async function say(text) {
      if (!L.active) return;
      if (L.turn) interrupt(false);
      if (L.busy) return;
      stopListening(false);
      L.busy = true; const mine = bubble("anrufer", text); L.verlauf.push({ rolle: "anrufer", text });
      setOrb("thinking", "Agent denkt…");
      const dots = el("div", { class: "typing" }, el("i"), el("i"), el("i"));
      log.append(dots); log.scrollTop = log.scrollHeight;
      const t = newTurn();
      t.stopWatch = watchResume(t, text, mine);
      const t0 = performance.now();
      let first = 0, result;
      try {
        result = await withTimeout(streamTurn({ ...current(), verlauf: L.verlauf }, (ev) => {
          if (L.turn !== t) return;
          if (ev.typ === "satz") {
            if (!t.bubble) {
              dots.remove(); first = performance.now() - t0;
              t.bubble = agentBubble();
              t.bubble.append(el("span", { class: "lat", title: "So schnell kam das erste Wort" }, `${(first / 1000).toFixed(1).replace(".", ",")} s`));
            }
            t.bubble.txt.textContent = (t.bubble.txt.textContent + " " + ev.text).trim(); log.scrollTop = log.scrollHeight;
            t.q.push(ev.text);
          } else if (ev.typ === "ereignis") handleEvent(ev.ereignis);
          else if (ev.typ === "fehler") throw new Error(ev.text);
        }, t.abort.signal), 60000, "Der Agent hat nach 60 Sekunden nicht geantwortet. Bitte nochmal sagen.");
      } catch (err) {
        if (L.turn !== t) return; // unterbrochen
        dots.remove(); L.turn = null; t.q.cancel(); t.abort.abort(); L.busy = false;
        if (!t.bubble) L.verlauf.pop();
        note(err.message, true); if (L.active) setOrb("waiting", "Du bist dran");
        return;
      }
      if (L.turn !== t) return;
      dots.remove(); t.q.close(); L.busy = false;
      if (!t.bubble && result.antwort) { t.bubble = agentBubble(); t.bubble.txt.textContent = result.antwort; splitSentences(result.antwort).forEach((x) => t.q.push(x)); }
      L.stats.turns++; L.stats.ms += first || (performance.now() - t0);
      if (!t.speaking) setOrb("speaking", "Agent spricht");
      await t.q.done; t.stopWatch();
      if (L.turn !== t) return;
      L.turn = null;
      L.verlauf.push({ rolle: "agent", text: result.roh || result.antwort });
      if (result.beendet) endCall(); else afterSpeak();
    }

    // Start
    if (!sessionStorage.getItem("inlay-check")) runCheck();
    else { try { const r = JSON.parse(sessionStorage.getItem("inlay-check")); if (!(r.claude.ok && r.stimme.ok && !r.stimme.warn)) runCheck(); } catch { /* egal */ } }
    ensureTenants().then(async () => {
      if (!L.tenantId) L.tenantId = (state.tenants.find((t) => t.id === "pizzeria-roma") || state.tenants[0] || {}).id || "";
      fillPick(); await loadTenant();
      Voice.modeNow = await Voice.mode();
      micBtn.title = { diktat: "Sprechen", live: "Sprechen (Spracherkennung des Browsers)", aufnahme: "Sprechen (Aufnahme, wird auf dem Server erkannt)" }[Voice.modeNow] || "Hier bitte tippen";
      if (!Voice.modeNow) micBtn.classList.add("kbd-mode");
    });
    drawCart();
    return { close: () => { endCall(true); document.removeEventListener("keydown", onKey); }, refresh: () => { fillPick(); },
      setParams: (p) => { if (p.id && p.id !== L.tenantId && !L.active) { L.draft = null; L.tenantId = p.id; fillPick(); loadTenant(); } } };
  },
};

// Kleines Balkendiagramm: Anrufe pro Tag (letzte 14 Tage).
function callsChart(days) {
  const box = el("div", { class: "chart" });
  const max = Math.max(1, ...days.map((d) => d.anrufe));
  const total = days.reduce((a, d) => a + d.anrufe, 0);
  box.append(el("div", { class: "row" }, el("div", {}, el("div", { class: "chart-big" }, num(total)), el("div", { class: "muted" }, "Anrufe in den letzten 14 Tagen")), el("span", { class: "spacer" }),
    el("div", { class: "muted", style: "font-size:12px" }, `Spitze ${num(max)} an einem Tag`)));
  const bars = el("div", { class: "bars" }, ...days.map((d, i) => {
    const day = new Date(d.tag + "T12:00:00");
    return el("div", { class: "bar-col", title: `${day.toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "numeric" })}: ${d.anrufe} Anrufe` },
      el("div", { class: "bar", style: `height:${Math.max(3, (d.anrufe / max) * 100)}%;animation-delay:${i * 30}ms` }, d.anrufe ? el("span", {}, d.anrufe) : null),
      el("small", {}, day.toLocaleDateString("de-DE", { weekday: "narrow" })));
  }));
  box.append(bars);
  return box;
}


function askClaude(prompt) { return WM.open("claude", { prompt }); }

// ------------------------------------------------------------- Menü & Befehle
// Ein Menü für alles. Am Computer links mit Beschriftung, am Handy unten als Leiste.
const NAV = [
  { items: [["live", "Live-Test", "mic", "Mit dem Agenten telefonieren"], ["claude", "Claude fragen", "spark", "Claude erledigt Aufgaben für dich"]] },
  { sec: "Betrieb", items: [["uebersicht", "Übersicht", "home"], ["kunden", "Kunden", "users"], ["neu", "Neuer Kunde", "plus"], ["anrufe", "Anrufe", "phone"], ["abrechnung", "Abrechnung", "euro"]] },
  { sec: "System", items: [["system", "Systemcheck", "shield"], ["aktivitaet", "Was Claude tut", "pulse"]] },
];
const NAV_ITEMS = NAV.flatMap((g) => g.items);
const TABS = [["uebersicht", "Start", "home"], ["live", "Live-Test", "mic"], ["kunden", "Kunden", "users"], ["claude", "Claude", "spark"]];

function navButton([type, label, ico, sub], cls = "nav-item") {
  return el("button", { type: "button", class: `${cls} nav-${type}`, "data-app": type, title: sub || label, "aria-label": label, onclick: () => { More.close(); WM.open(type); } },
    el("span", { class: "nav-ico" }, icon(ico)), el("span", { class: "nav-label" }, label));
}
function buildNav() {
  $("#side").replaceChildren(...NAV.flatMap((g) => [g.sec ? el("div", { class: "nav-sec" }, g.sec) : null, ...g.items.map((d) => navButton(d, g.sec ? "nav-item" : "nav-item nav-main"))]));
  $("#tabbar").replaceChildren(...TABS.map((d) => navButton(d, "tab")),
    el("button", { type: "button", class: "tab tab-more", "aria-label": "Mehr", onclick: () => More.toggle() }, el("span", { class: "nav-ico" }, icon("grid")), el("span", { class: "nav-label" }, "Mehr")));
  markNav();
}
// Den Menüpunkt des vordersten Fensters hervorheben.
function markNav() {
  const type = state.focused && !state.focused.min ? state.focused.type : "";
  document.querySelectorAll("[data-app]").forEach((b) => b.classList.toggle("active", b.dataset.app === type || (type === "kunde" && b.dataset.app === "kunden")));
  const more = $(".tab-more");
  if (more) more.classList.toggle("active", !!type && !TABS.some((t) => t[0] === type) && type !== "kunde");
}
// Handy: „Mehr“ zeigt den Rest des Menüs und die offenen Fenster.
const More = {
  open() {
    const wins = [...state.windows.values()];
    $("#more-body").replaceChildren(
      el("div", { class: "sheet-grid" }, ...NAV_ITEMS.filter((d) => !TABS.some((t) => t[0] === d[0])).map((d) => navButton(d, "sheet-item"))),
      wins.length ? el("div", { class: "nav-sec" }, "Offene Fenster") : null,
      ...wins.map((w) => el("div", { class: "sheet-win" },
        el("button", { type: "button", class: "sheet-win-open", onclick: () => { this.close(); WM.restore(w); WM.focus(w); } }, icon(APPS[w.type].icon), el("span", {}, w.titleEl.textContent), w.busy ? el("span", { class: "busy" }) : null),
        el("button", { type: "button", class: "icon-btn", "aria-label": "Schließen", onclick: () => { WM.close(w); this.open(); } }, icon("x")))),
      el("button", { type: "button", class: "btn ghost wide", onclick: () => $("#logout").click() }, icon("logout"), "Abmelden"));
    $("#more").hidden = false;
  },
  close() { if ($("#more")) $("#more").hidden = true; },
  toggle() { if ($("#more").hidden) this.open(); else this.close(); },
};

const Palette = {
  sel: 0, items: [],
  open() { $("#palette").hidden = false; const i = $("#palette-input"); i.value = ""; this.draw(); i.focus(); },
  close() { $("#palette").hidden = true; },
  draw() {
    const q = $("#palette-input").value.trim();
    const actions = NAV_ITEMS.filter((d) => d[0] !== "claude").map((d) => ({ label: `${d[1]} öffnen`, icon: d[2], run: () => WM.open(d[0]) }));
    const tenants = state.tenants.map((t) => ({ label: `${t.name} öffnen`, icon: "store", run: () => WM.open("kunde", { id: t.id }) }));
    const match = [...actions, ...tenants].filter((a) => !q || a.label.toLowerCase().includes(q.toLowerCase())).slice(0, 8);
    this.items = [{ label: q ? `Claude: „${q}“` : "Neuen Claude-Chat öffnen", icon: "spark", run: () => (q ? askClaude(q) : WM.open("claude")) }, ...match];
    this.sel = Math.min(this.sel, this.items.length - 1);
    $("#palette-list").replaceChildren(...this.items.map((it, i) => el("button", { type: "button", class: i === this.sel ? "sel" : "", onclick: () => { this.close(); it.run(); } }, icon(it.icon), it.label)));
  },
};

// ------------------------------------------------------------------ Start
function showLogin() { $("#app").hidden = true; $("#login").hidden = false; $("#login-pw").focus(); }

async function start() {
  try { state.me = await api("/ich"); } catch { showLogin(); return; }
  $("#login").hidden = true; $("#app").hidden = false;
  $("#model-name").textContent = state.me.modell;
  $("#model-chip").className = `chip ${state.me.claude_bereit ? "on" : "off"}`;
  $("#model-chip").title = state.me.claude_bereit ? "Claude ist bereit" : "ANTHROPIC_API_KEY fehlt auf dem Server";
  buildNav();
  await ensureTenants();
  WM.open("uebersicht");
  if (innerWidth > 1100) WM.open("live");
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#login-error").textContent = "";
  try { await api("/anmelden", { method: "POST", body: { passwort: $("#login-pw").value } }); $("#login-pw").value = ""; start(); }
  catch (err) { $("#login-error").textContent = err.message; }
});
$("#logout").append(icon("logout"));
$("#logout").addEventListener("click", async () => { await api("/abmelden", { method: "POST" }).catch(() => {}); location.reload(); });
$("#command-open").addEventListener("click", () => Palette.open());
$("#tile").addEventListener("click", () => WM.tile());
$("#viewmode").addEventListener("click", () => WM.setPages(!WM.pages()));
$("#viewmode").textContent = WM.pages() ? "Fenster frei" : "Seiten-Ansicht";
$("#tile").hidden = WM.pages();
$("#more").addEventListener("click", (e) => { if (e.target.id === "more") More.close(); });
$("#palette").addEventListener("click", (e) => { if (e.target.id === "palette") Palette.close(); });
$("#palette-input").addEventListener("input", () => { Palette.sel = 0; Palette.draw(); });
$("#palette-input").addEventListener("keydown", (e) => {
  if (e.key === "Escape") Palette.close();
  else if (e.key === "ArrowDown") { e.preventDefault(); Palette.sel = (Palette.sel + 1) % Palette.items.length; Palette.draw(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); Palette.sel = (Palette.sel - 1 + Palette.items.length) % Palette.items.length; Palette.draw(); }
  else if (e.key === "Enter") { e.preventDefault(); const it = Palette.items[Palette.sel]; Palette.close(); if (it) it.run(); }
});
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !$("#app").hidden) { e.preventDefault(); Palette.open(); }
});
start();
