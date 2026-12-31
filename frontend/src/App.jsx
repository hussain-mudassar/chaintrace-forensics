import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Graph from "./Graph.jsx";
import Panel from "./Panel.jsx";
import Landing from "./Landing.jsx";
import Methodology from "./Methodology.jsx";
import BrandBar from "./BrandBar.jsx";
import Footer from "./Footer.jsx";
import TraceForm from "./TraceForm.jsx";
import { BUNDLED_SAMPLES, fetchMaxHops, loadSample, runTrace } from "./api.js";
import { boundForDisplay, friendlyError, partialSummary, scopeNote } from "./format.js";
import { verdict } from "./evidence.js";
import { RULES } from "./rules.js";
import { thresholdFor } from "./stats.js";

const ADDR_RE = /^0x[0-9a-fA-F]{40}$/;
const REAL_CASE = BUNDLED_SAMPLES.find((s) => s.id === "real_2_008f3db1") || BUNDLED_SAMPLES.find((s) => s.real);
const TITLES = { landing: "ChainTrace: follow the money, block by block", workspace: "Workspace, ChainTrace", methodology: "Methodology, ChainTrace" };

function about(report) {
  const n = report.findings.length;
  return `Score ${report.risk_score} of 100, ${n || "no"} finding${n === 1 ? "" : "s"}`;
}

// Names used everywhere a case can be opened. Real cases are cached copies; synthetic ones are not on chain.
const CASES = [...BUNDLED_SAMPLES].sort((a, b) => Number(b.real) - Number(a.real) || (a.id < b.id ? -1 : 1))
  .map((s) => ({ id: s.id, real: s.real, data: s.data, about: about(s.data), name: s.real ? s.short : `Synthetic: ${s.short.replace(" → ", " to ")}` }));

// Choosing only selects: with the menu closed, the arrow keys step through it, and each step would open a case.
function CasePicker({ value, seq, onOpen, busy }) {
  const [choice, setChoice] = useState(value || "");
  useEffect(() => setChoice(value || ""), [value, seq]);
  return (
    <form className="case-picker" onSubmit={(e) => { e.preventDefault(); if (choice) onOpen(choice); }}>
      <div className="field">
        <label htmlFor="case-picker">Saved cases</label>
        <select id="case-picker" value={choice} onChange={(e) => setChoice(e.target.value)}>
          <option value="">Choose a case</option>
          <optgroup label="Real, cached">
            {CASES.filter((c) => c.real).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </optgroup>
          <optgroup label="Synthetic, not on chain">
            {CASES.filter((c) => !c.real).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </optgroup>
        </select>
      </div>
      <button type="submit" className="btn" aria-disabled={busy || !choice || undefined}>Open</button>
    </form>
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
  const [view, setViewRaw] = useState("landing"); // landing | workspace | methodology
  const [loadSeq, setLoadSeq] = useState(0);
  const main = useRef(null);
  const loading = useRef(false); // one request at a time, whatever was pressed
  const busy = status.kind === "busy";

  useEffect(() => {
    let live = true;
    fetchMaxHops().then((n) => { if (live) setMaxHops(n); });
    return () => { live = false; };
  }, []);

  const target = useRef(null); // a section to land on in the next view
  const viewNow = useRef(view);
  viewNow.current = view;
  // Focus a section, or the address field inside it, and bring it to the top of the window.
  const land = useCallback((id, smooth) => {
    const section = id && document.getElementById(id);
    if (!section) return;
    (id === "trace" ? section.querySelector("input") : section).focus({ preventScroll: true });
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    section.scrollIntoView({ behavior: smooth && !calm ? "smooth" : "auto" });
  }, []);
  const setView = useCallback((v, section) => {
    if (v === viewNow.current && section) { land(section, true); return; }
    target.current = section || null;
    setViewRaw(v);
    window.scrollTo(0, 0);
  }, [land]);
  const toTrace = useCallback(() => setView("landing", "trace"), [setView]);
  useEffect(() => {
    if (view === "workspace") setStatus((s) => (s.away ? { ...s, away: false } : s));
  }, [view]);
  const firstView = useRef(true);
  useEffect(() => {
    document.title = TITLES[view];
    if (firstView.current) { firstView.current = false; return; }
    main.current?.focus({ preventScroll: true });
    land(target.current);
    target.current = null;
  }, [view, land]);
  // A control that vanished while something loaded must not drop the keyboard back to the top of the page.
  useEffect(() => {
    if (status.kind !== "idle" && document.activeElement === document.body) main.current?.focus({ preventScroll: true });
  }, [status, loadSeq]);

  const show = useCallback((raw, text, id, asked, pick) => {
    const data = boundForDisplay(raw);
    setReport(data);
    setCaseId(id);
    // Open on a finding of the kind the headline names.
    const lead = data.findings.findIndex((f) => f.heuristic_id === verdict(data, 0).rule);
    setSelected(data.findings[pick] ? pick : data.findings.length ? Math.max(0, lead) : null);
    // Whatever was typed while this trace ran is the next search, so it stays.
    setAddress((now) => (asked && now.trim() !== asked ? now : data.root));
    if (!asked) setHops(Math.min(maxHops, data.case?.max_hops ?? 2));
    // Someone who moved to another view while the trace ran stays there and gets a notice.
    const away = Boolean(asked) && viewNow.current !== "workspace";
    setStatus({ kind: "ok", text, away });
    setLoadSeq((n) => n + 1);
    if (!away) setView("workspace");
  }, [setView, maxHops]);

  const fail = (err) => setStatus({
    // Away: the form with the message is below the first screen, or on another view.
    kind: "error", retry: true, away: viewNow.current !== "workspace", text: err.status === undefined ? friendlyError(-1) : err.message,
  });

  async function onTrace(e) {
    e.preventDefault();
    if (loading.current) return;
    const wallet = address.trim();
    if (!ADDR_RE.test(wallet)) {
      setStatus({ kind: "error", field: true, text: "Enter a full wallet address: 0x followed by 40 hex characters." });
      return;
    }
    setStatus({ kind: "busy", trace: true, text: `Tracing ${wallet} to ${hops} hop${hops > 1 ? "s" : ""}.` });
    setView("workspace");
    loading.current = true;
    try {
      const data = await runTrace(wallet, hops);
      show(data, `Live trace ${data.case?.partial ? "partly finished" : "finished"}.`, null, wallet);
    } catch (err) {
      fail(err);
    } finally {
      loading.current = false;
    }
  }

  const onSample = useCallback(async (id, pick) => {
    if (loading.current) return;
    loading.current = true;
    setStatus({ kind: "busy", text: "Opening the saved case." });
    try {
      const { data } = await loadSample(id);
      show(data, `${CASES.find((c) => c.id === id)?.name ?? "Case"} opened.`, id, undefined, pick);
    } catch (err) {
      setStatus({ kind: "error", retry: false, text: err.status === undefined ? friendlyError(-1) : err.message });
    } finally {
      loading.current = false;
    }
  }, [show]);
  const openReal = useCallback(() => onSample(REAL_CASE.id), [onSample]);

  // Opening one finding closes another above it. Keep whatever was pressed where it was on screen.
  const pressed = useRef(null);
  const onSelect = useCallback((i, el) => {
    pressed.current = el ? { el, top: el.getBoundingClientRect().top } : null;
    setSelected(i);
  }, []);
  useLayoutEffect(() => {
    const p = pressed.current;
    pressed.current = null;
    if (p?.el.isConnected) window.scrollBy(0, p.el.getBoundingClientRect().top - p.top);
  }, [selected]);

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
  const paid = report?.seed_profile?.unique_recipients ?? 0;
  const leftOut = report?.case?.source === "etherscan-v2" && paid > RULES.fanoutByHop[0]; // the reply has no field for this limit
  const notExpanded = scopeNote(report?.case);

  return (
    <div className="app">
      <a className="skip" href="#main">Skip to content</a>
      <BrandBar view={view} onView={setView} onTrace={toTrace} />
      <p className="sr-only" role="status">{status.kind === "busy" || status.kind === "ok" ? status.text : ""}</p>
      <main id="main" ref={main} tabIndex={-1} className={`view view-${view}`} aria-busy={busy}>
        {(status.away || (view !== "workspace" && busy && status.trace) || (view === "methodology" && (busy || status.kind === "error"))) && (
          <div className="away">
            <p role={status.kind === "error" && view !== "landing" ? "alert" : undefined}>{status.text} <button type="button" className="text-btn" onClick={() => setView("workspace")}>Go to the workspace</button></p>
          </div>
        )}
        {view === "landing" && (
          <Landing form={form} cases={CASES} realCase={REAL_CASE} onSample={onSample} onView={setView} onTrace={toTrace} />
        )}
        {view === "methodology" && <Methodology onSample={onSample} onView={setView} busy={busy} />}
        {view === "workspace" && (
          <>
            <div className="case-bar dark">
              <div className="page case-bar-row">
                <TraceForm {...form} />
                <CasePicker value={caseId} seq={loadSeq} onOpen={onSample} busy={busy} />
              </div>
            </div>
            <div className="page">
              {busy ? (
                <section className="case-state is-busy">
                  <h1>{status.trace ? "Reading transfers from Etherscan" : "Opening the case"}</h1>
                  <p className="case-state-target">{status.text}</p>
                  {status.trace && <p>This can take up to a minute. A trace that runs out of time still returns what it read.</p>}
                </section>
              ) : report ? (
                <>
                  <header className="case-head">
                    <h1><span>Traced wallet</span> <code>{report.root}</code></h1>
                    <p>{caseName}{caseId ? (report.case?.kind === "real" ? ", cached copy of a real trace." : ". Generated by a model, not on chain.") : " from Etherscan data. Addresses read before on this server may come from saved replies."}
                      {report.case?.kind === "real" ? " Both public darklists were loaded, so a trace without them can score lower." : ""}
                      {notExpanded ? ` ${notExpanded}` : ""}
                      {leftOut ? ` It paid ${paid.toLocaleString("en-US")} addresses. Only ${RULES.fanoutByHop[0]} are followed, those with the largest share first.` : ""}</p>
                  </header>
                  {partial && (
                    <div className="notice" role="note">
                      <p>{partial} The same goes for the score.</p>
                    </div>
                  )}
                  <div className="workspace" key={loadSeq}>
                    <Panel part="lead" report={report} threshold={thresholdFor(report.case)} selected={selected} onSelect={onSelect} onRule={(id) => setView("methodology", `rule-${id}`)} />
                    <Graph report={report} selected={selected} onSelect={onSelect} />
                  </div>
                  {/* Outside the workspace: the sticky evidence figure stops where its container ends. */}
                  <Panel key={`rest${loadSeq}`} part="rest" report={report} threshold={thresholdFor(report.case)} selected={selected} />
                </>
              ) : (
                <section className="case-state">
                  <h1>No case open yet</h1>
                  <p>Paste a wallet address above to trace it, or open a saved case.</p>
                  <ul className="case-list">
                    {CASES.map((c) => (
                      <li key={c.id}><button type="button" className="text-btn" onClick={() => onSample(c.id)}>{c.name}</button><span>{c.about}</span></li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </>
        )}
      </main>
      <Footer onView={setView} />
    </div>
  );
}
