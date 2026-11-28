# FidoMota — MOTION GATE

## Mission-001 Verifier Assurance

**Result:** `ASSURANCE_PARTIAL` — official RISC Zero cross-verification succeeded, guest reproduction succeeded, host rebuild matched except for two recorded fields

The original Mission-001 receipt was successfully re-verified using a separately implemented verifier based on the official RISC Zero 3.0.5 library. Rebuilding from source commit 52b3655 reproduced the guest ELF, guest binary and image ID exactly. The rebuilt host binary matches the original byte for byte outside the embedded build path and GNU Build ID field. All receipt and journal bindings matched the original accepted evidence.

This package publishes the re-verification program, its lock file and its recorded output. It extends the [Mission-001 verification package](../README.md).

### Official RISC Zero Cross-Verification

The project re-verified the Mission-001 receipt with a separate program, `reverify/`. The program depends only on the official crates.io `risc0-zkvm` 3.0.5 crate plus `serde_json` and `hex`. It neither imports nor copies MOTION GATE operational code.

- **Dependency pins.** The checksums of the RISC Zero crates in `reverify/Cargo.lock` (`risc0-zkvm`, `risc0-binfmt`, `risc0-core`, `risc0-zkp`, `risc0-circuit-rv32im`, `risc0-circuit-recursion`, `risc0-groth16`, `risc0-zkvm-platform` and the other `risc0-*` entries) match the lock file of the operational host verifier.
- **Dev mode blocked three ways.** The `disable-dev-mode` crate feature is enabled at compile time. The program refuses to run if `RISC0_DEV_MODE` is present with any value. It also refuses if the default verifier context reports dev mode.
- **Verification.** The program rejects fake receipts, calls the official `receipt.verify(image_id)` and then compares the full journal bytes with the expected journal.

Recorded result (`output/cross_verify_output.txt`): `RECEIPT_VERIFY_OK`, exit code 0.

| Output field | Value |
| --- | --- |
| Receipt file SHA-256 | `5a862ac8cd4539c9db37d521ab30b7f4c9a45222cb715ede9bb6fc84f856e16b` |
| Receipt file size | 572458 bytes |
| Image ID (u32 words, `%08x` each) | `365a458af01b335e1855f7f878eaa3976ed42ad16edad4c4bdb679cdfb66621b` |
| Image ID (digest bytes) | `8a455a365e331bf0f8f7551897a3ea78d12ad46ec4d4da6ecd79b6bd1b6266fb` |
| Journal length | 109 bytes |
| Receipt kind | `Composite` |
| Library | `risc0-zkvm=3.0.5` |

### Evidence Binding

- The SHA-256 of the receipt bytes the program read equals `input_artifacts.receipt.sha256` in the published [`evidence/acceptance.json`](../evidence/acceptance.json).
- The full 109-byte journal equals `expected_journal_hex` in the same record.
- The journal SHA-256 is `7ab63e9ed7696c29a84ff26f79762f9b021064e6ee2416d2628a1472f932d59f`.
- Journal bytes 45–76 are the batch root `4d1569b7a06031e01e72cdc902ed22d92308c998ea9eeaabaac882a95846d15f`.

### Verifier Rebuild from Source

The operational verifier was rebuilt in an isolated directory, offline, from source commit `52b3655` of the private operational repository, with the same Cargo.lock files. Toolchains: rustc 1.95.0 for the host; rzup rust 1.94.1 and cargo-risczero 3.0.5 for the guest.

| Comparison | Result |
| --- | --- |
| Guest image ID | Identical (`365a458a…621b`) |
| Guest ELF | Bit-for-bit identical |
| Guest binary | Bit-for-bit identical; the same bytes are embedded once in the pinned host binary |
| Host binary, as built | Different SHA-256 (same size, 7227384 bytes) |
| Host binary, build path normalized | Different in one 20-byte region |

Host comparison in detail:

- The build directory path is embedded once in the host binary. The rebuild used a path of the same length (51 bytes), and the comparison replaced the original path with the rebuild path.
- After that replacement, the two binaries differ only in the 20-byte GNU Build ID field (`.note.gnu.build-id`). All other bytes are identical.
- The project does not assert why the Build ID value differs, because the linker's Build ID computation was not reproduced separately.

The pre-defined criterion was a match after replacing the build path only. The host binary did not meet that criterion, so it is not a bit-for-bit reproduction, and the assurance result is `ASSURANCE_PARTIAL`.

### Reproduce It Yourself

Build the re-verification program:

```sh
cd verification/mission-001/verifier-assurance/reverify
cargo build --release --locked
```

Run it:

```sh
target/release/m001_b1858_receipt_reverify <receipt_file> <image_id_hex64> <expected_journal_hex>
```

- `<image_id_hex64>`: the image ID as eight u32 words, each written as 8 hex digits.
- `<expected_journal_hex>`: `expected_journal_hex` from [`evidence/acceptance.json`](../evidence/acceptance.json).
- The program prints `RECEIPT_VERIFY_OK` and exits with 0 only when the receipt verifies and the journal matches.

The Mission-001 receipt file itself is not yet published. Today, external reviewers can inspect the source and lock file, check the published integrity manifest and compare the recorded output with the published acceptance record.

The published sources are byte-identical to the executed sources except for the first (comment) line; SHA-256 of the executed originals: `Cargo.toml` `1d9efb284662357f1460ba09dc6beddbc9707885ca3760961b2acf00c09802bf`, `src/main.rs` `427903faeb5d001ce699cdeed384b78d3ccc46c86803d953f8cae91f463b1c92`.

### Package Contents

| Path | Contents |
| --- | --- |
| `reverify/Cargo.toml` | Re-verification program manifest |
| `reverify/Cargo.lock` | Lock file used for the recorded build |
| `reverify/src/main.rs` | Re-verification program source |
| `output/cross_verify_output.txt` | Recorded output of the cross-verification run |
| `SHA256SUMS` | SHA-256 manifest of the published files |

```sh
cd verification/mission-001/verifier-assurance
sha256sum -c SHA256SUMS
```

### Scope

- Verification was performed off-chain.
- Receipt verification covers the guest image ID and the journal.
- The host binary is not a bit-for-bit reproduction (see Verifier Rebuild from Source).
- Publication of the receipt file and external reproduction are future work.

---

**FidoMota — MOTION GATE**

*Light Proof. Heavy Trust.*
