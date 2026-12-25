import { useCallback, useEffect, useRef, useState } from "react";
import Graph from "./Graph.jsx";
import Panel from "./Panel.jsx";
import Landing from "./Landing.jsx";
import Methodology from "./Methodology.jsx";
import BrandBar from "./BrandBar.jsx";
import Footer from "./Footer.jsx";
import TraceForm from "./TraceForm.jsx";
import { BUNDLED_SAMPLES, fetchMaxHops, loadSample, runTrace } from "./api.js";
import { boundForDisplay, friendlyError, partialSummary, scopeNote } from "./format.js";
import { thresholdFor } from "./stats.js";

const ADDR_RE = /^0x[0-9a-fA-F]{40}$/;
const REAL_CASE = BUNDLED_SAMPLES.find((s) => s.id === "real_2_008f3db1") || BUNDLED_SAMPLES.find((s) => s.real);
const TITLES = { landing: "ChainTrace", workspace: "Workspace, ChainTrace", methodology: "Methodology, ChainTrace" };

// Names used everywhere a case can be opened. Real cases are cached copies; synthetic ones are not on chain.
const CASES = [...BUNDLED_SAMPLES].sort((a, b) => Number(b.real) - Number(a.real) || (a.id < b.id ? -1 : 1))
  .map((s) => ({ id: s.id, real: s.real, name: s.real ? s.short : `Synthetic: ${s.short.replace(" → ", " to ")}` }));

function CasePicker({ value, onOpen, busy }) {
  return (
    <div className="field case-picker">
      <label htmlFor="case-picker">Saved cases</label>
      <select id="case-picker" value={value || ""} disabled={busy} onChange={(e) => e.target.value && onOpen(e.target.value)}>
        <option value="">Open a case…</option>
        <optgroup label="Real, cached">
          {CASES.filter((c) => c.real).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </optgroup>
        <optgroup label="Synthetic, not on chain">
          {CASES.filter((c) => !c.real).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </optgroup>
      </select>
    </div>
  );
}

export default function App() {
  const [address, setAddress] = useState("");
  const [hops, setHops] = useState(2);
  const [maxHops, setMaxHops] = useState(2);
  const [report, setReport] = useState(null);
  const [caseId, setCaseId] = useState(null); // bundled case shown now; null for a live trace
  const [status, setStatus] = useState({ kind: "idle", text: "" }); // idle | busy | ok | error {field?, retry?}
  const [selected, setSelected] = useState(null); // index into report.findings
  const [picked, setPicked] = useState(false); // the person chose a finding, so the marker may draw
  const [view, setViewRaw] = useState("landing"); // landing | workspace | methodology
  const [loadSeq, setLoadSeq] = useState(0);
  const main = useRef(null);
  const busy = status.kind === "busy";

  useEffect(() => {
    let live = true;
    fetchMaxHops().then((n) => { if (live) setMaxHops(n); });
    return () => { live = false; };
  }, []);

  const setView = useCallback((v) => {
    setViewRaw(v);
    window.scrollTo(0, 0);
  }, []);
  const firstView = useRef(true);
  useEffect(() => {
    document.title = TITLES[view];
    if (firstView.current) { firstView.current = false; return; }
    main.current?.focus({ preventScroll: true });
  }, [view]);

  const show = useCallback((raw, text, id) => {
    const data = boundForDisplay(raw);
    setReport(data);
    setCaseId(id);
    setSelected(data.findings.length ? 0 : null);
    setPicked(false);
    setAddress(data.root);
    setHops(Math.min(maxHops, data.case?.max_hops ?? 2));
    setStatus({ kind: "ok", text });
    setLoadSeq((n) => n + 1);
    setView("workspace");
  }, [setView, maxHops]);

  const fail = (err) => setStatus({
    kind: "error", retry: true, text: err.status === undefined ? friendlyError(-1) : err.message,
  });

  async function onTrace(e) {
    e.preventDefault();
    if (busy) return;
    const target = address.trim();
    if (!ADDR_RE.test(target)) {
      setStatus({ kind: "error", field: true, text: "Enter a full wallet address: 0x followed by 40 hex characters." });
      return;
    }
    setStatus({ kind: "busy", text: `Tracing ${target} to ${hops} hop${hops > 1 ? "s" : ""}.` });
    setView("workspace");
    try {
      const data = await runTrace(target, hops);
      show(data, `Live trace ${data.case?.partial ? "partly finished" : "finished"}.`, null);
    } catch (err) {
      fail(err);
    }
  }

  const onSample = useCallback(async (id) => {
    setStatus({ kind: "busy", text: "Opening the saved case." });
    try {
      const { data } = await loadSample(id);
      show(data, `${CASES.find((c) => c.id === id)?.name ?? "Case"} opened.`, id);
    } catch (err) {
      setStatus({ kind: "error", retry: false, text: err.status === undefined ? friendlyError(-1) : err.message });
    }
  }, [show]);
  const openReal = useCallback(() => onSample(REAL_CASE.id), [onSample]);

  const onSelect = useCallback((i) => {
    setSelected(i);
    setPicked(true);
  }, []);

  const form = {
    address, hops, setHops, busy, status, onTrace, onOpenReal: openReal,
    hopChoices: Array.from({ length: maxHops }, (_, i) => i + 1),
    setAddress: (v) => {
      setAddress(v);
      if (status.kind === "error") setStatus({ kind: "idle", text: "" });
    },
  };

  const caseName = caseId ? CASES.find((c) => c.id === caseId)?.name : "Live trace";
  const partial = partialSummary(report?.case);
  const notExpanded = scopeNote(report?.case);

  return (
    <div className="app">
      <BrandBar view={view} onView={setView} />
      <p className="sr-only" role="status">{status.kind === "busy" || status.kind === "ok" ? status.text : ""}</p>
      <main ref={main} tabIndex={-1} className={`view view-${view}`} aria-busy={busy}>
        {view === "landing" && (
          <Landing form={form} cases={CASES} realCase={REAL_CASE} onSample={onSample} onView={setView} />
        )}
        {view === "methodology" && <Methodology onSample={onSample} onView={setView} busy={busy} />}
        {view === "workspace" && (
          <>
            <div className="case-bar">
              <div className="page case-bar-row">
                <TraceForm {...form} />
                <CasePicker value={caseId} onOpen={onSample} busy={busy} />
              </div>
            </div>
            <div className="page">
              {busy ? (
                <section className="case-state is-busy">
                  <h1>{status.text.startsWith("Tracing") ? "Reading transfers from Etherscan" : "Opening the case"}</h1>
                  <p className="case-state-target">{status.text}</p>
                  {status.text.startsWith("Tracing") && <p>This can take up to a minute. A trace that runs out of time still returns what it read.</p>}
                </section>
              ) : report ? (
                <>
                  <header className="case-head">
                    <h1><span>Traced wallet</span> <code>{report.root}</code></h1>
                    <p>{caseName}{caseId ? (report.case?.kind === "real" ? ", cached copy of a real trace." : ". Generated by a model, not on chain.") : ", read from Etherscan just now."}
                      {notExpanded ? ` ${notExpanded}` : ""}</p>
                  </header>
                  {partial && (
                    <div className="notice" role="note">
                      <p>{partial} The same goes for the score.</p>
                    </div>
                  )}
                  <div className="workspace" key={loadSeq}>
                    <Panel part="lead" report={report} threshold={thresholdFor(report.case)} selected={selected} onSelect={onSelect} />
                    <Graph report={report} selected={selected} onSelect={onSelect} draw={picked} />
                    <Panel part="rest" report={report} threshold={thresholdFor(report.case)} selected={selected} />
                  </div>
                </>
              ) : (
                <section className="case-state">
                  <h1>No case open yet</h1>
                  <p>Paste a wallet address above to trace it, or open a saved case.</p>
                  <ul className="case-list">
                    {CASES.map((c) => (
                      <li key={c.id}><button type="button" className="text-btn" onClick={() => onSample(c.id)}>{c.name}</button></li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </>
        )}
      </main>
      <Footer />
    </div>
  );
}
