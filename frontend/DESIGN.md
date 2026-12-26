# ChainTrace front end: design direction

Status: built on `redesign/forum`. The earlier white-page direction is retired. Its rules about data, honesty, accessibility, security and
testing are kept in sections 7 to 10.

## 1. The idea

**The eclipse is the evidence.** A wallet is a dark disc: nobody can see inside it. What can be seen is the light around it, the
payments that left. The hero shows one real case that way, without a word about it. "The case" then says what each ray is.

**One idea per section, short text, nothing said twice.** The hero says what ChainTrace does and nothing else.

The look comes from FORUM (Open Landing): near-black olive, khaki rules, dot-matrix headlines, ordered dither, one ivory section and a
list joined to its detail by a line. None of its images, logo, copy, monolith or code is used.

Users: scam victims, investigators at small exchanges, security researchers. Tone: precise, calm, checkable.

## 2. Colour

| Token | Hex | Role | On page | On panel |
|---|---|---|---|---|
| `--page` | `#0E100C` | Page, controls | | |
| `--panel` | `#171814` | A raised surface: selected row, detail pane | | |
| `--wash` | `#22231B` | Hover, empty tracks | | |
| `--disc` | `#050604` | The disc of the eclipse and the logo only | | |
| `--ink` | `#F6F3EA` | Text, cited lines, focus | 17.24 | 16.08 |
| `--slate` | `#D7D1B8` | Secondary text | 12.48 | 11.64 |
| `--accent` | `#B9B28A` | Main button, active tab, logo rim | 8.92 | 8.32 |
| `--line` | `#8C876B` | Control borders, uncited lines and nodes | 5.28 | 4.92 |
| `--rule` | khaki at 34% | Dividers only, never the sole edge of a control | | |
| `--marker` | `#575137` | Band under a cited line or hash. `--ink` on it is 7.18 | | |
| `--critical` | `#F2917E` | Severity word | 8.31 | 7.75 |
| `--high` | `#EBA862` | Severity word | 9.39 | 8.76 |
| `--medium` | `#DCCB6C` | Severity word | 11.66 | 10.88 |
| `--low` | `#D7D1B8` | Severity word | 12.48 | 11.64 |

The ivory section redefines the tokens on its own wrapper and sets `color` itself, because `body` colour is inherited as a computed value:
page `#F6F3EA`, ink `#171814` (16.08), slate `#4A4836` (8.33), line `#77725A` (4.36, borders and shapes only), marker `#E6DFC4`
(ink on it 13.35), critical `#96281B` (7.23), high `#874200` (6.74), medium `#655100` (6.93). Khaki and bone text never sit on ivory.

- **Severity is always the word.** Colour only supports it.
- **A cited line is never shown by colour alone:** it is ivory, 2.25px and has a band. An uncited line is khaki and 1.25px.
- **Address type is a shape plus a word:** filled square = traced wallet, open circle = address, open square = known entity.
- No purple, neon, gradients on controls, glass, shadows or second accent.

## 3. Type

Three self-hosted families, all SIL Open Font License 1.1, licence texts in `frontend/public/fonts/`.

- **Doto** (variable, weight and ROND axes, 5,696 bytes, unmodified from `@fontsource-variable/doto` 6.0.0). Headlines and large numbers only, through the
  `.dots` class, at weight 850 or 900 and 21px or more. It is opt-in, so an address or a verdict sentence never lands in it.
- **Atkinson Hyperlegible Next** for all reading text, forms, buttons, labels and tables.
- **Atkinson Hyperlegible Mono** for addresses, hashes and amounts.

| Use | 1440 | 1280 | 768 | 390 | Face |
|---|---|---|---|---|---|
| h1 | 95px / 0.92 | 84px | 111px | 56px | Doto 850, capitals. 46px at 320 |
| Hero line | 21px | 21px | 21px | 18px | Atkinson 400 |
| Section heading | 63px / 0.95 | 56px | 40px | 40px | Doto 850, capitals |
| Workspace headings | 28px | 28px | 28px | 28px | Doto 850, capitals |
| Workspace score | 76px | 76px | 76px | 64px | Doto 850 |
| Proof, recall, precision figures | large | | | | Doto 850. Recall and precision always the same size |
| Verdict, sub-heading | 30px, 20px | | | 25px, 19px | Atkinson 660 |
| Total in the disc | 34px | 34px | 34px | 25px | Doto 900 |
| Lead | 19px / 1.55 | | | 17px | Atkinson 400 |
| Body | 17px / 1.55 | | | 17px | Atkinson 400 |
| Small text | 14.5px / 1.45 | | | 14.5px | Atkinson 400 |

Capitals are for Doto headlines only and come from CSS, so the text itself stays in sentence case. Nothing renders below 12px. Lines are at most 66ch.
Fonts live in `public/`: Vite turns small imported fonts into `data:` URIs, which the CSP blocks in production.

## 4. Space, rules, controls

- **Spacing:** 4, 8, 12, 16, 24, 40, 64, 96. Content is 1328px at most. Gutter 56px at 1440, 32px at 768, 18px at 390.
- **Grid:** 12 columns with 24px gaps. On the overview every second column starts on it. Sections are 128px apart; limits is a full-width `--panel` band.
- **Corners** are square everywhere. **Rules** are 1px. Sections, rows and panes are divided by rules, not boxed as cards.
- **Controls** are 48px high, with touch targets of at least 44px on phones. The main button is khaki with black text; others are outlined.
- **Header:** the mark and the three views, 72px, opaque and not sticky, because the workspace positions itself against the top of the window. On
  phones it is two rows, so all three views fit at 320px. **GitHub and LinkedIn are only in "About the maker" and the footer.**

| State | Treatment |
|---|---|
| Hover | Outlined control: `--wash` fill. Main button: bone fill. Link: 2px underline. Tab: 1px khaki underline |
| Focus | 2px ivory outline, 2px offset. On a ray, an outlined box around that ray |
| Current view | Bold, ivory, 3px khaki underline, `aria-current` |
| Selected | Filled stops, 3px line and bold label on a ray; band and thick line on the path; `--panel` fill on a row |
| Disabled | `aria-disabled`, bone text, khaki-dark border, no hover |
| Error | Message under the field in `--critical`, 2px border, focus moves to the field |
| Busy, partial, empty, no findings, no activity | Words, as in section 8. No spinner |

## 5. Hero, Trace, The case

**Hero.** It fills the first screen and holds only: the header, "Follow the trail.", "Trace stolen Ethereum, transaction by transaction.", the button "Trace a wallet" and
the eclipse. No form, links, labels, captions or controls, and generous empty space around the words. The button scrolls to Trace and focuses the address field.

- The eclipse is drawn from the real transfers, but here it is artwork: hidden from screen readers, not clickable and not focusable.
- Its light plays once, at three times the speed of The case, and is over within five seconds, because there is no pause button here.
- At 320, 360 and 390px nothing is cut off, and the headline, line, button and part of the eclipse show without scrolling.

**Trace.** What ChainTrace does in one sentence, the form with its errors and messages, three real cases and three synthetic ones under "Not on chain".

**The case.** The labelled eclipse with everything about it: wallet, amounts, delays, cached-case label, how to read it, "Open this finding" and "Replay in real order".
"Show the exact path" opens the same transfers as an EvidencePath, closed at first so that the page does not show them twice.

`src/eclipse.js` turns a report into rays and light (plain functions). `src/Eclipse.jsx` draws them. `data/samples/real_2_008f3db1.json` is the case.

**What is data**

| What is seen | What it is |
|---|---|
| The disc | The traced wallet. Its total is the sum of the eight cited payments |
| A ray, eight of them | One payment out of the wallet and the payment that followed it: one rapid-exit finding |
| Its angle | When the wallet paid. Clockwise from the first payment, one turn = 30 minutes. The uneven gaps are real |
| Length of the inner and outer half | Amount received, amount sent on, on one scale. The glow at its foot follows the first |
| The two open circles | The two addresses, hop 1 and hop 2 |
| Order of the light | The real order, 130 times faster in The case and 390 times in the hero. Light reaches hop 2 after the real delay, on that scale |

**What is decoration, kept faint:** the thin rim that closes the disc, a low even glow behind it, and a fixed grain inside the light. There are no stars.
The dither (8 by 8 Bayer, 2px cells, six tones from `--page` to `--ink`) is a rendering style, not data.

- In The case, hovering or focusing a ray shows its address, amounts, time and delay under the drawing. Pressing it selects that finding, which marks the same transfers on
  the exact path and changes the worked example. "Open this finding" opens it in the workspace.
- **The light** is one 2D canvas, so WebGL is not needed. The SVG on top carries every ray, label and control. Without a canvas nothing is lost.
- **It never delays the form.** The light is worked out when the browser is idle, in slices of about 8 ms.
- **Rays are never missing.** Before the light arrives a ray is dimmer, with its full line and label.
- In The case it starts as a finished picture. "Replay in real order" plays it once, about 14 seconds, and can be paused. It stops off screen and in a hidden tab.
- With reduced motion, or below 768px, both eclipses are finished still pictures and there is no motion button.
- A report whose rapid exits span 30 minutes or more, or mix assets, draws no eclipse instead of a wrong one.

## 6. Motion

Interface changes take 180ms with `cubic-bezier(.16, 1, .3, 1)`. The band runs along the path once when a finding is selected (500ms). The hero light plays once.
Nothing fades or slides in on load or on scroll: first paint shows final content. All of it is off with `prefers-reduced-motion`.

## 7. EvidencePath rules (unchanged)

`EvidencePath` draws the exact transfers in all three views. Its data comes from `evidence.js`, which is locked.

1. Columns are hops. Lines are horizontal and vertical only. Branches run in time order.
2. Text never scales. Below 480px, or when a column gap falls below 172px, it becomes a vertical tree. Label sizes (12.5px mono, 13px sans) are
   built into the layout, so changing them breaks it.
3. Edges are matched on `tx_hash|from|to|asset`, never on the hash alone.
4. A missing link is dashed and says so. A known address that was never paid is listed, never drawn as a destination.
5. More than 10 branches in a hop fold behind "Show N other cited addresses". Uncited addresses are grouped per hop.
6. Etherscan links only for real or live cases. Synthetic hashes stay plain text.
7. Each address is one focusable control whose name says who paid it, how much and how soon.
8. The highlight is also said in words: the key, and "In the open finding" in the timeline. `JOIN_NOTE` describes the line by its look, so its words must match the theme.

## 8. Views

**Overview:** hero; trace; the case; how one finding is checked; results on the ivory section; what was built; limits; comparison; about the maker.

- Each section makes one point, in short text. A number or explanation appears in one section only; others link to it.
- "About the maker" carries the GitHub and LinkedIn buttons.

- The results heading stays "It misses most darklisted wallets". Recall and precision have the same size and weight, recall first.
- Live and synthetic results never share a table, and the synthetic one says so.
- False alarms fell from 43 to 2 of 49 with the current rules, but catches fell from 14 to 8. Never quote one half alone.
- The page keeps saying that 18 test controls had been in the first trial run.
- Say "the source is public", not "open source": the repository has no licence file.
- The maker section follows the README's note on AI assistance and does not claim sole authorship of the code.

**Workspace:** findings list, connector line, evidence. The connector is measured against its own box and touches both ends; FORUM's does not. No dither or decoration
behind data. `.graph-col` stays a direct child of `.workspace`, no ancestor gets `overflow: hidden`, and the 1040px breakpoint stays the same in `workspace.css`,
`Graph.jsx` and `Panel.jsx`. Busy, invalid, failed, partial, empty, no-findings and no-activity states keep their present words.

**Methodology:** the four rules, each with one accurate diagram checked against `rules.js`; score; limits of a trace; unscored notes.

## 9. Files and ownership

| Phase | Owner | Files |
|---|---|---|
| 3, then frozen | Lead | `main.jsx`, `App.jsx`, `BrandBar.jsx`, `Footer.jsx`, `Logo.jsx`, `Eclipse.jsx`, `eclipse.js`, `EvidencePath.jsx`, `TraceForm.jsx`, `ErrorBoundary.jsx`, `links.js`, `base.css`, `public/fonts/` |
| 4 | Overview | `Landing.jsx`, `ResultsTable.jsx`, `overview.css` (hero, Trace and The case are frozen) |
| 4 | Workspace | `Graph.jsx`, `Panel.jsx`, `workspace.css` |
| 4 | Methodology | `Methodology.jsx`, `methodology.css` |
| 4 | Identity | `index.html`, icon and share-image files in `public/` |
| Locked | Nobody | `api.js`, `evidence.js`, `rules.js`, `stats.js`, `format.js`, `sanitize.js`, `exportReport.js`, and everything outside `frontend/` except `paper/`, as the owner set out |

## 10. Constraints for every builder

- Components stay flat in `src/`: the security test scans only that folder. It matches plain text, comments included, so never write a banned sink name.
- `eclipse.js` and the locked helpers run in plain Node: explicit `.js` imports, no JSX, no JSON imports.
- `openFinding` is an index into `report.findings`. Sorting for display keeps the original index.
- No inline `style=`. Computed sizes use SVG attributes. All CSS files load on every view, so class names need a prefix.
- Cytoscape cannot read CSS variables. The colours at the top of `Graph.jsx` must match section 2.
- The dev server sends no CSP. Check the production build with the headers from `vercel.json`.
- Numbers are imported from `stats.js`, `rules.js` or a saved case. The few that nothing exports (pipeline limits, test, review and page counts) are constants in
  `Landing.jsx`, each with its source line.
