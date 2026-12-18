# FidoMota — batch 5643 evidence

The evidence files of real pipeline batch **5643** (`MG_BATCH_blake3_v1_20261214_1797272130227`, batch root `806d4625…6a8e`), byte for byte as the operational pipeline wrote them. The batch file itself is in [`../m3-arc-testnet/batches/batch-5643/`](../m3-arc-testnet/README.md).

They are verified with the M4 verifier: [`../m4-verify/`](../m4-verify/README.md), target `targets/batch-5643.json`. Its guide, [`../m4-verify/docs/VERIFICATION_GUIDE.md`](../m4-verify/docs/VERIFICATION_GUIDE.md), says what each check claims and how to reproduce it.

| File (`evidence/`) | Type | Bytes | SHA-256 | Read by |
|---|---|--:|---|---|
| `…segment0_record0.rust.full.zkvm.risc0.receipt.json` | receipt wrapper, `mg.zkvm.receipt.pending.v1` | 572,538 | `0d82d69b19d11e2a89f9b22b5de7e84c4855bfacc3a37cbb358c0934781f2cf6` | RECEIPT (the RISC Zero receipt inside it); DEEP_ANCHOR (`receipt_hash`) |
| `…segment0_record0.rust.full.zk_receipt_anchor_payload.json` | ZK receipt anchor payload, `mg.zk_receipt_anchor_payload.v1` | 5,592 | `99f5fb2db5ff11a771b95028cd6cde51e90fd88366407f1ed5f801e5400f42c8` | DEEP_ANCHOR (`payload_hash` and 12 local comparisons); BATCH_BINDING (`root_anchor`) |
| `…segment0_record0.rust.full.zk_receipt_anchor_fast_evidence.json` | FAST anchor evidence | 655 | `4a3f9a0b44c9566b873fae9f35f3771cbd7703244f5c6403b366b91eda55dfb4` | BATCH_BINDING (its SHA-256 = the payload's `root_anchor.root_anchor_evidence_sha256`) |
| `…segment0_record0.rust.full.envelope.json` | proof envelope, `mg.zk.proof_envelope.v1` | 4,391 | `ae54aa56de2b0d689e972e51308bd3cc2043dc6b9f206101bfb74dfd4f7199a2` | the envelope note only |
| `acceptance.json` | operational acceptance record, `mg.zk_receipt_anchor.acceptance.v1` | 3,865 | `00da29a6bec8fdd1d1052b8f404ac4ae009bee58ee103c112bc9bf92532525b1` | the acceptance-record note only |

The file names start with `MG_BATCH_blake3_v1_20261214_1797272130227_`.

## Why the files are as written

The Sepolia transaction `0xad6ad302…6bac` (block 12337761) anchors six values for this batch. Two of them are hashes of these files:

- `receipt_hash` is the SHA-256 of the **receipt wrapper file**, every byte of it.
- `payload_hash` is the SHA-256 of the canonical JSON of the payload file (without `payload_hash` and `output_path`). The payload holds `commitments.envelope_hash`, the SHA-256 of the envelope file.

A change to any byte of the receipt wrapper or of the envelope, or to any value of the payload other than `payload_hash` and `output_path`, therefore no longer matches what is anchored. The files are published unchanged. The receipt wrapper and the envelope hold fields that describe the run that produced them: file paths on the producing host and, in the receipt wrapper, host information (host name, process ID, Node.js version, platform, architecture) and the prover's start and end times. The verifier reports these fields and never uses them as expectations (guide section 4.2).

## Envelope

- The SHA-256 of `…envelope.json` is `ae54aa56…99a2`. The payload's `commitments.envelope_hash` has the same value.
- The receipt wrapper's `envelope_hash` is `eae310ad…fb11`. The payload records it as `commitments.receipt_claimed_envelope_hash`.
- The two values differ. No file with SHA-256 `eae310ad…fb11` is part of this repository.
- The envelope is not a guest input, not one of the six anchored values and not covered by the receipt. The verifier reports the comparison as a note (`notes.envelope` of its result) and it changes no verdict.

## Manifest

`SHA256SUMS` lists this README and the five evidence files.

```sh
cd verification/m4-batch-5643 && sha256sum --strict -c SHA256SUMS
```
