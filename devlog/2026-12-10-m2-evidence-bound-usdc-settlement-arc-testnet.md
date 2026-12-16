# Engineering Dev Log — 2026-12-10

**Brand:** FidoMota  
**Project:** MOTION GATE  
**Track:** M2 — Embedded Finance & Programmable Settlement on Arc

## M2 — Evidence-Bound USDC Settlement: Payout and Timeout Refund on Arc Testnet

**Status:** Demonstrated on Arc Testnet — both settlement outcomes

## Summary

FidoMota has completed both outcomes of an evidence-bound USDC deposit on Arc Testnet with the M2 reference settlement contract. On December 9, the designated verifier registered a signed attestation bound to an anchor record, and the contract released the deposit to the payee. On December 10, a second deposit reached its deadline with no attestation registered, and the contract returned the full amount to the payer.

For each deposit, the payer approved 1 USDC with a PIN in a Circle user-controlled wallet. Evidence registration, release and refund were separate contract calls sent from an externally owned account.

The [December 7 update](2026-12-07-first-user-authorized-usdc-service-fee-payment-arc-testnet.md) demonstrated a direct USDC service fee payment. The [M2 rule specification](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md) and the [reference package](../verification/m2-arc-testnet/README.md) with 41 offline tests followed on December 8. This update records the reference contract operating on Arc Testnet: a payment that depends on verified evidence, and a refund when that evidence does not arrive.

## Settlement Lifecycle

```text
Payer — Circle user-controlled wallet
        │  PIN approval; the deposit fixes payee, verifier,
        │  amount, deadline, policy and evidence target
        ▼
M2EvidenceSettlement — DEPOSITED
        │
        ├── VERIFIED result signed by the designated verifier
        │       registerEvidence ──▶ PAYABLE
        │       release          ──▶ PAID      (payee receives the deposit)
        │
        └── no acceptable result by the deadline
                refund           ──▶ REFUNDED  (payer receives the deposit)
```

The payer sets every term in the deposit call. Registration, release and refund are open calls that can only perform the transitions the rules allow; they cannot change recipients, amounts or terms. The contract has no admin, pause, upgrade, sweep or discretionary withdrawal function, and FidoMota holds no privileged role in it. For this demonstration, the payer designated a verifier key operated by FidoMota; the contract gives that key no privilege beyond being the designated verifier for that deposit.

## Payout — Evidence Registered (Deposit 1)

December 9, 2026 (UTC)

Deposit state: DEPOSITED → PAYABLE → PAID.

| Item | Observed result |
| --- | --- |
| Network | Arc Testnet (Chain ID 5042002) |
| Settlement contract | `0x0aCC4BcD0753bFA7a75B6a9E8E56F3a176432b25` |
| Deposit ID | 1 |
| Evidence | anchor1 |
| Released amount | 1 USDC |
| Settlement status | PAID (3) |
| Total locked after release | 0 |
| Payee balance change | +1 USDC |
| Settlement balance change | −1 USDC |
| Release block | 76474805 |
| Accounting verification | PASS |

1. [Deposit — payer, via Circle smart account](https://explorer.testnet.arc.io/tx/0x93a3e191491c05f4f0811e0bd56789532ec14e650a467d8f50eccc6cc12ac406)
2. [Evidence registration — verifier](https://explorer.testnet.arc.io/tx/0x63733333f7996a44a0774ffec7f42b84b80631897de9cd539e716027ed9faf78)
3. [Release — settlement contract to payee](https://explorer.testnet.arc.io/tx/0xcd59a9d3b988578b5cb0db014589cbe8eb5bb3d3afad4536b15f9297b1e119a3)

## Timeout Refund — No Evidence by the Deadline (Deposit 2)

December 10, 2026 (UTC)

The second deposit named a different anchor record (anchor2) and a deadline of 14:58:41 UTC. No attestation was registered for it. After the deadline, the contract returned the full amount to the payer.

Deposit state: DEPOSITED → REFUNDED.

| Item | Observed result |
| --- | --- |
| Network | Arc Testnet (Chain ID 5042002) |
| Settlement contract | `0x0aCC4BcD0753bFA7a75B6a9E8E56F3a176432b25` |
| Deposit ID | 2 |
| Evidence | anchor2 |
| Deposit deadline | 2026-12-10 14:58:41 UTC |
| Refunded amount | 1 USDC |
| Settlement status | REFUNDED (4) |
| Total locked after refund | 0 |
| Payer balance change | +1 USDC |
| Settlement balance change | −1 USDC |
| Refund block | 76617418 |
| Accounting verification | PASS |

1. [Deposit — payer, via Circle smart account](https://explorer.testnet.arc.io/tx/0x4ca0770a81b6d5434e8cc574e0864f4cf3e91a0f77fc8b5216c2ce8f099d54b8)
2. [Refund — settlement contract to payer](https://explorer.testnet.arc.io/tx/0x51e1b70242f93785527c01183450f58e0742a21b09caea1151c07724a1f5cf6f)

The refund released the evidence reservation without consuming it: the consumption key of Deposit 2 remained unconsumed on Arc Testnet after the refund.

## Verification

FidoMota verified both settlements directly from the chain: finalized transaction receipts, the user operation hash recomputed through the EntryPoint, event logs, contract state transitions, and balance and `totalLocked` changes at the deposit, release and refund blocks. The refund result was cross-checked on a second RPC endpoint.

The paths that must not pay are covered by the 41 offline tests in the reference package:

- A result issued for one batch or policy is rejected for a deposit that names a different batch or policy (A2_03, A2_10).
- FAILED, MISSING and unspecified results are rejected with no state change, and the deposit stays refundable after its deadline (A1_02, A5_06).
- A signed result cannot be replayed on another deposit (A4_03), and changing any signed field invalidates the signature (A2_04).
- Registration consumes the evidence use for the same ordered payer–payee pair in the same contract deployment (A4_05); a refund releases the reservation without consuming the use (A4_04).
- A deposit reaches at most one terminal outcome, PAID or REFUNDED (A3_07).

The transaction links, observed balance and state changes, Explorer captures and a SHA-256 manifest are published in [public evidence](../evidence/README.md).

## Scope

Two deposits of 1 test USDC on Arc Testnet. Both bind anchor records from the M1 synthetic dataset (REDUCED profile), not device data or production payments. The FAILED and MISSING rejection paths were exercised in the offline tests; the live refund case deliberately registered no attestation.

## Next Engineering Focus

- Report the M2 milestone to Circle Grants with the recorded demonstration.
- Carry a new observation through the existing evidence pipeline to Dual Finality.
- Integrate the economic functions with the original MOTION GATE evidence pipeline and prepare the public web demonstration.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
