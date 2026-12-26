# ChainTrace — Technical Report

`ChainTrace_Study.tex` is an IEEE two-column conference paper (`IEEEtran`, 6 pages). Figures are read from `figures/`.
A compiled `ChainTrace_Study.pdf` is committed alongside it.

## Build on Overleaf

1. **Upload:** zip this `paper/` folder (it must contain `ChainTrace_Study.tex` and the `figures/` folder),
   then in Overleaf choose **New Project → Upload Project** and select the zip.
2. **Compile:** open `ChainTrace_Study.tex`, set **Menu → Compiler** to `pdfLaTeX`, and click **Recompile**.
   The author block (Mudassar Hussain, PAF-IAST, Rawalpindi) is filled in.
3. **Export:** click the **Download PDF** icon next to *Recompile*, and save the file as `ChainTrace_Study.pdf`.

## Build locally

```bash
cd paper
pdflatex ChainTrace_Study.tex && pdflatex ChainTrace_Study.tex
```

Requires TeX Live with `texlive-publishers` (for `IEEEtran.cls`).

## Data provenance

Two kinds of results, kept apart:

- **Synthetic** (Sections IV-A to IV-F, Tables I–III, Figs. 1–3): `python -m research.benchmark --synthetic`
  (seed 20261210, 60 simulated wallets, assumed behaviour model) and `python -m research.generate_figures`.
  Precision 1.000, recall 0.600, F1 0.750 at risk ≥ 40.
- **Live** (Section IV-G, Table IV, Fig. 4): real addresses traced through Etherscan V2 at 2 hops, without the darklists
  as labels. Fig. 4 is drawn from the tune split only (`research/results/live_tune_v3.json`). Table IV is the held-out
  run, scored once (`research/results/heldout_v3_result.json`; protocol in `research/HELDOUT.md`): recall 0.285,
  precision 0.905, false-positive rate 0.030 (previous version 0.055, 0.379, 0.090). It must not be run again.
