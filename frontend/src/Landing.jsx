import { useMemo, useRef, useState } from "react";
import TraceForm from "./TraceForm.jsx";
import Eclipse, { EclipseArt } from "./Eclipse.jsx";
import EvidencePath from "./EvidencePath.jsx";
import ResultsTable from "./ResultsTable.jsx";
import { buildPath, describeFinding, exitDelay, isOnChain, quickestExit } from "./evidence.js";
import { exactSeconds, fmtClock, fmtDay, short } from "./format.js";
import { assetLabel, etherscanUrl, safeHttpUrl } from "./sanitize.js";
import { RULES, RULE_NAMES, pointsAlone } from "./rules.js";
import { COUNTS, thresholdFor } from "./stats.js";
import { PAPER_URL, REPO_URL } from "./links.js";

const RULE_COUNT = Object.keys(RULE_NAMES).length;
const minutes = (s) => `${s / 60} minutes`;
const percent = (x) => `${Math.round(x * 100)}%`;
// What one hit on a listed address scores with nothing else in the case.
const hitAlone = (severity) => pointsAlone({ severity, confidence: RULES.entityConfidence });

function Outside({ href, children }) {
  const url = safeHttpUrl(href);
  return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}<span className="sr-only"> (opens in a new tab)</span></a> : children;
}

function Transfer({ item, label, linked }) {
  const url = linked ? etherscanUrl(item.tx_hash) : null;
  const hash = <code className="cited-hash">{short(item.tx_hash, 8)}</code>;
  return (
    <li>
      <p className="proof-move"><strong>{label}</strong> <code>{item.value} {assetLabel(item.asset)}</code></p>
      <dl>
        <div><dt>From</dt><dd><code title={item.from}>{short(item.from, 4)}</code></dd></div>
        <div><dt>To</dt><dd><code title={item.to}>{short(item.to, 4)}</code></dd></div>
        <div><dt>Time</dt><dd>{fmtDay(item.timestamp)}, {fmtClock(item.timestamp)} UTC</dd></div>
        <div>
          <dt>Transaction</dt>
          <dd>{url ? <a href={url} target="_blank" rel="noopener noreferrer" aria-label={`Transaction ${item.tx_hash} on Etherscan, opens in a new tab`}>{hash}</a> : hash}</dd>
        </div>
      </dl>
    </li>
  );
}

// 0 to 100, with the flag line drawn at the threshold. Widths are SVG attributes, so no inline style.
function ScoreRow({ label, score, threshold }) {
  return (
    <div className="score-row">
      <p><span>{label}</span> <strong>{score}</strong></p>
      <svg width="100%" height="18" aria-hidden="true">
        <rect className="score-track" x="0" y="5" width="100%" height="8" />
        <rect className="score-fill" x="0" y="5" width={`${score}%`} height="8" />
        <line className="score-line" x1={`${threshold}%`} x2={`${threshold}%`} y1="0" y2="18" />
      </svg>
    </div>
  );
}

function Proof({ report, index, onView }) {
  const f = report.findings[index];
  const threshold = thresholdFor(report.case);
  const alone = pointsAlone(f);
  const others = report.findings.length - 1;
  const arrived = f.evidence.find((e) => e.role === "seed_inflow");
  const left = f.evidence.find((e) => e.role === "exit");
  const linked = isOnChain(report.case);
  return (
    <section className="page ov-section" aria-labelledby="proof-h">
      <h2 id="proof-h">How one finding is checked</h2>
      <p className="proof-which">The rapid exit by <code>{short(f.subject, 4)}</code>, from the case above.</p>
      <div className="proof">
        <div>
          <h3>The rule</h3>
          <p>{RULE_NAMES[f.heuristic_id]}: an address paid directly by the traced wallet sends on at least {percent(RULES.rapidMinShare)} of
            the amount within {minutes(RULES.rapidWindowS)}.</p>
          <p className="quiet">To skip addresses that are only spending their own balance, what leaves may be at most {RULES.rapidMaxRatio} times
            what came in, and at least {percent(RULES.rapidMinShare)} of what came in must be from the traced wallet or a darklisted address.</p>
          <button type="button" className="text-btn proof-rules" onClick={() => onView("methodology")}>Read all {RULE_COUNT} rules</button>
        </div>
        <div>
          <h3>The two transactions</h3>
          <ol className="proof-moves">
            <Transfer item={arrived} label="In" linked={linked} />
            <Transfer item={left} label="Out" linked={linked} />
          </ol>
          <p><strong>{exactSeconds(exitDelay(f))}</strong> apart.</p>
        </div>
        <div>
          <h3>What it adds to the score</h3>
          <div className="score-rows">
            <ScoreRow label="This finding alone" score={alone} threshold={threshold} />
            <ScoreRow label={`With the other ${others} in this case`} score={report.risk_score} threshold={threshold} />
          </div>
          <p>The upright line is {threshold} of 100, where ChainTrace flags a wallet. {alone < threshold
            ? "This finding on its own stays below it. The case crosses it only because the others add up."
            : "This finding is enough to cross it."}</p>
          <p className="quiet">A rapid exit is a lead, not proof of theft. Exchange deposit addresses also pass money on quickly.</p>
        </div>
      </div>
    </section>
  );
}

// One square per wallet. Both strips share one scale, so the smaller sample looks smaller.
const PER_ROW = 25;
function Wallets({ parts, label }) {
  const cells = parts.flatMap((p) => Array.from({ length: p.n }, () => p.cls));
  const pitch = 20;
  const rows = Math.ceil(cells.length / PER_ROW);
  return (
    <>
      <svg className="wallets" viewBox={`0 0 ${PER_ROW * pitch} ${rows * pitch}`} role="img" aria-label={label}>
        {cells.map((cls, i) => (
          <rect key={i} className={cls} x={(i % PER_ROW) * pitch + 1} y={Math.floor(i / PER_ROW) * pitch + 1} width="14" height="14" />
        ))}
      </svg>
      <ul className="wallets-key">
        {parts.map((p) => (
          <li key={p.text}><svg width="16" height="16" aria-hidden="true"><rect className={p.cls} x="1" y="1" width="14" height="14" /></svg>{p.n} {p.text}</li>
        ))}
      </ul>
    </>
  );
}

function Results() {
  if (!COUNTS) return null;
  const c = COUNTS;
  return (
    <section className="page ov-section" id="results" tabIndex={-1} aria-labelledby="results-h">
      <h2 id="results-h">It misses most darklisted wallets</h2>
      <p className="ov-lead">ChainTrace was run live on {c.darklisted + c.controls} real addresses: {c.darklisted} from public darklists
        and {c.controls} controls, the senders of the first transaction in randomly chosen blocks. It missed {c.missed} of the
        darklisted wallets and wrongly flagged {c.falseAlarms} of the controls. A low score is not a clean bill of health.</p>
      <p className="ov-how">The threshold was chosen on a separate half of the addresses. {c.controlsSeenBefore} of these controls had also been in the
        first trial run, which led to changes in the rules. Controls leave out contracts, very busy wallets and anything on the
        darklists. Both darklists were loaded for the run, and {c.caughtByList} of the {c.caught} wallets it
        caught had a listed-address match. A copy without those lists can find fewer.</p>
      <div className="measures">
        <div>
          <h3>Of {c.darklisted} darklisted wallets, it flagged {c.caught}</h3>
          <Wallets label={`${c.caught} flagged, ${c.sentButMissed} sent money but were missed, ${c.neverSent} sent nothing we could read`} parts={[
            { n: c.caught, cls: "w-hit", text: "flagged" },
            { n: c.sentButMissed, cls: "w-miss", text: "sent money, missed" },
            { n: c.neverSent, cls: "w-none", text: "sent nothing we could read" },
          ]} />
          <p><strong>Recall {c.recall.toFixed(2)}.</strong> A wallet with no outgoing transfers we can read leaves no trail to follow, so
            these rules cannot flag it.</p>
        </div>
        <div>
          <h3>Of {c.flagged} wallets it flagged, {c.caught} were darklisted</h3>
          <Wallets label={`${c.caught} darklisted, ${c.falseAlarms} controls`} parts={[
            { n: c.caught, cls: "w-hit", text: "darklisted" },
            { n: c.falseAlarms, cls: "w-miss", text: "controls, counted as false alarms" },
          ]} />
          <p><strong>Precision {c.precision.toFixed(2)}.</strong> Only {c.flagged} wallets stand behind this number, and about half the
            sample was darklisted. Among everyday wallets far fewer are, so expect a larger share of false alarms.</p>
        </div>
      </div>
      <ResultsTable />
      <p className="ov-check">Check these numbers: <Outside href={PAPER_URL}>read the paper (PDF)</Outside> or{" "}
        <Outside href={REPO_URL}>the code and run files</Outside>.</p>
    </section>
  );
}

function Limits({ threshold }) {
  const rows = [
    ["Slow, plain transfers score 0", "If the money waits, then moves on whole to addresses nobody has listed, no rule fires."],
    ["Money that only arrives is not scored", "The score is about how money leaves. A wallet that collects from many senders and sends almost nothing gets a note, not points."],
    ["It cannot say whose money it was", "An address on the trail can hold other people’s money too. A payment from it to a mixer may not be the stolen money."],
    ["A flag is not an accusation", "It can fall on a victim’s own wallet. It describes where money went, not who is guilty."],
    ["Exchanges are not named", `The list that ships with ChainTrace has no exchange addresses. If you add one, a deposit there scores ${hitAlone("medium")} on its own, still below ${threshold}.`],
    [`One listed address can decide a case`, `A single transfer to a known mixer or darklisted address scores ${hitAlone("critical")}, right on the line at ${threshold}. One wrong label is enough for a wrong flag.`],
    ["Some ETH moves are not read", "Etherscan lists ETH sent by a contract separately, as internal transactions. ChainTrace does not read those, so some money in or out can be missing."],
    ["It reads Ethereum mainnet only", "A bridge to another chain ends the trail."],
    ["The darklists are a separate download", "Without them, only the mixer and bridges on the shipped list can be matched and scored."],
  ];
  return (
    <section aria-labelledby="limits-h">
      <h2 id="limits-h">What it cannot tell you</h2>
      <dl className="limits">
        {rows.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}
      </dl>
    </section>
  );
}

function Compare() {
  const rows = [
    ["Can you read why a wallet was flagged?", `Yes. All ${RULE_COUNT} rules, the weights and the code are public.`,
      "Only if the maker publishes its method. Otherwise you take the flag on trust."],
    ["How many labelled addresses?", "Very few: four ETH pools of one mixer, two bridges and some DEX routers, plus public darklists if you download them.",
      "Usually far more. To learn which exchange holds the money, start there."],
    ["Can someone else get the same score?", "Yes, from the same transfers with the same address lists and the same version of the code.",
      "Only if they can use the same tool."],
  ];
  return (
    <section aria-labelledby="compare-h">
      <h2 id="compare-h">Next to closed tools</h2>
      <table className="compare">
        <thead><tr><th scope="col" id="cmp-ct">ChainTrace</th><th scope="col" id="cmp-cl">Closed tools</th></tr></thead>
        {rows.map(([q, a, b], i) => (
          <tbody key={q}>
            <tr><th scope="rowgroup" id={`cmp-${i}`} colSpan={2}>{q}</th></tr>
            <tr><td headers={`cmp-ct cmp-${i}`}>{a}</td><td headers={`cmp-cl cmp-${i}`}>{b}</td></tr>
          </tbody>
        ))}
      </table>
    </section>
  );
}

export default function Landing({ form, cases, realCase, onSample, onView }) {
  const report = realCase.data;
  const [exact, setExact] = useState(false);
  const trace = useRef(null);
  const toTrace = () => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    trace.current.querySelector("input").focus({ preventScroll: true });
    trace.current.scrollIntoView({ behavior: calm ? "auto" : "smooth" });
  };
  const start = useMemo(() => quickestExit(report), [report]);
  const [selected, setSelected] = useState(start);
  const path = useMemo(() => buildPath(report, { finding: selected }), [report, selected]);
  const name = cases.find((c) => c.id === realCase.id)?.name;
  const finding = selected === null ? null : report.findings[selected];
  // The worked example follows the path above whenever a rapid exit is marked there.
  const proven = finding?.heuristic_id === "RAPID_EXIT" ? selected : start;
  const said = finding && describeFinding(finding, report);
  const days = [...new Set(report.timeline.map((e) => fmtDay(e.timestamp)))];
  const groups = [["Real, cached:", cases.filter((c) => c.real)], ["Not on chain:", cases.filter((c) => !c.real)]];

  return (
    <>
      <section className="hero" aria-labelledby="hero-h">
        <div className="page hero-words">
          <h1 id="hero-h" className="dots"><span>Follow </span><span>the trail.</span></h1>
          <p>Trace stolen Ethereum, transaction by transaction.</p>
          <button type="button" className="btn btn-main" onClick={toTrace}>Trace a wallet</button>
        </div>
        <EclipseArt report={report} />
      </section>

      <section className="page trace" ref={trace} aria-labelledby="trace-h">
        <div className="trace-words">
          <h2 id="trace-h" className="dots">Trace</h2>
          <p className="ov-lead">ChainTrace reads a wallet’s outgoing transfers up to {form.hopChoices.length} hops, checks them
            against {RULE_COUNT} written rules, and cites the transaction behind every flag.</p>
        </div>
        <div className="trace-side">
          <TraceForm {...form} hint="Paste the address the money was sent to. A hop is one payment onward.">
            <button type="button" className="btn trace-open" aria-disabled={form.busy || undefined} onClick={() => onSample(realCase.id)}>Open a real case</button>
          </TraceForm>
          <dl className="trace-cases">
            {groups.map(([label, list]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <ul>{list.map((c) => (
                    <li key={c.id}><button type="button" className="text-btn" aria-disabled={form.busy || undefined} onClick={() => onSample(c.id)}>{c.name}</button></li>
                  ))}</ul>
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section className="page case" aria-labelledby="case-h">
        <h2 id="case-h" className="dots">The case</h2>
        <Eclipse report={report} name={name ?? "Real case"} selected={selected} onSelect={setSelected} busy={form.busy}
          onOpen={(i) => onSample(realCase.id, i)} />
        <button type="button" className="text-btn case-more" aria-expanded={exact} onClick={() => setExact(!exact)}>{exact ? "Hide the exact path" : "Show the exact path"}</button>
        {exact && (
        <EvidencePath path={path} report={report} selected={selected} onSelect={setSelected}
          title={`One wallet’s money, ${days.length === 1 ? days[0] : `${days[0]} to ${days[days.length - 1]}`}`}
          aside={`${name ?? "Real case"}, cached copy`}
          note={<>
            {said && <>Marked: {said.rule.toLowerCase()} by <code>{short(said.address, 4)}</code>. {said.summary}. </>}
            {report.case?.attribution && "The traced wallet is on a public darklist. That label is the list’s, not a ChainTrace finding."}
          </>} />
        )}
      </section>
      {proven !== null && <Proof report={report} index={proven} onView={onView} />}
      <Results />
      <div className="page ov-section ov-pair">
        <Limits threshold={COUNTS?.threshold ?? thresholdFor(report.case)} />
        <Compare />
      </div>
    </>
  );
}
