import { useEffect, useRef } from "react";

// Ambient fund-flow network behind the hero: seeded (deterministic) layout, slow drift,
// pulses moving source -> target along directed edges. Static frame under reduced motion.
function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function buildNetwork() {
  const r = rng(20261210);
  const cols = 8;
  const nodes = [];
  for (let c = 0; c < cols; c += 1) {
    const rows = 3 + Math.floor(r() * 4);
    for (let k = 0; k < rows; k += 1) {
      nodes.push({
        col: c,
        x: (c + 0.5) / cols + (r() - 0.5) * 0.06,
        y: (k + 0.5) / rows + (r() - 0.5) * 0.12,
        phase: r() * Math.PI * 2,
        amp: 0.004 + r() * 0.008,
        hot: r() < 0.12,
      });
    }
  }
  const edges = [];
  nodes.forEach((n, i) => {
    const next = nodes.map((m, j) => [m, j]).filter(([m]) => m.col === n.col + 1);
    if (!next.length) return;
    const fan = 1 + Math.floor(r() * 2);
    for (let f = 0; f < fan; f += 1) {
      const [, j] = next[Math.floor(r() * next.length)];
      if (!edges.some((e) => e.a === i && e.b === j)) {
        edges.push({ a: i, b: j, speed: 0.04 + r() * 0.06, offset: r() });
      }
    }
  });
  return { nodes, edges };
}

export default function FlowCanvas() {
  const ref = useRef(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;
    const { nodes, edges } = buildNetwork();
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    let w = 0;
    let h = 0;
    let raf = 0;
    let running = !reduce;

    const pos = (n, t) => [
      (n.x + Math.sin(t * 0.15 + n.phase) * n.amp) * w,
      (n.y + Math.cos(t * 0.12 + n.phase) * n.amp * 1.4) * h,
    ];

    const draw = (ms) => {
      const t = ms / 1000;
      ctx.clearRect(0, 0, w, h);
      const P = nodes.map((n) => pos(n, t));
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(17,17,17,0.16)";
      ctx.beginPath();
      edges.forEach((e) => {
        ctx.moveTo(P[e.a][0], P[e.a][1]);
        ctx.lineTo(P[e.b][0], P[e.b][1]);
      });
      ctx.stroke();
      edges.forEach((e, idx) => {
        const hot = idx % 3 === 0;
        const k = (t * e.speed + e.offset) % 1;
        const [ax, ay] = P[e.a];
        const [bx, by] = P[e.b];
        const fade = Math.sin(k * Math.PI);
        if (hot) {
          // Burnt-orange pulse with a short comet tail along the directed edge.
          ctx.strokeStyle = "#D9541E";
          ctx.lineWidth = 1.6;
          for (let s = 0; s < 4; s += 1) {
            const k0 = Math.max(0, k - 0.045 * (s + 1));
            const k1 = Math.max(0, k - 0.045 * s);
            ctx.globalAlpha = fade * (0.55 - s * 0.13);
            ctx.beginPath();
            ctx.moveTo(ax + (bx - ax) * k0, ay + (by - ay) * k0);
            ctx.lineTo(ax + (bx - ax) * k1, ay + (by - ay) * k1);
            ctx.stroke();
          }
          ctx.globalAlpha = fade;
          ctx.fillStyle = "#D9541E";
          ctx.beginPath();
          ctx.arc(ax + (bx - ax) * k, ay + (by - ay) * k, 2.4, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.globalAlpha = fade * 0.8;
          ctx.fillStyle = "#111111";
          ctx.fillRect(ax + (bx - ax) * k - 1.25, ay + (by - ay) * k - 1.25, 2.5, 2.5);
        }
      });
      ctx.lineWidth = 1;
      ctx.globalAlpha = 1;
      nodes.forEach((n, i) => {
        const [x, y] = P[i];
        ctx.beginPath();
        ctx.arc(x, y, n.hot ? 4 : 3, 0, Math.PI * 2);
        ctx.fillStyle = "#FBF8F2";
        ctx.fill();
        ctx.strokeStyle = n.hot ? "#D9541E" : "rgba(17,17,17,0.55)";
        ctx.stroke();
      });
    };

    const frame = (ms) => {
      draw(ms);
      if (running) raf = requestAnimationFrame(frame);
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = rect.width;
      h = rect.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (!running) draw(0);
    };

    const onVis = () => {
      if (reduce) return;
      cancelAnimationFrame(raf);
      running = document.visibilityState === "visible";
      if (running) raf = requestAnimationFrame(frame);
    };

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    ro?.observe(canvas);
    resize();
    document.addEventListener("visibilitychange", onVis);
    if (running) raf = requestAnimationFrame(frame);
    return () => {
      running = false;
      cancelAnimationFrame(raf);
      ro?.disconnect();
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  return <canvas className="flow-canvas" ref={ref} aria-hidden="true" />;
}
