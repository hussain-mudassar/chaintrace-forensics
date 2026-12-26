import { useEffect, useMemo, useRef, useState } from "react";
import { buildEclipse, makeLight, measures, point, reach, runTime, TURN_S } from "./eclipse.js";
import { fmtAmount, fmtClock, fmtDay, humanDuration, short } from "./format.js";
import { assetLabel } from "./sanitize.js";

const CELL = 2; // CSS px per dither cell
const SPREAD = 1.6; // the light reaches past the drawing, so its canvas is larger
const ART_SPEED = 3; // the hero has no pause button, so its light must be over within five seconds
const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches || window.matchMedia("(max-width: 767px)").matches;
const amount = (e) => `${fmtAmount(e.value)} ${assetLabel(e.asset)}`;

function useSize(box) {
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => setSize((was) => (was.w === el.clientWidth && was.h === el.clientHeight ? was : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, [box]);
  return size;
}

/** Draws the light on a canvas. `auto` plays it once when it is ready; otherwise it is a finished picture until `press`. */
function useLight({ eclipse, end, box, canvas, chosen = -1, auto = false, speed = 1 }) {
  const light = useRef(null);
  const run = useRef({ t: Infinity, played: !auto });
  const [state, setState] = useState("done"); // playing | paused | done
  const [moves, setMoves] = useState(false);
  const chosenNow = useRef(chosen);
  chosenNow.current = chosen;

  // Worked out in idle time and in short slices, and only once the drawing is near the window.
  useEffect(() => {
    const ctx = canvas.current?.getContext?.("2d");
    if (!eclipse || !end || !ctx) return undefined;
    const side = Math.ceil((end * 2 * SPREAD) / CELL) * CELL;
    let made = null, timer = 0, idle = 0;
    const prepare = () => {
      made ||= makeLight(eclipse, end, side, CELL);
      if (!made.work(8)) { timer = setTimeout(prepare, 0); return; }
      canvas.current.width = side / CELL;
      canvas.current.height = side / CELL;
      light.current = made.paint;
      const can = !still();
      setMoves(can);
      if (can && !run.current.played) { run.current = { t: 0, played: true }; setState("playing"); }
      made.paint(ctx, run.current.t, chosenNow.current);
      canvas.current.classList.add("is-lit");
    };
    const begin = () => {
      if (window.requestIdleCallback) idle = window.requestIdleCallback(prepare, { timeout: 1500 });
      else timer = setTimeout(prepare, 200);
    };
    const io = typeof IntersectionObserver !== "undefined"
      ? new IntersectionObserver(([e]) => { if (e.isIntersecting) { io.disconnect(); begin(); } }, { rootMargin: "400px" }) : null;
    if (io) io.observe(box.current); else begin();
    return () => { io?.disconnect(); clearTimeout(timer); if (idle) window.cancelIdleCallback(idle); };
  }, [eclipse, end, box, canvas]);

  useEffect(() => {
    const ctx = canvas.current?.getContext?.("2d");
    if (light.current && ctx && state !== "playing") light.current(ctx, run.current.t, chosen);
  }, [chosen, state, canvas]);

  // It waits while the drawing is off screen or the tab is hidden.
  useEffect(() => {
    if (state !== "playing" || !eclipse) return undefined;
    const ctx = canvas.current.getContext("2d");
    const finish = runTime(eclipse);
    let last = null, seen = true, frame = 0;
    const tick = (now) => {
      frame = 0;
      if (!seen || document.hidden) return;
      if (last !== null) run.current.t += Math.min(0.1, (now - last) / 1000) * speed;
      last = now;
      if (run.current.t >= finish) { run.current.t = Infinity; setState("done"); return; }
      light.current?.(ctx, run.current.t, chosenNow.current);
      frame = requestAnimationFrame(tick);
    };
    const wake = () => { last = null; if (!frame && seen && !document.hidden) frame = requestAnimationFrame(tick); };
    const io = typeof IntersectionObserver !== "undefined" ? new IntersectionObserver(([e]) => { seen = e.isIntersecting; wake(); }) : null;
    io?.observe(box.current);
    document.addEventListener("visibilitychange", wake);
    wake();
    return () => { cancelAnimationFrame(frame); io?.disconnect(); document.removeEventListener("visibilitychange", wake); };
  }, [state, eclipse, speed, box, canvas]);

  // Reduced motion can be turned on at any moment: finish the picture and take the button away.
  useEffect(() => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
    const stop = () => { if (calm.matches) { run.current.t = Infinity; setMoves(false); setState("done"); } };
    calm.addEventListener("change", stop);
    return () => calm.removeEventListener("change", stop);
  }, []);

  const press = () => {
    if (still()) return;
    if (state === "playing") { setState("paused"); return; }
    if (state === "done") run.current.t = 0;
    setState("playing");
  };
  return { state, moves, press };
}

/** The hero: the same real payments as artwork. No words, no controls, hidden from screen readers. */
export function EclipseArt({ report }) {
  const eclipse = useMemo(() => buildEclipse(report), [report]);
  const box = useRef(null);
  const canvas = useRef(null);
  const { w, h } = useSize(box);
  const end = w ? Math.floor(Math.min(w / 2 - 14, h / 2 - (w < 768 ? 28 : 56))) : 0;
  useLight({ eclipse, end, box, canvas, auto: true, speed: ART_SPEED });
  const m = measures(end);
  return (
    <div className="hero-art" ref={box} aria-hidden="true">
      {eclipse && end > 0 && (
        <svg className="eclipse-rays" width={w} height={h} viewBox={`${-w / 2} ${-h / 2} ${w} ${h}`} focusable="false">
          <circle className="eclipse-disc" r={m.disc} />
          {eclipse.rays.map((r) => {
            const [x0, y0] = point(r.angle, m.disc), [x1, y1] = point(r.angle, m.disc + m.leg * (r.inShare + r.outShare));
            return <path key={r.id} className="eclipse-line" d={`M${x0} ${y0}L${x1} ${y1}`} />;
          })}
        </svg>
      )}
      <canvas ref={canvas} className="eclipse-light" width="1" height="1" />
    </div>
  );
}

/**
 * The traced wallet as an eclipse. The disc is the wallet and each ray is one payment out of it, clockwise by time.
 * The canvas is only light: the SVG over it carries the same rays, so nothing is lost where no canvas is drawn.
 */
export default function Eclipse({ report, name, selected, onSelect, onOpen, busy, children }) {
  const eclipse = useMemo(() => buildEclipse(report), [report]);
  const box = useRef(null);
  const canvas = useRef(null);
  const size = useSize(box);
  const end = size.w ? Math.max(70, reach(size.w, size.h)) : 0; // how far the longest ray goes
  const [near, setNear] = useState(null); // the ray under the pointer or the keyboard
  const chosen = eclipse ? eclipse.rays.findIndex((r) => r.finding === selected) : -1;
  const { state, moves, press } = useLight({ eclipse, end, box, canvas, chosen });

  if (!eclipse) return null;
  const { rays, total, asset, spanS } = eclipse;
  const m = measures(end);
  const shown = rays[near ?? chosen] || null;
  const days = fmtDay(rays[0].arrived.timestamp);
  return (
    <figure className="eclipse" aria-labelledby="eclipse-t">
      <div className="eclipse-sky" ref={box}>
        <canvas ref={canvas} className="eclipse-light" width="1" height="1" aria-hidden="true" />
        {end > 0 && (
          <svg className="eclipse-rays" width={size.w} height={size.h} viewBox={`${-size.w / 2} ${-size.h / 2} ${size.w} ${size.h}`} role="group"
               aria-label="Payments out of the traced wallet, in time order">
            <circle className="eclipse-disc" r={m.disc} />
            {m.disc >= 80 && <g className="eclipse-wallet" aria-hidden="true" textAnchor="middle">
              <text className="eclipse-small" y={-m.disc * 0.4}>Traced wallet</text>
              <text className="eclipse-total" y={m.disc * 0.06}>{fmtAmount(total)}</text>
              <text className="eclipse-small" y={m.disc * 0.3}>{assetLabel(asset)} out in {humanDuration(spanS)}</text>
              <text className="eclipse-addr" y={m.disc * 0.54}>{short(report.root, 4)}</text>
            </g>}
            {rays.map((r, i) => {
              const inner = m.disc + m.leg * r.inShare, tip = inner + m.leg * r.outShare;
              const [x0, y0] = point(r.angle, m.disc), [x1, y1] = point(r.angle, inner), [x2, y2] = point(r.angle, tip);
              const [tx, ty] = point(r.angle, tip + m.label);
              const side = Math.sin(r.angle);
              const anchor = Math.abs(side) < 0.3 ? "middle" : side > 0 ? "start" : "end";
              const on = i === chosen;
              return (
                <g key={r.id} className={`eclipse-ray${on ? " is-on" : ""}${i === near ? " is-near" : ""}`} role="button" tabIndex={0} aria-pressed={on}
                   aria-label={`${r.id}. Received ${amount(r.arrived)} at ${fmtClock(r.arrived.timestamp)} UTC, sent ${amount(r.left)} on after ${humanDuration(r.delayS)}. Select this finding.`}
                   onClick={() => onSelect(r.finding)} onMouseEnter={() => setNear(i)} onMouseLeave={() => setNear(null)}
                   onFocus={() => setNear(i)} onBlur={() => setNear(null)}
                   onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(r.finding); } }}>
                  <path className="eclipse-hit" d={`M${x0} ${y0}L${tx} ${ty}`} />
                  <rect className="eclipse-focus" x={m.disc + 3} y="-11" width={tip - m.disc + 8} height="22" transform={`rotate(${(r.angle * 180) / Math.PI - 90})`} />
                  <path className="eclipse-line" d={`M${x0} ${y0}L${x2} ${y2}`} />
                  <circle className="eclipse-stop" cx={x1} cy={y1} r="4.5" />
                  <circle className="eclipse-stop" cx={x2} cy={y2} r="4.5" />
                  <text x={tx} y={ty + (side * side < 0.09 ? (ty < 0 ? -10 : 12) : -2)} textAnchor={anchor}>
                    <tspan className="eclipse-amount">{amount(r.arrived)}</tspan>
                    <tspan className="eclipse-delay" x={tx} dy="16">{humanDuration(r.delayS)}</tspan>
                  </text>
                </g>
              );
            })}
          </svg>
        )}
      </div>
      <figcaption className="eclipse-foot">
        <div className="eclipse-about">
          {end > 0 && m.disc < 80 && <p className="eclipse-said">Traced wallet <code>{short(report.root, 4)}</code>: <strong>{fmtAmount(total)} {assetLabel(asset)}</strong> out in {humanDuration(spanS)}.</p>}
          <p id="eclipse-t"><strong>{name}, cached copy.</strong> {days}</p>
          <p>Each ray is one payment out of the wallet, then the payment that followed. Clockwise by time, one turn is {TURN_S / 60} minutes.
            A longer ray is a larger amount. The time shown is how long the money waited.</p>
        </div>
        <div className="eclipse-readout">
          {shown ? (
            <>
              <p><code>{shown.id}</code></p>
              <p>Received <strong>{amount(shown.arrived)}</strong> at {fmtClock(shown.arrived.timestamp)} UTC. Sent <strong>{amount(shown.left)}</strong> on
                after <strong>{humanDuration(shown.delayS)}</strong>.</p>
            </>
          ) : <p>Select a ray to read its address, amount and delay.</p>}
        </div>
        <div className="eclipse-acts">
          <button type="button" className="btn" aria-disabled={busy || chosen < 0 || undefined} onClick={() => { if (chosen >= 0) onOpen(selected); }}>Open this finding</button>
          {moves && <button type="button" className="text-btn" onClick={press}>{state === "playing" ? "Pause the light" : state === "paused" ? "Resume the light" : "Replay in real order"}</button>}
          {children}
        </div>
      </figcaption>
    </figure>
  );
}
