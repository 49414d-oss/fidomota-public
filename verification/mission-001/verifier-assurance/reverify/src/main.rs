//! Mission-001 receipt re-verifier: separate implementation on the official risc0-zkvm 3.0.5 library.
//!
//! Uses only the public API of the official crates.io `risc0-zkvm` crate,
//! plus `serde_json` and `hex` for (de)serialization. No Motion Gate
//! operational code is imported, copied, or path-referenced.
//!
//! Usage:
//!   m001_b1858_receipt_reverify <receipt_file> <image_id_hex64> <expected_journal_hex>
//!
//! Image ID hex convention: 8 x u32 words, each written as 8 hex digits
//! (`{word:08x}`), concatenated. This is how the operating host prints
//! `guest_image_id_hex`. The words are turned into a `Digest` with the
//! official `Digest::from([u32; 8])`, and the canonical byte hex of that
//! digest is printed as well.
//!
//! Receipt file format (`risc0_receipt_serde_json_v1`): a JSON object, or an
//! object under the key `risc0_receipt`, with
//!   "cryptographic_receipt_format": "risc0_receipt_serde_json_v1"
//!   "cryptographic_receipt_json":   "<serde_json of risc0_zkvm::Receipt>"
//!
//! Exit code 0 and first line `RECEIPT_VERIFY_OK` only when the receipt
//! verifies against the image ID and the journal matches the expected bytes.

use risc0_zkvm::sha::{Impl as ShaImpl, Sha256};
use risc0_zkvm::{Digest, InnerReceipt, Receipt, VerifierContext};
use std::io::Read;
use std::process::ExitCode;

const RECEIPT_FORMAT: &str = "risc0_receipt_serde_json_v1";
const MAX_FILE_BYTES: u64 = 64 * 1024 * 1024;

fn print_versions() {
    println!("crate risc0-zkvm={}", risc0_zkvm::VERSION);
    println!("crate_pins serde_json==1.0.149 hex==0.4.3 (see Cargo.lock checksums)");
    println!("program {}={}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
}

fn fail(reason: &str) -> ExitCode {
    println!("RECEIPT_VERIFY_FAIL");
    println!("reason={reason}");
    print_versions();
    ExitCode::FAILURE
}

fn parse_image_id(s: &str) -> Result<[u32; 8], String> {
    if s.len() != 64 || !s.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("image_id must be 64 hex characters".into());
    }
    let mut words = [0u32; 8];
    for (i, w) in words.iter_mut().enumerate() {
        *w = u32::from_str_radix(&s[i * 8..i * 8 + 8], 16)
            .map_err(|e| format!("image_id word {i}: {e}"))?;
    }
    Ok(words)
}

fn run() -> Result<Vec<String>, String> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 4 {
        return Err("usage: <receipt_file> <image_id_hex64> <expected_journal_hex>".into());
    }

    // Dev mode guard 1: refuse to run at all if RISC0_DEV_MODE is present,
    // whatever its value.
    if std::env::var_os("RISC0_DEV_MODE").is_some() {
        return Err("RISC0_DEV_MODE is set; refusing to run (unset it)".into());
    }
    // Dev mode guard 2: the default verifier context must report dev mode off.
    // (Guard 3 is the compile-time `disable-dev-mode` feature in Cargo.toml.)
    if VerifierContext::default().dev_mode() {
        return Err("VerifierContext::default() reports dev_mode=true".into());
    }

    let words = parse_image_id(&args[2])?;
    let image_id = Digest::from(words);

    let expected_journal =
        hex::decode(&args[3]).map_err(|e| format!("expected_journal_hex: {e}"))?;
    if expected_journal.is_empty() {
        return Err("expected_journal_hex is empty".into());
    }

    let file = std::fs::File::open(&args[1]).map_err(|e| format!("open receipt file: {e}"))?;
    let meta = file.metadata().map_err(|e| format!("stat receipt file: {e}"))?;
    if !meta.is_file() || meta.len() > MAX_FILE_BYTES {
        return Err("receipt file is not a bounded regular file".into());
    }
    let mut bytes = Vec::new();
    file.take(MAX_FILE_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| format!("read receipt file: {e}"))?;
    if bytes.len() as u64 != meta.len() {
        return Err("receipt file size changed while reading".into());
    }
    let file_sha256 = hex::encode(ShaImpl::hash_bytes(&bytes).as_bytes());

    let doc: serde_json::Value =
        serde_json::from_slice(&bytes).map_err(|e| format!("receipt file JSON: {e}"))?;
    let material = doc.get("risc0_receipt").unwrap_or(&doc);
    if material.get("cryptographic_receipt_format").and_then(|v| v.as_str())
        != Some(RECEIPT_FORMAT)
    {
        return Err(format!("cryptographic_receipt_format is not {RECEIPT_FORMAT}"));
    }
    let encoded = material
        .get("cryptographic_receipt_json")
        .and_then(|v| v.as_str())
        .ok_or("cryptographic_receipt_json missing or not a string")?;

    let receipt: Receipt =
        serde_json::from_str(encoded).map_err(|e| format!("Receipt deserialize: {e}"))?;

    let inner_kind = match &receipt.inner {
        InnerReceipt::Composite(_) => "Composite",
        InnerReceipt::Succinct(_) => "Succinct",
        InnerReceipt::Groth16(_) => "Groth16",
        InnerReceipt::Fake(_) => return Err("fake receipt refused".into()),
        _ => return Err("unknown InnerReceipt variant refused".into()),
    };

    // Official verification: seal, claim, image ID, exit code, journal digest.
    receipt
        .verify(image_id)
        .map_err(|e| format!("receipt.verify(image_id) failed: {e}"))?;

    // Full byte equality of the journal against the expected value.
    if receipt.journal.bytes.len() != expected_journal.len() {
        return Err(format!(
            "journal length mismatch: receipt={} expected={}",
            receipt.journal.bytes.len(),
            expected_journal.len()
        ));
    }
    if receipt.journal.bytes != expected_journal {
        return Err("journal bytes mismatch".into());
    }

    Ok(vec![
        format!("image_id_words_hex={}", args[2].to_ascii_lowercase()),
        format!("image_id_digest_bytes_hex={}", hex::encode(image_id.as_bytes())),
        format!("journal_len={}", receipt.journal.bytes.len()),
        format!("journal_hex={}", hex::encode(&receipt.journal.bytes)),
        format!("receipt_inner_kind={inner_kind}"),
        format!("receipt_file_sha256={file_sha256}"),
        format!("receipt_file_bytes={}", bytes.len()),
        "dev_mode=off (env unset, context false, feature disable-dev-mode)".to_string(),
    ])
}

fn main() -> ExitCode {
    match run() {
        Ok(lines) => {
            println!("RECEIPT_VERIFY_OK");
            for l in lines {
                println!("{l}");
            }
            print_versions();
            ExitCode::SUCCESS
        }
        Err(reason) => fail(&reason),
    }
}
