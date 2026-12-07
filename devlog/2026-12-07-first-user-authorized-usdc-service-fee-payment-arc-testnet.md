# Engineering Dev Log — 2026-12-07

**Brand:** FidoMota  
**Project:** MOTION GATE  
**Track:** M2 — Embedded Finance & Programmable Settlement on Arc

## M2 — First User-Authorized USDC Service Fee Payment on Arc Testnet

**Status:** Demonstrated on Arc Testnet — wallet integration and USDC service fee payment

## Summary

FidoMota has completed its first user-authorized USDC service fee payment on Arc Testnet. A project-operated test user approved a payment of 1 USDC through a Circle user-controlled wallet. Circle Gas Station sponsored the network fee, and a separate FidoMota developer-controlled wallet received the full payment. The application verified the transaction through Circle's API and Arc RPC.

The [November 28 update](2026-11-28-mission-001-dual-finality-success.md) demonstrated the MOTION GATE evidence pipeline across Arc and Ethereum Sepolia. The [M2 architecture](../architecture/M2_EMBEDDED_FINANCE_AND_PROGRAMMABLE_SETTLEMENT.md) published on December 4 defined the next step: connecting verifiable machine evidence to payer-controlled USDC settlement.

This work establishes the service fee payment component of that architecture. Wallet creation, user authorization, sponsored execution, fee receipt and transaction verification now operate within one reference application.

## Payment Lifecycle

```text
FidoMota application
        │
        ▼
Server-defined recipient, token and amount
        │
        ▼
Circle User-Controlled Wallet (SCA)
        │  User approves the payment with a PIN
        ▼
Arc USDC transfer (ERC-4337)
        │  Network fee sponsored by Circle Gas Station
        ▼
FidoMota Developer-Controlled Wallet (EOA)
        │
        ▼
Circle transaction lookup + Arc RPC verification
        │
        ▼
SUCCEEDED
```

The application requests the payment, and the user authorizes it through the Circle Web SDK. The PIN authorizes the wallet operation; it is not customer identity verification. The fee wallet is separate from the payer's wallet and receives FidoMota's own service fees.

## Circle and Arc Integration

| Component | Demonstrated role |
| --- | --- |
| Circle User-Controlled Wallets | Embedded payer wallet and PIN-based payment authorization |
| Circle Developer-Controlled Wallets | Separate FidoMota service fee receiving wallet |
| Circle Gas Station | Network fee sponsorship for the payer's smart contract account |
| Circle Wallets API | Payment request, authorization challenge and transaction lookup |
| USDC on Arc | Service fee transfer through the ERC-20 interface (`0x3600000000000000000000000000000000000000`) |
| Arc RPC | On-chain receipt, transfer event and balance verification |
| Arc Explorer | Public transaction evidence |

## Recorded On-Chain Evidence

| Field | Recorded result |
| --- | --- |
| Network | Arc Testnet |
| Chain ID | `5042002` |
| Transaction hash | `0x14a21bfbd88a6241793da083da6ece0c0b1fef4581d15642cc67e8cce5179c81` |
| Public record | [View on Arc Explorer](https://explorer.testnet.arc.io/tx/0x14a21bfbd88a6241793da083da6ece0c0b1fef4581d15642cc67e8cce5179c81) |
| Status | Success |
| Execution | `handleOps`, ERC-4337 EntryPoint 0.7.0 |
| Block | `76075454` |
| Block timestamp | 2026-12-07 12:02:06 UTC |
| Payer (SCA) | `0x5796d9de086cf09e02c63017449181b96f31b6fa` |
| Fee wallet (EOA) | `0xd8f5ac6244c796d9c82f32ed4554fd31b678c796` |
| Service fee | 1.000000 USDC |

| Wallet | Before | After | Change (USDC) |
| --- | ---: | ---: | ---: |
| Payer | 20.000000 | 19.000000 | −1.000000 |
| FidoMota fee wallet | 0.000000 | 1.000000 | +1.000000 |

The payer's balance decreased by exactly the authorized amount. FidoMota received that amount in full.

## Gas Station Sponsorship

| Evidence source | Recorded result |
| --- | --- |
| Arc Explorer | Network transaction fee: 0.0092456 USDC |
| Circle Console — Default Arc Testnet Policy | One settled sponsored transaction; 0.01027596725 USDC in sponsored fees |

The sponsorship is visible on-chain. The payer's balance decreased by exactly the 1 USDC fee, and within the same transaction the ERC-4337 EntryPoint reimbursed the bundler 0.010275 USDC. The Circle Console records the same transaction under the Default Arc Testnet Policy with 0.01027596725 USDC in sponsored fees.

## Application-Level Payment Verification

FidoMota verifies the payment using Arc RPC in addition to Circle's transaction status. The recorded application result was `SUCCEEDED`.

| Check | Recorded result |
| --- | --- |
| Circle transaction state and payment details | `COMPLETE`; sender, recipient, token and amount matched |
| On-chain receipt | Success |
| USDC ERC-20 Transfer event from payer to fee wallet | Exactly one matching event, value 1,000,000 base units |
| Payer ERC-20 balance change | −1.000000 USDC |
| Fee wallet ERC-20 balance change | +1.000000 USDC |

Arc exposes native USDC and its ERC-20 interface as representations of the same balance. The application displays one USDC balance and counts the matching ERC-20 transfer event without double-counting its native-system counterpart.

The server determines the recipient, token and amount and records the payment before submitting a request. Pending or uncertain payments block new payment requests; uncertain outcomes are handled through lookup rather than retransmission.

### Verification Recovery

The initial payment completed on-chain, but the application's verification request encountered an API parameter error. The transaction response also omitted a reference field expected by the original lookup path.

The corrected lookup resolves the recorded authorization challenge to its single correlated transaction ID and retrieves the transaction directly. A returned reference field, when present, must still match. The existing on-chain verification checks were retained. The corrected implementation passed 51 offline mock tests and subsequently verified the original payment as `SUCCEEDED` at 12:30:54 UTC, without issuing another payment or resetting the existing record.

## Relationship to MOTION GATE

MOTION GATE produces verifiable evidence through its recording, proof and anchoring pipeline. M2 provides the economic layer for services built on that evidence infrastructure.

The completed payment demonstrates a direct service fee flow: a user authorizes USDC payment, and FidoMota receives and verifies it. Evidence-conditioned settlement is a separate function, governed by the payer's approved agreement. The connection between the operational evidence pipeline and the payment application remains a subsequent integration task.

## Scope

One payment of 1 test USDC by a project-operated test user on Arc Testnet, verified by the FidoMota application and publicly visible on Arc Explorer.

## Next Engineering Focus

- Rebase the existing offline M2-2 settlement decision logic onto the current M2-1 evidence adapter and complete integrated verification and independent review.
- Implement and demonstrate evidence-bound USDC deposit, conditional release and policy-governed refund on Arc, using the M1 test evidence.
- Enforce payer-approved conditions, prevent unauthorized evidence reuse and duplicate settlement, and restrict refunds to the original payer under the approved agreement. FidoMota alone must not have authority to release deposited funds.
- Add automated Gas Station sponsorship verification to the application's payment checks.
- Integrate the economic functions with the original MOTION GATE evidence pipeline and prepare the public web demonstration.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
