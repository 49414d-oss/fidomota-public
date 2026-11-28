# Engineering Dev Log — 2026-11-28

**Brand:** FidoMota
**Project:** MOTION GATE

## MOTION GATE — Verifier Assurance: Official RISC Zero Cross-Verification and Rebuild Comparison

**Status:** `ASSURANCE_PARTIAL` — cross-verification succeeded, guest reproduction succeeded, host rebuild matched except for two recorded fields

## Summary

The Mission-001 acceptance record left the Rust verifier's build provenance as `UNKNOWN`. This work strengthens trust in the verification tooling itself. It does not revisit the Mission-001 result.

The original Mission-001 receipt was successfully re-verified using a separately implemented verifier based on the official RISC Zero 3.0.5 library. Rebuilding from source commit 52b3655 reproduced the guest ELF, guest binary and image ID exactly. The rebuilt host binary matches the original byte for byte outside the embedded build path and GNU Build ID field. All receipt and journal bindings matched the original accepted evidence.

The program, its lock file and its recorded output are published in the [Mission-001 verifier assurance package](../verification/mission-001/verifier-assurance/README.md).

## Official RISC Zero Cross-Verification

A separate re-verification program was written against the public API of the official crates.io `risc0-zkvm` 3.0.5 crate. It neither imports nor copies MOTION GATE operational code. Its RISC Zero crate checksums match the lock file of the operational host verifier. Dev mode is blocked three ways: by a compile-time feature, by refusing to run when `RISC0_DEV_MODE` is present, and by checking the verifier context.

| Field | Recorded result |
| --- | --- |
| Result | `RECEIPT_VERIFY_OK`, exit code 0 |
| Receipt file SHA-256 | `5a862ac8cd4539c9db37d521ab30b7f4c9a45222cb715ede9bb6fc84f856e16b` |
| Image ID | `365a458af01b335e1855f7f878eaa3976ed42ad16edad4c4bdb679cdfb66621b` |
| Journal | 109 bytes |
| Receipt kind | `Composite` |

## Evidence Binding

The receipt bytes the program read have the SHA-256 recorded in the published acceptance record. The full journal equals the record's expected journal, the journal SHA-256 is `7ab63e9e…d59f`, and journal bytes 45–76 are the batch root `4d1569b7…846d15f`.

## Verifier Rebuild from Source

The operational verifier was rebuilt offline in an isolated directory from commit `52b3655`, with the same lock files and toolchains (rustc 1.95.0 for the host; rzup rust 1.94.1 and cargo-risczero 3.0.5 for the guest).

| Comparison | Result |
| --- | --- |
| Guest image ID | Identical |
| Guest ELF and guest binary | Bit-for-bit identical; the guest binary is embedded unchanged in the pinned host binary |
| Host binary | Identical outside the embedded build path (one 51-byte occurrence, compared at equal length) and the 20-byte GNU Build ID field |

The cause of the Build ID difference is not asserted, because the linker's Build ID computation was not reproduced separately.

## Why the Result Is `ASSURANCE_PARTIAL`

The pre-defined criterion for the host binary was a match after replacing the build path only. The Build ID field still differed, so the host binary is not a bit-for-bit reproduction. Cross-verification, evidence binding and guest reproduction all succeeded.

## Verification Scope

Verification was performed off-chain. Receipt verification covers the guest image ID and the journal. The host binary is not a bit-for-bit reproduction. The Mission-001 receipt file is not yet published, so external reviewers can currently inspect the source, the lock file and the recorded output. Publication of the receipt and external reproduction remain future work.

## Next Engineering Focus

- Publication of the Mission-001 receipt file for external re-verification.
- External reproduction of the Mission-001 workflow.
- Payer-controlled USDC settlement on Arc, connecting verified machine evidence to programmable payment.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*

*Observe. Record. Prove. Verify.*
