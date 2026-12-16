# Engineering Dev Log — 2026-12-16

**Brand:** FidoMota  
**Project:** MOTION GATE  
**Track:** M3 — Real Pipeline Batches on Arc

## M3 — Three Real Pipeline Batches Re-verified Against Their Arc Anchors

**Status:** Public re-verification package published — three batches match their Arc Testnet anchors; a tampered batch is rejected

## Summary

FidoMota has published the [M3 verification package](../verification/m3-arc-testnet/README.md). It re-verifies three batches produced by the operating MOTION GATE pipeline against their Arc Testnet anchors. Anyone can run it with the published batch files and public JSON-RPC endpoints; the operational database is not needed.

For each batch, the command recomputes the MerklePress batch root from the leaf slots of the batch file's records and compares it, byte for byte, with the root of the batch's `Anchored` event on Arc. No root value is read from the batch file. A copy of batch 5643 with one flipped leaf bit is rejected.

The [November 28 update](2026-11-28-mission-001-dual-finality-success.md) carried batch 5641 to Dual Finality. M3 extends the FAST-lane evidence to three batches from three separate pipeline runs and makes their anchor check reproducible outside the project. This covers the technical success criteria set out for the proposed M3 milestone: real pipeline batches, at least two separate runs, re-verification without the operational database and rejection of a tampered batch. It does not describe formal milestone acceptance by Circle Grants.

## The Three Batches

Each run sealed its own hour segment, built its own batch and sent its own anchor transaction to `MotionGateAnchorV0` (`0x19fcc7ee063349051441ca89dc9dc894ffa457d2`) on Arc Testnet (chain ID 5042002).

| Batch | Built (UTC) | Records | Arc block | Anchored (UTC) | Batch root |
| --- | --- | --- | --- | --- | --- |
| 5641 | 2026-11-20 18:12 | 3 | [73250345](https://explorer.testnet.arc.io/tx/0x9c8084fdb78334f0300fcd304bebb8ddafeccd756e73f5c1345f4b2370539b96) | 2026-11-20 21:17 | `4d1569b7…d15f` |
| 5642 | 2026-12-12 02:13 | 3 | [76873167](https://explorer.testnet.arc.io/tx/0x43497eb38d7821a4f31bee0aedb072bbbdf82c64bd88bdf958ef32c828585d1d) | 2026-12-12 02:59 | `2ff8e964…b85f` |
| 5643 | 2026-12-14 18:15 | 3 | [77329426](https://explorer.testnet.arc.io/tx/0x6b0bb0e55b895c79a5cb94e7d73e4c778a93f0c0573c5570fba64387dbe73a02) | 2026-12-14 18:21 | `806d4625…6a8e` |

The published evidence files are the operating pipeline's segment files, byte for byte, and their SHA-256 values equal the evidence hashes written into the batch manifests when the batches were built. The records come from the virtual device `MGVDEV_EV_0001`; they are test data, not measurements from a customer device.

## What the Verifier Checks

The verifier uses the Python standard library only and reuses the published M1 verifier, pinned by SHA-256, for Keccak-256. It sends six read methods and needs no wallet, key or API key.

- **The batch file.** Layout, record count, file SHA-256 and record version are checked, then the root is recomputed: BLAKE3 over raw 32-byte pairs, an odd last node paired with itself.
- **The anchor.** Chain ID, the contract's runtime code at the anchor height, the block, the transaction taken only from `eth_getTransactionByHash`, its `anchor(root, meta)` calldata and exactly one matching `Anchored` event. The recomputed root must equal the event root.
- **Consistency.** Every block number, block hash, transaction position, chain ID, contract and sender reported by any answer of a source must agree, and eleven identifiers must agree across sources. With `--expected`, recorded values are compared with every answer that reports them.
- **Inputs first.** The descriptor, the expected file and the RPC URLs are validated before any network call; an invalid input ends the run with exit code 3.

Each check is listed in the package README, and that list is the whole guarantee. Results are `PASS`, `PASS_REDUCED` (the roots match but some checks could not run), `REJECT` and `INCOMPLETE`. A failed check gives `REJECT` even when other calls failed; missing evidence never gives `PASS`.

## Recorded Results

December 16, 2026 (UTC), with the two default Arc Testnet RPC endpoints.

| Run | Verdict | Sources |
| --- | --- | --- |
| Batch 5641 | `PASS_REDUCED` | `rpc.testnet.arc.io`: 43/43. The second endpoint keeps history only from block 77,000,000 |
| Batch 5642 | `PASS_REDUCED` | `rpc.testnet.arc.io`: 43/43. Same history limit on the second endpoint |
| Batch 5643 | `PASS` | Both endpoints 43/43; 11/11 identifiers agree across them |
| Tampered 5643 | `REJECT` | Both endpoints 36/37; the only failing check is the root comparison |

The self-test checks the BLAKE3 implementation against the 35 official test vectors. The offline negative controls replay the recorded 5643 answers with injected faults and malformed inputs: 181 cases with `--expected` and 164 without, each reaching its stated verdict.

## Review

A separate review of the package's code, documentation and recorded runs preceded publication. It is not a third-party audit. The review recomputed the three roots with the official BLAKE3 C implementation, matched the published segment files to the operating originals and repeated the live runs. Its findings over eight rounds tightened how RPC answers are bound to the anchor, how a contradiction in one answer is kept when other calls fail and how inputs are validated. The eighth round, on December 16, returned PASS.

## Scope

A match shows that the root recomputed from the file's leaf slots equals the anchored root as reported by the chosen endpoints. Different leaf lists can give the same root under the existing MerklePress rule, and record bytes outside the leaf slot are not root inputs; the package README sets out what the anchor does and does not identify. Results depend on the endpoints used, and sources are counted by URL. Arc Testnet only.

## Next Engineering Focus

- M4 — public verification and external reproduction of the complete workflow.
- A future anchor format with domain-separated leaf and node hashing and a commitment to leaf count, so that a root identifies the exact tree.
- A check of multi-segment aggregation against a real multi-segment batch; the published batches each have one segment.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
