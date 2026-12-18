# Engineering Dev Log — 2026-12-18

**Brand:** FidoMota  
**Project:** MOTION GATE  
**Track:** M4 — Public Verification and External Reproduction

## M4 — Public Verifier and Evidence for Real Pipeline Batch 5643

**Status:** Verifier, verification guide and batch 5643 evidence published — internal reproduction recorded; independent reproduction by an external reviewer not yet done

## Summary

FidoMota has published the [M4 verifier](../verification/m4-verify/README.md) and the [evidence of real pipeline batch 5643](../verification/m4-batch-5643/README.md). Together with the M1, M2 and M3 packages already in this repository, they let anyone check batch 5643 from its batch file to its FAST anchor on Arc Testnet and its ZK receipt anchor on Ethereum Sepolia, through public JSON-RPC endpoints. The RISC Zero receipt is checked by a re-verifier that whoever verifies builds from the pinned source; no result, binary or build made by FidoMota is used.

The [M3 package](2026-12-16-m3-real-pipeline-batches-reverified-arc-testnet.md) re-verified three batches against their Arc anchors, the FAST lane. M4 adds the DEEP lane for batch 5643: the receipt, its journal, the Sepolia anchor and the binding of both lanes to one batch root. The [verification guide](../verification/m4-verify/docs/VERIFICATION_GUIDE.md) states what each check claims, how a verdict is decided and how to reproduce the whole verification.

## Batch 5643

| Item | Value |
| --- | --- |
| Batch | `MG_BATCH_blake3_v1_20261214_1797272130227` |
| Batch root | `806d46257edb14f5bb7123fb7fa27d7b191d027cba279309e1b14e70e5566a8e` |
| Arc FAST root anchor | [Arc Testnet block 77329426](https://explorer.testnet.arc.io/tx/0x6b0bb0e55b895c79a5cb94e7d73e4c778a93f0c0573c5570fba64387dbe73a02) |
| Sepolia ZK receipt anchor | [Ethereum Sepolia block 12337761](https://sepolia.etherscan.io/tx/0xad6ad302420c17883309e53da6caa9850a9051214faa1fa485349b7ca1196bac), contract `0x76f09023e0ce912ff62ad796c2838630f8975f6f` |

The batch file is the one published in the M3 package. The five evidence files are published byte for byte as the operating pipeline wrote them: the receipt wrapper, the ZK receipt anchor payload, the FAST anchor evidence, the envelope and the acceptance record.

## What Is Published

| Package | Contents | Manifest SHA-256 |
| --- | --- | --- |
| [`verification/m4-verify/`](../verification/m4-verify/README.md) | The verifier (Python 3 standard library; version string `fidomota-m4-verify/1.3-draft`, SHA-256 `22077a10908647ad42a51874d22d755f99bfb406edd9b19bf1c01d6bec03e32b`), trust policy v2 (SHA-256 `8019e8891d47e36d669b84d5cfdbf2bf40786e7c07a41fe8a1613cb42dbc2e2a`), four targets, the recorded RPC answers of a live run of December 18 for offline replay, the verification guide, the run-contract check, the whole reproduction and tests of the verifier | `277bce68c3c0a2e0b5808460a7e48cb8ebe0bd813ba7ba7c06265efc3e7ec513` |
| [`verification/m4-batch-5643/`](../verification/m4-batch-5643/README.md) | The five evidence files of batch 5643, unchanged, and a README | `27278da5226105d5bb1f1f55b45db267ecf85503c3cf2b45ccf30d5ce00917c2` |

## What the Verifier Checks

Six checks. The trust policy says what the evidence is checked against; no value the target or the evidence states about itself is used as an expectation.

- **BATCH_RECOMPUTE.** The batch root is rebuilt from the leaf slots of the batch file by the unmodified M3 verifier, pinned by SHA-256.
- **FAST_ANCHOR.** The M3 verifier decides the Arc anchor as it always has; the M4 verifier also looks for contradictions with the recomputed root in the same answers.
- **RECEIPT.** The re-verifier, built from the official `risc0-zkvm` 3.0.5 source pinned by the trust policy, verifies the receipt for the trust-policy image ID. Its journal must equal, byte for byte, the 109-byte journal built from the recomputed roots and the trust-policy values.
- **DEEP_ANCHOR.** On at least one Sepolia source, the transaction, its receipt, its block and the `ZkReceiptAnchored` event must hold, and the six anchored commitments must equal six values recomputed or taken from the trust policy, among them the hash of the receipt wrapper file and the recomputed hash of the payload.
- **BATCH_BINDING.** Both anchors and the receipt journal carry the recomputed batch root, the payload names the FAST anchor, and the FAST block is earlier than the DEEP block.
- **SETTLEMENT_REFERENCE.** The M2 settlement deposits on Arc Testnet are checked as a separate reference. They are bound to M1 synthetic anchors, not to batch 5643, and no settlement of batch 5643 is claimed.

Batch 5643 is the target of all six checks. Batch 5641, the Mission-001 batch, and batch 5642 are FAST-only targets. The tampered M3 copy of batch 5643 is a FAST target that must be rejected.

Results are `PASS`, `PASS_REDUCED`, `INCOMPLETE` and `REJECT`. The whole reproduction (guide section 11) ends with status 0 (`REPRODUCED`, live chain evidence included), 2 (`REPRODUCED OFFLINE ONLY`: every step as expected, but a live run was `INCOMPLETE` because the endpoints did not serve enough) or 1 (`NOT REPRODUCED`).

## Why the Evidence Files Are Unchanged

The Sepolia anchor commits `receipt_hash`, the SHA-256 of the receipt wrapper file, and `payload_hash`, the SHA-256 of the payload's canonical JSON. The payload holds the SHA-256 of the envelope and of the FAST anchor evidence. Changing these files would break that match, so they are published as written. The receipt wrapper and the envelope contain file paths and host information of the host that produced them; the verifier reports these fields and never uses them as expectations.

The envelope file's SHA-256, `ae54aa56…99a2`, equals the payload's `commitments.envelope_hash`. The receipt wrapper records another envelope hash, `eae310ad…fb11`. No file with that hash is part of this repository. The envelope is not a guest input and not one of the six anchored values; the verifier reports the comparison as a note, and it changes no verdict.

Descriptive text fields of the trust policy and the targets are part of their hashes but are never compared (guide section 14).

## Internal Reproduction

The runs below were made by FidoMota, on its own machine. They are internal reproductions. They are not an independent reproduction by an external reviewer.

On December 18, 2026 (UTC), the whole reproduction ran three times, each from a new local clone holding the published package files byte for byte. Each run used a new work directory and an empty crate cache (131 crates downloaded from crates.io), the default public endpoints, Python 3.13.3 and Rust 1.95.0 on Linux x86_64.

| Run (UTC) | Status | Live FULL on batch 5643 |
| --- | --- | --- |
| 19:09–19:10 | **2** — `REPRODUCED OFFLINE ONLY` | `INCOMPLETE`: SETTLEMENT_REFERENCE `INCOMPLETE` |
| 19:10–19:12 | **0** — `REPRODUCED` | `PASS_REDUCED` |
| 20:18–20:19 | **0** — `REPRODUCED` | `PASS_REDUCED` |

All 29 required steps were as expected in every run: the manifests, the self-tests, the re-verifier build, the replays of the recording with their stated verdicts and the live runs. In every run the live run on the tampered batch gave `REJECT`.

In the first run, BATCH_RECOMPUTE, RECEIPT, DEEP_ANCHOR and BATCH_BINDING gave `PASS`, and FAST_ANCHOR gave `PASS_REDUCED`. The live run as a whole was `INCOMPLETE` because no Arc source served every required settlement item. `rpc.testnet.arc.io` answered `null` to the receipt requests for the `Deposited` and `Released` transactions of M2 deposit 1, while it served the other three settlement receipts. `rpc.blockdaemon.testnet.arc.io` served none of the five receipts and reported pruned history for the M1 blocks. About 30 seconds after the first run, direct read requests to `rpc.testnet.arc.io` returned the receipts and transactions of all three deposit 1 transactions. The cause of the `null` answers was not established.

In the second and third runs, `rpc.testnet.arc.io` served all 24 settlement items and Arc FAST evidence, and the Sepolia endpoints `sepolia.gateway.tenderly.co` and `sepolia.drpc.org` each served all 10 DEEP_ANCHOR items. The second Arc endpoint served 8 of 24 settlement items and too little FAST evidence, so FAST_ANCHOR, SETTLEMENT_REFERENCE and the live FULL verdict were `PASS_REDUCED`. Each build wrote a re-verifier binary with a different SHA-256; the guide requires no common hash, and each run checked the binary its own build recorded.

The tests of the verifier (guide section 12) passed offline on the same files: properties all hold, 78 command-line control cases and 32 relation cases as expected.

A status depends on what third-party endpoints serve at the moment of the run. A status 0 here does not guarantee status 0 in another run.

## Scope

The endpoints are trusted for chain membership, block contents, finality and contract state; agreement between sources is checked, their independence is not. The verifier does not claim the truth of the physical observations, what the private guest does inside its execution, a run of the operational native verifier, the EIP-712 attestation signatures or the settlement contract's logic. A result file is not a proof to anyone else that a verification ran. Section 13 of the guide lists the limits. The runs above were on Linux x86_64 only.

## Next Engineering Focus

- Independent reproduction of the M4 verification by an external reviewer, from the published files only.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
