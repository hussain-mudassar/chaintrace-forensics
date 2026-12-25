# ChainTrace front end: design direction

Status: approved by the owner and built. Sections 2 to 8 describe what is on the branch; the reviews changed some details.

## 1. The idea

An investigator prints a transfer list, takes a marker, and runs it along the money. That is the whole interface.

- **One drawing.** `EvidencePath` draws the traced wallet, the cited addresses and the transfers that join them.
  The overview, workspace and methodology all use it.
- **One marker.** The path being examined gets a yellow marker stroke. The same marker sits behind its
  transaction hashes in the findings list. If it is marked, the transaction is cited and can be opened. Transfers that only
  join a finding back to the traced wallet are drawn dark without the marker, and a note says they are not cited.
- **Everything else is quiet.** White page, ink text, thin rules. No other colour competes with the marker.

Users: scam victims, investigators at small exchanges, security researchers. Tone: precise, calm, checkable.

## 2. Colour

| Token | Hex | Role | Contrast |
|---|---|---|---|
| `--page` | `#FFFFFF` | Page, figure and control background | |
| `--wash` | `#F1F4F5` | Empty score track, skeletons, hover on rows. Never a page background | |
| `--ink` | `#15202B` | Text, primary button, cited lines, figure frame, focus ring | 16.49 on page, 12.00 on marker |
| `--slate` | `#4A5863` | Secondary text | 7.32 on page, 6.63 on wash |
| `--line` | `#74818B` | Uncited lines and nodes, control borders | 4.00 on page |
| `--rule` | `#D0D7DB` | Dividers only (decorative, never the sole boundary of a control) | 1.46 |
| `--marker` | `#FFD94A` | **The traced path and its cited hashes. Nothing else.** | 1.37 on page |
| `--critical` | `#A4161A` | Severity word | 7.75 |
| `--high` | `#9A3F00` | Severity word | 6.81 |
| `--medium` | `#6A5300` | Severity word | 7.37 |
| `--low` | `#4A5863` | Severity word | 7.32 |

- **The marker never carries meaning alone.** A cited line is also ink and 2.25px; an uncited one is grey and 1.25px.
- `--line` on `--marker` is 2.91, so a grey line never sits on the marker. Draw order: marker, grey lines, ink lines, nodes, text.
- Buttons, links, navigation, charts, focus and the logo never use the marker.
- **Severity is always the word** (Critical, High, Medium, Low). Colour only supports it.
- **Address type is a shape plus a word**, never a colour: filled square = traced wallet, open circle = address,
  open square = known entity, with its category written beside it ("Mixer", "Bridge", "Darklisted").
- Light theme only. No dark footer: the footer is white with a top rule.

## 3. Type

Two self-hosted families, both SIL Open Font License 1.1:

- **Atkinson Hyperlegible Next** for all text.
- **Atkinson Hyperlegible Mono** for addresses, hashes and amounts only. Not for times, labels, buttons or headings.

Why these: the family was drawn so that similar characters stay distinct. This product asks people to compare strings
like `0x865c…6fd8`, where confusing 8, 6, b and 0 is a real error.

Files: `frontend/public/fonts/` holds two variable latin woff2 files (33,260 and 17,100 bytes) and both licence texts.
They are copied unmodified from the `@fontsource-variable` 6.0.0 packages. **No package.json change.** The `public/`
folder matters: Vite inlines assets under 4096 bytes as `data:` URIs, which the CSP (`font-src 'self'`) blocks in
production only. `font-display: swap`; fallbacks are `system-ui, sans-serif` and `ui-monospace, monospace`.

| Use | 1440 | 390 | Weight | Line height | Tracking |
|---|---|---|---|---|---|
| Page headline (h1) | 50px | 33px | 680 | 1.06 | -0.022em |
| Section heading, verdict (h2) | 30px | 25px | 660 | 1.15 | -0.012em |
| Sub-heading (h3) | 20px | 19px | 650 | 1.3 | 0 |
| Results counts / rule details | 24px / 17px | 24px / 17px | 650 | 1.3 | 0 |
| Score number | 30px | 30px | 700 | 1 | 0 |
| Lead paragraph | 19px | 17px | 400 | 1.55 | 0 |
| Body | 17px | 17px | 400 | 1.55 | 0 |
| Small text, table cells | 14.5px | 14.5px | 400 | 1.45 | 0 |
| Labels inside the path | 12.5-13px | 12.5-13px | 400-650 | n/a | 0 |

Controls, finding rows and secondary paragraphs use 15 or 16px. Nothing renders below 12px, including in the graph at its default zoom. Sentence case everywhere: no all-caps labels.
Text width is at most `66ch`, about 90 characters of this typeface. Rule IDs are written as words ("Rapid exit"), with the exact ID (`RAPID_EXIT`)
shown once in the opened finding, beside a link to its explanation, and once on Methodology.

## 4. Space, borders, motion

- **Spacing:** 4, 8, 12, 16, 24, 40, 64, 96. Page width 1296px max. Side gutter 72px at 1440, 32px at 768, 18px at 390.
- **Radius:** 3px on controls and the figure frame. Everything else is square.
- **Borders:** 1px `--rule` between rows. **The 1.5px ink frame belongs to the EvidencePath figure alone.**
  Findings, results and rules are ruled rows, never cards. No shadows.
- **Controls:** 48px high, with at least 44px touch targets on mobile. Text links inside rows are at least 24px high.
- **Focus:** 2px ink outline, 2px offset, on everything focusable, including path nodes.
- **Motion:** one animation in the whole product. When someone selects a finding, the marker stroke draws from the first
  to the last cited transfer, once, in 500ms. First paint always shows the finished path. With
  `prefers-reduced-motion` the marker appears complete. Nothing else moves: the view cross-fade goes too.
  A busy trace shows words and a static state, not a spinner.

## 5. EvidencePath

A React SVG component. It lives in `src/EvidencePath.jsx`; its data comes from pure functions in `src/evidence.js`.

```
buildPath(report, { finding, expanded }) -> { root, onChain, nodes, links, groups, hiddenCited, reached, capped, cut, notShown }
<EvidencePath path report selected onSelect title aside controls note onOpenGroup onExpand onShowFinding showKey label />
```

**Drawing rules**

1. **Columns are hops**, left to right. Lines are horizontal and vertical only, so branches never cross at an angle.
2. **Branches run in time order**, from the earliest transfer to the latest.
3. **Each segment carries** its amount and, after the first hop, the time since that asset last arrived ("after 59 s"),
   counted from every transfer in the case. It is shown only when that arrival is on a line into the sender,
   and from a capped copy only when a finding cites it; otherwise there is no delay. With a finding selected, its links show only what it cites.
4. **Text never scales.** The component measures its container and lays out in real pixels.
   A delay with no room beside its amount goes above it. Below 480px, or when a column gap falls below 172px, it switches to a vertical tree with the same content. Each branch takes three lines: hop 1 address
   with its amount, hop 2 address with its amount, then the delay on its own line. Put on one line, they collide at 390px.
5. **Converging branches join.** In real case 3, eight cited wallets pay the same address. They meet at one node.
   When a payer has other lines too, the shared address is drawn again instead ("also on this path"), so no two amounts share a line.
   Someone who paid the wallet and also paid others gets a second stop, marked "paid in", for those other payments.
   Someone the wallet never paid, who paid an address on the path, is marked "another payer" and has no line back to the wallet.
6. **Edges come from `finding.evidence`** (`tx_hash, from, to, asset`), not from `graph.edges`, because live responses can drop
   cited edges from the graph. Highlighting uses that full key. Matching on the hash alone, as today, lights up
   uncited transfers in real case 3.
7. **Gaps are shown, never invented.** In real case 1 no displayed transfer joins the traced wallet to `0xca55…`. That
   segment is dashed and reads "no link in this copy", and the footer says how many transfers the copy keeps. When only part of a finding is unlinked, the footer says "part".
8. **No recorded payment, no destination.** For an entity hit with no `first_exit_tx` (five of seven in real case 1, the
   only one in real case 3), no payment above zero was seen to reach it after the wallet's first transfer out. It is
   listed in those words, never drawn as a place money went, and only called a payer when a displayed transfer shows it.
9. **Many branches:** when a hop has more than 10, show 10: the way to the selected finding first, then its other addresses, then those the money moved on from, then the earliest, then
   "Show N other cited addresses", which expands in place. N counts addresses not drawn yet. When only repeat stops are
   hidden it reads "Show every cited transfer".
10. **Uncited addresses** are grouped per hop as "+N other addresses seen at hop N", which opens the full graph
    at that hop. A hop is where an address was first seen, not proof that money got there.
11. **Etherscan links only when `case.kind === "real"` or `case.source === "etherscan-v2"`.** Synthetic hashes look valid
    but do not exist on chain, so they stay plain text with a copy button.
12. **Keyboard and screen reader:** each address in a finding is one focusable control; its name says who paid it, how much and how soon. The figure has
    a caption, and the findings list carries the same facts as text.

13. **A token's contract is never cut.** Names are shortened to 12 characters and blanks show as "?". When a label still does not
    fit, it drops the name and keeps the contract, then falls back to "1 transfer". In the token list and an opened finding the contract is a reference of its own, copied and
    read in full, because two tokens can share both a name and a shortened contract.
14. **The marker is also said in words:** the key in both graph views, and "In the open finding" on timeline rows.
15. **A tall figure stays reachable.** When it is taller than the window, "Show it on the path" scrolls to the marked line. In one
    column, "Show the finding" leads back.

The key sits in the figure's footer strip, outside the drawing, so it cannot cover a node.

## 6. Overview

```
1440
+------------------------------------------------------------------------------+
| [mark] ChainTrace                         Overview  Workspace  Methodology   |
+------------------------------------------------------------------------------+
| Follow stolen Ethereum      +----------------------------------------------+ |
| from one wallet,            | One wallet's money, 22 Oct 2017  Cached real | |
| transaction by              |----------------------------------------------| |
| transaction.                | Traced wallet      Hop 1             Hop 2   | |
|                             |            +-15 ETH---o-14.9996 after 1m37s-o| |
| ChainTrace reads a wallet's |            +-15 ETH---o-14.9996 after 1m15s-o| |
| outgoing transfers...       |  [#]=======+ ...                             | |
|                             |            +=15 ETH===O=14.9996 after 59 s==O| |  <- marker
| [0x wallet address ][2 hops]|            +-...                             | |
| [Trace wallet]              |----------------------------------------------| |
| [Open a real case]          | What is highlighted. Whose label it is.      | |
| Other cases: Real 1 ...     +----------------------------------------------+ |
|------------------------------------------------------------------------------|
| How one finding is checked                                                   |
|  The rule                 |  The two transactions    |  What it adds         |
|  At least half of the     |  In   0x004163bf…  15    |  Alone 11 of 100: a   |
|  money leaves within      |  Out  0xfb8f97c0…  14.99 |  lead, below 40.      |
|  10 minutes.              |  59 seconds apart        |  With 8 others: 61.   |
|------------------------------------------------------------------------------|
| It misses most darklisted wallets                                            |
|  Of 50 darklisted wallets, it flagged 8.   |  Of 10 wallets it flagged,      |
|  [8|      29 sent money, missed | 13 never  |  8 were darklisted.             |
|   sent any]                                |  [8 darklisted | 2 controls]    |
|  Recall 0.16                               |  Precision 0.80                 |
|  Live runs table (current, previous)       Synthetic run, separate, labelled |
|------------------------------------------------------------------------------|
| What it cannot tell you          | Next to closed tools                      |
|------------------------------------------------------------------------------|
| Read the paper (PDF)   Read the code       Made by Mudassar Hussain ...      |
+------------------------------------------------------------------------------+

390
[mark] ChainTrace
Overview  Workspace  Methodology
Headline (33px)
Lead paragraph
[0x wallet address            ]
[2 hops][     Trace wallet     ]
[       Open a real case       ]   <- still above the fold at 844px
Other cases: Real 1, ...
+ figure, vertical tree -------+
| [#] 0x008f…eedc              |
|  +-o 0x865c…6fd8      15 ETH |
|  |  +-o 0xe2ad…  14.9996 ETH |
|  |         after 1 min 37 s  |
|  ...                         |
+------------------------------+
The rule / the two transactions / what it adds, stacked
Recall, then precision, same size, stacked
Results as rows, current live run first, no sideways scroll
Limits, comparison, paper, code
```

- "How one finding is checked" uses the `0x3e93…466b` rapid exit from the same case as the hero.
- Recall and precision have the same size and weight, and recall comes first. Results appear here once and nowhere else.
- Limits, in plain words: slow movers score 0; wallets that never sent money cannot be found; an exchange deposit alone stays
  below 40; Ethereum mainnet only; one mixer or darklist hit reaches exactly 40.
- Comparison: three rows (can you read the method, how much labelled data, whether a result can be repeated) and no vendor names. It says plainly that
  closed tools usually have far more labelled data. The repo has no source for claims about any named vendor.

## 7. Workspace

```
1440
+------------------------------------------------------------------------------+
| header                                                                       |
| [0x address                  ][2 hops][Trace wallet]     [Real case 2   v]   |
|------------------------------------------------------------------------------|
| (partial-trace warning, full width, only when partial)                       |
| +---------------------------------------+  Flagged. Eight addresses passed   |
| | Evidence path    Show all | All 22    |  this money on within ten minutes. |
| |---------------------------------------|                                    |
| |  Traced wallet    Hop 1       Hop 2   |  61 of 100                         |
| |          +--------o-----------o       |  [===========|=======        ]     |
| |  [#]=====+========O===========O       |         flagged from 40            |
| |          +--------o-----------o       |  Scope note. Darklist-label note.  |
| |---------------------------------------|  9 findings                        |
| | [#] traced  o address  +5 others      |  Rapid exit by 0x3e93…    Medium   |
| +---------------------------------------+    In  0x004163bf…  15 ETH         |
|   (stays in view while the right column   |    Out 0xfb8f97c0…  14.9996 ETH  |
|    scrolls with the page; no inner        |  Rapid exit by 0x865c…  Medium   |
|    scroll boxes)                          |  Timeline / Wallet / Tokens      |
+------------------------------------------------------------------------------+

390
header, form, case picker
partial warning (if any)
Verdict -> score bar -> notes -> findings (each opens its transactions)
Evidence path (vertical tree)
Timeline -> wallet details -> tokens
```

- **A trace that finishes while someone reads another view** leaves them there and shows a notice with a link.
- **Saved cases** open with the button beside the list, because arrow keys change a closed list.
- **Verdict:** one sentence built from the score, the threshold and the leading finding. The old "HIGH EXIT RISK" bands go: they
  change at 20, 50 and 75 and ignore the real line at 40. The threshold comes from the live run for real and live
  cases, and from the synthetic run for synthetic ones.
- **Selecting a finding** marks its exact path and shows its transactions. The path and the list control each other.
- **All addresses** switches the same frame to the Cytoscape graph. It opens at a readable zoom and pans instead of
  shrinking. Hops with many addresses start grouped, and an opened address shows its lines only when selected.
- **Durations** read "49 days 11 h", with "4,276,479 seconds" on hover, focus and in the opened row. The backend sentence is
  reformatted for display, never edited at the source.
- **Addresses** show first 4 and last 4 characters. The full string is on focus, in the opened row and on copy.
- **Token lists** come last. ETH first, then the rest behind "Show 38 other tokens".
- **Traced wallet**, not "Seed / victim": in all three real cases the seed is the darklisted address, not a victim.

| State | What the person sees |
|---|---|
| No case yet | "Paste a wallet address or open a case", plus the six cases. The Workspace tab is always reachable |
| Tracing | "Tracing 0x… to 2 hops. This can take up to a minute." The old case is hidden, not dimmed under a new address |
| Invalid address | Message at the field: "0x followed by 40 hex characters". Focus stays in the field |
| Request failed | The existing plain-language message at the form, with "Try again" and "Open a real case". The case heading always names the wallet actually shown |
| Partial | The existing `partialSummary` sentence in a bordered notice above the verdict, plus "score covers only what was fetched" |
| No findings | "No outgoing laundering pattern found. This is not a clean bill of health." The path shows the traced wallet and grouped neighbours |
| No activity | "This wallet has no outgoing transfers in the data we read." |

## 8. Methodology

```
1440                                               390
How a flag is made                                 same order, one column,
Lead: four rules, one score, every step checkable  diagrams as vertical trees
---------------------------------------------
Fan-out            | [EvidencePath diagram]
rule in words      | caption: real or synthetic
exact thresholds   |
when it is ignored |
---------------------------------------------
Peeling chain      | [diagram]
Rapid exit         | [diagram]
Entity match       | [diagram]
---------------------------------------------
From findings to a score
  weights table, formula, one worked example (real case 2 = 61)
How far a trace reads        What is noted but not scored
Link to results on the overview (no numbers repeated)
```

- Diagrams use committed cases and say which: fan-out and rapid exit from **real case 2**; peeling chain and entity match from the
  **synthetic** cases, labelled "Synthetic example, not on chain".
- Each rule states the exceptions found in the audit (section 10).

## 9. Borrowed and rejected

I reviewed the live Datum page at 1440, 768 and 390px, and its MCP prompt. The page states an MIT licence. No code, CSS,
artwork or text is copied.

| Borrowed from Datum | Here |
|---|---|
| One central technical figure, reused through the page | EvidencePath on all three views |
| Controls attached to the figure's own frame | Finding selection, "All addresses" and the key sit on the frame |
| Figure stays in view while detail scrolls | Workspace on desktop |
| A meter against a target | Score bar with the line at 40 |
| Large headline, quiet body, mono for data | Section 3 |

From **Credence** (the one better match for tone in the same library): a flagged item marked inside its own document, status as plain words,
and samples labelled as samples.

| Rejected | Why |
|---|---|
| Datum's name, copy, statistics, Syne type and green palette | Its identity, invented numbers |
| Line grid, colour washes, blurred header | Banned: grid backgrounds, gradients, glass |
| `SPATIAL GPU PROFILER`, `02 //`, `STAGE // 01` | Banned: eyebrow labels, numbering |
| Boxed panels in a boxed bench, status chips, marquee, count-ups | Banned |
| WebGL slab stack, tilt, scroll-driven motion | 3D, and motion that explains no money movement |
| Credence's navy bands, letter stack, lead form | Wrong tone, not this product |

## 10. Corrections to today's copy

The audit found these on screen now. The redesign fixes them in the front end only.

| On screen today | What the code says |
|---|---|
| "up to 10 pages of 1,000 rows" | Live traces read 5, 2 and 1 pages by hop (`backend/fetcher.py:76`) |
| Medium "scores 12", high "scores 25" | Depends on confidence. A rapid exit adds 11 or 9; an 8-way fan-out 22 |
| "~6,500 public labels" | The repo ships 20 entries (4 mixer, 3 bridge, 13 DEX). Darklists are a separate download and `vercel.json` never fetches them |
| Exchange matches shown as a working feature | The rule exists, but the shipped registry has **no exchange addresses** |
| Rapid exit, short version | Also needs: outflow at most 1.5x inflow, half of inflow from the traced wallet, direct recipients only |
| Peeling chain "2 or more steps" | One step at the depth limit is also reported, as low severity |
| Hero graph | Random dots. Replaced by real case 2 |

## 11. Files and ownership

**Phase 3, lead only, then frozen:** `main.jsx`, `App.jsx`, `BrandBar.jsx`, `Footer.jsx`, `Logo.jsx`, `format.js`, `stats.js`,
`evidence.js`, `rules.js`, `links.js`, `EvidencePath.jsx`, `TraceForm.jsx`, `base.css` (all new), `index.html`, `public/**`.
`motion.js` is gone: its only job was the view cross-fade.

- `base.css` holds tokens, fonts, reset, header, footer, form controls and EvidencePath. `styles.css` is split and deleted.
- `rules.js` holds rule thresholds and weights **for display only**, each with its `backend/` file and line. Nothing in
  `research/results` exports them, so this is the one hand-copied list. The Phase 6 truth reviewer checks every line.
- `stats.js` gains the counts behind recall and precision, read from `live_metrics_v2.json`.
- `format.js` gains `humanDuration` and `readableText`. Tested functions keep their behaviour.

**Phase 4, one owner per file:**

| Agent | Owns |
|---|---|
| Workspace | `Graph.jsx`, `Panel.jsx`, `workspace.css` |
| Overview | `Landing.jsx`, `ResultsTable.jsx`, `overview.css` |
| Methodology | `Methodology.jsx`, `methodology.css` |

**Phase 5, lead:** delete `FlowCanvas.jsx` once `Landing.jsx` no longer imports it, and other dead code.
`api.js` and `exportReport.js` do not change. `sanitize.js` has one security fix, found in review: `assetLabel` read a token
named `ETH:` as real ETH. The contract is now taken after the last colon, and names are shortened and shown without blanks.

**Constraints for every builder**

- Components stay flat in `src/`. The security test scans only that folder, so a subfolder would escape it. It matches
  plain text, comments included: never write a banned sink name, even in a comment.
- `format.js`, `sanitize.js`, `exportReport.js`, `evidence.js` and `rules.js` run in plain Node: explicit `.js` imports, no JSX, no JSON imports.
- `openFinding` is an index into `report.findings`. Sorting for display must keep the original index.
- No inline `style=`. Computed bar widths use SVG attributes.
- The dev server sends no CSP. Check the CSP against the production build served with the `vercel.json` headers.

## 12. Known limits of this direction

- **Case 1 will show a dashed gap.** That is accurate, but it is not a flattering path.
- The results sit in the third section of the overview in large type and say the tool misses 42 of 50. That is intended.
- The marker is a strong yellow. If it is used anywhere beyond the path and its hashes, the idea stops working.
