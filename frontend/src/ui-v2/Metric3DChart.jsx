import { useState } from "react";
import { isConfirmed, rowCountry, scriptCyr } from "./countryModel.js";

const TEAL = "#29c5c9";
const TEAL_SIDE = "#0c6d72";
const GOLD = "#d9b77c";
const INK = "#061114";

export function Metric3DChart({ series, compact = false, embedded = false, title = "Kelgan hujjatlar", side = "" }) {
  const [hover, setHover] = useState(-1);
  const rows = series || [];
  const width = compact ? 400 : 340;
  const height = compact ? 148 : 168;
  const base = height - (compact ? 28 : 32);
  const barW = compact ? 18 : 22;
  const depth = compact ? 8 : 10;
  const rise = depth * 0.55;
  const gap = compact ? 22 : 34;
  const maxH = compact ? 72 : 92;
  const known = rows.every((row) => Number.isFinite(row.value));
  const max = known ? Math.max(0, ...rows.map((row) => row.value)) : 0;
  const origin = compact ? 18 : 22;
  const step = barW + depth + gap;
  const points = rows.map((row, index) => {
    const value = known ? row.value : 0;
    const h = !known || max <= 0 ? 3 : Math.max(3, (value / max) * maxH);
    const x = origin + index * step;
    const y = base - h;
    return { ...row, value, h, x, y };
  });
  const total = points.reduce((sum, bar) => sum + (Number.isFinite(bar.value) ? bar.value : 0), 0);
  const active = hover >= 0 ? points[hover] : null;

  return (
    <figure className={"m3d" + (compact ? " is-compact" : "") + (embedded ? " is-embedded" : "") + (side ? " is-" + side : "")}>
      {title ? <figcaption>{title}</figcaption> : null}
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title || "Ko‘rsatkich"}>
        <rect x="0" y="0" width={width} height={height} rx="12" fill={embedded ? "transparent" : INK} />
        <line x1="12" y1={base} x2={width - 12} y2={base} stroke="rgba(217,183,124,0.28)" strokeWidth="1" />
        {points.map((bar, index) => (
          <g
            key={bar.code || index}
            onMouseEnter={() => setHover(index)}
            onMouseLeave={() => setHover(-1)}
          >
            <polygon
              points={`${bar.x + barW},${bar.y} ${bar.x + barW + depth},${bar.y - rise} ${bar.x + barW + depth},${bar.y - rise + bar.h} ${bar.x + barW},${bar.y + bar.h}`}
              fill={TEAL_SIDE}
            />
            <rect x={bar.x} y={bar.y} width={barW} height={bar.h} fill={hover === index ? "#7ee7ea" : TEAL} />
            <polygon
              points={`${bar.x},${bar.y} ${bar.x + depth},${bar.y - rise} ${bar.x + barW + depth},${bar.y - rise} ${bar.x + barW},${bar.y}`}
              fill={GOLD}
              opacity={hover === index ? 1 : 0.82}
            />
            <text x={bar.x + barW / 2 + depth / 2} y={base + (compact ? 14 : 16)} textAnchor="middle" fill="#9eb6bc" fontSize={compact ? 10 : 11}>
              {bar.code}
            </text>
          </g>
        ))}
      </svg>
      {active ? (
        <div className="m3d-tip" role="status">
          <b>{active.label || active.code}</b>
          <span>{known ? active.value + (total ? " · " + Math.round((active.value / total) * 100) + "%" : "") : "…"}</span>
        </div>
      ) : null}
    </figure>
  );
}

const CHART_COUNTRIES = [
  ["AF", "Afgʻoniston", "#e6a95c"],
  ["TJ", "Tojikiston", "#9d7ff2"],
  ["KG", "Qirgʻiziston", "#4fd1a5"],
  ["KZ", "Qozogʻiston", "#56b4f5"],
  ["TM", "Turkmaniston", "#e07a9b"],
  ["UZ", "Oʻzbekiston", "#d9b77c"],
];

function countryCount(list, code) {
  return list.filter((row) => (code === "UZ"
    ? String(row?.cc || row?.country_code || "").toUpperCase() === "UZ"
    : rowCountry(row) === code)).length;
}

export function IntakeCharts({ rows, range = "all", onRange, onPick }) {
  const ready = Array.isArray(rows);
  const list = ready ? rows.filter(isConfirmed) : [];
  const chips = CHART_COUNTRIES.map(([code, label, color]) => {
    const n = countryCount(list, code);
    return { code, label, color, n, pct: list.length ? Math.round((n / list.length) * 100) : 0 };
  });
  const allN = list.filter((row) => {
    const code = String(row?.cc || row?.country_code || "").trim().toUpperCase();
    return !code || code === "ALL";
  }).length;
  return (
    <div className="exec-strip-row">
      <div className="exec-filters" role="tablist">
        {[["today", "Bugun"], ["7d", "7 kun"], ["30d", "30 kun"], ["all", "Barchasi"]].map(([id, label]) => (
          <button key={id} type="button" className={range === id ? "is-on" : ""} onClick={() => onRange && onRange(id)}>{label}</button>
        ))}
      </div>
      <i className="exec-strip-gap" />
      <b className="exec-strip-total">{ready ? list.length : "—"}</b>
      <span>Jami</span>
      {chips.map((item) => (
        <button
          key={item.code}
          type="button"
          className={"exec-chip-stat" + (item.n ? " is-live" : "")}
          onClick={() => onPick && onPick(item.code)}
        >
          {item.n ? item.code + " · " + item.n + " (" + item.pct + "%)" : item.code}
        </button>
      ))}
      <button type="button" className={"exec-chip-stat" + (allN ? " is-live" : "")} onClick={() => onPick && onPick("ALL")}>
        {(scriptCyr() ? "Умумий" : "Umumiy") + (allN ? " · " + allN : "")}
      </button>
    </div>
  );
}
