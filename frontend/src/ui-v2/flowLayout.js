const WIDTH = 1200;
const HEIGHT = 700;

export function curve(from, to, bow = 0.2, sign = 1) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len;
  const ny = dx / len;
  const lift = Math.min(110, len * bow) * sign;
  const c1x = from.x + dx * 0.35 + nx * lift;
  const c1y = from.y + dy * 0.35 + ny * lift;
  const c2x = from.x + dx * 0.72 + nx * lift * 0.35;
  const c2y = from.y + dy * 0.72 + ny * lift * 0.35;
  return `M ${from.x} ${from.y} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${to.x} ${to.y}`;
}

const BOW = { KZ: 1, KG: -1, TJ: 0.7, AF: -0.9, TM: 1.05 };

export function flowPath(node, core, code) {
  return curve(node, core, 0.36, BOW[code] || 1);
}

function clamp(point, marginX = 120, marginY = 72) {
  return {
    x: Math.max(marginX, Math.min(WIDTH - marginX, point.x)),
    y: Math.max(marginY, Math.min(HEIGHT - marginY, point.y)),
  };
}

function spreadAngles(items) {
  const minGap = 0.78;
  const list = items.map((item) => ({ ...item }));
  list.sort((a, b) => a.ang - b.ang);
  for (let pass = 0; pass < 10; pass += 1) {
    for (let index = 1; index < list.length; index += 1) {
      const gap = list[index].ang - list[index - 1].ang;
      if (gap < minGap) {
        const push = (minGap - gap) / 2;
        list[index - 1].ang -= push;
        list[index].ang += push;
      }
    }
  if (list.length < 2) return list;
  const first = list[0];
  const last = list[list.length - 1];
    const wrap = (first.ang + Math.PI * 2) - last.ang;
    if (list.length > 1 && wrap < minGap) {
      const push = (minGap - wrap) / 2;
      last.ang -= push;
      first.ang += push;
    }
  }
  return list;
}

function relax(boxes) {
  for (let pass = 0; pass < 16; pass += 1) {
    for (let a = 0; a < boxes.length; a += 1) {
      for (let b = a + 1; b < boxes.length; b += 1) {
        const left = boxes[a];
        const right = boxes[b];
        const dx = right.x - left.x;
        const dy = right.y - left.y;
        const needX = (left.w + right.w) / 2 + 14;
        const needY = (left.h + right.h) / 2 + 10;
        if (Math.abs(dx) >= needX || Math.abs(dy) >= needY) continue;
        const overlapX = needX - Math.abs(dx);
        const overlapY = needY - Math.abs(dy);
        const sx = dx === 0 ? (a % 2 ? 1 : -1) : Math.sign(dx);
        const sy = dy === 0 ? 1 : Math.sign(dy);
        if (overlapX < overlapY) {
          left.x -= sx * overlapX / 2;
          right.x += sx * overlapX / 2;
        } else {
          left.y -= sy * overlapY / 2;
          right.y += sy * overlapY / 2;
        }
      }
    }
    boxes.forEach((box) => {
      box.x = Math.max(110, Math.min(WIDTH - 110, box.x));
      box.y = Math.max(64, Math.min(HEIGHT - 64, box.y));
    });
  }
}

export function placeBranches(branches, nodeByCode, core) {
  const seeded = (branches || []).map((branch) => {
    const node = nodeByCode[branch.code];
    if (!node) return null;
    return { ...branch, node, ang: Math.atan2(node.y - core.y, node.x - core.x) };
  }).filter(Boolean);
  const spread = spreadAngles(seeded);
  const draft = spread.map((item) => {
    const topics = (item.topics || []).slice(0, 3);
    const card = clamp({
      x: core.x + Math.cos(item.ang) * 228,
      y: core.y + Math.sin(item.ang) * 196,
    });
    const spots = topics.map((_, index) => {
      const shift = (index - (topics.length - 1) / 2) * 0.38;
      return clamp({
        x: core.x + Math.cos(item.ang + shift) * 340,
        y: core.y + Math.sin(item.ang + shift) * 286,
      }, 130, 78);
    });
    return { ...item, topics, card, spots };
  });
  const boxes = [];
  draft.forEach((item, index) => {
    boxes.push({ index, kind: "card", x: item.card.x, y: item.card.y, w: 188, h: 48 });
    item.spots.forEach((spot, topicIndex) => {
      boxes.push({ index, kind: "topic", topicIndex, x: spot.x, y: spot.y, w: 196, h: 42 });
    });
  });
  relax(boxes);
  return draft.map((item, index) => {
    const card = boxes.find((box) => box.index === index && box.kind === "card");
    const spots = item.spots.map((_, topicIndex) => {
      const box = boxes.find((entry) => entry.index === index && entry.kind === "topic" && entry.topicIndex === topicIndex);
      return { x: box.x, y: box.y };
    });
    return { ...item, card: { x: card.x, y: card.y }, spots };
  });
}

export function sparksFor(count, fast) {
  if (count <= 0) return 0;
  return Math.min(7, (fast ? 4 : 2) + Math.floor(count / 4));
}

export function flowStyle(count) {
  const n = Math.max(0, count || 0);
  return {
    width: 1 + Math.min(2.4, n / 6),
    opacity: Math.min(0.95, 0.22 + n * 0.08),
    sparks: sparksFor(n, false),
  };
}
