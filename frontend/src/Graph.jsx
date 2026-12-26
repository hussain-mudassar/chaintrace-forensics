import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import cytoscape from "cytoscape";
import EvidencePath, { CitedKey, JOIN_NOTE } from "./EvidencePath.jsx";
import { Ref } from "./Panel.jsx";
import { CATEGORY_NAMES, buildPath, groupWords, marksFor, transferKey } from "./evidence.js";
import { aggregateEdges, fmtAmount, short } from "./format.js";
import { assetLabel } from "./sanitize.js";

const ROW = 52;
const MIN_COLUMN = 112; // four columns fit beside the findings on a laptop
const TEXT = 12.5; // px on screen at the default zoom of 1
const INK = "#F6F3EA", SLATE = "#D7D1B8", LINE = "#8C876B", PAGE = "#0E100C", MARKER = "#575137"; // base.css tokens
const groupId = (hop) => `group:${hop}`;

const STYLE = [
  { selector: "node", style: {
    shape: "ellipse", width: 13, height: 13, "background-color": PAGE, "border-width": 1.5, "border-color": LINE,
    label: "data(name)", color: INK, "font-family": '"Atkinson Hyperlegible Mono", ui-monospace, monospace', "font-size": TEXT,
    "text-valign": "bottom", "text-margin-y": 4, "text-wrap": "wrap", "text-background-color": PAGE, "text-background-opacity": 1,
    "overlay-opacity": 0,
  } },
  { selector: "node[kind = 'root']", style: { shape: "rectangle", width: 16, height: 16, "background-color": INK, "border-color": INK } },
  { selector: "node[kind = 'known']", style: { shape: "rectangle" } },
  { selector: "node[kind = 'group']", style: {
    shape: "rectangle", width: 26, height: 14, "border-style": "dashed", "border-color": SLATE,
    "font-family": '"Atkinson Hyperlegible Next", system-ui, sans-serif', "font-size": 13,
  } },
  { selector: "node[kind = 'word']", style: { // its own node, because the category is not set in mono
    width: 1, height: 1, "background-opacity": 0, "border-width": 0, events: "no", "text-margin-y": 24,
    "font-family": '"Atkinson Hyperlegible Next", system-ui, sans-serif', "font-size": 13, color: SLATE,
  } },
  { selector: "edge", style: {
    width: 1.25, "line-color": LINE, "curve-style": "straight", "target-arrow-shape": "triangle", "target-arrow-color": LINE,
    "arrow-scale": 0.7, "overlay-opacity": 0,
  } },
  { selector: "edge.bowed", style: { "curve-style": "unbundled-bezier", "control-point-distances": 46, "control-point-weights": 0.5 } },
  { selector: "edge.cited", style: {
    width: 2.25, "line-color": INK, "target-arrow-color": INK, "z-index": 10,
    "underlay-color": MARKER, "underlay-opacity": 1, "underlay-padding": 5,
  } },
  { selector: "node.cited", style: { "border-color": INK, "border-width": 2.5, "z-index": 11 } },
  { selector: "edge.join", style: { width: 2.25, "line-color": INK, "target-arrow-color": INK, "z-index": 9 } },
  { selector: "edge.quiet", style: { visibility: "hidden" } }, // lines of an opened group show for one address at a time
  { selector: "edge.shown", style: { visibility: "visible" } },
  { selector: "edge.point", style: { "line-color": INK, "target-arrow-color": INK, width: 2.25 } },
  { selector: "node.point", style: { "border-color": INK, "border-width": 2.5 } },
];

/** Every address in the displayed data, one stand-in per hop for the grouped ones. */
function buildAll(report, open) {
  const nodes = new Map(report.graph.nodes.map((n) => [n.id, { id: n.id, hop: n.id === report.root ? 0 : Math.max(0, n.hop) }]));
  const cited = new Set([report.root]);
  const have = new Set(report.graph.edges.map(transferKey));
  const extra = [];
  report.findings.forEach((f) => f.evidence.forEach((e) => {
    if (!nodes.has(e.from) || !nodes.has(e.to)) return;
    cited.add(e.from).add(e.to);
    const k = transferKey(e);
    if (have.has(k)) return; // a capped response can drop a cited transfer from the graph
    have.add(k);
    extra.push({ ...e, source: e.from, target: e.to });
  }));
  const known = new Map(report.entity_hits.map((h) => [h.address, h]));

  const groups = new Map();
  for (const n of nodes.values()) {
    if (cited.has(n.id)) continue;
    if (!groups.has(n.hop)) groups.set(n.hop, []);
    groups.get(n.hop).push(n.id);
  }
  const standIn = new Map();
  for (const [hop, ids] of groups) if (!open.has(hop)) ids.forEach((id) => standIn.set(id, groupId(hop)));
  const shown = [...nodes.values()].filter((n) => !standIn.has(n.id)).map((n) => ({
    ...n, col: n.id === report.root ? 0 : n.hop === 0 ? -1 : n.hop, hit: known.get(n.id) || null, cited: cited.has(n.id),
  }));
  for (const [hop, ids] of groups) if (!open.has(hop)) shown.push({ id: groupId(hop), col: hop === 0 ? -1 : hop, hop, size: ids.length });

  const to = (id) => standIn.get(id) || id;
  const edges = aggregateEdges([...report.graph.edges, ...extra]
    .filter((e) => nodes.has(e.source) && nodes.has(e.target))
    .map((e) => ({ ...e, source: to(e.source), target: to(e.target) }))
    // A group's outgoing line would look like a route through all of it, so it is drawn only once opened.
    .filter((e) => e.source !== e.target && !(e.source.startsWith("group:") && e.source !== groupId(0))), (v, a) => `${fmtAmount(v)} ${assetLabel(a)}`);
  return { shown, edges, groups: [...groups].sort((a, b) => a[0] - b[0]).map(([hop, ids]) => ({ hop, ids })) };
}

// Columns are hops. A row sits as near as it can to the addresses that paid it, which keeps lines short.
function place(shown, edges, width) {
  const cols = [...new Set(shown.map((n) => n.col))].sort((a, b) => a - b);
  const gap = Math.min(300, Math.max(MIN_COLUMN, (width - 124) / Math.max(1, cols[cols.length - 1] - cols[0])));
  const at = new Map();
  const order = [0, ...cols.filter((c) => c > 0), ...cols.filter((c) => c < 0)];
  for (const col of order) {
    const pull = (n) => {
      const ys = edges.filter((e) => (col < 0 ? e.source : e.target) === n.id)
        .map((e) => at.get(col < 0 ? e.target : e.source)).filter((p) => p && p.x !== col * gap).map((p) => p.y);
      return ys.length ? ys.reduce((t, y) => t + y, 0) / ys.length : 0;
    };
    const list = shown.filter((n) => n.col === col).map((n) => ({ n, w: pull(n) }))
      .sort((a, b) => Number(!!a.n.size) - Number(!!b.n.size) || Number(!!b.n.cited) - Number(!!a.n.cited) || a.w - b.w || (a.n.id < b.n.id ? -1 : 1));
    // Cited addresses take the middle of an opened column, level with the wallet, and stay in view.
    const cited = list.filter(({ n }) => n.cited), rest = list.filter(({ n }) => !n.cited);
    const half = Math.floor(rest.length / 2);
    [...rest.slice(0, half), ...cited, ...rest.slice(half)].forEach(({ n }, i) => at.set(n.id, { x: col * gap, y: (i - (list.length - 1) / 2) * ROW }));
  }
  return at;
}

function AllAddresses({ report, selected, onSelect, open, setOpen, path, onBack, line }) {
  const box = useRef(null);
  const heads = useRef(null);
  const cyRef = useRef(null);
  const backBtn = useRef(null);
  const groupBox = useRef(null);
  const hold = useRef(null);
  const [point, setPoint] = useState(null);
  const [width, setWidth] = useState(0);
  const { shown, edges, groups } = useMemo(() => buildAll(report, open.hops), [report, open.hops]);
  const act = useRef(null);
  act.current = (id) => {
    if (id.startsWith("group:")) { toggle(Number(id.slice(6))); return; }
    setPoint({ text: "Full address", code: id });
    reveal(id);
    const i = report.findings.findIndex((f) => f.subject === id);
    if (i >= 0) onSelect(i, box.current);
  };
  const reveal = (id) => {
    const cy = cyRef.current;
    cy?.batch(() => {
      cy.edges().removeClass("shown");
      cy.getElementById(id).connectedEdges().addClass("shown");
    });
  };
  const toggle = (hop) => {
    const hops = new Set(open.hops);
    const opening = !hops.delete(hop);
    if (opening) hops.add(hop);
    const button = groupBox.current?.querySelector(`[data-hop="${hop}"]`);
    hold.current = button && button === document.activeElement ? { button, top: button.getBoundingClientRect().top } : null;
    setOpen({ hops, at: opening ? hop : null });
  };

  // The drawing can grow when a group opens. Keep the pressed button where it was on screen.
  useLayoutEffect(() => {
    const h = hold.current;
    hold.current = null;
    if (h?.button.isConnected) window.scrollBy(0, h.button.getBoundingClientRect().top - h.top);
  }, [open]);

  useEffect(() => {
    const el = box.current;
    const measure = () => setWidth(el.clientWidth);
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  // The button that opened this view is gone, so keyboard focus moves to the way back.
  useEffect(() => { focusInView(backBtn.current); }, []);

  const centre = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.zoom(1);
    const b = cy.elements().boundingBox();
    const root = cy.getElementById(report.root).position();
    const target = open.at !== null ? cy.nodes(`[col = ${open.at === 0 ? -1 : open.at}][!cited][!size]`).first() : null;
    const wide = b.w + 24 <= cy.width();
    const tall = b.h + 24 <= cy.height();
    let x = wide ? (cy.width() - b.w) / 2 - b.x1 : 62 - root.x;
    let y = tall ? (cy.height() - b.h) / 2 - b.y1 : cy.height() / 2 - root.y;
    if (target?.nonempty()) {
      const p = target.position();
      if (!wide) x = Math.min(62 - root.x, cy.width() - 70 - p.x);
      if (open.at === 0) x = 70 - p.x;
    }
    cy.pan({ x, y });
  }, [report, open.at]);

  // Built again only for new data, a hop opened or closed, or a new width; never for a selection.
  useEffect(() => {
    if (!width) return undefined;
    const at = place(shown, edges, width);
    const opened = new Set(shown.filter((n) => !n.cited && !n.size).map((n) => n.id));
    const say = (n) => (n.size ? `+${n.size} other ${n.size === 1 ? "address" : "addresses"}` : short(n.id, 4));
    const name = (n) => (n.size ? say(n).replace("other ", "other\n") : say(n));
    const word = (n) => (n.size ? null : n.id === report.root ? "Traced wallet" : n.hit ? CATEGORY_NAMES[n.hit.category] || "Known" : null);
    const cy = cytoscape({
      container: box.current,
      style: STYLE,
      minZoom: 0.4,
      maxZoom: 2,
      userZoomingEnabled: false, // the wheel scrolls the page; zoom has its own buttons
      autoungrabify: true,
      boxSelectionEnabled: false,
      layout: { name: "preset" },
      elements: [
        ...shown.map((n) => ({ position: at.get(n.id), data: {
          id: n.id, col: n.col, cited: n.cited || undefined, size: n.size, name: name(n), say: say(n),
          kind: n.size ? "group" : n.id === report.root ? "root" : n.hit ? "known" : "address",
        } })),
        ...shown.filter(word).map((n) => ({ position: at.get(n.id), data: { id: `word:${n.id}`, kind: "word", name: word(n) } })),
        ...edges.map((e) => ({ data: e, classes: [at.get(e.source).x === at.get(e.target).x ? "bowed" : "",
          opened.has(e.source) || opened.has(e.target) ? "quiet" : ""].join(" ") })),
      ],
    });
    cyRef.current = cy;
    // Column headings follow the drawing sideways but stay at the top of the frame.
    const columns = [...new Map(shown.map((n) => [n.col, at.get(n.id).x]))];
    const follow = () => columns.forEach(([col, x]) => heads.current?.querySelector(`[data-col="${col}"]`)?.setAttribute("x", x * cy.zoom() + cy.pan().x));
    cy.on("pan zoom", () => { follow(); line.current.redraw(); });
    centre();
    follow();
    const told = (el) => (el.isNode() ? { text: "Full address", code: el.id() }
      : { text: `Every displayed transfer from ${el.source().data("say")} to ${el.target().data("say")}:`, code: el.data("display") });
    cy.on("mouseover", "node, edge", (evt) => {
      evt.target.addClass("point");
      if (evt.target.isNode()) reveal(evt.target.id());
      if (evt.target.isEdge() || !evt.target.data("size")) setPoint(told(evt.target));
    });
    cy.on("mouseout", "node, edge", (evt) => evt.target.removeClass("point"));
    cy.on("tap", "node", (evt) => act.current(evt.target.id()));
    cy.on("tap", "edge", (evt) => { cy.edges().removeClass("point"); evt.target.addClass("point"); setPoint(told(evt.target)); });
    let live = true;
    document.fonts?.ready.then(() => { if (live) cy.style().update(); });
    return () => { live = false; cyRef.current = null; cy.destroy(); };
  }, [shown, edges, width, report, centre, line]);

  // The highlight compares exact transfers: one hash can hold transfers nobody cited.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const { keys, joins } = marksFor(path, report, selected);
    const joinKeys = new Set(path.links.filter((l) => joins.has(l.key)).flatMap((l) => l.items.map(transferKey)));
    const hit = cy.edges().filter((e) => e.data("keys").some((k) => keys.has(k)));
    const join = cy.edges().filter((e) => e.data("keys").some((k) => joinKeys.has(k))).difference(hit);
    cy.batch(() => {
      cy.elements().removeClass("cited join");
      join.addClass("join").connectedNodes().addClass("cited");
      hit.addClass("cited").connectedNodes().addClass("cited");
    });
    line.current.redraw();
  }, [shown, edges, width, selected, report, path, line]);
  // The canvas has no elements to measure, so the connector asks where the cited addresses are.
  useEffect(() => {
    const at = line.current;
    at.stops = () => {
      const { left, top } = box.current.getBoundingClientRect();
      return cyRef.current ? cyRef.current.nodes(".cited").map((n) => ({ x: left + n.renderedPosition("x"), y: top + n.renderedPosition("y") })) : [];
    };
    return () => { at.stops = null; };
  }, [line]);

  const zoom = (by) => {
    const cy = cyRef.current;
    cy?.zoom({ level: cy.zoom() * by, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  };
  const onKeyDown = (e) => {
    const step = { ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80] }[e.key];
    if (!step || !cyRef.current) return;
    e.preventDefault();
    cyRef.current.panBy({ x: step[0], y: step[1] });
  };
  const marks = useMemo(() => marksFor(path, report, selected), [path, report, selected]);
  const total = report.graph.nodes.length;
  const known = shown.some((n) => n.hit);
  const kind = (id) => { const h = report.entity_hits.find((x) => x.address === id); return h && (CATEGORY_NAMES[h.category] || "Known"); };
  // The same facts as the drawing, in text: who paid whom, and how much.
  const { moves, between } = useMemo(() => {
    const cited = new Set(report.findings.flatMap((f) => f.evidence.map(transferKey)));
    const grouped = new Set(groups.flatMap((g) => g.ids));
    const label = (v, a) => `${fmtAmount(v)} ${assetLabel(a)}`;
    const real = report.graph.edges.filter((e) => e.source !== e.target);
    const by = new Map();
    for (const e of aggregateEdges(real, label)) {
      for (const id of [e.source, e.target]) {
        if (!by.has(id)) by.set(id, []);
        by.get(id).push(e);
      }
    }
    return { moves: by, between: aggregateEdges(real.filter((e) => !grouped.has(e.source) && !grouped.has(e.target) && !cited.has(transferKey(e))), label) };
  }, [report, groups]);
  const lists = groups.filter((g) => open.hops.has(g.hop));

  return (
    <>
      <figure className="path-figure all-figure" aria-label="All addresses">
        <div className="path-frame-head">
          <strong>{allLabel(total, path.notShown)}</strong>
          <button type="button" className="text-btn" ref={backBtn} onClick={onBack}>Back to evidence path</button>
        </div>
        <svg className="all-heads" width="100%" height="26" ref={heads} aria-hidden="true">
          {[...new Set(shown.map((n) => n.col))].map((c) => (
            <text key={c} data-col={c} className="path-head" x="0" y="17" textAnchor="middle">{c === 0 ? "Traced wallet" : c < 0 ? "Paid in" : `Hop ${c}`}</text>
          ))}
        </svg>
        <div className={`all-canvas${Math.max(...[...new Set(shown.map((n) => n.col))].map((c) => shown.filter((n) => n.col === c).length)) <= 4 ? " is-short" : ""}`} ref={box} tabIndex={0} role="group" onKeyDown={onKeyDown}
             aria-label={`Drawing of ${total} addresses in columns by hop. The arrow keys move it. Open a group below to read its addresses as a list.`} />
        <figcaption className="path-frame-foot">
          <div className="path-key">
            <span><svg width="14" height="14" aria-hidden="true"><rect className="path-root" x="1" y="1" width="12" height="12" /></svg>Traced wallet</span>
            <span><svg width="14" height="14" aria-hidden="true"><circle className="path-node" cx="7" cy="7" r="5.5" /></svg>Address</span>
            {known && <span><svg width="14" height="14" aria-hidden="true"><rect className="path-node" x="1.5" y="1.5" width="11" height="11" /></svg>Known address</span>}
            {groups.some((g) => !open.hops.has(g.hop)) && <span><svg width="26" height="14" aria-hidden="true"><rect className="path-group" x="1" y="1" width="24" height="12" /></svg>Group</span>}
            {marks.keys.size > 0 && <CitedKey />}
            <span className="all-zoom">
              <button type="button" className="text-btn" onClick={() => zoom(0.8)}>Zoom out</button>
              <button type="button" className="text-btn" onClick={() => zoom(1.25)}>Zoom in</button>
              <button type="button" className="text-btn" onClick={centre}>Reset</button>
            </span>
          </div>
          {groups.length > 0 && (
            <div className="path-groups" ref={groupBox}>
              <span>{path.capped ? "Other addresses:" : "Uncited addresses:"}</span>
              {groups.map((g) => (
                <button type="button" key={g.hop} data-hop={g.hop} className="text-btn" aria-expanded={open.hops.has(g.hop)} onClick={() => toggle(g.hop)}>
                  {open.hops.has(g.hop) ? "Group" : "Open"} the {g.ids.length === 1 ? "one" : g.ids.length} {groupWords(g.hop)}
                </button>
              ))}
            </div>
          )}
          {path.links.some((l) => marks.joins.has(l.key) && !l.gap) && <p>{JOIN_NOTE}</p>}
          {path.notShown > 0 && <p>{path.notShown.toLocaleString("en-US")} more addresses were seen but are not in the displayed data.</p>}
          <p className="path-readout">{point ? <>{point.text} <code>{point.code}</code></> : "Drag to move. A column is the hop where an address was first seen. Select an address to see its lines."}</p>
        </figcaption>
      </figure>
      {lists.map((g) => (
        <section className="address-list" key={g.hop}>
          <h3>{g.ids.length} other {g.ids.length === 1 ? "address" : "addresses"} {groupWords(g.hop)}</h3>
          <ul>{g.ids.map((id) => <li key={id}><Ref value={id} onChain={path.onChain} full />{kind(id) && <span className="small"> {kind(id)}</span>}<Moves list={moves.get(id)} id={id} /></li>)}</ul>
        </section>
      ))}
      {between.length > 0 && (
        <section className="address-list">
          <h3>Other transfers between the addresses drawn</h3>
          <p>{path.capped ? "Not cited by the findings shown." : "No finding cites these."}</p>
          <ul>{between.map((e) => <li key={e.id}><p><code>{short(e.source, 4)}</code> paid <code>{short(e.target, 4)}</code>: {e.display}</p></li>)}</ul>
        </section>
      )}
    </>
  );
}

const FIRST_MOVES = 5;
function Moves({ list = [], id }) {
  const [all, setAll] = useState(false);
  const shown = all ? list : list.slice(0, FIRST_MOVES);
  return (
    <>
      {shown.map((e) => (e.source === id
        ? <p key={e.id}>Paid <code>{short(e.target, 4)}</code>: {e.display}</p>
        : <p key={e.id}>Received from <code>{short(e.source, 4)}</code>: {e.display}</p>))}
      {list.length > FIRST_MOVES && <button type="button" className="text-btn" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? "Show fewer" : `Show ${list.length - FIRST_MOVES} more`}</button>}
    </>
  );
}

const twoColumns = () => window.matchMedia("(min-width: 1040px)").matches; // workspace.css
/** Move focus to a control that replaced the pressed one, and make sure it can be seen. */
function focusInView(el) {
  if (!el) return;
  el.focus({ preventScroll: true });
  const { top, bottom } = el.getBoundingClientRect();
  if (top >= 0 && bottom <= window.innerHeight) return;
  if (twoColumns()) window.scrollTo(0, window.scrollY + el.closest(".workspace").getBoundingClientRect().top);
  else el.scrollIntoView({ block: "center" });
}

// On a narrow screen the finding is further up the page than the path.
function showFinding() {
  const head = document.querySelector(".finding.is-open .finding-head");
  head?.scrollIntoView({ block: "start" });
  head?.focus({ preventScroll: true });
}

/** Where the figure's end of the connector sits: level with the last cited address, the middle one if several are. */
function figureLevel(figure, canvasStops) {
  const middle = (el) => { const b = el.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; };
  const stops = canvasStops ? canvasStops() : [...figure.querySelectorAll(".path-stop.is-cited :is(.path-node, .path-root)")].map(middle);
  if (!stops.length) return null;
  const far = Math.max(...stops.map((p) => p.x));
  const last = stops.filter((p) => far - p.x < 1).sort((a, b) => a.y - b.y);
  const { y } = last[Math.floor((last.length - 1) / 2)];
  if (!canvasStops) return y;
  const { top, bottom } = figure.querySelector(".all-canvas").getBoundingClientRect();
  return y > top && y < bottom ? y : middle(figure.querySelector(".path-frame-head")).y; // dragged out of the drawing
}

const END = 4; // half of the square at each end
/** The line from the open finding to the figure. Both ends are measured against the drawing's own box, in real pixels. */
function Connector({ col, line, watch }) {
  const box = useRef(null);
  const draw = useRef(null);
  draw.current = () => {
    const svg = box.current;
    const figure = col.current?.querySelector(".path-figure");
    const row = col.current?.parentElement?.querySelector(".finding.is-open");
    if (!svg) return;
    const own = svg.getBoundingClientRect(); // no width: the page has one column
    const from = figure && row && own.width > 0 ? figureLevel(figure, line.current.stops) : null;
    const head = row?.querySelector(".finding-head").getBoundingClientRect();
    const seen = (y) => y !== null && y >= END && y <= window.innerHeight - END;
    let to = head ? head.top + head.height / 2 : null;
    if (to !== null && to < END) { // the heading has scrolled away: hold on to the part of the open finding still in view
      const { bottom } = row.getBoundingClientRect();
      to = bottom > 4 * END ? Math.min(Math.max(from ?? 0, 2 * END), Math.min(bottom, window.innerHeight) - 2 * END) : null;
    }
    if (!seen(from) || !seen(to)) { svg.setAttribute("visibility", "hidden"); return; }
    const x1 = figure.getBoundingClientRect().right - own.left, x2 = row.getBoundingClientRect().left - own.left;
    const y1 = from - own.top, y2 = to - own.top;
    const [path, a, b] = svg.children;
    path.setAttribute("d", `M${x1} ${y1}H${(x1 + x2) / 2}V${y2}H${x2}`);
    [[a, x1, y1], [b, x2, y2]].forEach(([end, x, y]) => { end.setAttribute("x", x - END); end.setAttribute("y", y - END); });
    svg.setAttribute("visibility", "visible");
  };
  const frame = useRef(0);
  const later = useCallback(() => {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => draw.current());
  }, []);
  useLayoutEffect(later, [later, watch]); // after App has put the pressed control back where it was
  useEffect(() => {
    const el = col.current;
    line.current.redraw = later;
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(later) : null;
    [el, el.parentElement, ...el.parentElement.children].forEach((x) => ro?.observe(x));
    const mo = new MutationObserver(later); // the path is laid out again after its own measuring
    mo.observe(el, { childList: true, subtree: true, attributeFilter: ["viewBox"] });
    window.addEventListener("scroll", later, { passive: true });
    window.addEventListener("resize", later);
    document.fonts?.ready.then(later);
    return () => {
      ro?.disconnect(); mo.disconnect(); cancelAnimationFrame(frame.current);
      window.removeEventListener("scroll", later); window.removeEventListener("resize", later);
    };
  }, [col, line, later]);
  return (
    <svg className="connector" ref={box} aria-hidden="true" focusable="false" visibility="hidden">
      <path /><rect width={2 * END} height={2 * END} /><rect width={2 * END} height={2 * END} />
    </svg>
  );
}

const allLabel = (n, more) => (more > 0 ? `${n.toLocaleString("en-US")} of ${(n + more).toLocaleString("en-US")} addresses` : `All ${n.toLocaleString("en-US")} addresses`);

export default function Graph({ report, selected, onSelect }) {
  const [expanded, setExpanded] = useState(false);
  const [open, setOpen] = useState(null); // null: evidence path; otherwise {hops: opened hops, at: hop to look at}
  const [tall, setTall] = useState(false);
  const col = useRef(null);
  const line = useRef({ redraw: () => {}, stops: null }); // between the connector and the canvas of all addresses
  const allBtn = useRef(null);
  const refocus = useRef(false); // the pressed control disappears, so hand focus to its neighbour
  const path = useMemo(() => buildPath(report, { finding: selected, expanded }), [report, selected, expanded]);
  const total = report.graph.nodes.length;

  // The figure stays in view while the findings scroll. One taller than the window sticks by its foot instead.
  useEffect(() => {
    const el = col.current;
    const measure = () => setTall(el.offsetHeight + 32 > window.innerHeight);
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener("resize", measure);
    return () => { ro?.disconnect(); window.removeEventListener("resize", measure); };
  }, []);

  useEffect(() => {
    if (!refocus.current) return;
    refocus.current = false;
    focusInView(allBtn.current);
  });

  // A figure taller than the window sticks by its foot, so a control at its top can take focus off screen.
  const keepInView = (e) => {
    const el = e.target;
    if (!tall || !twoColumns() || el === col.current || !el.matches(":focus-visible") || el.getBoundingClientRect().top >= 0) return;
    window.scrollTo(0, window.scrollY + col.current.parentElement.getBoundingClientRect().top);
  };
  const showAll = (hop) => setOpen({ hops: new Set(hop === undefined ? [] : [hop]), at: hop ?? null });
  const note = !report.findings.length ? "Nothing is cited in this case, so there is no path to draw."
    : selected === null ? "Every finding is drawn. Select one to mark its path." : null;

  return (
    <div ref={col} id="evidence-path" tabIndex={-1} onFocus={keepInView} className={`graph-col${open ? " is-all" : tall ? " is-tall" : ""}`}>
      {open ? (
        <AllAddresses report={report} selected={selected} onSelect={onSelect} open={open} setOpen={setOpen} path={path} line={line} onBack={() => { refocus.current = true; setOpen(null); }} />
      ) : (
        <EvidencePath path={path} report={report} selected={selected} onSelect={report.findings.length ? onSelect : undefined}
          title="Evidence path" note={note} onExpand={() => { refocus.current = true; setExpanded(true); }} onOpenGroup={showAll} onShowFinding={showFinding}
          controls={(
            <>
              {selected !== null && report.findings.length > 1 && (
                <button type="button" className="text-btn" onClick={() => { refocus.current = true; onSelect(null, twoColumns() ? undefined : col.current); }}>Clear selection</button>
              )}
              {total > 1 && <button type="button" className="text-btn" ref={allBtn} onClick={() => showAll()}>Show {allLabel(total, path.notShown).replace(/^A/, "a")}</button>}
            </>
          )} />
      )}
      <Connector col={col} line={line} watch={`${selected} ${tall} ${open ? [...open.hops].join() : "path"} ${expanded}`} />
    </div>
  );
}
