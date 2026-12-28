# The final v4 test: two locked sets, scored once

Written before any v4 rule. The runner is `research/final_run.py`; nothing else may open `research/locked/`.

| Set | File | Size | Chosen by |
|---|---|---|---|
| Listed (MEW and Forta) | `locked/listed.json` | 400 | Random order, one wallet per named campaign, contracts included |
| Listed (ScamSniffer) | `locked/scamsniffer.json` | 400 | Random order, contracts removed, no overlap with MEW or Forta |
| Fair controls | `locked/controls.json` | 940 (planned 1,000) | `sample_fair_controls.py`: 840 matched (planned 900), 100 like exchange deposits |

- **Matched** means the same mix of first-active year, activity and receive-only share as the *development* listed
  wallets that have any history and are no contracts (no control is a contract). The draw stops when every place is
  filled or after 3,000 blocks, whichever comes first; places left empty are reported.
  Deviation: stopped after 1,370 blocks for lack of request quota, 60 places empty (`PROGRESS.md`, decision 11). The locked wallets were never used to set these quotas.
- **Kept apart from development.** A wallet is skipped if it shares its first payer or main recipient with a
  development wallet, unless that address is a service (labelled, a contract, or 1,000+ sent transactions).
- **Nothing hard is dropped.** Listed wallets without any transaction, receive-only wallets, contracts and wallets
  whose trace runs out of time all stay in the total. A trace that fails three times counts as not flagged.
- **ScamSniffer** is GPL-3.0, so the file holds positions in the pinned list. The list stopped being updated in
  February 2024. It has no controls of its own: its false alarms are those of the same 940 controls.
- **Same conditions** for both versions: clean labels, 2 hops, 150 wallets, 35 s, 2.8 requests/s, one cache that starts empty.

## Reported, decided in advance

Raw counts; recall, precision and false-alarm rate with 95% Wilson intervals; exact McNemar tests; recall for wallets
with outflows, receive-only wallets, contracts and by first-active year; precision if 1 in 100 wallets were a scam;
the same counts with each rule switched off; the same counts after five cheap evasions (`evasion.py`: sweep split over
three new wallets, three days of delay, 20 dust senders; added before the run, because they hurt the new rules most: ten empty
contract calls, one late payment); wallets newly caught, newly lost and newly false-flagged.

After the run nothing changes: no rule, threshold, label or wallet.
