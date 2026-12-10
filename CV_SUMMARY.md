# ChainTrace DFIR — CV Summary

**ChainTrace DFIR — On-Chain Fund-Flow Forensic Analyzer** · Python, FastAPI, NetworkX, React, Cytoscape.js · [github.com/hussain-mudassar/chaintrace-forensics](https://github.com/hussain-mudassar/chaintrace-forensics)

- Built an end-to-end blockchain forensics tool that traces stolen Ethereum funds up to 3 hops from one address. It uses a rate-limited (4 req/s), SQLite-cached Etherscan API V2 client and a React/Cytoscape.js dashboard, and is backed by 96 automated tests (57 of them security regression tests) that run without an API key.
- Designed and formally specified four explainable laundering detectors (rapid fan-out, peeling chain, rapid exit, known-entity match) whose every flag cites exact transaction hashes, timestamps and amounts. Attribution draws on 6,500+ public darklist addresses plus mixer and bridge contracts verified against each project's published deployment files.
- Wrote a 4-page IEEE-format technical report with a reproducible benchmark. On 60 synthetic wallets the engine reached 0.895 precision and 0.567 recall (F1 0.694), and I traced the missed cases to two specific scoring gaps that set the next research steps.

_Note: the evaluation figures come from a synthetic benchmark. Describe them as such if asked, or replace them with results from a `--live` run._
