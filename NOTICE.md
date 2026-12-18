# FidoMota — MOTION GATE

## Publication Notice

### Repository Scope

This repository provides public technical documentation and verification information for the MOTION GATE project, developed under the FidoMota brand.

The core engineering implementation is maintained separately in a private repository.

### Publication History

#### October 21, 2026

A documentation correction was approved to clarify test provenance, verification boundaries and operational authority.

The correction did not change the underlying implementation or historical measurements.

The approval did not itself authorize public visibility.

#### October 31, 2026

The repository became publicly accessible on GitHub.

#### November 23, 2026

Publication of the M1 Arc Testnet compatibility verification package: a standalone read-only verifier, expected values, contract artifacts and recorded output for three synthetic Arc Testnet anchors.

#### November 26, 2026

Documentation revision covering the project philosophy, logical architecture, Dual Finality model and current engineering status.

#### November 28, 2026

Publication of the Mission-001 Dual Finality result and its verification evidence package.

The package publishes the original acceptance record unmodified and a field-level extract of the accepted acceptance evidence. The source evidence artifact itself is not published. Its SHA-256 is given as a provenance reference only.

#### December 8, 2026

Publication of the M2 rule specification v0.1 and the M2 reference package: the payer-controlled USDC settlement contract source, its 41 offline tests and a SHA-256 manifest.

#### December 9, 2026

Publication of the M2 public evidence: the evidence-bound payout of Deposit 1 on Arc Testnet, with transaction links, observed balance and state changes, an Explorer capture and a SHA-256 manifest.

#### December 10, 2026

The timeout refund of Deposit 2 was added to the M2 public evidence.

#### December 16, 2026

Publication of the M3 verification package: a read-only re-verifier, the batch files of three real pipeline batches, expected values, a tampered batch, recorded output and a SHA-256 manifest.

The batch manifests are not published, because they hold internal storage paths. Their SHA-256 values are given as provenance references only.

#### M4 Public Verification Release

Publication of the M4 verifier and the batch 5643 evidence: a read-only verifier with its trust policy, targets, a recorded live run, a verification guide, a reproduction script and tests, and the five evidence files of real pipeline batch 5643, each package with a SHA-256 manifest.

The evidence files are published unchanged. The receipt wrapper and the ZK receipt anchor payload are bound by hashes anchored on Ethereum Sepolia, and the payload holds the SHA-256 values of the envelope and of the FAST anchor evidence. The batch 5643 evidence README sets out the exact binding. The receipt wrapper and the envelope contain file paths and host information of the host that produced them.

### Licensing and Contributions

Public accessibility does not automatically grant an open-source license.

No additional redistribution or reuse license is granted merely through publication.

Licensing and contribution policies remain under review.

### Evidence and Verification

Published engineering results describe specific observations and validation outcomes within their stated boundaries.

Public documentation does not constitute independent reproduction of the complete system or a certification of production readiness.

References to Circle Grants milestones describe technical progress obtained before formal grant kickoff. They do not represent grant approval, disbursement or formal milestone acceptance.
