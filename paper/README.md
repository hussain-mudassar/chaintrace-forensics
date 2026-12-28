# ChainTrace — Technical Report

`ChainTrace_Study.tex` is an IEEE two-column conference paper (`IEEEtran`, 7 pages). Figures are read from `figures/`.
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
  Precision 1.000, recall 0.733, F1 0.846 at risk ≥ 40.
- **Live** (Section IV-G, Tables IV and V, Fig. 4): real addresses traced through Etherscan V2 at 2 hops, without scam lists
  as labels. Fig. 4 is drawn from an earlier tune split (`research/results/live_tune_v3.json`). Tables IV and V are the final
  test, scored once (`research/results/final_v4_result.json`; protocol in `research/FINAL_TEST.md`, all tables in
  `research/FINAL_RESULT_V4.md`): recall 0.458 on MEW and Forta and 0.140 on ScamSniffer, false-positive rate 0.026
  (previous version 0.293, 0.050, 0.032). It must not be run again.
