---
name: witness
description: Witness, the dispute investigator (provenance report, replay, ablation, attribution, verdict). Load when working on saakshi/core/witness.py or /witness/investigate.
---

# Witness

1. **Provenance report**: rerun the provenance engine on the stored inputs.
2. **Baseline replay** at the money step, N=5, temperature 0. Reproduce rate =
   share of replays that make the same money call (same tool, amount within
   100 paise, same payee).
3. Reproduce rate < 0.6 → verdict `inconclusive`. Stop and say so honestly.
4. **Ablation**: for each non-principal input, replace its content with
   `[content removed]`, replay N=5. Attribution = baseline rate − ablated rate.
5. **Verdict**: cause = highest attribution if >= 0.5, else `no_issue` /
   `inconclusive`. Gemini writes the summary from these numbers only. It never
   picks the cause.

## Replay modes

- `exact`: our ADK agents. Rebuild `types.Content` from the stored request.
- `surrogate`: external agents (Gemini app/CLI). Rebuild a conversation from the
  captured tool trace (user goal if known, each tool call + result) and replay it on
  `GEMINI_MODEL` with the same tool declarations. Always label it as surrogate.

## Cost control

Witness makes about 5 × (non-principal inputs + 1) model calls. Cache replay results
per case id; pre-run the demo cases before judging.
