# FidoMota

## MOTION GATE

**Evidence & Trust Infrastructure for Physical Systems**

**Light Proof. Heavy Trust.**

**[Download M4 Verification Package (v1.0 - ZIP)](https://github.com/49414d-oss/fidomota-public/archive/refs/tags/m4-verify-v1.0.zip)**

**[Download M3 Verification Package (v1.0 - ZIP)](https://github.com/49414d-oss/fidomota-public/archive/refs/tags/m3-arc-testnet-v1.0.zip)**

I am building MOTION GATE as evidence infrastructure for physical and digital systems, under the FidoMota brand.

I designed it to transform observations from machines into traceable evidence, cryptographic proofs and verifiable blockchain commitments.

Machines continuously produce data. Receiving data, however, is not the same as possessing verifiable evidence. MOTION GATE is designed to bridge that gap.

## MOTION GATE — End-to-End Dual Finality Achieved

**MISSION-001 SUCCESS — `DUAL_FINALITY_MATCHED`**

November 28, 2026

Mission-001 has carried one operational evidence batch through the complete MOTION GATE lifecycle. The batch was sealed by MerklePress and anchored on Arc. Its RISC Zero proof journal commits to the same batch root, and the proof commitments are anchored on Ethereum Sepolia. Acceptance Verification then bound both lanes to one evidence identity.

| Result | Evidence |
| --- | --- |
| Batch root | `4d1569b7a06031e01e72cdc902ed22d92308c998ea9eeaabaac882a95846d15f` |
| Arc FAST root anchor | [Arc Testnet block 73250345](https://explorer.testnet.arc.io/tx/0x9c8084fdb78334f0300fcd304bebb8ddafeccd756e73f5c1345f4b2370539b96) |
| Sepolia ZK receipt anchor | [Ethereum Sepolia block 12223891](https://sepolia.etherscan.io/tx/0xf3f3984572c14c6cf08455171adbf92fb1d0f28736c40bb54f3fcbeaa25b55d1) |
| Acceptance Verification | `ACCEPTED`; post-run verification passed all seven criteria |
| Batch-root equality | Six representations matched across all 32 bytes |
| Dual Finality | `DUAL_FINALITY_MATCHED`, displayed by the L3 Evidence Explorer |

The acceptance record and a public evidence extract are published in the [Mission-001 verification package](verification/mission-001/README.md). The engineering account is in the [November 28 dev log](devlog/2026-11-28-mission-001-dual-finality-success.md).

## Philosophy

**Observe. Record. Prove. Verify.**

Record observations as observed.

Preserve their integrity.

Make cryptographic claims about the recorded evidence independently verifiable.

Cryptographic evidence establishes specific properties of recorded observations. It does not establish the absolute truth of the underlying physical event.

## System Architecture

```text
Source Observation
        │
        ▼
Native L1 Evidence
        │
        ▼
MerklePress — Sealed Batch Root
        │
        ├── FAST LANE
        │     Arc — Root Anchor
        │     Existence Finality
        │
        └── DEEP LANE
              RISC Zero Full Proof
              Ethereum Sepolia — ZK Receipt Anchor
              Validity Finality
        │
        ▼
Independent Verification
        │
        ▼
Dual Finality
        │
        ▼
L3 — Evidence Explorer
```

MOTION GATE is designed around two complementary verification paths.

**FAST Lane — Existence**

Records the batch root on Arc, establishing a blockchain commitment to the recorded evidence.

**DEEP Lane — Validity**

Generates a cryptographic proof using RISC Zero and records proof-associated commitments on Ethereum Sepolia.

The DEEP commitment must reference the preceding FAST root anchor. Both lanes must correspond to the same batch root.

Independent verification establishes whether the requirements for Dual Finality are satisfied.

Proof verification takes place off-chain. The blockchain contracts record commitments rather than directly verifying the RISC Zero proof.

See [Architecture](architecture/README.md) for the complete logical architecture and finality model.

## Development Status

### Mission-001 — Dual Finality

November 28, 2026

| Engineering checkpoint | Status |
| --- | --- |
| Virtual-device observation intake | Observed in the operational pipeline |
| Native L1 evidence recording | Observed |
| MerklePress batch construction | Observed — batch sealed |
| Arc FAST anchor for the target batch | Finalized; root match verified |
| RISC Zero receipt and journal | Verified; journal bound to the batch root |
| Ethereum Sepolia ZK receipt anchor | Recorded and accepted |
| Acceptance Verification | `ACCEPTED` |
| Dual Finality | `DUAL_FINALITY_MATCHED` |
| L3 Evidence Explorer | Dual Finality displayed for the target batch |

I set Mission-001 to carry recorded evidence for a single operational batch from observation to Dual Finality. That objective has been met.

### Circle Grants — Technical Progress Before Kickoff

The following results were obtained before formal grant kickoff. They describe technical progress only. They do not describe formal milestone acceptance, grant approval or disbursement.

| Proposed milestone | Technical progress |
| --- | --- |
| M1 — Arc Testnet compatibility | The technical success criteria of our proposed M1 milestone have been demonstrated ahead of formal grant kickoff. See the [M1 verification package](verification/m1-arc-testnet/README.md). |
| M2 — Payer-controlled USDC settlement | The reference settlement contract, its 41 offline tests and the settlement rule specification are published (v0.1). See the [M2 rule specification](specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md) and the [reference package](verification/m2-arc-testnet/README.md). On Arc Testnet, the payer approved each deposit with a PIN in a Circle user-controlled wallet; the settlement contract then completed a payout (December 9) and a timeout refund (December 10) through separate contract calls. See the [public evidence](evidence/README.md). |
| M3 — Real pipeline batches on Arc | The technical success criteria of our proposed M3 milestone have been demonstrated. Three real pipeline batches from separate runs (5641, 5642, 5643) were re-verified against their Arc Testnet anchors without the operational database, and a tampered batch was rejected. See the [M3 verification package](verification/m3-arc-testnet/README.md) and the [December 16 dev log](devlog/2026-12-16-m3-real-pipeline-batches-reverified-arc-testnet.md). |
| M4 — Public verification and external reproduction | I have published the M4 verifier and the evidence of real pipeline batch 5643. The verifier recomputes the batch root from the batch file, checks its FAST anchor on Arc Testnet, verifies its RISC Zero receipt with a re-verifier that you build from pinned source, checks its DEEP anchor on Ethereum Sepolia and the binding between the two, and reads the M2 settlement deposits as a separate reference. Its guide says what each check claims and how to reproduce the whole verification. See the [M4 verifier](verification/m4-verify/README.md) and the [batch 5643 evidence](verification/m4-batch-5643/README.md). External reproduction is the next step. |

### Next

I have demonstrated M2 and M3 on Arc Testnet. In M2, a payer-controlled USDC deposit paid out on registered evidence, and a second deposit was refunded to the payer when no evidence arrived by the deadline. For M3, I published a re-verifier that lets anyone check real pipeline batches against their Arc anchors without the operational database.

For M4, I published a verifier, its verification guide and the evidence of real pipeline batch 5643. With them, anyone can check that batch from its batch file to its Arc FAST anchor and its Ethereum Sepolia ZK receipt anchor, using public endpoints and a receipt re-verifier they build themselves.

Next, I plan to have an external reviewer reproduce the M4 verification independently, from the published files only.

See the [Development & Business Roadmap](roadmap/FIDOMOTA_DEVELOPMENT_BUSINESS_ROADMAP.md) for what I am building next and where I am looking for partners.

## Verification Scope

Acceptance Verification is verification separated from evidence production. It is not a third-party audit, and the complete Mission-001 system has not yet been reproduced externally. The recorded assurance class is `SINGLE_PROVIDER_REDUCED`: each chain was read through a single RPC provider. The original Mission-001 receipt was re-verified using a separately implemented verifier based on the official RISC Zero 3.0.5 library, and all receipt and journal bindings matched the accepted evidence. A rebuild from source reproduced the guest ELF, guest binary and image ID exactly; the rebuilt host binary matches byte for byte outside the embedded build path and GNU Build ID field, so the verifier assurance result is `ASSURANCE_PARTIAL` (see [Mission-001 verifier assurance](verification/mission-001/verifier-assurance/README.md)). The Mission-001 observations came from virtual devices, not physical measurements. MOTION GATE is not presented as a production or continuously operated service. See the [Mission-001 verification package](verification/mission-001/README.md#verification-scope) for details. The M4 verifier checks real pipeline batch 5643 through both lanes and, for batch 5641, the Mission-001 batch, the FAST anchor only. It has not yet been reproduced by an external reviewer; its [guide](verification/m4-verify/docs/VERIFICATION_GUIDE.md#13-trust-and-limits) states what it does not claim.

## Application Domains

MOTION GATE is designed for machine-generated observations across domains including:

- Electric vehicles and battery systems
- Energy infrastructure
- Industrial equipment
- IoT and connected devices
- Autonomous systems and machine networks

These are intended application domains, not claims of existing commercial deployments.

## Explore

- [Architecture](architecture/README.md)
- [Specifications](specifications/README.md)
- [Verification](verification/README.md)
- [Examples](examples/README.md)
- [Engineering Dev Log](devlog/)

## Public Repository

This repository provides public technical documentation and verification information for FidoMota and the MOTION GATE project.

The core engineering implementation is maintained separately in a private repository.

Public visibility does not constitute an open-source license or a claim of production readiness.

See [NOTICE.md](NOTICE.md) for publication information.

---

**FidoMota — MOTION GATE**

*Record what was observed. Make the evidence verifiable.*
