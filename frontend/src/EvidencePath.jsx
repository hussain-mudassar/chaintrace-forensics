import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { humanDuration, short } from "./format.js";
import { CATEGORY_NAMES, describeFinding, marksFor } from "./evidence.js";

// The one path drawing shared by the overview, workspace and methodology. Text is laid out in real pixels
// and never scales: wide columns when they fit, otherwise a vertical tree with the same facts.
const ROW = 54;
const MONO = 7.6; // widest advance of the 12.5px mono, used to decide where a label fits
const SANS = 6.6;
const HALF = 47; // half the width of a shortened address
const END = 54; // room kept at each side for a centred address
const MIN_GAP = 214;
const addr = (id) => short(id, 4);
const mono = (t) => t.length * MONO;
const clip = (l, w) => {
  const t = mono(l.amount) <= w ? l.amount : l.amountShort;
  return mono(t) <= w ? t : `${t.slice(0, Math.max(3, Math.floor(w / MONO) - 1))}…`;
};
const delayText = (l) => (l.delayS === null ? "" : `after ${humanDuration(l.delayS)}`);
const GAP_TEXT = "link not in the displayed data";

function hopName(col) {
  return col === 0 ? "Traced wallet" : col < 0 ? "Paid in" : `Hop ${col}`;
}

// ---- Wide: one column per hop, right angles only ----------------------------------------------------
function wideLayout(path, W) {
  const cols = [...new Set(path.nodes.map((n) => n.col))].sort((a, b) => a - b);
  const first = cols[0];
  const span = Math.max(1, cols[cols.length - 1] - first);
  const left = first === 0 ? 16 : END;
  const gapX = (W - left - END) / span;
  const x = (col) => left + (col - first) * gapX;
  // A category word needs its own line, so every row below one moves down.
  const worded = [...new Set(path.nodes.filter((n) => n.entity || n.repeat).map((n) => n.row))];
  const y = (row) => 52 + row * ROW + 16 * worded.filter((r) => r <= row - 0.5).length;
  const at = new Map(path.nodes.map((n) => [n.key, { x: x(n.col), y: y(n.row), n }]));
  const count = (side, key) => path.links.filter((l) => l[side] === key).length;
  const segments = [];
  const texts = [];
  for (const l of path.links) {
    const a = at.get(l.from), b = at.get(l.to);
    const merge = count("to", l.to) > 1;
    const split = count("from", l.from) > 1;
    const straight = Math.abs(a.y - b.y) < 0.5;
    const outX = a.x + (a.n.col === 0 && first === 0 ? 100 : HALF + 10);
    const inX = b.x - HALF - 10;
    const turn = merge ? inX : outX;
    const d = straight ? `M${a.x} ${a.y}H${b.x}` : `M${a.x} ${a.y}H${turn}V${b.y}H${b.x}`;
    segments.push({ key: l.key, d, gap: l.gap, step: a.n.col - first });
    const row = merge ? a : b;
    const start = !merge && (split || !straight || (a.n.col === 0 && first === 0)) ? outX + 10 : a.x + 14;
    const room = (merge ? inX : b.x - 12) - start;
    const ty = row.y - 9;
    if (l.gap) {
      texts.push({ key: l.key, cls: "path-note", x: start, y: ty, t: GAP_TEXT });
      continue;
    }
    const amount = clip(l, room);
    texts.push({ key: `${l.key}a`, link: l.key, cls: "path-amount", x: start, y: ty, t: amount, full: l.amount });
    const delay = delayText(l);
    if (!delay) continue;
    const beside = mono(amount) + 10 + delay.length * SANS <= room;
    texts.push({ key: `${l.key}d`, link: l.key, cls: "path-delay", t: delay,
      x: beside ? start + mono(amount) + 10 : Math.max(start, row === a ? a.x + HALF + 6 : start),
      y: beside ? ty : row.y + 17 });
  }
  const rootLeft = first === 0;
  const nodes = path.nodes.map((n) => {
    const p = at.get(n.key);
    const isLeft = n.col === 0 && rootLeft;
    return { n, x: p.x, y: p.y, tx: isLeft ? 8 : p.x, ty: p.y + 22, anchor: isLeft ? "start" : "middle",
      box: { x: isLeft ? 2 : p.x - HALF - 2, y: p.y - 13, w: 2 * HALF + 4, h: 41 + (n.entity || n.repeat ? 14 : 0) } };
  });
  const heads = cols.map((c) => ({ c, x: c === 0 && rootLeft ? 8 : x(c), anchor: c === 0 && rootLeft ? "start" : "middle" }));
  const bottom = Math.max(...nodes.map((p) => p.y)) + 46;
  return { segments, texts, nodes, heads, H: bottom };
}

// ---- Tall: an indented tree, three short lines per branch at most ------------------------------------
function tallLayout(path, W) {
  const INDENT = 26;
  const segments = [];
  const texts = [];
  const nodes = [];
  const byKey = new Map(path.nodes.map((n) => [n.key, n]));
  const outOf = (key) => path.links.filter((l) => l.from === key).sort((a, b) => byKey.get(a.to).row - byKey.get(b.to).row);
  let y = 20;
  const put = (n, depth, l, again) => {
    const x = 16 + depth * INDENT;
    const own = y;
    const tx = x + (n.col === 0 ? 18 : 14);
    nodes.push({ n, x, y: own, tx, ty: own + 4, anchor: "start", again, key: again ? `${n.key}+${l.from}` : n.key,
      box: { x: x - 11, y: own - 14, w: tx - x + 11 + 2 * HALF, h: 28 } });
    const note = again ? "same address as above" : n.repeat ? "already on this path" : n.entity ? CATEGORY_NAMES[n.entity.category] || "Known" : null;
    let line = own + 4;
    const right = (cls, t, full) => texts.push({ key: `${l.key}${cls}`, link: l.key, cls, x: W - 2, y: line, t, full, anchor: "end" });
    if (n.col === 0) {
      texts.push({ key: "root", cls: "path-head", x: W - 2, y: line, t: hopName(0), anchor: "end" });
    } else if (l) {
      if (l.gap) {
        line += note ? 35 : 18;
        texts.push({ key: l.key, cls: "path-note", x: tx, y: line, t: GAP_TEXT });
      } else {
        if (mono(l.amount) > W - tx - 2 * HALF - 12) line += note ? 35 : 18;
        right("path-amount", clip(l, W - tx), l.amount);
        if (delayText(l)) { line += note && note.length > 14 && line === own + 4 ? 34 : 17; right("path-delay", delayText(l)); }
      }
    }
    if (note && line < own + 21) line = own + 21;
    y = line + 23;
    return { x, y: own };
  };
  for (const l of path.links.filter((k) => byKey.get(k.from).col < 0)) {
    const p = put(byKey.get(l.from), 1, l, false);
    segments.push({ key: l.key, gap: false, step: 0, up: true, d: (ry) => `M${p.x} ${p.y}H16V${ry}` });
  }
  const placed = new Set();
  const root = byKey.get(`${path.root}@0`);
  const walk = (n, depth, from, l) => {
    const again = placed.has(n.key);
    placed.add(n.key);
    const p = put(n, depth, l, again);
    if (l) segments.push({ key: l.key, gap: l.gap, step: depth, d: `M${from.x} ${from.y}V${p.y}H${p.x}` });
    if (!l) segments.forEach((s) => { if (s.up) s.d = s.d(p.y); });
    if (!again) for (const k of outOf(n.key)) walk(byKey.get(k.to), depth + 1, p, k);
    if (depth === 1) y += 8;
  };
  walk(root, 0, null, null);
  return { segments, texts, nodes, heads: [], H: y - 4 };
}

function NodeMark({ n, x, y }) {
  if (n.col === 0 && !n.repeat) return <rect className="path-root" x={x - 8} y={y - 8} width="16" height="16" />;
  if (n.entity) return <rect className="path-node" x={x - 6.5} y={y - 6.5} width="13" height="13" />;
  return <circle className="path-node" cx={x} cy={y} r={6} />;
}

/**
 * path      buildPath(report, …)            report    the same report
 * selected  finding index or null           onSelect  (index) => void; omit it for a still diagram
 * title, aside, controls, note              frame content; `controls` sit in the frame's head
 * onOpenGroup(hop), onExpand()              grouped addresses / hidden cited addresses
 * draw      true draws the marker along the path once when the selection changes
 */
export default function EvidencePath({ path, report, selected = null, onSelect, title, aside, controls, note,
  onOpenGroup, onExpand, draw = false, showKey = true, label }) {
  const box = useRef(null);
  const [W, setW] = useState(0);
  const [focus, setFocus] = useState(null);
  const uid = useId();
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => setW(Math.floor(el.clientWidth));
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  const marks = useMemo(() => marksFor(path, report, selected), [path, report, selected]);
  const columns = new Set(path.nodes.map((n) => n.col)).size;
  const wide = W >= 640 && W >= END * 2 + (columns - 1) * MIN_GAP;
  const plan = useMemo(() => (W ? (wide ? wideLayout(path, W) : tallLayout(path, W)) : null), [path, W, wide]);

  const findingOf = (n) => n.subjectOf[0] ?? (selected !== null && n.findings.includes(selected) ? selected : n.findings[0]);
  const nameOf = (n) => {
    const i = findingOf(n);
    const f = i === undefined ? null : describeFinding(report.findings[i], report);
    const kind = n.entity ? ` ${CATEGORY_NAMES[n.entity.category] || "Known"}: ${n.entity.label}.` : "";
    return `${n.id}, ${hopName(n.col)}.${kind}${f ? ` ${f.rule}: ${f.summary}. Select this finding.` : ""}`;
  };
  const marked = plan?.segments.filter((s) => marks.links.has(s.key) && !s.gap) || [];
  const isInteractive = (n) => Boolean(onSelect) && findingOf(n) !== undefined;
  const hidden = Object.entries(path.hiddenCited);
  const hasEntity = path.nodes.some((n) => n.entity);

  return (
    <figure className="path-figure" aria-labelledby={title ? `${uid}t` : undefined}>
      {(title || aside || controls) && (
        <div className="path-frame-head">
          {title && <strong id={`${uid}t`}>{title}</strong>}
          {aside && <span className="path-aside">{aside}</span>}
          {controls}
        </div>
      )}
      <div className="path-body">
        <div className="path-measure" ref={box}>
          {plan && (
            <svg className={`path-svg ${wide ? "is-wide" : "is-tall"}`} width={W} height={plan.H} viewBox={`0 0 ${W} ${plan.H}`}
                 role="group" aria-label={label || title || "Evidence path"}>
              {plan.heads.map((h) => (
                <text key={h.c} className="path-head" x={h.x} y="14" textAnchor={h.anchor}>{hopName(h.c)}</text>
              ))}
              <g key={`m${selected}`} aria-hidden="true">
                {marked.map((s) => (
                  <path key={s.key} className={`path-marker${draw ? ` is-drawn step-${Math.min(3, s.step)}` : ""}`} d={s.d} pathLength="1" />
                ))}
              </g>
              <g aria-hidden="true">
                {plan.segments.filter((s) => s.gap || !marks.links.has(s.key)).map((s) => (
                  <path key={s.key} className={s.gap ? "path-gap" : "path-line"} d={s.d} />
                ))}
                {marked.map((s) => <path key={s.key} className="path-line is-cited" d={s.d} />)}
              </g>
              {plan.texts.map((t) => (
                <text key={t.key} className={`${t.cls}${t.link && marks.links.has(t.link) ? " is-cited" : ""}`} x={t.x} y={t.y}
                      textAnchor={t.anchor || "start"}>{t.t}{t.full && t.full !== t.t ? <title>{t.full}</title> : null}</text>
              ))}
              {plan.nodes.map(({ n, x, y, tx, ty, anchor, box: hit, again, key }) => {
                const on = marks.nodes.has(n.key);
                const act = isInteractive(n) && !again;
                const pick = () => onSelect(findingOf(n));
                const kind = again ? "same address as above" : n.repeat ? "already on this path" : n.entity ? CATEGORY_NAMES[n.entity.category] || "Known" : null;
                return (
                  <g key={key || n.key} className={`path-stop${on ? " is-cited" : ""}${act ? " is-button" : ""}`}
                     {...(act ? { role: "button", tabIndex: 0, "aria-label": nameOf(n), "aria-pressed": selected !== null && findingOf(n) === selected,
                       onClick: pick, onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } } } : {})}
                     onFocus={() => setFocus(n)} onBlur={() => setFocus(null)}
                     onMouseEnter={() => setFocus(n)} onMouseLeave={() => setFocus(null)}>
                    <rect className="path-hit" x={hit.x} y={hit.y} width={hit.w} height={hit.h} rx="3" />
                    <NodeMark n={n} x={x} y={y} />
                    <text className="path-addr" x={tx} y={ty} textAnchor={anchor}>{addr(n.id)}</text>
                    {kind && <text className="path-kind" x={tx} y={ty + (wide ? 15 : 17)} textAnchor={anchor}>{kind}</text>}
                    {!act && <title>{n.id}</title>}
                  </g>
                );
              })}
            </svg>
          )}
        </div>
      </div>
      {(note || showKey) && (
        <figcaption className="path-frame-foot">
          {note && <p>{note}</p>}
          {showKey && (
            <div className="path-key">
              <span><svg width="14" height="14" aria-hidden="true"><rect className="path-root" x="1" y="1" width="12" height="12" /></svg>Traced wallet</span>
              {path.nodes.length > 1 && <span><svg width="14" height="14" aria-hidden="true"><circle className="path-node" cx="7" cy="7" r="5.5" /></svg>Cited address</span>}
              {hasEntity && <span><svg width="14" height="14" aria-hidden="true"><rect className="path-node" x="1.5" y="1.5" width="11" height="11" /></svg>Known address</span>}
            </div>
          )}
          {onExpand && hidden.length > 0 && (
            <button type="button" className="text-btn" onClick={onExpand}>
              Show {hidden.reduce((t, [, c]) => t + c, 0).toLocaleString("en-US")} other cited addresses
            </button>
          )}
          {onOpenGroup && path.groups.length > 0 && (
            <div className="path-groups">
              <span>Grouped, not cited:</span>
              {path.groups.map((g) => (
                <button type="button" key={g.hop} className="text-btn" onClick={() => onOpenGroup(g.hop)}>
                  +{g.ids.length} other {g.ids.length === 1 ? "address" : "addresses"} {g.hop === 0 ? "that paid in" : `at hop ${g.hop}`}
                </button>
              ))}
            </div>
          )}
          {onSelect && (
            <p className="path-readout">{focus ? <>Full address <code>{focus.id}</code></> : "Point at or tab to an address to read it in full."}</p>
          )}
        </figcaption>
      )}
    </figure>
  );
}
