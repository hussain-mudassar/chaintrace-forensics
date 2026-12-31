// The eclipse of the real case, as data and as light. Plain functions: no JSX, no JSON imports.
// Every ray is one payment out of the traced wallet, with the payment that followed it.
import { exitDelay, sumDecimals } from "./evidence.js";

export const TURN_S = 1800; // one full turn of the dial, clockwise from the first payment
const REAL_S_PER_S = 130; // the light runs 130 times faster than the transfers did
const TRAVEL_S = 0.3; // time the light takes along half a ray; shorter than the quickest real delay on this scale
const UNLIT = 0.5; // a ray the light has not reached yet is dimmer, never missing

/** The rays of a report: its rapid exits in time order, or null when they do not fit one turn. */
export function buildEclipse(report) {
  const rays = report.findings.map((f, finding) => {
    if (f.heuristic_id !== "RAPID_EXIT") return null;
    const arrived = f.evidence.find((e) => e.role === "seed_inflow");
    const left = f.evidence.find((e) => e.role === "exit");
    return arrived && left ? { finding, id: f.subject, arrived, left, delayS: exitDelay(f) } : null;
  }).filter(Boolean).sort((a, b) => a.arrived.timestamp - b.arrived.timestamp || (a.id < b.id ? -1 : 1));
  if (!rays.length) return null;
  const start = rays[0].arrived.timestamp;
  const spanS = rays[rays.length - 1].arrived.timestamp - start;
  if (spanS >= TURN_S || new Set(rays.map((r) => r.arrived.asset)).size > 1) return null;
  const most = Math.max(...rays.map((r) => Number(r.arrived.value)));
  return {
    spanS,
    total: sumDecimals(rays.map((r) => r.arrived.value)),
    asset: rays[0].arrived.asset,
    rays: rays.map((r) => ({
      ...r,
      angle: ((r.arrived.timestamp - start) / TURN_S) * 2 * Math.PI, // 0 is straight up
      inShare: Number(r.arrived.value) / most,
      outShare: Number(r.left.value) / most,
      leavesAt: (r.arrived.timestamp - start) / REAL_S_PER_S,
      movesOnAt: (r.arrived.timestamp - start + r.delayS) / REAL_S_PER_S,
    })),
  };
}

export const runTime = (eclipse) => Math.max(...eclipse.rays.map((r) => r.movesOnAt)) + TRAVEL_S + 0.6;

/** Sizes in CSS px when the longest ray ends `end` from the centre. Half a ray is as long as its amount says. */
export function measures(end) {
  const disc = end * (end < 180 ? 0.58 : 0.515); // a small drawing keeps room for the words in the disc
  return { disc, leg: (end - disc) / 2, label: 18 };
}
/** The longest ray that leaves room for every label in a box this size. */
export const reach = (width, height) => Math.floor(Math.min(width / 2 - 78, height / 2 - 48));
export const point = (angle, r) => [Math.sin(angle) * r, -Math.cos(angle) * r];

// 8x8 ordered dither, the usual Bayer matrix.
const BAYER = (() => {
  let m = [[0]];
  while (m.length < 8) {
    const n = m.length;
    m = Array.from({ length: n * 2 }, (_, y) => Array.from({ length: n * 2 }, (_, x) =>
      4 * m[y % n][x % n] + [[0, 2], [3, 1]][y < n ? 0 : 1][x < n ? 0 : 1]));
  }
  return m.flat().map((v) => (v + 0.5) / 64);
})();
// From the page's own navy through teal and cyan to ice.
const TONES = [[7, 29, 41], [6, 56, 70], [8, 100, 119], [38, 150, 172], [110, 212, 228], [226, 250, 253]];
const DISC = [4, 12, 14];

// Fixed texture inside the glow. It carries no data and stays faint.
function grain(a) {
  const n = 120, x = ((a / (2 * Math.PI)) * n + n) % n, i = Math.floor(x), f = x - i;
  const h = (k) => { const s = Math.sin((k % n) * 127.1 + 11.7) * 43758.5453; return s - Math.floor(s); };
  return h(i) + (h(i + 1) - h(i)) * f * f * (3 - 2 * f);
}

/**
 * Works out once what each cell can receive, then paints any moment of the run quickly. The first part is slow, so the
 * caller runs `work(ms)` in short slices until it returns true, and the address form never waits for it.
 */
export function makeLight(eclipse, reachPx, size, cell) {
  const n = Math.ceil(size / cell);
  const { disc, leg } = measures(reachPx);
  const at = [], rayA = [], glowA = [], coreA = [], rayB = [], glowB = [], rad = [], rest = [], threshold = [];
  const image = new ImageData(n, n);
  const px = new Uint32Array(image.data.buffer);
  const pack = ([r, g, b]) => (255 << 24) | (b << 16) | (g << 8) | r;
  const tones = TONES.map(pack), black = pack(DISC);
  const k = reachPx / 285;
  const turn = 2 * Math.PI;
  const shape = eclipse.rays.map((r) => ({ angle: r.angle, share: r.inShare, end: leg * (r.inShare + r.outShare) }));

  function row(y) {
    for (let x = 0; x < n; x++) {
      const dx = (x + 0.5) * cell - size / 2, dy = (y + 0.5) * cell - size / 2;
      const r = Math.sqrt(dx * dx + dy * dy), i = y * n + x;
      if (r < disc) { px[i] = black; continue; }
      if (r > size / 2) continue;
      const d = r - disc;
      const theta = (Math.atan2(dx, -dy) + turn) % turn;
      const fall = (0.95 * Math.exp(-d / (30 * k)) + 0.36 * Math.exp(-d / (88 * k))) * (0.72 + 0.56 * grain(theta));
      let a = 0, b = 0, aCore = 0, aGlow = 0, bAll = 0; // the two rays that light this cell most
      for (let j = 0; j < shape.length; j++) {
        const ray = shape[j];
        let off = Math.abs(theta - ray.angle);
        if (off > Math.PI) off = turn - off;
        if (off > 1) continue;
        const along = Math.min(1, d / ray.end);
        const across = (r * Math.sin(off)) / ((11 * (1 - 0.75 * along) + 1.5) * k);
        const past = d > ray.end ? Math.exp(-(((d - ray.end) / (9 * k)) ** 2)) : 1;
        const core = across < 3 ? Math.exp(-across * across) * past * (1 - 0.35 * along) : 0;
        const glow = Math.exp(-((off / 0.3) ** 2)) * fall * ray.share;
        const all = core + glow;
        if (all > aCore + aGlow) { b = a; bAll = aCore + aGlow; a = j; aCore = core; aGlow = glow; } else if (all > bAll) { b = j; bAll = all; }
      }
      const rim = 0.55 * Math.exp(-((d / (3.2 * k)) ** 2)) + 0.13 * Math.exp(-d / (46 * k)); // decoration: closes the disc
      if (aCore + aGlow + bAll + rim < 0.012) continue;
      at.push(i); rayA.push(a); glowA.push(aGlow); coreA.push(aCore); rayB.push(b); glowB.push(bAll);
      rad.push(d); rest.push(rim); threshold.push(BAYER[(y % 8) * 8 + (x % 8)]);
    }
  }
  let next = 0;
  const work = (ms) => {
    const until = performance.now() + ms;
    while (next < n && performance.now() < until) row(next++);
    return next >= n;
  };
  const legs = eclipse.rays.map((r) => [leg * r.inShare, leg * r.outShare]);
  const top = TONES.length - 1;

  /** `t` in seconds of the run; Infinity is the finished picture. `chosen` is a ray index or -1. */
  function paint(ctx, t, chosen) {
    const front = eclipse.rays.map((r, j) => {
      if (t === Infinity) return Infinity;
      if (t < r.leavesAt) return -1;
      const first = Math.min(1, (t - r.leavesAt) / TRAVEL_S), second = Math.min(1, Math.max(0, (t - r.movesOnAt) / TRAVEL_S));
      return second >= 1 ? Infinity : legs[j][0] * first + legs[j][1] * second;
    });
    const near = front.map((f) => (f < 0 ? UNLIT : 1));
    for (let c = 0; c < at.length; c++) {
      const a = rayA[c], f = front[a], d = rad[c];
      const lit = d <= f ? 1 : UNLIT;
      const head = f > 0 && f !== Infinity ? 0.7 * Math.exp(-(((d - f) / 9) ** 2)) : 0;
      const pick = chosen < 0 || chosen === a ? 1 : 0.8;
      const v = (coreA[c] * (lit + head) + glowA[c] * near[a]) * pick + glowB[c] * near[rayB[c]] * (chosen < 0 || chosen === rayB[c] ? 1 : 0.8) + rest[c];
      const soft = v < 0.12 ? (v * v) / 0.12 : v; // the edge of the glow thins out instead of stopping
      const s = Math.min(0.999, soft) * top, base = Math.floor(s);
      px[at[c]] = tones[Math.min(top, base + (s - base > threshold[c] ? 1 : 0))];
    }
    ctx.putImageData(image, 0, 0);
  }
  return { work, paint };
}
