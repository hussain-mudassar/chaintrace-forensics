import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";
import { fmtAmount, short } from "./format.js";
import { assetLabel } from "./sanitize.js";

const ROLE_COLORS = {
  seed: "#ffffff",
  hop: "#8a8a8a",
  flagged: "#ff9f1c",
  mixer: "#ff3b3b",
  darklist: "#ff3b3b",
  bridge: "#33c3ff",
  cex: "#f5d742",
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
      "background-color": "#0a0a0a",
      "border-width": 2,
      "border-color": (n) => ROLE_COLORS[n.data("role")] || "#8a8a8a",
      label: "data(display)",
      color: "#d0d0d0",
      "font-family": "JetBrains Mono, Menlo, Consolas, monospace",
      "font-size": 9,
      "text-valign": "bottom",
      "text-margin-y": 6,
      "text-wrap": "wrap",
      width: 26,
      height: 26,
    },
  },
  { selector: "node[role = 'seed']", style: { "background-color": "#ffffff", width: 34, height: 34 } },
  { selector: "node[role = 'flagged']", style: { "background-color": "#3a2400", shape: "diamond", width: 32, height: 32 } },
  { selector: "node[role = 'mixer'], node[role = 'darklist']", style: { "background-color": "#3a0000", shape: "octagon", width: 34, height: 34 } },
  { selector: "node[role = 'bridge']", style: { "background-color": "#00283a", shape: "round-rectangle", width: 34, height: 26 } },
  { selector: "node[role = 'cex']", style: { "background-color": "#332c00", shape: "rectangle", width: 30, height: 30 } },
  {
    selector: "edge",
    style: {
      width: 1.4,
      "line-color": "#4a4a4a",
      "target-arrow-color": "#4a4a4a",
      "target-arrow-shape": "triangle",
      "curve-style": "bezier",
      label: "data(display)",
      "font-family": "JetBrains Mono, Menlo, Consolas, monospace",
      "font-size": 8,
      color: "#9a9a9a",
      "text-background-color": "#0a0a0a",
      "text-background-opacity": 1,
      "text-background-padding": 2,
      "text-rotation": "autorotate",
    },
  },
  { selector: "edge.hl", style: { "line-color": "#ffffff", "target-arrow-color": "#ffffff", width: 3, color: "#ffffff", "z-index": 10 } },
  { selector: "node.hl", style: { "border-width": 4, "border-color": "#ffffff" } },
  { selector: ".dim", style: { opacity: 0.25 } },
  { selector: "node:selected", style: { "border-width": 4, "border-color": "#ffffff" } },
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
          <span key={role}><i style={{ borderColor: ROLE_COLORS[role] }} />{label}</span>
        ))}
        <span className="muted">edge: amount asset · hop</span>
      </div>
      <div className="graph-controls">
        <button onClick={() => { const cy = cyRef.current; if (!cy) return; cy.fit(undefined, 40); if (cy.zoom() > FIT_MAX_ZOOM) { cy.zoom(FIT_MAX_ZOOM); cy.center(); } }}>FIT</button>
      </div>
    </div>
  );
}
