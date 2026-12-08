# FidoMota — M2

## Embedded Finance & Programmable Settlement on Arc

**From Verifiable Machine Evidence to Programmable USDC Settlement**

> Status: Living document — updated as M2–M4 development proceeds. Version 0.1 (prepared 2026-12-09 KST). Changes: [CHANGELOG](../CHANGELOG.md).
>
> Reference contract implemented and tested offline; the Arc Testnet settlement demonstration is pending. The normative reference rules are in the [M2 rule specification](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md). Where this architecture description and that specification differ for the reference contract, the specification applies.

### 1. Summary

M2 connects evidence produced by MOTION GATE to USDC settlement on Arc, under conditions that the payer approves in advance.

The Circle Grants milestone is **M2 — Payer-controlled USDC settlement reference (test evidence)**. "Embedded Finance & Programmable Settlement" is the name of the broader architecture that this milestone starts.

The M2 demonstration scope covers three parts:

- a settlement contract,
- the binding of verified evidence to settlement conditions,
- a minimal Circle Wallets integration on Arc Testnet.

The reference demonstration is planned on Arc Testnet using synthetic test evidence from M1. Autonomous observation-to-settlement execution is a later phase.

### 2. Relationship to MOTION GATE

MOTION GATE produces evidence. M2 uses that evidence to execute an agreement that the payer has approved.

| | MOTION GATE evidence layer | M2 settlement layer |
|---|---|---|
| Core resource | Observation data | Verified evidence and USDC |
| Core function | Recording, proof, verification | Conditional settlement |
| Role of the blockchain | Evidence anchoring (FAST: Arc, DEEP: Ethereum Sepolia) | Value transfer and settlement (Arc) |
| What the customer receives | Verifiable records | Agreements executed on verified grounds |

See the [architecture overview](README.md) for the evidence layer.

### 3. Principle

Settlement conditions are set by the customer. MOTION GATE delivers verified evidence to those conditions.

MOTION GATE records what was observed. It does not decide whether an observation is the objective truth of the physical world, and it does not decide whether an outcome is economically good or bad.

| Responsibility | Holder |
|---|---|
| What to observe | Customer and device operator |
| What counts as a payment condition | Payer and counterparties |
| Producing observation records | MOTION GATE |
| Checking evidence validity | Verifier designated by the payer at deposit (M2 reference) |
| Whether payment conditions are met | Settlement policy (contract) |
| Approving USDC payment | Payer |
| Executing the approved agreement | Condition-bound smart contract calls, initiated by authorized or permissionless callers as specified |

Four questions are kept separate:

1. Is the evidence cryptographically valid?
2. Is the observed value true in the physical world?
3. Did the payer approve the agreement?
4. Are the settlement conditions met?

A valid proof is not a met condition, and a met condition is not payment authority.

### 4. Settlement Flow

1. **Agreement.** Payer, payee, amount, evidence requirements, settlement conditions, validity period and fee policy are defined.
2. **Authorization and deposit.** The payer approves the agreement through the payer's wallet and deposits USDC. Payer, payee, verifier, amount, deadline, evidence target and policy are fixed at deposit. The deposit is the payer's prior authorization; there is no later discretionary cancellation or second payer approval requirement.
3. **Observation.** The broader architecture uses MOTION GATE observation processing. The M2 reference demonstration uses explicitly labeled synthetic M1 test evidence, not newly produced device evidence.
4. **Evidence verification.** The payer-designated verifier evaluates the evidence and signs a result bound to the exact funded deposit terms, target and policy.
5. **Condition evaluation.** The contract checks the designated verifier signature, VERIFIED outcome, exact terms and evidence/policy bindings, validity window and registration deadline (at or before the deadline), and unused evidence consumption key. It does not itself verify the underlying evidence or proof.
6. **Settlement.** Anyone may call release for a PAYABLE deposit; successful release pays the full stored amount to the original payee. If the deposit remains DEPOSITED after the deadline, anyone may call refund to return the full amount to the original payer. These transitions require successful calls and token transfers; neither is automatic.
7. **Settlement evidence.** Transaction hash, evidence identifier, policy identifier, payment record and settlement state are linked for later verification.

Submitting evidence alone does not move USDC. Successful registration changes the deposit to PAYABLE; a separate release call executes the payer's previously authorized settlement.

### 5. Settlement Authorization Gate

A deposit becomes PAYABLE only if:

1. The payer funded the deposit and fixed its terms.
2. A VERIFIED result is signed by the payer-designated verifier.
3. The result matches the deposit's exact target, verification policy and signed terms.
4. The result and signature satisfy the contract's validity checks, and registration occurs at or before the deadline.
5. The deposit remains DEPOSITED with the correct active reservation and the evidence use is unconsumed.

Registration consumes that use and changes the deposit to PAYABLE. Release is a separate permissionless call, with no subsequent deadline or attestation-expiry check. It transfers only the stored amount to the stored payee and must succeed under the token's transfer rules. A still-DEPOSITED deposit can be refunded only after the deadline. See the [rule specification](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md) for exact conditions and limits.

### 6. Evidence Verification

**Implemented in the M2 reference: payer-designated verifier.** At deposit the payer names the verifier whose signed result counts for that deposit. The verifier signs a typed result bound to the deposit's terms, evidence target and verification policy. The contract accepts only a correctly bound and timely VERIFIED result from that verifier. If no acceptable result is registered and the deposit is still DEPOSITED after the deadline, it is eligible for refund through a successful refund call. The contract checks the signature and the bindings, not the underlying evidence itself.

**FidoMota's role.** The contract gives FidoMota no special authority: there is no admin, discretionary withdrawal, pause or upgrade function. FidoMota's signature counts only where a payer has designated a FidoMota-operated key as the verifier for a deposit. For the planned Arc Testnet demonstration the payer will designate a verifier operated by FidoMota; this trust choice will be disclosed in the demonstration evidence. It is not independent multi-party verification. FidoMota cannot change the funded terms; a dishonest designated verifier can nevertheless sign a false VERIFIED result. This is the payer's verifier trust boundary.

**Future options, not part of the M2 reference:**

- Merkle inclusion on Arc: a contract recomputes a batch root from a record and its Merkle path and compares it with a root anchored on Arc. This shows inclusion, not validity of a proof. Direct same-chain verification requires the anchor to be accessible on Arc.
- On-chain RISC Zero receipt verification where a compatible verifier is available on Arc.
- Independent verification by multiple parties (S-Node network).

### 7. Wallets and Authority

Payer control is enforced by contract rules and wallet permissions, not by naming. Offline contract tests are linked in the rule specification; real wallet permissions and batch behaviour remain subject to the Testnet demonstration.

| Authority | Design rule |
|---|---|
| Payer wallet signing | Controlled by the payer |
| Withdrawal of deposited funds by FidoMota | No discretionary withdrawal; only the same condition-bound release/refund calls available to anyone |
| Admin authority | None: the reference contract has no admin role |
| Upgrade authority | None: the reference contract is not upgradeable |
| Payer, payee, verifier, amount, deadline, policy and evidence target | Fixed at deposit |
| Evidence submission | Anyone may submit; only a valid, timely, correctly bound VERIFIED result signed by the payer-designated verifier is accepted |
| Recovery of deposits | Full refund to the stored payer on a successful refund call after the deadline, only if still DEPOSITED |
| Refund recipient | The original payer only |
| Service fee | Requires the customer's explicit prior approval |

Wallet roles:

- **Payer:** a payer-controlled wallet, such as a Circle user-controlled wallet or the customer's own wallet.
- **Settlement contract:** pays or refunds only under the customer's conditions.
- **FidoMota developer-controlled wallet:** limited to receiving service fees and to test recipients. It is a separate role from the FidoMota-operated designated verifier key described in section 6.

The M2 reference does not deduct fees from deposited principal. Service fees are separate payer-approved payments. Commercial fee policy and legal review are outside this reference.

Legal classification and licensing will be reviewed before commercial use.

### 8. Applications

M2 is a shared verification and settlement layer, not a financial product for one industry. The areas below are the target applications for M2.

| Area | Settlement on evidence of |
|---|---|
| GPU and AI computing | Usage and service delivery |
| Battery, ESS and energy | Energy supplied and storage operation |
| Lending and collateral (RWA) | Equipment operation and collateral condition |
| Insurance | Device records under insurer-approved conditions |
| Agentic economy | Service delivery between AI agents and providers |
| Industrial machine-to-machine | Services between factories, robots and equipment |

### 9. Business Model

In the M2 reference, deposited USDC is held by the settlement contract and FidoMota has no discretionary withdrawal authority over it. Revenue is planned from infrastructure and verification service fees:

- evidence infrastructure (B2B SaaS),
- evidence generation and processing,
- independent verification,
- settlement infrastructure,
- SDK and API integration.

Fee rates, S-Node revenue sharing and license economics are outside the M2 scope.

### 10. Development Phases

| Phase | Work | M2 demonstration scope |
|---|---|---|
| 1. Settlement contract | Payer authorization, USDC deposit, agreement state, payment and refund | Included |
| 2. Evidence-bound settlement | Binding of evidence, batch root and policy; condition checks; duplicate-payment prevention | Included |
| 3. Economic policy engine | Policies for many industries and agreements | Later |
| 4. Circle Wallets | Wallet connection, payer authorization, Arc Testnet deposit, payment and refund | Minimal integration included |
| 5. Financial autonomous E2E | From new observation to automatic proof, independent verification and settlement | Later |

### 11. Planned Demonstration

The M2 milestone combines a recorded Arc Testnet demonstration, the reference contract, a test suite and a rule specification. The checklist below is evaluated against the actual demonstration and the recorded offline tests; offline evidence is not described as a live transaction.

- [ ] Circle Wallets connected
- [ ] Explicit payer approval of the agreement
- [ ] USDC deposit
- [ ] Evidence bound to the settlement policy
- [ ] USDC payment on valid evidence that satisfies the payer-approved settlement conditions
- [ ] Payment blocked on invalid or missing evidence (offline negative-test evidence; live refund uses deliberate absence of a registered attestation, not a FAILED attestation)
- [ ] Duplicate payment and unauthorized evidence reuse blocked (offline negative-test evidence; live refund uses deliberate absence of a registered attestation, not a FAILED attestation)
- [ ] Refund to the payer under the agreement
- [ ] Service fee handling (separate from deposited principal; prior service-fee evidence is not proof of M2 settlement)
- [ ] On-chain transaction hashes and balance changes
- [ ] Settlement contract source and test results
- [ ] Recorded demonstration of the full flow

The rule specification identifies the applicable negative tests. The live payout and refund are pending; no live negative transaction or additional fund movement is implied by this checklist.

### 12. Done and Planned

Done:

| Item | Evidence |
|---|---|
| Evidence pipeline to Dual Finality: batch root anchored on Arc (FAST), receipt commitment anchored on Ethereum Sepolia (DEEP) | [Mission-001 — Dual Finality](../verification/mission-001/README.md) |
| Receipt verification with the official RISC Zero library | [Mission-001 verifier assurance](../verification/mission-001/verifier-assurance/README.md) |
| Arc Testnet compatibility (M1): root-anchor contract deployed, gas paid in USDC, three test anchors read back by an independent verifier | [M1 — Arc Testnet compatibility](../verification/m1-arc-testnet/README.md) |
| M2 design scope and principles | This document |
| M2 reference settlement contract and recorded offline tests | [M2 rule specification](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md) and [reference package](../verification/m2-arc-testnet/) |

Planned:

| Item | Plan |
|---|---|
| Settlement contract and evidence binding | Frozen reference implemented and tested offline; live integration demonstration pending |
| Circle Wallets | Minimal integration (Phase 4) |
| Evidence verification | Payer-designated verifier implemented; Merkle inclusion, on-chain proof verification and independent verifier network are future options |
| Fee model | Separate payer-approved service fee in the reference; commercial model and legal review remain outside this reference |
| Demonstration | Arc Testnet run and recorded demo (section 11) |
| Schedule | Reference contract and offline tests complete; Arc Testnet settlement demonstration pending |

---

FidoMota — Verifiable Evidence Infrastructure for Programmable USDC Settlement on Arc.
