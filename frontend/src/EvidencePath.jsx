import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { humanDuration, short } from "./format.js";
import { CATEGORY_NAMES, describeFinding, fitAmount, groupWords, marksFor } from "./evidence.js";
import { textUnits } from "./sanitize.js";

// The one path drawing shared by the overview, workspace and methodology. Text is laid out in real pixels
// and never scales: wide columns when they fit, otherwise a vertical tree with the same facts.
const MONO = 7.6; // widest advance of the 12.5px mono, used to decide where a label fits
const SANS = 6.6;
const HALF = 47; // half the width of a shortened address
const END = 54; // room kept at each side for a centred address
const ROOMY_GAP = 214; // from here an amount and its delay share one line
const MIN_GAP = 172; // below this the tree reads better
const MIN_WIDE = 480; // phones always get the tree
const addr = (id) => short(id, 4);
const mono = (t) => textUnits(t) * MONO;
const clip = (l, w) => fitAmount(l, Math.floor(w / MONO));
const delayText = (l) => (l.delayS === null ? "" : `after ${humanDuration(l.delayS)}`);
const gapText = (path) => (path.cut ? "no link in this copy" : "no link in this data");
const amountClass = (t) => (/^\d[\d,]* transfers?$/.test(t) ? "path-amount path-count" : "path-amount"); // a count is not an amount
const kindOf = (n) => (n.note ? n.note : n.entity ? CATEGORY_NAMES[n.entity.category] || "Known" : n.splitOff ? "split off" : null);

export const JOIN_NOTE = "The bright line without a band links this finding to the traced wallet. The finding does not cite those transfers.";
export const CitedKey = () => (
  <span><svg width="26" height="14" aria-hidden="true"><path className="path-marker" d="M0 7H26" /><path className="path-line is-cited" d="M0 7H26" /></svg>Cited by this finding</span>
);

function hopName(col) {
  return col === 0 ? "Traced wallet" : col < 0 ? "Paid in" : `Hop ${col}`;
}

// ---- Wide: one column per hop, right angles only ----------------------------------------------------
function wideLayout(path, W, forceStack = false) {
  const cols = [...new Set(path.nodes.map((n) => n.col))].sort((a, b) => a - b);
  const first = cols[0];
  const span = Math.max(1, cols[cols.length - 1] - first);
  const left = first === 0 ? 16 : END;
  const gapX = (W - left - END) / span;
  const x = (col) => left + (col - first) * gapX;
  const stacked = forceStack || gapX < ROOMY_GAP; // a delay that has no room beside its amount goes above it, in taller rows
  const ROW = stacked ? 70 : 56;
  // A word under an address needs its own line, so every row below one moves down.
  const worded = [...new Set(path.nodes.filter(kindOf).map((n) => n.row))];
  const y = (row) => (stacked ? 64 : 54) + row * ROW + 16 * worded.filter((r) => r <= row - 0.5).length;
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
    const from = l.gap && split && !straight ? outX : a.x; // the shared stem belongs to the recorded transfers
    const d = straight ? `M${a.x} ${a.y}H${b.x}` : `M${from} ${a.y}H${turn}V${b.y}H${b.x}`;
    segments.push({ key: l.key, d, gap: l.gap, step: a.n.col - first });
    const row = merge ? a : b;
    const start = !merge && (split || !straight || (a.n.col === 0 && first === 0)) ? outX + 10 : a.x + 14;
    const room = (merge ? inX : b.x - 12) - start;
    const ty = row.y - 11;
    if (l.gap) {
      const [t, cut] = [gapText(path), gapText(path).lastIndexOf(" ", 10)];
      const fits = t.length * SANS <= room;
      if (!fits && !stacked) return wideLayout(path, W, true);
      if (!fits) texts.push({ key: `${l.key}1`, cls: "path-note", x: start, y: ty - 16, t: t.slice(0, cut) });
      texts.push({ key: l.key, cls: "path-note", x: start, y: ty, t: fits ? t : t.slice(cut + 1) });
      continue;
    }
    const amount = clip(l, room);
    const delay = delayText(l);
    const beside = !delay || mono(amount) + 10 + delay.length * SANS <= room;
    if (!beside && !stacked) return wideLayout(path, W, true);
    texts.push({ key: `${l.key}a`, link: l.key, cls: amountClass(amount), x: start, y: ty, t: amount, full: l.amount, tail: beside ? delay : "" });
    if (!beside) texts.push({ key: `${l.key}d`, link: l.key, cls: "path-delay", t: delay, x: start, y: ty - 16 });
  }
  const rootLeft = first === 0;
  const nodes = path.nodes.map((n) => {
    const p = at.get(n.key);
    const isLeft = n.col === 0 && rootLeft;
    return { n, x: p.x, y: p.y, tx: isLeft ? 8 : p.x, ty: p.y + 22, anchor: isLeft ? "start" : "middle",
      box: { x: isLeft ? 2 : p.x - HALF - 2, y: p.y - 13, w: 2 * HALF + 4, h: 41 + (kindOf(n) ? 14 : 0) } };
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
    nodes.push({ n, x, y: own, tx, ty: own + 4, anchor: "start", again, via: l, key: again ? `${n.key}+${l.from}` : n.key,
      box: { x: x - 11, y: own - 14, w: tx - x + 11 + 2 * HALF, h: 28 } });
    const note = again ? "same address" : n.col < 0 ? "paid in" : kindOf(n);
    let line = own + 4;
    const right = (cls, t, full) => texts.push({ key: `${l.key}${cls}`, link: l.key, cls, x: W - 2, y: line, t, full, anchor: "end" });
    if (n.key === `${path.root}@0`) {
      texts.push({ key: "root", cls: "path-head", x: W - 2, y: line, t: hopName(0), anchor: "end" });
    } else if (l) {
      if (l.gap) {
        line += note ? 35 : 18;
        texts.push({ key: l.key, cls: "path-note", x: tx, y: line, t: gapText(path) });
      } else {
        const amount = clip(l, W - tx);
        if (mono(amount) > W - tx - 2 * HALF - 40) line += note ? 35 : 18; // spare room, for readers who widen the text spacing
        right(amountClass(amount), amount, l.amount);
        const delay = delayText(l);
        if (delay) {
          const meet = note && line === own + 4 && tx + (note.length + 2) * SANS > W - 2 - delay.length * SANS;
          line += meet ? 34 : 17;
          right("path-delay", delay);
        }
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
    if (l) {
      segments.push({ key: l.key, gap: l.gap, step: depth, d: `M${from.x} ${l.gap ? from.end ?? from.y : from.y}V${p.y}H${p.x}` });
      if (!l.gap) from.end = p.y; // a gap's dashes start where the recorded transfers stop
    }
    if (!l) segments.forEach((s) => { if (typeof s.d === "function") s.d = s.d(p.y); });
    if (!again) for (const k of outOf(n.key)) walk(byKey.get(k.to), depth + 1, p, k);
    if (depth === 1) y += 8;
  };
  walk(root, 0, null, null);
  // A payer from outside the trail starts a small tree of its own.
  for (const n of path.nodes) if ((n.loose || (n.repeat && n.funder)) && !placed.has(n.key) && outOf(n.key).length) walk(n, 0, null, null);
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
 * onShowFinding()                           back to the finding's hashes, where the page has one column
 */
export default function EvidencePath({ path, report, selected = null, onSelect, title, aside, controls, note,
  onOpenGroup, onExpand, onShowFinding, showKey = true, label }) {
  const box = useRef(null);
  const [W, setW] = useState(0);
  const [focus, setFocus] = useState(null);
  const uid = useId();
  // The band is drawn along the path once per choice, never on first paint or on coming back to a view.
  const last = useRef(selected);
  const chosen = useRef(false);
  if (last.current !== selected) { last.current = selected; chosen.current = true; }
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
  const wide = W >= MIN_WIDE && W >= END * 2 + (columns - 1) * MIN_GAP;
  const plan = useMemo(() => (W ? (wide ? wideLayout(path, W) : tallLayout(path, W)) : null), [path, W, wide]);

  const findingOf = (n) => n.subjectOf[0] ?? (selected !== null && n.findings.includes(selected) ? selected : n.findings[0]);
  // The whole stop in words, because the lines say nothing to a screen reader: who paid, how much, how soon.
  const idOf = (key) => path.nodes.find((n) => n.key === key)?.id;
  const nameOf = (n, act) => {
    const i = findingOf(n);
    const f = i === undefined ? null : describeFinding(report.findings[i], report);
    const kind = n.entity ? ` ${CATEGORY_NAMES[n.entity.category] || "Known"}: ${n.entity.label}.` : n.splitOff ? " Split off." : "";
    const inn = path.links.filter((l) => l.to === n.key).map((l) => (l.gap ? `${path.cut ? "No link from the traced wallet in this copy" : "No link from the traced wallet in this data"}.`
      : `Received ${l.amount} from ${short(idOf(l.from), 4)}${l.delayS === null ? "" : `, ${humanDuration(l.delayS)} after money arrived there`}.`));
    const paid = n.col < 0 || n.loose || (n.repeat && n.funder) ? path.links.filter((l) => l.from === n.key).map((l) => `Paid ${l.amount} to ${short(idOf(l.to), 4)}.`) : [];
    const about = f && act ? ` ${n.subjectOf.length ? "" : "Part of: "}${f.rule}${f.address && !n.subjectOf.length ? ` ${report.findings[i].heuristic_id === "ENTITY_MATCH" ? "at" : "by"} ${short(f.address, 4)}` : ""}. ${f.summary}. Select this finding.` : "";
    return `${n.id}, ${n.note || hopName(n.col)}.${kind} ${[...inn, ...paid].join(" ")}${about}`.replace(/\s+/g, " ").trim();
  };
  const marked = plan?.segments.filter((s) => marks.links.has(s.key) && !s.gap) || [];
  const steps = [...new Set(marked.map((s) => s.step))].sort((a, b) => a - b);
  const drawClass = (s) => (chosen.current ? ` is-drawn of-${Math.min(3, steps.length)} step-${Math.min(3, steps.indexOf(s.step) + 1)}` : "");
  const joins = path.links.filter((l) => marks.joins.has(l.key));
  const partly = path.links.some((l) => marks.links.has(l.key) && path.reached.has(l.to));
  const joinNote = joins.some((l) => l.gap) ? (partly
    ? `Part of this finding has no link to the traced wallet in this ${path.cut ? "copy" : "data"}.`
    : path.cut ? `This copy keeps ${path.cut.kept.toLocaleString("en-US")} of ${path.cut.total.toLocaleString("en-US")} transfers. None of them links this finding to the traced wallet.`
    : "This data shows no link between this finding and the traced wallet.")
    : joins.length ? JOIN_NOTE : null;
  const isInteractive = (n) => Boolean(onSelect) && findingOf(n) !== undefined;
  const hidden = path.hiddenCited;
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
                <text key={h.c} className="path-head" aria-hidden="true" x={h.x} y="14" textAnchor={h.anchor}>{hopName(h.c)}</text>
              ))}
              <g key={`m${selected}`} aria-hidden="true">
                {marked.map((s) => (
                  <path key={s.key} className={`path-marker${drawClass(s)}`} d={s.d} pathLength="1" />
                ))}
              </g>
              <g aria-hidden="true">
                {plan.segments.filter((s) => s.gap || !marks.links.has(s.key)).sort((a, b) => marks.joins.has(a.key) - marks.joins.has(b.key)).map((s) => (
                  <path key={s.key} className={s.gap ? "path-gap" : `path-line${marks.joins.has(s.key) ? " is-join" : ""}`} d={s.d} />
                ))}
                {marked.map((s) => <path key={s.key} className="path-line is-cited" d={s.d} />)}
              </g>
              {plan.texts.map((t) => (
                <text key={t.key} aria-hidden="true" className={`${t.cls}${t.link && marks.links.has(t.link) ? " is-cited" : ""}`} x={t.x} y={t.y}
                      textAnchor={t.anchor || "start"}>{t.t}{t.tail ? <tspan className={`path-delay${marks.links.has(t.link) ? " is-cited" : ""}`} dx="10">{t.tail}</tspan> : null}{t.full && t.full !== t.t ? <title>{t.full}</title> : null}</text>
              ))}
              {plan.nodes.map(({ n, x, y, tx, ty, anchor, box: hit, again, via, key }) => {
                // In the tree one address can be drawn under several branches; only the cited branch is emphasised.
                const on = marks.nodes.has(n.key) && (!via || n.col <= 0 || marks.links.has(via.key) || marks.joins.has(via.key)
                  || (!again && marked.some((s) => path.links.find((l) => l.key === s.key).from === n.key)));
                const act = isInteractive(n) && !again;
                const pick = (e) => onSelect(findingOf(n), e.currentTarget);
                const kind = again ? "same address" : !wide && n.col < 0 ? "paid in" : kindOf(n);
                return (
                  <g key={key || n.key} className={`path-stop${on ? " is-cited" : ""}${act ? " is-button" : ""}`}
                     {...(act ? { role: "button", tabIndex: 0, "aria-label": nameOf(n, true), "aria-pressed": selected !== null && findingOf(n) === selected,
                       onClick: pick, onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(e); } } } : again ? { "aria-hidden": true } : { role: "img", "aria-label": nameOf(n, false) })}
                     onFocus={() => setFocus(n)}
                     onMouseEnter={() => setFocus(n)} {...(!act && onSelect ? { onClick: () => setFocus(n) } : {})}>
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
      {(note || showKey || joinNote) && (
        <figcaption className="path-frame-foot">
          {note && <p>{note}</p>}
          {joinNote && <p>{joinNote}</p>}
          {showKey && path.nodes.length > 1 && (
            <div className="path-key">
              <span><svg width="14" height="14" aria-hidden="true"><rect className="path-root" x="1" y="1" width="12" height="12" /></svg>Traced wallet</span>
              <span><svg width="14" height="14" aria-hidden="true"><circle className="path-node" cx="7" cy="7" r="5.5" /></svg>Address</span>
              {hasEntity && <span><svg width="14" height="14" aria-hidden="true"><rect className="path-node" x="1.5" y="1.5" width="11" height="11" /></svg>Known address</span>}
              {marked.length > 0 && <CitedKey />}
            </div>
          )}
          {showKey && path.nodes.length > 1 && <p>A hop is one payment onward from the traced wallet.{path.links.some((l) => l.delayS !== null) ? " “After” counts from when the same asset last reached the sender." : ""}</p>}
          {onExpand && hidden.stops > 0 && (
            <button type="button" className="text-btn" onClick={onExpand}>
              {hidden.addresses ? `Show ${hidden.addresses.toLocaleString("en-US")} other cited address${hidden.addresses === 1 ? "" : "es"}` : "Show every cited transfer"}
            </button>
          )}
          {onOpenGroup && path.groups.length > 0 && (
            <div className="path-groups">
              <span>{path.capped ? "Grouped:" : "Grouped, not cited:"}</span>
              {path.groups.map((g) => (
                <button type="button" key={g.hop} className="text-btn" onClick={() => onOpenGroup(g.hop)}>
                  +{g.ids.length} other {g.ids.length === 1 ? "address" : "addresses"} {groupWords(g.hop)}
                </button>
              ))}
            </div>
          )}
          {onSelect && (
            <p className="path-readout">{focus ? <>Full address <code>{focus.id}</code></> : "Select an address to read it in full."}</p>
          )}
          {onShowFinding && selected !== null && <button type="button" className="text-btn to-finding" onClick={onShowFinding}>Show the finding</button>}
        </figcaption>
      )}
    </figure>
  );
}
