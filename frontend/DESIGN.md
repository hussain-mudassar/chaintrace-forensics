# ChainTrace front end: design direction

Status: built on `claude/optimistic-brahmagupta-krisvb`. It replaces the Eclipse theme. The rules about data, honesty, accessibility and security are kept
in sections 7 to 10.

## 1. The idea

**Follow the money, block by block.** The hero is a chain of glass blocks full of binary, and the binary is real: the transaction hashes of the saved case
`real_2_008f3db1`. The page around it follows the Clearwater template (Open Landing): big headlines, pill buttons, rounded cards, and light and dark sections
in turn. None of Clearwater's photos, name or text is used.

A visitor should think "this is impressive" within five seconds, understand what ChainTrace does, and trace a wallet.
Users: scam victims, investigators at small exchanges, security researchers. Tone: confident, short, plain, checkable.

## 2. Colour

Tokens are in `base.css`. Light is the default; `.dark` redefines the same names and sets `color` itself, because an inherited colour is already computed.

| Token | Light | Dark | Role |
|---|---|---|---|
| `--page` | `#F7F8F4` | `#071D29` | Section ground. White, mist `#EEF4F3` and navy `#092C3A` are the variants |
| `--panel` | `#FFFFFF` | `#0D3342` | Cards, the evidence path, tables |
| `--ink` | `#183540` | `#FFFFFF` | Text, cited lines |
| `--slate` | `#4F646B` | `#B8CFD3` | Secondary text. Darker than Clearwater's grey, which fails 4.5:1 |
| `--accent` | `#08758A` | `#8BE9F4` | Links, small labels, focus ring |
| `--line` | `#668089` | `#6D97A3` | Control borders, uncited lines and nodes |
| `--marker` | `#B5E6EE` | `#0E5C6E` | Band under a cited line or hash |
| `--critical` `--high` `--medium` `--low` | `#B3261E` `#964600` `#6B5400` `#4F646B` | `#FF9D8F` `#FFB27D` `#F0D574` `#B8CFD3` | Severity word |

Fixed: near-black `#040C0E`, cyan `#26B6CB`, ice `#8BE9F4`, amber `#FFB763`. **Amber is only for the main button and small accents** (the eyebrow dash, 01 to 04).

- Text contrast is at least 4.5:1, large text 3:1.
- **Severity is always the word.** Colour only supports it.
- **A cited line is never shown by colour alone:** it is darker, 2.25px and has a band. An uncited line is grey and 1.25px.
- **Address type is a shape plus a word:** filled square = traced wallet, open circle = address, open square = known entity.

## 3. Logo

Two rounded blocks, lower left and upper right, whose chain tails reach for each other without touching. Stroke 40 on a 512 field, round ends. One gradient
across the whole mark, `#00F2FE` to `#4FACFE`, eased in the middle by `#37C1FE`.

- `Logo.jsx` and `public/chaintrace-mark.svg` hold the same geometry. In the header and footer it sits on a navy tile with a thin cyan border, tilted by -8 degrees.
  On hover the two blocks move towards each other and spring back.
- `favicon.svg` has the tile without the tilt. A media query inside the file shows a bolder cut without the inner cube lines at 24px and below.
  `favicon-16.png`, `favicon-32.png` and `apple-touch-icon.png` are rendered from the same drawings.

## 4. Type

Self-hosted in `public/fonts/`, all SIL Open Font License 1.1, with their licence texts. Fonts live in `public/`: Vite turns small imported fonts into `data:` URIs,
which the CSP blocks in production.

- **Manrope** 800 for headings and large numbers (`h1` to `h3`, `.display`). **DM Sans** for everything that is read.
- **Atkinson Hyperlegible Mono** for addresses, hashes and amounts.

| Use | Size |
|---|---|
| Hero headline | 6.2vw, 56 to 112px, never more than 13.5% of the height. 10.5vw on phones |
| Section heading | 33 to 56px, line height 1.16 |
| Lead, body, small | 18.5px, 17px, 15px |
| Smallest | 13px: labels, path text, phone captions. Nothing is below it |

**Text never collides or gets cut.** Headings keep a line height of at least 1.08 and a gap below their descenders, the headline is limited by width and height, and the
hero grows with its content instead of clipping it.

## 5. Hero

The photo (`public/hero/blockchain.webp`, with a 1280px and a phone version) shows at once. `src/heroScene.js` then fades in over it. It is plain `three` in its own chunk,
fetched when the browser is idle, so the form never waits for it.

- **Camera.** Its position, turn, field of view and the block spacing were solved from the corners of the blocks in the photo, so the first frame lies on top of it.
  `frame()` reads the photo's own `object-position`, so CSS alone decides the framing of both. Only after the fade does anything move.
- **What is real:** the digits are transaction hashes of `real_2_008f3db1` in binary. Everything else in the scene is decoration and hidden from screen readers.
- **Scene:** four rows of blocks. The first is transmissive glass with a generated environment map; the soft rows use the same shape without refraction. Links are drawn-out
  tori that interlock. All of it is instanced.
- **Light:** its own small pipeline: scene, depth of field at half size, six-step bloom, tone curve. No addon passes, no downloaded maps, no eval.
- **Motion:** the rows travel in a seamless loop and linger with a block in the large position; blocks turn and bob; links sway with a delay; a pulse runs along each row and
  lights the block it reaches; the eye follows the pointer and the scroll.
- **Cost:** pixel ratio at most 2. When most of 40 frames are late the next lighter setting is used, and past the lightest the photo returns. Phones start on a lighter setting.
  It stops off screen, in hidden tabs, and frees its memory on leaving.
- **Fallback:** no WebGL 2, a software renderer, a lost context, data saver or reduced motion: the photo, without an error.

The headline is one sentence for screen readers and loose letters for the eye. The page's gradient sits between the scene and the words.

## 6. Motion

`motion.jsx`: `Spring` (heading words, once, on arrival), `Count` (numbers, once, final width reserved, screen readers get only the final value), `tilt` (cards, mouse only).
The spring is the CSS `linear()` curve `--spring`. Everything is visible without it: elements are hidden only by a class that the script itself adds, and only below the window.

- Paragraphs, forms, addresses, tables and evidence never keep moving.
- The hero scene and the floating headline words move without end; nothing else does. There is no pause button, by the owner's choice: the way to stop them is the system's reduced-motion setting.
- With `prefers-reduced-motion` all of it is off, and the scene is not even downloaded.

## 7. EvidencePath rules (unchanged)

`EvidencePath` draws the exact transfers in all three views. Its data comes from `evidence.js`, which is locked.

1. Columns are hops. Lines are horizontal and vertical only. Branches run in time order.
2. Text never scales. Below 480px, or when a column gap falls below 172px, it becomes a vertical tree. Label sizes (13px mono, 13px sans) are built into the layout
   (`MONO`, `SANS`, `HALF`, `END`), so changing them breaks it.
3. Edges are matched on `tx_hash|from|to|asset`, never on the hash alone.
4. A missing link is dashed and says so. A known address that was never paid is listed, never drawn as a destination.
5. More than 10 branches in a hop fold behind "Show N other cited addresses". Uncited addresses are grouped per hop.
6. Etherscan links only for real or live cases. Synthetic hashes stay plain text.
7. Each address is one focusable control whose name says who paid it, how much and how soon.
8. The highlight is also said in words: the key, and "In the open finding" in the timeline.

**The eclipse** of "A real case" (`eclipse.js`, `Eclipse.jsx`): the disc is the wallet; each ray is one payment out and the payment that followed; angle = time, one turn is 30 minutes;
length = amount. The light is a 2D canvas, and the SVG over it carries every ray and label. It starts as a finished picture; "Replay in real order" plays it once.
A report whose rapid exits span 30 minutes or more, or mix assets, draws no eclipse instead of a wrong one.

## 8. Views

**Overview:** hero; trace; what it does; the eight rules; a real case; why you can trust it; results; three real cases; how it was built; closing call to action; footer.

- Lead with strengths, and keep everything true. Every result has its test size beside it. No invented reviews, users or partners, and no "best", "100%", "guaranteed", "AI-powered" or "open source"
  (the repository has no licence file, so say "public").
- Never call the 88% "accuracy": it is the share of flags in the MEW and Forta test that were listed wallets.
- Both scam lists are quoted, never the better one alone. The bars are drawn on the whole test, so their length is the share that was caught.
- Beside the results stays: "A flag is a lead to investigate, with the transactions to check it." Synthetic results are not on this page.
- The footer names the maker. The note on AI assistance is in the README.

**Workspace:** a dark bar with the form and the saved cases, then cards on cream: evidence on the left, verdict, score and findings on the right, joined by the connector.
`.graph-col` stays a direct child of `.workspace`, and `.panel-rest` (timeline, wallet, tokens) stays outside it, or the sticky figure slides over the timeline; no ancestor gets `overflow: hidden`, and the 1040px breakpoint stays the same in `workspace.css`,
`Graph.jsx` and `Panel.jsx`. Busy, invalid, failed, partial, empty, no-findings and no-activity states keep their words.

**Methodology:** the eight rules, each with one accurate diagram checked against `rules.js`; score; **Full results and scope** (`#full-results`: both lists, the results table, the synthetic run,
how to read recall and precision, the goal that was missed, and what a score does not cover); limits of a trace; unscored notes.

## 9. Locked files

`api.js`, `evidence.js`, `rules.js`, `sanitize.js`, `exportReport.js` do not change for design work. `stats.js` only gains derived values.

## 10. Constraints for every builder

- Components stay flat in `src/`: the security test scans only that folder. It matches plain text, comments included, so never write a banned sink name.
- `eclipse.js` and the locked helpers run in plain Node: explicit `.js` imports, no JSX, no JSON imports.
- `openFinding` is an index into `report.findings`. Sorting for display keeps the original index.
- No inline `style=`. Computed sizes use SVG attributes; the card tilt sets two custom properties. All CSS files load on every view, so class names need a prefix.
- Cytoscape cannot read CSS variables. The colours at the top of `Graph.jsx` must match section 2.
- The dev server sends no CSP. Check the production build with the headers from `vercel.json`.
- Stay on React 18 and plain `three`: current `@react-three/fiber` needs React 19.
- Numbers are imported from `stats.js`, `rules.js` or a saved case. The few that nothing exports (test, request and page counts) are constants in `Landing.jsx`, each with its source line.
