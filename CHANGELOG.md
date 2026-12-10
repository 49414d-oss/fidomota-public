# Changelog

Published documents and verification packages in this repository are living documents. Each change is recorded here. Recorded verification results are never edited after publication; a correction appears as a new version.

## M2 Arc Testnet demonstration — 2026-12-09 to 2026-12-10 (UTC)

Added:

- [Public evidence](evidence/README.md): the evidence-bound payout of Deposit 1 (December 9) and the timeout refund of Deposit 2 (December 10) on Arc Testnet, with payer deposits approved in a Circle user-controlled wallet and release and refund sent as separate contract calls; transaction links, observed balance and state changes, Explorer captures, an [index](evidence/INDEX.md) and a SHA-256 manifest.

Changed:

- [README](README.md), [roadmap](roadmap/FIDOMOTA_DEVELOPMENT_BUSINESS_ROADMAP.md) and [verification index](verification/README.md): M2 status.

The [M2 reference package](verification/m2-arc-testnet/README.md) is unchanged. Its closing paragraph described the demonstration as planned; the results are in [public evidence](evidence/README.md).

## M2 v0.1 — 2026-12-08 (UTC)

Added:

- [M2 rule specification](specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md) v0.1: custody, refund, timeout, dispute and authorization rules of the M2 reference settlement contract, with the test identifiers that cover each rule.
- [M2 reference package](verification/m2-arc-testnet/README.md): settlement contract source, 41 offline Foundry tests, Foundry profile and SHA-256 manifest.

Changed:

- [M2 architecture](architecture/M2_EMBEDDED_FINANCE_AND_PROGRAMMABLE_SETTLEMENT.md) v0.1: aligned with the implemented reference. The payer designates the verifier at deposit; registration makes a deposit PAYABLE and release and refund are separate permissionless calls; the contract has no admin, upgrade or discretionary withdrawal; Merkle inclusion, on-chain proof verification and independent verifier networks are listed as future options; done and planned items updated.
- [README](README.md), [roadmap](roadmap/FIDOMOTA_DEVELOPMENT_BUSINESS_ROADMAP.md), [specifications index](specifications/README.md) and [verification index](verification/README.md): M2 status and links.

Next: the recorded Arc Testnet payout and refund through Circle Wallets, added to the M2 reference package after execution.
