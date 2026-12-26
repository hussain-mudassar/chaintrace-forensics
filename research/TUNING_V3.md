# Tuning log, third version (tune split only)

Written step by step. Section 1 was fixed before any new tune trace was looked at.

## 1. Fixed in advance

- Data: only `splits.json["tune"]` (50 darklisted, 48 controls). Clean labels (`known_entities.json`, no darklist).
- Threshold rule: the highest tune F1 among thresholds with a tune false-positive rate of at most 10%.
  A tie goes to the higher threshold.
- A new rule needs a reason that does not depend on these wallets, cites exact transfers, and is checked on the
  tune controls. Few parameters, round values. Cross-validation inside the tune split.
- Candidate rules, from how approval phishing and money mules are known to work:
  1. **Token pull**: the traced wallet itself calls a token contract and tokens of *other* wallets move to it
     (`transferFrom`). Ordinary users move only their own tokens.
  2. **Collect and sweep**: many unrelated senders pay the wallet and nearly all of it leaves to very few addresses.
  3. **Seed pass-through**: money leaves the traced wallet itself within minutes of arriving, again and again.
     The existing rapid-exit rule looks only at the next wallet, never at the traced one.
  4. **Short life**: a wallet is funded, used briefly, emptied and abandoned.
