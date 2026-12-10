# FidoMota — Public Evidence

## MOTION GATE

**Evidence & Trust Infrastructure for Physical Systems**

This directory publishes on-chain evidence from FidoMota executions
on public blockchain testnets.

## M2 — Evidence-bound USDC Settlement

December 9–10, 2026 (UTC)

FidoMota completed both outcomes of an evidence-bound USDC deposit
on Arc Testnet: a payout when verified evidence was registered, and
a full refund when no evidence was registered by the deadline.
For each deposit, the payer approved 1 USDC with a PIN in a Circle
user-controlled wallet. Evidence registration, release and refund
were separate contract calls sent from an externally owned account.

### Payout — evidence registered (Deposit 1)

December 9, 2026 (UTC)

The verifier registered a signed attestation bound to an anchor
record, and the settlement contract released the deposit to the payee.

Deposit state: DEPOSITED → PAYABLE → PAID.

| Item | Observed result |
| --- | --- |
| Network | Arc Testnet (Chain ID 5042002) |
| Settlement contract | 0x0aCC4BcD0753bFA7a75B6a9E8E56F3a176432b25 |
| Deposit ID | 1 |
| Released amount | 1 USDC |
| Settlement status | PAID (3) |
| Total locked after release | 0 |
| Payee balance change | +1 USDC |
| Settlement balance change | -1 USDC |
| Release block | 76474805 |
| Finalized block at verification | 76475690 |
| Release transaction fee | 0.002177238 USDC |
| Accounting verification | PASS |

#### On-chain Evidence

1. [Deposit — payer, via Circle smart account](https://explorer.testnet.arc.io/tx/0x93a3e191491c05f4f0811e0bd56789532ec14e650a467d8f50eccc6cc12ac406)
2. [Evidence registration — verifier](https://explorer.testnet.arc.io/tx/0x63733333f7996a44a0774ffec7f42b84b80631897de9cd539e716027ed9faf78)
3. [Release — settlement contract to payee](https://explorer.testnet.arc.io/tx/0xcd59a9d3b988578b5cb0db014589cbe8eb5bb3d3afad4536b15f9297b1e119a3)

![Arc Testnet settlement release](02_EVIDENCE_SETTLEMENT/20261209T194553Z_F1_RELEASE_EXPLORER_SUCCESS.png)

### Timeout refund — no evidence by the deadline (Deposit 2)

December 10, 2026 (UTC)

The second deposit named a different anchor record (anchor2) and a
deadline of 14:58:41 UTC. No attestation was registered for it.
After the deadline, the settlement contract returned the full amount
to the payer.

Deposit state: DEPOSITED → REFUNDED.

| Item | Observed result |
| --- | --- |
| Network | Arc Testnet (Chain ID 5042002) |
| Settlement contract | 0x0aCC4BcD0753bFA7a75B6a9E8E56F3a176432b25 |
| Deposit ID | 2 |
| Deposit deadline | 2026-12-10 14:58:41 UTC |
| Refunded amount | 1 USDC |
| Settlement status | REFUNDED (4) |
| Total locked after refund | 0 |
| Payer balance change | +1 USDC |
| Settlement balance change | -1 USDC |
| Refund block | 76617418 |
| Finalized block at verification | 76617569 |
| Refund transaction fee | 0.00183918 USDC |
| Accounting verification | PASS |

#### On-chain Evidence

1. [Deposit — payer, via Circle smart account](https://explorer.testnet.arc.io/tx/0x4ca0770a81b6d5434e8cc574e0864f4cf3e91a0f77fc8b5216c2ce8f099d54b8)
2. [Refund — settlement contract to payer](https://explorer.testnet.arc.io/tx/0x51e1b70242f93785527c01183450f58e0742a21b09caea1151c07724a1f5cf6f)

![Arc Testnet settlement refund](03_TIMEOUT_REFUND/20261210T153412Z_F2_REFUND_EXPLORER_SUCCESS.png)

### Verification

FidoMota verified both settlements directly from the chain:
finalized transaction receipts, the user operation hash
recomputed through the EntryPoint, event logs, contract state
transitions, and balance and totalLocked changes at the
deposit, release and refund transaction blocks. The refund
result was cross-checked on a second RPC endpoint.

### Rejection and Reuse Rules

The 41 offline tests in the
[M2 reference package](../verification/m2-arc-testnet/README.md)
cover the paths that must not pay:

- A result issued for one batch or policy is rejected for a
  deposit that names a different batch or policy (A2_03, A2_10).
- FAILED, MISSING and unspecified results are rejected with no
  state change, and the deposit stays refundable after its
  deadline (A1_02, A5_06).
- A signed result cannot be replayed on another deposit (A4_03),
  and changing any signed field invalidates the signature (A2_04).
- Registration consumes the evidence use permanently for the same
  ordered payer–payee pair in the same contract deployment (A4_05).
  A different pair or deployment is a different use (A4_06).
  A refund releases the reservation without consuming the use,
  so the evidence can back a later deposit (A4_04).
- A deposit reaches at most one terminal outcome, PAID or
  REFUNDED (A3_07).

On Arc Testnet, the consumption key of Deposit 2 remained
unconsumed after the refund.

### Evidence Input

Both deposits bind anchor records from the M1 synthetic dataset
(REDUCED profile): anchor1 for the payout, anchor2 for the refund.

### Next

- M2 milestone report to Circle Grants, with the recorded
  demonstration.
- Pipeline E2E: a new observation through the existing evidence
  pipeline to dual finality.

## File Integrity

Run from this directory:

    sha256sum -c SHA256SUMS

See [Evidence Index](INDEX.md) for artifact provenance.

See [M2 Settlement Rules](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md)
and the [M2 Reference Package](../verification/m2-arc-testnet/README.md).

Publication terms are defined in [NOTICE](../NOTICE.md).
