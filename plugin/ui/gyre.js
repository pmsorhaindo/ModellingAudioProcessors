/* gyre.js -- Gyre's editor (#105): the controls, the host bridge, meters, A/B and the views.
 *
 * The plugin injects, before this runs:
 *   window.gyreTable       the parameter table, built from map_params.h (map_ui_params.h): ids, ranges, lists, defaults
 *   window.gyreHostFormat  "VST3" or "AU"
 *   gyre_begin / gyre_set / gyre_end / gyre_preset / gyre_ready / gyre_textFocus / gyre_focusMode / gyre_resize /
 *   gyre_uiState / gyre_setUiState   bound native functions (map_webui.h)
 * and calls gyre.onHost({p: [[id, normalized]...], m: {...meters}, keys: {...}}) about 30 times a second.
 * Without the plugin (a desktop browser) a mock host stands in, so the page can be reviewed without a DAW.
 *
 * Edits. Every control edit is one host gesture: begin, set..., end (the native gesture guard enforces that too). A
 * drag ends on pointerup / pointercancel / lostpointercapture, and also when a move arrives with the button no longer
 * held, on any pointerdown elsewhere, and on window blur. The #105 Bypass -> Drive bug, and the Live 12 smoke's P3 / P4
 * failures (Drive jumping to 8.00): a knob drag outlived the press that began it. When the web view never got the
 * drag's mouse-up, the knob kept the pointer and ignored the host's values for Drive (an undo was not shown), and the
 * next press elsewhere (Power, the host's menu bar) dragged Drive inside the stale drag, up to its top.
 * Now a drag lives exactly as long as its press:
 *   in the plugin, the native side reports every press and release before WebKit acts on them (gyre.nativePress /
 *   gyre.nativeRelease, map_webui.mm), including a release the host sent anywhere else in its app; a drag belongs to
 *   one press, and a move after that press is over, or during a later press, ends it instead of moving the control;
 *   and for a press the hardware confirmed (nativePress's second argument), a move whose PointerEvent.buttons says the
 *   button is up ends it too: Live 12 (VST 3 P3, 24 Dec) kept a drag's release from the app and then delivered the
 *   pointer's way to Power to WebKit as a plain mouse move, which no native hook sees (WebKit takes it through its own
 *   tracking area), while the editor's timer did not run; the move dragged Drive to 8.00 before the click;
 *   and a control moves only on a move WebKit got as a dragged event, which the native side announces first
 *   (gyre.nativeDragged): Live 12 (VST 3 P3, 26 Dec) left the hardware button state "down" for seconds after a lost
 *   release, so PointerEvent.buttons said 1 on the plain move to Power, and only the event's kind told it apart;
 *   in a browser (mock host), PointerEvent.buttons says whether the button is still held.
 * When a drag ends the native side resends the host's value, so whatever the host did meanwhile is shown. */
"use strict";
(function () {
  // ---- parameter table -------------------------------------------------------------------------------------------
  const MOCK_TABLE = {
    params: [
      { id: 0, key: "drive", name: "Drive", kind: "range", min: 0, max: 8, def: 1, unit: "x", path: "shared" },
      { id: 1, key: "bias12", name: "12AX7 Bias", kind: "range", min: 0.5, max: 2, def: 1, unit: "x Rk", path: "12ax7" },
      { id: 2, key: "output", name: "Output", kind: "range", min: 0, max: 4, def: 1, unit: "x", path: "shared" },
      { id: 3, key: "quality", name: "Quality", kind: "list", items: ["Eco", "Standard", "HQ"], def: 1, path: "shared" },
      { id: 4, key: "bypass", name: "Bypass", kind: "bool", def: 0, path: "shared" },
      { id: 5, key: "valve", name: "Valve", kind: "list", items: ["6AS6 DK", "12AX7 DK"], def: 0, path: "shared" },
      { id: 6, key: "bias6", name: "6AS6 Bias", kind: "range", min: 0.1, max: 0.6, def: 0.45, unit: "mA", path: "6as6" },
      { id: 7, key: "mode6", name: "6AS6 Mode", kind: "list", items: ["P1", "T", "P2 (experimental)"], def: 0, path: "6as6" },
      { id: 8, key: "filter6", name: "6AS6 Filter", kind: "list", items: ["Off", "4k", "7k"], def: 0, path: "6as6" },
      { id: 9, key: "math6", name: "6AS6 Maths", kind: "list", items: ["Fast", "Exact"], def: 0, path: "6as6" },
    ],
    meta: { product: "Gyre", version: "0.1.0", tBiasCapMa: 0.35, numParams: 10, valve6AS6: 0, valve12AX7: 1, modeP1: 0, modeT: 1,
            modeP2: 2, os12AX7: [4, 8, 16], tierOs48k: [8, 16, 32], tierBaseFs: 48000, maxOs: 32 },
    // map_presets.h, as plain values [valve, bias12, bias6, mode6, filter6, drive, output] (the plugin sends normalized ones)
    mockPresets: [
      ["Init", false, [0, 1, 0.45, 0, 0, 1, 1]], ["Warm Triode Glue", false, [0, 1, 0.35, 1, 2, 2, 1.2]],
      ["Pentode Crunch", false, [0, 1, 0.3, 0, 0, 4, 0.8]], ["Low-Bias Dark", false, [0, 1, 0.15, 0, 1, 6, 1]],
      ["12AX7 Triode (legacy)", false, [1, 1, 0.45, 0, 0, 2, 0.5]], ["P2 Extreme (experimental)", true, [0, 1, 0.25, 2, 1, 5, 1]],
    ],
    presetDefault: 0,
  };
  const native = typeof window.gyre_set === "function";
  const TABLE = window.gyreTable || MOCK_TABLE;
  const META = TABLE.meta;
  const PARAMS = TABLE.params;
  const P = {};
  for (const p of PARAMS) {
    P[p.key] = p;
    if (p.defNorm === undefined) p.defNorm = toNorm(p, p.def);
  }
  // key -> id; an unknown key throws (a typo must not silently become `undefined`, PR #149 review)
  const ID = new Proxy(Object.fromEntries(PARAMS.map(p => [p.key, p.id])), {
    get(t, k) {
      if (typeof k === "string" && !(k in t)) throw new Error("gyre: unknown parameter key " + k);
      return t[k];
    },
  });
  const byId = id => PARAMS.find(p => p.id === id);
  /* The factory presets (#144, map_presets.h): {name, experimental, values: {id: normalized}} for the parameters each
     one sets. The page shows the preset the current values match ("Custom" if none) and selects one through the host
     (gyre_preset: the VST 3 program change, the AU's PresentPreset), so the plugin, not the page, applies it. */
  const PRESETS = TABLE.presets || TABLE.mockPresets.map(([name, experimental, v]) => ({
    name, experimental,
    values: Object.fromEntries([5, 1, 6, 7, 8, 0, 2].map((id, k) => [id, toNorm(byId(id), v[k])])),
  }));
  const PRESET_DEFAULT = TABLE.presetDefault || 0;

  // the same rules as map_params.h: ranges linear, lists to the nearest entry, booleans at 0.5
  function clamp01(n) { return n > 0 ? (n < 1 ? n : 1) : 0; }
  function count(p) { return p.items.length; }
  function idxFromNorm(n, c) { return Math.min(c - 1, Math.max(0, Math.floor(clamp01(n) * (c - 1) + 0.5))); }
  function toPlain(p, n) {
    if (p.kind === "range") return p.min + clamp01(n) * (p.max - p.min);
    if (p.kind === "list") return idxFromNorm(n, count(p));
    return clamp01(n) >= 0.5 ? 1 : 0;
  }
  function toNorm(p, v) {
    if (p.kind === "range") return clamp01((v - p.min) / (p.max - p.min));
    if (p.kind === "list") return count(p) > 1 ? Math.min(count(p) - 1, Math.max(0, v)) / (count(p) - 1) : 0;
    return v ? 1 : 0;
  }
  const fmtX = v => v.toFixed(2) + "×";
  function display(p, n) {
    const v = toPlain(p, n);
    if (p.key === "bias6") return v.toFixed(3) + " mA";
    if (p.key === "bias12") return v.toFixed(2) + " × Rk";
    if (p.kind === "range") return fmtX(v);
    if (p.kind === "list") return p.items[v];
    return v ? "on" : "off";
  }

  // ---- host bridge -------------------------------------------------------------------------------------------------
  const mock = native ? null : (() => {                // a browser only: never inside the plugin
    const norm = PARAMS.map(p => p.defNorm);
    let ui = "", w = 0;
    const send = m => setTimeout(() => window.gyre && gyre.onHost(m), 0);
    setInterval(() => {
      const t = performance.now() / 1000, a = 0.25 + 0.2 * Math.sin(t * 1.3);
      send({ m: { w: ++w, pk: [a * 1.4, a * 1.3], rms: [a, a * 0.9], in: [a, a], inr: [a * 0.7, a * 0.7],
                  s: { samples: w * 12800, it: w * 25600, max: 4, nc: 0, rs: 0, ol: 0, rec: 0, nfi: 0, nfo: 0 },
                  a: { valve: toPlain(P.valve, norm[ID.valve]), quality: toPlain(P.quality, norm[ID.quality]),
                       mode: toPlain(P.mode6, norm[ID.mode6]), bias6: toPlain(P.bias6, norm[ID.bias6]), exp: 0, lat: 82, fs: 48000 } } });
    }, 33);
    return {
      begin() {}, end() {},
      set(id, n) { norm[id] = n; send({ p: [[id, n]] }); },
      preset(i) { for (const [id, n] of Object.entries(PRESETS[i].values)) norm[+id] = n; send({ p: norm.map((n, i) => [i, n]) }); },
      ready() { send({ p: norm.map((n, i) => [i, n]), keys: { forwarded: 0, mode: 3, text: false } }); },
      textFocus() {}, drag() {}, log() {}, trace() {}, focusMode(m) { send({ keys: { forwarded: 0, mode: m, text: false } }); },
      resize: async () => false,
      uiState: async () => ui, setUiState(s) { ui = s; },
    };
  })();
  const host = native ? {
    begin: id => gyre_begin(id), set: (id, n) => gyre_set(id, n), end: id => gyre_end(id), preset: i => gyre_preset(i),
    ready: () => gyre_ready(), textFocus: f => gyre_textFocus(f ? 1 : 0), focusMode: m => gyre_focusMode(m),
    drag: on => gyre_drag(on ? 1 : 0), log: m => gyre_log(String(m)), trace: m => gyre_trace(String(m)),
    resize: (w, h) => gyre_resize(w, h), uiState: () => gyre_uiState(), setUiState: s => gyre_setUiState(s),
  } : mock;

  // ---- state ---------------------------------------------------------------------------------------------------------
  const VIEWS = { user: [1000, 600], dev: [1200, 800] };
  const ZOOMS = [0.75, 1, 1.25, 1.5, 2];
  const AB_IDS = PARAMS.filter(p => p.key !== "bypass").map(p => p.id);   // a slot: every parameter but Bypass
  const S = {
    norm: PARAMS.map(p => p.defNorm),
    meters: null,
    keys: { forwarded: 0, mode: 3, text: false },
    view: "user", zoom: 1, msrc: "out",
    slots: { A: null, B: null }, listening: "A", notes: { A: "", B: "" },
    applying: false,
    preset: PRESET_DEFAULT,                             // the last preset selected or matched (the arrows step from it)
  };
  /* Meters are live while windows keep arriving: a host that stops rendering (transport stopped and suspended,
     deactivated, offline) sends none, and then the level displays fall to silence instead of holding the last window.
     The solver counters and the configuration stay, as the last known values. run === 0: the engine is not prepared. */
  const METER_STALE_MS = 250;
  S.meterAt = 0;
  const metersLive = () => !!S.meters && S.meters.run !== 0 && performance.now() - S.meterAt < METER_STALE_MS;
  const subs = [];                                      // render callbacks, run on every change
  const onChange = f => subs.push(f);
  function changed() { for (const f of subs) f(); }
  const plain = key => toPlain(P[key], S.norm[ID[key]]);

  // ---- edits: one gesture each, the native guard enforces the pairing too ---------------------------------------
  const edit = {
    live: () => true,
    value: id => S.norm[id],
    begin(id) { host.begin(id); },
    set(id, n) {
      n = clamp01(n);
      S.norm[id] = n;
      host.set(id, n);
      syncSlot(id);
      changed();
    },
    end(id) { host.end(id); saveSoon(); },
    oneShot(id, n) { edit.begin(id); edit.set(id, n); edit.end(id); },
  };

  // ---- drag (the #105 bug fix lives here) -------------------------------------------------------------------------
  let activeDrag = null;                                // {el, finish, id: () => the parameter it edits (-1: none)}
  // the native press state (plugin only): set before WebKit dispatches the press / release it belongs to
  // hw: the hardware said the button was down at the press; drags: dragged events the native side has passed to WebKit
  const press = { id: 0, down: false, hw: false, drags: 0 };
  function endActiveDrag(why) { if (activeDrag) activeDrag.finish(typeof why === "string" ? why : "blur"); }
  // any press somewhere else ends a drag first (its gesture ends before the next one begins)
  window.addEventListener("pointerdown", e => {
    // the element under the pointer: with capture still held, e.target would be the captured control
    const under = document.elementFromPoint(e.clientX, e.clientY);
    if (activeDrag && !activeDrag.el.contains(under)) activeDrag.finish("press elsewhere");
  }, true);
  window.addEventListener("blur", () => endActiveDrag("window blur"));
  /* Drag trace (#105 Live 12 P3, map_webui.mm): while a drag is open, the moves the page gets, with the button state
     WebKit gave them and the press state they were judged by; the native side adds what the hardware says. The first
     4 of each kind per drag, then on a change of buttons or every 100 ms. */
  let tracing = false;                                  // the native side says whether the log wants it (setTrace)
  function traceMove(t, e, extra) {
    if (!tracing) return;
    const now = performance.now();
    if (t.n >= 4 && e.buttons === t.b && now - t.t < 100) return;
    t.n++; t.t = now; t.b = e.buttons;
    host.trace(`${e.type} buttons ${e.buttons} button ${e.button} which ${e.which}` +
               (e.pointerType ? ` ${e.pointerType} id ${e.pointerId} pressure ${e.pressure}` : "") +
               ` at ${Math.round(e.clientX)},${Math.round(e.clientY)} | page press ${press.id} down ${press.down} ` +
               `hw ${press.hw} drags ${press.drags}${extra}`);
  }
  window.addEventListener("mousemove", e => { if (native && activeDrag) traceMove(activeDrag.trm, e, ""); }, true);
  document.addEventListener("visibilitychange", () => endActiveDrag("page hidden"));
  function makeDrag(el, h) {
    let a = null;
    const finish = why => {
      if (!a) return;
      const id = a.pointerId;
      a = null;
      if (activeDrag && activeDrag.el === el) { activeDrag = null; host.drag(false); }
      try { el.releasePointerCapture(id); } catch (_) { /* already released */ }
      h.end();
      if (why !== "pointerup") host.log("drag ended: " + why);
    };
    // is this drag's press still the one held down? (plugin: the native press, and the button state when the hardware
    // confirmed the press: WebKit takes PointerEvent.buttons from the hardware; browser: the button state)
    const held = e => (native ? press.down && press.id === a.press && (!press.hw || (e.buttons & 1) !== 0)
                              : (e.buttons & 1) !== 0);
    el.addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      e.preventDefault();
      if (a) finish("new press");
      endActiveDrag("new press");
      if (native && !press.down) return;              // no native press behind it: nothing to drag
      a = { pointerId: e.pointerId, x: e.clientX, y: e.clientY, press: press.id, trp: { n: 0, t: 0, b: -1 },
            drags: press.drags, lx: e.clientX, ly: e.clientY };   // the dragged events used, the last place moved to
      activeDrag = { el, finish, id: h.id || (() => -1), trm: { n: 0, t: 0, b: -1 } };
      if (native) traceMove({ n: 0, t: 0, b: -1 }, e, " (drag starts)");
      host.drag(true);
      try { el.setPointerCapture(e.pointerId); } catch (_) { /* not capturable */ }
      h.start(e);
    });
    el.addEventListener("pointermove", e => {
      if (!a) return;
      const same = e.pointerId === a.pointerId, ok = same && held(e);
      if (native) traceMove(a.trp, e, same ? ` | drag's press ${a.press} -> held ${ok}, dy ${Math.round(e.clientY - a.y)}`
                                           : ` | not the drag's pointer (${a.pointerId}): ignored`);
      if (!same) return;
      if (!ok) {                                                         // never move a control after its press
        finish(native && press.down && press.id === a.press ? "move with the button up (its release was lost)"
                                                            : "move after the press ended");
        return;
      }
      if (native) {
        // only a dragged event announced since the last move counts: each move uses up the announcements before it,
        // also one that moves nothing (Live 12 AU P3, 27 Dec: the release point's dragged event moved nothing, and its
        // announcement, left over, let the plain move to Power through)
        const fresh = press.drags !== a.drags;
        a.drags = press.drags;
        if (e.clientX === a.lx && e.clientY === a.ly) return;           // nothing moved (a pressure change, a re-send)
        if (!fresh) {                                                    // no dragged event behind it: a plain move
          finish("move without a dragged event (its release was lost)");
          return;
        }
        a.lx = e.clientX; a.ly = e.clientY;
      }
      h.move(e, (e.clientX - a.x) / scale, (e.clientY - a.y) / scale);
    });
    for (const t of ["pointerup", "pointercancel", "lostpointercapture"])
      el.addEventListener(t, e => { if (a && e.pointerId === a.pointerId) finish(t); });
  }

  // ---- SVG helpers (from the mockups' gyre.js) ---------------------------------------------------------------------
  const NS = "http://www.w3.org/2000/svg";
  const A0 = -135, A1 = 135;
  const rad = d => (d - 90) * Math.PI / 180;
  const pt = (cx, cy, r, d) => [cx + r * Math.cos(rad(d)), cy + r * Math.sin(rad(d))];
  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function arc(cx, cy, r, d0, d1) {
    const [x0, y0] = pt(cx, cy, r, d0), [x1, y1] = pt(cx, cy, r, d1);
    return `M${x0},${y0} A${r},${r} 0 ${d1 - d0 > 180 ? 1 : 0} 1 ${x1},${y1}`;
  }
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };

  /* Knob bound to a parameter: vertical drag (Shift: fine), double-click: the default, wheel: small steps.
     o: {param: () => param object, size, ticks, minor, labels, limit: n -> n (e.g. the T cap), zone: () => [z0, z1] | null,
         target: where edits go (default `edit`, the host; a dev slot's editor routes a standby slot to its snapshot)} */
  function Knob(root, o) {
    const size = o.size, labels = o.labels || [], nt = o.ticks || labels.length || 11, minor = o.minor || 0;
    const pad = labels.length ? 25 : 14, W = size + pad * 2, c = W / 2, rT = size / 2 + 8;
    root.style.width = W + "px"; root.style.height = W + "px";
    const svg = el("svg", { width: W, height: W, viewBox: `0 0 ${W} ${W}`, class: "ring" }, root);
    const zone = el("path", { class: "zone", d: "" }, svg);
    if (minor) for (let i = 0; i <= minor; i++) {
      const d = A0 + 270 * i / minor, [x0, y0] = pt(c, c, rT - 1, d), [x1, y1] = pt(c, c, rT + 2, d);
      el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "tick minor" }, svg);
    }
    const lab = [];
    for (let i = 0; i < nt; i++) {
      const d = A0 + 270 * i / (nt - 1), [x0, y0] = pt(c, c, rT - 1, d), [x1, y1] = pt(c, c, rT + 5, d);
      el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "tick" }, svg);
      const [lx, ly] = pt(c, c, rT + 13, d);
      const t = el("text", { x: lx, y: ly + 3.5, class: "tl" }, svg);
      t.textContent = labels[i] || "";
      lab.push(t);
    }
    const va = el("path", { class: "va", d: "" }, svg);
    const body = h("div", "kbody");
    body.style.width = body.style.height = size + "px";
    body.style.left = body.style.top = pad + "px";
    body.innerHTML = `<div class="skirt"></div><div class="cap"><i></i></div>`;
    root.appendChild(body);
    const cap = body.querySelector(".cap");
    let shown = -1, start = 0;
    const id = () => o.param().id;
    const tg = o.target || edit;
    const limit = n => (o.limit ? o.limit(n) : clamp01(n));
    makeDrag(body, {
      id: () => (tg.live() ? id() : -1),              // a standby slot's drag has no host value to protect
      start() { start = tg.value(id()); tg.begin(id()); },
      move(e, dx, dy) { tg.set(id(), limit(start - dy / (e.shiftKey ? 800 : 200))); },
      end() { tg.end(id()); },
    });
    body.addEventListener("dblclick", () => tg.oneShot(id(), limit(o.param().defNorm)));
    let wheelOpen = false, wheelTimer = 0;
    body.addEventListener("wheel", e => {
      e.preventDefault();
      if (activeDrag) return;
      if (!wheelOpen) { tg.begin(id()); wheelOpen = true; }
      tg.set(id(), limit(tg.value(id()) - e.deltaY / 2000));
      clearTimeout(wheelTimer);
      wheelTimer = setTimeout(() => { wheelOpen = false; tg.end(id()); }, 250);   // one gesture per wheel burst
    }, { passive: false });
    return {
      el: root,
      set(n, force) {
        if (n === shown && !force) return;
        shown = n;
        cap.style.transform = `rotate(${A0 + 270 * n}deg)`;
        va.setAttribute("d", n > 0.002 ? arc(c, c, size / 2 + 3.5, A0, A0 + 270 * n + 0.01) : "");
        const z = o.zone ? o.zone() : null;
        zone.setAttribute("d", z ? arc(c, c, rT + 1, A0 + z[0] * 270, A0 + z[1] * 270) : "");
      },
      labels(ls) { lab.forEach((t, i) => { t.textContent = ls[i] || ""; }); },
    };
  }

  /* Chicken-head selector: o: {labels, subs, span, size, pick: i -> void}. set(i or -1 for none). */
  function Selector(root, o) {
    const size = o.size, labels = o.labels, n = labels.length, span = o.span || 90, subsT = o.subs || [];
    const W = size + 150, H = size + 70, cx = W / 2, cy = H / 2 + 12, r = size / 2 + 10;
    root.style.width = W + "px"; root.style.height = H + "px";
    const svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "ring" }, root);
    const ticks = [], texts = [];
    const ang = i => (n === 1 ? 0 : -span / 2 + span * i / (n - 1));
    labels.forEach((L, i) => {
      const d = ang(i);
      const [x0, y0] = pt(cx, cy, r - 2, d), [x1, y1] = pt(cx, cy, r + 6, d);
      ticks.push(el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "tick" }, svg));
      const [lx, ly] = pt(cx, cy, r + 20, d);
      const anchor = Math.abs(d) < 12 ? "middle" : d < 0 ? "end" : "start";
      const t = el("text", { x: lx, y: ly + (subsT[i] ? -2 : 3), class: "sl", "text-anchor": anchor, "data-i": i }, svg);
      t.textContent = L;
      t.addEventListener("click", () => o.pick(i));
      texts.push(t);
      if (subsT[i]) { const u = el("text", { x: lx, y: ly + 10, class: "ss", "text-anchor": anchor }, svg); u.textContent = subsT[i]; }
    });
    const body = h("div", "kbody chicken");
    body.style.width = body.style.height = size + "px";
    body.style.left = (cx - size / 2) + "px"; body.style.top = (cy - size / 2) + "px";
    body.innerHTML = `<div class="skirt"></div><div class="chead"><i></i></div><div class="hub"></div>`;
    root.appendChild(body);
    const head = body.querySelector(".chead");
    let pos = -1;
    body.addEventListener("click", () => o.pick(pos < 0 ? 0 : (pos + 1) % n));
    return {
      el: root,
      set(i) {
        pos = i;
        head.style.transform = `rotate(${i < 0 ? 0 : ang(i)}deg)`;
        head.style.opacity = i < 0 ? 0.45 : 1;
        ticks.forEach((t, k) => t.classList.toggle("on", k === i));
        texts.forEach((t, k) => t.classList.toggle("on", k === i));
      },
    };
  }

  /* Segmented buttons: items [{label (html), value, cls, disabled, title}], pick(value). set(value). */
  function Seg(root, items, pick) {
    root.innerHTML = "";
    const bs = items.map(it => {
      const b = h("b");
      b.innerHTML = it.label;
      if (it.cls) b.className = it.cls;
      if (it.disabled) b.classList.add("dis");
      if (it.title) b.title = it.title;
      b.dataset.value = String(it.value);
      b.addEventListener("click", () => { if (!it.disabled) pick(it.value); });
      root.appendChild(b);
      return b;
    });
    return {
      set(v) { bs.forEach((b, i) => b.classList.toggle("on", items[i].value === v)); },
      relabel(labels) { bs.forEach((b, i) => { if (labels[i] !== undefined && b.innerHTML !== labels[i]) b.innerHTML = labels[i]; }); },
    };
  }

  /* Horizontal slider (dev view), bound to a range parameter, or to a slot value when standby. */
  function Slider(root, o) {
    root.classList.add("slider");
    root.innerHTML = `<div class="tr"></div><div class="fi"></div><div class="th"></div><div class="sc">${o.scale.map(s => `<span>${s}</span>`).join("")}</div>`;
    const fi = root.querySelector(".fi"), th = root.querySelector(".th");
    let start = 0;
    makeDrag(root, {
      id: o.id,
      start(e) {
        const r = root.getBoundingClientRect();
        start = clamp01((e.clientX - r.left) / r.width);
        o.begin(); o.set(start);
      },
      move(e, dx) { o.set(clamp01(start + dx / (root.getBoundingClientRect().width / scale))); },
      end() { o.end(); },
    });
    root.addEventListener("dblclick", () => { o.begin(); o.set(o.def()); o.end(); });
    return { set(n) { fi.style.width = (n * 100) + "%"; th.style.left = (n * 100) + "%"; } };
  }

  // ---- VU and peak ladder -------------------------------------------------------------------------------------------
  const VU_REF_DBFS = -18;                              // 0 VU = -18 dBFS RMS (display calibration, not a hardware one)
  function Vu(m) {
    const W = +m.dataset.w, H = +m.dataset.h;
    const cx = W / 2, cy = H + 38, R = H + 2;
    const v = x => Math.pow(10, x / 20), lo = v(-20), hi = v(3);
    const ang = x => -47 + 94 * (v(x) - lo) / (hi - lo);
    const svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "vuface" }, m);
    const defs = el("defs", {}, svg);
    const g = el("radialGradient", { id: "vuglow", cx: "50%", cy: "78%", r: "75%" }, defs);
    el("stop", { offset: "0%", "stop-color": "#ffe9b8" }, g);
    el("stop", { offset: "55%", "stop-color": "#f1cf8c" }, g);
    el("stop", { offset: "100%", "stop-color": "#b98a48" }, g);
    el("rect", { x: 0, y: 0, width: W, height: H, fill: "url(#vuglow)" }, svg);
    el("path", { d: arc(cx, cy, R - 46, ang(-20), ang(3)), class: "vu-band" }, svg);
    el("path", { d: arc(cx, cy, R - 46, ang(0), ang(3)), class: "vu-red" }, svg);
    const marks = [-20, -10, -7, -5, -3, -2, -1, 0, 1, 2, 3];
    for (let x = -20; x <= 3; x += 1) {
      if (x < -10 && x % 5) continue;
      const big = marks.includes(x), d = ang(x);
      const [x0, y0] = pt(cx, cy, R - 46, d), [x1, y1] = pt(cx, cy, R - (big ? 34 : 39), d);
      el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "vu-tick" + (x >= 0 ? " red" : "") }, svg);
      if (big) {
        const [lx, ly] = pt(cx, cy, R - 24, d);
        const t = el("text", { x: lx, y: ly + 4, class: "vu-num" + (x >= 0 ? " red" : "") }, svg);
        t.textContent = x > 0 ? "+" + x : x;
      }
    }
    const t1 = el("text", { x: cx, y: H - 30, class: "vu-word" }, svg); t1.textContent = "VU";
    const tag = el("text", { x: W - 22, y: H - 16, class: "vu-small" }, svg); tag.textContent = "OUT";
    const t3 = el("text", { x: 22, y: H - 16, class: "vu-small l" }, svg); t3.textContent = "GYRE";
    const sh = el("line", { class: "vu-needle-sh" }, svg), nd = el("line", { class: "vu-needle" }, svg);
    el("ellipse", { cx: cx, cy: H + 6, rx: 34, ry: 22, class: "vu-pivot" }, svg);
    let db = -40;
    function draw() {
      const d = ang(Math.max(-22, Math.min(3.4, db)));
      const [nx, ny] = pt(cx, cy, R - 18, d), [bx, by] = pt(cx, cy, 52, d);
      sh.setAttribute("x1", bx + 1.5); sh.setAttribute("y1", by + 2); sh.setAttribute("x2", nx + 1.5); sh.setAttribute("y2", ny + 2);
      nd.setAttribute("x1", bx); nd.setAttribute("y1", by); nd.setAttribute("x2", nx); nd.setAttribute("y2", ny);
    }
    draw();
    return {
      tag(s) { tag.textContent = s; },
      // VU ballistics in the page: ~300 ms to 99 % on the RMS level in dB
      step(rms, dt) {
        const target = rms > 0 ? 20 * Math.log10(rms) - VU_REF_DBFS : -40;
        db += (Math.max(-40, target) - db) * (1 - Math.exp(-dt / 0.065));
        draw();
      },
    };
  }
  const LADDER_DB = [-48, -42, -36, -30, -24, -20, -16, -12, -9, -6, -4, -3, -2, -1, 0, 3];
  function Ladder(root) {
    const chs = [0, 1].map(() => {
      const ch = h("div", "ch");
      const leds = LADDER_DB.map(() => { const i = h("i"); ch.appendChild(i); return i; });
      root.appendChild(ch);
      return leds;
    });
    const hold = [-120, -120];
    return {
      step(pk, dt) {
        for (let c = 0; c < 2; c++) {
          const d = pk[c] > 0 ? 20 * Math.log10(pk[c]) : -120;
          hold[c] = Math.max(d, hold[c] - 20 * dt);          // falls 20 dB/s
          chs[c].forEach((i, k) => {
            const lit = hold[c] >= LADDER_DB[k];
            i.className = lit ? (LADDER_DB[k] >= 0 ? "r" : LADDER_DB[k] >= -6 ? "y" : "g") : "";
          });
        }
        return hold;
      },
    };
  }

  // ---- user view ------------------------------------------------------------------------------------------------------
  const $ = id => document.getElementById(id);
  const legacy = () => plain("valve") === META.valve12AX7;
  const tMode = () => plain("mode6") === META.modeT;
  const capNorm = () => toNorm(P.bias6, META.tBiasCapMa);
  // T: never above the cap (the engine caps it too); P1 / P2: the whole range
  const bias6Limit = n => clamp01(tMode() ? Math.min(n, capNorm()) : n);
  const bias6Zone = () => (tMode() ? [capNorm(), 1] : null);

  const uDrive = Knob($("u-drive"), { param: () => P.drive, size: 176, ticks: 9, minor: 40, labels: "0|1|2|3|4|5|6|7|8".split("|") });
  const uBias = Knob($("u-bias"), {
    param: () => (legacy() ? P.bias12 : P.bias6), size: 74, ticks: 6,
    labels: ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"],
    limit: n => (legacy() ? clamp01(n) : bias6Limit(n)), zone: () => (legacy() ? null : bias6Zone()),
  });
  const uOutput = Knob($("u-output"), { param: () => P.output, size: 74, ticks: 5, minor: 20, labels: "0|1|2|3|4".split("|") });
  // Character: the two supported 6AS6 wirings (P2 is dev only)
  const uChar = Selector($("u-char"), {
    size: 96, span: 80, labels: ["TRIODE", "PENTODE"], subs: ["6AS6 T", "6AS6 P1"],
    pick: i => edit.oneShot(ID.mode6, toNorm(P.mode6, i === 0 ? META.modeT : META.modeP1)),
  });
  // Filter: the mockup's order (open, soft, dark) = Off, 7k, 4k
  const FILTER_ORDER = [0, 2, 1];
  const uFilter = Selector($("u-filter"), {
    size: 62, span: 90, labels: ["OFF", "7k", "4k"], subs: ["open", "soft", "dark"],
    pick: i => edit.oneShot(ID.filter6, toNorm(P.filter6, FILTER_ORDER[i])),
  });
  const vu = Vu($("vu"));
  const ladder = Ladder($("ladder"));
  const msrcItems = [{ label: "In", value: "in" }, { label: "Out", value: "out" }];
  const uMsrc = Seg($("u-msrc"), msrcItems, v => { S.msrc = v; changed(); saveSoon(); });
  $("power").addEventListener("click", () => edit.oneShot(ID.bypass, S.norm[ID.bypass] >= 0.5 ? 0 : 1));

  onChange(() => {
    uDrive.set(S.norm[ID.drive]);
    $("u-drive-val").textContent = display(P.drive, S.norm[ID.drive]);
    uOutput.set(S.norm[ID.output]);
    $("u-output-val").textContent = display(P.output, S.norm[ID.output]);
    const leg = legacy(), mode = plain("mode6");
    if (leg) {
      uBias.labels(["0.5", "", "1", "", "1.5", "2"]);
      uBias.set(S.norm[ID.bias12], true);
      $("u-bias-val").textContent = "12AX7 · " + display(P.bias12, S.norm[ID.bias12]);
    } else {
      uBias.labels(["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"]);
      uBias.set(S.norm[ID.bias6], true);
      const set = plain("bias6"), run = tMode() ? Math.min(set, META.tBiasCapMa) : set;
      $("u-bias-val").textContent = run.toFixed(3) + " mA" + (run < set ? " (T cap)" : "");
    }
    uChar.set(leg ? -1 : mode === META.modeT ? 0 : mode === META.modeP1 ? 1 : -1);
    $("u-char").classList.toggle("off", leg);
    $("u-char-note").textContent = leg ? "inactive: legacy 12AX7 engine (Settings)"
      : mode === META.modeP2 ? "P2 (experimental): from a preset or the dev view" : "6AS6 wiring";
    uFilter.set(leg ? -1 : FILTER_ORDER.indexOf(plain("filter6")));
    $("u-filter-cell").classList.toggle("off", leg);
    const byp = S.norm[ID.bypass] >= 0.5;
    $("lamp").classList.toggle("off", byp);
    $("power").classList.toggle("byp", byp);
    uMsrc.set(S.msrc);
    vu.tag(S.msrc === "in" ? "IN" : "OUT");
  });

  /* Quality items and the factor each runs at (map_ui_params.h): 12AX7 the same at any host rate; 6AS6 a target
     internal rate per tier (#113), the factor as dk6as6::tier_os works it out at the host rate (48 kHz until one is
     known). */
  const hostFs = () => (S.meters && S.meters.a && S.meters.a.fs > 0 ? S.meters.a.fs : META.tierBaseFs);
  function osFactor(valve, q, fs) {
    if (valve === META.valve12AX7) return META.os12AX7[q];
    const f = fs > 0 && isFinite(fs) ? fs : META.tierBaseFs, target = META.tierOs48k[q] * META.tierBaseFs;
    let os = 2;
    while (os < META.maxOs && f * os * Math.SQRT2 < target) os *= 2;
    return os;
  }
  const Q_NAMES = ["Eco", "Standard", "HQ"], Q_SHORT = ["Eco", "Std", "HQ"];
  const qText = (valve, q, short) => `${(short ? Q_SHORT : Q_NAMES)[q]} ${osFactor(valve, q, hostFs())}×`;

  // ---- settings popover and about ---------------------------------------------------------------------------------
  const sQuality = Seg($("s-quality"), [
    { label: "Eco", value: 0, title: "12AX7: pre-warped. 6AS6: held to its measured baseline, not to the inaudibility criterion (#113)" },
    { label: "Standard", value: 1 }, { label: "HQ", value: 2 },
  ], v => edit.oneShot(ID.quality, toNorm(P.quality, v)));
  const sValve = Seg($("s-valve"), [{ label: "6AS6", value: META.valve6AS6 }, { label: "Legacy 12AX7", value: META.valve12AX7 }],
    v => edit.oneShot(ID.valve, toNorm(P.valve, v)));
  const sZoom = Seg($("s-zoom"), ZOOMS.map(z => ({ label: Math.round(z * 100) + "%", value: z })), z => { S.zoom = z; requestSize(); saveSoon(); changed(); });
  const sMsrc = Seg($("s-msrc"), [{ label: "Out", value: "out" }, { label: "In", value: "in" }], v => { S.msrc = v; changed(); saveSoon(); });
  function openPop(on) { $("pop").classList.toggle("open", on); $("scrim").classList.toggle("open", on); $("gear").classList.toggle("active", on); }
  $("gear").addEventListener("click", () => openPop(!$("pop").classList.contains("open")));
  $("scrim").addEventListener("click", () => { openPop(false); $("about").classList.remove("open"); });
  $("s-dev").addEventListener("click", () => { openPop(false); setView("dev"); });
  $("s-about").addEventListener("click", () => { openPop(false); $("about").classList.add("open"); $("scrim").classList.add("open"); });
  $("about-x").addEventListener("click", () => { $("about").classList.remove("open"); $("scrim").classList.remove("open"); });
  $("about-ver").textContent = META.version;
  const resamplerText = valve => (valve === META.valve12AX7 ? "shipped FIR" : "k140");
  onChange(() => {
    const q = plain("quality");
    const valve = plain("valve");
    sQuality.relabel([0, 1, 2].map(i => qText(valve, i)));
    sQuality.set(q);
    $("s-quality-note").innerHTML = legacy() ? `12AX7: ${[0, 1, 2].map(i => qText(valve, i)).join(" · ")} at any host rate.`
      : `6AS6 (#113): target internal rates, ${[0, 1, 2].map(i => qText(valve, i)).join(" · ")} at ${(hostFs() / 1000).toFixed(1)} kHz ` +
        "(halved per doubling of the host rate). Standard is the default (#143); HQ is a render tier, about twice Standard's CPU.";
    sValve.set(plain("valve"));
    sZoom.set(S.zoom);
    sMsrc.set(S.msrc);
    $("s-rs").innerHTML = `${resamplerText(plain("valve"))} <small>(fixed in v0.1: 6AS6 k140, 12AX7 shipped)</small>`;
    const m = S.meters;
    $("s-lat").innerHTML = m ? `${m.a.lat} samples <small>reported to the host at ${(m.a.fs / 1000).toFixed(1)} kHz</small>` : "— <small>(not processing)</small>";
  });

  // ---- presets (#144) -------------------------------------------------------------------------------------------------
  // the preset whose values the parameters have now (lists and the bool by index, ranges within 1e-6 of the range:
  // the AU keeps its values as float32), or -1
  function presetMatch() {
    return PRESETS.findIndex(pr => Object.entries(pr.values).every(([id, n]) => {
      const p = byId(+id);
      return p.kind === "range" ? Math.abs(S.norm[+id] - n) < 1e-6 : toPlain(p, S.norm[+id]) === toPlain(p, n);
    }));
  }
  function selectPreset(i) {
    i = ((i % PRESETS.length) + PRESETS.length) % PRESETS.length;
    S.preset = i;
    openPresets(false);
    endActiveDrag("preset");
    host.preset(i);
  }
  const expBadge = '<span class="badge exp">experimental</span>';
  const plistRoot = $("pmenu-list");
  const pitems = PRESETS.map((pr, i) => {
    const it = document.createElement("div");
    it.className = "pitem";
    it.dataset.preset = String(i);
    plistRoot.appendChild(it);
    it.innerHTML = `<span class="n"></span>${pr.experimental ? expBadge : ""}`;
    it.firstChild.textContent = pr.name;
    it.addEventListener("click", () => selectPreset(i));
    return it;
  });
  function openPresets(on) {
    $("pmenu").classList.toggle("open", on);
    $("scrim").classList.toggle("open", on || $("pop").classList.contains("open") || $("about").classList.contains("open"));
  }
  $("pname").addEventListener("click", () => { openPop(false); openPresets(!$("pmenu").classList.contains("open")); });
  $("preset-prev").addEventListener("click", () => selectPreset(S.preset - 1));
  $("preset-next").addEventListener("click", () => selectPreset(S.preset + 1));
  $("scrim").addEventListener("click", () => openPresets(false));
  $("gear").addEventListener("click", () => openPresets(false));
  onChange(() => {
    const m = presetMatch();
    if (m >= 0) S.preset = m;
    const pn = $("pname");
    if (m >= 0) {
      pn.innerHTML = '<span class="n"></span>' + (PRESETS[m].experimental ? expBadge : "");
      pn.firstChild.textContent = PRESETS[m].name;
    } else {
      pn.innerHTML = 'Custom <small>· not a preset</small>';
    }
    pn.dataset.preset = String(m);
    pitems.forEach((it, i) => it.classList.toggle("on", i === m));
  });

  // ---- dev view: A/B slots --------------------------------------------------------------------------------------------
  const snapshot = () => Object.fromEntries(AB_IDS.map(id => [id, S.norm[id]]));
  const slotVal = (slot, id) => (slot === S.listening ? S.norm[id] : S.slots[slot][id]);
  function syncSlot(id) { if (!S.applying && S.slots[S.listening] && id !== ID.bypass) S.slots[S.listening][id] = S.norm[id]; }
  // switch: the other slot's values go to the host as edits; valve / quality changes rebuild in the engine's worker
  // and switch with its crossfade (no second engine in v0.1)
  function applySlot(slot) {
    S.applying = true;
    for (const id of AB_IDS) if (S.slots[slot][id] !== S.norm[id]) edit.oneShot(id, S.slots[slot][id]);
    S.applying = false;
  }
  function listen(slot) {
    if (slot === S.listening) return;
    S.slots[S.listening] = snapshot();
    S.listening = slot;
    applySlot(slot);
    changed(); saveSoon();
  }
  $("ab-a").addEventListener("click", () => listen("A"));
  $("ab-b").addEventListener("click", () => listen("B"));
  $("copy-ab").addEventListener("click", () => { S.slots.A = S.listening === "A" ? snapshot() : S.slots.A; S.slots.B = { ...S.slots.A }; if (S.listening === "B") applySlot("B"); changed(); saveSoon(); });
  $("copy-ba").addEventListener("click", () => { S.slots.B = S.listening === "B" ? snapshot() : S.slots.B; S.slots.A = { ...S.slots.B }; if (S.listening === "A") applySlot("A"); changed(); saveSoon(); });
  $("swap").addEventListener("click", () => {
    S.slots[S.listening] = snapshot();
    const a = S.slots.A; S.slots.A = S.slots.B; S.slots.B = a;
    applySlot(S.listening);
    changed(); saveSoon();
  });

  function slotEdit(slot) {
    // the listening slot edits the host; the standby slot edits its snapshot only
    const live = () => slot === S.listening;
    const E = {
      live,
      value: id => slotVal(slot, id),
      begin: id => { if (live()) edit.begin(id); },
      set: (id, n) => { if (live()) edit.set(id, n); else { S.slots[slot][id] = clamp01(n); changed(); saveSoon(); } },
      end: id => { if (live()) edit.end(id); },
      one: (id, n) => { if (live()) edit.oneShot(id, n); else { S.slots[slot][id] = clamp01(n); changed(); saveSoon(); } },
    };
    E.oneShot = E.one;
    return E;
  }
  const summary = slot => {
    const v = id => toPlain(byId(id), slotVal(slot, id));
    if (v(ID.valve) === META.valve12AX7) return `12AX7 · ${qText(META.valve12AX7, v(ID.quality), true)}`;
    return `6AS6 · ${["P1", "T", "P2"][v(ID.mode6)]} · ${qText(META.valve6AS6, v(ID.quality), true)}` +
           (v(ID.math6) === 1 ? " · Exact" : "");
  };

  function buildSlot(slot) {
    const root = $("slot-" + slot.toLowerCase());
    const E = slotEdit(slot);
    root.innerHTML = `<div class="slot-h"><span class="L">${slot}</span><span class="ti"></span><span class="sum"></span></div>`;
    const rows = [];
    const row = (k, build, opts = {}) => {
      const r = h("div", "row" + (opts.later ? " later" : ""));
      r.appendChild(h("span", "k", k));
      const v = h("div", "v");
      r.appendChild(v);
      root.appendChild(r);
      const upd = build(v, r);
      rows.push({ r, upd, id: opts.id, path: opts.path });
      return r;
    };
    const listSeg = (id, labels, extra = {}) => (v) => {
      const p = byId(id);
      const items = labels.map((l, i) => ({ label: l, value: i, cls: (extra.cls || [])[i] }));
      const seg = h("div", "seg sm");
      seg.id = `${slot.toLowerCase()}-seg-${p.key}`;
      v.appendChild(seg);
      const s = Seg(seg, items, i => E.one(id, toNorm(p, i)));
      if (extra.note) v.appendChild(h("span", "note", extra.note));
      return () => s.set(toPlain(p, slotVal(slot, id)));
    };
    row("Valve", listSeg(ID.valve, ["6AS6 DK", "12AX7 DK"]), { id: ID.valve });
    row("Mode", listSeg(ID.mode6, ["P1", "T", 'P2 <span class="badge exp">exp</span>'], { note: "P2: experimental (#123)" }), { id: ID.mode6, path: "6as6" });
    row("Bias", (v) => {
      const box = h("div", "biasrow");
      const k = h("div", "knob dark");
      k.id = `${slot.toLowerCase()}-bias6`;
      box.appendChild(k);
      const ro = h("div");
      const rd = h("div", "readout"), nt = h("div", "note");
      ro.appendChild(rd); ro.appendChild(nt); box.appendChild(ro);
      v.appendChild(box);
      const t = () => toPlain(P.mode6, slotVal(slot, ID.mode6)) === META.modeT;
      const lim = n => clamp01(t() ? Math.min(n, capNorm()) : n);
      // a small knob that edits this slot: listening, the host; standby, the slot's snapshot (the slot's own mode
      // decides the T cap)
      const kn = Knob(k, { param: () => P.bias6, size: 34, ticks: 11, limit: lim, zone: () => (t() ? [capNorm(), 1] : null), target: E });
      return () => {
        const n = slotVal(slot, ID.bias6), set = toPlain(P.bias6, n), run = t() ? Math.min(set, META.tBiasCapMa) : set;
        kn.set(n, true);
        rd.innerHTML = `${run.toFixed(3)} <small>mA Ik</small>` + (run < set ? ` <small>(set ${set.toFixed(3)})</small>` : "");
        nt.textContent = t() ? `T ≤ ${META.tBiasCapMa} mA (cap)` : `${P.bias6.min} – ${P.bias6.max} mA`;
      };
    }, { id: ID.bias6, path: "6as6" });
    row("12AX7 Bias", (v) => {
      const rd = h("span", "readout"); rd.style.width = "70px";
      const sl = h("div");
      v.appendChild(rd); v.appendChild(sl);
      sl.id = `${slot.toLowerCase()}-bias12`;
      const s = Slider(sl, { id: () => (slot === S.listening ? ID.bias12 : -1), scale: ["0.5", "1", "1.5", "2"], begin: () => E.begin(ID.bias12), set: n => E.set(ID.bias12, n), end: () => E.end(ID.bias12), def: () => P.bias12.defNorm });
      return () => { const n = slotVal(slot, ID.bias12); s.set(n); rd.textContent = display(P.bias12, n); };
    }, { id: ID.bias12, path: "12ax7" });
    row("Grid I", (v) => { v.innerHTML = `<div class="seg sm"><b class="on dis">On · h 1</b><b class="dis">Off</b></div><span class="note">fixed in v0.1 (#131)</span>`; return () => {}; }, { later: true, path: "6as6" });
    row("Quality", (v) => {                            // the factors of the slot's own valve, at the host rate
      const p = P.quality, seg = h("div", "seg sm");
      seg.id = `${slot.toLowerCase()}-seg-${p.key}`;
      v.appendChild(seg);
      const s = Seg(seg, Q_SHORT.map((l, i) => ({ label: l, value: i })), i => E.one(ID.quality, toNorm(p, i)));
      return () => {
        const valve = toPlain(P.valve, slotVal(slot, ID.valve));
        s.relabel([0, 1, 2].map(i => qText(valve, i, true)));
        s.set(toPlain(p, slotVal(slot, ID.quality)));
      };
    }, { id: ID.quality });
    row("Maths", listSeg(ID.math6, ["Fast", "Exact"], { note: "the valve law (#164); Fast is the default" }), { id: ID.math6, path: "6as6" });
    row("Filter", listSeg(ID.filter6, ["Off", "4k", "7k"], { note: "12 dB/oct LP" }), { id: ID.filter6, path: "6as6" });
    row("Resampler", (v) => { const n = h("span", "note"); v.appendChild(n); return () => { n.textContent = `${resamplerText(toPlain(P.valve, slotVal(slot, ID.valve)))} · fixed in v0.1 (no parameter)`; }; }, { later: true });
    const sliderRow = (name, p, scale) => row(name, (v) => {
      const rd = h("span", "readout"); rd.style.width = "48px";
      const sl = h("div");
      v.appendChild(rd); v.appendChild(sl);
      const s = Slider(sl, { id: () => (slot === S.listening ? p.id : -1), scale, begin: () => E.begin(p.id), set: n => E.set(p.id, n), end: () => E.end(p.id), def: () => p.defNorm });
      sl.id = `${slot.toLowerCase()}-${p.key}`;
      return () => { const n = slotVal(slot, p.id); s.set(n); rd.textContent = display(p, n); };
    }, { id: p.id });
    sliderRow("Drive", P.drive, ["0", "2", "4", "6", "8"]);
    sliderRow("Output", P.output, ["0", "1", "2", "3", "4"]);
    row("Solver", (v) => { v.innerHTML = `<div class="seg sm"><b class="on dis">Nodal DK</b><b class="dis">WDF <span class="badge plan">planned</span></b></div>`; return () => {}; }, { later: true });
    row("Anti-alias", (v) => { v.innerHTML = `<div class="seg sm"><b class="on dis">Oversampling</b><b class="dis">ADAA <span class="badge plan">#136</span></b></div>`; return () => {}; }, { later: true });
    const foot = h("div", "slot-f");
    const notes = document.createElement("input");
    notes.type = "text"; notes.className = "notes-in"; notes.id = `notes-${slot.toLowerCase()}`;
    notes.placeholder = `Notes · slot ${slot}…`; notes.spellcheck = false; notes.autocomplete = "off";
    notes.addEventListener("input", () => { S.notes[slot] = notes.value; saveSoon(); });
    foot.appendChild(notes);
    root.appendChild(foot);
    const ti = root.querySelector(".ti"), sum = root.querySelector(".sum");
    return () => {
      const other = slot === "A" ? "B" : "A";
      const leg = toPlain(P.valve, slotVal(slot, ID.valve)) === META.valve12AX7;
      root.classList.toggle("listening", slot === S.listening);
      ti.textContent = `Slot ${slot} · ${slot === S.listening ? "listening" : "standby"}`;
      sum.textContent = summary(slot);
      for (const x of rows) {
        x.upd();
        x.r.classList.toggle("off", (x.path === "6as6" && leg) || (x.path === "12ax7" && !leg));
        const diff = x.id !== undefined && S.slots[other] && slotVal(slot, x.id) !== slotVal(other, x.id);
        x.r.classList.toggle("diff", slot === "B" && diff);
      }
      if (document.activeElement !== notes) notes.value = S.notes[slot] || "";
    };
  }
  const updA = buildSlot("A"), updB = buildSlot("B");
  const focusSeg = Seg($("focusseg"), [0, 1, 2, 3].map(m => ({ label: String(m), value: m })), m => host.focusMode(m));
  onChange(() => {
    if (!S.slots.A) return;
    updA(); updB();
    $("ab-a").classList.toggle("on", S.listening === "A");
    $("ab-b").classList.toggle("on", S.listening === "B");
    $("ab-a-sum").textContent = summary("A");
    $("ab-b-sum").textContent = summary("B");
    $("listen-l").textContent = S.listening;
    $("listen-l").classList.toggle("b", S.listening === "B");
    focusSeg.set(S.keys.mode);
  });

  // dev view diagnostics
  const lvl = $("lvl");
  const LV = ["IN L", "IN R", "OUT L", "OUT R"].map(n => {
    lvl.appendChild(h("span", "", n));
    const bar = h("div", "bar"), i = h("i");
    bar.appendChild(i); lvl.appendChild(bar);
    const db = h("span", "db", "—"); lvl.appendChild(db);
    return { i, db };
  });
  const dbs = x => (x > 0 ? 20 * Math.log10(x) : -Infinity);
  const dbTxt = x => (x > 0 ? dbs(x).toFixed(1) : "−∞");
  const barW = x => Math.max(0, Math.min(100, (dbs(x) + 60) / 66 * 100));   // -60 .. +6 dBFS
  function kv(root, pairs) {
    root.innerHTML = "";
    for (const [k, v, cls] of pairs) { root.appendChild(h("span", "", k)); root.appendChild(h("span", cls || "", v)); }
  }
  function renderDiag() {
    const m = S.meters;
    if (!m) {
      kv($("solver"), [["status", "no audio processed yet", "dim"]]);
      kv($("engine"), [["status", "not processing", "dim"]]);
      return;
    }
    const live = metersLive();
    [m.in[0], m.in[1], m.pk[0], m.pk[1]].forEach((x, k) => {
      LV[k].i.style.width = (live ? barW(x) : 0) + "%";
      LV[k].db.textContent = live ? dbTxt(x) + " / " + dbTxt(k < 2 ? m.inr[k] : m.rms[k - 2]) : "—";
    });
    $("solver-src").textContent = live ? "since the stage's reset" : "last known (not processing)";
    const s = m.s, a = m.a;
    kv($("solver"), [
      ["Newton it / sample, mean", s.samples ? (s.it / s.samples).toFixed(3) : "—"],
      ["max of one sample", String(s.max)],
      ["bound", a.valve === META.valve12AX7 ? "50 (cap)" : "≤ 150 (3 × 50)", "dim"],
      ["non-converged", String(s.nc), s.nc ? "warn" : ""],
      ["restarted (grid path)", a.valve === META.valve12AX7 ? "—" : String(s.rs)],
      ["out of law", a.valve === META.valve12AX7 ? "—" : String(s.ol), s.ol ? "warn" : ""],
      ["non-finite in / out", `${s.nfi} / ${s.nfo}`, s.nfi || s.nfo ? "warn" : ""],
      ["recoveries", String(s.rec), s.rec ? "warn" : ""],
    ]);
    const os = osFactor(a.valve, a.quality, a.fs);
    kv($("engine"), [
      ["status", live ? "processing" : m.run === 0 ? "stopped (not prepared)" : "no audio for a moment", live ? "" : "dim"],
      ["valve", a.valve === META.valve12AX7 ? "12AX7 DK" : "6AS6 DK"],
      ["mode · bias", a.valve === META.valve12AX7 ? "—" : `${["P1", "T", "P2"][a.mode]} · ${a.bias6.toFixed(3)} mA` + (a.exp ? " · experimental" : ""), a.exp ? "warn" : ""],
      ["oversampling", os + "×"],
      ["internal rate", a.fs ? (a.fs * os / 1000).toFixed(1) + " kHz" : "—"],
      ["resampler", resamplerText(a.valve)],
      ["latency (reported)", `${a.lat} smp @ ${(a.fs / 1000).toFixed(1)} kHz`],
      ["CPU, % of one core", "planned (M1 timing: #143)", "dim"],
    ]);
  }

  // ---- footer ------------------------------------------------------------------------------------------------------
  $("f-ver").textContent = `v${META.version} test build · inspired by classic valve distortion units`;
  onChange(() => {
    const leg = legacy(), q = plain("quality");
    $("f-path").textContent = leg ? "12AX7 DK (legacy)" : `6AS6 · ${["P1", "T", "P2 exp"][plain("mode6")]}`;
    $("f-q").textContent = qText(plain("valve"), q);
    $("f-rs").textContent = resamplerText(plain("valve"));
    const m = S.meters;
    $("f-rate").innerHTML = m && metersLive() ? `${(m.a.fs / 1000).toFixed(1)} kHz · latency <b>${m.a.lat} smp</b>` : "not processing";
    const dot = $("f-dot");
    dot.classList.toggle("off", S.norm[ID.bypass] >= 0.5);
    dot.classList.toggle("warn", !leg && plain("mode6") === META.modeP2);
    renderDiag();
  });

  // ---- views, size, scale -------------------------------------------------------------------------------------------
  let scale = 1;
  const plugin = $("plugin"), root = $("root");
  const viewSeg = $("viewseg");
  viewSeg.querySelectorAll("b").forEach(b => b.addEventListener("click", () => setView(b.dataset.view)));
  function layout() {
    const [bw, bh] = VIEWS[S.view];
    scale = Math.min(innerWidth / bw, innerHeight / bh) || 1;
    root.style.transform = `translate(${Math.max(0, (innerWidth - bw * scale) / 2)}px, ${Math.max(0, (innerHeight - bh * scale) / 2)}px) scale(${scale})`;
  }
  function requestSize() {
    const [bw, bh] = VIEWS[S.view];
    return host.resize(Math.round(bw * S.zoom), Math.round(bh * S.zoom));
  }
  function setView(v) {
    if (!VIEWS[v]) return;
    S.view = v;
    plugin.classList.toggle("user", v === "user");
    plugin.classList.toggle("dev", v === "dev");
    viewSeg.querySelectorAll("b").forEach(b => b.classList.toggle("on", b.dataset.view === v));
    $("tagline").textContent = v === "dev" ? "Valve distortion · lab bench" : "Valve distortion";
    layout();
    requestSize();
    changed();
    saveSoon();
  }
  addEventListener("resize", layout);

  // ---- meters animation ----------------------------------------------------------------------------------------------
  let lastT = performance.now(), wasLive = false;
  function frame(t) {
    const dt = Math.min(0.1, (t - lastT) / 1000);
    lastT = t;
    const live = metersLive();
    if (live !== wasLive) { wasLive = live; changed(); }   // the cards and the footer follow live <-> stale
    const m = live ? S.meters : null;               // stale or stopped: the needle and the ladder fall to silence
    const src = S.msrc === "in";
    const rms = m ? Math.max(src ? m.inr[0] : m.rms[0], src ? m.inr[1] : m.rms[1]) : 0;
    vu.step(rms, dt);
    const hold = ladder.step(m ? (src ? m.in : m.pk) : [0, 0], dt);
    $("u-peak-val").textContent = Math.max(hold[0], hold[1]) > -120 ? Math.max(hold[0], hold[1]).toFixed(1) + " dBFS" : "";
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  // ---- UI state (per plugin instance; not in the saved session) -----------------------------------------------------
  // Saved on every change, not after a delay: closing the editor right after a change must not lose it (only a change
  // still in WebKit's message queue when the view goes away can be lost). The state is a few kB.
  // The listening slot is already in step with the host (syncSlot on every edit and host change), so this never
  // snapshots: a save in the middle of a slot switch must not catch half-applied values.
  function saveSoon() {
    host.setUiState(JSON.stringify({ v: 1, view: S.view, zoom: S.zoom, msrc: S.msrc, slots: S.slots, listening: S.listening, notes: S.notes }));
  }

  // ---- text focus (key-focus policy, map_webui.h) ------------------------------------------------------------------
  const isText = e => e && (e.tagName === "TEXTAREA" || (e.tagName === "INPUT" && e.type === "text") || e.isContentEditable);
  document.addEventListener("pointerdown", e => {
    if (isText(e.target)) { host.textFocus(true); setTimeout(() => e.target.focus(), 0); }
    else if (isText(document.activeElement)) document.activeElement.blur();
  }, true);
  document.addEventListener("focusin", e => { if (isText(e.target)) host.textFocus(true); });
  document.addEventListener("focusout", e => { if (isText(e.target) && !isText(e.relatedTarget)) host.textFocus(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && isText(e.target)) e.target.blur(); });

  // ---- host -> page ------------------------------------------------------------------------------------------------
  window.gyre = {
    onHost(msg) {
      if (msg.p) for (const [id, n] of msg.p) {
        if (id < 0 || id >= PARAMS.length || !(n >= 0 && n <= 1)) continue;
        if (activeDrag && id === activeDrag.id()) continue;   // the drag owns the value; the echo would fight it
        S.norm[id] = n;
        syncSlot(id);
      }
      if (msg.m) {
        if (!S.meters || msg.m.w !== S.meters.w) S.meterAt = performance.now();
        S.meters = msg.m;
      }
      if (msg.keys) S.keys = msg.keys;
      if (msg.p || msg.keys || msg.m) changed();
    },
    blurText() { if (isText(document.activeElement)) document.activeElement.blur(); },
    endDrag: () => endActiveDrag("native"),
    // the native side, before WebKit gets the event (map_webui.mm): a new press ends any drag; a release too
    nativePress(id, hw) {
      press.id = id; press.down = true; press.hw = !!hw; press.drags = 0;
      endActiveDrag("next press (its release was lost)");
    },
    nativeRelease() { press.down = false; endActiveDrag("native release (WebKit had not ended it)"); },
    nativeDragged() { press.drags++; },
    setTrace(on) { tracing = !!on; },
    // for tests and the inspector
    state: S, param: id => S.norm[id], setView, plain, metersLive, dragging: () => !!activeDrag, osFactor,
    presets: PRESETS, presetMatch, selectPreset,
  };

  // ---- start ----------------------------------------------------------------------------------------------------------
  (async () => {
    let st = null;
    try { const s = await host.uiState(); st = s ? JSON.parse(s) : null; } catch (_) { st = null; }
    if (st && st.v === 1) {
      if (ZOOMS.includes(st.zoom)) S.zoom = st.zoom;
      if (st.msrc === "in" || st.msrc === "out") S.msrc = st.msrc;
      if (st.slots && st.slots.A && st.slots.B) S.slots = st.slots;
      if (st.listening === "A" || st.listening === "B") S.listening = st.listening;
      if (st.notes) S.notes = st.notes;
    }
    await host.ready();
    // the first parameter push arrives on the next tick; then the slots start from the live values
    setTimeout(() => {
      if (!S.slots.A || !S.slots.B) S.slots = { A: snapshot(), B: snapshot() };
      S.slots[S.listening] = snapshot();
      // a browser review can open a view or panel by URL hash (#dev, #settings, #presets, #about); the plugin never navigates
      const hash = native ? "" : location.hash.slice(1);
      setView(hash === "dev" ? "dev" : st && VIEWS[st.view] ? st.view : "user");
      if (hash === "settings") openPop(true);
      if (hash === "presets") openPresets(true);
      if (hash === "about") { $("about").classList.add("open"); $("scrim").classList.add("open"); }
      document.documentElement.classList.add("ready");
    }, 80);
    layout();
    changed();
  })();
})();
