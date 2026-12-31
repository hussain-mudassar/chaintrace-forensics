import { useMemo, useRef, useState } from "react";
import TraceForm from "./TraceForm.jsx";
import Hero from "./Hero.jsx";
import Eclipse from "./Eclipse.jsx";
import EvidencePath from "./EvidencePath.jsx";
import { Count, Spring, tilt } from "./motion.jsx";
import { buildPath, describeFinding, quickestExit, verdict } from "./evidence.js";
import { fmtDay, short } from "./format.js";
import { safeHttpUrl } from "./sanitize.js";
import { RULES, RULE_NAMES } from "./rules.js";
import { COUNTS, GAINS, thresholdFor } from "./stats.js";
import { GITHUB_URL, LINKEDIN_URL, PAPER_URL, REPO_URL } from "./links.js";

const RULE_COUNT = Object.keys(RULE_NAMES).length;
const num = (n) => n.toLocaleString("en-US");
const percent = (x) => `${Math.round(x * 100)}%`;
const file = (path) => `${REPO_URL}/blob/main/${path}`;

// Facts that no frontend file exports. Copied by hand for display only; each line names its source.
const TESTS = { all: 425, security: 65 }; // pytest --collect-only; tests/test_security.py
const LIVE_REQUESTS = 29787;              // research/results/final_v4_result.json, sum of api_calls over wallets and versions
const PAPER_PAGES = 7;                    // paper/ChainTrace_Study.pdf

function Outside({ href, className, children }) {
  const url = safeHttpUrl(href);
  return url ? <a className={className} href={url} target="_blank" rel="noopener noreferrer">{children}<span className="sr-only"> (opens in a new tab)</span></a> : children;
}

const Arrow = () => <svg className="arrow" width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 11L11 3M5 3h6v6" /></svg>;
const Icon = ({ children }) => <span className="tile-icon" aria-hidden="true"><svg viewBox="0 0 32 32">{children}</svg></span>;
const Head = ({ id, kicker, title, children }) => (
  <div className="ov-head">
    <div><p className="kicker">{kicker}</p><Spring id={id}>{title}</Spring></div>
    {children && <p>{children}</p>}
  </div>
);

function Trace({ form, cases, onSample }) {
  const groups = [["Real wallets, saved copies", cases.filter((c) => c.real)], ["Synthetic, not on chain", cases.filter((c) => !c.real)]];
  return (
    <section className="ov-section is-white trace" id="trace" tabIndex={-1} aria-labelledby="trace-h">
      <div className="page trace-grid">
        <div className="trace-words">
          <p className="kicker">Start here</p>
          <Spring id="trace-h">Trace a wallet</Spring>
          <p className="ov-lead">ChainTrace reads the wallet’s transfers, follows the money out for up to {form.hopChoices.length} hops and checks it
            against {RULE_COUNT} written rules. No account needed.</p>
        </div>
        <div className="trace-card">
          <TraceForm {...form} hint="Paste the address the money was sent to. A hop is one payment onward." />
        </div>
        <dl className="trace-cases">
          {groups.map(([label, list]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>
                <ul>{list.map((c) => (
                  <li key={c.id}><button type="button" className="case-chip" aria-disabled={form.busy || undefined} onClick={() => onSample(c.id)}><strong>{c.name}</strong><span>{c.about.split(", ").map((t, i) => <span key={t}>{i > 0 && <span className="sr-only">, </span>}{t}</span>)}</span></button></li>
                ))}</ul>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

function WhatItDoes({ report, name, hops, onOpen, busy }) {
  const index = quickestExit(report);
  const said = index === null ? null : describeFinding(report.findings[index], report);
  const facts = [
    [hops, "hops followed on this site"],
    [RULES.apiMaxNodes, "addresses in one trace, at most"],
    [RULES.timeBudgetS, "seconds of reading, at most"],
  ];
  return (
    <section className="ov-section" aria-labelledby="what-h">
      <div className="page what">
        <div>
          <p className="kicker">What it does</p>
          <Spring id="what-h">One address in. The whole trail out.</Spring>
          <p className="ov-lead">Stolen money rarely stays where it lands. ChainTrace follows each payment onward, spots the patterns
            used to move it out of sight, and hands you a report where every claim links to a transaction you can check yourself.</p>
          <dl className="statline">
            {facts.map(([n, label]) => <div key={label}><dt>{label}</dt><dd className="display"><Count to={n} /></dd></div>)}
          </dl>
        </div>
        <div className="what-visual">
          <img src="/hero/links.webp" width="1200" height="900" loading="lazy" decoding="async" alt="" />
          {said && (
            <div className="float-note">
              <p><strong>{said.rule}</strong> found in {name.toLowerCase()}</p>
              <p><code>{short(said.address, 4)}</code> {said.summary}</p>
              <button type="button" className="text-btn" aria-disabled={busy || undefined} onClick={() => onOpen(index)}>Open this finding</button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

const minutes = (s) => `${s / 60} minutes`;
// One plain sentence per rule. The numbers come from rules.js, and Methodology has the full conditions.
const CARDS = [
  ["FANOUT", `One address suddenly pays ${RULES.fanoutMinRecipients} or more others within ${minutes(RULES.fanoutWindowS)}.`,
    <><circle cx="7" cy="16" r="3" /><path d="M10 15L23 6M10 16h13M10 17l13 9" /><circle cx="25" cy="5.500" r="2" /><circle cx="25" cy="16" r="2" /><circle cx="25" cy="26.500" r="2" /></>],
  ["PEELING_CHAIN", "Money hops through fresh addresses while a slice is split off each time.",
    <><path d="M4 9h24M12 9v13M21 9v9" /><circle cx="12" cy="24" r="2" /><circle cx="21" cy="20" r="2" /><path d="M25 6l3 3-3 3" /></>],
  ["RAPID_EXIT", `An address that was just paid sends most of it on within ${minutes(RULES.rapidWindowS)}.`,
    <><circle cx="14" cy="17" r="10" /><path d="M14 11v6l4 3M22 5h6v6M28 5l-6 6" /></>],
  ["COLLECT_SWEEP", "Many people pay in, and nearly everything leaves to one address.",
    <><path d="M4 6l10 9M4 16h9M4 26l10-9" /><rect x="13" y="12.500" width="7" height="7" rx="2" /><path d="M20 16h8M25 13l3 3-3 3" /></>],
  ["SPLIT_SWEEP", "Many people pay in, and nearly everything leaves to a few addresses.",
    <><path d="M3 8l9 7M3 24l9-7" /><rect x="12" y="12.500" width="7" height="7" rx="2" /><path d="M19 15l9-7M19 17l9 7M24 7.500l4 .5-1 4M27 20l1 4-4 .5" /></>],
  ["CROWD_COLLECTOR", `${RULES.crowdMinSenders} or more strangers pay the wallet, most of them once, and little leaves.`,
    <><circle cx="16" cy="19" r="6" /><circle cx="6" cy="8" r="2" /><circle cx="16" cy="5" r="2" /><circle cx="26" cy="8" r="2" /><path d="M7.500 9.500L11.500 14M16 7.500V11M24.500 9.500L20.500 14M4 28h24" /></>],
  ["WALLET_PROFILE", "Six facts about the wallet’s own history add up to a warning.",
    <><rect x="5" y="4" width="22" height="24" rx="4" /><path d="M10 11h5M10 16h9M10 21h12" /><circle cx="21" cy="11" r="2" /></>],
  ["ENTITY_MATCH", "Money reaches an address already on a list of mixers, bridges or scam wallets.",
    <><path d="M16 4l10 4v7c0 7-4.500 11-10 13-5.500-2-10-6-10-13V8z" /><path d="M11.500 16l3.200 3.200 6-6.400" /></>],
];

function Rules({ onRule }) {
  return (
    <section className="ov-section is-mist" aria-labelledby="rules-h">
      <div className="page">
        <Head id="rules-h" kicker="The eight rules" title="Eight patterns. All in plain sight.">Each rule is written down with its exact limits. If a finding can’t cite a transfer, it is dropped.</Head>
        <ul className="cards rules-grid">
          {CARDS.map(([id, text, art]) => (
            <li key={id} className="card is-tilting" {...tilt}>
              <Icon>{art}</Icon>
              <h3>{RULE_NAMES[id]}</h3>
              <p>{text}</p>
              <button type="button" className="card-link" aria-label={`${RULE_NAMES[id]}: how it works`} onClick={() => onRule(id)}>How it works <Arrow /></button>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function RealCase({ report, name, busy, onOpen }) {
  const [exact, setExact] = useState(false);
  const [selected, setSelected] = useState(() => quickestExit(report));
  const path = useMemo(() => buildPath(report, { finding: selected }), [report, selected]);
  const finding = selected === null ? null : report.findings[selected];
  const said = finding && describeFinding(finding, report);
  const days = [...new Set(report.timeline.map((e) => fmtDay(e.timestamp)))];
  return (
    <section className="ov-section dark case" aria-labelledby="case-h">
      <div className="page">
        <Head id="case-h" kicker="A real case" title="Watch the money leave">Every ray is a real payment out of one wallet, and the payment that followed it. Select one to read it.</Head>
        <Eclipse report={report} name={name} selected={selected} onSelect={setSelected} busy={busy} onOpen={onOpen}>
          <button type="button" className="text-btn" aria-expanded={exact} onClick={() => setExact(!exact)}>{exact ? "Hide the exact path" : "Show the exact path"}</button>
        </Eclipse>
        {report.case?.attribution && <p className="case-label">The traced wallet is on a public darklist. That label is the list’s, not a ChainTrace finding.</p>}
        {exact && (
          <EvidencePath path={path} report={report} selected={selected} onSelect={setSelected}
            title={`One wallet’s money, ${days.length === 1 ? days[0] : `${days[0]} to ${days[days.length - 1]}`}`}
            aside={`${name}, cached copy`}
            note={said && <>Marked: {said.rule.toLowerCase()} by <code>{short(said.address, 4)}</code>. {said.summary}.</>} />
        )}
      </div>
    </section>
  );
}

function Trust() {
  const points = [
    ["Every finding cites a transaction", "Open any hash on Etherscan and check it yourself. A finding without a transfer never reaches the report."],
    ["All the rules are public", "The conditions, the limits and the weights are on the Methodology page, and in the code."],
    ["The same data gives the same score", "No randomness and no hidden model. Run it again on the same transfers and you get the same report."],
    ["Hardened and tested", `${TESTS.all} automated tests, ${TESTS.security} of them on security: spoofed tokens, malformed replies, leaked keys and more.`],
  ];
  return (
    <section className="ov-section navy dark" aria-labelledby="trust-h">
      <div className="page trust">
        <div>
          <p className="kicker">Why you can trust it</p>
          <Spring id="trust-h">Evidence comes first</Spring>
          <p className="ov-lead">A score is only worth something when you can see where it came from. ChainTrace shows its work, line by line.</p>
          <p><Outside className="btn" href={file("SECURITY_AUDIT.md")}>Read the security review <Arrow /></Outside></p>
        </div>
        <ol className="trust-points">
          {points.map(([t, d], i) => (
            <li key={t}><b aria-hidden="true">0{i + 1}</b><div><h3>{t}</h3><p>{d}</p></div></li>
          ))}
        </ol>
      </div>
    </section>
  );
}

// Both bars are drawn on the whole test, so their length is the share that was caught.
function Bars({ of, now, before }) {
  return (
    <div className="bars">
      {[["Now", now, "is-now"], ["Before", before, ""]].map(([label, n, cls]) => (
        <p key={label}><span>{label}</span>
          <svg width="100%" height="14" aria-hidden="true"><rect className="bar-track" width="100%" height="14" rx="7" /><rect className={`bar-fill ${cls}`} width={`${(100 * n) / of}%`} height="14" rx="7" /></svg>
          <strong>{n} <span className="sr-only">of {of}</span></strong></p>
      ))}
    </div>
  );
}

function Results({ onFull }) {
  const { listed, sniffer, right, passed } = GAINS;
  const facts = [[num(COUNTS.wallets), "real wallets"], [num(COUNTS.traces), "traces"], [num(LIVE_REQUESTS), "Etherscan requests"]];
  return (
    <section className="ov-section" id="results" tabIndex={-1} aria-labelledby="results-h">
      <div className="page">
        <Head id="results-h" kicker="Results" title={`Tested on ${num(COUNTS.wallets)} real wallets`}>They were locked away before the rules were tuned. The tool was given no scam list, and each wallet was scored once.</Head>
        <div className="scores">
          <article className="score-card is-lead">
            <p className="score-big display"><Count to={Math.round(listed.more * 100)} suffix="%" /></p>
            <h3>more wallets caught on the MEW and Forta lists</h3>
            <p>{listed.now} of {listed.of} listed wallets caught, up from {listed.before} with the previous version.</p>
            <Bars {...listed} />
          </article>
          <article className="score-card">
            <p className="score-big display"><Count to={sniffer.times} digits={1} suffix="×" /></p>
            <h3>as many caught on the ScamSniffer list</h3>
            <p>{sniffer.now} of {sniffer.of} listed wallets caught, up from {sniffer.before} with the previous version.</p>
            <Bars {...sniffer} />
          </article>
          <article className="score-card">
            <p className="score-big display"><Count to={Math.round(right.rate * 100)} suffix="%" /></p>
            <h3>of flags were listed wallets</h3>
            <p>{right.k} of {right.of} flags in the MEW and Forta test landed on a wallet from those lists.</p>
          </article>
          <article className="score-card">
            <p className="score-big display"><Count to={Math.round(passed.rate * 1000) / 10} digits={1} suffix="%" /></p>
            <h3>of ordinary wallets passed</h3>
            <p>{passed.k} of {passed.of} ordinary wallets came through without a flag.</p>
          </article>
        </div>
        <ul className="run-facts">{facts.map(([n, what]) => <li key={what}><strong>{n}</strong> {what}</li>)}</ul>
        <div className="results-foot">
          <p>A flag is a lead to investigate, with the transactions to check it.</p>
          <button type="button" className="btn" onClick={onFull}>Full results and scope <Arrow /></button>
        </div>
      </div>
    </section>
  );
}

function Cases({ cases, busy, onSample }) {
  return (
    <section className="ov-section is-white" aria-labelledby="cases-h">
      <div className="page">
        <Head id="cases-h" kicker="Three real cases" title="See it on real wallets">Three wallets from public scam lists, traced and saved. Each opens with its full evidence.</Head>
        <ul className="cards cases-grid">
          {cases.map(({ id, name, data }) => {
            const line = thresholdFor(data.case);
            const v = verdict(data, line);
            return (
              <li key={id} className="card case-card is-tilting" {...tilt}>
                <p className="case-score"><strong className="display">{data.risk_score}</strong> <span>of 100<br />flagged from {line}</span></p>
                <h3>{name}</h3>
                <p className="case-addr"><code>{short(data.root, 6)}</code></p>
                <p>{v.headline}</p>
                <button type="button" className="card-link" aria-label={`Open ${name.toLowerCase()}`} aria-disabled={busy || undefined} onClick={() => onSample(id)}>Open the case <Arrow /></button>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}

function Built() {
  const [first, later] = RULES.fanoutByHop;
  const steps = [
    ["Address", "Checked before anything is requested: 0x and 40 hex characters.", <><rect x="4" y="9" width="24" height="14" rx="4" /><path d="M9 16h.01M13 16h10" /></>],
    ["Read", "Etherscan answers, at a polite rate, and every reply is checked and cached.", <><ellipse cx="16" cy="8" rx="10" ry="4" /><path d="M6 8v16c0 2.200 4.500 4 10 4s10-1.800 10-4V8M6 16c0 2.200 4.500 4 10 4s10-1.800 10-4" /></>],
    ["Trace", `Up to ${first} recipients are followed, then ${later} from each of them.`, <><circle cx="6" cy="16" r="3" /><path d="M9 15l8-7M9 17l8 7M20 7h6M20 25h6" /><circle cx="18.500" cy="7" r="2" /><circle cx="18.500" cy="25" r="2" /></>],
    ["Rules", `${RULE_COUNT} rules read the graph. Each finding keeps its transactions.`, <><path d="M12 8h15M12 16h15M12 24h15M4 8l2 2 3-4M4 16l2 2 3-4M4 24l2 2 3-4" /></>],
    ["Score", "Findings combine into one number from 0 to 100.", <><path d="M5 22a11 11 0 1 1 22 0M16 22l5-7" /><circle cx="16" cy="22" r="2" /></>],
    ["Report", "One case file for this page, the API and the command line.", <><path d="M8 4h11l6 6v18H8zM19 4v6h6M12 16h9M12 21h9" /></>],
  ];
  const work = [
    [`${TESTS.all} automated tests`, "Read the security tests", file("tests/test_security.py")],
    [`${num(LIVE_REQUESTS)} requests in the live test`, "Read the live results", file("research/FINAL_RESULT_V4.md")],
    [`${PAPER_PAGES}-page research paper`, "Read the paper (PDF)", PAPER_URL],
  ];
  return (
    <section className="ov-section is-mist" aria-labelledby="built-h">
      <div className="page">
        <Head id="built-h" kicker="How it was built" title="From one address to one report">Six steps, with firm limits on what is read, so a trace always ends.</Head>
        <ol className="steps">
          {steps.map(([t, d, art], i) => <li key={t}><Icon>{art}</Icon><h3><span className="sr-only">Step {i + 1}: </span>{t}</h3><p>{d}</p></li>)}
        </ol>
        <ul className="work">
          {work.map(([what, link, href]) => <li key={what}><strong>{what}</strong><Outside href={href}>{link}</Outside></li>)}
        </ul>
      </div>
    </section>
  );
}

function Maker() {
  const links = [["GitHub", GITHUB_URL, true], ["LinkedIn", LINKEDIN_URL, true], ["Source code", REPO_URL], ["Paper (PDF)", PAPER_URL]];
  return (
    <section className="ov-section is-white" aria-labelledby="maker-h">
      <div className="page maker">
      <div>
        <p className="kicker">About the maker</p>
        <Spring id="maker-h">Mudassar Hussain</Spring>
        <p className="ov-lead">BS Cybersecurity student at <span className="maker-school">PAF-IAST</span>, Pakistan.</p>
        <ul className="maker-links">
          {links.map(([label, href, main]) => (
            <li key={label}><a className={main ? "btn btn-dark" : "btn"} href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer"
              aria-label={`${label} (opens in a new tab)`}>{label}</a></li>
          ))}
        </ul>
      </div>
        <dl className="maker-who">
          <div><dt>What the maker did</dt><dd>Chose the problem and the scope, set the requirements, reviewed and merged every pull request, and is responsible
            for the paper’s claims.</dd></div>
          <div><dt>What Claude Code did</dt><dd>Claude Code, Anthropic’s coding agent, gave substantial help: most of the implementation, the tests, the security review write-up and the paper draft.</dd></div>
        </dl>
      </div>
    </section>
  );
}

function Closing({ onTrace }) {
  return (
    <section className="cta dark" aria-labelledby="cta-h">
      <picture aria-hidden="true">
        <source media="(max-width: 767px)" srcSet="/hero/blockchain-phone.webp" />
        <img src="/hero/blockchain-1280.webp" width="1280" height="732" loading="lazy" decoding="async" alt="" />
      </picture>
      <div className="page">
        <p className="kicker">Ready when you are</p>
        <Spring id="cta-h">Have an address? Follow it.</Spring>
        <p>Paste the wallet the money went to. You get a report you can check, transaction by transaction.</p>
        <button type="button" className="btn btn-main btn-big" onClick={onTrace}>Trace a wallet</button>
      </div>
    </section>
  );
}

export default function Landing({ form, cases, realCase, onSample, onView, onTrace }) {
  const report = realCase.data;
  const hashes = useMemo(() => [...new Set(report.findings.flatMap((f) => f.evidence.map((e) => e.tx_hash)))], [report]);
  const name = cases.find((c) => c.id === realCase.id)?.name ?? "Real case";
  const facts = [[RULE_COUNT, "public rules"], [COUNTS.wallets, "real wallets tested"], [TESTS.all, "automated tests"]];
  const openFinding = (i) => onSample(realCase.id, i);
  return (
    <>
      <Hero hashes={hashes} facts={facts} busy={form.busy} onTrace={onTrace} onOpenReal={() => onSample(realCase.id)} />
      <Trace form={form} cases={cases} onSample={onSample} />
      <WhatItDoes report={report} name={name} hops={form.hopChoices.length} busy={form.busy} onOpen={openFinding} />
      <Rules onRule={(id) => onView("methodology", `rule-${id}`)} />
      <RealCase report={report} name={name} busy={form.busy} onOpen={openFinding} />
      <Trust />
      <Results onFull={() => onView("methodology", "full-results")} />
      <Cases cases={cases.filter((c) => c.real)} busy={form.busy} onSample={onSample} />
      <Built />
      <Maker />
      <Closing onTrace={onTrace} />
    </>
  );
}
