import { Fragment, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import EvidencePath from "./EvidencePath.jsx";
import ResultsTable from "./ResultsTable.jsx";
import { BUNDLED_SAMPLES } from "./api.js";
import { buildPath, describeFinding, quickestExit } from "./evidence.js";
import { humanDuration } from "./format.js";
import { combineScore, countedFindings, pointsAlone, PROFILE_POINTS, RULE_NAMES, RULES, WEIGHTS } from "./rules.js";
import { COUNTS, thresholdFor } from "./stats.js";
import { safeHttpUrl } from "./sanitize.js";
import { PAPER_URL, REPO_URL } from "./links.js";

// Every threshold, weight and point value on this page comes from rules.js, stats.js or a saved case.
const REAL = "real_2_008f3db1";
const CASE_NAMES = {
  [REAL]: ["Real case 2, cached", "real case 2"],
  real_1_0059b14e: ["Real case 1, cached", "real case 1"],
  real_3_00e01a64: ["Real case 3, cached", "real case 3"],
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
const COLLECTING = alone("critical", R.collectConfidence);
const listedExact = (100 * WEIGHTS.critical * ENTITY).toFixed(1);

// ---- Drawings of the rules ---------------------------------------------------------------------------
// Laid out in real pixels at the width they get, so text never scales. The shape of each drawing is made up;
// every number in it, and every line that stands for a limit, is computed from rules.js.
function Drawing({ draw, label, children }) {
  const box = useRef(null);
  const uid = useId().replace(/:/g, "");
  const [W, setW] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    const measure = () => setW(Math.floor(el.clientWidth));
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);
  const plan = W ? draw(W, `url(#${uid})`) : null;
  return (
    <figure className="dg">
      <div ref={box} className="dg-box">
        {plan && (
          <svg width={W} height={plan.H} viewBox={`0 0 ${W} ${plan.H}`} role="img" aria-label={label}>
            <defs>
              <pattern id={uid} width="6" height="6" patternUnits="userSpaceOnUse">
                <rect className="dg-dot" width="2" height="2" /><rect className="dg-dot" x="3" y="3" width="2" height="2" />
              </pattern>
            </defs>
            {plan.body}
          </svg>
        )}
      </div>
      <figcaption>{children}</figcaption>
    </figure>
  );
}

// A label: an optional large number, then words.
const T = ({ x, y, n, end, mid, cls = "", children }) => (
  <text x={x} y={y} textAnchor={end ? "end" : mid ? "middle" : "start"} className={cls}>
    {n !== undefined && <tspan className="dg-num">{n}</tspan>}{children && <tspan dx={n !== undefined ? 7 : 0}>{children}</tspan>}
  </text>
);
const Dot = ({ x, y, on, r = 6 }) => <circle className={`dg-node${on ? " is-on" : ""}`} cx={x} cy={y} r={r} />;
const Path = ({ d, cls = "" }) => <path className={`dg-line ${cls}`} d={d} />;
const share = (x) => Math.round(x * 100);
const peelRange = `${share(R.peelMinRatio)}–${share(R.peelMaxRatio)}%`;

function drawFanout(W, dots) {
  const wide = W >= 560;
  const u = wide ? 34 : 29;
  const top = 48;
  const base = top + u * (R.fanoutHighAt + 0.5);
  const y = (n) => base - n * u;
  const past = Array.from({ length: R.fanoutMinHistory }, (_, i) => (i % 2 ? 1 : 2)); // an example history; its middle value is 2
  const usual = [...past].sort((a, b) => a - b)[Math.floor(past.length / 2)];
  const [pw, gap] = wide ? [56, 20] : [28, 9];
  const px = (i) => 34 + i * (pw + gap);
  const x0 = wide ? Math.max(300, W * 0.4) : 160;
  const x1 = W - 1;
  const step = (x1 - x0) / R.fanoutHighAt;
  const level = (n) => <Path cls="is-limit" d={`M0 ${y(n)}H${x1}`} />;
  return { H: base + 34, body: (
    <>
      <rect x={x0} y={top} width={x1 - x0} height={y(Math.max(R.fanoutMinRecipients, R.fanoutBaselineRatio * usual)) - top} fill={dots} />
      <Path d={`M${x0} ${base}V${top}M${x1} ${base}V${top}`} />
      <Path d={`M${x0} ${top + 8}V${top}H${x1}V${top + 8}`} cls="is-on" />
      <T x={x0} y={top - 14} n={humanDuration(R.fanoutWindowS)}>{wide ? (x1 - x0 > 320 ? "window, from its first payment" : "from its first payment") : null}</T>
      {level(R.fanoutMinRecipients)}{level(R.fanoutBaselineRatio * usual)}{level(R.fanoutHighAt)}
      <Path d={`M0 ${y(usual)}H${x1}`} cls="is-usual" />
      <T x={0} y={y(R.fanoutHighAt) - 9} n={`${R.fanoutHighAt}+`} cls="dg-high">High</T>
      <T x={0} y={y(R.fanoutBaselineRatio * usual) - 9} n={`${R.fanoutBaselineRatio}×`}>{wide ? "its usual, at least" : "its usual"}</T>
      <T x={0} y={y(R.fanoutMinRecipients) - 9} n={`${R.fanoutMinRecipients}+`}>recipients</T>
      <T x={0} y={y(usual) - 12}>Its usual</T>
      <Path d={`M8 ${base}H${x1}`} />
      {past.map((n, i) => (
        <g key={i}>
          <Path d={`M${px(i)} ${base + 5}V${base - 5}M${px(i) + pw} ${base + 5}V${base - 5}`} />
          {Array.from({ length: n }, (_, k) => {
            const x = px(i) + (pw * (k + 1)) / (n + 1);
            return <g key={k}><Path d={`M${x} ${base}V${y(k + 1)}`} /><Dot x={x} y={y(k + 1)} r={wide ? 6 : 5} /></g>;
          })}
        </g>
      ))}
      {Array.from({ length: R.fanoutHighAt }, (_, k) => {
        const x = k ? x0 + step * (k + 0.5) + (k % 3 - 1) * step * 0.16 : x0; // payments are not evenly spaced
        return <g key={k}><Path d={`M${x} ${base}V${y(k + 1)}`} cls="is-on" /><Dot x={x} y={y(k + 1)} on r={wide ? 6.5 : 5} /></g>;
      })}
      <Dot x={8} y={base} on r={7} />
      <T x={0} y={base + 26}>Sender</T>
      <T x={wide ? 62 : 52} y={base + 26}>{wide ? "Its other active windows" : "Other windows"}</T>
      <T x={x0} y={base + 26} cls="dg-ink">The burst</T>
    </>
  ) };
}

function drawPeel(W) {
  const wide = W >= 560;
  const kept = (R.peelMinRatio + R.peelMaxRatio) / 2;
  const n = R.peelHighAt;
  const steps = Array.from({ length: n }, (_, i) => i);
  if (wide) {
    const [first, top, tall] = [W * 0.15, 34, 112];
    const L = (W - first - 48) / n;
    const x = (i) => first + i * L;
    const h = (i) => tall * kept ** i;
    const low = top + tall + 46;
    const bar = (i, y) => <Path cls="is-on" d={`M${x(0)} ${y - 7}V${y}H${x(i)}V${y - 7}`} />;
    return { H: low + 130, body: (
      <>
        <rect className="dg-band" x="0" y={top} width={first} height={tall} />
        <Path cls="is-on" d={`M0 ${top}H${x(n)}M0 ${top + tall}H${first}`} />
        <T x={12} y={top + tall / 2 - 4} cls="dg-ink">What it</T><T x={12} y={top + tall / 2 + 14} cls="dg-ink">received</T>
        {steps.map((i) => {
          const cut = h(i) - h(i + 1);
          return (
            <g key={i}>
              <rect className="dg-band" x={x(i)} y={top} width={L} height={h(i + 1)} />
              <rect className="dg-slice" x={x(i)} y={top + h(i + 1)} width={cut} height={low - top - h(i + 1)} />
              <Path cls="is-on" d={`M${x(i) + cut} ${top + h(i + 1)}H${x(i + 1)}M${x(i) + cut} ${top + h(i + 1)}V${low}M${x(i)} ${top + h(i)}V${low}`} />
              <T x={x(i) + 24} y={top + h(i + 1) / 2 + 3} n={peelRange} />
              <T x={x(i) + 24} y={top + h(i + 1) / 2 + 22} cls="dg-ink">goes on</T>
              <Dot x={x(i) + cut / 2} y={low + 6} on />
              <T x={x(i) + cut / 2 + 14} y={low + 11}>{L > 170 ? "a slice to someone else" : "someone else"}</T>
            </g>
          );
        })}
        {[...steps, n].map((i) => (
          <g key={i}>
            <Path cls="is-on" d={`M${x(i)} ${top}V${top + h(i)}`} /><Dot x={x(i)} y={top + h(i) / 2} on r={7} />
            <T x={x(i)} y={top - 14} mid={i < n} end={i === n}>{i ? "Fresh address" : "Any address"}</T>
          </g>
        ))}
        {bar(R.peelMinSteps, low + 62)}{bar(n, low + 108)}
        <T x={x(0)} y={low + 50} cls="dg-medium" n={R.peelMinSteps}>steps in a row: Medium</T>
        <T x={x(0)} y={low + 97} cls="dg-high" n={`${R.peelHighAt}+`}>steps: High</T>
      </>
    ) };
  }
  const [first, side, L] = [52, 104, 132];
  const y = (i) => first + i * L;
  const w = (i) => side * kept ** i;
  const out = side + 34;
  return { H: y(n) + 40, body: (
    <>
      <rect className="dg-band" x="0" y="0" width={side} height={first} />
      <Path cls="is-on" d={`M0 0V${y(n)}M${side} 0V${first}`} />
      <T x={side + 12} y={16}>What an address received</T>
      {steps.map((i) => {
        const cut = w(i) - w(i + 1);
        return (
          <g key={i}>
            <rect className="dg-band" x="0" y={y(i)} width={w(i + 1)} height={L} />
            <rect className="dg-slice" x={w(i + 1)} y={y(i)} width={out - w(i + 1)} height={cut} />
            <Path cls="is-on" d={`M${w(i)} ${y(i)}H${out}M${w(i + 1)} ${y(i) + cut}H${out}M${w(i + 1)} ${y(i) + cut}V${y(i + 1)}`} />
            <Dot x={out + 6} y={y(i) + cut / 2} on />
            <T x={out + 20} y={y(i) + cut / 2 + 5}>to someone else</T>
            <T x={side + 12} y={y(i) + 58} n={peelRange} />
            <T x={side + 12} y={y(i) + 77} cls="dg-ink">goes on</T>
            {i + 1 === R.peelMinSteps && <T x={side + 12} y={y(i) + 108} cls="dg-medium" n={R.peelMinSteps}>steps: Medium</T>}
            {i + 1 === R.peelHighAt && <T x={side + 12} y={y(i) + 108} cls="dg-high" n={`${R.peelHighAt}+`}>steps: High</T>}
          </g>
        );
      })}
      {[...steps, n].map((i) => (
        <g key={i}>
          <Path cls="is-on" d={`M0 ${y(i)}H${w(i)}`} /><Dot x={w(i) / 2} y={y(i)} on r={7} />
          <T x={w(i) / 2} y={y(i) + 25} mid cls="dg-ink">{i ? "Fresh" : "Address"}</T>
        </g>
      ))}
    </>
  ) };
}

function drawRapid(W, dots) {
  const wide = W >= 560;
  const paid = wide ? 124 : 104; // height of the traced wallet's payment
  const total = paid / ((1 + R.rapidMinShare) / 2); // an example where most of what came in is the traced wallet's
  const [floor, ceil] = [R.rapidMinShare * paid, R.rapidMaxRatio * total];
  const top = wide ? 40 : 46;
  const base = top + ceil;
  const [bar, t0] = wide ? [44, Math.max(200, W * 0.27)] : [28, 36];
  const t1 = wide ? W - 150 : W - 1;
  const at = (s) => t0 + ((t1 - t0) * s) / R.rapidWindowS;
  const [out1, out2] = [at(R.rapidFastS * 0.55), at(R.rapidWindowS * (wide ? 0.52 : 0.34))];
  const [go1, go2] = [base - floor * 0.8, base - paid * 0.94];
  const climb = `M${t0} ${base}H${out1}V${go1}H${out2}V${go2}H${t1}`;
  return { H: base + (wide ? 58 : 136), body: (
    <>
      <rect x={t0} y={top} width={t1 - t0} height={ceil - floor} fill={dots} />
      <Path cls="is-limit" d={`M${t0} ${top}H${t1}M${t0} ${base - floor}H${t1}`} />
      <Path d={`M${t0 - bar - 8} ${base}H${t1}`} />
      <rect className="dg-solid" x={t0 - bar} y={base - paid} width={bar} height={paid} />
      <rect className="dg-other" x={t0 - bar} y={base - total} width={bar} height={total - paid - 3} />
      <Path cls="is-usual" d={`M${at(R.rapidFastS)} ${base + 6}V${base - floor}`} />
      <Path cls="is-on" d={`M${t1} ${base + 6}V${top}`} />
      <path className="dg-mark" d={climb} />
      <Path cls="is-on" d={climb} />
      <T x={t1 - 10} y={top + 24} end cls="dg-halo">Reported if it ends in here</T>
      <T x={t1 - 10} y={go2 - 14} end cls="dg-halo">Money out, added up</T>
      <T x={at(R.rapidFastS)} y={base + 24} mid>{humanDuration(R.rapidFastS)}</T>
      <T x={t1} y={base + 32} end n={humanDuration(R.rapidWindowS)} />
      {wide ? (
        <>
          <T x={t0 - bar} y={base + 24}>Paid in</T>
          <T x={t0 - bar - 14} y={base - paid / 2 - 8} end n={`${pct(R.rapidMinShare)}+`} />
          <T x={t0 - bar - 14} y={base - paid / 2 + 12} end>from the traced wallet</T>
          <T x={t0 - bar - 14} y={base - paid / 2 + 30} end>or a darklisted address</T>
          <T x={t0 - bar - 14} y={base - (paid + total) / 2 + 4} end>The rest, from others</T>
          <T x={t1 + 14} y={top + 8} n={`${R.rapidMaxRatio}×`} /><T x={t1 + 14} y={top + 27}>all that came in,</T><T x={t1 + 14} y={top + 45}>at most</T>
          <T x={t1 + 14} y={base - floor + 8} n={pct(R.rapidMinShare)} /><T x={t1 + 14} y={base - floor + 27}>of the payment,</T><T x={t1 + 14} y={base - floor + 45}>at least</T>
          <T x={at(R.rapidFastS)} y={base + 44} mid>Surer if the first leaves by here</T>
        </>
      ) : (
        <>
          <T x={0} y={base + 24}>Paid in</T>
          <T x={t1} y={top - 10} end n={`${R.rapidMaxRatio}×`}>all that came in, at most</T>
          <T x={t1 - 6} y={base - floor + 27} end n={pct(R.rapidMinShare)}>of the payment</T>
          <T x={0} y={base + 58}>{`Surer if the first leaves by ${humanDuration(R.rapidFastS)}`}</T>
          <rect className="dg-solid" x="0" y={base + 73} width="12" height="12" />
          <T x={20} y={base + 84}>{`${pct(R.rapidMinShare)} or more, from the traced wallet`}</T><T x={20} y={base + 102}>or a darklisted address</T>
          <rect className="dg-other" x="0" y={base + 115} width="12" height="12" /><T x={20} y={base + 126}>The rest, from others</T>
        </>
      )}
    </>
  ) };
}

function drawSweep(W) {
  const wide = W >= 560;
  const n = R.sweepMinSenders;
  const tall = wide ? 88 : 76; // the money that came in; the band that goes on is the least the rule accepts
  const kept = tall * R.sweepMinShare;
  const senders = Array.from({ length: n }, (_, i) => i);
  if (wide) {
    const [mid, wx, dx] = [124, Math.max(200, W * 0.32), W - 178];
    const y = (i) => mid + (i - (n - 1) / 2) * 52;
    const [top, low] = [mid - tall / 2, mid + tall / 2];
    return { H: 214, body: (
      <>
        <T x={0} y={24} n={`${n}+`}>different senders of ETH</T>
        {senders.map((i) => <g key={i}><Path cls="is-on" d={`M10 ${y(i)}H${wx * 0.42}L${wx} ${mid + (i - (n - 1) / 2) * (tall / n)}`} /><Dot x={10} y={y(i)} /></g>)}
        <rect className="dg-band" x={wx} y={top} width={dx - wx} height={kept} />
        <rect className="dg-slice" x={wx} y={top + kept} width={(dx - wx) * 0.3} height={tall - kept} />
        <Path cls="is-on" d={`M${wx} ${top}H${dx}M${wx} ${top + kept}H${dx}`} />
        <rect className="dg-solid" x={wx - 7} y={top} width="14" height={tall} />
        <T x={wx} y={top - 14} mid cls="dg-ink">Traced wallet</T>
        <T x={wx + 28} y={mid} n={`${pct(R.sweepMinShare)}+`} /><T x={wx + 28} y={mid + 20} cls="dg-ink">of it goes to one address</T>
        <T x={wx} y={low + 28}>{`At most ${pct(1 - R.sweepMinShare)} stays or goes elsewhere`}</T>
        <Path cls="is-on" d={`M${dx} ${top}V${top + kept}`} /><Dot x={dx} y={top + kept / 2} on r={8} />
        <T x={dx + 20} y={mid - 18} cls="dg-ink">One ordinary wallet</T>
        <T x={dx + 20} y={mid + 2}>not a contract,</T><T x={dx + 20} y={mid + 20}>not very busy,</T><T x={dx + 20} y={mid + 38}>not on the list</T>
      </>
    ) };
  }
  const [cx, wy, dy] = [tall / 2 + 1, 116, 250];
  const x = (i) => 8 + (i * (W - 16)) / (n - 1);
  return { H: dy + 34, body: (
    <>
      <T x={0} y={20} n={`${n}+`}>different senders of ETH</T>
      {senders.map((i) => <g key={i}><Path cls="is-on" d={`M${x(i)} 44V62L${cx + (i - (n - 1) / 2) * (tall / n)} ${wy}`} /><Dot x={x(i)} y={44} /></g>)}
      <rect className="dg-band" x="1" y={wy} width={kept} height={dy - wy} />
      <rect className="dg-slice" x={1 + kept} y={wy} width={tall - kept} height="40" />
      <Path cls="is-on" d={`M1 ${wy}V${dy}M${1 + kept} ${wy}V${dy}M1 ${dy}H${1 + kept}`} />
      <rect className="dg-solid" x="1" y={wy - 7} width={tall} height="14" />
      <T x={tall + 14} y={wy + 5} cls="dg-ink">Traced wallet</T>
      <T x={tall + 14} y={wy + 50} n={`${pct(R.sweepMinShare)}+`} /><T x={tall + 14} y={wy + 70} cls="dg-ink">of it goes to one address</T>
      <Dot x={1 + kept / 2} y={dy} on r={8} />
      <T x={tall + 14} y={dy - 12} cls="dg-ink">One ordinary wallet, not a</T><T x={tall + 14} y={dy + 6}>contract, not very busy</T><T x={tall + 14} y={dy + 24}>and not on the list</T>
    </>
  ) };
}

// Many payers, one wallet, two or more ways out. Bands are drawn at the least the rule accepts.
function drawSplit(W) {
  const wide = W >= 560;
  const n = R.splitMinSenders;
  const tall = wide ? 88 : 76;
  const kept = tall * R.splitMinShare;
  const each = kept / R.splitMinRecipients;
  const senders = Array.from({ length: n }, (_, i) => i);
  const ways = Array.from({ length: R.splitMinRecipients }, (_, i) => i);
  if (wide) {
    const [mid, wx, dx] = [128, Math.max(200, W * 0.32), W - 178];
    const y = (i) => mid + (i - (n - 1) / 2) * 32;
    const [top, low] = [mid - tall / 2, mid + tall / 2];
    const from = (j) => top + j * each;
    const to = (j) => mid - each / 2 + (j ? 48 : -48);
    return { H: 222, body: (
      <>
        <T x={0} y={24} n={`${n}+`}>different senders of ETH</T>
        {senders.map((i) => <g key={i}><Path cls="is-on" d={`M10 ${y(i)}H${wx * 0.42}L${wx} ${mid + (i - (n - 1) / 2) * (tall / n)}`} /><Dot x={10} y={y(i)} /></g>)}
        <rect className="dg-slice" x={wx} y={top + kept} width={(dx - wx) * 0.2} height={tall - kept} />
        {ways.map((j) => (
          <g key={j}>
            <path className="dg-band" d={`M${wx} ${from(j)}L${dx} ${to(j)}V${to(j) + each}L${wx} ${from(j) + each}Z`} />
            <Path cls="is-on" d={`M${wx} ${from(j)}L${dx} ${to(j)}V${to(j) + each}L${wx} ${from(j) + each}`} />
            <Dot x={dx} y={to(j) + each / 2} on r={8} />
          </g>
        ))}
        <rect className="dg-solid" x={wx - 7} y={top} width="14" height={tall} />
        <T x={wx} y={top - 14} mid cls="dg-ink">Traced wallet</T>
        <T x={wx} y={low + 34} n={`${pct(R.splitMinShare)}+`}>of it goes to them, all together</T>
        <T x={dx + 20} y={mid - 8} n={`${R.splitMinRecipients}+`}>ordinary wallets</T>
        <T x={dx + 20} y={mid + 12}>not contracts, not busy</T><T x={dx + 20} y={mid + 30}>services, not on the list</T>
      </>
    ) };
  }
  const [cx, wy, dy] = [tall / 2 + 1, 116, 262];
  const x = (i) => 8 + (i * (W - 16)) / (n - 1);
  const out = (j) => 1 + j * (each + 34);
  return { H: dy + 74, body: (
    <>
      <T x={0} y={20} n={`${n}+`}>different senders of ETH</T>
      {senders.map((i) => <g key={i}><Path cls="is-on" d={`M${x(i)} 44V62L${cx + (i - (n - 1) / 2) * (tall / n)} ${wy}`} /><Dot x={x(i)} y={44} /></g>)}
      <rect className="dg-slice" x={1 + kept} y={wy} width={tall - kept} height="34" />
      {ways.map((j) => (
        <g key={j}>
          <path className="dg-band" d={`M${1 + j * each} ${wy}L${out(j)} ${dy}H${out(j) + each}L${1 + (j + 1) * each} ${wy}Z`} />
          <Path cls="is-on" d={`M${1 + j * each} ${wy}L${out(j)} ${dy}H${out(j) + each}L${1 + (j + 1) * each} ${wy}`} />
          <Dot x={out(j) + each / 2} y={dy} on r={8} />
        </g>
      ))}
      <rect className="dg-solid" x="1" y={wy - 7} width={tall} height="14" />
      <T x={tall + 14} y={wy + 5} cls="dg-ink">Traced wallet</T>
      <T x={tall + 44} y={wy + 62} n={`${pct(R.splitMinShare)}+`} /><T x={tall + 44} y={wy + 82} cls="dg-ink">of it goes to them</T>
      <T x={0} y={dy + 42} n={`${R.splitMinRecipients}+`}>ordinary wallets, not contracts,</T><T x={0} y={dy + 62}>not busy services and not on the list</T>
    </>
  ) };
}

// Payments in stand above the line, payments out hang below it. The counts are the least and the most the rule accepts.
function drawCrowd(W, dots) {
  const wide = W >= 560;
  const n = R.crowdMinSenders;
  const close = Math.round(n * R.crowdMinTogether);
  const outs = Math.round(n * R.crowdMaxPayouts);
  const [x0, x1, base, up] = [6, W - 6, wide ? 134 : 148, 54];
  const box = [W * 0.3, W * 0.3 + (W - 12) * (wide ? 0.16 : 0.3)];
  // An example: one week holds the least that counts as close together, and the other payers come before and after it.
  const rest = n - close;
  const before = Math.round(rest * 0.3);
  const spread = (k, a, b, m) => a + ((b - a) * (k + 0.5)) / m;
  const xs = Array.from({ length: n }, (_, i) => (i < before ? spread(i, x0, box[0], before)
    : i < before + close ? spread(i - before, box[0], box[1], close) : spread(i - before - close, box[1], x1, rest - before)));
  const paid = Array.from({ length: outs }, (_, i) => spread(i, W * 0.5, x1, outs));
  return { H: base + (wide ? 84 : 90), body: (
    <>
      <T x={0} y={22} n={`${n}+`}>{wide ? `different payers of ETH, and at least ${pct(R.crowdMinOneTime)} of them pay only once` : "different payers of ETH,"}</T>
      {!wide && <T x={0} y={42}>{`at least ${pct(R.crowdMinOneTime)} of them only once`}</T>}
      <rect x={box[0]} y={base - up - 10} width={box[1] - box[0]} height={up + 10} fill={dots} />
      <Path cls="is-on" d={`M${box[0]} ${base - up - 2}V${base - up - 10}H${box[1]}V${base - up - 2}`} />
      <T x={box[0]} y={base - up - 18} cls="dg-ink">{`${pct(R.crowdMinTogether)}+ within ${R.crowdDays} days`}</T>
      <Path cls="is-on" d={`M0 ${base}H${W}`} />
      {xs.map((x, i) => <g key={i}><Path d={`M${x} ${base}V${base - up + 14}`} /><Dot x={x} y={base - up + 14} r={wide ? 6 : 4.5} on={i >= before && i < before + close} /></g>)}
      {paid.map((x, i) => <Path key={i} cls="is-on" d={`M${x} ${base}V${base + 34}m-5 -7l5 7l5 -7`} />)}
      <T x={0} y={base + 24}>{wide ? "Payments in stand above the line, payments out hang below" : "In above, out below"}</T>
      <T x={0} y={base + (wide ? 72 : 76)} n={`1 in ${Math.round(1 / R.crowdMaxPayouts)}`}>{wide ? "at most: one payment out for every five in" : "at most, out against in"}</T>
    </>
  ) };
}

const PROFILE_FACTS = [
  ["senders", "Many payers", `full at ${R.profileFullSenders}`],
  ["round_amounts", "Round amounts", "share of the ETH"],
  ["gone_in_a_day", "Money gone within a day", "share of the ETH"],
  ["long_life", "Payments over a long time", `full at ${num(R.profileFullDays)} days`],
  ["contract_calls", "Uses apps", "share of its transactions"],
  ["repeat_payers", "The same people pay again", `full at ${R.profileFullRepeats} each`],
];
function drawProfile(W) {
  const wide = W >= 560;
  const row = wide ? 38 : 58;
  const top = 34;
  const left = wide ? 330 : 0;
  const most = Math.max(...Object.values(PROFILE_POINTS).map(Math.abs));
  const zero = left + (W - left) / 2;
  const unit = ((W - left) / 2 - (wide ? 44 : 60)) / most;
  const end = top + row * PROFILE_FACTS.length;
  return { H: end + 38, body: (
    <>
      <T x={zero - 10} y={18} end>Takes points off</T><T x={zero + 10} y={18}>Adds points</T>
      {PROFILE_FACTS.map(([id, name, full], i) => {
        const p = PROFILE_POINTS[id];
        const y = top + i * row + (wide ? 0 : 24);
        return (
          <g key={id}>
            <T x={0} y={wide ? y + 20 : y - 6} cls="dg-ink">{name}</T>
            <T x={wide ? 192 : W - 1} y={wide ? y + 20 : y - 6} end={!wide}>{full}</T>
            <rect className={p > 0 ? "dg-solid" : "dg-other"} x={p > 0 ? zero : zero + p * unit} y={y + 6} width={Math.abs(p) * unit} height="16" />
            <T x={zero + p * unit + (p > 0 ? 8 : -8)} y={y + 24} end={p < 0} n={p > 0 ? `+${p}` : `−${-p}`} />
          </g>
        );
      })}
      {PROFILE_FACTS.map((_, i) => <Path key={i} cls="is-on" d={`M${zero} ${top + i * row + (wide ? 0 : 26)}v${wide ? row : 24}`} />)}
      <T x={0} y={end + 28} n={`${R.profileThreshold}+`}>{wide ? "points in total: the wallet is reported" : "in total: reported"}</T>
    </>
  ) };
}

const LISTED = [["Mixer", "critical"], ["Darklisted", "critical"], ["Bridge", "high"], ["Exchange", "medium"], ["DEX router", null]];
function drawEntity(W) {
  const wide = W >= 560;
  const row = wide ? 52 : 56;
  const top = wide ? 62 : 150;
  const y = (i) => top + row * i + row / 2;
  const sx = wide ? Math.max(170, W * 0.27) : 12; // the spine that leads to each kind of address
  const nx = sx + (wide ? 44 : 28);
  const bx = wide ? nx + 188 : nx + 18;
  const tag = nx + (wide ? 102 : 96);
  const max = W - bx - 44;
  const wideAt = (points) => (max * points) / LINE;
  const end = y(LISTED.length - 1);
  const trail = wide ? y(2) : 24;
  return { H: end + (wide ? 30 : 36), body: (
    <>
      <rect className="dg-panel" x={wide ? sx + 20 : 0} y={wide ? 0 : 76} width={wide ? W - sx - 20 : W} height={end + (wide ? 30 : 36) - (wide ? 0 : 76)} />
      {wide ? (
        <>
          <Path d={`M8 ${trail}H${sx * 0.56}`} />
          <Path cls="is-on" d={`M${sx * 0.56} ${trail}H${sx}M${sx} ${y(0)}V${y(3)}`} /><Path d={`M${sx} ${y(3)}V${end}H${nx}`} />
          <T x={0} y={trail + 28}>Traced</T><T x={0} y={trail + 45}>wallet</T>
          <T x={sx * 0.56} y={trail + 28} mid>Any address</T><T x={sx * 0.56} y={trail + 45} mid>on its trail</T>
          <Dot x={sx * 0.56} y={trail} />
        </>
      ) : (
        <>
          <Path d={`M8 ${trail}H${W * 0.52}`} />
          <Path cls="is-on" d={`M${W * 0.52} ${trail}V62H${sx}V${y(3)}`} /><Path d={`M${sx} ${y(3)}V${end}H${nx}`} />
          <T x={24} y={trail - 8}>Traced wallet</T><T x={W * 0.52 + 14} y={trail + 5}>Any address</T><T x={W * 0.52 + 14} y={trail + 22}>on its trail</T>
          <Dot x={W * 0.52} y={trail} />
        </>
      )}
      <rect className="dg-solid" x="0" y={trail - 8} width="16" height="16" />
      <T x={wide ? nx - 7 : nx - 7} y={wide ? 30 : 104} cls="dg-ink">On the entity list</T>
      <T x={bx + max} y={wide ? 30 : 128} end>{`Flagged alone from ${LINE}`}</T>
      <Path cls="is-limit" d={`M${bx + max} ${wide ? 42 : 138}V${y(3) + 18}`} />
      {LISTED.map(([name, level], i) => {
        const points = level ? alone(level, ENTITY) : 0;
        const by = wide ? y(i) - 7 : y(i) + 13;
        return (
          <g key={name}>
            {level && <Path cls="is-on" d={`M${sx} ${y(i)}H${nx}`} />}
            <rect className={`dg-node${level ? " is-on" : ""}`} x={nx - 6.5} y={y(i) - 6.5} width="13" height="13" />
            <T x={nx + 18} y={y(i) + 5} cls="dg-ink">{name}</T>
            {level ? (
              <>
                <T x={tag} y={y(i) + 5} cls={`dg-${level}`}>{LEVELS[level]}</T>
                <rect className="dg-solid" x={bx} y={by} width={wideAt(points)} height={wide ? 14 : 8} />
                <T x={wide ? bx + wideAt(points) + 9 : W - 2} y={by + (wide ? 16 : 13)} end={!wide} n={points} />
              </>
            ) : <T x={wide ? bx : tag} y={y(i) + 5}>Named, never scored</T>}
          </g>
        );
      })}
    </>
  ) };
}

// The score after the first n of the findings that count.
const combineScoreOf = (counted, n) => Math.round(100 * (1 - counted.slice(0, n).reduce((k, f) => k * (1 - (WEIGHTS[f.severity] ?? 0) * f.confidence), 1)) + 1e-9);

// How the findings of one case add up, each taking its share of what is left below 100.
const drawScore = (all) => (W) => {
  const findings = countedFindings(all);
  const [left, top, row] = [W >= 560 ? 130 : 84, 44, 28];
  const x = (s) => left + ((W - left - 1) * s) / 100;
  const runs = findings.map((f, i) => {
    const upTo = (n) => 100 * (1 - findings.slice(0, n).reduce((k, g) => k * (1 - (WEIGHTS[g.severity] ?? 0) * g.confidence), 1));
    return { f, from: upTo(i), to: upTo(i + 1), score: Math.round(upTo(i + 1) + 1e-9) };
  });
  const end = top + row * runs.length;
  return { H: end + 26, body: (
    <>
      <Path d={`M${left} ${end}H${x(100)}M${left} ${end + 5}V${top - 6}M${x(100)} ${end + 5}V${end - 5}`} />
      <Path cls="is-limit" d={`M${x(LINE)} ${top - 10}V${end}`} />
      <T x={x(LINE)} y={top - 20} mid cls="dg-ink">{`Flagged from ${LINE}`}</T>
      <T x={left} y={end + 22} mid>0</T><T x={x(100)} y={end + 22} end>100</T>
      {runs.map(({ f, from, to, score }, i) => {
        const y = top + i * row;
        const last = i === runs.length - 1;
        return (
          <g key={i}>
            <T x={0} y={y + 16}>{RULE_NAMES[f.heuristic_id]}</T>
            {i > 0 && <Path d={`M${x(from)} ${y - row + 18}V${y + 4}`} />}
            <rect className="dg-solid" x={x(from)} y={y + 4} width={x(to) - x(from)} height="14" />
            <text x={x(to) + 9} y={y + (last ? 20 : 16)} className="dg-halo">{last ? <tspan className="dg-num">{score}</tspan> : score}</text>
          </g>
        );
      })}
    </>
  ) };
};

const RULE_ROWS = [
  {
    id: "FANOUT",
    draw: drawFanout,
    label: `Drawing of the rule. One sender pays ${R.fanoutHighAt} different recipients within ${mins(R.fanoutWindowS)}. The count passes three lines: at least ${R.fanoutMinRecipients} recipients, at least ${R.fanoutBaselineRatio} times the sender's usual number in its other active windows, and ${R.fanoutHighAt} recipients, where severity becomes high.`,
    caption: "Each stem is a payment to a different recipient, and the rule reports a burst that reaches the dotted area. The history shown is an example.",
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
    draw: drawPeel,
    label: `Drawing of the rule. An address passes on ${pct(R.peelMinRatio)} to ${pct(R.peelMaxRatio)} of what it received to a fresh address and sends a slice to someone else. The fresh address does the same. ${R.peelMinSteps} steps in a row are medium severity, ${R.peelHighAt} or more are high.`,
    caption: "The width of the band is the amount, drawn at the middle of the allowed range.",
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
    draw: drawRapid,
    label: `Drawing of the rule. Time runs for ${mins(R.rapidWindowS)} after an address is paid. The money it sends out in that time is added up. The total has to end between ${pct(R.rapidMinShare)} of the traced wallet's payment and ${R.rapidMaxRatio} times everything that came in. At least ${pct(R.rapidMinShare)} of what came in must be from the traced wallet or a darklisted address. Confidence is higher if the first payment leaves within ${mins(R.rapidFastS)}.`,
    caption: "Height is the amount, in one asset. The payments shown are an example, with no darklisted money.",
    caseId: REAL,
    pick: quickestExit,
    looks: "An address paid by the traced wallet passes the money on almost at once.",
    needs: [
      `At least ${pct(R.rapidMinShare)} of the amount leaves within ${mins(R.rapidWindowS)}, in the same asset.`,
      `At least ${pct(R.rapidMinShare)} of what it received in that asset, from ${mins(R.rapidWindowS)} before to ${mins(R.rapidWindowS)} after, came from the traced wallet or a darklisted address.`,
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
    id: "COLLECT_SWEEP",
    draw: drawSweep,
    label: `Drawing of the rule. At least ${R.sweepMinSenders} different senders pay ETH to the traced wallet. At least ${pct(R.sweepMinShare)} of it goes on to one ordinary wallet, which is not a contract, not a very busy address and not on the entity list.`,
    caption: "The width of the band is the amount of ETH, drawn at the least the rule accepts.",
    caseId: "real_1_0059b14e",
    pick: first("COLLECT_SWEEP"),
    looks: "The traced wallet gathers ETH from several senders and empties it into one address.",
    needs: [
      `ETH from at least ${R.sweepMinSenders} different senders. The address that gets the money at the end is not counted as one of them.`,
      `At least ${pct(R.sweepMinShare)} of the ETH collected goes to one address. Money that arrived after the last payment to it is not counted, nor are payments in below ${R.dustEth} ETH.`,
      `${pct(R.campaignShare)} of the money came in within some ${R.campaignDays} days. A person or an established shop is paid all year.`,
      "That address was read in this trace and is not a contract, a very busy address or a known one.",
    ],
    except: [
      `If ${R.serviceMinPayers} or more addresses paid that address within ${R.serviceDays} days, it looks like an exchange or another service. The finding is then lowered to low, and says why.`,
      `If much more ETH went out than came in, over ${R.sweepMaxRatio} times, or the wallet's history could not be read in full, nothing is reported.`,
      "Only the traced wallet is checked, and only for ETH. Tokens from many senders often leave through ordinary swaps.",
      "A trace of 1 hop never reads the receiving address, so the rule needs at least 2.",
    ],
    adds: () => (
      <><Sev level="critical" />, {COLLECTING} points alone, enough to flag a wallet. A group gift or a new shop can look the same,
        so check who the senders are.</>
    ),
  },
  {
    id: "SPLIT_SWEEP",
    draw: drawSplit,
    label: `Drawing of the rule. At least ${R.splitMinSenders} different senders pay ETH to the traced wallet. At least ${pct(R.splitMinShare)} of it goes on to ${R.splitMinRecipients} or more ordinary wallets, which are not contracts, not busy services and not on the entity list.`,
    caption: "The width of a band is the amount of ETH, drawn at the least the rule accepts and split in two equal parts.",
    caseId: "real_3_00e01a64",
    pick: first("SPLIT_SWEEP"),
    looks: "The traced wallet gathers ETH from several people and empties it into a few addresses instead of one.",
    needs: [
      `ETH from at least ${R.splitMinSenders} different senders, and at least ${pct(R.firstPaymentShare)} of it from their first payment.`,
      `At least ${pct(R.splitMinShare)} of it goes on to ${R.splitMinRecipients} or more ordinary addresses, all together.`,
      `${pct(R.campaignShare)} of the money came in within some ${R.campaignDays} days.`,
    ],
    except: [
      `Addresses that ${R.serviceMinPayers} or more others paid within ${R.serviceDays} days are taken for services, and money sent there does not count.`,
      `If more than ${pct(R.maxRefundShare)} of the money went back to people who had paid in, it is a refund, and nothing is reported.`,
      "Only the traced wallet is checked, and only for ETH. A wallet that already shows a collect and sweep is not reported twice.",
    ],
    adds: () => (
      <><Sev level="critical" />, {COLLECTING} points alone. A group that collects for a trip and pays two suppliers can look the same.</>
    ),
  },
  {
    id: "CROWD_COLLECTOR",
    draw: drawCrowd,
    label: `Drawing of the rule. At least ${R.crowdMinSenders} different addresses pay the traced wallet, at least ${pct(R.crowdMinOneTime)} of them once. At least ${pct(R.crowdMinTogether)} of them pay within ${R.crowdDays} days. The wallet makes at most one payment out for every ${Math.round(1 / R.crowdMaxPayouts)} it receives.`,
    caption: "Each stem is one payer. The dates are an example; the counts are the limits of the rule.",
    looks: "Many strangers pay the traced wallet once, and it hardly pays anyone.",
    needs: [
      `At least ${R.crowdMinSenders} different senders, ${pct(R.crowdMinOneTime)} or more of them paying exactly once, and at least ${R.crowdMinEth} ETH in total.`,
      `At least ${pct(R.crowdMinTogether)} of the senders paid within the same ${R.crowdDays} days.`,
      `At most one payment out for every ${Math.round(1 / R.crowdMaxPayouts)} payments in. This counts payments, not amounts.`,
    ],
    except: [
      `Payments below ${R.dustEth} ETH and all tokens are ignored, because anyone can send them to any wallet.`,
      "A known address, or a wallet whose history could not be read in full, is not judged.",
    ],
    adds: () => (
      <><Sev level="critical" />, {COLLECTING} points alone. A public collection that fills up within days looks the same.</>
    ),
  },
  {
    id: "WALLET_PROFILE",
    draw: drawProfile,
    label: `Drawing of the rule. Six facts about the wallet's own history each add or take off points. ${PROFILE_FACTS.map(([id, name]) => `${name}: ${PROFILE_POINTS[id] > 0 ? "up to plus" : "up to minus"} ${Math.abs(PROFILE_POINTS[id])}`).join(". ")}. ${R.profileThreshold} point or more is reported.`,
    caption: "Bars show the most each fact can add or take off. A fact that is half present counts for half.",
    looks: "No single pattern stands out, but the wallet’s whole history adds up to one that collects from victims.",
    needs: [
      `Six facts that add up to ${R.profileThreshold} point or more. The report lists each fact and its points.`,
      `ETH from at least ${R.profileMinSenders} senders, at least ${R.profileMinEth} ETH in total, and ${pct(R.profileCampaignShare)} of it within some ${R.campaignDays} days.`,
      "Something was sent on.",
    ],
    except: [
      `Not judged: a wallet that sent most of its ETH to a busy service such as an exchange, gave more than ${pct(R.maxRefundShare)} back to its payers, or could not be read in full.`,
      "The points were fitted once on labelled wallets that are not part of the final test. Dates, addresses and tokens are never used.",
    ],
    adds: () => (
      <><Sev level="critical" />, {COLLECTING} points alone. This is the least specific rule: it describes a pattern, and a fundraiser can fit it.</>
    ),
  },
  {
    id: "ENTITY_MATCH",
    draw: drawEntity,
    label: `Drawing of the rule. The traced wallet, or any address on its trail, pays an address on the entity list. What that adds alone, in points: ${LISTED.map(([name, level]) => `${name.toLowerCase()} ${level ? `${alone(level, ENTITY)}, ${LEVELS[level].toLowerCase()}` : "is named but never scored"}`).join("; ")}. A wallet is flagged from ${LINE}.`,
    caption: "Bars are the points one match adds alone. The wallet itself can pay one too. The transfer that reaches the listed address is the one cited.",
    caseId: "case1_approval_drain_tornado",
    pick: first("ENTITY_MATCH"),
    looks: "The wallet, or an address on its trail, pays one that is already on a list of known services or darklisted wallets.",
    needs: [
      "The address is in the entity list ChainTrace was installed with.",
      "At least one transfer reached it at or after the traced wallet's first payment out. The label is the list's, not a judgement by ChainTrace.",
      "The payer can be any address on the trail, which may hold other people's money too. ChainTrace cannot tell whose money it was.",
    ],
    except: [
      "The list in the repository covers contracts of three mixers and privacy tools, two bridges and some DEX routers. Privacy tools also have many honest users. It has no exchange addresses, so exchange matches need a list you add.",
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
  const [aside, spoken] = CASE_NAMES[rule.caseId] || [];
  const name = RULE_NAMES[rule.id];
  return (
    <section className="rule-row" aria-labelledby={`rule-${rule.id}`}>
      <div className="rule-head">
        <h2 id={`rule-${rule.id}`} className="display" tabIndex={-1}>{name}</h2>
        <p>{rule.looks}</p>
      </div>
      <Drawing draw={rule.draw} label={rule.label}><strong>The rule, not a case.</strong> {rule.caption}</Drawing>
      <div className="rule-words">
        <h3>What it needs</h3>
        <ul>{rule.needs.map((t) => <li key={t}>{t}</li>)}</ul>
        <h3>When it holds back</h3>
        <ul>{rule.except.map((t) => <li key={t}>{t}</li>)}</ul>
        <h3>What it adds</h3>
        {(shown || !rule.caseId) && <p>{rule.adds(shown?.finding)}</p>}
        <p className="rule-id">Appears in reports as <code>{rule.id}</code></p>
      </div>
      <div className="rule-proof">
        {!rule.caseId && <p className="method-small">None of the saved cases shows this rule, so there is no example to open here.</p>}
        {shown && <EvidencePath path={shown.path} report={shown.report} selected={0} showKey={false} title={aside}
          label={`${name}, ${aside}`} note={`${describeFinding(shown.finding, shown.report).summary}.${shown.path.hiddenCited.stops > 0 ? " Only some of the addresses are drawn." : ""}`}
          controls={(
            <button type="button" className="text-btn" aria-disabled={busy || undefined} onClick={() => onSample(rule.caseId)}
                    aria-label={`Open this case: ${spoken}`}>Open this case</button>
          )} />}
      </div>
    </section>
  );
}

const WEIGHT_USES = {
  critical: "A payment to a mixer or a darklisted address, or one of the four collecting rules",
  high: `A payment to a bridge, a fan-out to ${R.fanoutHighAt} or more, a peeling chain of ${R.peelHighAt} or more steps`,
  medium: "Rapid exit, a smaller fan-out, a shorter peeling chain, an exchange",
  low: "A single peeling step at the end of the trace, a pattern from a very busy address, or a collect and sweep into a busy service",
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
  const rows = groupEqual(countedFindings(report.findings));
  const plain = Math.round(rows.reduce((t, r) => t + r.count * 100 * (WEIGHTS[r.f.severity] ?? 0) * r.f.confidence, 0));
  const score = combineScore(report.findings);
  const counted = new Set(countedFindings(report.findings));
  const repeats = report.findings.length - counted.size;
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
      <p>The points shown are rounded. Added up unrounded, they would make about {plain}. Each finding only takes its share of what is left below 100, so the score is {score}.
        {repeats > 0 && ` ${repeats === 1 ? "One more rapid exit is" : `${repeats} more findings are`} reported but not counted, because ${repeats === 1 ? "it repeats" : "they repeat"} a rule that already counts.`}</p>
    </div>
  );
}

function ScoreDrawing() {
  const report = sampleData(REAL);
  if (!report) return null;
  const counted = countedFindings(report.findings);
  return (
    <Drawing draw={drawScore(report.findings)} label={`Drawing of the worked example. ${counted.map((f, i) => `${RULE_NAMES[f.heuristic_id]} brings the score to ${combineScoreOf(counted, i + 1)}`).join(". ")}. A wallet is flagged from ${LINE}.`}>
      <strong>Real case 2, finding by finding.</strong> Each step takes a share of what is left below 100, and a less confident finding takes less. The order does not change the score.
    </Drawing>
  );
}

const deepest = R.pagesByHop.length - 1;
const READS = [
  ["Traced wallet", "Its newest transfers first", R.pagesByHop[0], R.fanoutByHop[0]],
  ["Hop 1", `From the block where the money arrived, for ${num(R.hopWindowBlocks)} blocks, about a week`, R.pagesByHop[1], R.fanoutByHop[1]],
  [`Hop ${deepest} and beyond`, "The same window. The last hop of a trace is listed, not read", R.pagesByHop[deepest], R.fanoutByHop[R.fanoutByHop.length - 1]],
];

const GOAL_RECALL = "50%"; // research/PROGRESS.md, set before the work began
const Outside = ({ href, children }) => <a href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer">{children}<span className="sr-only"> (opens in a new tab)</span></a>;

// Everything the overview summarises: both scam lists, the counts, the synthetic run and what a score does not cover.
function FullResults() {
  const c = COUNTS;
  const threshold = c.threshold;
  const alone_ = (severity) => alone(severity, ENTITY);
  const rows = [
    ["Slow, plain transfers score 0", "If one payment comes in, waits, then moves on whole to an address nobody has listed, no rule fires."],
    ["Collecting money can be innocent", `A crowdfunding, a group trip or a shop’s first month also gathers ETH from several people and passes it on. That pattern alone reaches ${threshold}.`],
    ["Money that only arrives is hard to judge", `A wallet that sends nothing on is scored only if ${R.crowdMinSenders} or more people paid it close together. In the live test it caught ${COUNTS.receiveOnly.caught || "none"} of ${COUNTS.receiveOnly.n} listed wallets that only received.`],
    ["The rules can be dodged", "They are public. A new address for each victim, or a history padded with cheap payments and app calls, can keep a scam wallet below the line."],
    ["It cannot say whose money it was", "An address on the trail can hold other people’s money too. A payment from it to a mixer may not be the stolen money."],
    ["A flag is not an accusation", "It can fall on a victim’s own wallet. It describes where money went, not who is guilty."],
    ["Exchanges are not named", `The list that ships with ChainTrace has no exchange addresses. If you add one, a deposit there scores ${alone_("medium")} on its own, still below ${threshold}.`],
    [`One listed address can decide a case`, `A single transfer to a known mixer or darklisted address scores ${alone_("critical")}, right on the line at ${threshold}. One wrong label is enough for a wrong flag.`],
    ["Some ETH moves are not read", "Etherscan lists ETH sent by a contract separately, as internal transactions. ChainTrace reads those for the traced wallet only, so later addresses can have money in or out that it misses."],
    ["It reads Ethereum mainnet only", "A bridge to another chain ends the trail."],
    ["The darklists are a separate download", "Without them, only the mixers and bridges on the shipped list can be matched and scored."],
  ];
  return (
    <section className="method-results" id="full-results" tabIndex={-1} aria-labelledby="full-results-h">
      <h2 id="full-results-h" className="display">Full results and scope</h2>
      <div className="method-split">
        <div>
          <p>ChainTrace was run live on {num(c.wallets)} real addresses: {c.darklisted} from the MEW and Forta darklists, {c.sniffer.listed} from
            the ScamSniffer list and {c.controls} ordinary wallets. They were locked away before the rules were tuned, and scored once. The tool was not
            given the scam lists, because they are the answer key.</p>
          <p>The ordinary wallets come from random blocks, chosen to resemble listed wallets in first year and activity. They leave out contracts
            and anything on a scam list.</p>
        </div>
        <dl className="method-counts">
          <div><dt>MEW and Forta lists</dt><dd><strong>{c.caught} of {c.darklisted}</strong> flagged. {c.missed} not flagged: {c.sentButMissed} sent money, {c.neverSent} sent nothing we could read.</dd></div>
          <div><dt>ScamSniffer list</dt><dd><strong>{c.sniffer.caught} of {c.sniffer.listed}</strong> flagged. {c.sniffer.missed} not flagged, and {c.sniffer.neverMoved} on this list never moved anything of value.</dd></div>
          <div><dt>Ordinary wallets</dt><dd><strong>{c.falseAlarms} of {c.controls}</strong> flagged.</dd></div>
        </dl>
      </div>
      <ResultsTable />
      <h3>Reading these numbers</h3>
      <dl className="method-facts">
        <div><dt>Recall</dt><dd>The share of listed wallets that were flagged. The likely range on MEW and Forta wallets is {pct(c.recallRange[0])} to {pct(c.recallRange[1])}. The
          goal set beforehand was {GOAL_RECALL}, and it was not reached.</dd></div>
        <div><dt>Precision</dt><dd>The share of flags that were listed wallets. Scams are far rarer among everyday wallets than in this test. If 1 wallet
          in 100 were a scam, about {pct(c.rarePrecision)} of flags would be right.</dd></div>
        <div><dt>No single rule carries it</dt><dd>Without the most important rule, {c.caughtWithoutBestRule} of the {c.caught} MEW and Forta wallets would still have been caught.</dd></div>
      </dl>
      <h3>What a score does not cover</h3>
      <dl className="method-facts">
        {rows.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}
      </dl>
      <p className="method-links">Check these numbers: <Outside href={PAPER_URL}>read the paper (PDF)</Outside> or <Outside href={REPO_URL}>the code and run files</Outside>.</p>
    </section>
  );
}

export default function Methodology({ onSample, onView, busy }) {
  return (
    <div className="method">
      <header className="method-head dark"><div className="page">
        <h1 className="display">How a flag is made</h1>
        <p>Eight rules read how money moved through a wallet. Every finding cites the transactions behind it, and the findings
          combine into one score. The test on real wallets is under{" "}
          <button type="button" className="text-btn" onClick={() => onView("methodology", "full-results")}>Full results and scope</button>.</p>
      </div></header>
      <div className="page">

      {RULE_ROWS.map((rule) => <RuleRow key={rule.id} rule={rule} onSample={onSample} busy={busy} />)}

      <section className="method-split method-side" aria-labelledby="method-hub">
        <h2 id="method-hub" className="display">Hubs count for less</h2>
        <p>An address with {num(R.hubMinOut)} or more outgoing transfers, or one whose history fills every page the trace reads, is treated as a hub.
          Fan-outs, peeling chains and rapid exits from a hub are lowered to <Sev level="low" />, with confidence of at
          most {R.hubConfidence}. Entity matches keep their weight, and the traced wallet itself is never lowered.</p>
      </section>

      <section className="method-score" aria-labelledby="method-score">
        <h2 id="method-score" className="display">From findings to a score</h2>
        <div className="method-split">
          <div>
            <p>Each finding has a severity, which sets its weight, and a confidence. Weight times confidence is the share it takes
              of whatever is still left below 100. Each further finding adds less than it would alone.</p>
            <p>Several fan-outs, peeling chains or rapid exits are usually one habit seen many times, so only the strongest of each rule counts.
              The exception is a rapid exit by someone the wallet paid as part of a reported fan-out: that is a coordinated split, so each one counts.</p>
            <p>Collect and sweep, split sweep, crowd collector and wallet profile look at one sign from four sides: money collected from many people.
              Each is reported, but together they count once.</p>
            <p className="method-formula"><code>score = 100 × (1 − <span>(1 − w₁c₁)</span><wbr /><span>(1 − w₂c₂)…)</span></code></p>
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
        <ScoreDrawing />
        <div className="method-split method-line">
          <div>
            <h3>Why {LINE} is the line</h3>
            <p>A wallet is flagged from {LINE}. That number was chosen on a separate set of labelled wallets: the best balance of precision
              and recall among thresholds that flagged at most {pct(R.thresholdMaxFpr)} of the ordinary wallets, a limit fixed in advance. The results
              come from {num(COUNTS.wallets)} other wallets that were scored once.</p>
          </div>
          <div>
            <h3>Why it is fragile</h3>
            <p>One mixer or darklist match, or one collecting rule, is worth {listedExact}, which rounds to exactly {listed}. A slightly lower weight or confidence
              and that finding alone would no longer flag a wallet. Read a score of {LINE} as one strong lead.</p>
          </div>
        </div>
      </section>

      <FullResults />

      <section className="method-reach" aria-labelledby="method-reach">
        <h2 id="method-reach" className="display">How far a trace reads</h2>
        <div className="method-split">
          <div>
            <table>
              <thead><tr><th scope="col">Address</th><th scope="col">What is read</th><th scope="col" className="num">Pages</th><th scope="col" className="num">Followed</th></tr></thead>
              <tbody>
                {READS.map(([who, what, pages, followed]) => (
                  <tr key={who}><th scope="row">{who}</th><td>{what}</td><td className="num method-big">{pages}</td><td className="num method-big">{followed}</td></tr>
                ))}
              </tbody>
            </table>
            <p className="method-small">Pages are the most read from each Etherscan list, at up to {num(R.pageRows)} rows a page: transactions and token transfers, and internal transactions for the traced wallet. Followed is the most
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
            <dd>NFT transfers, and internal transactions of any address after the traced wallet. That is how Etherscan lists ETH sent by a contract.</dd>
            <dt>Saved answers</dt>
            <dd>Etherscan replies are saved under the request that produced them: list, address, page, block window and reading order.
              Contract checks are saved too. Saved replies do not expire, so repeating a trace on the same server can miss newer transfers.</dd>
          </dl>
        </div>
      </section>

      <section className="method-split method-side" aria-labelledby="method-unscored">
        <h2 id="method-unscored" className="display">What is noted but not scored</h2>
        <dl>
          {[
            ["The traced wallet is itself on a list", "SEED_ENTITY_MATCH", "The report says so. The score is about how money moved, not about names."],
            ["The wallet mostly collects", "INBOUND_COLLECTOR", `At least ${R.collectorMinSenders} different senders, and outgoing transfers at most ${pct(R.collectorMaxOutRatio)} of incoming ones. `
              + "This can fit an address that collects stolen money. A low score does not clear it."],
          ].map(([title, id, text]) => (
            <Fragment key={id}><dt>{title}</dt><dd>{text} <span className="rule-id">Appears as <code>{id}</code></span></dd></Fragment>
          ))}
        </dl>
      </section>
      </div>
    </div>
  );
}
