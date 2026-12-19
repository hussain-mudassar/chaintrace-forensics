import { createContext, useContext, useState } from "react";
import { fmtTs, fmtDuration, fmtAmount, rankAmounts, short, riskBand } from "./format.js";
import { assetLabel, etherscanUrl, safeHttpUrl } from "./sanitize.js";
import { SYNTH } from "./stats.js";

// Real and live cases link hashes/addresses to Etherscan; synthetic ones are not on chain.
const OnChain = createContext(false);

const TOP_ASSETS = 8;

export function Amount({ value, asset }) {
  return (
    <span className="amount mono num" title={`${value} ${asset}`}>
      {fmtAmount(value)} <span className="asset">{assetLabel(asset)}</span>
    </span>
  );
}

function AssetList({ map, hidden = 0 }) {
  const [all, setAll] = useState(false);
  const rows = rankAmounts(map);
  if (!rows.length && !hidden) return <span className="muted">—</span>;
  const shown = all ? rows : rows.slice(0, TOP_ASSETS);
  const more = rows.length - shown.length;
  return (
    <ul className="asset-list">
      {shown.map(([a, v]) => <li key={a}><Amount value={v} asset={a} /></li>)}
      {more > 0 && (
        <li><button className="linkish" onClick={() => setAll(true)}>…and {more} more asset{more > 1 ? "s" : ""}</button></li>
      )}
      {all && rows.length > TOP_ASSETS && (
        <li><button className="linkish" onClick={() => setAll(false)}>show top {TOP_ASSETS}</button></li>
      )}
      {hidden > 0 && <li className="muted small">{hidden} dust/spam asset{hidden > 1 ? "s" : ""} hidden</li>}
    </ul>
  );
}

function Hash({ value, n = 8 }) {
  const onChain = useContext(OnChain);
  const [copied, setCopied] = useState(false);
  const url = onChain ? etherscanUrl(value) : null;
  const copy = (e) => {
    e.stopPropagation();
    navigator.clipboard?.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 900);
    });
  };
  if (url) {
    return (
      <span className="hash-wrap">
        <a className="hash hash-link" href={url} target="_blank" rel="noopener noreferrer"
           title={`${value} (open on Etherscan)`} onClick={(e) => e.stopPropagation()}>{short(value, n)}</a>
        <button type="button" className="copy-btn" onClick={copy} aria-label={`Copy ${value}`}
                title="Copy">{copied ? "✓" : "⧉"}</button>
      </span>
    );
  }
  return (
    <code className="hash" title={`${value} (click to copy${onChain ? "" : "; synthetic, not on chain"})`} onClick={copy}>
      {copied ? "copied" : short(value, n)}
    </code>
  );
}

export function RiskGauge({ score }) {
  const band = riskBand(score);
  const r = 52;
  const half = Math.PI * r;
  return (
    <div className="gauge">
      <svg viewBox="0 0 128 74" role="img" aria-label={`Risk score ${score} of 100`}>
        <path d="M 12 66 A 52 52 0 0 1 116 66" className="gauge-track" />
        <path
          d="M 12 66 A 52 52 0 0 1 116 66"
          className={`gauge-fill sev-stroke-${band}`}
          strokeDasharray={`${(score / 100) * half} ${half}`}
        />
      </svg>
      <div className="gauge-value">
        <span className={`sev-text-${band} num`} aria-hidden="true">{score}</span>
        <small>/100</small>
      </div>
      <div className={`badge sev-${band}`}>{band.toUpperCase()} EXIT RISK</div>
    </div>
  );
}

function Finding({ f, active, onToggle, onHover }) {
  return (
    <div className={`finding ${active ? "open" : ""}`}
         onMouseEnter={() => onHover(f)} onMouseLeave={() => onHover(null)}>
      <button className="finding-head" onClick={onToggle} aria-expanded={active}
              onFocus={() => onHover(f)} onBlur={() => onHover(null)}>
        <span className={`badge sev-${f.severity}`}>{f.severity.toUpperCase()}</span>
        <span className="fid">{f.heuristic_id}</span>
        <span className="meta">hop {f.hop_depth} · conf {f.confidence.toFixed(2)}</span>
        <span className="chev">{active ? "−" : "+"}</span>
      </button>
      <p className="desc">{f.description}</p>
      {active && (
        <table className="evidence">
          <thead>
            <tr><th>role</th><th>time (UTC)</th><th>tx</th><th>from → to</th><th>value</th></tr>
          </thead>
          <tbody>
            {f.evidence.map((e, i) => (
              <tr key={`${e.tx_hash}-${e.role}-${i}`}>
                <td className="muted">{e.role}</td>
                <td className="mono">{fmtTs(e.timestamp)}</td>
                <td><Hash value={e.tx_hash} n={6} /></td>
                <td><Hash value={e.from} n={4} /> → <Hash value={e.to} n={4} /></td>
                <td><Amount value={e.value} asset={e.asset} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {active && f.evidence_total > f.evidence.length && (
        <p className="empty">Showing the first {f.evidence.length} of {f.evidence_total} cited transfers; the full list is in the CLI report.</p>
      )}
    </div>
  );
}

export default function Panel({ report, openFinding, setOpenFinding, onHoverTx, onHoverFinding, selectedNode }) {
  const [tab, setTab] = useState("findings");
  const s = report.summary;
  const c = report.case || {};
  const dust = s.dust_assets_hidden || {};
  const profile = report.seed_profile;
  const indicators = profile?.indicators || [];
  const onChain = c.kind === "real" || c.source === "etherscan-v2";
  const of = (shown, total) => (total !== undefined && total > shown ? `${shown}/${total.toLocaleString()}` : `${shown}`);
  return (
    <OnChain.Provider value={onChain}>
    <aside className="panel">
      <section className="panel-top">
        <RiskGauge score={report.risk_score} />
        <dl className="stats">
          <dt>target</dt><dd><Hash value={report.root} n={8} /></dd>
          <dt>txs</dt><dd className="mono">{s.total_transactions}</dd>
          <dt>counterparties</dt><dd className="mono">{s.unique_counterparties}</dd>
          <dt>senders</dt><dd className="mono">{s.unique_senders ?? "—"} in · {s.unique_recipients ?? "—"} out</dd>
          <dt>inflow</dt><dd><AssetList map={s.inflow} hidden={dust.inflow} /></dd>
          <dt>outflow</dt><dd><AssetList map={s.outflow} hidden={dust.outflow} /></dd>
          {c.total_nodes_traced !== undefined && (
            <><dt>graph</dt><dd className="mono">{report.graph.nodes.length} of {c.total_nodes_traced.toLocaleString()} nodes<br />
              {report.graph.edges.length} of {c.total_edges_traced.toLocaleString()} edges</dd></>
          )}
          <dt>active</dt><dd className="mono">{fmtTs(s.first_activity)}<br />{fmtTs(s.last_activity)}</dd>
        </dl>
      </section>

      <section className={`case-kind ${c.kind === "real" ? "is-real" : "is-synth"}`}>
        <span className="kind-tag">{c.kind === "real" ? "REAL INCIDENT (CACHED)" : c.source === "etherscan-v2" ? "LIVE TRACE" : "SYNTHETIC"}</span>
        {c.kind === "real" && c.attribution ? (
          <span>
            Flagged by {c.attribution.flagged_by}: <em>{c.attribution.list_label}</em>
            {c.attribution.listed_date ? ` (listed ${c.attribution.listed_date})` : ""}.{" "}
            {(c.attribution.reference_urls || []).map(safeHttpUrl).filter(Boolean).map((u, i) => (
              <a key={u} href={u} target="_blank" rel="noopener noreferrer">ref {i + 1}</a>
            )).reduce((acc, el) => (acc.length ? [...acc, " · ", el] : [el]), [])}
            <span className="muted"> The label is the list&apos;s, not a ChainTrace finding.</span>
          </span>
        ) : c.source === "etherscan-v2" ? null : (
          <span className="muted">Generated by the synthetic model (scripts/generate_samples.py); not real chain data.</span>
        )}
      </section>

      <section className="scope-note">
        <strong>Score = outgoing laundering &amp; exit risk.</strong> It rates how funds left this
        address (fan-out, peeling, rapid exits, known exits), not the address&apos;s overall reputation.
        A low score is not a clean bill of health.{" "}
        {report.risk_score >= SYNTH.threshold
          ? <>This score is at or above the detection threshold of {SYNTH.threshold}: flagged.</>
          : <>This score is below the detection threshold of {SYNTH.threshold}: not flagged; any findings
            are leads to check, not a verdict.</>}
      </section>

      {(profile?.entity || indicators.length > 0) && (
        <section className="seed-profile">
          {profile?.entity && (
            <div className="seed-entity">
              <span className={`badge cat-${profile.entity.category}`}>SEED · {String(profile.entity.category).toUpperCase()}</span>
              <strong className="wrap">{profile.entity.label}</strong>
              {safeHttpUrl(profile.entity.source)
                ? <a href={safeHttpUrl(profile.entity.source)} target="_blank" rel="noopener noreferrer">source</a>
                : null}
            </div>
          )}
          {indicators.map((ind) => (
            <div className="indicator" key={ind.id}>
              <span className={`badge sev-${ind.severity}`}>{ind.severity.toUpperCase()}</span>
              <span className="fid">{ind.id}</span>
              <span className="muted">· informational, not scored</span>
              <p className="desc">{ind.description}</p>
            </div>
          ))}
        </section>
      )}

      {selectedNode && (
        <section className="node-card">
          <div className="label">SELECTED NODE</div>
          <code className="mono wrap">{selectedNode.id}</code>
          <div className="muted">
            role {selectedNode.role} · hop {selectedNode.hop}
            {selectedNode.label ? ` · ${selectedNode.label}` : ""}
            {selectedNode.flags?.length ? ` · ${selectedNode.flags.join(", ")}` : ""}
          </div>
        </section>
      )}

      <nav className={`tabs at-${tab}`}>
        <span className="tab-ink" aria-hidden="true" />
        {[["findings", `HEURISTICS (${of(report.findings.length, c.total_findings)})`],
          ["entities", `ENTITIES (${report.entity_hits.length})`],
          ["timeline", `TIMELINE (${of(report.timeline.length, c.total_timeline_events)})`]].map(([k, label]) => (
          <button key={k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
      </nav>

      <section className="tab-body" key={tab}>
        {c.display_truncated && tab !== "entities" && (
          <p className="cap-note">
            {tab === "findings"
              ? `Showing the ${report.findings.length} highest-severity of ${(c.total_findings ?? report.findings.length).toLocaleString()} findings. The full report is available from the CLI.`
              : `Showing ${report.timeline.length} flagged / highest-value of ${(c.total_timeline_events ?? report.timeline.length).toLocaleString()} events.`}
          </p>
        )}
        {tab === "findings" && (
          report.findings.length === 0
            ? <p className="empty">No outgoing laundering pattern observed. This is not evidence the address is safe{indicators.length ? " — see the seed indicators above" : ""}.</p>
            : report.findings.map((f, i) => (
              <Finding key={i} f={f} active={openFinding === i} onHover={onHoverFinding}
                       onToggle={() => setOpenFinding(openFinding === i ? null : i)} />
            ))
        )}
        {tab === "entities" && (
          report.entity_hits.length === 0
            ? <p className="empty">No known mixer, bridge, CEX or darklist address reached.</p>
            : report.entity_hits.map((h) => (
              <div className="entity" key={h.address}>
                <div className="entity-head">
                  <span className={`badge cat-${h.category}`}>{h.category.toUpperCase()}</span>
                  <strong>{h.label}</strong>
                </div>
                <div className="kv"><span>address</span><Hash value={h.address} n={8} /></div>
                <div className="kv"><span>hop</span><code>{h.hop_depth}</code></div>
                <div className="kv"><span>first exit tx</span>{h.first_exit_tx ? <Hash value={h.first_exit_tx} n={8} /> : "—"}</div>
                <div className="kv"><span>exit time</span><code>{fmtTs(h.first_exit_timestamp)}</code></div>
                <div className="kv"><span>time from seed</span><code>{fmtDuration(h.time_from_seed_s)}</code></div>
                <div className="kv"><span>received</span><AssetList map={h.total_in} /></div>
                <div className="kv"><span>source</span>
                  {safeHttpUrl(h.source) ? <a href={safeHttpUrl(h.source)} target="_blank" rel="noopener noreferrer">link</a> : <code>{h.source}</code>}
                </div>
              </div>
            ))
        )}
        {tab === "timeline" && (
          report.timeline.length === 0
            ? <p className="empty">No flagged transfers.</p>
            : (
              <ol className="timeline">
                {report.timeline.map((e, i) => (
                  <li key={`${e.tx_hash}-${i}`} onMouseEnter={() => onHoverTx(e.tx_hash)} onMouseLeave={() => onHoverTx(null)}>
                    <div className="mono t">{fmtTs(e.timestamp)}</div>
                    <div className="row">
                      <Hash value={e.tx_hash} n={6} />
                      <Amount value={e.value} asset={e.asset} />
                      <span className="muted">h{e.hop}</span>
                    </div>
                    <div className="row muted"><Hash value={e.from} n={4} /> → <Hash value={e.to} n={4} /></div>
                    <div className="flags">{e.flags.map((fl) => <span key={fl} className="flag">{fl}</span>)}</div>
                  </li>
                ))}
              </ol>
            )
        )}
      </section>
    </aside>
    </OnChain.Provider>
  );
}
