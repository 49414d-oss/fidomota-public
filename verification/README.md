# Verification

This directory hosts externally reviewable verification
procedures, evidence packages and, where approved, portable verifier
implementations.

## Published Packages

| Package | Contents |
| --- | --- |
| [Mission-001 — Dual Finality](mission-001/README.md) | Acceptance record, public acceptance-evidence extract and SHA-256 manifest for the Mission-001 target batch: `DUAL_FINALITY_MATCHED`; [verifier-assurance subpackage](mission-001/verifier-assurance/README.md) with official RISC Zero cross-verification and rebuild comparison (`ASSURANCE_PARTIAL`) |
| [M1 — Arc Testnet compatibility](m1-arc-testnet/README.md) | Standalone read-only verifier, expected values, contract artifacts, recorded output and Arc–Sepolia compatibility report for three synthetic Arc Testnet anchors |
| [M2 — Payer-controlled USDC settlement reference](m2-arc-testnet/README.md) | Reference settlement contract source, 41 offline Foundry tests and SHA-256 manifest; Arc Testnet payout and timeout refund evidence in [public evidence](../evidence/README.md) |
| [M3 — Real pipeline batches on Arc](m3-arc-testnet/README.md) | Standalone read-only re-verifier, three real pipeline batch files with descriptors, expected values, a tampered batch, recorded output and SHA-256 manifest: the batch roots recomputed from the files match their Arc Testnet anchors without the operational database, and the tampered batch is rejected |
| [M4 — Verifier](m4-verify/README.md) | Read-only verifier (Python 3 standard library) with trust policy, targets, a recorded live run for offline replay, verification guide, the whole reproduction (`tests/reproduce.sh`), tests of the verifier and SHA-256 manifest: for real pipeline batch 5643, the batch root recomputed from the batch file, its Arc Testnet FAST anchor, its RISC Zero receipt verified with a re-verifier you build from pinned source, its Ethereum Sepolia DEEP anchor and the binding between them; the M2 settlement deposits as a separate reference; batches 5641 and 5642 and the tampered batch for the FAST anchor only |
| [M4 — Batch 5643 evidence](m4-batch-5643/README.md) | The five evidence files of real pipeline batch 5643, unchanged (receipt wrapper, ZK receipt anchor payload, FAST anchor evidence, envelope, acceptance record), with README and SHA-256 manifest |

Each package states its own scope and limitations.

The M4 verifier checks real pipeline batch 5643 from its batch file to
its Arc and Sepolia anchors. For batch 5641, the Mission-001 batch,
it checks the FAST anchor only. Independent reproduction of the M4 verification by an external
reviewer is the next step.

Isolated LC1 Writer tests are internal component-validation evidence,
not proof of production operation or independent trust finality.

## Publication Requirements

Each verification release should identify:

- Inputs and expected outputs
- Reproducible execution instructions
- Artifact integrity and provenance
- Cryptographic assumptions
- Trust and authority boundaries
- Positive and negative test cases
- Explicit limitations

Only approved, release-safe artifacts may be added here.
