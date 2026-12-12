import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";
import { fmtAmount, short } from "./format.js";
import { assetLabel } from "./sanitize.js";

// Role colours on the cream canvas. Severity hues stay distinct from the burnt-orange UI accent
// (#D9541E), which is reserved for highlights.
const ROLE_COLORS = {
  seed: "#111111",
  hop: "#8C8478",
  flagged: "#B7791F",
  mixer: "#B42318",
  darklist: "#B42318",
  bridge: "#1D5FA8",
  cex: "#7A6A00",
};

export const LEGEND = [
  ["seed", "Seed / victim"],
  ["hop", "Intermediate hop"],
  ["flagged", "Flagged by heuristic"],
  ["mixer", "Mixer / darklist"],
  ["bridge", "Bridge"],
  ["cex", "CEX"],
];

const STYLE = [
  {
    selector: "node",
    style: {
      "background-color": "#FBF8F2",
      "border-width": 2,
      "border-color": (n) => ROLE_COLORS[n.data("role")] || "#8C8478",
      label: "data(display)",
      color: "#2B2824",
      "font-family": "JetBrains Mono, Menlo, Consolas, monospace",
      "font-size": 9,
      "text-valign": "bottom",
      "text-margin-y": 6,
      "text-wrap": "wrap",
      width: 26,
      height: 26,
    },
  },
  { selector: "node[role = 'seed']", style: { "background-color": "#111111", width: 34, height: 34 } },
  { selector: "node[role = 'flagged']", style: { "background-color": "#F6E7C8", shape: "diamond", width: 32, height: 32 } },
  { selector: "node[role = 'mixer'], node[role = 'darklist']", style: { "background-color": "#F7DCD7", shape: "octagon", width: 34, height: 34 } },
  { selector: "node[role = 'bridge']", style: { "background-color": "#DCE7F3", shape: "round-rectangle", width: 34, height: 26 } },
  { selector: "node[role = 'cex']", style: { "background-color": "#EFE9C9", shape: "rectangle", width: 30, height: 30 } },
  {
    selector: "edge",
    style: {
      width: 1.4,
      "line-color": "#A79F93",
      "target-arrow-color": "#A79F93",
      "target-arrow-shape": "triangle",
      "curve-style": "bezier",
      label: "data(display)",
      "font-family": "JetBrains Mono, Menlo, Consolas, monospace",
      "font-size": 8,
      color: "#5E584F",
      "text-background-color": "#F3EEE3",
      "text-background-opacity": 1,
      "text-background-padding": 2,
      "text-rotation": "autorotate",
    },
  },
  { selector: "edge.hl", style: { "line-color": "#D9541E", "target-arrow-color": "#D9541E", width: 3, color: "#111111", "z-index": 10 } },
  { selector: "node.hl", style: { "border-width": 4, "border-color": "#D9541E" } },
  { selector: ".dim", style: { opacity: 0.25 } },
  { selector: "node:selected", style: { "border-width": 4, "border-color": "#D9541E" } },
];

const FIT_MAX_ZOOM = 1.1;

export default function Graph({ report, highlight, onSelectNode }) {
  const ref = useRef(null);
  const cyRef = useRef(null);

  useEffect(() => {
    if (!report || !ref.current) return undefined;
    const { nodes, edges } = report.graph;
    const cy = cytoscape({
      container: ref.current,
      style: STYLE,
      wheelSensitivity: 0.3,
      minZoom: 0.15,
      maxZoom: 3,
      elements: [
        ...nodes.map((n) => ({
          data: {
            ...n,
            display: `${n.label ? n.label + "\n" : ""}${short(n.id, 4)}${n.role === "seed" ? "\nSEED" : ""}`,
          },
        })),
        ...edges.map((e) => ({ data: { ...e, display: `${fmtAmount(e.value)} ${assetLabel(e.asset)} · h${e.hop}` } })),
      ],
      layout: { name: "preset" },
    });
    // fit() zooms small cases up to maxZoom; keep labels at a readable scale instead.
    const capZoom = () => {
      if (cy.zoom() > FIT_MAX_ZOOM) {
        cy.zoom(FIT_MAX_ZOOM);
        cy.center();
      }
    };
    const runLayout = () => {
      cy.resize();
      cy.layout({
        name: "breadthfirst",
        directed: true,
        roots: cy.getElementById(report.root).nonempty() ? [report.root] : undefined,
        spacingFactor: nodes.length > 40 ? 1.1 : 1.35,
        avoidOverlap: true,
        animate: false,
        fit: true,
        padding: 40,
      }).run();
      capZoom();
    };
    runLayout();
    const ro = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(() => { cy.resize(); cy.fit(undefined, 40); capZoom(); })
      : null;
    ro?.observe(ref.current);
    const raf = requestAnimationFrame(runLayout);
    cy.on("tap", "node", (evt) => onSelectNode?.(evt.target.data()));
    cy.on("tap", (evt) => { if (evt.target === cy) onSelectNode?.(null); });
    cyRef.current = cy;
    return () => { cancelAnimationFrame(raf); ro?.disconnect(); cy.destroy(); };
  }, [report, onSelectNode]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass("hl dim");
    if (!highlight || (!highlight.txs.size && !highlight.nodes.size)) return;
    const hit = cy.edges().filter((e) => highlight.txs.has(e.data("tx_hash")));
    const hitNodes = cy.nodes().filter((n) => highlight.nodes.has(n.id())).union(hit.connectedNodes());
    cy.elements().addClass("dim");
    hit.union(hitNodes).removeClass("dim").addClass("hl");
  }, [highlight, report]);

  return (
    <div className="graph-wrap">
      <div className="graph" ref={ref} />
      <div className="legend">
        {LEGEND.map(([role, label]) => (
          <span key={role}><i className={`swatch role-${role}`} />{label}</span>
        ))}
        <span className="muted">edge: amount asset · hop</span>
      </div>
      <div className="graph-controls">
        <button onClick={() => { const cy = cyRef.current; if (!cy) return; cy.fit(undefined, 40); if (cy.zoom() > FIT_MAX_ZOOM) { cy.zoom(FIT_MAX_ZOOM); cy.center(); } }}>FIT</button>
      </div>
    </div>
  );
}
