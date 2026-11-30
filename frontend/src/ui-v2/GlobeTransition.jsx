import { useEffect, useRef, useState } from "react";
import { geoContains } from "d3-geo";
import { feature } from "topojson-client";
import atlas from "world-atlas/countries-50m.json";
import { buildEarthMaps } from "./earthTextureBuilder.js";

const land = feature(atlas, atlas.objects.countries);
const TASHKENT = [69.2401, 41.2995];
const CLOSE = 0.82;
const MIN_ALT = 0.47;
const FAR = 2.72;
const FOV = 34;
const ID_CODE = { 860: "UZ", 398: "KZ", 417: "KG", 762: "TJ", 795: "TM", "004": "AF", 4: "AF" };
const CAPITAL = {
  UZ: [69.2401, 41.2995],
  KZ: [71.43, 51.16],
  KG: [74.59, 42.87],
  TJ: [68.78, 38.56],
  TM: [58.38, 37.95],
  AF: [69.17, 34.53],
};
const CENTRAL = new Set(["UZ", "KZ", "KG", "TJ", "TM", "AF"]);
const NEIGHBORS = ["KZ", "KG", "TJ", "AF", "TM"];

function densifyRing(ring) {
  const out = [];
  for (let i = 0; i < ring.length - 1; i += 1) {
    const a = ring[i];
    const b = ring[i + 1];
    const dLon = b[0] - a[0];
    if (Math.abs(dLon) > 180) {
      out.push(a);
      continue;
    }
    const dLat = b[1] - a[1];
    const steps = Math.max(1, Math.ceil(Math.max(Math.abs(dLon), Math.abs(dLat)) / 1.6));
    for (let step = 0; step < steps; step += 1) {
      out.push([a[0] + (dLon * step) / steps, a[1] + (dLat * step) / steps]);
    }
  }
  return out;
}

const BORDER_RINGS = {};
const SHAPES = {};
const HIT_ORDER = ["TJ", "KG", "TM", "AF", "KZ"];
land.features.forEach((item) => {
  const code = ID_CODE[String(item.id)] || "";
  if (!CENTRAL.has(code)) return;
  SHAPES[code] = item;
  const polygons = item.geometry.type === "Polygon" ? [item.geometry.coordinates] : item.geometry.coordinates;
  BORDER_RINGS[code] = polygons.map((polygon) => densifyRing(polygon[0]));
});

export function countryFocus(code) {
  const at = CAPITAL[code];
  if (!at || code === "UZ") return null;
  const span = Math.hypot(at[0] - TASHKENT[0], at[1] - TASHKENT[1]);
  return {
    id: code + ":" + Date.now(),
    lon: (at[0] + TASHKENT[0]) / 2,
    lat: (at[1] + TASHKENT[1]) / 2,
    alt: clamp(0.5 + span * 0.012, MIN_ALT + 0.04, 0.7),
  };
}

function framePad(alt) {
  if (alt >= CLOSE) {
    const t = clamp((FAR - alt) / (FAR - CLOSE), 0, 1);
    return 1.42 - 0.72 * t;
  }
  const t = clamp((CLOSE - alt) / (CLOSE - MIN_ALT), 0, 1);
  return 0.7 - 0.3 * t;
}
const VECTOR_CITIES = [
  [69.24, 41.3],
  [68.78, 38.56],
  [74.59, 42.87],
  [71.43, 51.16],
  [76.95, 43.24],
  [58.38, 37.95],
  [69.17, 34.53],
];
const IDLE_ARCS = [
  [[2.35, 48.86], [139.69, 35.68]],
  [[-74.01, 40.71], [13.4, 52.52]],
  [[-43.17, -22.91], [3.38, 6.52]],
  [[37.62, 55.76], [121.47, 31.23]],
  [[28.98, 41.01], [72.88, 19.08]],
  [[-0.13, 51.51], [77.21, 28.61]],
];

function easeOutQuint(t) {
  return 1 - (1 - t) ** 5;
}

function easeOutCubic(t) {
  return 1 - (1 - t) ** 3;
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function turn(from, to) {
  let delta = (to - from) % 360;
  if (delta > 180) delta -= 360;
  if (delta < -180) delta += 360;
  return delta;
}

function sphere(lon, lat, radius) {
  const lambda = (lon * Math.PI) / 180;
  const phi = (lat * Math.PI) / 180;
  const cos = Math.cos(phi);
  return [cos * Math.sin(lambda) * radius, Math.sin(phi) * radius, cos * Math.cos(lambda) * radius];
}

function slerp(a, b, t) {
  let dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  dot = Math.max(-1, Math.min(1, dot));
  const omega = Math.acos(dot);
  if (omega < 1e-4) return [a[0], a[1], a[2]];
  const sin = Math.sin(omega);
  const k1 = Math.sin((1 - t) * omega) / sin;
  const k2 = Math.sin(t * omega) / sin;
  return [a[0] * k1 + b[0] * k2, a[1] * k1 + b[1] * k2, a[2] * k1 + b[2] * k2];
}

function arcPositions(from, to, lift, steps) {
  const a = sphere(from[0], from[1], 1);
  const b = sphere(to[0], to[1], 1);
  const out = new Float32Array((steps + 1) * 3);
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps;
    const point = slerp(a, b, t);
    const height = 1.012 + Math.sin(t * Math.PI) * lift;
    out[i * 3] = point[0] * height;
    out[i * 3 + 1] = point[1] * height;
    out[i * 3 + 2] = point[2] * height;
  }
  return out;
}

function identity() {
  return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
}

function multiply(a, b) {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col += 1) {
    for (let row = 0; row < 4; row += 1) {
      out[col * 4 + row] = a[row] * b[col * 4] + a[4 + row] * b[col * 4 + 1] + a[8 + row] * b[col * 4 + 2] + a[12 + row] * b[col * 4 + 3];
    }
  }
  return out;
}

function rotationX(angle) {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]);
}

function rotationY(angle) {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]);
}

function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2);
  const nf = 1 / (near - far);
  const out = new Float32Array(16);
  out[0] = f / aspect;
  out[5] = f;
  out[10] = (far + near) * nf;
  out[11] = -1;
  out[14] = 2 * far * near * nf;
  return out;
}

function lookAt(eye, target, up) {
  const zx = eye[0] - target[0];
  const zy = eye[1] - target[1];
  const zz = eye[2] - target[2];
  let len = Math.hypot(zx, zy, zz) || 1;
  const z0 = zx / len;
  const z1 = zy / len;
  const z2 = zz / len;
  const xx = up[1] * z2 - up[2] * z1;
  const xy = up[2] * z0 - up[0] * z2;
  const xz = up[0] * z1 - up[1] * z0;
  len = Math.hypot(xx, xy, xz) || 1;
  const x0 = xx / len;
  const x1 = xy / len;
  const x2 = xz / len;
  const y0 = z1 * x2 - z2 * x1;
  const y1 = z2 * x0 - z0 * x2;
  const y2 = z0 * x1 - z1 * x0;
  return new Float32Array([
    x0, y0, z0, 0,
    x1, y1, z1, 0,
    x2, y2, z2, 0,
    -(x0 * eye[0] + x1 * eye[1] + x2 * eye[2]),
    -(y0 * eye[0] + y1 * eye[1] + y2 * eye[2]),
    -(z0 * eye[0] + z1 * eye[1] + z2 * eye[2]),
    1,
  ]);
}

function earthModel(lon, lat) {
  return multiply(rotationX((lat * Math.PI) / 180), rotationY((-lon * Math.PI) / 180));
}

function transpose(matrix) {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col += 1) {
    for (let row = 0; row < 4; row += 1) out[row * 4 + col] = matrix[col * 4 + row];
  }
  return out;
}

function transformPoint(matrix, x, y, z) {
  return [
    matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12],
    matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13],
    matrix[2] * x + matrix[6] * y + matrix[10] * z + matrix[14],
  ];
}

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(shader);
    gl.deleteShader(shader);
    throw new Error(log || "shader");
  }
  return shader;
}

function program(gl, vs, fs) {
  const linked = gl.createProgram();
  const vertex = compile(gl, gl.VERTEX_SHADER, vs);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, fs);
  gl.attachShader(linked, vertex);
  gl.attachShader(linked, fragment);
  gl.linkProgram(linked);
  gl.deleteShader(vertex);
  gl.deleteShader(fragment);
  if (!gl.getProgramParameter(linked, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(linked) || "link");
  return linked;
}

function sphereMesh(stacks, slices, radius) {
  const positions = [];
  const normals = [];
  const uvs = [];
  const indices = [];
  for (let y = 0; y <= stacks; y += 1) {
    const v = y / stacks;
    const lat = 90 - v * 180;
    const phi = (lat * Math.PI) / 180;
    for (let x = 0; x <= slices; x += 1) {
      const u = x / slices;
      const lon = u * 360 - 180;
      const lambda = (lon * Math.PI) / 180;
      const cos = Math.cos(phi);
      const nx = cos * Math.sin(lambda);
      const ny = Math.sin(phi);
      const nz = cos * Math.cos(lambda);
      positions.push(nx * radius, ny * radius, nz * radius);
      normals.push(nx, ny, nz);
      uvs.push(u, v);
    }
  }
  const stride = slices + 1;
  for (let y = 0; y < stacks; y += 1) {
    for (let x = 0; x < slices; x += 1) {
      const a = y * stride + x;
      const b = a + stride;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    uvs: new Float32Array(uvs),
    indices: new Uint16Array(indices),
  };
}

function pushLine(out, a, b) {
  out.push(a[0], a[1], a[2], b[0], b[1], b[2]);
}

function borderLines() {
  const groups = { other: [], UZ: [], KZ: [], KG: [], TJ: [], TM: [], AF: [] };
  land.features.forEach((item) => {
    const code = ID_CODE[String(item.id)] || "";
    const bucket = groups[code] || groups.other;
    const polygons = item.geometry.type === "Polygon" ? [item.geometry.coordinates] : item.geometry.coordinates;
    polygons.forEach((polygon) => {
      polygon.forEach((ring) => {
        let previous = null;
        let lastLon = null;
        const step = ring.length > 90 ? Math.ceil(ring.length / 90) : 1;
        for (let index = 0; index < ring.length; index += step) {
          const lon = ring[index][0];
          const lat = ring[index][1];
          if (lastLon != null && Math.abs(lon - lastLon) > 180) previous = null;
          const point = sphere(lon, lat, 1.006);
          if (previous) pushLine(bucket, previous, point);
          previous = point;
          lastLon = lon;
        }
      });
    });
  });
  return groups;
}

function satelliteMesh() {
  const positions = [];
  const normals = [];
  const colors = [];
  const body = [0.62, 0.7, 0.78];
  const panel = [0.22, 0.74, 0.97];
  function tri(a, b, c, color) {
    const ux = b[0] - a[0];
    const uy = b[1] - a[1];
    const uz = b[2] - a[2];
    const vx = c[0] - a[0];
    const vy = c[1] - a[1];
    const vz = c[2] - a[2];
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    [a, b, c].forEach((point) => {
      positions.push(point[0], point[1], point[2]);
      normals.push(nx, ny, nz);
      colors.push(color[0], color[1], color[2]);
    });
  }
  function quad(a, b, c, d, color) {
    tri(a, b, c, color);
    tri(a, c, d, color);
  }
  const x = 0.007;
  const y = 0.0022;
  const z = 0.0026;
  quad([-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z], body);
  quad([x, -y, -z], [-x, -y, -z], [-x, y, -z], [x, y, -z], body);
  quad([-x, y, z], [x, y, z], [x, y, -z], [-x, y, -z], body);
  quad([-x, -y, -z], [x, -y, -z], [x, -y, z], [-x, -y, z], body);
  quad([x, -y, z], [x, -y, -z], [x, y, -z], [x, y, z], body);
  quad([-x, -y, -z], [-x, -y, z], [-x, y, z], [-x, y, -z], body);
  quad([x, 0.0006, 0.0005], [x + 0.016, 0.0006, 0.0032], [x + 0.016, 0.0006, -0.0032], [x, 0.0006, -0.0005], panel);
  quad([-x - 0.016, 0.0006, 0.0032], [-x, 0.0006, 0.0005], [-x, 0.0006, -0.0005], [-x - 0.016, 0.0006, -0.0032], panel);
  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    colors: new Float32Array(colors),
    count: positions.length / 3,
  };
}

function orbit(angle, sat) {
  const x = Math.cos(angle) * sat.radius;
  const z = Math.sin(angle) * sat.radius;
  const ci = Math.cos(sat.incl);
  const si = Math.sin(sat.incl);
  const tilted = [x, -z * si, z * ci];
  const ca = Math.cos(sat.node);
  const sa = Math.sin(sat.node);
  return [tilted[0] * ca + tilted[2] * sa, tilted[1], -tilted[0] * sa + tilted[2] * ca];
}

function satelliteMatrix(time, sat) {
  const angle = time * sat.speed + sat.phase;
  const pos = orbit(angle, sat);
  const ahead = orbit(angle + 0.04, sat);
  let x0 = ahead[0] - pos[0];
  let x1 = ahead[1] - pos[1];
  let x2 = ahead[2] - pos[2];
  let len = Math.hypot(x0, x1, x2) || 1;
  x0 /= len;
  x1 /= len;
  x2 /= len;
  let y0 = pos[1] * x2 - pos[2] * x1;
  let y1 = pos[2] * x0 - pos[0] * x2;
  let y2 = pos[0] * x1 - pos[1] * x0;
  len = Math.hypot(y0, y1, y2) || 1;
  y0 /= len;
  y1 /= len;
  y2 /= len;
  const z0 = x1 * y2 - x2 * y1;
  const z1 = x2 * y0 - x0 * y2;
  const z2 = x0 * y1 - x1 * y0;
  return new Float32Array([
    x0, y0, z0, 0,
    x1, y1, z1, 0,
    x2, y2, z2, 0,
    pos[0], pos[1], pos[2], 1,
  ]);
}

const EARTH_VS = `
attribute vec3 aPos;
attribute vec3 aNormal;
attribute vec2 aUv;
uniform mat4 uMvp;
uniform mat4 uModel;
varying vec3 vNormal;
varying vec3 vWorld;
varying vec2 vUv;
void main() {
  vec4 world = uModel * vec4(aPos, 1.0);
  vWorld = world.xyz;
  vNormal = mat3(uModel) * aNormal;
  vUv = aUv;
  gl_Position = uMvp * vec4(aPos, 1.0);
}`;

const EARTH_FS = `
precision mediump float;
uniform sampler2D uTex;
uniform sampler2D uLights;
uniform mat4 uView;
uniform vec3 uEye;
uniform float uZoom;
varying vec3 vNormal;
varying vec3 vWorld;
varying vec2 vUv;
void main() {
  vec3 N = normalize(mat3(uView) * vNormal);
  vec3 L = normalize(vec3(-0.30, 0.28, 0.91));
  float diff = smoothstep(-0.30, 1.0, dot(N, L));
  float light = 0.58 + 0.52 * diff;
  vec3 surface = texture2D(uTex, vUv).rgb;
  float z = clamp(uZoom, 0.0, 2.0);
  float farMix = mix(1.35, 0.16, clamp(z, 0.0, 1.0));
  vec3 bakedLights = texture2D(uLights, vUv).rgb * farMix * (1.0 - clamp(z - 1.0, 0.0, 1.0));
  vec3 viewDir = normalize(uEye - vWorld);
  float fres = pow(1.0 - clamp(dot(normalize(vNormal), viewDir), 0.0, 1.0), 3.2);
  vec3 color = surface * light + bakedLights * 1.45;
  color += vec3(0.220, 0.741, 0.973) * fres * 0.08;
  gl_FragColor = vec4(color, 1.0);
}`;

const ATMOS_VS = `
attribute vec3 aPos;
attribute vec3 aNormal;
uniform mat4 uMvp;
uniform mat4 uModel;
varying vec3 vNormal;
varying vec3 vWorld;
void main() {
  vec4 world = uModel * vec4(aPos, 1.0);
  vWorld = world.xyz;
  vNormal = mat3(uModel) * aNormal;
  gl_Position = uMvp * vec4(aPos, 1.0);
}`;

const ATMOS_FS = `
precision mediump float;
uniform vec3 uEye;
varying vec3 vNormal;
varying vec3 vWorld;
void main() {
  vec3 n = normalize(vNormal);
  vec3 viewDir = normalize(uEye - vWorld);
  float fres = pow(1.0 - clamp(dot(n, viewDir), 0.0, 1.0), 3.6);
  float silk = pow(fres, 1.8);
  vec3 inner = vec3(0.220, 0.741, 0.973);
  vec3 edge = vec3(0.055, 0.647, 0.914);
  vec3 color = mix(edge, inner, fres);
  gl_FragColor = vec4(color, fres * 0.42 + silk * 0.16);
}`;

const LINE_VS = `
attribute vec3 aPos;
uniform mat4 uMvp;
uniform float uBias;
void main() {
  gl_Position = uMvp * vec4(aPos, 1.0);
  gl_Position.z -= uBias;
}`;

const LINE_FS = `
precision mediump float;
uniform vec4 uColor;
void main() { gl_FragColor = uColor; }`;

const POINT_VS = `
attribute vec3 aPos;
uniform mat4 uMvp;
uniform float uSize;
uniform float uBias;
void main() {
  gl_Position = uMvp * vec4(aPos, 1.0);
  gl_Position.z -= uBias;
  gl_PointSize = uSize;
}`;

const POINT_FS = `
precision mediump float;
uniform vec4 uColor;
void main() {
  vec2 uv = gl_PointCoord - vec2(0.5);
  float d = dot(uv, uv);
  if (d > 0.25) discard;
  float glow = smoothstep(0.25, 0.0, d);
  gl_FragColor = vec4(uColor.rgb, uColor.a * glow);
}`;

const SAT_VS = `
attribute vec3 aPos;
attribute vec3 aNormal;
attribute vec3 aColor;
uniform mat4 uMvp;
uniform mat4 uModel;
varying vec3 vNormal;
varying vec3 vColor;
void main() {
  vNormal = mat3(uModel) * aNormal;
  vColor = aColor;
  gl_Position = uMvp * vec4(aPos, 1.0);
}`;

const SAT_FS = `
precision mediump float;
uniform vec3 uLight;
varying vec3 vNormal;
varying vec3 vColor;
void main() {
  float lambert = max(dot(normalize(vNormal), normalize(uLight)), 0.0);
  gl_FragColor = vec4(vColor * (0.28 + lambert * 0.9), 1.0);
}`;

const STARS = (() => {
  const count = 420;
  const data = new Float32Array(count * 3);
  for (let i = 0; i < count; i += 1) {
    const u = ((i * 97) % 1000) / 1000;
    const v = ((i * 57) % 1000) / 1000;
    const theta = u * Math.PI * 2;
    const phi = Math.acos(2 * v - 1);
    const radius = 12;
    data[i * 3] = Math.sin(phi) * Math.cos(theta) * radius;
    data[i * 3 + 1] = Math.cos(phi) * radius;
    data[i * 3 + 2] = Math.sin(phi) * Math.sin(theta) * radius;
  }
  return data;
})();

const SATS = [
  { radius: 1.28, incl: 0.42, node: 0.4, speed: 0.16, phase: 0.6 },
  { radius: 1.42, incl: 0.95, node: 1.8, speed: 0.12, phase: 2.2 },
  { radius: 1.56, incl: 0.28, node: 3.1, speed: 0.1, phase: 4.0 },
  { radius: 1.7, incl: 1.15, node: 4.6, speed: 0.08, phase: 1.1 },
];

function buffer(gl, target, data, usage) {
  const handle = gl.createBuffer();
  gl.bindBuffer(target, handle);
  gl.bufferData(target, data, usage || gl.STATIC_DRAW);
  return handle;
}

function closeEnough(pose) {
  return pose.alt < CLOSE + 0.12 && Math.hypot(turn(pose.lon, TASHKENT[0]), pose.lat - TASHKENT[1]) < 7;
}

function ringPositions(radiusDeg, spin) {
  const out = new Float32Array(73 * 3);
  const lat0 = (TASHKENT[1] * Math.PI) / 180;
  const lon0 = (TASHKENT[0] * Math.PI) / 180;
  const ang = (radiusDeg * Math.PI) / 180;
  for (let i = 0; i <= 72; i += 1) {
    const bearing = (i / 72) * Math.PI * 2 + spin;
    const lat2 = Math.asin(Math.sin(lat0) * Math.cos(ang) + Math.cos(lat0) * Math.sin(ang) * Math.cos(bearing));
    const lon2 = lon0 + Math.atan2(Math.sin(bearing) * Math.sin(ang) * Math.cos(lat0), Math.cos(ang) - Math.sin(lat0) * Math.sin(lat2));
    const point = sphere((lon2 * 180) / Math.PI, (lat2 * 180) / Math.PI, 1.01);
    out[i * 3] = point[0];
    out[i * 3 + 1] = point[1];
    out[i * 3 + 2] = point[2];
  }
  return out;
}

export function GlobeCanvas({ motion, focus, anchorRef, onFar, onNear, hover, active, aim, onPick, onHover, zoomRef, reveal = 0 }) {
  const ref = useRef(null);
  const svgRef = useRef(null);
  const pathRef = useRef({});
  const motionRef = useRef(motion);
  const focusRef = useRef(focus);
  const anchorRefProp = useRef(anchorRef);
  const onFarRef = useRef(onFar);
  const onNearRef = useRef(onNear);
  const aimRef = useRef(aim);
  const onPickRef = useRef(onPick);
  const onHoverRef = useRef(onHover);
  motionRef.current = motion;
  focusRef.current = focus;
  anchorRefProp.current = anchorRef;
  onFarRef.current = onFar;
  onNearRef.current = onNear;
  aimRef.current = aim;
  onPickRef.current = onPick;
  onHoverRef.current = onHover;

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return undefined;
    const gl = canvas.getContext("webgl", { alpha: true, antialias: true, premultipliedAlpha: false });
    if (!gl) return undefined;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const pose = { lon: 65, lat: 36, alt: FAR, drag: false, px: 0, py: 0, hold: 0, last: 0, lock: 0, born: 0 };
    let tween = null;
    let modeSeen = "";
    let aimSeen = "";
    let focusKey = "";
    let lost = false;
    let frame = 0;
    const resources = [];
    const track = (kind, value) => {
      resources.push([kind, value]);
      return value;
    };

    const earth = sphereMesh(64, 128, 1);
    const atmos = sphereMesh(40, 80, 1.018);
    const borders = borderLines();
    const idleArc = IDLE_ARCS.map((pair) => arcPositions(pair[0], pair[1], 0.09, 48));
    const sat = satelliteMesh();
    const active = {};

    let earthProg;
    let lightsTex = null;
    let cityBuf = null;
    let atmosProg;
    let lineProg;
    let pointProg;
    let satProg;
    let texture = null;
    let posBuf;
    let normalBuf;
    let uvBuf;
    let indexBuf;
    let atmosPos;
    let atmosNormal;
    let atmosIndex;
    let starBuf;
    let satPos;
    let satNormal;
    let satColor;
    let lineBuf = {};
    let idleBuf = [];
    let focusBuf = null;
    let focusCount = 0;
    let particleBuf;
    let ringBuf;
    let arcPool = [];

    const upload = () => {
      earthProg = track("program", program(gl, EARTH_VS, EARTH_FS));
      atmosProg = track("program", program(gl, ATMOS_VS, ATMOS_FS));
      lineProg = track("program", program(gl, LINE_VS, LINE_FS));
      pointProg = track("program", program(gl, POINT_VS, POINT_FS));
      satProg = track("program", program(gl, SAT_VS, SAT_FS));
      posBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, earth.positions));
      normalBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, earth.normals));
      uvBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, earth.uvs));
      indexBuf = track("buffer", buffer(gl, gl.ELEMENT_ARRAY_BUFFER, earth.indices));
      atmosPos = track("buffer", buffer(gl, gl.ARRAY_BUFFER, atmos.positions));
      atmosNormal = track("buffer", buffer(gl, gl.ARRAY_BUFFER, atmos.normals));
      atmosIndex = track("buffer", buffer(gl, gl.ELEMENT_ARRAY_BUFFER, atmos.indices));
      starBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, STARS));
      satPos = track("buffer", buffer(gl, gl.ARRAY_BUFFER, sat.positions));
      satNormal = track("buffer", buffer(gl, gl.ARRAY_BUFFER, sat.normals));
      satColor = track("buffer", buffer(gl, gl.ARRAY_BUFFER, sat.colors));
      Object.keys(borders).forEach((code) => {
        const data = new Float32Array(borders[code]);
        lineBuf[code] = { buf: track("buffer", buffer(gl, gl.ARRAY_BUFFER, data)), count: data.length / 3 };
      });
      idleBuf = idleArc.map((data) => ({ buf: track("buffer", buffer(gl, gl.ARRAY_BUFFER, data)), count: data.length / 3 }));
      particleBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, new Float32Array(180), gl.DYNAMIC_DRAW));
      ringBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, new Float32Array(73 * 3), gl.DYNAMIC_DRAW));
      arcPool = [0, 1, 2, 3, 4, 5].map(() => track("buffer", gl.createBuffer()));
      const maps = buildEarthMaps(document.documentElement.dataset.theme === "light" ? "light" : "dark");
      const uploadMap = (source) => {
        const pixels = source.getContext("2d").getImageData(0, 0, source.width, source.height);
        const raw = new Uint8Array(pixels.data.buffer, pixels.data.byteOffset, pixels.data.byteLength);
        const handle = track("texture", gl.createTexture());
        gl.bindTexture(gl.TEXTURE_2D, handle);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, pixels.width, pixels.height, 0, gl.RGBA, gl.UNSIGNED_BYTE, raw);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        return handle;
      };
      texture = uploadMap(maps.surface);
      lightsTex = uploadMap(maps.lights);
      const cityData = new Float32Array(VECTOR_CITIES.flatMap(([lon, lat]) => sphere(lon, lat, 1.012)));
      cityBuf = track("buffer", buffer(gl, gl.ARRAY_BUFFER, cityData));
      const ext = gl.getExtension("EXT_texture_filter_anisotropic") || gl.getExtension("WEBKIT_EXT_texture_filter_anisotropic");
      if (ext) {
        const max = Math.min(8, gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT));
        [texture, lightsTex].forEach((handle) => {
          gl.bindTexture(gl.TEXTURE_2D, handle);
          gl.texParameterf(gl.TEXTURE_2D, ext.TEXTURE_MAX_ANISOTROPY_EXT, max);
        });
      }
    };

    const dispose = () => {
      resources.splice(0).forEach(([kind, value]) => {
        if (kind === "buffer") gl.deleteBuffer(value);
        else if (kind === "texture") gl.deleteTexture(value);
        else gl.deleteProgram(value);
      });
      if (focusBuf) gl.deleteBuffer(focusBuf);
      focusBuf = null;
    };

    const syncFocus = (codes) => {
      const key = codes.join(",");
      if (key === focusKey && focusBuf) return;
      focusKey = key;
      const merged = [];
      codes.forEach((code) => {
        if (borders[code]) merged.push(...borders[code]);
      });
      const data = new Float32Array(merged);
      if (focusBuf) gl.deleteBuffer(focusBuf);
      focusBuf = data.length ? buffer(gl, gl.ARRAY_BUFFER, data) : null;
      focusCount = data.length / 3;
      const arcs = codes.filter((code) => CAPITAL[code] && code !== "UZ").map((code) => arcPositions(CAPITAL[code], TASHKENT, 0.22, 56));
      active.arcs = arcs;
      active.points = codes.filter((code) => CAPITAL[code]).map((code) => sphere(CAPITAL[code][0], CAPITAL[code][1], 1.02));
    };

    const drawLines = (mvp, handle, count, color, bias) => {
      if (!handle || count < 2) return;
      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(gl.getUniformLocation(lineProg, "uMvp"), false, mvp);
      gl.uniform4fv(gl.getUniformLocation(lineProg, "uColor"), color);
      gl.uniform1f(gl.getUniformLocation(lineProg, "uBias"), bias);
      gl.bindBuffer(gl.ARRAY_BUFFER, handle);
      const loc = gl.getAttribLocation(lineProg, "aPos");
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINES, 0, count);
    };

    const drawStrip = (mvpMatrix, handle, count, color, bias) => {
      if (!handle || count < 2) return;
      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(gl.getUniformLocation(lineProg, "uMvp"), false, mvpMatrix);
      gl.uniform4fv(gl.getUniformLocation(lineProg, "uColor"), color);
      gl.uniform1f(gl.getUniformLocation(lineProg, "uBias"), bias);
      gl.bindBuffer(gl.ARRAY_BUFFER, handle);
      const loc = gl.getAttribLocation(lineProg, "aPos");
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINE_STRIP, 0, count);
    };

    try {
      upload();
    } catch (error) {
      dispose();
      return undefined;
    }

    const repaintEarth = () => {
      if (!texture || !lightsTex) return;
      const maps = buildEarthMaps(document.documentElement.dataset.theme === "light" ? "light" : "dark");
      const push = (handle, source) => {
        const pixels = source.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, source.width, source.height);
        gl.bindTexture(gl.TEXTURE_2D, handle);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, pixels.width, pixels.height, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels.data);
        gl.generateMipmap(gl.TEXTURE_2D);
      };
      push(texture, maps.surface);
      push(lightsTex, maps.lights);
    };
    window.addEventListener("lingvo-theme", repaintEarth);

    const world = canvas.closest(".exec-world") || canvas;
    const frameView = { fov: 0.8, aspect: 1, eye: [0, 0, 3], model: identity() };
    let paintStamp = "";
    let press = null;
    let hoverSeen = "";
    const hitCountry = (clientX, clientY) => {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return "";
      const nx = ((clientX - rect.left) / rect.width) * 2 - 1;
      const ny = 1 - ((clientY - rect.top) / rect.height) * 2;
      if (nx < -1.05 || nx > 1.05 || ny < -1.05 || ny > 1.05) return "";
      const tanHalf = Math.tan(frameView.fov / 2);
      const dx = nx * frameView.aspect * tanHalf;
      const dy = ny * tanHalf;
      const len = Math.hypot(dx, dy, 1) || 1;
      const dir = [dx / len, dy / len, -1 / len];
      const eye = frameView.eye;
      const b = eye[0] * dir[0] + eye[1] * dir[1] + eye[2] * dir[2];
      const disc = b * b - (eye[0] * eye[0] + eye[1] * eye[1] + eye[2] * eye[2] - 1);
      if (disc < 0) return "";
      const t = -b - Math.sqrt(disc);
      if (t <= 0) return "";
      const hit = [eye[0] + dir[0] * t, eye[1] + dir[1] * t, eye[2] + dir[2] * t];
      const local = transformPoint(transpose(frameView.model), hit[0], hit[1], hit[2]);
      const lat = Math.asin(clamp(local[1], -1, 1)) * 180 / Math.PI;
      const lon = Math.atan2(local[0], local[2]) * 180 / Math.PI;
      for (let index = 0; index < HIT_ORDER.length; index += 1) {
        const code = HIT_ORDER[index];
        if (SHAPES[code] && geoContains(SHAPES[code], [lon, lat])) return code;
      }
      return "";
    };
    const onDown = (event) => {
      if (event.button != null && event.button !== 0) return;
      if (event.target.closest?.("button, a, input, .exec-node, .exec-card, .exec-topic, .exec-detail, .exec-orb-label, .exec-dossier, .exec-doc-scroll")) return;
      const code = hitCountry(event.clientX, event.clientY);
      press = { x: event.clientX, y: event.clientY, code, moved: false };
      pose.drag = true;
      pose.px = event.clientX;
      pose.py = event.clientY;
      pose.hold = performance.now();
      if (!code) tween = null;
    };
    const onMove = (event) => {
      if (!pose.drag) {
        if (event.target.closest?.("button, a, input, .exec-node, .exec-orb-label, .exec-dossier, .exec-detail")) return;
        const code = hitCountry(event.clientX, event.clientY);
        if (code !== hoverSeen) {
          hoverSeen = code;
          onHoverRef.current?.(code);
        }
        return;
      }
      const dx = event.clientX - pose.px;
      const dy = event.clientY - pose.py;
      if (press && !press.moved && Math.hypot(event.clientX - press.x, event.clientY - press.y) < 6) return;
      if (press) press.moved = true;
      pose.px = event.clientX;
      pose.py = event.clientY;
      pose.lon += dx * 0.22;
      pose.lat = clamp(pose.lat - dy * 0.16, -72, 72);
      pose.hold = performance.now();
      tween = null;
    };
    const onUp = () => {
      if (press && !press.moved && press.code) onPickRef.current?.(press.code);
      press = null;
      pose.drag = false;
    };
    const onWheel = (event) => {
      if (event.target.closest?.(".exec-detail, .exec-dossier")) return;
      event.preventDefault();
      const next = clamp(pose.alt * Math.exp(event.deltaY * 0.00105), MIN_ALT, FAR);
      pose.alt = next;
      pose.hold = performance.now();
      pose.lock = performance.now() + 420;
      tween = null;
      if (event.deltaY < 0) {
        const span = FAR - CLOSE;
        const closeness = clamp(1 - (next - CLOSE) / span, 0, 1);
        const kick = Math.min(0.62, (0.16 + closeness * 0.5) * Math.min(1, Math.abs(event.deltaY) / 90));
        pose.lon += turn(pose.lon, TASHKENT[0]) * kick;
        pose.lat += (TASHKENT[1] - pose.lat) * kick;
        if (next <= CLOSE + 0.34) onNearRef.current?.();
      } else if (next >= FAR - 0.12) onFarRef.current?.();
    };
    const onLost = (event) => {
      event.preventDefault();
      lost = true;
    };
    const onRestored = () => {
      lost = false;
      try { upload(); } catch (error) { lost = true; }
    };

    if (zoomRef) {
      zoomRef.current = {
        nudge(direction) {
          const factor = direction > 0 ? 1.16 : 1 / 1.16;
          pose.alt = clamp(pose.alt * factor, MIN_ALT, FAR);
          pose.hold = performance.now();
          pose.lock = performance.now() + 480;
          tween = null;
          if (direction < 0 && pose.alt <= CLOSE + 0.34) onNearRef.current?.();
          else if (direction > 0 && pose.alt >= FAR - 0.12) onFarRef.current?.();
        },
      };
    }
    world.addEventListener("pointerdown", onDown);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    world.addEventListener("wheel", onWheel, { passive: false });
    const resize = new ResizeObserver(() => {
      const parent = canvas.parentElement;
      if (!parent) return;
      const rect = parent.getBoundingClientRect();
      const nextWidth = Math.max(1, Math.floor(rect.width * Math.min(2, window.devicePixelRatio || 1)));
      const nextHeight = Math.max(1, Math.floor(rect.height * Math.min(2, window.devicePixelRatio || 1)));
      if (canvas.width !== nextWidth || canvas.height !== nextHeight) {
        canvas.width = nextWidth;
        canvas.height = nextHeight;
      }
    });
    resize.observe(canvas.parentElement || canvas);
    canvas.addEventListener("webglcontextlost", onLost);
    canvas.addEventListener("webglcontextrestored", onRestored);

    const tick = (now) => {
      frame = requestAnimationFrame(tick);
      if (lost) return;
      const parent = canvas.parentElement;
      const rect = parent ? parent.getBoundingClientRect() : { width: 640, height: 420 };
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const width = Math.max(1, rect.width);
      const height = Math.max(1, rect.height);
      const pixelWidth = Math.floor(width * dpr);
      const pixelHeight = Math.floor(height * dpr);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
      const mode = motionRef.current;
      if (mode !== modeSeen) {
        modeSeen = mode;
        const wheelOwnsHold = mode === "hold" && now < pose.lock;
        if (!reduced && (mode === "approach" || mode === "hold") && !closeEnough(pose) && !wheelOwnsHold) {
          tween = { from: { ...pose }, to: { lon: TASHKENT[0], lat: TASHKENT[1], alt: CLOSE }, t0: now, ms: 1700, ease: easeOutQuint };
        } else if (!reduced && mode === "retreat") {
          tween = { from: { ...pose }, to: { lon: 65, lat: 36, alt: FAR }, t0: now, ms: 1500, ease: easeOutCubic };
        } else if (reduced && (mode === "approach" || mode === "hold")) {
          pose.lon = TASHKENT[0];
          pose.lat = TASHKENT[1];
          pose.alt = CLOSE;
          tween = null;
        } else if (reduced && mode === "retreat") {
          pose.lon = 65;
          pose.lat = 36;
          pose.alt = FAR;
          tween = null;
        }
      }
      if (tween && mode === "hold" && now < pose.lock && !tween.aim) tween = null;
      const aimNow = aimRef.current;
      if (aimNow && aimNow.id && aimNow.id !== aimSeen && !pose.drag) {
        aimSeen = aimNow.id;
        if (reduced) {
          pose.lon = aimNow.lon;
          pose.lat = aimNow.lat;
          pose.alt = clamp(aimNow.alt, MIN_ALT, CLOSE);
          tween = null;
        } else {
          tween = {
            from: { lon: pose.lon, lat: pose.lat, alt: pose.alt },
            to: { lon: aimNow.lon, lat: aimNow.lat, alt: clamp(aimNow.alt, MIN_ALT, CLOSE) },
            t0: now,
            ms: 1700,
            ease: easeOutQuint,
            aim: true,
          };
        }
      }
      if (tween && !(now < pose.lock && mode === "hold" && !tween.aim)) {
        const t = Math.min(1, (now - tween.t0) / tween.ms);
        const eased = tween.ease(t);
        pose.lon = tween.from.lon + turn(tween.from.lon, tween.to.lon) * eased;
        pose.lat = tween.from.lat + (tween.to.lat - tween.from.lat) * eased;
        pose.alt = tween.from.alt + (tween.to.alt - tween.from.alt) * eased;
        if (t >= 1) tween = null;
      }
      const dt = now - (pose.last || now);
      pose.last = now;
      if (!pose.born) pose.born = now;
      if (!reduced && mode === "spin" && !pose.drag && !tween && now - pose.born > 1600 && now - pose.hold > 900 && pose.alt > FAR - 0.45) {
        pose.lon += dt * 0.004;
      }
      const codes = Array.isArray(focusRef.current) ? focusRef.current.filter((code) => CENTRAL.has(code)) : [];
      syncFocus(codes);

      const model = earthModel(pose.lon, pose.lat);
      const eye = [0, 0, 1 + pose.alt];
      const view = lookAt(eye, [0, 0, 0], [0, 1, 0]);
      const nearness = clamp(1 - (pose.alt - CLOSE) / (FAR - CLOSE), 0, 1);
      const aspect = width / Math.max(1, height);
      const limb = Math.asin(Math.min(0.995, 1 / (1 + pose.alt)));
      const pad = framePad(pose.alt);
      let half = limb * pad;
      if (aspect < 1) half = Math.atan(Math.tan(half) / Math.max(0.35, aspect));
      const fov = clamp(half * 2, 0.36, 1.15);
      frameView.fov = fov;
      frameView.aspect = aspect;
      frameView.eye = eye;
      frameView.model = model;
      const nearPlane = Math.min(0.02, Math.max(0.008, pose.alt * 0.2));
      const proj = perspective(fov, aspect, nearPlane, 40);
      canvas.dataset.alt = pose.alt.toFixed(3);
      canvas.dataset.min = String(MIN_ALT);
      const vp = multiply(proj, view);
      const mvp = multiply(vp, model);

      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.disable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
      gl.useProgram(pointProg);
      gl.uniformMatrix4fv(gl.getUniformLocation(pointProg, "uMvp"), false, vp);
      gl.uniform1f(gl.getUniformLocation(pointProg, "uSize"), 1.7 * dpr);
      gl.uniform1f(gl.getUniformLocation(pointProg, "uBias"), 0);
      gl.uniform4f(gl.getUniformLocation(pointProg, "uColor"), 0.85, 0.9, 1, 0.85);
      gl.bindBuffer(gl.ARRAY_BUFFER, starBuf);
      const starLoc = gl.getAttribLocation(pointProg, "aPos");
      gl.enableVertexAttribArray(starLoc);
      gl.vertexAttribPointer(starLoc, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.POINTS, 0, STARS.length / 3);

      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(true);
      gl.disable(gl.BLEND);
      gl.useProgram(earthProg);
      gl.uniformMatrix4fv(gl.getUniformLocation(earthProg, "uMvp"), false, mvp);
      gl.uniformMatrix4fv(gl.getUniformLocation(earthProg, "uModel"), false, model);
      gl.uniformMatrix4fv(gl.getUniformLocation(earthProg, "uView"), false, view);
      gl.uniform3f(gl.getUniformLocation(earthProg, "uEye"), eye[0], eye[1], eye[2]);
      const pastClose = clamp((CLOSE - pose.alt) / (CLOSE - MIN_ALT), 0, 1);
      gl.uniform1f(gl.getUniformLocation(earthProg, "uZoom"), clamp(nearness, 0, 1) + pastClose);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.uniform1i(gl.getUniformLocation(earthProg, "uTex"), 0);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, lightsTex);
      gl.uniform1i(gl.getUniformLocation(earthProg, "uLights"), 1);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
      const pLoc = gl.getAttribLocation(earthProg, "aPos");
      gl.enableVertexAttribArray(pLoc);
      gl.vertexAttribPointer(pLoc, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, normalBuf);
      const nLoc = gl.getAttribLocation(earthProg, "aNormal");
      gl.enableVertexAttribArray(nLoc);
      gl.vertexAttribPointer(nLoc, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, uvBuf);
      const uLoc = gl.getAttribLocation(earthProg, "aUv");
      gl.enableVertexAttribArray(uLoc);
      gl.vertexAttribPointer(uLoc, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indexBuf);
      gl.drawElements(gl.TRIANGLES, earth.indices.length, gl.UNSIGNED_SHORT, 0);

      if (nearness > 0.5 && nearness < 0.86 && cityBuf) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
        gl.depthMask(false);
        gl.useProgram(pointProg);
        gl.uniformMatrix4fv(gl.getUniformLocation(pointProg, "uMvp"), false, mvp);
        gl.uniform1f(gl.getUniformLocation(pointProg, "uSize"), 2.8 * dpr);
        gl.uniform1f(gl.getUniformLocation(pointProg, "uBias"), 0.002);
        gl.uniform4f(gl.getUniformLocation(pointProg, "uColor"), 0.984, 0.749, 0.141, 0.42);
        gl.bindBuffer(gl.ARRAY_BUFFER, cityBuf);
        const cityLoc = gl.getAttribLocation(pointProg, "aPos");
        gl.enableVertexAttribArray(cityLoc);
        gl.vertexAttribPointer(cityLoc, 3, gl.FLOAT, false, 0, 0);
        gl.drawArrays(gl.POINTS, 0, VECTOR_CITIES.length);
      }

      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      const borderFade = 0.35 * (1 - clamp(nearness, 0, 1) * 0.8);
      drawLines(mvp, lineBuf.other.buf, lineBuf.other.count, [226 / 255, 232 / 255, 240 / 255, borderFade], 0.001);
      if (svgRef.current) {
        const stamp = pose.lon.toFixed(2) + "|" + pose.lat.toFixed(2) + "|" + pose.alt.toFixed(3) + "|" + Math.round(width) + "|" + Math.round(height);
        if (stamp !== paintStamp) {
        paintStamp = stamp;
        const paint = (code) => {
          const rings = BORDER_RINGS[code];
          const node = pathRef.current[code];
          if (!rings || !node) return;
          let d = "";
          rings.forEach((ring) => {
            let pen = false;
            let broken = false;
            const stride = ring.length > 240 ? Math.ceil(ring.length / 240) : 1;
            for (let index = 0; index < ring.length; index += stride) {
              const local = sphere(ring[index][0], ring[index][1], 1);
              const worldPoint = transformPoint(model, local[0], local[1], local[2]);
              const facing = worldPoint[0] * eye[0] + worldPoint[1] * eye[1] + worldPoint[2] * eye[2];
              const w = mvp[3] * local[0] + mvp[7] * local[1] + mvp[11] * local[2] + mvp[15];
              if (w <= 0.05 || facing <= 0.12) {
                if (pen) broken = true;
                pen = false;
                continue;
              }
              const clip = transformPoint(mvp, local[0], local[1], local[2]);
              const x = (clip[0] / w * 0.5 + 0.5) * 100;
              const y = (1 - (clip[1] / w * 0.5 + 0.5)) * 100;
              d += (pen ? "L" : "M") + x.toFixed(2) + " " + y.toFixed(2) + " ";
              pen = true;
            }
            if (pen && !broken) d += "Z ";
          });
          if (node.getAttribute("d") !== d) node.setAttribute("d", d);
        };
        NEIGHBORS.forEach(paint);
        paint("UZ");
        }
      }

      const idleAlpha = (1 - clamp((nearness - 0.28) / 0.45, 0, 1));
      if (idleAlpha > 0.04 && !codes.length) {
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
        idleBuf.forEach((item) => drawStrip(mvp, item.buf, item.count, [0.22, 0.74, 0.97, idleAlpha * 0.42], 0.0012));
      }

      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(false);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
      gl.useProgram(atmosProg);
      gl.uniformMatrix4fv(gl.getUniformLocation(atmosProg, "uMvp"), false, multiply(vp, model));
      gl.uniformMatrix4fv(gl.getUniformLocation(atmosProg, "uModel"), false, model);
      gl.uniform3f(gl.getUniformLocation(atmosProg, "uEye"), eye[0], eye[1], eye[2]);
      gl.bindBuffer(gl.ARRAY_BUFFER, atmosPos);
      const ap = gl.getAttribLocation(atmosProg, "aPos");
      gl.enableVertexAttribArray(ap);
      gl.vertexAttribPointer(ap, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, atmosNormal);
      const an = gl.getAttribLocation(atmosProg, "aNormal");
      gl.enableVertexAttribArray(an);
      gl.vertexAttribPointer(an, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, atmosIndex);
      gl.drawElements(gl.TRIANGLES, atmos.indices.length, gl.UNSIGNED_SHORT, 0);

      gl.disable(gl.BLEND);
      gl.depthMask(true);
      gl.useProgram(satProg);
      SATS.forEach((item) => {
        const satM = satelliteMatrix(now * 0.001, item);
        gl.uniformMatrix4fv(gl.getUniformLocation(satProg, "uMvp"), false, multiply(vp, satM));
        gl.uniformMatrix4fv(gl.getUniformLocation(satProg, "uModel"), false, satM);
        gl.uniform3f(gl.getUniformLocation(satProg, "uLight"), -0.4, 0.8, 0.45);
        gl.bindBuffer(gl.ARRAY_BUFFER, satPos);
        const sp = gl.getAttribLocation(satProg, "aPos");
        gl.enableVertexAttribArray(sp);
        gl.vertexAttribPointer(sp, 3, gl.FLOAT, false, 0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, satNormal);
        const sn = gl.getAttribLocation(satProg, "aNormal");
        gl.enableVertexAttribArray(sn);
        gl.vertexAttribPointer(sn, 3, gl.FLOAT, false, 0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, satColor);
        const sc = gl.getAttribLocation(satProg, "aColor");
        gl.enableVertexAttribArray(sc);
        gl.vertexAttribPointer(sc, 3, gl.FLOAT, false, 0, 0);
        gl.drawArrays(gl.TRIANGLES, 0, sat.count);
      });

      if (anchorRefProp.current) {
        const bag = {};
        Object.keys(CAPITAL).forEach((code) => {
          const local = sphere(CAPITAL[code][0], CAPITAL[code][1], 1);
          const worldPoint = transformPoint(model, local[0], local[1], local[2]);
          const facing = worldPoint[0] * eye[0] + worldPoint[1] * eye[1] + worldPoint[2] * eye[2];
          const clip = transformPoint(mvp, local[0], local[1], local[2]);
          const w = mvp[3] * local[0] + mvp[7] * local[1] + mvp[11] * local[2] + mvp[15];
          if (w <= 0.05 || facing <= 0.08) {
            bag[code] = { x: 50, y: 50, on: false };
            return;
          }
          const nx = clip[0] / w;
          const ny = clip[1] / w;
          bag[code] = {
            x: (nx * 0.5 + 0.5) * 100,
            y: (1 - (ny * 0.5 + 0.5)) * 100,
            on: nx > -1.05 && nx < 1.05 && ny > -1.05 && ny < 1.05,
          };
        });
        anchorRefProp.current.current = bag;
      }
    };
    frame = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(frame);
      world.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      world.removeEventListener("wheel", onWheel);
      resize.disconnect();
      window.removeEventListener("lingvo-theme", repaintEarth);
      canvas.removeEventListener("webglcontextlost", onLost);
      canvas.removeEventListener("webglcontextrestored", onRestored);
      if (zoomRef) zoomRef.current = null;
      dispose();
    };
  }, []);

  const [drawOn, setDrawOn] = useState(false);
  const revealSeen = useRef(0);
  useEffect(() => {
    if (!reveal || reveal === revealSeen.current) return undefined;
    revealSeen.current = reveal;
    setDrawOn(true);
    const timer = window.setTimeout(() => setDrawOn(false), 1680);
    return () => window.clearTimeout(timer);
  }, [reveal]);

  const countryClass = (code) => "exec-country"
    + (active === code ? " is-on" : "")
    + (active && active !== code ? " is-dim" : "")
    + (hover === code ? " is-hot" : "");

  return (
    <>
      <canvas ref={ref} className="exec-globe-canvas" aria-label="Oflayn uch o‘lchamli Yer shari" />
      <svg ref={svgRef} className={"exec-globe-borders" + (drawOn ? " is-draw" : "")} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {NEIGHBORS.map((code, index) => (
          <path
            key={code}
            ref={(node) => { pathRef.current[code] = node; }}
            className={countryClass(code)}
            data-country={code}
            pathLength="1"
            style={drawOn ? { animationDelay: (80 + index * 80) + "ms" } : undefined}
          />
        ))}
        <path ref={(node) => { pathRef.current.UZ = node; }} className="exec-country-uz" data-country="UZ" pathLength="1" />
      </svg>
    </>
  );
}
