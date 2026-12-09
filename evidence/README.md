# FidoMota — Public Evidence

## MOTION GATE

**Evidence & Trust Infrastructure for Physical Systems**

This directory publishes on-chain evidence from FidoMota executions
on public blockchain testnets.

## M2 — Evidence-bound USDC Settlement

December 9, 2026 (UTC)

FidoMota completed an evidence-bound USDC payout on Arc Testnet.
The payer approved a 1 USDC deposit with a PIN in a Circle
user-controlled wallet. The verifier registered a signed attestation
bound to an anchor record, and the settlement contract released the
deposit to the payee.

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

### On-chain Evidence

1. [Deposit — payer, via Circle smart account](https://explorer.testnet.arc.io/tx/0x93a3e191491c05f4f0811e0bd56789532ec14e650a467d8f50eccc6cc12ac406)
2. [Evidence registration — verifier](https://explorer.testnet.arc.io/tx/0x63733333f7996a44a0774ffec7f42b84b80631897de9cd539e716027ed9faf78)
3. [Release — settlement contract to payee](https://explorer.testnet.arc.io/tx/0xcd59a9d3b988578b5cb0db014589cbe8eb5bb3d3afad4536b15f9297b1e119a3)

![Arc Testnet settlement release](02_EVIDENCE_SETTLEMENT/20261209T194553Z_F1_RELEASE_EXPLORER_SUCCESS.png)

### Verification

FidoMota verified the settlement directly from the chain:
finalized transaction receipts, the user operation hash
recomputed through the EntryPoint, event logs, contract state
transitions, and balance and totalLocked changes at the
deposit and release transaction blocks.

### Evidence Input

The attestation binds an anchor record from the M1 synthetic dataset
(REDUCED profile).

### Next

- Settlement app reconciliation update for Circle's smart-account
  execution format.
- Timeout refund: a second deposit (anchor2) returns to the payer
  after its deadline.

## File Integrity

Run from this directory:

    sha256sum -c SHA256SUMS

See [Evidence Index](INDEX.md) for artifact provenance.

See [M2 Settlement Rules](../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md)
and the [M2 Reference Package](../verification/m2-arc-testnet/README.md).

Publication terms are defined in [NOTICE](../NOTICE.md).
