# FIDOMOTA — Development & Business Roadmap

## Verifiable Evidence Infrastructure, Independent Verification Networks, and Embedded Finance

This roadmap describes what FIDOMOTA has already demonstrated, what I am building next, and where I am looking for partners. Sections 3–5 are current achievements backed by public evidence in this repository. Sections 6 onward are development and business plans.

---

## 1. Vision

I am building FIDOMOTA to turn machine and industrial observations into evidence that anyone can verify independently, and to connect that verified evidence to programmable payments.

Three foundations support this:

- **Verifiable evidence infrastructure.** Observations are recorded, batched, committed to Merkle roots and anchored on public chains, with zero-knowledge receipts that bind the batch root.
- **Independent verification.** Evidence can be checked by a verifier that does not depend on my operational database or servers.
- **Evidence-based finance.** A payer can make a USDC payment conditional on evidence that has been verified under rules the payer controls.

For insurers, lenders, industrial operators and regulators, this provides a way to independently verify the integrity of recorded observations and their cryptographic evidence.

## 2. MOTION GATE — Technical Foundation

MOTION GATE is the evidence pipeline behind FIDOMOTA. It runs as one operational pipeline:

1. **Native L1 recording.** Device observations are written as fixed-size records into segment files.
2. **MerklePress batching.** Segments are sealed into batches with a Merkle root.
3. **Verifiable computation.** Two separate roles:
   - The **RISC Zero guest** runs the MOTION GATE Rust verifier core over the batch input and commits the batch root and the verifier program hash to its journal.
   - The **RISC Zero host** executes the guest and generates the receipt, the cryptographic proof of that execution.
4. **Dual anchoring.**
   - FAST lane: the batch root is anchored on Arc Testnet.
   - DEEP lane: the receipt commitment is anchored on Ethereum Sepolia.
5. **Acceptance Verification.** A dedicated evaluator, separated from evidence production, verifies the receipt with the RISC Zero library, checks the journal against the anchored roots on both chains, and records an acceptance result.
6. **L3 Dual Finality.** The system view reports whether both lanes reached finality for the same root.

The Rust verifier core is MOTION GATE's own verification logic. Receipt verification is a separate layer that checks the RISC Zero proof of the guest's execution.

See the [architecture overview](../architecture/README.md).

---

## Current Achievements

## 3. Mission-001 — Dual Finality

For the Mission-001 target batch, the original pipeline reached `DUAL_FINALITY_MATCHED`: the FAST anchored root, the journal batch root and the DEEP committed root are the same 32-byte value.

Recorded scope: the observations came from software-generated virtual devices; each chain was read through a single RPC provider (`SINGLE_PROVIDER_REDUCED`); RISC Zero proof verification takes place off-chain, and the Sepolia contract records proof-associated commitments. This was one demonstrated end-to-end execution.

Evidence: [Mission-001 verification package](../verification/mission-001/README.md).

## 4. Verifier Assurance

I re-verified the original Mission-001 receipt with a separately implemented verifier based on the official RISC Zero 3.0.5 library. All receipt and journal bindings matched the accepted evidence.

I also rebuilt the operational verifier from source:

- **Guest:** reproduced exactly. The guest ELF, guest binary and image ID are identical.
- **Host:** identical outside the embedded build path and the GNU Build ID field, so it is not a bit-for-bit reproduction.

The recorded result is `ASSURANCE_PARTIAL`.

Evidence: [Mission-001 verifier assurance](../verification/mission-001/verifier-assurance/README.md).

## 5. Circle Grants M1 — Arc Testnet Compatibility

I ported the root-anchor contract and anchoring client to Arc Testnet in an environment isolated from my existing pipeline. The contract deployed, gas was paid in USDC, and three synthetic test anchors were read back by an independent read-only verifier.

The M1 technical demonstration is complete and submitted for review. Formal acceptance of the milestone is Circle's decision.

Evidence: [M1 — Arc Testnet compatibility](../verification/m1-arc-testnet/README.md).

---

## Development Plan

## 6. Dual-Track Verification

FIDOMOTA keeps **one operational evidence pipeline** and develops **two verification engines**:

| Track | Engine | Role |
|---|---|---|
| Track 01 | Original Verification Engine | The MOTION GATE Rust verifier core with its RISC Zero guest and host. It stays at the center of the operational pipeline. |
| Track 02 | Public Verification Engine | The separately implemented receipt verifier. It becomes the tool outside parties run on portable evidence, without my operational database or servers. |

Both engines use the official RISC Zero library. They are separate applications on the same cryptographic library.

## 7. DVV — Dual Verifier Validation

DVV is the next verification milestone. Its experiment contracts and success criteria are fixed before any run, and tests already completed for Mission-001 are reported separately from new ones.

| Part | Goal |
|---|---|
| DVV-A — Original Verification Engine | Confirm the existing engine end to end: accept valid proofs, reject tampered ones, and generate proofs from new observations. |
| DVV-B — Public Verifiability | Verify receipts and journals in an independent environment from a portable evidence package, with an independent basis for trusting the guest image ID and a check of FAST/ZK anchor correspondence. |
| DVV-C — Cross-Verification | Run both engines on the same evidence set and show that their verdicts agree with predefined expectations. |
| DVV-D — Performance Benchmark | Measure proof and verification time, CPU and memory use, receipt size, throughput and infrastructure cost, and derive minimum node requirements. |

## 8. M2 — Payer-controlled USDC Settlement Reference

The Circle Grants milestone is **M2 — Payer-controlled USDC settlement reference (test evidence)**. Its deliverables are a reference contract, a test suite, a rule specification and a recorded demo. M2 builds on the synthetic test evidence from M1. The reference demonstration ran on Arc Testnet on December 9–10, 2026 (UTC): the payer approved each deposit with a PIN in a Circle user-controlled wallet, and the settlement contract completed one evidence-bound payout and one timeout refund. See the [public evidence](../evidence/README.md).

### Embedded Finance Architecture

M2 is the planned reference implementation of a broader architecture I call Embedded Finance & Programmable Settlement: money that moves when evidence meets the payer's rules. The initial scope:

- Binding verified evidence to the conditions of a commercial agreement.
- Payer-controlled authorization of payments.
- A conditional USDC settlement contract.
- Payment rules for verified, failed and unverified states.
- Protection against duplicate payment and evidence reuse.
- Binding of amount and recipient.
- Rules for funding, expiry, cancellation, refund and disputes.
- Settlement results that produce their own audit evidence.

Verification establishes the validity of the evidence under defined rules; the payer's rules determine whether that evidence authorizes a payment.

### Programmable Money on Arc

Arc Testnet already carries the FAST-lane anchors, and M1 showed the anchoring contract running there with USDC as gas. M2 takes the next step on the same network: USDC that moves under contract rules referring to verified evidence. This is the base for machine-to-machine settlement.

See the [M2 design scope](../architecture/M2_EMBEDDED_FINANCE_AND_PROGRAMMABLE_SETTLEMENT.md).

## 9. S-Node Verification Network

S-Nodes are independent organizations that verify evidence and sign their results. The Public Verification Engine is their technical core. Technical design follows M2, the new pipeline E2E demonstration, completion of DVV and its independent review, and Unified Intake and SDK development.

Planned capabilities:

- Node identity and verification eligibility.
- Verification job assignment and evidence acquisition.
- Independent verification and signed verification attestations.
- Result submission, audit trail and service accountability.

S-Nodes add independent verification on top of the evidence pipeline; they do not replace it or change its finality. Public verification stays open to anyone, with or without an S-Node.

## 10. S-Node Early Partner Opportunity

The S-Node network has not been built yet. Its foundation, the evidence pipeline and the receipt verifiers, has been demonstrated on testnet, and that is what I am using to find early partners now, while the network can still be shaped around their needs. S-Node technical development follows the sequential technical roadmap below; early partner discovery is separate from implementation.

What early partners gain:

- **Early technology exploration.** Hands-on access to independently verifiable machine evidence and the Public Verification Engine before the network exists.
- **Joint pilot opportunities.** PoCs and pilots on testnet evidence, designed around a real decision in the partner's business.
- **Sector-specific verification requirements.** The partner's sector defines what evidence is verified, for which counterparties, in which result format.
- **Participation in future network design.** Early partners help decide how independent organizations take part as S-Nodes and what a verifying node must do.
- **Emerging verification service opportunities.** Early insight into the verification services the network will need, and room to prepare to offer them.
- **Evidence-driven embedded finance collaboration.** Joint exploration of payments that settle in USDC when evidence meets the payer's rules, building on M2.
- **Early strategic business relationships.** A direct working relationship with FIDOMOTA from the start.

Early partnership is a collaboration on pilots, requirements and network design; it does not involve buying licenses, tokens or financial returns. Participation terms for the future network will be defined and published separately.

## 11. Partnership Development

| Partner area | Who | What we build together |
|---|---|---|
| S-Node Verification Partners | Insurers, auditors, testing and certification bodies, public agencies | Verification requirements, pilot verification of testnet evidence, node participation model |
| Industrial Data Partners | Equipment makers, energy and storage operators, metering and fleet operators | Real device data sources, recording formats, pilots on their own equipment |
| Embedded Finance Partners | Payment providers, lenders, trade-finance and insurance product teams | Evidence-conditioned USDC payment flows building on M2 |
| Strategic Business Partners | Ecosystem partners, integrators, research groups | Distribution, integration and joint development |

Channels:

- **GitHub (this repository):** technical achievements and verification evidence.
- **LinkedIn:** business development and partnership conversations.
- **Circle Grants (Questbook):** progress on the grant milestones and how they connect to this roadmap.

## 12. Application Domains

- **Insurance:** policies and claims that depend on recorded device behavior.
- **Finance:** payments and credit conditioned on verified operational data.
- **Industry and energy:** equipment, metering and energy-storage records that several parties must trust.
- **Public sector:** compliance and reporting data that must be checked independently.

## 13. Business Model

- **B2B SaaS.** Organizations record, anchor and verify evidence from their devices, and hand verification packages to their counterparties.
- **Machine-to-machine settlement.** Devices and services settle in USDC when evidence meets the payer's rules.
- **Verification services.** Verification work in the S-Node network, with fees settled in USDC.

## 14. Circle Ecosystem Strategy

| Area | Status |
|---|---|
| Arc Testnet anchoring | Demonstrated (M1, Mission-001 FAST lane) |
| USDC as gas on Arc | Demonstrated (M1) |
| M2 — Payer-controlled USDC settlement reference (test evidence) | Demonstrated (payout and timeout refund) |
| M3 — Real pipeline batches anchored on Arc | Demonstrated (three real batches re-verified against their anchors; tampered batch rejected) |
| M4 — Public verification documentation and external reproduction | Public verifier, verification guide and batch 5643 evidence published; external reproduction not yet done |
| Circle Wallets integration | Demonstrated in M2: payer deposit approval with a PIN in a user-controlled wallet |

## 15. Development Roadmap

| Step | Work | Status |
|---|---|---|
| 1 | Mission-001 Dual Finality and verifier assurance | Done |
| 2 | DVV-A — Original Verification Engine | In progress: A4 verification and reliability testing |
| 3 | M2 — Payer-controlled USDC settlement reference | Demonstrated on Arc Testnet: payout and timeout refund (December 9–10, 2026 UTC); milestone report next |
| 4 | Pipeline E2E — new observation through the existing evidence pipeline to dual finality | Done: batch 5643 reached Dual Finality (December 14, 2026 UTC) |
| 5 | DVV-B — Public Verification Engine | After Pipeline E2E |
| 6 | DVV-C and DVV-D | After DVV-A and DVV-B |
| 7 | Unified Intake and SDK | After DVV verification work and review |
| 8 | S-Node technical design, prototype and multi-node experiment | After Unified Intake and SDK |
| 9 | Full E2E — integrated evidence, verification and settlement | After S-Node development |
| Separate business activity | S-Node early partner discovery | May continue without parallel technical implementation |
| Later business development | Institutional participation models | With S-Node partners |
| Later economic development | Verification economy with USDC fees and rewards | After M2 and S-Node design |

Technical development proceeds one track at a time. Each step has its own contract, approval and public evidence. A later step does not change the evidence of an earlier one.

## 16. Public Technical Evidence

- [Architecture overview](../architecture/README.md)
- [Verification packages](../verification/README.md)
- [Mission-001 — Dual Finality](../verification/mission-001/README.md)
- [Mission-001 verifier assurance](../verification/mission-001/verifier-assurance/README.md)
- [M1 — Arc Testnet compatibility](../verification/m1-arc-testnet/README.md)
- [Engineering dev log](../devlog/)

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
