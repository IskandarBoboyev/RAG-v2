import { geoEquirectangular, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import atlas from "world-atlas/countries-50m.json";

const land = feature(atlas, atlas.objects.countries);
const WIDTH = 2048;
const HEIGHT = 1024;

const CITIES = [
  [69.24, 41.3, 3], [66.97, 39.65, 2], [64.42, 39.77, 2], [71.67, 40.99, 2], [72.34, 40.78, 2],
  [71.78, 40.39, 2], [59.61, 42.46, 2], [76.95, 43.24, 3], [71.43, 51.16, 3], [69.6, 42.32, 2],
  [74.59, 42.87, 3], [72.8, 40.53, 2], [68.78, 38.56, 3], [69.62, 40.28, 2], [58.38, 37.95, 3],
  [69.17, 34.53, 3], [67.11, 36.71, 2], [51.39, 35.69, 3], [77.21, 28.61, 3], [37.62, 55.76, 3],
  [28.98, 41.01, 3], [72.88, 19.08, 3], [67.01, 24.86, 3], [55.27, 25.2, 3], [46.72, 24.71, 2],
  [44.37, 33.31, 2], [35.5, 33.89, 2], [30.52, 50.45, 2], [27.56, 53.9, 2], [24.94, 60.17, 2],
  [18.07, 59.33, 2], [10.75, 59.91, 2], [12.57, 55.68, 2], [4.9, 52.37, 3], [4.35, 50.85, 2],
  [-0.13, 51.51, 3], [2.35, 48.86, 3], [13.4, 52.52, 3], [16.37, 48.21, 2], [19.04, 47.5, 2],
  [21.01, 52.23, 2], [12.5, 41.9, 3], [-3.7, 40.42, 3], [-9.14, 38.72, 2], [7.26, 43.7, 1],
  [23.73, 37.98, 2], [30.32, 59.93, 2], [30.52, 50.45, 1], [49.12, 55.79, 2], [60.61, 56.84, 2],
  [82.92, 55.03, 2], [104.3, 52.29, 1], [116.41, 39.9, 3], [121.47, 31.23, 3], [114.17, 22.32, 3],
  [113.26, 23.13, 2], [126.98, 37.57, 3], [129.08, 35.18, 2], [135.5, 34.69, 2], [139.69, 35.68, 3],
  [135.5, 34.69, 1], [100.5, 13.76, 3], [106.83, -6.2, 3], [103.82, 1.35, 3], [101.69, 3.14, 2],
  [120.98, 14.6, 3], [106.63, 10.82, 2], [88.36, 22.57, 3], [80.27, 13.08, 2], [78.49, 17.39, 2],
  [73.86, 18.52, 2], [85.32, 27.7, 2], [90.41, 23.81, 3], [96.16, 16.84, 2], [67.0, 30.2, 1],
  [31.24, 30.04, 3], [3.06, 36.75, 2], [-7.59, 33.57, 2], [10.18, 36.81, 1], [3.38, 6.52, 3],
  [36.82, -1.29, 2], [38.76, 9.03, 2], [32.58, 0.35, 1], [28.05, -26.2, 3], [18.42, -33.93, 2],
  [39.2, 21.49, 2], [-74.01, 40.71, 3], [-87.63, 41.88, 3], [-118.24, 34.05, 3], [-122.42, 37.77, 2],
  [-122.33, 47.61, 2], [-95.37, 29.76, 2], [-80.19, 25.76, 2], [-79.38, 43.65, 2], [-99.13, 19.43, 3],
  [-84.09, 9.93, 1], [-77.04, 38.91, 2], [-71.06, 42.36, 2], [-46.63, -23.55, 3], [-43.17, -22.91, 3],
  [-58.38, -34.6, 3], [-70.67, -33.45, 2], [-77.04, -12.05, 2], [-74.07, 4.71, 2], [-66.9, 10.48, 2],
  [151.21, -33.87, 3], [144.96, -37.81, 2], [174.76, -36.85, 2], [115.86, -31.95, 1],
  [132.46, 34.39, 1], [135.2, 34.4, 1], [139.64, 35.45, 1], [5.37, 43.3, 1], [-1.55, 43.3, 1],
  [-8.63, 41.16, 1], [30.73, 46.48, 1], [39.7, 47.22, 1], [44.52, 40.18, 2], [49.87, 40.41, 2],
  [66.92, 39.65, 1], [65.38, 38.0, 1], [62.6, 41.55, 1], [71.4, 42.9, 1], [75.0, 42.5, 1],
];

const cached = {};

function hash(ix, iy) {
  let n = Math.imul(ix, 374761393) + Math.imul(iy, 668265263);
  n = Math.imul(n ^ (n >>> 13), 1274126177);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
}

function valueNoise(x, y) {
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const fx = x - x0;
  const fy = y - y0;
  const sx = fx * fx * (3 - 2 * fx);
  const sy = fy * fy * (3 - 2 * fy);
  const n00 = hash(x0, y0);
  const n10 = hash(x0 + 1, y0);
  const n01 = hash(x0, y0 + 1);
  const n11 = hash(x0 + 1, y0 + 1);
  return n00 * (1 - sx) * (1 - sy) + n10 * sx * (1 - sy) + n01 * (1 - sx) * sy + n11 * sx * sy;
}

function fbm(x, y) {
  let value = 0;
  let amp = 0.5;
  let freq = 1;
  for (let octave = 0; octave < 4; octave += 1) {
    value += amp * valueNoise(x * freq, y * freq);
    amp *= 0.5;
    freq *= 2;
  }
  return value;
}

function zone(lon, lat, lon0, lat0, rx, ry) {
  const dx = (lon - lon0) / rx;
  const dy = (lat - lat0) / ry;
  return Math.exp(-(dx * dx + dy * dy));
}

function fade(edge0, edge1, value) {
  const span = edge1 - edge0 || 1;
  const t = Math.max(0, Math.min(1, (value - edge0) / span));
  return t * t * (3 - 2 * t);
}

function mixColor(base, next, amount) {
  const t = Math.max(0, Math.min(1, amount));
  return [
    base[0] * (1 - t) + next[0] * t,
    base[1] * (1 - t) + next[1] * t,
    base[2] * (1 - t) + next[2] * t,
  ];
}

function biome(lon, lat, noise, slope, light) {
  const low = light ? [0.867, 0.890, 0.925] : [0.059, 0.114, 0.200];
  const high = light ? [0.910, 0.898, 0.855] : [0.090, 0.165, 0.275];
  const ridge = light ? [0.953, 0.937, 0.890] : [0.122, 0.196, 0.322];
  const tone = Math.max(0, Math.min(1, noise));
  let color = [
    low[0] + (high[0] - low[0]) * tone,
    low[1] + (high[1] - low[1]) * tone,
    low[2] + (high[2] - low[2]) * tone,
  ];
  const lift = Math.min(0.55, slope * 2.2);
  color = mixColor(color, ridge, lift);
  const shade = 0.94 + (noise - 0.5) * 0.1 - slope * 0.04;
  return [color[0] * shade, color[1] * shade, color[2] * shade];
}

function paintLights(ctx, light) {
  CITIES.forEach(([lon, lat, rank], index) => {
    const seeds = 6 + rank * 4;
    for (let dot = 0; dot < seeds; dot += 1) {
      const spin = hash(index * 13 + dot, rank * 9) * Math.PI * 2;
      const reach = hash(dot * 5 + index, rank) * (0.04 + rank * 0.05);
      const x = ((lon + Math.cos(spin) * reach + 540) % 360) / 360 * WIDTH;
      const y = ((90 - (lat + Math.sin(spin) * reach * 0.55)) / 180) * HEIGHT;
      const alpha = (light ? 0.05 : 0.22) + hash(dot, index + 4) * (light ? 0.04 : 0.2);
      const radius = 0.35 + hash(dot, index + 3) * 0.28;
      ctx.fillStyle = dot % 2 === 0
        ? "rgba(251, 191, 36, " + alpha + ")"
        : "rgba(253, 230, 138, " + (alpha * 0.75) + ")";
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
  });
}

function paint(mode) {
  const light = mode === "light";
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const ocean = ctx.createLinearGradient(0, 0, 0, HEIGHT);
  ocean.addColorStop(0, light ? "#e0f2fe" : "#051122");
  ocean.addColorStop(0.55, light ? "#dbeafe" : "#091d36");
  ocean.addColorStop(1, light ? "#e0f2fe" : "#051122");
  ctx.fillStyle = ocean;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);

  const projection = geoEquirectangular().scale(WIDTH / (Math.PI * 2)).translate([WIDTH / 2, HEIGHT / 2]);
  const path = geoPath(projection, ctx);
  ctx.beginPath();
  path(land);
  ctx.fillStyle = "#00ff00";
  ctx.fill();

  const image = ctx.getImageData(0, 0, WIDTH, HEIGHT);
  const data = image.data;
  const mask = new Uint8Array(WIDTH * HEIGHT);
  for (let i = 0, pixel = 0; i < mask.length; i += 1, pixel += 4) {
    mask[i] = data[pixel + 1] > 180 && data[pixel] < 80 ? 1 : 0;
  }
  const noiseW = 512;
  const noiseH = 256;
  const noise = new Float32Array(noiseW * noiseH);
  for (let y = 0; y < noiseH; y += 1) {
    for (let x = 0; x < noiseW; x += 1) noise[y * noiseW + x] = fbm(x * 0.035, y * 0.035);
  }
  const sample = (lon, lat) => {
    const u = ((lon + 180) / 360) * (noiseW - 1);
    const v = ((90 - lat) / 180) * (noiseH - 1);
    const x0 = Math.max(0, Math.min(noiseW - 2, Math.floor(u)));
    const y0 = Math.max(0, Math.min(noiseH - 2, Math.floor(v)));
    const fx = u - x0;
    const fy = v - y0;
    const i = y0 * noiseW + x0;
    return noise[i] * (1 - fx) * (1 - fy)
      + noise[i + 1] * fx * (1 - fy)
      + noise[i + noiseW] * (1 - fx) * fy
      + noise[i + noiseW + 1] * fx * fy;
  };

  for (let y = 0; y < HEIGHT; y += 1) {
    const lat = 90 - ((y + 0.5) / HEIGHT) * 180;
    for (let x = 0; x < WIDTH; x += 1) {
      const index = y * WIDTH + x;
      const pixel = index * 4;
      const lon = ((x + 0.5) / WIDTH) * 360 - 180;
      if (!mask[index]) {
        const depth = sample(lon, lat);
        const deep = fade(0.2, 0.8, depth);
        data[pixel] = light ? 214 + deep * 12 : 4 + deep * 3;
        data[pixel + 1] = light ? 230 + deep * 8 : 13 + deep * 11;
        data[pixel + 2] = light ? 250 : 28 + deep * 20;
        let shore = 0;
        const left = x > 0 && mask[index - 1];
        const right = x + 1 < WIDTH && mask[index + 1];
        const up = y > 0 && mask[index - WIDTH];
        const down = y + 1 < HEIGHT && mask[index + WIDTH];
        if (left || right || up || down) shore = 1;
        if (shore) {
          data[pixel] = light ? 186 : 10;
          data[pixel + 1] = light ? 214 : 32;
          data[pixel + 2] = light ? 240 : 58;
        }
        data[pixel + 3] = 255;
        continue;
      }
      const here = sample(lon, lat);
      const slope = Math.abs(here - sample(lon + 0.45, lat));
      const [red, green, blue] = biome(lon, lat, here, slope, light);
      data[pixel] = Math.max(0, Math.min(255, red * 255));
      data[pixel + 1] = Math.max(0, Math.min(255, green * 255));
      data[pixel + 2] = Math.max(0, Math.min(255, blue * 255));
      data[pixel + 3] = 255;
    }
  }
  ctx.putImageData(image, 0, 0);
  const lights = document.createElement("canvas");
  lights.width = WIDTH;
  lights.height = HEIGHT;
  const lightCtx = lights.getContext("2d", { willReadFrequently: true });
  lightCtx.clearRect(0, 0, WIDTH, HEIGHT);
  paintLights(lightCtx, light);
  return { surface: canvas, lights };
}

export function buildEarthMaps(mode) {
  const key = mode === "light" ? "light" : "dark";
  if (!cached[key]) cached[key] = paint(key);
  return cached[key];
}
