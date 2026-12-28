import { useMemo, useRef, useState } from "react";
import TraceForm from "./TraceForm.jsx";
import Eclipse, { EclipseArt } from "./Eclipse.jsx";
import EvidencePath from "./EvidencePath.jsx";
import ResultsTable from "./ResultsTable.jsx";
import { buildPath, describeFinding, exitDelay, isOnChain, quickestExit } from "./evidence.js";
import { UI_LIMITS, exactSeconds, fmtClock, fmtDay, short } from "./format.js";
import { assetLabel, etherscanUrl, safeHttpUrl } from "./sanitize.js";
import { RULES, RULE_NAMES, pointsAlone } from "./rules.js";
import { COUNTS, RESULT_COLUMNS, rate, thresholdFor } from "./stats.js";
import { GITHUB_URL, LINKEDIN_URL, PAPER_URL, REPO_URL } from "./links.js";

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
      <p><span>{label}</span> <strong className="dots">{score}</strong></p>
      <svg width="100%" height="28" aria-hidden="true">
        <rect className="score-track" x="0" y="8" width="100%" height="12" />
        <rect className="score-fill" x="0" y="8" width={`${score}%`} height="12" />
        <line className="score-line" x1={`${threshold}%`} x2={`${threshold}%`} y1="0" y2="28" />
      </svg>
    </div>
  );
}

// Rule, then the two transactions, then the score, joined by one line. It follows the ray picked in The case.
function Proof({ report, index, onView }) {
  const f = report.findings[index];
  const threshold = thresholdFor(report.case);
  const alone = pointsAlone(f);
  const others = report.findings.length - 1;
  const arrived = f.evidence.find((e) => e.role === "seed_inflow");
  const left = f.evidence.find((e) => e.role === "exit");
  const linked = isOnChain(report.case);
  const [gap, unit] = exactSeconds(exitDelay(f)).split(" ");
  const used = `${Math.min(100, (100 * exitDelay(f)) / RULES.rapidWindowS)}%`;
  return (
    <section className="page ov-section" aria-labelledby="proof-h">
      <div className="ov-head">
        <h2 id="proof-h" className="dots">How one finding is checked</h2>
        <p className="proof-which">The rapid exit by <code>{short(f.subject, 4)}</code>, from the case above.</p>
      </div>
      <div className="proof">
        <div className="proof-rule">
          <h3>The rule</h3>
          <p className="proof-say">{RULE_NAMES[f.heuristic_id]}: an address paid directly by the traced wallet sends on at least {percent(RULES.rapidMinShare)} of
            the amount within {minutes(RULES.rapidWindowS)}.</p>
          <p className="quiet">To skip addresses that are only spending their own balance, what leaves may be at most {RULES.rapidMaxRatio} times
            what came in, and at least {percent(RULES.rapidMinShare)} of what came in must be from the traced wallet or a darklisted address.</p>
          <button type="button" className="text-btn proof-rules" onClick={() => onView("methodology")}>Read all {RULE_COUNT} rules</button>
        </div>
        <div className="proof-join" aria-hidden="true" />
        <div className="proof-txs">
          <h3>The two transactions</h3>
          <div className="proof-gap">
            <p><strong className="dots">{gap}</strong> <span>{unit} apart</span></p>
            <div>
              <svg width="100%" height="28" aria-hidden="true">
                <rect className="score-track" x="0" y="8" width="100%" height="12" />
                <rect className="score-fill" x="0" y="8" width={used} height="12" />
              </svg>
              <p className="quiet">Drawn on the {minutes(RULES.rapidWindowS)} the rule allows.</p>
            </div>
          </div>
          <ol className="proof-moves">
            <Transfer item={arrived} label="In" linked={linked} />
            <Transfer item={left} label="Out" linked={linked} />
          </ol>
        </div>
        <div className="proof-join proof-down" aria-hidden="true" />
        <p className="proof-lead">A rapid exit is a lead, not proof of theft. Exchange deposit addresses also pass money on quickly.</p>
        <div className="proof-score">
          <h3>What it adds to the score</h3>
          <div className="score-rows">
            <ScoreRow label="This finding alone" score={alone} threshold={threshold} />
            <ScoreRow label={`With the other ${others} in this case`} score={report.risk_score} threshold={threshold} />
          </div>
          <p>The upright line is {threshold} of 100, where ChainTrace flags a wallet. {alone < threshold
            ? "This finding on its own stays below it. The case crosses it only because the others add up."
            : "This finding is enough to cross it."}</p>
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
  const c = COUNTS;
  return (
    <section className="ivory results" id="results" tabIndex={-1} aria-labelledby="results-h">
      <div className="page">
        <h2 id="results-h" className="dots">It misses most darklisted wallets</h2>
        <div className="results-words">
          <p className="ov-lead">ChainTrace was run live on {c.wallets.toLocaleString("en-US")} real addresses: {c.darklisted} from the MEW and Forta
            darklists, {c.sniffer.listed} from the ScamSniffer list and {c.controls} ordinary wallets. It missed {c.missed} of the first
            group and {c.sniffer.missed} of the second, and wrongly flagged {c.falseAlarms} of the ordinary ones. A low score is not a clean bill of health.</p>
          <p className="ov-how">These wallets were locked away before the rules were tuned, and scored once. The goal was a recall
            of {GOAL_RECALL}; it was not reached. The rules were chosen on other wallets, and the tool was not given the scam lists, because they are the answer key.
            The likely range for recall on MEW and Forta wallets is {percent(c.recallRange[0])} to {percent(c.recallRange[1])}. The ordinary wallets
            come from random blocks, chosen to resemble listed wallets in first year and activity. They leave out contracts and anything on a scam list.</p>
        </div>
        <div className="measures">
          <div>
            <p className="measure-rate"><span>Recall</span> <strong className="dots">{rate(c.recall)}</strong></p>
            <h3>Of {c.darklisted} wallets on the MEW and Forta lists, it flagged {c.caught}</h3>
            <Wallets label={`${c.caught} flagged, ${c.sentButMissed} sent money but were missed, ${c.neverSent} sent nothing we could read`} parts={[
              { n: c.caught, cls: "w-hit", text: "flagged" },
              { n: c.sentButMissed, cls: "w-miss", text: "sent money, missed" },
              { n: c.neverSent, cls: "w-none", text: "sent nothing we could read" },
            ]} />
            <p>On the ScamSniffer list it flagged only {c.sniffer.caught} of {c.sniffer.listed}. {c.sniffer.neverMoved} of those never moved anything of value, so
              there is no behaviour to judge.</p>
          </div>
          <div>
            <p className="measure-rate"><span>Precision</span> <strong className="dots">{rate(c.precision)}</strong></p>
            <h3>Of {c.flagged} wallets it flagged, {c.caught} were darklisted</h3>
            <Wallets label={`${c.caught} darklisted, ${c.falseAlarms} controls`} parts={[
              { n: c.caught, cls: "w-hit", text: "darklisted" },
              { n: c.falseAlarms, cls: "w-miss", text: "controls, counted as false alarms" },
            ]} />
            <p>Among everyday wallets scams are far rarer than in this test. If 1 wallet in 100 were a scam, only about {percent(c.rarePrecision)} of
              flags would be right. No single rule carries the result: without the most important one it would still
              have caught {c.caughtWithoutBestRule} of the {c.caught}.</p>
          </div>
        </div>
        <ResultsTable />
        <p className="ov-check">Check these numbers: <Outside href={PAPER_URL}>read the paper (PDF)</Outside> or{" "}
          <Outside href={REPO_URL}>the code and run files</Outside>.</p>
      </div>
    </section>
  );
}

// Limits no frontend file exports. Copied by hand for display only; each line names its source.
const PIPE = {
  addressHex: 40,        // backend/fetcher.py:57   ADDRESS_RE
  requestsPerSecond: 2.8, // backend/fetcher.py     DEFAULT_RATE_PER_SEC; the free tier allows 3
  attempts: 5,           // backend/fetcher.py:377  max_retries
  responseMb: 20,        // backend/fetcher.py:63   MAX_RESPONSE_BYTES
  tracesPerMinute: 10,   // backend/api.py:51       RATE_LIMIT
  tracesAtOnce: 2,       // backend/api.py:50       MAX_CONCURRENT_TRACES
};
const GOAL_RECALL = "50%";                 // set before the work began
const TESTS = { all: 425, security: 65 };  // pytest --collect-only; tests/test_security.py
const LIVE_REQUESTS = 29787;               // research/results/final_v4_result.json, sum of api_calls over wallets and versions
const REVIEW_FINDINGS = 13;                // SECURITY_AUDIT.md, F-01 to F-13
const PAPER_PAGES = 7;                     // paper/ChainTrace_Study.pdf

const times = (n, draw) => Array.from({ length: n }, (_, i) => draw(i));
const Box = ({ x, y, w = 8, h = w, c = "g-fill" }) => <rect className={c} x={x} y={y} width={w} height={h} />;
const Line = ({ d, c = "g-line" }) => <path className={c} d={d} />;
const Dot = ({ x, y, r = 5, c = "g-open" }) => <circle className={c} cx={x} cy={y} r={r} />;

// One drawing per stage on a 160 by 130 field, with the main line at y = 65. Counts in them are the real limits.
const DRAW = {
  // Two characters for 0x, then forty.
  address: () => <>
    <Box x={10} y={0} w={142} h={130} c="g-page" />
    {times(2, (i) => <Box key={i} x={17 + i * 13} y={22} c="g-open" />)}
    {times(PIPE.addressHex, (i) => <Box key={i} x={17 + (i % 10) * 13} y={42 + Math.floor(i / 10) * 15} c="g-lit" />)}
  </>,
  cache: () => <>
    <path className="g-panel" d="M30 20v90c0 8 22 14 50 14s50-6 50-14V20" />
    <path className="g-lit" d="M30 53c0 8 22 14 50 14s50-6 50-14v17c0 8-22 14-50 14s-50-6-50-14z" />
    <Line d="M30 87c0 8 22 14 50 14s50-6 50-14" />
    <Line d="M30 36c0 8 22 14 50 14s50-6 50-14" />
    <ellipse className="g-open" cx="80" cy="20" rx="50" ry="14" />
  </>,
  // A crowd on the left, one narrow gate, about three evenly spaced requests a second on the right.
  limiter: () => <>
    {times(35, (i) => <Box key={i} x={2 + (i % 5) * 10} y={32 + Math.floor(i / 5) * 10} w={6} />)}
    <Box x={62} y={4} w={12} h={52} c="g-panel" /><Box x={62} y={74} w={12} h={52} c="g-panel" />
    {times(Math.round(PIPE.requestsPerSecond), (i) => <Box key={i} x={84 + i * 26} y={60} w={10} c="g-lit" />)}
  </>,
  // Four kinds of question, four sheets.
  etherscan: () => times(4, (s) => (
    <g key={s} transform={`translate(${62 - s * 18} ${2 + s * 13})`}>
      <Box x={0} y={0} w={84} h={84} c={s === 3 ? "g-panel is-lit" : "g-panel"} />
      {s === 3 && times(6, (i) => <Line key={i} d={`M10 ${18 + i * 11}h${i % 2 ? 46 : 64}`} c="g-ink" />)}
    </g>
  )),
  validation: () => <>
    <Box x={0} y={0} w={152} h={130} c="g-page" />
    {times(8, (i) => <Box key={i} x={4} y={10 + i * 14} w={48} h={6} />)}
    {times(24, (i) => <Box key={i} x={66 + (i % 2) * 10} y={7 + Math.floor(i / 2) * 10} w={6} c="g-open" />)}
    {times(8, (i) => (i === 2 || i === 5
      ? <Line key={i} d={`M100 ${13 + i * 14}h14m-10 -4l8 8m0 -8l-8 8`} />
      : <Box key={i} x={100} y={10 + i * 14} w={48} h={6} c="g-lit" />))}
  </>,
  trace: () => {
    const [first, later] = RULES.fanoutByHop;
    const y1 = (i) => 5 + (i * 120) / (first - 1);
    const y2 = (i) => 26 + (i * 78) / (later - 1);
    return <>
      <Box x={0} y={0} w={160} h={130} c="g-page" />
      {times(first, (i) => <Line key={i} d={`M12 65L92 ${y1(i)}`} />)}
      {times(later, (i) => <Line key={i} d={`M92 65L148 ${y2(i)}`} c="g-ink" />)}
      <Line d="M12 65H92" c="g-ink" />
      {times(first, (i) => <Box key={i} x={90.5} y={y1(i) - 1.5} w={3} />)}
      {times(later, (i) => <Box key={i} x={146} y={y2(i) - 2.5} w={5} c="g-lit" />)}
      <Dot x={92} y={65} r={5} c="g-open is-lit" /><Dot x={12} y={65} r={10} c="g-lit" />
    </>;
  },
  graph: () => <>
    <Box x={14} y={0} w={132} h={130} c="g-page" />
    <Line d="M22 65C50 6 84 6 104 26M22 65C50 34 78 24 104 26M22 65C60 66 88 54 104 26" />
    <Line d="M22 65C46 96 74 112 98 108M104 26C122 50 120 84 98 108" />
    <Line d="M104 26C126 30 138 46 142 65M98 108C120 104 136 88 142 65" c="g-ink" />
    <Dot x={22} y={65} r={11} c="g-lit" /><Dot x={104} y={26} r={8} /><Dot x={98} y={108} r={8} />
    <Box x={134} y={57} w={16} c="g-open is-lit" />
  </>,
  // Fan-out, peeling chain, rapid exit, collect and sweep, split sweep, crowd collector, wallet profile, entity match.
  // Each is drawn on 76 by 60.
  rules: () => <>
    <Box x={14} y={0} w={132} h={130} c="g-page" />
    {[
      <>{times(RULES.fanoutMinRecipients, (i) => <g key={i}><Line d={`M13 30L61 ${10 + i * 13.5}`} c="g-ink" /><Dot x={61} y={10 + i * 13.5} r={3.5} /></g>)}
        <Dot x={13} y={30} r={5} c="g-lit" /></>,
      <><Line d="M10 19H64M28 19V45M47 19V45" c="g-ink" /><Dot x={10} y={19} c="g-lit" />
        <Dot x={28} y={19} r={4} /><Dot x={47} y={19} r={4} /><Dot x={64} y={19} r={4} /><Dot x={28} y={45} r={2.5} /><Dot x={47} y={45} r={2.5} /></>,
      <><Line d="M11 29H65" /><Box x={23} y={15} w={5} h={28} c="g-lit" /><Box x={33} y={15} w={5} h={28} c="g-lit" /></>,
      <>{times(RULES.sweepMinSenders, (i) => <g key={i}><Line d={`M13 ${12 + i * 18}L38 30`} c="g-ink" /><Dot x={13} y={12 + i * 18} r={3.5} /></g>)}
        <Line d="M38 30H64" c="g-ink" /><Box x={33} y={25} w={10} c="g-lit" /><Dot x={64} y={30} r={5} c="g-open is-lit" /></>,
      <>{times(3, (i) => <g key={i}><Line d={`M11 ${12 + i * 18}L36 30`} c="g-ink" /><Dot x={11} y={12 + i * 18} r={3.5} /></g>)}
        <Line d="M36 30L64 15M36 30L64 45" c="g-ink" /><Box x={31} y={25} w={10} c="g-lit" /><Dot x={64} y={15} r={5} c="g-open is-lit" /><Dot x={64} y={45} r={5} c="g-open is-lit" /></>,
      <>{times(RULES.crowdMinSenders, (i) => <Box key={i} x={8 + (i % 4) * 9} y={9 + Math.floor(i / 4) * 9} w={5} />)}<Line d="M44 30H57" c="g-ink" /><Box x={56} y={25} w={10} c="g-lit" /></>,
      <><Line d="M38 8V52" />{[[1, 24], [1, 17], [-1, 26], [-1, 22]].map(([side, w], i) => <Box key={i} x={side > 0 ? 38 : 38 - w} y={11 + i * 10} w={w} h={6} c={side > 0 ? "g-lit" : "g-fill"} />)}</>,
      <><Line d="M12 29H44" c="g-ink" /><Dot x={12} y={29} c="g-lit" /><Box x={40} y={18} w={22} c="g-open is-lit" /><Box x={46} y={24} w={10} c="g-lit" /></>,
    ].map((art, i) => (
      <g key={i} transform={`translate(${(i > 5 ? 38.5 : 17.5) + (i % 3) * 42} ${7 + Math.floor(i / 3) * 42}) scale(0.54)`}>
        <Box x={0} y={0} w={76} h={60} c="g-panel" />{art}
      </g>
    ))}
  </>,
  // One hundred points; the flagged part is lit.
  score: ({ threshold }) => <>
    <Box x={22} y={7} w={116} h={116} c="g-page" />
    {times(100, (i) => <Box key={i} x={26 + (i % 10) * 11} y={11 + Math.floor(i / 10) * 11} c={i < threshold ? "g-open" : "g-lit"} />)}
    <Line d={`M14 ${11 + threshold * 1.1 - 1.5}H146`} c="g-ink" />
  </>,
  report: () => <>
    <Box x={34} y={3} w={92} h={124} c="g-panel is-lit" />
    <Box x={46} y={15} w={40} h={10} c="g-lit" />
    {times(6, (i) => <g key={i}><Box x={46} y={36 + i * 14} w={28} h={8} c="g-mark" /><Line d={`M82 ${40 + i * 14}h${i % 2 ? 20 : 32}`} /></g>)}
  </>,
  // Ten a minute wait; two run at once.
  api: () => <>
    <Box x={24} y={8} w={112} h={114} c="g-panel" />
    {times(PIPE.tracesPerMinute, (i) => <Box key={i} x={36 + i * 9.1} y={20} w={5} h={16} />)}
    {times(PIPE.tracesAtOnce, (i) => <g key={i}><Line d={`M24 ${65 + i * 32}H136`} /><Box x={52 + i * 24} y={57 + i * 32} w={32} h={16} c="g-lit" /></g>)}
  </>,
  page: () => <>
    <Box x={4} y={10} w={152} h={110} c="g-panel is-lit" />
    <Line d="M4 26H156" /><Box x={12} y={15} w={6} c="g-lit" />
    <Box x={14} y={56} w={44} h={7} c="g-lit" /><Box x={14} y={68} w={34} h={7} c="g-lit" /><Box x={14} y={84} w={20} h={9} />
    {[0, 47, 80, 112, 145, 243, 271, 313].map((a) => <path key={a} className="g-lit" d="M-4 -18L0 -36L4 -18z" transform={`translate(110 73) rotate(${a})`} />)}
    <Dot x={110} y={73} r={19} c="g-disc" />
  </>,
};

function Stage({ id, name, threshold, children }) {
  const Drawing = DRAW[id];
  return (
    <li className="stage">
      <svg className="stage-art" viewBox="0 0 160 130" aria-hidden="true"><Drawing threshold={threshold} /></svg>
      <div className="stage-words"><h3>{name}</h3><p>{children}</p></div>
    </li>
  );
}

function Built({ threshold }) {
  const [first, later] = RULES.fanoutByHop;
  const file = (path) => `${REPO_URL}/blob/main/${path}`;
  const simulated = RESULT_COLUMNS.find((c) => c.key === "synth").sub.split(" ")[0];
  const work = [
    [TESTS.all, "automated tests", `${TESTS.security} of them are on security. They run without an Etherscan key.`, "Read the security tests", file("tests/test_security.py")],
    [REVIEW_FINDINGS, "security issues found in an internal review", "Each has a recorded fix, and the review lists what is still open. It was not a penetration test.", "Read the review", file("SECURITY_AUDIT.md")],
    [LIVE_REQUESTS.toLocaleString("en-US"), "Etherscan requests in the live test", `${COUNTS.traces.toLocaleString("en-US")} traces of real addresses, by the old and the new version.`, "Read the live results", file("research/FINAL_RESULT_V4.md")],
    [simulated, "simulated wallets in the synthetic benchmark", "Never mixed with the live test. One fixed seed, so every run gives the same results.", "Open the synthetic results", file("research/results/summary_stats.json"), true],
    [PAPER_PAGES, "pages in the paper", "The method, its limits and both evaluations.", "Read the paper (PDF)", PAPER_URL],
  ];
  return (
    <section className="page ov-section" aria-labelledby="built-h">
      <div className="ov-head">
        <h2 id="built-h" className="dots">What was built</h2>
        <p className="ov-lead">The whole path from one address to one report, with the limit that holds at each step.</p>
      </div>
      <div className="pipe">
        <div className="pipe-run pipe-read">
          <ol role="list">
            <Stage id="address" name="Address">It must be 0x and <strong>{PIPE.addressHex} hex characters</strong>, or nothing is requested.</Stage>
            <Stage id="cache" name="Cache">A page already in <strong>SQLite</strong> skips the next two steps.</Stage>
            <Stage id="limiter" name="Rate limiter">At most <strong>{PIPE.requestsPerSecond} requests a second</strong>, and {PIPE.attempts} attempts with growing pauses.</Stage>
            <Stage id="etherscan" name="Etherscan V2"><strong>Four questions</strong>: its transactions, its token transfers, ETH that contracts moved for the traced wallet, and whether a later address is a contract.</Stage>
            <Stage id="validation" name="Validation">A reply over <strong>{PIPE.responseMb} MB</strong> is refused. Malformed rows are skipped and counted.</Stage>
            <Stage id="trace" name="Breadth-first trace">Up to <strong>{first} recipients</strong>, then {later} from each. It follows at most {RULES.apiMaxNodes} addresses, for {RULES.timeBudgetS} seconds.</Stage>
          </ol>
          <div className="pipe-skip" aria-hidden="true"><span>already stored</span></div>
          <div className="pipe-loop" aria-hidden="true"><span>next address</span></div>
        </div>
        <div className="pipe-run pipe-judge">
          <ol role="list" start={7}>
            <Stage id="graph" name="Graph">Each transfer keeps its <strong>hash</strong>, time, amount, asset and hop.</Stage>
            <Stage id="rules" name={`${RULE_COUNT === 8 ? "Eight" : RULE_COUNT} rules`}>A finding that cites <strong>no transfer</strong> is dropped.</Stage>
            <Stage id="score" name="Score" threshold={threshold}>From 0 to 100. Each further finding <strong>adds less</strong>, and most repeats add nothing.</Stage>
            <Stage id="report" name="Report"><strong>One format</strong> for the command line, the API and the saved cases.</Stage>
            <Stage id="api" name="API">Checked before a trace starts: <strong>{PIPE.tracesPerMinute} a minute</strong> per client and {PIPE.tracesAtOnce} at once, on each server.</Stage>
            <Stage id="page" name="This page">Shows up to <strong>{UI_LIMITS.nodes} addresses</strong> and {UI_LIMITS.edges} transfers. The score uses every finding.</Stage>
          </ol>
        </div>
      </div>
      <h3 className="work-h">Evidence of the work</h3>
      <ul className="work">
        {work.map(([n, what, note, link, href, synthetic]) => (
          <li key={what} className={synthetic ? "is-synthetic" : undefined}>
            <p className="work-what"><strong className="dots">{n}</strong> <span>{what}</span></p>
            <p className="work-note">{note}</p>
            <p className="work-link"><Outside href={href}>{link}</Outside></p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Limits({ threshold }) {
  const rows = [
    ["Slow, plain transfers score 0", "If one payment comes in, waits, then moves on whole to an address nobody has listed, no rule fires."],
    ["Collecting money can be innocent", `A crowdfunding, a group trip or a shop’s first month also gathers ETH from several people and passes it on. That pattern alone reaches ${threshold}.`],
    ["Money that only arrives is hard to judge", `A wallet that sends nothing on is scored only if ${RULES.crowdMinSenders} or more people paid it close together. In the live test it caught ${COUNTS.receiveOnly.caught || "none"} of ${COUNTS.receiveOnly.n} listed wallets that only received.`],
    ["The rules can be dodged", "They are public. A new address for each victim, or a history padded with cheap payments and app calls, can keep a scam wallet below the line."],
    ["It cannot say whose money it was", "An address on the trail can hold other people’s money too. A payment from it to a mixer may not be the stolen money."],
    ["A flag is not an accusation", "It can fall on a victim’s own wallet. It describes where money went, not who is guilty."],
    ["Exchanges are not named", `The list that ships with ChainTrace has no exchange addresses. If you add one, a deposit there scores ${hitAlone("medium")} on its own, still below ${threshold}.`],
    [`One listed address can decide a case`, `A single transfer to a known mixer or darklisted address scores ${hitAlone("critical")}, right on the line at ${threshold}. One wrong label is enough for a wrong flag.`],
    ["Some ETH moves are not read", "Etherscan lists ETH sent by a contract separately, as internal transactions. ChainTrace reads those for the traced wallet only, so later addresses can have money in or out that it misses."],
    ["It reads Ethereum mainnet only", "A bridge to another chain ends the trail."],
    ["The darklists are a separate download", "Without them, only the mixers and bridges on the shipped list can be matched and scored."],
  ];
  return (
    <section className="limits-band" aria-labelledby="limits-h">
      <div className="page">
      <h2 id="limits-h" className="dots">What it cannot tell you</h2>
      <dl className="limits">
        {rows.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}
      </dl>
      </div>
    </section>
  );
}

function Compare() {
  const rows = [
    ["Can you read why a wallet was flagged?", `Yes. All ${RULE_COUNT} rules, the weights and the code are public.`,
      "Only if the maker publishes its method. Otherwise you take the flag on trust."],
    ["How many labelled addresses?", "Few: contracts of three mixers and privacy tools, two bridges and some DEX routers, plus public darklists if you download them.",
      "Usually far more. To learn which exchange holds the money, start there."],
    ["Can someone else get the same score?", "Yes, from the same transfers with the same address lists and the same version of the code.",
      "Only if they can use the same tool."],
  ];
  return (
    <section className="page ov-section" aria-labelledby="compare-h">
      <h2 id="compare-h" className="dots">Next to closed tools</h2>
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

function Maker() {
  const links = [["GitHub", GITHUB_URL, true], ["LinkedIn", LINKEDIN_URL, true], ["Source code", REPO_URL], ["Paper (PDF)", PAPER_URL]];
  return (
    <section className="page ov-section ov-split maker" aria-labelledby="maker-h">
      <h2 id="maker-h" className="dots">About the maker</h2>
      <div>
        <p className="maker-name">Mudassar Hussain</p>
        <p className="ov-lead">BS Cybersecurity student at <span className="maker-school">PAF-IAST</span>, Pakistan.</p>
        <dl className="maker-who">
          <div><dt>What the maker did</dt><dd>Chose the problem and the scope, set the requirements, reviewed and merged every pull request, and is responsible
            for the paper’s claims.</dd></div>
          <div><dt>What Claude Code did</dt><dd>Claude Code, Anthropic’s coding agent, gave substantial help: most of the implementation, the tests, the security review write-up and the paper draft.</dd></div>
        </dl>
        <ul className="maker-links">
          {links.map(([label, href, main]) => (
            <li key={label}><a className={main ? "btn btn-main" : "btn"} href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer"
              aria-label={`${label} (opens in a new tab)`}>{label}</a></li>
          ))}
        </ul>
      </div>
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
          <p className="ov-lead">ChainTrace reads a wallet’s transfers, follows the money out for up to {form.hopChoices.length} hops, checks it
            against {RULE_COUNT} written rules, and cites the transaction behind every flag.</p>
        </div>
        <div className="trace-side">
          <TraceForm {...form} hint="Paste the address the money was sent to. A hop is one payment onward.">
            <button type="button" className="text-btn trace-open" aria-disabled={form.busy || undefined} onClick={() => onSample(realCase.id)}>Open a real case</button>
          </TraceForm>
          <dl className="trace-cases">
            {groups.map(([label, list]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <ul>{list.map((c) => (
                    <li key={c.id}><button type="button" className="text-btn" aria-disabled={form.busy || undefined} onClick={() => onSample(c.id)}>{c.name}</button><span>{c.about}</span></li>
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
          onOpen={(i) => onSample(realCase.id, i)}>
          <button type="button" className="text-btn" aria-expanded={exact} onClick={() => setExact(!exact)}>{exact ? "Hide the exact path" : "Show the exact path"}</button>
        </Eclipse>
        {report.case?.attribution && <p className="case-label">The traced wallet is on a public darklist. That label is the list’s, not a ChainTrace finding.</p>}
        {exact && (
        <EvidencePath path={path} report={report} selected={selected} onSelect={setSelected}
          title={`One wallet’s money, ${days.length === 1 ? days[0] : `${days[0]} to ${days[days.length - 1]}`}`}
          aside={`${name ?? "Real case"}, cached copy`}
          note={<>
            {said && <>Marked: {said.rule.toLowerCase()} by <code>{short(said.address, 4)}</code>. {said.summary}. </>}
          </>} />
        )}
      </section>
      {proven !== null && <Proof report={report} index={proven} onView={onView} />}
      <Results />
      <Built threshold={COUNTS?.threshold ?? thresholdFor(report.case)} />
      <Limits threshold={COUNTS?.threshold ?? thresholdFor(report.case)} />
      <Compare />
      <Maker />
    </>
  );
}
