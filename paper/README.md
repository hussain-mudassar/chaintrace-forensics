# ChainTrace — Technical Report

`ChainTrace_Study.tex` is an IEEE two-column conference paper (`IEEEtran`, 4 pages). Figures are read from `figures/`.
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

The evaluation uses the **synthetic** benchmark (`python -m research.benchmark --synthetic`, seed 20261210).
Regenerate the numbers and figures with `python -m research.benchmark --synthetic && python -m research.generate_figures`.
Results: precision 0.89, recall 0.57, F1 0.69 on 60 simulated wallets — **synthetic, live validation pending**.
The synthetic benchmark models a three-hop horizon (`TRACE_HOPS = 3` in `research/benchmark.py`); live traces in the
tool are limited to 1–2 hops, and Section IV says so.
After a `--live` run, update Section IV and Table I to match the new `research/results/summary_stats.json`.
