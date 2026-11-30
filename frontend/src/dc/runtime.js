import { createElement, Fragment } from "react";
import { SystemHealth, SidebarLive } from "../components/SystemHealth.jsx";
import { HybridWaveform } from "../components/HybridWaveform.jsx";
import { AiTraceSlot } from "../components/AIPipelineTrace.jsx";
import { AIThinkingStepper } from "../components/AIThinkingStepper.jsx";
import { VoiceWaveIndicator } from "../components/VoiceWaveIndicator.jsx";
import { NeuralBackdrop } from "../components/NeuralBackdrop.jsx";
import { CountUp } from "../components/CountUp.jsx";
import { PipeCount } from "../components/PipeCount.jsx";
import { ProcShow } from "../components/ProcessTheater.jsx";
import { VoiceAgent } from "../components/VoiceAgent.jsx";
import { DenoiseStudio } from "../components/DenoiseStudio.jsx";
import { IncomingTable, LiveJobs } from "../components/LiveBoard.jsx";
import { StudioLive } from "../components/StudioLive.jsx";
import { WhoIni, WhoName } from "../components/WhoName.jsx";


const files = import.meta.glob("../design/*.dc.html", { query: "?raw", import: "default", eager: true });

const byName = {};
for (const [path, raw] of Object.entries(files)) {
  const name = path.split("/").pop().replace(/\.dc\.html$/, "");
  byName[name] = raw;
}

export function designRaw(name) {
  const raw = byName[name];
  if (!raw) throw new Error("Dizayn topilmadi: " + name);
  return raw;
}

export function designScript(raw) {
  const m = raw.match(/<script type="text\/x-dc"[\s\S]*?>([\s\S]*?)<\/script>/);
  if (!m) throw new Error("DC mantiq topilmadi");
  return m[1];
}

export function designBody(raw) {
  const m = raw.match(/<x-dc>([\s\S]*)<\/x-dc>/);
  return m ? m[1] : raw;
}

export class DCLogic {
  constructor(props) {
    this.props = props || {};
    this.state = {};
  }
  setState(patch, cb) {
    const prev = this.state;
    const next = typeof patch === "function" ? patch(this.state) : patch;
    this.state = { ...this.state, ...(next || {}) };
    if (typeof this.componentDidUpdate === "function") {
      try { this.componentDidUpdate({}, prev); } catch (err) { console.error(err); }
    }
    if (this.__refresh) this.__refresh();
    if (typeof cb === "function") cb();
  }
}

export function createLogic(source, props) {
  const factory = new Function("DCLogic", source + "\nreturn Component;");
  const Cls = factory(DCLogic);
  return new Cls(props || {});
}

const HREF = {
  "#rahbar": "/",
  "Main.dc.html": "/v1-home",
  "Analyst.dc.html": "/analyst",
  "Reports.dc.html": "/reports",
  "Inbox.dc.html": "/monitoring",
  "AIStudio.dc.html": "/studio",
  "Denoise.dc.html": "/denoise",
  "OCR.dc.html": "/ocr",
  "RagChat.dc.html": "/chat",
  "Glossary.dc.html": "/glossary",
  "Admin.dc.html": "/admin",
  "#bilim": "/admin?tab=kb",
  "Settings.dc.html": "/settings",
  "Material.dc.html": "/material/demo",
  "Login.dc.html": "/login",
  "Pipeline.dc.html": "/pipeline",
  "#tarjimon": "/tarjimon",
};

export const TARJIMON_URL = import.meta.env.VITE_TARJIMON_URL || "http://127.0.0.1:5173/embed";

const FILE_BY_PATH = {
  "/v1-home": "Main.dc.html",
  "/documents": "Main.dc.html",
  "/analyst": "Analyst.dc.html",
  "/reports": "Reports.dc.html",
  "/monitoring": "Inbox.dc.html",
  "/studio": "AIStudio.dc.html",
  "/denoise": "Denoise.dc.html",
  "/ocr": "OCR.dc.html",
  "/chat": "RagChat.dc.html",
  "/glossary": "Glossary.dc.html",
  "/admin": "Admin.dc.html",
  "/settings": "Settings.dc.html",
  "/login": "Login.dc.html",
  "/pipeline": "Pipeline.dc.html",
};

export function fileForPath(pathname, search = "") {
  if (pathname === "/admin" && new URLSearchParams(search).get("tab") === "kb") return "#bilim";
  if (pathname === "/tarjimon" || pathname === "/translate") return "#tarjimon";
  if (FILE_BY_PATH[pathname]) return FILE_BY_PATH[pathname];
  if (pathname.startsWith("/material")) return "Material.dc.html";
  return "";
}

let navigateImpl = () => {};
let beforeNav = null;

export function setNavigator(fn) { navigateImpl = fn; }
export function setBeforeNav(fn) { beforeNav = fn; }

const fnCache = new Map();

function evalExpr(expr, scope) {
  const src = String(expr || "").trim();
  if (!src) return undefined;
  let fn = fnCache.get(src);
  if (!fn) {
    try {
      fn = new Function("scope", "with (scope) { return (" + src + "); }");
    } catch (err) {
      return undefined;
    }
    fnCache.set(src, fn);
  }
  try { return fn(scope || {}); } catch (err) { return undefined; }
}

function evalAttr(raw, scope) {
  if (raw == null) return undefined;
  const re = /\{\{([\s\S]*?)\}\}/g;
  const matches = [...String(raw).matchAll(re)];
  if (!matches.length) return raw;
  if (matches.length === 1 && matches[0][0] === String(raw).trim()) return evalExpr(matches[0][1], scope);
  return String(raw).replace(re, (_, e) => {
    const v = evalExpr(e, scope);
    return v == null ? "" : String(v);
  });
}

function truthy(v) {
  return !(v === false || v === "false" || v === 0 || v === "0" || v == null || v === "");
}

function cssToObj(css) {
  const out = {};
  if (!css || typeof css !== "string") return out;
  css.split(";").forEach((part) => {
    const i = part.indexOf(":");
    if (i < 0) return;
    const k = part.slice(0, i).trim();
    const v = part.slice(i + 1).trim();
    if (!k || !v) return;
    if (k.startsWith("--")) out[k] = v;
    else out[k.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = v;
  });
  return out;
}

const CAMEL = {
  class: "className",
  for: "htmlFor",
  tabindex: "tabIndex",
  readonly: "readOnly",
  maxlength: "maxLength",
  minlength: "minLength",
  colspan: "colSpan",
  rowspan: "rowSpan",
  cellpadding: "cellPadding",
  cellspacing: "cellSpacing",
  viewbox: "viewBox",
  preserveaspectratio: "preserveAspectRatio",
  spellcheck: "spellCheck",
  autocomplete: "autoComplete",
  autocapitalize: "autoCapitalize",
  contenteditable: "contentEditable",
  inputmode: "inputMode",
  crossorigin: "crossOrigin",
  srcset: "srcSet",
  datetime: "dateTime",
  formaction: "formAction",
  autofocus: "autoFocus",
  autoplay: "autoPlay",
  playsinline: "playsInline",
  novalidate: "noValidate",
  referrerpolicy: "referrerPolicy",
  allowfullscreen: "allowFullScreen",
};

const EV = {
  onclick: "onClick",
  ondoubleclick: "onDoubleClick",
  onchange: "onChange",
  oninput: "onInput",
  onkeydown: "onKeyDown",
  onkeyup: "onKeyUp",
  onkeypress: "onKeyPress",
  onscroll: "onScroll",
  onmouseenter: "onMouseEnter",
  onmouseleave: "onMouseLeave",
  onmouseover: "onMouseOver",
  onmouseout: "onMouseOut",
  onmouseup: "onMouseUp",
  onmousedown: "onMouseDown",
  onfocus: "onFocus",
  onblur: "onBlur",
  onsubmit: "onSubmit",
  oncontextmenu: "onContextMenu",
  ondragover: "onDragOver",
  ondragenter: "onDragEnter",
  ondragleave: "onDragLeave",
  ondrop: "onDrop",
};

const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"]);
const BOOL = new Set(["checked", "disabled", "open", "hidden", "selected", "multiple", "readOnly", "autoFocus", "webkitdirectory", "directory", "controls", "playsInline", "muted", "loop", "autoPlay"]);

function reactName(name) {
  const lower = name.toLowerCase();
  if (lower === "class") return "className";
  if (lower.startsWith("aria-") || lower.startsWith("data-")) return lower;
  if (CAMEL[lower]) return CAMEL[lower];
  if (EV[lower]) return EV[lower];
  if (lower.includes("-")) return lower.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  return lower;
}

function follow(href) {
  const path = HREF[href];
  if (!path) return;
  const go = () => navigateImpl(path);
  if (beforeNav) {
    Promise.resolve(beforeNav(href)).then(go, go);
  } else go();
}

function childScope(parent, key, val) {
  const o = Object.create(parent || {});
  o[key] = val;
  return o;
}

const domCache = new Map();

function parsed(html) {
  let node = domCache.get(html);
  if (!node) {
    const doc = new DOMParser().parseFromString('<div id="r">' + html + "</div>", "text/html");
    node = doc.getElementById("r");
    domCache.set(html, node);
  }
  return node;
}

function walk(nodes, scope, prefix) {
  const out = [];
  nodes.forEach((node, i) => {
    const key = prefix + "." + i;
    if (node.nodeType === 3) {
      const text = evalAttr(node.textContent, scope);
      if (text == null) return;
      const s = String(text);
      if (!s.replace(/\u00a0/g, " ").trim()) return;
      out.push(s);
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName.toLowerCase();
    const kind = tag === "sc-if" || (tag === "template" && node.getAttribute("data-dc") === "if")
      ? "if"
      : tag === "sc-for" || (tag === "template" && node.getAttribute("data-dc") === "for")
        ? "for"
        : "";
    const kids = tag === "template" && node.content ? [...node.content.childNodes] : [...node.childNodes];
    if (kind === "if") {
      const val = evalAttr(node.getAttribute("value"), scope);
      if (truthy(val)) out.push(...walk(kids, scope, key));
      return;
    }
    if (kind === "for") {
      const list = evalAttr(node.getAttribute("list"), scope) || [];
      const as = node.getAttribute("as") || "item";
      if (!Array.isArray(list)) return;
      list.forEach((item, j) => {
        out.push(createElement(Fragment, { key: key + "-" + j }, walk(kids, childScope(scope, as, item), key + "-" + j)));
      });
      return;
    }
    if (tag === "helmet") {
      out.push(...walk(node.childNodes, scope, key));
      return;
    }
    if (tag === "link") return;
    if (tag === "sys-health") {
      out.push(createElement(SystemHealth, { key }));
      return;
    }
    if (tag === "sys-live") {
      out.push(createElement(SidebarLive, { key }));
      return;
    }
    if (tag === "voice-agent") {
      out.push(createElement(VoiceAgent, { key }));
      return;
    }
    if (tag === "denoise-studio") {
      out.push(createElement(DenoiseStudio, { key }));
      return;
    }
    if (tag === "live-jobs") {
      out.push(createElement(LiveJobs, { key }));
      return;
    }
    if (tag === "incoming-table") {
      out.push(createElement(IncomingTable, { key }));
      return;
    }
    if (tag === "studio-live") {
      out.push(createElement(StudioLive, { key }));
      return;
    }
    if (tag === "who-name") {
      out.push(createElement(WhoName, { key }));
      return;
    }
    if (tag === "who-ini") {
      out.push(createElement(WhoIni, { key }));
      return;
    }
    if (tag === "proc-show") {
      out.push(createElement(ProcShow, { key, kind: evalAttr(node.getAttribute("kind"), scope) || "audio", board: evalAttr(node.getAttribute("board"), scope) || null }));
      return;
    }
    if (tag === "ai-trace") {
      out.push(createElement(AiTraceSlot, { key, kind: evalAttr(node.getAttribute("kind"), scope) || "audio" }));
      return;
    }
    if (tag === "ai-steps") {
      out.push(createElement(AIThinkingStepper, { key }));
      return;
    }
    if (tag === "voice-wave") {
      out.push(createElement(VoiceWaveIndicator, { key, active: evalAttr(node.getAttribute("active"), scope) }));
      return;
    }
    if (tag === "neural-bg") {
      out.push(createElement(NeuralBackdrop, { key }));
      return;
    }
    if (tag === "count-up") {
      out.push(createElement(CountUp, { key, n: evalAttr(node.getAttribute("n"), scope), ink: node.getAttribute("ink") || "" }));
      return;
    }
    if (tag === "pipe-count") {
      out.push(createElement(PipeCount, { key }));
      return;
    }
    if (tag === "hybrid-wave") {
      const read = (name) => evalAttr(node.getAttribute(name), scope);
      const num = (name, fallback) => {
        const value = read(name);
        const n = typeof value === "number" ? value : parseFloat(value);
        return Number.isFinite(n) ? n : fallback;
      };
      const fn = (name) => { const value = read(name); return typeof value === "function" ? value : undefined; };
      const list = (name) => { const value = read(name); return Array.isArray(value) ? value : []; };
      out.push(createElement(HybridWaveform, {
        key,
        mode: read("mode") || "hybrid",
        noiseLabel: read("noiselabel") || "Shovqin",
        onMode: fn("onmode"),
        showModes: truthy(read("showmodes")),
        chart: read("chart") || "",
        showCharts: truthy(read("showcharts")),
        onChart: fn("onchart"),
        height: num("height", 120),
        duration: num("duration", 60),
        current: num("current", 0),
        seed: read("seed") || "lingvo",
        src: read("src") || "",
        cuts: list("cuts"),
        markers: list("markers"),
        onSeek: fn("onseek"),
        onMarker: fn("onmarker"),
      }));
      return;
    }
    out.push(element(node, scope, key));
  });
  return out;
}

function element(node, scope, key) {
  const tag = node.tagName.toLowerCase();
  if (tag === "style") return createElement("style", { key }, node.textContent || "");
  const props = { key };
  let userClick = null;
  for (const attr of node.attributes) {
    const raw = attr.value;
    const had = raw.includes("{{");
    const name = reactName(attr.name);
    if (name === "ref") {
      const fn = evalAttr(raw, scope);
      if (typeof fn === "function") props.ref = fn;
      continue;
    }
    if (EV[attr.name.toLowerCase()] || name.startsWith("on")) {
      const fn = evalAttr(raw, scope);
      if (typeof fn === "function") {
        if (name === "onClick") userClick = fn;
        else props[name] = fn;
      }
      continue;
    }
    if (name === "style") {
      const v = evalAttr(raw, scope);
      props.style = cssToObj(typeof v === "string" ? v: "");
      continue;
    }
    if (BOOL.has(name) || BOOL.has(attr.name.toLowerCase())) {
      const v = had ? evalAttr(raw, scope) : raw;
      const on = had ? truthy(v) : !(v === "false" || v === "0");
      props[name] = on;
      continue;
    }
    const v = evalAttr(raw, scope);
    if (typeof v === "function") continue;
    props[name] = v == null ? "" : typeof v === "object" ? String(v) : v;
  }
  if (tag === "a" && HREF[props.href]) {
    const href = props.href;
    props.href = HREF[href];
    props.onClick = (e) => {
      e.preventDefault();
      if (userClick) userClick(e);
      follow(href);
    };
  } else if (userClick) {
    props.onClick = userClick;
  }
  if ((tag === "input" || tag === "textarea") && "value" in props && !props.onChange && !props.onInput) {
    props.defaultValue = props.value ?? "";
    delete props.value;
  }
  if (tag === "input" && "checked" in props && !props.onChange) {
    props.defaultChecked = !!props.checked;
    delete props.checked;
  }
  if (props.contentEditable != null) props.suppressContentEditableWarning = true;
  if (tag === "input" && node.hasAttribute("webkitdirectory")) {
    props.ref = (el) => {
      if (!el) return;
      el.webkitdirectory = true;
      el.setAttribute("webkitdirectory", "");
    };
  }
  if (VOID.has(tag)) return createElement(tag, props);
  return createElement(tag, props, walk(node.childNodes, scope, key));
}

export function renderTemplate(html, scope) {
  return walk(parsed(html).childNodes, scope || {}, "n");
}

const ACTIVE = "display: flex; align-items: center; gap: 11px; padding: 9px 10px 9px 8px; border-radius: 6px; color: var(--text-primary, #0F172A); background: color-mix(in srgb, var(--bg-surface, #fff) 70%, var(--text-primary, #0F172A) 12%); box-shadow: inset 3px 0 0 #2563EB; text-decoration: none; font-size: 14px; font-weight: 600";
const IDLE = "display: flex; align-items: center; gap: 11px; padding: 9px 10px; border-radius: 6px; color: var(--text-secondary, #475467); text-decoration: none; font-size: 14px";

export function shellAside(mainRaw, activeFile) {
  const body = designBody(mainRaw);
  const doc = new DOMParser().parseFromString('<div id="r">' + body + "</div>", "text/html");
  const aside = doc.querySelector("aside");
  if (!aside) return "";
  aside.querySelectorAll("a.nav").forEach((a) => {
    const on = a.getAttribute("href") === activeFile;
    [...a.children].forEach((ch) => {
      const st = ch.getAttribute("style") || "";
      if (st.includes("width: 6px") && st.includes("height: 6px")) ch.remove();
    });
    if (on) {
      a.setAttribute("aria-current", "page");
      a.setAttribute("style", ACTIVE);
      const group = a.closest("details");
      if (group) group.setAttribute("open", "true");
    } else {
      a.removeAttribute("aria-current");
      a.setAttribute("style", IDLE);
    }
  });
  aside.classList.add("app-side");
  const live = doc.createElement("sys-live");
  const panel = aside.querySelector(".xs-panel") || aside;
  panel.appendChild(live);
  return aside.outerHTML;
}

function dcControlTags(html) {
  return html
    .replace(/<sc-for\b/gi, '<template data-dc="for"')
    .replace(/<\/sc-for>/gi, "</template>")
    .replace(/<sc-if\b/gi, '<template data-dc="if"')
    .replace(/<\/sc-if>/gi, "</template>");
}

export function pageHtml(raw, name) {
  const doc = new DOMParser().parseFromString('<div id="r">' + dcControlTags(designBody(raw)) + "</div>", "text/html");
  const root = doc.getElementById("r");
  root.querySelectorAll("aside").forEach((a) => {
    if (a.querySelector('nav[aria-label="Asosiy menyu"]')) a.remove();
  });
  root.querySelectorAll("link").forEach((l) => l.remove());
  if (name === "Admin") {
    const main = root.querySelector("main");
    if (main) {
      const slot = doc.createElement("sys-health");
      main.appendChild(slot);
    }
  }
  return root.innerHTML;
}
