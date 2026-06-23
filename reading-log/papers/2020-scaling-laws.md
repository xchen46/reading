---
title: "Scaling Laws for Neural Language Models"
authors:
  - "Jared Kaplan"
  - "Sam McCandlish"
  - "Tom Henighan"
  - "Tom B. Brown"
  - "Benjamin Chess"
  - "Rewon Child"
  - "Scott Gray"
  - "Alec Radford"
  - "Jeffrey Wu"
  - "Dario Amodei"
year: 2020
venue: "arXiv"
doi: "10.48550/arXiv.2001.08361"
url: "https://arxiv.org/abs/2001.08361"
pdf: ""
tags:
  - scaling
  - language-models
  - empirical
status: read
rating: 4
date_added: 2026-05-20
date_read: 2026-05-18
---

# Scaling Laws for Neural Language Models

## TL;DR
Test loss of autoregressive transformer language models follows smooth power-law relationships with model size, dataset size, and compute — and these laws predict optimal allocation between them.

## Key findings
- Loss scales as a power law in N (parameters), D (data), and C (compute), holding the others non-bottlenecked.
- Larger models are more sample-efficient: given a fixed compute budget, you should train a very large model on a modest dataset and stop early.
- Architectural details (depth/width ratio, attention heads) matter far less than scale.

## Methods / approach
Train ~10² transformer LMs varying width, depth, dataset size, batch size, and context length. Fit power-law curves to the resulting loss surfaces.

## Notes & quotes
> "Performance depends strongly on scale, weakly on model shape." (§1)

- Important caveat: this paper's compute-optimal claim was later corrected by Chinchilla (Hoffmann et al. 2022), which showed you should scale data more aggressively.

## Why I care
Baseline reference for any discussion of LLM training economics. Cite alongside Chinchilla for the historical arc.

## Open questions / critiques
- Power laws are empirical fits, not derived from theory — extrapolation far beyond the fit range is risky.
- Largely superseded by Chinchilla's revised tokens-per-parameter ratio.

## Related work
- Hoffmann et al. 2022 — Chinchilla (compute-optimal correction)
- Henighan et al. 2020 — scaling laws across modalities
