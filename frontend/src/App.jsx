import { useCallback, useEffect, useMemo, useState } from "react";
import Graph from "./Graph.jsx";
import Panel from "./Panel.jsx";
import Landing from "./Landing.jsx";
import BrandBar from "./BrandBar.jsx";
import { prefersReducedMotion, transitionView } from "./motion.js";
import { BUNDLED_SAMPLES, fetchMaxHops, loadSample, runTrace } from "./api.js";
import { HOP_TRADEOFF, boundForDisplay, partialSummary, scopeNote } from "./format.js";
import Methodology from "./Methodology.jsx";
import Footer from "./Footer.jsx";

const ADDR_RE = /^0x[0-9a-fA-F]{40}$/;


// In-page scroll on the overview (no routes); null scrolls to the top.
function scrollToId(id) {
  const behavior = prefersReducedMotion() ? "auto" : "smooth";
  const el = id ? document.getElementById(id) : null;
  if (el) el.scrollIntoView({ behavior, block: "start" });
  else window.scrollTo({ top: 0, behavior });
}

export default function App() {
  const [address, setAddress] = useState("");
  const [hops, setHops] = useState(2);
  const [report, setReport] = useState(null);
  const [status, setStatus] = useState({ kind: "idle", text: "Enter a wallet address or load a sample case." });
  const [openFinding, setOpenFinding] = useState(null);
  const [hoverTx, setHoverTx] = useState(null);
  const [hoverFinding, setHoverFinding] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [view, setViewRaw] = useState("landing");
  const [loadSeq, setLoadSeq] = useState(0);
  const setView = useCallback((v) => transitionView(() => {
    setViewRaw(v);
    window.scrollTo(0, 0);
  }), []);
  const busy = status.kind === "busy";
  const [maxHops, setMaxHops] = useState(2);
  useEffect(() => {
    let live = true;
    fetchMaxHops().then((n) => { if (live) setMaxHops(n); });
    return () => { live = false; };
  }, []);
  const hopChoices = Array.from({ length: maxHops }, (_, i) => i + 1);

  const show = useCallback((raw, text) => {
    const data = boundForDisplay(raw);
    setReport(data);
    setOpenFinding(null);
    setHoverFinding(null);
    setSelectedNode(null);
    setAddress(data.root);
    setHops(Math.min(maxHops, data.case?.max_hops ?? 2));
    setStatus({ kind: "ok", text });
    setLoadSeq((n) => n + 1);
    setView("workspace");
  }, [setView, maxHops]);

  async function onTrace(e) {
    e.preventDefault();
    if (!ADDR_RE.test(address.trim())) {
      setStatus({ kind: "error", text: "Address must be 0x followed by 40 hex characters." });
      return;
    }
    setStatus({ kind: "busy", text: `Tracing ${address.trim()} to ${hops} hop(s)…` });
    try {
      const data = await runTrace(address, hops);
      const c = data.case || {};
      const nodes = c.total_nodes_traced ?? data.graph.nodes.length;
      const edges = c.total_edges_traced ?? data.graph.edges.length;
      show(data, `Live trace ${c.partial ? "(partial)" : "complete"} · ${nodes.toLocaleString()} addresses · ${edges.toLocaleString()} transfers`
        + (c.display_truncated ? " · showing the most relevant subset" : ""));
    } catch (err) {
      setStatus({ kind: "error", text: err.message });
    }
  }

  async function onSample(id) {
    setStatus({ kind: "busy", text: "Loading sample case…" });
    try {
      const { data, source } = await loadSample(id);
      const kind = data.case?.kind === "real" ? "real incident (cached)" : "synthetic sample";
      show(data, `${data.case?.title ?? id} · ${kind}${source === "bundled" ? " (offline copy)" : ""}`);
    } catch (err) {
      setStatus({ kind: "error", text: err.message });
    }
  }

  const highlight = useMemo(() => {
    const txs = new Set();
    const nodes = new Set();
    if (report && openFinding !== null && report.findings[openFinding]) {
      const f = report.findings[openFinding];
      f.evidence.forEach((e) => txs.add(e.tx_hash));
      if (f.subject) nodes.add(f.subject);
    }
    if (hoverFinding) {
      hoverFinding.evidence.forEach((e) => txs.add(e.tx_hash));
      if (hoverFinding.subject) nodes.add(hoverFinding.subject);
    }
    if (hoverTx) txs.add(hoverTx);
    return { txs, nodes };
  }, [report, openFinding, hoverTx, hoverFinding]);

  // Three views only, switched by state: "landing" (Overview), "workspace", "methodology".
  const viewNav = (
    <nav className="nav-links view-nav" aria-label="Views">
      {[["landing", "Overview"], ["workspace", "Workspace"], ["methodology", "Methodology"]].map(([v, label]) => (
        <button key={v} type="button" aria-current={view === v ? "page" : undefined}
                className={view === v ? "current" : ""}
                disabled={v === "workspace" && !report && view !== "workspace"}
                title={v === "workspace" && !report ? "Run a trace or open a sample first" : undefined}
                onClick={() => setView(v)}>
          {label}
        </button>
      ))}
    </nav>
  );

  if (view === "methodology") {
    return (
      <div className="landing-shell">
        <BrandBar className="landing-nav" onHome={() => setView("landing")}>
          {viewNav}
        </BrandBar>
        <Methodology
          onOverview={() => setView("landing")}
          onSample={() => onSample(BUNDLED_SAMPLES[0].id)}
          busy={busy}
        />
        <Footer />
      </div>
    );
  }

  if (view === "landing") {
    return (
      <div className="landing-shell">
        <div className="announce" role="note">
          <span className="announce-tag">ChainTrace</span>
          <span>Multi-hop Ethereum fund-flow tracing &amp; laundering motif detection</span>
        </div>
        <BrandBar className="landing-nav" onHome={() => scrollToId(null)}>
          {viewNav}
          {report
            ? <button className="pill pill-ink" onClick={() => setView("workspace")}>Open case →</button>
            : <button className="pill pill-ink" onClick={() => onSample(BUNDLED_SAMPLES[0].id)} disabled={busy}>Open a sample →</button>}
        </BrandBar>
        <Landing
          address={address} setAddress={setAddress} hops={hops} setHops={setHops}
          onTrace={onTrace} onSample={onSample} busy={busy} status={status} hopChoices={hopChoices}
          onResume={report ? () => setView("workspace") : null}
        />
        <Footer />
      </div>
    );
  }

  return (
    <div className="app">
      <BrandBar className="topbar" onHome={() => setView("landing")}>
        <button className="overview-btn" onClick={() => setView("landing")}>← OVERVIEW</button>
        <form className="trace-form" onSubmit={onTrace}>
          <input
            className="addr-input"
            placeholder="0x… wallet address"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            spellCheck={false}
            aria-label="Wallet address"
          />
          <select value={hops} onChange={(e) => setHops(Number(e.target.value))} aria-label="Hops"
                  title={HOP_TRADEOFF}>
            {hopChoices.map((h) => <option key={h} value={h}>{h} HOP{h > 1 ? "S" : ""}</option>)}
          </select>
          <button className={`primary${busy ? " is-busy" : ""}`} type="submit" disabled={busy}>
            {busy ? <><span className="spinner" aria-hidden="true" />TRACING…</> : "RUN TRACE"}
          </button>
        </form>
        <div className="samples">
          <span className="label">SAMPLES</span>
          {BUNDLED_SAMPLES.map((s) => (
            <button key={s.id} onClick={() => onSample(s.id)} disabled={busy}
                    title={`${s.kind} case`} className={s.real ? "is-real" : ""}>
              <span className="kind-tag">{s.real ? "REAL" : "SYNTH"}</span>{s.short}
            </button>
          ))}
        </div>
        <button className="overview-btn" onClick={() => setView("methodology")}>METHODOLOGY</button>
      </BrandBar>

      <div className={`statusbar ${status.kind}`} role="status">
        <span className="dot" /> {status.text}
        {busy && <span className="progress" aria-hidden="true"><i /></span>}
      </div>

      {partialSummary(report?.case) && (
        <div className="partial-banner" role="alert">
          <strong>PARTIAL</strong> {partialSummary(report.case)}
        </div>
      )}
      {scopeNote(report?.case) && <div className="scope-note">{scopeNote(report.case)}</div>}

      <main className={`split${busy ? " is-busy" : ""}`} aria-busy={busy}>
        {report ? (
          <>
            <Graph report={report} highlight={highlight} onSelectNode={setSelectedNode} />
            <Panel
              key={loadSeq}
              report={report}
              openFinding={openFinding}
              setOpenFinding={setOpenFinding}
              onHoverTx={setHoverTx}
              onHoverFinding={setHoverFinding}
              selectedNode={selectedNode}
            />
          </>
        ) : (
          <div className="splash">
            <pre>{`> chaintrace trace <address> --hops 2
  fund-flow graph · laundering heuristics · entity attribution

  no case loaded — run a trace or load a sample case above`}</pre>
          </div>
        )}
      </main>
      <Footer compact />
    </div>
  );
}
