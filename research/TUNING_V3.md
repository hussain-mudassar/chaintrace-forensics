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

## 2. Starting point, clean labels (old code and current code alike)

| Tune split, threshold 40 | Caught | False alarms |
|---|---|---|
| Old code (cb2eb38) | 1 of 50 (2%) | 1 of 45 (3 controls that are hubs left out) |
| Current code, before any new rule | 1 of 50 (2%) | 1 of 45 |

The earlier tune recall of 0.22 came almost only from darklisted counterparties, that is, from the answer key.

A second set of controls was then drawn for tuning, `quiet_controls_tune.json`: 100 wallets that sent 1 to 100
transactions. It was decided on before the new rule was scored on it, because the tune controls are nearly
all very active and cannot show how often a rule flags quiet ordinary people.

## 3. What the misses look like

After the new rule, the 50 darklisted tune wallets divide as follows:

| Group | Wallets |
|---|---|
| Caught at 40 | 16 |
| No transaction at all in the lists that are read | 8 |
| Has rows, but nothing of value ever left | 6 |
| Only tokens left | 1 |
| Paid by one or two senders, passed on | 10 |
| Paid by three or more senders, split over several recipients | 9 |

The first two missed groups (14 wallets) cannot be found by any rule about outgoing money.

## 4. What was tried

Measured with the first version of the rule; section 6 has the final one.

| Candidate | Darklisted | Active controls | Quiet controls | Decision |
|---|---|---|---|---|
| Collect and sweep: 3+ senders, one recipient, ETH | 16/50 | 0/45 | 1/100 | **added** as `COLLECT_SWEEP` |
| Same, up to two recipients | 19/50 | 1/45 | 3/100 | rejected: 3 more hits, 3 more false alarms |
| Same, 2+ senders, one recipient | 18/50 | 0/45 | 4/100 | rejected: also fits a person's own wallets |
| Same, 2+ senders, up to two recipients | 23/50 | 1/45 | 10/100 | rejected: one in ten quiet wallets flagged |
| Same for tokens too | 17/50 | 8 of all 48 | not run | rejected: tokens leave through ordinary swaps |
| Token pull | 0/50 | 5 of all 48 | not run | rejected: no darklisted wallet showed it |
| Seed pass-through, short life | - | - | - | rejected: describes many ordinary one-use wallets |

Five-fold cross-validation (20 repeats) that saw only the split's own controls nearly always chose "2+ senders, up to two
recipients" (recall 0.47, false-positive rate 0.04, the wallet flagged by older rules included). Only the quiet wallets
showed that this version flags one in ten of them. The strict version gives up that recall on purpose. The recipient
must not be a contract, a hub or a known entity, so that a deposit address forwarding to its exchange is not flagged.

**Scoring change.** Repeated fan-out, peeling or rapid-exit findings now count once per rule, except rapid exits by
recipients of one unusual fan-out of the traced wallet. A quiet wallet that pays exchange deposit addresses used to
collect many "rapid exits" that added up to a flag. With the old rules, 7 of the 100 quiet wallets were flagged.

## 5. Threshold and final tune numbers

F1 is the same (0.478) from 25 to 40 and lower elsewhere within the allowed false-positive rate. The tie goes to the
higher threshold, so it stays at **40**.

| Tune, threshold 40, clean labels | Caught | False alarms, active | False alarms, quiet |
|---|---|---|---|
| Old rules | 1/50 | 1/45 | 7/100 |
| New rules, first version | 16/50 | 1/45 | 2/100 |

These numbers were used to choose the rule, so they are optimistic. Only the held-out result counts. The old-rules
figure for quiet wallets was scored on graphs traced by the current code.

**Known weakness.** Anyone who collects ETH from three or more people and sends it to one ordinary wallet looks the
same: a group gift, a small shop, or an exchange deposit address whose exchange wallet was not recognised as busy.

## 6. Corrections after an independent review, before the held-out run

A reviewer who did not write the code found cases where the rule fired without knowing enough. Fixed, each with a test:

- The recipient must have been looked at (code and history read). Before, an unread address passed as ordinary.
- No finding if the wallet's own history is incomplete (page cap reached, or internal transactions not read).
- The main ETH recipient is always looked at, even if junk tokens fill the list of recipients.
- The recipient does not count as one of the three senders.
- One 95% test (sent on to the address, of all ETH collected) replaces two that multiplied to 90%.
- Rapid exits count separately only if the traced wallet's own payments form the fan-out.

| Final version, threshold 40, clean labels | Caught | False alarms, active | False alarms, quiet |
|---|---|---|---|
| Old rules | 1/50 | 1/45 | 7/100 |
| **New rules** | **17/50** | **1/45** | **1/100** |
| New rules with 2+ senders | not used: 2 more hits | 1 more | 3 more |

F1 is 0.500 from 25 to 40, so the threshold stays at 40. Cross-validation of the sender count with both control groups
gave recall 0.35 and a false-positive rate of 0.04; it chose 2 senders in 78 of 100 folds and 3 in 22. Three was kept
for the fewer false alarms. Misses: 14 wallets where nothing of value left, 1 with tokens only, 10 paid by one or two
senders, 8 split over several recipients.

No rule, label or threshold changes after this point.
