# FidoMota M2 — Payer-Controlled USDC Settlement Reference: Rule Specification

```
Status: Living document — updated as M2–M4 development proceeds.
Version: 0.1 · Prepared: 2026-12-09 (KST)
Reference: frozen source and test SHA-256 values in section 1
Changes: see CHANGELOG.md
```

To reproduce a result, use the documents, scripts and expected values from the exact Git commit or published version named in that result. Recorded verification results are never edited after publication; changes appear as a new version.

This specification states the custody, refund, timeout, dispute and authorization rules of the M2 reference settlement contract, as required by the Circle Grants M2 milestone. The rules describe behaviour of the frozen contract source; applicable test identifiers and recorded results are provided as evidence. Testnet demonstration results are reported separately and are marked **PENDING** until executed.

| Milestone requirement | Section |
|---|---|
| Payer, not FidoMota, authorizes or withholds payment based on a verification result | 2, 3 |
| Verified, failed and missing-evidence cases each produce the specified payer outcome | 3 |
| A verification result is tied to one batch identifier and one verification policy, and is rejected if reused for a different batch | 4, 5 |
| Custody, refund, timeout, dispute and authorization rules are written down | 6, 7, 8, 2 |

---

## 1. Scope and test evidence

**Contract.** `M2EvidenceSettlement` with the `M2Attestation` library, Solidity 0.8.33, non-upgradeable.

Paths are relative to [`verification/m2-arc-testnet/`](../verification/m2-arc-testnet/README.md).

| File | SHA-256 |
|---|---|
| `src/settlement/M2EvidenceSettlement.sol` | `7de471827876682a9d8c8aaf671ce3b9342a91315bb2978a21ad15142815de27` |
| `src/M2Attestation.sol` | `d67819ed361abc092aaf8fb989dc896502e80b351775ea4845528309064d4e46` |
| `test/settlement/M2EvidenceSettlement.t.sol` | `ee73a4570dbfdb92d6d79ae0d74f8e66c39d70bf9b48fb2a0025eda0da30fc49` |

**Network and token.** Arc Testnet, chain ID 5042002. The token is fixed at deployment to the Arc Testnet USDC ERC-20 interface `0x3600000000000000000000000000000000000000` (6 decimals). The constructor accepts only chain 5042002 with the specified USDC address, or local chain 31337 with a nonzero token address. The latter branch is used only for labeled offline mock-token tests. The contract is not intended for mainnet.

**Evidence.** The reference uses the synthetic, explicitly labeled M1 anchors on Arc Testnet, not device data or production payments. In the frozen reference evidence, the REDUCED policy produces VERIFIED and the STRICT policy produces MISSING for the fixed M1 anchors. No genuine FAILED record exists in that frozen set; the FAILED case is tested with a labeled synthetic attestation.

**Test results.** Recorded offline run (Foundry): 41 settlement tests passed, 0 failed, 0 skipped. Test identifiers are cited as `A<group>_<n>` below.

**Testnet demonstration.** One payout (anchor1, 1 test USDC) and one timeout refund (anchor2, 1 test USDC). Status: **PENDING — not yet executed.** Transaction hashes, balances and the recording will be added in `verification/m2-arc-testnet/` after execution.

**Out of scope.** Production use, real funds, independent verifier networks, on-chain proof verification, fee deduction from settlement amounts. No external audit or production-readiness claim is made.

## 2. Participants and authorization

| Participant | What it can do |
|---|---|
| **Payer** | Creates a payment obligation for its own funds. Calls `deposit` and, in the same call, fixes payee, verifier, amount, deadline, verification policy and evidence target. |
| **Payee** | Receives the deposited amount if, and only if, the deposit reaches PAYABLE and is released. |
| **Verifier** | The address the payer designates at deposit. Its signature over a VERIFIED result is the only evidence authorization the contract accepts for that deposit. Must differ from payer and payee (A2_06). |
| **Anyone** | May submit a signed result (`registerEvidence`), trigger `release` or trigger `refund`. These calls can only perform the transitions allowed by sections 3–7; they cannot change terms, recipients or amounts. |
| **FidoMota** | Has no privileged role in the contract: no admin, pause, upgrade, rotation, sweep, fee or discretionary withdrawal function exists (A5_08). |

**Payer authorization.** The payer authorizes once, at deposit, through a call from the payer address (`msg.sender` is the payer, including when that address is a smart contract wallet). The deposit pulls the exact amount from the payer, so the payer must first approve the contract for that amount. No further payer call is required (A1_04).

**What "the payer retains control" means in this reference.** The payer controls payment authorization by setting the contractual terms at deposit: who is paid, how much, by when, under which policy, for which evidence, and whose verification counts. Execution can only follow those conditions. The payer cannot unilaterally cancel a deposit after it is made, and is not asked to approve again after a VERIFIED result is registered; this is deliberate, so that a payee can rely on a funded deposit. The payer's protection when no acceptable VERIFIED result is registered by the deadline is the refund rule in section 7. The designated verifier is a trust choice, not a second payer veto. This is conditional settlement based on prior payer authorization.

**Testnet demonstration roles.** The planned payer is a Circle user-controlled smart contract wallet, with approval and deposit submitted as one batch confirmed through the payer’s wallet. Actual batch atomicity and wallet behaviour are to be established in the Testnet demonstration. The planned payee is a separate Circle developer-controlled wallet. **For the planned testnet demonstration, the payer will designate a verifier key operated by FidoMota.** The contract gives this key no privilege beyond being the payer's designated verifier for that deposit.

## 3. Verification outcomes

A signed result carries one of four outcome codes. Only VERIFIED can make a deposit payable.

| Result submitted for a DEPOSITED deposit | Contract behaviour | Payer outcome | Tests |
|---|---|---|---|
| VERIFIED (1), valid designated-verifier signature, all bindings and time checks pass | Accepted; deposit becomes PAYABLE; evidence use is consumed | Payment to payee if `release` succeeds | A1_01, A1_05 |
| FAILED (2) | Rejected (`NotVerified`), even with a valid signature; no state change | Eligible for refund if still DEPOSITED after deadline | A1_02, A5_06 |
| MISSING (3) | Rejected (`NotVerified`), even with a valid signature; no state change | Eligible for refund if still DEPOSITED after deadline | A1_02, A5_06 |
| UNSPECIFIED (0) or any other code | Rejected (`NotVerified`) | Eligible for refund if still DEPOSITED after deadline | A1_02 |
| No acceptable VERIFIED result registered by the deadline | Nothing to register | Eligible for refund if still DEPOSITED after deadline | A3_02 |

FAILED and MISSING are distinct off-chain verification outcomes. Neither makes a deposit payable. A rejected registration reverts: no successful registration event, state transition or consumption is recorded by this contract (a reverted transaction may still be recorded on-chain). A later valid VERIFIED result can still be registered at or before the deadline while the deposit remains eligible. Refund requires a separate successful call after the deadline. The FAILED and MISSING rejection paths were exercised offline; the planned live refund case deliberately submits no attestation, not a FAILED attestation.

## 4. Batch and policy binding

**Fixed at deposit.** The evidence target (source chain ID, anchor contract, anchor transaction hash, anchor log index, batch identifier hash, batch root) and a nonzero verification policy hash. There is no policy allowlist; the payer chooses the policy.

**Checked at registration.** Each target field and the policy hash in the signed result must equal the stored deposit terms (A2_03, A2_10). A verification result issued for one batch or policy is therefore rejected for a deposit that names a different batch or policy.

**Signature binding.** The verifier signs EIP-712 typed data `SettlementEvidence(bytes32 termsHash, bytes32 attestationHash)` in domain "FidoMota M2 Settlement Evidence", version "2", bound to the chain ID and the contract address.
- `termsHash` is the Keccak-256 of the ABI-encoded static fields: `TERMS_TAG`, settlement chain ID, settlement contract address, deposit ID, payer, payee, token, amount, deadline, `targetHash`, policy hash and verifier. `targetHash` uses `TARGET_TAG` and the six target fields in the order listed above.
- `attestationHash` is the EIP-712 struct hash of the full `M2Attestation.Attestation`, including all six target fields, policy hash, result hash, outcome, attestation ID, issuedAt, expiresAt and verifierEpoch. The verifier epoch must equal 1 (A2_04).
- A signature for one deposit, set of terms, domain, chain or contract is rejected for any other (A2_01, A2_02, A4_03). Changing any signed field invalidates the signature (A2_04).
- Signatures must be 65 bytes (`r || s || v`), with valid r, low-s and v equal to 27 or 28, and recover to the stored verifier (A2_05). Zero result hash or attestation ID is rejected (A2_08).

**Result validity window.** `issuedAt ≤ block time < expiresAt`, with `expiresAt − issuedAt ≤ 30 days` (A3_03, A3_04).

**What the contract does not check.** The contract checks the designated verifier's signed result against the deposit terms. It does not verify the evidence itself (no Merkle proof and no proof verification on-chain).

## 5. Evidence reuse protection

**Use key.** Each deposit reserves one use of its evidence for its ordered payer–payee pair:
- `evidenceKey = keccak256(abi.encode(CONTENT_TAG, sourceChainId, anchorContract, batchRoot))`
- `consumptionKey = keccak256(abi.encode(USE_TAG, payer, payee, evidenceKey))`

The tags are the Keccak-256 hashes of the strings `FIDOMOTA_M2_TARGET_V1`, `FIDOMOTA_M2_SETTLEMENT_TERMS_V2`, `FIDOMOTA_M2_CONTENT_V1` and `FIDOMOTA_M2_CONSUMPTION_V1` for TARGET_TAG, TERMS_TAG, CONTENT_TAG and USE_TAG respectively.

**Rules.**
- Only one active deposit may hold a use key; a second deposit for the same pair and evidence is rejected while the first is active (A4_01).
- Registration consumes the use permanently. The same pair cannot deposit against that evidence again, even with a re-anchored transaction, a different batch identifier, policy, verifier, amount or deadline, or after release (A4_05).
- A deposit's signed result cannot be replayed on another deposit (A4_03).
- A refunded deposit that was never registered releases its reservation without consuming the use, so the evidence can be used in a later deposit (A4_04).

**Not deduplicated (by design, A4_06).** A different payer–payee pair, a different contract deployment, or a different batch root, anchor contract or source chain is a different use.

## 6. Custody and settlement

- **Who holds funds.** Deposited USDC is held by the settlement contract. FidoMota has no discretionary custody or withdrawal authority over it. Like any caller, FidoMota may invoke only the contract’s permissionless, condition-bound release or refund path; a designated verifier signature can authorize registration only for the specified deposit.
- **Exact transfers.** Deposit, release and refund each move exactly the deposit amount and verify the balance changes; any shortfall, over-debit, failed call or invalid token return reverts the whole call (A5_02, A5_03, A5_04). Reentry is blocked on all entry points (A5_05).
- **Release.** Anyone may call `release` for a PAYABLE deposit. The full amount goes to the stored payee. Once registered in time, release is not blocked by a later deadline or result expiry (A1_03).
- **One terminal outcome.** If a deposit reaches a terminal state, it is either PAID or REFUNDED, never both; a terminal transition can occur at most once. The contract does not guarantee that a caller executes a transition or that a token transfer succeeds (A3_07).
- **No other outflows.** No partial payment, fee deduction, admin withdrawal or sweep exists. USDC sent to the contract outside `deposit` creates no entitlement and cannot be withdrawn (A5_07). Total locked funds are tracked and must stay backed by the contract balance (A5_01).
- **Service fees.** FidoMota's service fee is a separate payment and is not part of this contract.

## 7. Timeout and refund

- **Clock.** All time rules use Arc block time.
- **Registration window.** A result may be registered while block time ≤ deadline; at deadline + 1 second it is rejected (A3_01).
- **Refund.** Anyone may call `refund` for a deposit that is still DEPOSITED once block time > deadline. The full amount returns to the stored payer (A3_02, A1_02).
- **No refund after a valid result.** A PAYABLE deposit can never be refunded (A1_03).
- **Planned testnet profile.** Payout deposit deadline: creation + 7,200 seconds. Refund deposit deadline: creation + 900 seconds. At least 300 seconds must remain at approval and at submission. These are demonstration settings, not contract constants.

## 8. Dispute rules and limitations

- **No dispute mechanism.** The reference contract has no on-chain dispute, appeal, arbitration or pause. It settles only by sections 3–7.
- **Payer protection.** The payer chooses the verifier, policy, amount and deadline before depositing. If no acceptable VERIFIED result is registered by the deadline and the deposit remains DEPOSITED, the payer is eligible for a full refund through a successful `refund` call.
- **Finality of a VERIFIED result.** Once an acceptable VERIFIED result is registered, the contract has no cancellation, refund or dispute path for that PAYABLE deposit. Release remains conditional on a successful call and token transfer. Any later disagreement is outside the contract; it does not provide an arbitration or resolution mechanism.
- **Verifier trust.** The contract cannot tell whether a designated verifier's VERIFIED result is true. A dishonest designated verifier's correctly formed VERIFIED result is accepted (A2_11). The payer bears this trust choice when designating the verifier. In the planned testnet demonstration that verifier will be operated by FidoMota. Independent verification by multiple parties is a future direction and is not part of this reference.
- **Token behaviour.** Transfers depend on the USDC token contract. If the token refuses a transfer, release or refund reverts. The contract does not guarantee that a later transfer will succeed; a token restriction may leave funds locked.
- **Testnet only.** Nothing here describes mainnet operation or real-value custody.

---

Offline test instructions are in [`verification/m2-arc-testnet/`](../verification/m2-arc-testnet/README.md). The testnet demonstration recording will be linked there after execution (PENDING).
