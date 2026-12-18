# Changelog

Published documents and verification packages in this repository are living documents. Each change is recorded here. Recorded verification results are never edited after publication; a correction appears as a new version.

## M4 public verifier and batch 5643 evidence — 2026-12-18 (UTC)

Added:

- [M4 verifier](verification/m4-verify/README.md): read-only verifier `fidomota-m4-verify/1.3-draft` (Python 3 standard library), trust policy v2, targets for batches 5641, 5642 and 5643 and the tampered batch, the recorded RPC answers of a live run of December 18 for offline replay, the verification guide, the whole reproduction (`tests/reproduce.sh`), tests of the verifier and a SHA-256 manifest (`SHA256SUMS` SHA-256 `277bce68c3c0a2e0b5808460a7e48cb8ebe0bd813ba7ba7c06265efc3e7ec513`). For real pipeline batch 5643 it checks the batch root recomputed from the batch file, the Arc Testnet FAST anchor, the RISC Zero receipt with a re-verifier built by whoever verifies, the Ethereum Sepolia ZK receipt anchor and the binding between them; the M2 settlement deposits are checked as a separate reference.
- [Batch 5643 evidence](verification/m4-batch-5643/README.md): the five evidence files of real pipeline batch 5643, unchanged (receipt wrapper, ZK receipt anchor payload, FAST anchor evidence, envelope, acceptance record), with a README and a SHA-256 manifest (`SHA256SUMS` SHA-256 `27278da5226105d5bb1f1f55b45db267ecf85503c3cf2b45ccf30d5ce00917c2`).
- Dev log: [M4 public verifier and batch 5643 evidence](devlog/2026-12-18-m4-public-verifier-batch-5643.md).

Changed:

- [Verification index](verification/README.md): M4 packages.
- [README](README.md): M4 technical progress and next step (external reproduction).
- [Roadmap](roadmap/FIDOMOTA_DEVELOPMENT_BUSINESS_ROADMAP.md): M4 status.
- [Notice](NOTICE.md): publication history for M4.

## M3 public batch re-verification — 2026-12-16 (UTC)

Added:

- [M3 verification package](verification/m3-arc-testnet/README.md): read-only re-verifier, the batch files and descriptors of three real pipeline batches (5641, 5642, 5643), expected values, a tampered copy of batch 5643, the recorded output of December 16 and a SHA-256 manifest (`SHA256SUMS` SHA-256 `9d8d78690c4f3f9d9da19540d776117ce0cf762cf9a6a1bab11e891cc60a4426`). The batch roots recomputed from the files match their Arc Testnet anchors; the tampered batch is rejected.
- Dev logs: [M2 evidence-bound USDC settlement](devlog/2026-12-10-m2-evidence-bound-usdc-settlement-arc-testnet.md), the payout and timeout refund of December 9–10, and [M3 re-verification](devlog/2026-12-16-m3-real-pipeline-batches-reverified-arc-testnet.md).

Changed:

- [Verification index](verification/README.md): M3 package.
- [README](README.md): M3 technical progress and next step (M4).
- [Roadmap](roadmap/FIDOMOTA_DEVELOPMENT_BUSINESS_ROADMAP.md): M3 status, and Pipeline E2E done (batch 5643, December 14).
- [Notice](NOTICE.md): publication history for M1, M2 and M3.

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
