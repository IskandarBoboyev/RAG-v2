import { useEffect, useRef, useState } from "react";
import { geoGraticule10, geoMercator, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import atlas from "world-atlas/countries-50m.json";
import { countryName, rowCountry, scriptCyr, topicFrom } from "./countryModel.js";
import { flowPath, placeBranches, sparksFor } from "./flowLayout.js";

export const COUNTRIES = [
  { code: "AF", name: "Afgʻoniston", color: "#e6a95c" },
  { code: "TJ", name: "Tojikiston", color: "#9d7ff2" },
  { code: "KG", name: "Qirgʻiziston", color: "#4fd1a5" },
  { code: "KZ", name: "Qozogʻiston", color: "#56b4f5" },
  { code: "TM", name: "Turkmaniston", color: "#e07a9b" },
];

const WIDTH = 1200;
const HEIGHT = 700;
const collection = feature(atlas, atlas.objects.countries);
const byId = new Map(collection.features.map((item) => [String(item.id), item]));
const CORE_IDS = ["860", "398", "417", "762", "795", "004"];
const coreFeatures = CORE_IDS.map((id) => byId.get(id)).filter(Boolean);
const projection = geoMercator().fitExtent(
  [[40, 28], [WIDTH - 40, HEIGHT - 28]],
  { type: "FeatureCollection", features: coreFeatures },
);
const draw = geoPath(projection);
const graticule = draw(geoGraticule10());

function project(lonlat) {
  const point = projection(lonlat);
  return point ? { x: point[0], y: point[1] } : { x: WIDTH / 2, y: HEIGHT / 2 };
}

const PLACES = {
  UZ: [69.2401, 41.2995],
  KZ: [71.47, 51.16],
  KG: [74.57, 42.87],
  TJ: [68.77, 38.56],
  TM: [58.38, 37.95],
  AF: [69.17, 34.53],
};
const TASHKENT = project(PLACES.UZ);
const LABEL_NUDGE = { KZ: [8, -72], KG: [88, -28], TJ: [-46, 64], TM: [-108, 18], AF: [28, 78], UZ: [0, 42] };
const MAP_NODES = Object.fromEntries(COUNTRIES.map((country) => [country.code, project(PLACES[country.code])]));
const GRAPH_CORE = { x: 600, y: 340 };
const GRAPH_ANGLE = { KZ: -90, KG: -18, TJ: 54, AF: 126, TM: 198 };

function polar(angle, radius, origin) {
  const rad = (angle * Math.PI) / 180;
  return { x: origin.x + Math.cos(rad) * radius, y: origin.y + Math.sin(rad) * radius };
}

function outward(node, core, distance) {
  const dx = node.x - core.x;
  const dy = node.y - core.y;
  const len = Math.hypot(dx, dy) || 1;
  return { x: node.x + (dx / len) * distance, y: node.y + (dy / len) * distance };
}

const FLOW_CODES = new Set(["AF", "TJ", "KG", "KZ", "TM"]);

function flowCurve(from, to) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len;
  const ny = dx / len;
  const lift = Math.min(64, len * 0.16);
  return "M " + from.x + " " + from.y
    + " C " + (from.x + dx * 0.34 + nx * lift) + " " + (from.y + dy * 0.34 + ny * lift)
    + ", " + (from.x + dx * 0.68 + nx * lift * 0.28) + " " + (from.y + dy * 0.68 + ny * lift * 0.28)
    + ", " + to.x + " " + to.y;
}

function fileName(row) {
  return String(row?.file || row?.file_name || row?.kind || "");
}

function fileKind(row) {
  const name = fileName(row);
  if (/\.(wav|mp3|m4a|ogg)$/i.test(name) || /audio/i.test(name)) return "Audio";
  if (/\.(png|jpe?g|webp|gif)$/i.test(name) || /rasm|image/i.test(name)) return "Rasm";
  if (/\.pdf$/i.test(name)) return "PDF";
  if (/\.docx?$/i.test(name)) return "DOCX";
  return "Matn";
}

function litMatch(topic, lit) {
  const id = String(topic?.id || "").replace(/^in-/, "");
  const ids = lit?.ids || [];
  if (id && ids.some((item) => String(item).replace(/^in-/, "") === id)) return true;
  const file = topic?.file || "";
  return Boolean(file && (lit?.files || []).includes(file));
}

function netGroups(rows) {
  const audio = [];
  const pdf = [];
  const docs = [];
  (rows || []).forEach((row) => {
    const name = fileName(row);
    if (/\.(wav|mp3|m4a|ogg)$/i.test(name) || /audio/i.test(name)) audio.push(row);
    else if (/\.pdf$/i.test(name) || /tahlil/i.test(name)) pdf.push(row);
    else docs.push(row);
  });
  return [
    { id: "docs", label: "Hujjatlar", rows: docs },
    { id: "audio", label: "Audio", rows: audio },
    { id: "pdf", label: "Tahlil / PDF", rows: pdf },
  ].filter((group) => group.rows.length);
}

function netLeaf(row, code) {
  const topic = topicFrom(row) || {
    key: String(row?.id || row?.file || Math.random()),
    id: String(row?.id || "").replace(/^in-/, ""),
    title: row?.file || "Material",
    file: row?.file || "",
    summary: row?.summary || "",
    summaryUz: row?.summary_uz || "",
    text: "",
    created: row?.created_at || "",
    kind: "",
  };
  return { ...topic, country: topic.country || code };
}

function pointInSvg(svg, el) {
  if (!svg || !el) return null;
  const root = svg.getBoundingClientRect();
  const box = el.getBoundingClientRect();
  if (!root.width || !root.height || !box.width || !box.height) return null;
  return {
    x: +((box.left + box.width / 2) - root.left).toFixed(2),
    y: +((box.top + box.height / 2) - root.top).toFixed(2),
  };
}

function portVisible(el, frame) {
  if (!el || !frame) return false;
  const box = el.getBoundingClientRect();
  const view = frame.getBoundingClientRect();
  return box.bottom >= view.top - 1 && box.top <= view.bottom + 1 && box.right >= view.left && box.left <= view.right;
}

function measuredCurve(from, to) {
  const dx = to.x - from.x;
  return "M " + from.x + " " + from.y
    + " C " + (from.x + dx * 0.46) + " " + from.y
    + ", " + (to.x - dx * 0.46) + " " + to.y
    + ", " + to.x + " " + to.y;
}

function NetRadar({ rich, portRef }) {
  return (
    <div className={"exec-net-radar" + (rich ? " is-rich" : "")} aria-hidden="true">
      <i className="exec-net-aura" />
      <i className="exec-net-sweep" />
      <svg viewBox="0 0 160 160">
        <defs>
          <radialGradient id="exec-orb-hot" cx="50%" cy="42%" r="60%">
            <stop offset="0%" stopColor="#fef3c7" />
            <stop offset="58%" stopColor="#fbbf24" />
            <stop offset="100%" stopColor="#b45309" />
          </radialGradient>
          <radialGradient id="exec-orb-cool" cx="50%" cy="42%" r="60%">
            <stop offset="0%" stopColor="#e0f2fe" />
            <stop offset="55%" stopColor="#38bdf8" />
            <stop offset="100%" stopColor="#0369a1" />
          </radialGradient>
        </defs>
        <circle className="exec-net-shell" cx="80" cy="80" r="56" />
        <circle className="exec-net-sonar" cx="80" cy="80" r="56" />
        <circle className="exec-net-sonar s2" cx="80" cy="80" r="56" />
        <circle className="exec-net-sonar s3" cx="80" cy="80" r="56" />
        <circle className="exec-net-ticks" cx="80" cy="80" r="40" />
        <circle className="exec-net-orb" cx="80" cy="80" r="10" fill={rich ? "url(#exec-orb-hot)" : "url(#exec-orb-cool)"} />
      </svg>
      <i className="exec-net-port" data-port="core-out" ref={portRef} />
    </div>
  );
}

function NetStage({ code, rows, onAnalyze, catHint, lit }) {
  const hostRef = useRef(null);
  const svgRef = useRef(null);
  const coreRef = useRef(null);
  const catIn = useRef({});
  const catOut = useRef({});
  const docRefs = useRef({});
  const groups = netGroups(rows);
  const [cat, setCat] = useState(groups[0]?.id || "");
  const [lines, setLines] = useState([]);
  const [hot, setHot] = useState("");
  const [flowing, setFlowing] = useState(false);
  const active = groups.find((group) => group.id === cat) || groups[0];
  const leaves = (active?.rows || []).map((row) => netLeaf(row, code));
  const name = countryName(code);
  const groupKey = groups.map((group) => group.id).join(",");
  const rich = rows.length >= 7;
  const netLive = rows.length
    ? "Tarmoq: " + name + " tanlangan, " + groups.length + " kategoriya, " + rows.length + " hujjat ochiq, faol: " + (active?.label || "—")
    : "Tarmoq: " + name + " tanlangan, 0 kategoriya, 0 hujjat ochiq";

  useEffect(() => {
    if (!groups.some((group) => group.id === cat)) setCat(groups[0]?.id || "");
  }, [groupKey, code]);

  useEffect(() => {
    setFlowing(false);
    const timer = window.setTimeout(() => setFlowing(true), 440);
    return () => window.clearTimeout(timer);
  }, [code, cat]);

  useEffect(() => {
    const id = catHint?.id;
    if (id && groups.some((group) => group.id === id)) setCat(id);
  }, [catHint?.n, groupKey]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !rows.length) {
      setLines([]);
      return undefined;
    }
    let frame = 0;
    let stop = false;
    const measure = () => {
      if (stop) return;
      const svg = svgRef.current;
      if (!svg) return;
      const vx = Math.max(1, svg.clientWidth);
      const vy = Math.max(1, svg.clientHeight);
      svg.setAttribute("viewBox", "0 0 " + vx + " " + vy);
      const from = pointInSvg(svg, coreRef.current);
      const next = [];
      groups.forEach((group, index) => {
        const to = pointInSvg(svg, catIn.current[group.id]);
        if (from && to) {
          next.push({
            key: "c-" + group.id,
            d: measuredCurve(from, to),
            role: group.id === active?.id ? "spine" : "idle",
            delay: index * 0.2,
            x: to.x,
            y: to.y,
          });
        }
      });
      const origin = pointInSvg(svg, catOut.current[active?.id || ""]);
      const scroller = host.querySelector(".exec-net-docs");
      leaves.forEach((topic, index) => {
        const port = docRefs.current[topic.key];
        if (!portVisible(port, scroller)) return;
        const to = pointInSvg(svg, port);
        if (origin && to) {
          next.push({
            key: "d-" + topic.key,
            d: measuredCurve(origin, to),
            role: "leaf",
            delay: index * 0.14,
            x: to.x,
            y: to.y,
            docKey: topic.key,
          });
        }
      });
      setLines((prev) => (
        prev.length === next.length && prev.every((item, index) => item.d === next[index].d && item.role === next[index].role && item.x === next[index].x && item.y === next[index].y)
          ? prev
          : next
      ));
    };
    const schedule = () => {
      if (stop || frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        measure();
      });
    };
    const observer = new ResizeObserver(schedule);
    observer.observe(host);
    const scroller = host.querySelector(".exec-net-docs");
    if (scroller) observer.observe(scroller);
    const stage = host.closest(".exec-stage");
    if (stage) observer.observe(stage);
    scroller?.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    stage?.addEventListener("transitionend", schedule);
    schedule();
    const again = window.setTimeout(schedule, 480);
    return () => {
      stop = true;
      if (frame) cancelAnimationFrame(frame);
      window.clearTimeout(again);
      observer.disconnect();
      scroller?.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      stage?.removeEventListener("transitionend", schedule);
    };
  }, [code, cat, rows.length, groupKey, leaves.length]);

  if (!rows.length) {
    return (
      <div className="exec-net is-empty" data-net-live={netLive}>
        <div className="exec-net-grid" />
        <div className="exec-net-core">
          <NetRadar rich={false} portRef={coreRef} />
          <b>{name}</b>
          <span>0 ta hujjat</span>
        </div>
        <p className="exec-net-empty">Ushbu davlat bo‘yicha hozircha tasdiqlangan hujjat mavjud emas</p>
      </div>
    );
  }

  return (
    <div className={"exec-net is-draw" + (flowing ? " is-flow" : "") + (rich ? " is-rich" : "")} data-net-live={netLive} ref={hostRef}>
      <div className="exec-net-grid" />
      <svg ref={svgRef} key={code + ":" + (active?.id || "")} className="exec-net-svg" aria-hidden="true">
        <defs>
          <linearGradient id="exec-net-flow" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="var(--accent-gold)" />
            <stop offset="58%" stopColor="var(--accent-cyan)" />
            <stop offset="100%" stopColor="var(--accent-cyan)" />
          </linearGradient>
        </defs>
        {lines.map((line) => {
          const litLine = line.docKey && leaves.some((topic) => topic.key === line.docKey && litMatch(topic, lit));
          return (
            <g key={line.key} className={"exec-net-line is-" + line.role + (line.docKey && (line.docKey === hot || litLine) ? " is-hot" : "")}>
              <path className="exec-net-bloom" d={line.d} pathLength="1" />
              <path className="exec-net-track" d={line.d} pathLength="1" />
              <path className="exec-net-packet" d={line.d} pathLength="1" style={{ animationDelay: line.delay + "s" }} />
              {line.role === "leaf" ? <circle className="exec-net-halo" cx={line.x} cy={line.y} r="7" /> : null}
              {line.role === "leaf" ? <circle className="exec-net-spark" cx={line.x} cy={line.y} r="3.5" /> : null}
            </g>
          );
        })}
      </svg>
      <div className={"exec-net-core" + (rich ? " is-rich" : "")}>
        <NetRadar rich={rich} portRef={coreRef} />
        <b>{name}</b>
        <span>{rows.length} ta hujjat</span>
      </div>
      <div className="exec-net-cats">
        {groups.map((group) => (
          <button
            key={group.id}
            type="button"
            className={group.id === active?.id ? "is-on" : ""}
            onClick={() => setCat(group.id)}
          >
            <i className="exec-net-port is-in" data-port={"cat-in-" + group.id} ref={(node) => { catIn.current[group.id] = node; }} />
            <strong>{group.rows.length}</strong>
            <em>{group.label}</em>
            <i className="exec-net-port is-out" data-port={"cat-out-" + group.id} ref={(node) => { catOut.current[group.id] = node; }} />
          </button>
        ))}
      </div>
      <div className={"exec-net-docs" + (leaves.length > 6 ? " is-stack" : "")}>
        {leaves.map((topic, index) => {
          const day = String(topic.created || "").slice(0, 10);
          const kind = active?.id === "audio" ? "Audio" : active?.id === "pdf" ? "PDF" : fileKind(topic);
          const marked = litMatch(topic, lit);
          return (
            <button
              key={topic.key + ":" + code + ":" + (active?.id || "")}
              type="button"
              className={(topic.key === hot ? "is-hot" : "") + (marked ? " is-lit" : "")}
              style={{ animationDelay: (420 + index * 45) + "ms" }}
              onMouseEnter={() => setHot(topic.key)}
              onMouseLeave={() => setHot("")}
              onClick={() => {
                setHot(topic.key);
                if (onAnalyze) onAnalyze(topic);
              }}
            >
              <i className="exec-net-port is-in" data-port={"doc-in-" + topic.key} ref={(node) => { docRefs.current[topic.key] = node; }} />
              <b>{topic.title}</b>
              <small>{day}{day ? " · " : ""}<em>{kind}</em></small>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function CentralAsiaMap({
  mode,
  anchorRef,
  counts,
  focus,
  phase,
  branches,
  selected,
  openTopic,
  preview,
  asked,
  hover: hoverCode,
  onHover,
  onCountry,
  onClose,
  onAnalyze,
  onOpenTree,
  docs,
  onTopic,
  onTranslate,
  onShowOriginal,
  pulse,
  catHint,
  lit: marks,
}) {
  const [hover, setHover] = useState("");
  const rootRef = useRef(null);
  const flowRef = useRef(null);
  const graph = mode === "graph";
  const askedSet = asked && asked.length ? new Set(asked) : null;
  const flowCode = FLOW_CODES.has(selected)
    ? selected
    : (asked && asked.length === 1 && FLOW_CODES.has(asked[0]) ? asked[0] : "");
  const flowRefCode = useRef("");
  flowRefCode.current = flowCode;
  useEffect(() => {
    if (graph || !anchorRef) return undefined;
    const root = rootRef.current;
    if (!root) return undefined;
    let frame = 0;
    const tick = () => {
      const bag = anchorRef.current;
      if (bag) {
        root.querySelectorAll("[data-anchor]").forEach((el) => {
          const at = bag[el.dataset.anchor];
          const slot = Number(el.dataset.slot || 0);
          if (!at || at.on === false) {
            el.style.visibility = "hidden";
            return;
          }
          el.style.visibility = "";
          const label = el.classList.contains("exec-orb-label") || el.classList.contains("exec-core-label");
          const seek = el.classList.contains("exec-seek");
          const nudge = label ? (LABEL_NUDGE[el.dataset.anchor] || [0, 0]) : [0, 0];
          const x = (at.x / 100) * WIDTH + slot * 16 + nudge[0];
          const y = (at.y / 100) * HEIGHT + (label ? 18 : 0) + (seek ? -42 : 0) + (slot ? 20 + slot * 18 : 0) + nudge[1];
          if (el.namespaceURI === "http://www.w3.org/2000/svg") el.setAttribute("transform", "translate(" + x + " " + y + ")");
          else {
            el.style.left = (x / WIDTH) * 100 + "%";
            el.style.top = (y / HEIGHT) * 100 + "%";
          }
        });
        const flow = flowRef.current;
        const focus = flowRefCode.current;
        const to = bag.UZ;
        if (flow && to?.on) {
          flow.querySelectorAll("[data-flow]").forEach((lane) => {
            const code = lane.dataset.flow;
            const from = bag[code];
            const count = Number(lane.dataset.count || 0);
            if (!from?.on || (count <= 0 && code !== focus)) {
              lane.style.visibility = "hidden";
              return;
            }
            lane.style.visibility = "";
            const d = flowCurve(
              { x: (from.x / 100) * WIDTH, y: (from.y / 100) * HEIGHT },
              { x: (to.x / 100) * WIDTH, y: (to.y / 100) * HEIGHT },
            );
            lane.querySelectorAll("path").forEach((path) => path.setAttribute("d", d));
          });
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [graph, anchorRef]);
  const core = graph ? GRAPH_CORE : TASHKENT;
  const nodes = COUNTRIES.map((country) => ({
    ...country,
    ...(graph ? polar(GRAPH_ANGLE[country.code], 214, GRAPH_CORE) : MAP_NODES[country.code]),
  }));
  const byCode = Object.fromEntries(nodes.map((node) => [node.code, node]));
  const lit = focus ? new Set(focus) : null;
  const searching = phase === "searching";
  const showBranches = branches && branches.length > 0 && phase !== "searching";
  const laid = showBranches ? placeBranches(branches, byCode, core) : [];
  const graphPreview = graph && !showBranches
    ? nodes.filter((node) => (!askedSet || askedSet.has(node.code)) && (!lit || lit.has(node.code))).flatMap((node) => (preview?.[node.code] || []).slice(0, 2).map((topic, index) => ({
      ...topic,
      at: polar(GRAPH_ANGLE[node.code] + (index === 0 ? -12 : 12), 318, GRAPH_CORE),
      from: node,
    })))
    : [];

  if (graph) {
    const branch = (branches || []).find((item) => item.code === selected) || (branches || [])[0];
    const countryRows = branch ? (docs || []).filter((row) => rowCountry(row) === branch.code) : [];
    const fanRows = countryRows.length ? countryRows : (branch?.topics || []).map((topic) => ({
      id: topic.id,
      file: topic.file,
      headline: topic.title,
      summary: topic.summary || "",
      summary_uz: topic.summaryUz || "",
      created_at: topic.created || "",
    }));
    return (
      <div className="exec-net-host">
        {branch ? <NetStage code={branch.code} rows={fanRows} onAnalyze={onAnalyze} catHint={catHint} lit={marks} /> : <p className="exec-net-empty">Davlat tanlanmagan</p>}
      </div>
    );
  }

  return (
    <div ref={rootRef} className="exec-map-root">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Markaziy Osiyo oflayn xaritasi">
        <defs>
          <radialGradient id="xv2-core" cx="50%" cy="45%" r="50%">
            <stop offset="0%" stopColor="#f8edd4" />
            <stop offset="42%" stopColor="#d9b77c" />
            <stop offset="100%" stopColor="#6a4e28" />
          </radialGradient>
          <filter id="xv2-glow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="3.2" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <clipPath id="xv2-frame">
            <rect width={WIDTH} height={HEIGHT} />
          </clipPath>
        </defs>
        {false && graph ? <g className="exec-land is-hidden" clipPath="url(#xv2-frame)">
          <path d={graticule || ""} fill="none" stroke="rgba(154, 214, 219, 0.9)" strokeWidth="0.6" opacity="0.08" />
        </g> : null}
        {false && graph ? <circle cx={core.x} cy={core.y} r="214" fill="none" stroke="rgba(217,183,124,0.16)" /> : null}
        {false && graph ? <circle cx={core.x} cy={core.y} r="318" fill="none" stroke="rgba(96,188,196,0.1)" /> : null}
        {false && graph ? <g className={searching ? "xv2-core is-live" : "xv2-core"} filter="url(#xv2-glow)">
          {[74, 56, 40].map((radius) => (
            <circle key={radius} cx={core.x} cy={core.y} r={radius} fill="none" stroke="rgba(217,183,124,0.38)" strokeWidth="1" />
          ))}
          {Array.from({ length: 24 }, (_, index) => {
            const angle = (index / 24) * Math.PI * 2;
            const inner = 46;
            const outer = index % 3 === 0 ? 64 : 54;
            return (
              <line
                key={index}
                x1={core.x + Math.cos(angle) * inner}
                y1={core.y + Math.sin(angle) * inner}
                x2={core.x + Math.cos(angle) * outer}
                y2={core.y + Math.sin(angle) * outer}
                stroke="#d9b77c"
                strokeWidth={index % 3 === 0 ? 1.3 : 0.6}
                opacity="0.72"
              />
            );
          })}
          <circle cx={core.x} cy={core.y} r="18" fill="url(#xv2-core)" />
          {searching ? <circle cx={core.x} cy={core.y} r="18" fill="none" stroke="#f6e7c8" strokeWidth="2"><animate attributeName="r" values="18;32;18" dur="1.35s" repeatCount="indefinite" /></circle> : null}
        </g> : null}
        {!graph ? nodes.map((node) => {
          const stat = counts?.[node.code];
          const count = stat?.n || 0;
          const askedHere = Boolean(askedSet && askedSet.has(node.code));
          const found = !askedSet && count > 0 && (!lit || lit.has(node.code));
          const subject = askedHere || found;
          const pinned = Boolean(selected);
          const dim = pinned ? selected !== node.code : (askedSet ? !askedHere : (lit ? !lit.has(node.code) : false));
          const hot = pinned ? selected === node.code : (subject || (!askedSet && (hover === node.code)));
          const countText = stat ? String(stat.n) : "…";
          return (
            <g
              key={node.code}
              className={"exec-node" + (dim ? " is-dim" : "") + (hot ? " is-hot" : "")}
              data-country={node.code}
              data-anchor={node.code}
              data-count={stat ? stat.n : ""}
              transform={"translate(" + node.x + " " + node.y + ")"}
              tabIndex={0}
              role="button"
              aria-label={node.name + " " + countText}
              onMouseEnter={() => { setHover(node.code); onHover?.(node.code); }}
              onMouseLeave={() => { setHover(""); onHover?.(""); }}
              onClick={() => onCountry(node.code)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") onCountry(node.code);
              }}
            >
              <circle r="16" fill="transparent" />
              {count > 0 ? (
                <g className={"exec-beacon" + (count >= 7 ? " is-gold" : " is-blue") + (hot ? " is-burst" : "")}>
                  <circle className="exec-sonar s1" r={count >= 7 ? 5.5 : 4} />
                  <circle className="exec-sonar s2" r={count >= 7 ? 5.5 : 4} />
                  <circle className="exec-sonar s3" r={count >= 7 ? 5.5 : 4} />
                  <circle className="exec-beacon-halo" r={count >= 7 ? 8 : 6} />
                  <circle className="exec-beacon-core" r={count >= 7 ? 5.5 : 4} />
                </g>
              ) : <circle r="2" fill="rgba(148,197,255,0.35)" />}
            </g>
          );
        }) : null}
        <g data-anchor="UZ" className="exec-hub" aria-hidden="true">
          <circle className="exec-hub-spin" r="11" fill="none" />
          <circle className="exec-sonar s1" r="4.5" />
          <circle className="exec-sonar s2" r="4.5" />
          <circle className="exec-beacon-core is-hub" r="4.5" />
        </g>
      </svg>
      <svg ref={flowRef} className={"exec-flow" + (flowCode ? " is-focus" : "")} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
        <defs>
          <linearGradient id="exec-idle-grad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#38bdf8" />
            <stop offset="100%" stopColor="#fbbf24" />
          </linearGradient>
          <linearGradient id="exec-hot-grad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#fbbf24" />
            <stop offset="55%" stopColor="#38bdf8" />
            <stop offset="100%" stopColor="#ffffff" />
          </linearGradient>
          <filter id="exec-flow-blur" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="2.4" />
          </filter>
        </defs>
        {["AF", "TJ", "KG", "KZ", "TM"].map((code) => {
          const count = counts?.[code]?.n || 0;
          const lane = flowCode === code ? " is-hot" : flowCode ? " is-dim" : " is-idle";
          return (
            <g key={code} data-flow={code} data-count={count} className={"exec-lane" + lane + (count >= 7 ? " is-rich" : "")}>
              <path className="exec-flow-bloom" pathLength="100" />
              <path className="exec-flow-base" pathLength="100" />
              <path className="exec-flow-pulse" pathLength="100" />
              <path className="exec-flow-pulse d2" pathLength="100" />
              <path className="exec-flow-pulse d3" pathLength="100" />
            </g>
          );
        })}
      </svg>
      <div className="xv2-overlay">
        {flowCode || selected === "UZ" ? (
          <div className={"exec-ripples" + (flowCode ? " is-burst" : "")} data-anchor="UZ">
            <i /><i className="d2" /><i className="d3" />
          </div>
        ) : null}
        <div className={"exec-core-label" + (selected === "UZ" ? " is-on" : "")} data-anchor="UZ" style={{ left: (core.x / WIDTH) * 100 + "%", top: ((core.y + 46) / HEIGHT) * 100 + "%" }}>
          <b>Oʻzbekiston</b>
          <span>UZ · {counts?.UZ?.n || 0}</span>
        </div>
        {!graph ? nodes.map((node) => {
          const stat = counts?.[node.code];
          const spot = outward(node, core, 34);
          const raised = hover === node.code || hoverCode === node.code || selected === node.code;
          return (
            <button
              key={"label-" + node.code}
              type="button"
              data-anchor={node.code}
              className={"exec-orb-label" + (raised ? " is-hot" : "") + (selected === node.code ? " is-on" : "")}
              style={{ left: (spot.x / WIDTH) * 100 + "%", top: (spot.y / HEIGHT) * 100 + "%" }}
              onMouseEnter={() => { setHover(node.code); onHover?.(node.code); }}
              onMouseLeave={() => { setHover(""); onHover?.(""); }}
              onClick={() => onCountry(node.code)}
            >
              <b>{node.name}</b>
              <span>{node.code} · {stat?.n || 0}</span>
            </button>
          );
        }) : null}
        {searching && !graph ? <div data-anchor="UZ" className="exec-seek" style={{ left: (core.x / WIDTH) * 100 + "%", top: ((core.y - 86) / HEIGHT) * 100 + "%" }}>Bazadan qidirilmoqda…</div> : null}
        {showBranches && selected ? (() => {
          const dossier = (branches || []).find((item) => item.code === selected);
          if (!dossier) return null;
          const name = countryName(dossier.code);
          const latest = [...(dossier.topics || [])].sort((a, b) => String(b.created || "").localeCompare(String(a.created || ""))).slice(0, 5);
          return (
            <aside className="exec-dossier">
              <header>
                <strong>{name}</strong>
                <em>{dossier.count} ta hujjat</em>
                <button type="button" aria-label="Yopish" onClick={() => onClose && onClose()}>×</button>
              </header>
              {latest.length ? (
                <ol>
                  {latest.map((topic) => (
                    <li key={topic.key}>
                      <button type="button" onClick={() => (onAnalyze ? onAnalyze(topic) : onTopic(topic))}>{topic.title}</button>
                    </li>
                  ))}
                </ol>
              ) : <p>Ushbu davlat bo‘yicha hozircha tasdiqlangan hujjat mavjud emas</p>}
              <button type="button" className="exec-open-tree" onClick={() => onOpenTree && onOpenTree()}>Tarmoqda ochish</button>
            </aside>
          );
        })() : null}
        {openTopic ? (
          <article className="exec-detail" style={{ left: "50%", top: "16%" }}>
            <h3>{openTopic.title}</h3>
            {openTopic.mode === "translation" || openTopic.mode === "original" ? <p>{openTopic.body}</p> : null}
            {openTopic.mode === "loading" ? <p>{openTopic.body || "Tarjima ochilmoqda…"}</p> : null}
            {openTopic.mode === "missing" ? <p>Автоматик таржима қилинмоқда...</p> : null}
            {openTopic.mode === "error" ? <p>{openTopic.body}</p> : null}
          </article>
        ) : null}
      </div>
    </div>
  );
}
