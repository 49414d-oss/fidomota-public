# FidoMota — M2

## Embedded Finance & Programmable Settlement on Arc

**From Verifiable Machine Evidence to Programmable USDC Settlement**

Status: design scope defined (December 2026).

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
| Checking evidence validity | Independent verifier or verifying contract |
| Whether payment conditions are met | Settlement policy (contract) |
| Approving USDC payment | Payer |
| Executing the approved agreement | Smart contract |

Four questions are kept separate:

1. Is the evidence cryptographically valid?
2. Is the observed value true in the physical world?
3. Did the payer approve the agreement?
4. Are the settlement conditions met?

A valid proof is not a met condition, and a met condition is not payment authority.

### 4. Settlement Flow

1. **Agreement.** Payer, payee, amount, evidence requirements, settlement conditions, validity period and fee policy are defined.
2. **Authorization and deposit.** The payer agrees through the payer's own wallet and deposits USDC. After deposit, payee, amount and refund deadline cannot be changed.
3. **Observation.** MOTION GATE processes observations through its existing pipeline.
4. **Evidence verification.** The anchored batch root, the proof, the verification policy and the binding to this agreement are checked.
5. **Condition evaluation.** The contract checks that the evidence is valid, that the payer's conditions are met, and that the payment right has not already been used.
6. **Settlement.** If the conditions are met, the payee is paid. If not, payment is blocked and the refund rules of the agreement apply. A refund goes only to the original payer.
7. **Settlement evidence.** Transaction hash, evidence identifier, policy identifier, payment record and settlement state are linked for later verification.

Submitting evidence alone never triggers a payment.

### 5. Settlement Authorization Gate

A payment is released only if every check passes:

1. The payer approved the agreement.
2. The submitted evidence is valid.
3. The evidence is bound to this agreement and its policy.
4. The payer's payment conditions are met.
5. The payment is not a duplicate, and the evidence is not reused without permission.
6. The agreement is within its payment period and in a valid state.

### 6. Evidence Verification Options

Whatever option is chosen, FidoMota alone cannot decide a payment.

| Option | What it checks | Role in M2 |
|---|---|---|
| A. Merkle inclusion on Arc | The record is included in an anchored batch | First choice |
| B. On-chain RISC Zero verification | The designated guest program ran correctly | Where an on-chain verifier is available on Arc |
| C. Customer-designated verifier | The result of a verifier that the customer trusts | Fallback |
| FidoMota-only approval | FidoMota's own judgment | Excluded |

**Option A.** The settlement contract recomputes the batch root from the submitted record and its Merkle path, and compares it with the root anchored on Arc.

```text
              Batch Root  ◄── anchored on Arc (FAST lane)
             /          \
          Hash        Sibling Hash
         /    \        /      \
    Record  Sibling  Record  Record
      │
      └── record + Merkle path ──► M2 settlement contract
                                   recomputed root == anchored root ?
```

For direct same-chain Merkle verification, the anchored root must be readable by the settlement contract on Arc. A root anchored only on Ethereum Sepolia is not directly readable by a contract on Arc. M2 design work covers EVM compatibility of the existing Merkle hash, verification cost, record serialization and the interface for reading the FAST root. Merkle inclusion shows that a record is part of a batch; it does not show the validity of a ZK proof.

**Option B.** If a compatible on-chain verifier is available on Arc, a contract can check a RISC Zero receipt (journal and image ID). Today, MOTION GATE verifies receipts off-chain and anchors a receipt commitment on Ethereum Sepolia. M2 adds on-chain verification on Arc where a compatible verifier is available.

**Option C.** If direct verification is not practical, the customer's policy names which verifier's signature counts. A design in which a single FidoMota key signs "verified" and thereby releases funds is not allowed, because it would give FidoMota a payment button without a withdrawal right. The S-Node verification network is the long-term direction for this option.

### 7. Wallets and Authority

Payer control is enforced by code and permissions, not by naming. Each rule below is a contract requirement with its own negative test.

| Authority | Design rule |
|---|---|
| Payer wallet signing | Controlled by the payer |
| Withdrawal of deposited funds by FidoMota | Not possible |
| Admin authority | Cannot move funds; no admin payout |
| Upgrade authority | Cannot change existing settlement conditions |
| Payee, amount, refund deadline | Fixed at deposit |
| Evidence submission (oracle) | Cannot decide a payment on FidoMota's authority alone |
| Recovery of deposits | Only under pre-approved policy |
| Refund recipient | The original payer only |
| Service fee | Requires the customer's explicit prior approval |

Wallet roles:

- **Payer:** a payer-controlled wallet, such as a Circle user-controlled wallet or the customer's own wallet.
- **Settlement contract:** pays or refunds only under the customer's conditions.
- **FidoMota developer-controlled wallet:** limited to receiving service fees and to test recipients.

The fee model, either a separate payer-approved fee or a deduction at settlement, is set during M2 design together with legal review.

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

FidoMota does not take custody of customer funds. Revenue will come from infrastructure and verification service fees:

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

The M2 demonstration is complete when the following are shown on Arc Testnet:

- [ ] Circle Wallets connected
- [ ] Explicit payer approval of the agreement
- [ ] USDC deposit
- [ ] Evidence bound to the settlement policy
- [ ] USDC payment on valid evidence that satisfies the payer-approved settlement conditions
- [ ] Payment blocked on invalid or missing evidence
- [ ] Duplicate payment and unauthorized evidence reuse blocked
- [ ] Refund to the payer under the agreement
- [ ] Service fee handling
- [ ] On-chain transaction hashes and balance changes
- [ ] Settlement contract source and test results
- [ ] Recorded demonstration of the full flow

Each blocking check has its own negative test.

### 12. Done and Planned

Done:

| Item | Evidence |
|---|---|
| Evidence pipeline to Dual Finality: batch root anchored on Arc (FAST), receipt commitment anchored on Ethereum Sepolia (DEEP) | [Mission-001 — Dual Finality](../verification/mission-001/README.md) |
| Receipt verification with the official RISC Zero library | [Mission-001 verifier assurance](../verification/mission-001/verifier-assurance/README.md) |
| Arc Testnet compatibility (M1): root-anchor contract deployed, gas paid in USDC, three test anchors read back by an independent verifier | [M1 — Arc Testnet compatibility](../verification/m1-arc-testnet/README.md) |
| M2 design scope and principles | This document |

Planned:

| Item | Plan |
|---|---|
| Settlement contract and evidence binding | Phases 1 and 2 |
| Circle Wallets | Minimal integration (Phase 4) |
| Evidence verification | Option A first, Option B where an on-chain verifier is available, Option C as fallback |
| Fee model | Set during M2 design, with legal review |
| Demonstration | Arc Testnet run and recorded demo (section 11) |
| Schedule | M2 development follows the current DVV-A verification phase |

---

FidoMota — Verifiable Evidence Infrastructure for Programmable USDC Settlement on Arc.
