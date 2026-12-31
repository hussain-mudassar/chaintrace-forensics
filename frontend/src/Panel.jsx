import { useId, useRef, useState } from "react";
import { exactSeconds, fmtAmount, fmtClock, fmtDay, humanDuration, rankAmounts, readableText, short } from "./format.js";
import { CATEGORY_NAMES, describeFinding, isOnChain, transferKey, verdict } from "./evidence.js";
import { assetLabel, etherscanUrl, safeHttpUrl } from "./sanitize.js";
import { RULE_NAMES, pointsAlone } from "./rules.js";

const count = (n) => Number(n).toLocaleString("en-US");
const plural = (n, one, many) => `${count(n)} ${n === 1 ? one : many}`;

// What a transfer did in its finding, in plain words (roles are set in backend/heuristics.py).
const ROLE_WORDS = {
  seed_inflow: "Money in", inflow: "Money in", exit: "Money out", split_out: "Split out",
  forward: "Passed on", peel: "Split off", entity_inflow: "Paid to it", collected: "Collected", sweep: "Swept out",
  paid_out: "Paid out", service_sign: "Another payer of that address",
};
const roleWord = (r) => ROLE_WORDS[r] || String(r).replace(/_/g, " ");
const flagWords = (flag) => {
  const [rule, role] = String(flag).split(":");
  return `${RULE_NAMES[rule] || rule}: ${roleWord(role || "").toLowerCase()}`;
};

/** An address or transaction hash: shortened, linked only when it is on chain, copied in full. */
const LINK_NAMES = { address: "Address", "token contract": "Token contract" };
export function Ref({ value, kind = "address", onChain, n = 4, marked = false, full = false }) {
  const [state, setState] = useState("");
  const timer = useRef(null);
  const url = onChain ? etherscanUrl(value) : null;
  const text = full ? value : short(value, n);
  const cls = `ref-text${marked ? " cited-hash" : ""}${full ? " is-full" : ""}`;
  const say = (s) => {
    setState(s);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState(""), 1600);
  };
  const copy = () => {
    if (!navigator.clipboard) { say("Copy blocked"); return; }
    navigator.clipboard.writeText(value).then(() => say("Copied"), () => say("Copy blocked"));
  };
  return (
    <span className="ref">
      {url
        ? <a className={cls} href={url} target="_blank" rel="noopener noreferrer" title={value}
             aria-label={`${LINK_NAMES[kind] || "Transaction"} ${value} on Etherscan, opens a new tab`}><code>{text}</code></a>
        : <code className={cls} title={value}>{text}</code>}
      <button type="button" className="copy" onClick={copy} aria-label={`Copy ${kind} ${value}`} title={`Copy the full ${kind}`}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
          <path d="M4.5 4.5h8v8h-8zM9.5 4.5v-3h-8v8h3" />
        </svg>
      </button>
      <span className="copy-state" role="status">{state}</span>
      {!full && <span className="ref-full" aria-hidden="true">{value}</span>}
    </span>
  );
}

const CONTRACT = /:(0x[0-9a-f]{40})$/i;
/** With `contract`, a token's contract is a reference of its own: two tokens can share a name and a shortened contract. */
function Amount({ value, asset, contract = false, onChain }) {
  const exact = `${value} ${asset}`;
  const id = contract && CONTRACT.exec(asset)?.[1];
  if (id) {
    const name = assetLabel(asset);
    return <span className="amount" title={exact}>{fmtAmount(value)} <span className="amount-asset">{name.slice(0, name.lastIndexOf("·") + 1)}<Ref value={id} kind="token contract" onChain={onChain} /></span></span>;
  }
  return <span className="amount" title={exact}>{fmtAmount(value)} <span className="amount-asset">{assetLabel(asset)}</span></span>;
}

function Score({ score, threshold }) {
  const at = Math.min(100, Math.max(0, score));
  return (
    <div className="risk">
      <p className="risk-line"><strong className="display">{score}</strong> of 100 <span>Flagged from {threshold}</span></p>
      <svg className="risk-bar" width="100%" height="36" role="img" aria-label={`Score ${score} of 100. Wallets are flagged from ${threshold}.`}>
        <rect className="risk-track" x="0" y="0" width="100%" height="14" />
        <rect className="risk-fill" x="0" y="0" width={`${at}%`} height="14" />
        <rect className="risk-halo" x={`${threshold}%`} y="0" width="6" height="14" transform="translate(-3 0)" />
        <line className="risk-mark" x1={`${threshold}%`} x2={`${threshold}%`} y1="0" y2="20" />
        <text x="0" y="33">0</text>
        <text x={`${threshold}%`} y="33" textAnchor="middle">{threshold}</text>
        <text x="100%" y="33" textAnchor="end">100</text>
      </svg>
    </div>
  );
}

function Transfer({ e, onChain, label, marked }) {
  return (
    <li className="transfer">
      <span className="transfer-role">{label}</span>
      <Amount value={e.value} asset={e.asset} contract onChain={onChain} />
      <Ref value={e.tx_hash} kind="transaction hash" onChain={onChain} n={6} marked={marked} />
      <span className="transfer-time">{fmtDay(e.timestamp)}, {fmtClock(e.timestamp)} UTC</span>
      <span className="transfer-ends">
        <Ref value={e.from} onChain={onChain} /> <span>to</span> <Ref value={e.to} onChain={onChain} />
      </span>
    </li>
  );
}

const FIRST_TRANSFERS = 8;

// On a narrow screen the path is further down the page than the finding; beside it, it can be taller than the window.
function showOnPath() {
  const figure = document.getElementById("evidence-path");
  const line = figure?.querySelector(".path-line.is-cited") || figure;
  if (figure?.classList.contains("is-tall") && window.matchMedia("(min-width: 1040px)").matches) {
    // Beside the findings a tall figure sticks by its foot, so scroll to where the marked line passes mid-window.
    const { top, height } = line.getBoundingClientRect();
    const into = top + height / 2 - figure.getBoundingClientRect().top - window.innerHeight / 2;
    window.scrollTo(0, window.scrollY + figure.parentElement.getBoundingClientRect().top
      + Math.max(0, Math.min(into, figure.offsetHeight - window.innerHeight)));
  } else line?.scrollIntoView({ block: "center" });
  figure?.focus({ preventScroll: true });
}

function FindingDetail({ f, report, onChain, id, onRule }) {
  const [all, setAll] = useState(false);
  const d = describeFinding(f, report);
  // In a peeling chain one transfer leaves one step and enters the next: one row, both roles.
  const rows = [...f.evidence.reduce((m, e) => {
    const k = transferKey(e);
    if (m.has(k)) m.get(k).roles.push(roleWord(e.role));
    else m.set(k, { e, roles: [roleWord(e.role)] });
    return m;
  }, new Map()).values()];
  const total = f.evidence_total > f.evidence.length ? f.evidence_total : rows.length;
  const shown = all ? rows : rows.slice(0, FIRST_TRANSFERS);
  return (
    <div className="finding-detail" id={id}>
      {f.subject && <p className="finding-subject">{f.subject === report.root ? "Traced wallet" : "Address"} <Ref value={f.subject} onChain={onChain} full /></p>}
      <button type="button" className="text-btn to-path" onClick={() => showOnPath()}>Show it on the path</button>
      <h4>{total > rows.length ? `First ${count(rows.length)} of ${count(total)} cited transfers` : `${plural(total, "cited transfer", "cited transfers")}`}</h4>
      <ul className="transfers">
        {shown.map(({ e, roles }) => <Transfer key={transferKey(e)} e={e} onChain={onChain} marked
          label={[...new Set(roles)].map((r, i) => (i ? r.toLowerCase() : r)).join(", ")} />)}
      </ul>
      {rows.length > FIRST_TRANSFERS && (
        <button type="button" className="text-btn" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? `Show only the first ${FIRST_TRANSFERS}` : `Show ${count(rows.length - FIRST_TRANSFERS)} more`}
        </button>
      )}
      {total > rows.length && <p className="small">Reports from the command line have no display limit.</p>}
      <dl className="facts">
        {d.durationS !== null && <div><dt>{d.durationOf}</dt><dd>{exactSeconds(d.durationS)}</dd></div>}
        <div><dt>Rule</dt><dd><code>{f.heuristic_id}</code> <button type="button" className="text-btn" aria-label={`How it works: ${d.rule.toLowerCase()}`} onClick={() => onRule(f.heuristic_id)}>How it works</button></dd></div>
        <div><dt>Confidence</dt><dd>{f.confidence.toFixed(2)}</dd></div>
        <div><dt>Score on its own</dt><dd>{pointsAlone(f)} of 100</dd></div>
      </dl>
    </div>
  );
}

function Findings({ report, selected, onSelect, onChain, onRule }) {
  const uid = useId();
  const { findings, case: meta = {} } = report;
  const total = Math.max(meta.total_findings ?? 0, findings.length);
  if (!findings.length) return null;
  return (
    <section className="findings" aria-labelledby={`${uid}h`}>
      <h3 className="display" id={`${uid}h`}>{plural(total, "finding", "findings")}</h3>
      {total > findings.length && <p className="small">Showing {count(findings.length)}, most severe first. The score uses all {count(total)}, and reports from the command line have no display limit.</p>}
      {onChain && <p className="small">Each finding cites its transactions. If you report this to an exchange or the police, include the hashes, because anyone can check them on Etherscan.</p>}
      <ol className="finding-list">
        {findings.map((f, i) => {
          const d = describeFinding(f, report);
          const open = selected === i;
          return (
            <li key={i} className={open ? "finding is-open" : "finding"}>
              <button type="button" className="finding-head" aria-expanded={open} aria-controls={open ? `${uid}${i}` : undefined}
                      onClick={(e) => onSelect(open ? null : i, e.currentTarget)}>
                <span className="finding-name"><strong>{d.rule}</strong>{d.address && (d.address === report.root
                  ? <> by the traced wallet</> : <> {f.heuristic_id === "ENTITY_MATCH" ? "at" : "by"} <code>{short(d.address, 4)}</code></>)}</span>
                <span className={`sev sev-${f.severity}`}>{f.severity[0].toUpperCase() + f.severity.slice(1)}</span>
                <span className="finding-sum">{d.summary}</span>
              </button>
              {open && <FindingDetail f={f} report={report} onChain={onChain} id={`${uid}${i}`} onRule={onRule} />}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function SourceLink({ url }) {
  const href = safeHttpUrl(url);
  return href?.startsWith("https:") ? <a href={href} target="_blank" rel="noopener noreferrer">{new URL(href).hostname}</a> : null;
}

function Notes({ report }) {
  const label = report.case?.kind === "real" ? report.case.attribution : null;
  const profile = report.seed_profile || {};
  const listed = Date.parse(label?.listed_date);
  const other = (profile.indicators || []).filter((x) => x.id !== "SEED_ENTITY_MATCH");
  const own = profile.entity;
  return (
    <div className="notes">
      <p>The score rates how money moved through this wallet, not the wallet&apos;s reputation.
        {report.findings.length > 0 && " A low score is not a clean bill of health."}</p>
      {label && (
        <p>This wallet is on the {label.flagged_by}, as “<bdi>{label.list_label}</bdi>”{Number.isFinite(listed) ? ` (${fmtDay(listed / 1000)})` : ""}.
          {" "}The label is the list&apos;s, not a ChainTrace finding.
          {(label.reference_urls || []).filter((u) => safeHttpUrl(u)?.startsWith("https:")).map((u) => <span key={u}> <SourceLink url={u} /></span>)}</p>
      )}
      {own && (
        <p>A list loaded for this trace {label ? "also has" : "has"} this wallet as “<bdi>{own.label}</bdi>” ({(CATEGORY_NAMES[own.category] || own.category).toLowerCase()}, from{" "}
          {safeHttpUrl(own.source)?.startsWith("https:") ? <SourceLink url={own.source} /> : <span className="breakable">{own.source}</span>}). That is noted, not scored.</p>
      )}
      {other.map((x) => <p key={x.id}>{readableText(x.description)} This is noted, not scored.</p>)}
    </div>
  );
}

const FIRST_EVENTS = 8;

function Timeline({ report, selected, onChain }) {
  const uid = useId();
  const [all, setAll] = useState(false);
  const { timeline, case: meta = {} } = report;
  const total = Math.max(meta.total_timeline_events ?? 0, timeline.length);
  if (!timeline.length) return null;
  const marked = new Set((report.findings[selected]?.evidence || []).map(transferKey));
  const shown = all ? timeline : timeline.slice(0, FIRST_EVENTS);
  const days = [];
  shown.forEach((e) => {
    const day = fmtDay(e.timestamp);
    if (days[days.length - 1]?.day !== day) days.push({ day, events: [] });
    days[days.length - 1].events.push(e);
  });
  return (
    <section aria-labelledby={`${uid}h`}>
      <h3 className="display" id={`${uid}h`}>Timeline</h3>
      <p className="small">{total > timeline.length
        ? `${count(timeline.length)} of ${count(total)} cited transfers, oldest first. Reports from the command line have no display limit.`
        : `${plural(total, "cited transfer", "cited transfers")}, oldest first. Times are UTC.`}</p>
      {days.map(({ day, events }, k) => (
        <div className="day" key={`${day}${k}`}>
          <h4>{day}</h4>
          <ol>
            {events.map((e) => (
              <li className="event" key={transferKey(e)}>
                <span className="event-time">{fmtClock(e.timestamp)}</span>
                <Amount value={e.value} asset={e.asset} />
                <span className="event-refs">
                  <Ref value={e.tx_hash} kind="transaction hash" onChain={onChain} n={6} marked={marked.has(transferKey(e))} />
                </span>
                <span className="event-ends"><Ref value={e.from} onChain={onChain} /> <span>to</span> <Ref value={e.to} onChain={onChain} /></span>
                <span className="event-flags">{marked.has(transferKey(e)) && <strong>In the open finding. </strong>}{(e.flags || []).map(flagWords).join("; ")}</span>
              </li>
            ))}
          </ol>
        </div>
      ))}
      {timeline.length > FIRST_EVENTS && (
        <button type="button" className="text-btn" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? `Show only the first ${FIRST_EVENTS}` : `Show ${count(timeline.length - FIRST_EVENTS)} more transfers`}
        </button>
      )}
    </section>
  );
}

function KnownAddresses({ hits, edges, root, onChain }) {
  if (!hits.length) return <p className="small">None of the other addresses is on the lists this trace used. The list that ships with ChainTrace has no exchanges and no darklists, so unless more lists were added, money may have gone to one unnoticed.</p>;
  const reached = hits.filter((h) => h.first_exit_tx);
  const routers = hits.filter((h) => !h.first_exit_tx && h.category === "dex"); // never scored, so never given an exit
  const unpaid = hits.filter((h) => !h.first_exit_tx && h.category !== "dex");
  // backend/heuristics.py detect_entity_matches: no payment above zero after the wallet's first transfer out.
  const paidIn = (h) => edges.some((e) => e.source === h.address && e.target === root);
  const row = (h) => (
    <li key={h.address}>
      <span>{CATEGORY_NAMES[h.category] || h.category}: <bdi>{h.label}</bdi></span>
      <Ref value={h.address} onChain={onChain} />
      <span className="small">
        {h.first_exit_tx && `Hop ${h.hop_depth}. First paid ${fmtDay(h.first_exit_timestamp)}, ${fmtClock(h.first_exit_timestamp)} UTC`}
        {h.first_exit_tx && typeof h.time_from_seed_s === "number" && <span title={exactSeconds(h.time_from_seed_s)}>, {humanDuration(h.time_from_seed_s)} after the first transfer out</span>}
        {h.first_exit_tx ? ". " : paidIn(h) ? "It paid the traced wallet. " : ""}List: {safeHttpUrl(h.source)?.startsWith("https:") ? <SourceLink url={h.source} /> : <span className="breakable">{h.source}</span>}
      </span>
    </li>
  );
  return (
    <>
      {reached.length > 0 && <><h4>Known addresses paid on this trail</h4><ul className="known">{reached.map(row)}</ul></>}
      {unpaid.length > 0 && (
        <>
          <h4>Known addresses seen, but not paid</h4>
          <p className="small">They appear in the transfers we read, but no payment above zero went to {unpaid.length === 1 ? "this address" : "them"} after
            the wallet&apos;s first transfer out. Nothing here is scored.</p>
          <ul className="known">{unpaid.map(row)}</ul>
        </>
      )}
      {routers.length > 0 && <><h4>DEX routers seen, not scored</h4><ul className="known">{routers.map(row)}</ul></>}
    </>
  );
}

function Wallet({ report, onChain }) {
  const uid = useId();
  const s = report.summary;
  const meta = report.case || {};
  const nodes = report.graph.nodes.length;
  const edges = report.graph.edges.length;
  const part = (n, total, one, many) => (total > n ? `${count(n)} of ${count(total)} ${many}` : plural(n, one, many));
  const p = report.seed_profile || {};
  // The summary counts zero-value token transfers; the profile leaves them out (profile_seed).
  const people = (n, paid) => `${plural(n, "address", "addresses")}${paid !== undefined && paid !== n ? ` (${count(paid)} with an amount above zero)` : ""}`;
  const when = (t) => (t === null || t === undefined ? "None read" : `${fmtDay(t)}, ${fmtClock(t)} UTC`);
  return (
    <section aria-labelledby={`${uid}h`}>
      <h3 className="display" id={`${uid}h`}>Wallet details</h3>
      {!onChain && meta.description && <p className="small">What this case models: {meta.description}</p>}
      <dl className="facts is-list">
        <div><dt>First activity read</dt><dd>{when(s.first_activity)}</dd></div>
        <div><dt>Last activity read</dt><dd>{when(s.last_activity)}</dd></div>
        <div><dt>Transactions</dt><dd>{count(s.total_transactions)}</dd></div>
        {s.unique_senders !== undefined && <div><dt>Paid in by</dt><dd>{people(s.unique_senders, p.unique_senders)}</dd></div>}
        {s.unique_recipients !== undefined && <div><dt>Sent to</dt><dd>{people(s.unique_recipients, p.unique_recipients)}</dd></div>}
        <div><dt>In this view</dt><dd>{part(nodes, meta.total_nodes_traced, "address", "addresses")}, {part(edges, meta.total_edges_traced, "transfer", "transfers")}</dd></div>
      </dl>
      <KnownAddresses hits={report.entity_hits} edges={report.graph.edges} root={report.root} onChain={onChain} />
    </section>
  );
}

// ETH first; the raw totals of unrelated tokens can't be compared, so they are not a ranking of value.
function TokenList({ title, map, dust, onChain }) {
  const [all, setAll] = useState(false);
  const rows = rankAmounts(map).sort(([a], [b]) => Number(b === "ETH") - Number(a === "ETH"));
  const first = rows.length <= 4 ? rows.length : rows[0][0] === "ETH" ? 1 : 3;
  const more = rows.length - first;
  return (
    <div className="token-side">
      <h4>{title}</h4>
      {rows.length === 0 && <p className="small">Nothing.</p>}
      <ul>{(all ? rows : rows.slice(0, first)).map(([a, v]) => <li key={a}><Amount value={v} asset={a} contract onChain={onChain} /></li>)}</ul>
      {more > 0 && (
        <button type="button" className="text-btn" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show ${count(more)} other tokens`}
        </button>
      )}
      {dust > 0 && <p className="small">{plural(dust, "token", "tokens")} with a tiny total left out.</p>}
    </div>
  );
}

function Tokens({ report, onChain }) {
  const uid = useId();
  const s = report.summary;
  const dust = s.dust_assets_hidden || {};
  const tokens = [...Object.keys(s.inflow || {}), ...Object.keys(s.outflow || {})].some((a) => a.includes(":"));
  return (
    <section aria-labelledby={`${uid}h`}>
      <h3 className="display" id={`${uid}h`}>Tokens</h3>
      {tokens && <p className="small">Anyone can give a token any name, so each is shown with its contract address.</p>}
      <div className="token-sides">
        <TokenList title="Received" map={s.inflow} dust={dust.inflow} onChain={onChain} />
        <TokenList title="Sent" map={s.outflow} dust={dust.outflow} onChain={onChain} />
      </div>
    </section>
  );
}

/** Two halves, so the path can sit between them: "lead" (verdict, score, findings) and "rest" (the details). */
export default function Panel({ report, threshold, selected, onSelect, onRule, part }) {
  const onChain = isOnChain(report.case);
  if (part === "rest") {
    return (
      <div className="panel-rest">
        <Timeline report={report} selected={selected} onChain={onChain} />
        <Wallet report={report} onChain={onChain} />
        <Tokens report={report} onChain={onChain} />
      </div>
    );
  }
  const v = verdict(report, threshold);
  return (
    <div className="panel-lead">
      <h2>{v.headline}</h2>
      {v.detail && <p>{v.detail}</p>}
      <Score score={report.risk_score} threshold={threshold} />
      <Notes report={report} />
      <Findings report={report} selected={selected} onSelect={onSelect} onChain={onChain} onRule={onRule} />
    </div>
  );
}
