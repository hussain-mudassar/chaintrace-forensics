import { Fragment, useMemo } from "react";
import EvidencePath from "./EvidencePath.jsx";
import { BUNDLED_SAMPLES } from "./api.js";
import { buildPath, describeFinding, quickestExit } from "./evidence.js";
import { humanDuration } from "./format.js";
import { combineScore, pointsAlone, RULE_NAMES, RULES, WEIGHTS } from "./rules.js";
import { COUNTS, thresholdFor } from "./stats.js";

// Every threshold, weight and point value on this page comes from rules.js, stats.js or a saved case.
const REAL = "real_2_008f3db1";
const CASE_NAMES = {
  [REAL]: ["Real case 2, cached", "real case 2"],
  case1_approval_drain_tornado: ["Synthetic example, not on chain", "the synthetic case that ends at a mixer"],
  case2_peeling_chain_bridge: ["Synthetic example, not on chain", "the synthetic peeling chain"],
};
const LEVELS = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
const sampleData = (id) => BUNDLED_SAMPLES.find((s) => s.id === id)?.data;
const first = (rule) => (report) => report.findings.findIndex((f) => f.heuristic_id === rule);

const pct = (x) => `${Math.round(x * 100)}%`;
const num = (n) => n.toLocaleString("en-US");
const mins = (s) => humanDuration(s).replace(/ min$/, " minutes");
const alone = (severity, confidence) => pointsAlone({ severity, confidence });
const Sev = ({ level }) => <span className={`sev sev-${level}`}>{LEVELS[level]}</span>;

const R = RULES;
const ENTITY = R.entityConfidence;
const LINE = thresholdFor({ kind: "real" });
const listed = alone("critical", ENTITY);
const listedExact = (100 * WEIGHTS.critical * ENTITY).toFixed(1);

const RULE_ROWS = [
  {
    id: "FANOUT",
    caseId: REAL,
    pick: first("FANOUT"),
    looks: "One address splits money between several others in a short burst, and that is unusual for it.",
    needs: [
      `At least ${R.fanoutMinRecipients} different recipients within ${mins(R.fanoutWindowS)}. The sender can be any address in the trace.`,
      `At least ${R.fanoutBaselineRatio} times that sender's usual number of recipients. Usual means the middle value across its other active ${mins(R.fanoutWindowS).replace(" minutes", "-minute")} windows.`,
      `With fewer than ${R.fanoutMinHistory} other active windows there is no history to compare, so usual is set to one recipient. That is a default, not a measurement.`,
    ],
    except: [
      "Payments to listed exchanges and DEX routers, very busy addresses, and contracts it recognises are not counted. A contract on the last hop can be missed.",
      `More than ${R.fanoutMaxBursts} such bursts from one sender is treated as a habit, such as payouts, and nothing is reported.`,
    ],
    adds: (f) => (
      <><Sev level="medium" />, or <Sev level="high" /> from {R.fanoutHighAt} recipients. Confidence rises with each extra recipient, up to {R.maxConfidence}.
        The one shown is {LEVELS[f.severity].toLowerCase()} at confidence {f.confidence}: {pointsAlone(f)} points alone.</>
    ),
  },
  {
    id: "PEELING_CHAIN",
    caseId: "case2_peeling_chain_bridge",
    pick: first("PEELING_CHAIN"),
    looks: "Money moves on through new addresses, and a small slice is split off at each step.",
    needs: [
      `Each address sends ${pct(R.peelMinRatio)} to ${pct(R.peelMaxRatio)} of what it received in one asset to a fresh address, and some of the rest to someone else.`,
      `At least ${R.peelMinSteps} steps in a row.`,
      "Fresh means the address had not received anything earlier in this trace. It may still have a history ChainTrace did not read.",
    ],
    except: [
      "A single step is reported only when it ends on the last hop of the trace, where the chain may continue unseen. It is then low.",
      "A chain that reaches a known address, such as a bridge, ends there.",
    ],
    adds: (f) => (
      <><Sev level="medium" />, or <Sev level="high" /> from {R.peelHighAt} steps. Confidence rises with each step, up to {R.maxConfidence}.
        The one shown is {LEVELS[f.severity].toLowerCase()} at confidence {f.confidence}: {pointsAlone(f)} points alone.</>
    ),
  },
  {
    id: "RAPID_EXIT",
    caseId: REAL,
    pick: quickestExit,
    looks: "An address paid by the traced wallet passes the money on almost at once.",
    needs: [
      `At least ${pct(R.rapidMinShare)} of the amount leaves within ${mins(R.rapidWindowS)}, in the same asset.`,
      `At least ${pct(R.rapidMinShare)} of what it received in that asset around then came from the traced wallet or a darklisted address.`,
      `What leaves is at most ${R.rapidMaxRatio} times what came in. More than that suggests it was spending its own balance.`,
    ],
    except: [
      "Only addresses paid directly by the traced wallet are checked.",
      "Money sent back to the traced wallet, as in a swap, does not count.",
    ],
    adds: () => (
      <><Sev level="medium" />, never higher, because exchange deposit addresses do the same thing. {alone("medium", R.rapidFastConfidence)} points
        alone if the money left within {mins(R.rapidFastS)}, otherwise {alone("medium", R.rapidSlowConfidence)}.</>
    ),
  },
  {
    id: "ENTITY_MATCH",
    caseId: "case1_approval_drain_tornado",
    pick: first("ENTITY_MATCH"),
    looks: "The wallet, or an address on its trail, pays one that is already on a list of known services or darklisted wallets.",
    needs: [
      "The address is in the entity list ChainTrace was installed with.",
      "At least one transfer reached it at or after the traced wallet's first payment out. The label is the list's, not a judgement by ChainTrace.",
      "The payer can be any address on the trail, which may hold other people's money too. ChainTrace cannot tell whose money it was.",
    ],
    except: [
      "The list in the repository covers four ETH pools of one mixer, two bridges and some DEX routers. It has no exchange addresses, so exchange matches need a list you add.",
      "Darklists are a separate download. Without them, no darklisted address can match.",
      "DEX routers are named but never scored. Nor is a known address that no money was seen to reach.",
    ],
    adds: () => (
      <>Mixer or darklist: <Sev level="critical" />, {listed} points alone. Bridge: <Sev level="high" />, {alone("high", ENTITY)}.
        Exchange: <Sev level="medium" />, {alone("medium", ENTITY)}.</>
    ),
  },
];

// One finding on its own, so the drawing shows nothing but the transfers that prove it.
function reduceTo(caseId, pick) {
  const report = sampleData(caseId);
  if (!report) return null;
  const finding = report.findings[pick(report)];
  if (!finding) return null;
  const only = { ...report, findings: [finding] };
  return { finding, report: only, path: buildPath(only, { finding: 0 }) };
}

function RuleRow({ rule, onSample, busy }) {
  const shown = useMemo(() => reduceTo(rule.caseId, rule.pick), [rule]);
  const [aside, spoken] = CASE_NAMES[rule.caseId];
  const name = RULE_NAMES[rule.id];
  return (
    <section className="rule-row" aria-labelledby={`rule-${rule.id}`}>
      <div className="rule-words">
        <h2 id={`rule-${rule.id}`} tabIndex={-1}>{name}</h2>
        <p className="rule-looks">{rule.looks}</p>
        <h3>What it needs</h3>
        <ul>{rule.needs.map((t) => <li key={t}>{t}</li>)}</ul>
        <h3>When it holds back</h3>
        <ul>{rule.except.map((t) => <li key={t}>{t}</li>)}</ul>
      </div>
      <div className="rule-proof">
        {shown && <EvidencePath path={shown.path} report={shown.report} selected={0} showKey={false} title={aside}
          label={`${name}, ${aside}`} note={`${describeFinding(shown.finding, shown.report).summary}.`}
          controls={(
            <button type="button" className="text-btn" aria-disabled={busy || undefined} onClick={() => onSample(rule.caseId)}
                    aria-label={`Open this case: ${spoken}`}>Open this case</button>
          )} />}
        <h3>What it adds</h3>
        {shown && <p>{rule.adds(shown.finding)}</p>}
        <p className="rule-id">Appears in reports as <code>{rule.id}</code></p>
      </div>
    </section>
  );
}

const WEIGHT_USES = {
  critical: "A payment to a mixer or a darklisted address",
  high: `A payment to a bridge, a fan-out to ${R.fanoutHighAt} or more, a peeling chain of ${R.peelHighAt} or more steps`,
  medium: "Rapid exit, a smaller fan-out, a shorter peeling chain, an exchange",
  low: "A single peeling step at the end of the trace, or a pattern from a very busy address",
};

// Findings that weigh the same share one line, in report order.
function groupEqual(findings) {
  const rows = new Map();
  for (const f of findings) {
    const key = `${f.heuristic_id}|${f.severity}|${f.confidence}`;
    if (rows.has(key)) rows.get(key).count += 1;
    else rows.set(key, { key, f, count: 1 });
  }
  return [...rows.values()];
}

function WorkedExample() {
  const report = sampleData(REAL);
  if (!report) return null;
  const rows = groupEqual(report.findings);
  const plain = Math.round(rows.reduce((t, r) => t + r.count * 100 * (WEIGHTS[r.f.severity] ?? 0) * r.f.confidence, 0));
  const score = combineScore(report.findings);
  return (
    <div className="method-example">
      <h3>Worked example: real case 2</h3>
      <table>
        <thead><tr><th scope="col">Finding</th><th scope="col">Confidence</th><th scope="col">Points alone</th></tr></thead>
        <tbody>
          {rows.map(({ key, f, count }) => (
            <tr key={key}>
              <th scope="row">{count > 1 ? `${count} × ` : ""}{RULE_NAMES[f.heuristic_id]} <Sev level={f.severity} /></th>
              <td>{f.confidence}</td>
              <td>{pointsAlone(f)}{count > 1 ? " each" : ""}</td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><th scope="row" colSpan="2">Score</th><td>{score}</td></tr></tfoot>
      </table>
      <p>The points shown are rounded. Added up unrounded, they would make about {plain}. Each finding only takes its share of what is left below 100, so the score is {score}.</p>
    </div>
  );
}

const deepest = R.pagesByHop.length - 1;
const READS = [
  ["Traced wallet", "Its newest transfers first", R.pagesByHop[0], R.fanoutByHop[0]],
  ["Hop 1", `From the block where the money arrived, for ${num(R.hopWindowBlocks)} blocks, about a week`, R.pagesByHop[1], R.fanoutByHop[1]],
  [`Hop ${deepest} and beyond`, "The same window. The last hop of a trace is listed, not read", R.pagesByHop[deepest], R.fanoutByHop[R.fanoutByHop.length - 1]],
];

export default function Methodology({ onSample, onView, busy }) {
  return (
    <div className="page method">
      <header className="method-head">
        <h1>How a flag is made</h1>
        <p>Four rules read the transfers that left a wallet. Every finding cites the transactions behind it, and the findings
          combine into one score. The overview shows{" "}
          <button type="button" className="text-btn" onClick={() => onView("landing", "results")}>how often they are right</button>.</p>
      </header>

      {RULE_ROWS.map((rule) => <RuleRow key={rule.id} rule={rule} onSample={onSample} busy={busy} />)}

      <section className="method-split method-side" aria-labelledby="method-hub">
        <h2 id="method-hub">Very busy addresses count for less</h2>
        <p>An address with {num(R.hubMinOut)} or more outgoing transfers, or more history than the trace reads, is treated as a hub.
          Fan-outs, peeling chains and rapid exits from a hub are lowered to <Sev level="low" />, with confidence of at
          most {R.hubConfidence}. Entity matches keep their weight, and the traced wallet itself is never lowered.</p>
      </section>

      <section className="method-score" aria-labelledby="method-score">
        <h2 id="method-score">From findings to a score</h2>
        <div className="method-split">
          <div>
            <p>Each finding has a severity, which sets its weight, and a confidence. Weight times confidence is the share it takes
              of whatever is still left below 100. Each further finding adds less than it would alone.</p>
            <p className="method-formula"><code>score = 100 × (1 − (1 − w₁c₁)(1 − w₂c₂)…)</code></p>
            <table>
              <thead><tr><th scope="col">Severity</th><th scope="col" className="num">Weight</th><th scope="col">Given to</th></tr></thead>
              <tbody>
                {Object.entries(WEIGHTS).map(([level, w]) => (
                  <tr key={level}><th scope="row"><Sev level={level} /></th><td className="num">{w.toFixed(2)}</td><td>{WEIGHT_USES[level]}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <WorkedExample />
        </div>
        <div className="method-split method-line">
          <div>
            <h3>Why {LINE} is the line</h3>
            <p>A wallet is flagged from {LINE}. That number was chosen on one half of the labelled wallets: the best balance of precision
              and recall among thresholds that flagged at most {pct(R.thresholdMaxFpr)} of the ordinary wallets, a limit fixed in advance. The results
              come from the other half{COUNTS?.controlsSeenBefore ? `, although ${COUNTS.controlsSeenBefore} of its ordinary wallets had already been in the first trial run` : ""}.</p>
          </div>
          <div>
            <h3>Why it is fragile</h3>
            <p>One mixer or darklist match is worth {listedExact}, which rounds to exactly {listed}. A slightly lower weight or confidence
              and that match alone would no longer flag a wallet. Read a score of {LINE} as one strong lead.</p>
          </div>
        </div>
      </section>

      <section className="method-reach" aria-labelledby="method-reach">
        <h2 id="method-reach">How far a trace reads</h2>
        <div className="method-split">
          <div>
            <table>
              <thead><tr><th scope="col">Address</th><th scope="col">What is read</th><th scope="col" className="num">Pages</th><th scope="col" className="num">Followed</th></tr></thead>
              <tbody>
                {READS.map(([who, what, pages, followed]) => (
                  <tr key={who}><th scope="row">{who}</th><td>{what}</td><td className="num">{pages}</td><td className="num">{followed}</td></tr>
                ))}
              </tbody>
            </table>
            <p className="method-small">Pages are the most read from each of two Etherscan lists, transactions and token transfers, at up to {num(R.pageRows)} rows a page. Followed is the most
              recipients traced onward from one address, those with the largest share of its outflow first.</p>
          </div>
          <dl>
            <dt>Limits</dt>
            <dd>The hosted site traces up to {R.hostedMaxHops} hops, a local copy up to {R.localMaxHops}. A trace started here follows money to at most {R.apiMaxNodes} addresses
              and stops reading after {R.timeBudgetS} seconds unless its operator changes that. If it runs out of time, addresses or pages, it returns
              what it has and says it is partial. Reaching the Followed number, or the end of the one-week window, is not reported as partial.</dd>
            <dt>Listed but not read</dt>
            <dd>Known addresses, burn addresses and, after the traced wallet, contracts. Hubs are read but not followed.</dd>
            <dt>Never read</dt>
            <dd>Internal transactions, which is how Etherscan lists ETH sent by a contract, and NFT transfers.</dd>
            <dt>Saved answers</dt>
            <dd>Etherscan replies are saved under the request that produced them: list, address, page, block window and reading order.
              Contract checks are saved too. Saved replies do not expire, so repeating a trace on the same server can miss newer transfers.</dd>
          </dl>
        </div>
      </section>

      <section className="method-split method-side" aria-labelledby="method-unscored">
        <h2 id="method-unscored">What is noted but not scored</h2>
        <dl>
          {[
            ["The traced wallet is itself on a list", "SEED_ENTITY_MATCH", "The report says so. The score still measures only how money left."],
            ["The wallet mostly collects", "INBOUND_COLLECTOR", `At least ${R.collectorMinSenders} different senders, and outgoing transfers at most ${pct(R.collectorMaxOutRatio)} of incoming ones. `
              + "This can fit an address that collects stolen money. A low score does not clear it."],
          ].map(([title, id, text]) => (
            <Fragment key={id}><dt>{title}</dt><dd>{text} <span className="rule-id">Appears as <code>{id}</code></span></dd></Fragment>
          ))}
        </dl>
      </section>
    </div>
  );
}
