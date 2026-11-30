import { readFileSync } from "fs";
import { feature } from "topojson-client";
import { geoMercator } from "d3-geo";
import { countryCode, groupSources, shareBag } from "../src/ui-v2/countryModel.js";
import { flowPath, flowStyle, placeBranches } from "../src/ui-v2/flowLayout.js";

const atlas = JSON.parse(readFileSync(new URL("../node_modules/world-atlas/countries-50m.json", import.meta.url), "utf8"));
const collection = feature(atlas, atlas.objects.countries);
const core = ["860", "398", "417", "762", "795", "004"].map((id) => collection.features.find((item) => String(item.id) === id));
const projection = geoMercator().fitExtent([[40, 28], [1160, 672]], { type: "FeatureCollection", features: core });
const project = (pair) => {
  const point = projection(pair);
  return { x: point[0], y: point[1] };
};
const corePoint = project([69.24, 41.3]);
const nodes = {
  KZ: project([71.47, 51.16]),
  KG: project([74.57, 42.87]),
  TJ: project([68.77, 38.56]),
  TM: project([58.38, 37.95]),
  AF: project([69.17, 34.53]),
};

const aliasCases = [
  ["AF", "AF"], ["af", "AF"], ["AFG", "AF"], ["004", "AF"], ["Afgʻoniston", "AF"],
  ["KG", "KG"], ["kgz", "KG"], ["417", "KG"], ["Qirgʻiziston", "KG"],
  ["KZ", "KZ"], ["kaz", "KZ"], ["398", "KZ"], ["Qozogʻiston", "KZ"],
  ["TM", "TM"], ["tkm", "TM"], ["795", "TM"], ["Turkmaniston", "TM"],
  ["tj", "TJ"], ["ALL", ""], ["UZ", ""],
];
const aliasFails = aliasCases.filter(([input, expected]) => countryCode(input) !== expected);

const docs = [
  { id: "1", cc: "af", headline: "Afgʻoniston chegarasi", file: "af.txt" },
  { id: "2", cc: "AFG", headline: "Kobul yangilik", file: "af-2.txt" },
  { id: "3", cc: "004", headline: "Afgʻoniston uchinchi", file: "af-3.txt" },
  { id: "4", country_code: "KG", headline: "Bishkek bozori", file: "kg.txt" },
  { id: "5", cc: "417", headline: "Qirgʻiziston yoʻli", file: "kg-2.txt" },
  { id: "6", country: "Qozogʻiston", headline: "Ostona brifing", file: "kz.txt" },
  { id: "7", cc: "398", headline: "Qozogʻiston doni", file: "kz-2.txt" },
  { id: "8", cc: "KZ", headline: "Kaspiy porti", file: "kz-3.txt" },
  { id: "9", country_name: "Turkmaniston", headline: "Ashxobod gaz", file: "tm.txt" },
  { id: "10", cc: "795", headline: "Turkmaniston ikkinchi", file: "tm-2.txt" },
  { id: "11", cc: "TJ", headline: "Dushanbe suv", file: "tj.txt" },
  { id: "12", cc: "ALL", headline: "Umumiy", file: "all.txt" },
  { id: "13", file: "kg.transcript.txt", cc: "KG", headline: "" },
];
const shares = shareBag(docs);
const expected = { AF: 3, KG: 3, KZ: 3, TM: 2, TJ: 1 };
const countFails = Object.entries(expected).filter(([code, n]) => shares[code].n !== n);
const pctSum = Object.values(shares).reduce((sum, item) => sum + item.pct, 0);

const sources = {
  1: { document_id: "1", country_code: "af", file: "af.txt" },
  2: { document_id: "4", cc: "KGZ", file: "kg.txt" },
  3: { document_id: "6", country: "KAZ", file: "kz.txt" },
  4: { document_id: "9", country_code: "TM", file: "tm.txt" },
  5: { file: "noise.transcript.txt", country_code: "AF" },
};
const branches = groupSources(sources, docs);
const branchCodes = branches.map((item) => item.code).sort().join(",");

const laid = placeBranches(
  ["AF", "KG", "KZ", "TM", "TJ"].map((code) => ({
    code,
    count: shares[code].n,
    topics: [{ key: code + "a", title: code + " mavzu birinchi" }, { key: code + "b", title: code + " mavzu ikkinchi" }],
    kind: "match",
  })),
  nodes,
  corePoint,
);
const boxes = [];
laid.forEach((item) => {
  boxes.push({ name: item.code + " card", ...item.card, w: 188, h: 48 });
  item.spots.forEach((spot, index) => boxes.push({ name: item.code + " topic " + index, ...spot, w: 196, h: 42 }));
});
const outside = boxes.filter((box) => box.x < 110 || box.x > 1090 || box.y < 64 || box.y > 636);
const overlaps = [];
for (let a = 0; a < boxes.length; a += 1) {
  for (let b = a + 1; b < boxes.length; b += 1) {
    const left = boxes[a];
    const right = boxes[b];
    const dx = Math.abs(right.x - left.x);
    const dy = Math.abs(right.y - left.y);
    if (dx < (left.w + right.w) / 2 + 8 && dy < (left.h + right.h) / 2 + 6) overlaps.push(left.name + " / " + right.name);
  }
}
const flowFails = [];
for (const [code, node] of Object.entries(nodes)) {
  const path = flowPath(node, corePoint, code);
  const start = /M\s+([\d.-]+)\s+([\d.-]+)/.exec(path);
  const end = /,\s*([\d.-]+)\s+([\d.-]+)\s*$/.exec(path);
  const sx = Number(start[1]);
  const sy = Number(start[2]);
  const ex = Number(end[1]);
  const ey = Number(end[2]);
  const startDist = Math.hypot(sx - node.x, sy - node.y);
  const endDist = Math.hypot(ex - corePoint.x, ey - corePoint.y);
  if (startDist > 1 || endDist > 1) flowFails.push(code + " start " + startDist.toFixed(1) + " end " + endDist.toFixed(1));
  const style = flowStyle(shares[code].n);
  if (shares[code].n > 0 && !(style.opacity > 0.22)) flowFails.push(code + " dim");
}
const styles = Object.fromEntries(Object.entries(shares).map(([code, item]) => [code, flowStyle(item.n)]));
const ordered = Object.entries(styles).filter(([code]) => code !== "TJ").map(([code, style]) => [code, style.opacity]);
const brightnessOk = styles.AF.opacity > styles.TM.opacity && styles.TM.opacity > styles.TJ.opacity;

console.log(JSON.stringify({
  aliasFails,
  countFails,
  shares,
  pctOfMapped: pctSum,
  branchCodes,
  outside: outside.map((box) => box.name),
  overlaps,
  flowFails,
  brightnessOk,
  ordered,
}, null, 2));
if (aliasFails.length || countFails.length || branchCodes !== "AF,KG,KZ,TM" || outside.length || overlaps.length || flowFails.length || !brightnessOk) {
  process.exit(1);
}
