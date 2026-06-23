---
title: "Attention Is All You Need"
authors:
  - "Ashish Vaswani"
  - "Noam Shazeer"
  - "Niki Parmar"
  - "Jakob Uszkoreit"
  - "Llion Jones"
  - "Aidan N. Gomez"
  - "Lukasz Kaiser"
  - "Illia Polosukhin"
year: 2017
venue: "NeurIPS"
doi: "10.48550/arXiv.1706.03762"
url: "https://arxiv.org/abs/1706.03762"
pdf: ""
tags:
  - transformers
  - attention
  - nlp
  - foundational
status: deep-read
rating: 5
date_added: 2026-05-20
date_read: 2026-05-15
---

# Attention Is All You Need

## TL;DR
Introduces the Transformer, a sequence-to-sequence architecture built entirely from self-attention, removing recurrence and convolutions while improving translation quality and training speed.

## Key findings
- A pure attention-based encoder–decoder beats prior RNN/CNN baselines on WMT'14 EN-DE and EN-FR translation.
- Multi-head self-attention lets the model attend to different representation subspaces simultaneously.
- Removing recurrence makes training parallelizable, dramatically reducing wall-clock time on modern hardware.

## Methods / approach
Encoder–decoder stack of N=6 layers each, with scaled dot-product attention, multi-head attention, position-wise feed-forward networks, residual connections, and sinusoidal positional encodings. Trained with Adam + warm-up schedule.

## Notes & quotes
> "We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely." (abstract)

- The scaling by 1/sqrt(d_k) in attention is crucial — without it, softmax gradients vanish for large dimensions.
- Positional encodings are sinusoidal rather than learned to allow extrapolation to longer sequences (in practice this generalization is limited).

## Why I care
This is the foundation for nearly all modern LLMs. Cite when explaining why I use a transformer backbone, or when discussing the trade-offs vs. RNNs/SSMs.

## Open questions / critiques
- Quadratic memory in sequence length — addressed by later work (FlashAttention, sparse attention, SSMs).
- Sinusoidal positional encoding has been largely replaced by RoPE / ALiBi in modern systems.

## Related work
- Bahdanau et al. 2014 — attention for translation (precursor)
- Su et al. 2021 — RoPE
