# FidoMota — Circle Arc Grant M3: public batch re-verification

This package lets anyone re-verify three real Mission-001 pipeline batches against their Arc Testnet anchors, with no access to FidoMota's operational database.

For each batch, the command:

1. recomputes the MerklePress batch root from the leaf slots of the batch file's records, using the production rule;
2. reads the batch's anchor transaction and event from the JSON-RPC endpoint(s) you choose;
3. compares the two 32-byte roots byte for byte.

No root value is read from the batch file.

**What a successful result means, and only this:** the root recomputed from the leaf slots (bytes 24–55) of the given file equals the anchor root observed on the chosen RPC endpoint(s). The anchor transaction, its block, the chain it belongs to and its finality are as reported by those endpoints. The verifier does not check consensus or block inclusion itself; that depends on the endpoints you choose to trust.

**Scope.** This package covers only the Arc Testnet FAST anchor and the batch file. ZK proofs, Ethereum Sepolia and dual finality are out of scope here; they are covered in the [Mission-001 package](../mission-001/README.md).

## Batches

All three were produced and anchored by the operating pipeline in three separate runs. Each run sealed its own hour segment, built its own batch and sent its own anchor transaction.

| Batch | Batch ID | Built (UTC) | Records | Segments | Arc block | Anchored (UTC) | Batch root |
|---|---|---|---|---|---|---|---|
| 5641 | `MG_BATCH_blake3_v1_20261120_1795198336847` | 2026-11-20 18:12 | 3 | 1 | 73250345 (log 10) | 2026-11-20 21:17 | `4d1569b7…d15f` |
| 5642 | `MG_BATCH_blake3_v1_20261212_1797041604070` | 2026-12-12 02:13 | 3 | 1 | 76873167 (log 7) | 2026-12-12 02:59 | `2ff8e964…b85f` |
| 5643 | `MG_BATCH_blake3_v1_20261214_1797272130227` | 2026-12-14 18:15 | 3 | 1 | 77329426 (log 0) | 2026-12-14 18:21 | `806d4625…6a8e` |

Anchor transactions on Arc Testnet (chain id 5042002), contract `0x19fcc7ee063349051441ca89dc9dc894ffa457d2`:

- 5641 [`0x9c8084fd…9b96`](https://explorer.testnet.arc.io/tx/0x9c8084fdb78334f0300fcd304bebb8ddafeccd756e73f5c1345f4b2370539b96)
- 5642 [`0x43497eb3…5d1d`](https://explorer.testnet.arc.io/tx/0x43497eb38d7821a4f31bee0aedb072bbbdf82c64bd88bdf958ef32c828585d1d)
- 5643 [`0x6b0bb0e5…3a02`](https://explorer.testnet.arc.io/tx/0x6b0bb0e55b895c79a5cb94e7d73e4c778a93f0c0573c5570fba64387dbe73a02)

The contract is the `MotionGateAnchorV0` deployment documented in the [M1 verification package](../m1-arc-testnet/README.md).

The records were produced from FidoMota's virtual device `MGVDEV_EV_0001` (asset `MGAST_EV_BAT_0001`). They are test data from a virtual device, not observations from a customer device.

## Contents

| Path | What |
|---|---|
| `verifier/m3_batch_verifier.py` | The re-verification command. Python standard library only |
| `verifier/m1_public_verifier.py` | The published M1 verifier, byte-identical (SHA-256 `48dc0b21…42fe`). M3 reuses its Keccak-256 and stored-block brotli decoder, and refuses to load it if the hash differs (exit 3, nothing is run) |
| `batches/batch-<n>/segment0.evidence.bin` | The batch's evidence records: the original segment file bytes, unchanged |
| `batches/batch-<n>/batch.json` | Descriptor: batch ID, format, record count, file SHA-256, anchor transaction and block number. It holds no root |
| `expected/m3_expected.json` | Values recorded by the operating pipeline, used only for the optional `--expected` comparison |
| `tests/tampered-5643/` | Batch 5643 with one bit flipped in a leaf (see below) |
| `output/` | Recorded runs of 2026-12-16 (UTC): verify consoles, JSON results, raw RPC responses, self-test and negative-control consoles |
| `SHA256SUMS` | SHA-256 manifest of every file above |

**Python version.** The verifier was run and tested with Python 3.13.3 only. Other versions have not been tested.

## Reproduce

```sh
# 1. consistency of these files with SHA256SUMS
sha256sum -c SHA256SUMS

# 2. offline self-test: BLAKE3 against the 35 official test vectors, Merkle pair rule,
#    two-segment aggregation on a synthetic batch, Keccak-256
python3 -I -B verifier/m3_batch_verifier.py selftest

# 3. re-verify each batch against its Arc anchor (live, read-only)
python3 -I -B verifier/m3_batch_verifier.py verify batches/batch-5641
python3 -I -B verifier/m3_batch_verifier.py verify batches/batch-5642
python3 -I -B verifier/m3_batch_verifier.py verify batches/batch-5643
#    optional: --expected expected/m3_expected.json   also compare with the recorded values (list below)
#              --rpc <Arc Testnet JSON-RPC URL>        choose endpoints (repeatable, each exact URL string once)
#              --out-json FILE --save-responses FILE    save results (files must not exist)

# 4. tampered batch: must be rejected
python3 -I -B verifier/m3_batch_verifier.py verify tests/tampered-5643

# 5. offline negative controls: a regression test run on the bundled 5643 recording
#    (output/verify_5643.rpc_responses.json): its answers with injected faults, malformed
#    JSON-RPC bodies, malformed, repeated or inconsistent inputs (descriptor, segment file,
#    expected file, --rpc values, command-line options, output files). It is made for this
#    recording; running it on other recordings is not a supported use.
python3 -I -B verifier/m3_batch_verifier.py negative batches/batch-5643 \
    --responses output/verify_5643.rpc_responses.json --expected expected/m3_expected.json
```

**About step 1.** `sha256sum -c` only shows that the files match this `SHA256SUMS`. It shows that they are FidoMota's published files only if you obtained `SHA256SUMS` through a channel you trust, such as the repository commit.

**Read methods only.** No wallet, key or API key is needed. The verifier sends only `eth_chainId`, `eth_getCode`, `eth_getTransactionByHash`, `eth_getTransactionReceipt`, `eth_getBlockByNumber` and `eth_getLogs`.

**Python options and network.** `-I` isolates Python from Python-specific environment settings and `-B` stops it writing `__pycache__` files. The HTTP client still follows the system proxy settings, such as `https_proxy`.

**Saved files.** `--out-json` and `--save-responses` write the RPC URLs you used and the providers' error messages into the files. Do not pass URLs that contain credentials if you plan to share them. A `--save-responses` file is a list with one entry per source, in the order given, each holding every call with its answer; the `negative` command reads this format.

## Batch file format and root rule

The rules below are the production MerklePress rules for the `blake3_v1` hash world (record version 2).

**Record layout.** A segment file is a sequence of fixed 72-byte records, all fields big-endian:

| Bytes | Field |
|---|---|
| 0–7 | observation time (µs) |
| 8–15 | asset identifier hash: XXH64, seed `0x4d47545255544831`, of the asset ID |
| 16–23 | device identifier hash: the same XXH64 of the device ID |
| 24–55 | **leaf slot**: written by the writer as BLAKE3-256 of the ingest message (see "What the leaf is") |
| 56–59 | message sequence |
| 60–61 | event code |
| 62 | record version (2) |
| 63 | flags |
| 64–71 | reserved |

**Root rule.**
- The leaves are bytes 24–55 of each record, in file order.
- A node is `BLAKE3(left ‖ right)` over the raw 32-byte values.
- An odd last node is paired with itself.
- A single node is its own root.
- The segment root is built over the leaves. The batch root is built the same way over the segment roots, in batch order.

**Single-segment batches.** Each of the three batches has exactly one segment, so for each of them the batch root equals the segment root.

The step that combines several segment roots is therefore not exercised by these batches. It is checked only by the verifier's self-test, on a synthetic two-segment batch, against the rule as written above. It has not been checked against a real multi-segment batch.

## What the anchor root does and does not identify

The rule above is the one the existing anchors were made with, and it is not changed here. Two of its properties limit what a matching root can identify.

**Different leaf lists can give the same root.** No BLAKE3 collision is needed for this:
- *Duplication.* An odd last node is paired with itself, so `[a, b, c]` and `[a, b, c, c]` give the same root. So do 5 leaves and 6, 7 or 8 leaves that repeat the fifth.
- *No domain separation.* Leaves and internal nodes are hashed the same way and a single node is its own root. A two-leaf list `[BLAKE3(a‖b), BLAKE3(c‖c)]` therefore gives the same root as `[a, b, c]`.

The self-test demonstrates both. A different file, with a descriptor written to match it, can therefore be consistent with the same anchor.

**Most record bytes are outside the root.** Bytes 0–23 and 56–71 (time, identifier hashes, sequence, event code, version, flags, reserved) are not root inputs. The record version byte is only checked by the format check.

| Property of a batch file | Established by |
|---|---|
| its leaf list hashes to the anchored root | the anchor (this command) |
| record size, record count, record version byte, file SHA-256 | consistency between the file and its own `batch.json` only |
| that the file is the one FidoMota published | `SHA256SUMS`, if obtained through a trusted channel |
| record bytes outside the leaf slot | not by the anchor |

**What the tamper test shows.** It shows that the specific change made, one flipped bit in a leaf, is rejected. It does not show that every change to a batch file is rejected.

**Future anchors (not done here).** Making a root identify the exact tree would need domain-separated leaf and internal-node hashing and an explicit commitment to leaf count and structure. That would be a new anchor format. The meaning of the existing anchors stays as described here.

## What is checked

**This list is the whole guarantee.** The verifier makes the checks in this section and no others, and a result says nothing beyond them. A contradiction is found only when it falls under one of these checks. Fields of the answers that are not named here (for example gas values, signatures, `logsBloom`, `blockTimestamp`) are not read.

The checks run on each RPC source separately. The verifier then compares the sources with each other.

### 1. Inputs, before any RPC call

An option that is not given counts as not given. An option that is given is always read and checked, whatever it holds: a `--expected` file holding the JSON value `null` is an input error, not a missing file. Only inputs that pass every check below reach the RPC stage. Any failure ends the run with exit 3 before any endpoint is contacted.

- **JSON files** (`batch.json`, `--expected`): must be readable and parse as JSON with no object key given twice, no `NaN` or `Infinity`, and at most 64 levels of nesting.
- **`batch.json`:** types, required fields, the supported anchor contract, and each segment file named once. Every hash, address, number and file name in it must match its format as a whole string; a value with a trailing newline does not pass.
- **Segment files:** must be readable.
- **`--expected`:** type `fidomota.m3.expected.v1`, and an entry for this batch holding every value compared below, each in its format.
- **`--rpc`:** each value an `http://` or `https://` URL with a host and no fragment (no `#`), and no value given twice. Only the same string given twice is refused; URLs are not normalised. Each value is one source, so URLs written differently are different sources even when they reach the same server (for example `/rpc` and `/rpc?`, or with and without `:443`). A different URL does not mean an independent operator.
- **Options:** an option that takes one value may be given once, whatever its first value (also when the first value equals the default). `--timeout` is 1 to 600 seconds. `--out-json` and `--save-responses` must name two different files that do not exist yet; both are created before any RPC call. A usage error also exits 3.

**Batch file (local).** The declared layout must equal the constants above, then:
- the segment count and indices;
- file size = `record_count × 72`;
- file SHA-256 = the value in `batch.json`;
- every record version byte = 2;
- the root is recomputed.

A batch file that fails these checks is rejected before any RPC call.

### 2. How answers are taken in

- **One source per `--rpc` value.** Every RPC call is made even if others fail. Each source is fetched and evaluated on its own and kept in a list; no answer or check result of one source is stored under another's name, and none is replaced by a later answer.
- **Every call is recorded.** Each call is recorded once in the `--save-responses` file with its outcome: a well-formed result as its decoded JSON value; an RPC error, a transport failure or a malformed answer as a short message (for an RPC error, its code and the first 200 characters of its message). HTTP bodies and complete error objects are not stored. A recorded `ok` value is the `result` taken from the JSON-RPC envelope; the method's result schema is applied afterwards, when the answer is evaluated, so a recorded `ok` value can still be judged `INVALID`. A call is retried only on HTTP status 429 or a JSON-RPC error whose integer `code` is exactly -32005; this is decided on the status or code, never on the message text, and no other answer is retried. The earlier answers of a retried call are kept with it under `retried`, as messages. They are errors and are not evidence.
- **Body and envelope.** A body must be JSON under the same rules as the input files (no key given twice, no `NaN`, at most 64 levels) and a JSON-RPC 2.0 response to the request (`jsonrpc`, request `id`, exactly one of `result` and `error`). An `error` must be an object with an integer `code` and a string `message` (JSON-RPC 2.0 §5.1); only such an error counts as an RPC error, anything else is a malformed answer.
- **Schema.** Each answer is checked against the method's result schema: every field this section names, each matched as a whole string. The optional fields `transactionIndex`, the transaction's `chainId` and the receipt's `from` and `to` are checked when present; `null` is not the same as absent.

### 3. Minimum anchor evidence (required on at least one source)

- chain id 5042002;
- runtime code SHA-256 `298af41a…1363` (`MotionGateAnchorV0`) **at the anchor's block height**;
- block number = the requested height, and the block lists the transaction;
- the transaction, taken only from `eth_getTransactionByHash`: its hash, block number and block hash match the request and the block; `to` = the contract; calldata is `anchor(root, meta)` (68 bytes). If that call returns no transaction, these checks stay unchecked; the transaction is not taken from any other answer;
- exactly one `Anchored` event for this transaction, from the receipt or from `eth_getLogs`, with:
  - `removed` not true;
  - matching transaction hash, block number and block hash;
  - the right topic0;
  - in every copy (receipt and `eth_getLogs`), four topics, a `who` word that is an address (its first 12 bytes zero) and `data` of one 32-byte word, whether or not the transaction or the block was served;
  - `meta` and `root` equal to the calldata;
  - `who` equal to the transaction sender;
  - the `ts` word equal to the block timestamp;
- **the recomputed batch root equals the event root.**

### 4. Supplementary checks

- receipt transaction hash, block number, block hash, status `0x1` and its `Anchored` log;
- `eth_getLogs` holding exactly one `Anchored` log for the transaction;
- the receipt's copy and the `eth_getLogs` copy of that log being equal on every field both report;
- the anchor block being at or below the block that this source reports as `finalized`;
- **identity**, below.

**Identity.** For each object in the table, every value that any answer of the source reports for it must be the same, and equal the requested value where there is one. This applies whether or not the object's own answer was served. When the values agree, the block hash, the anchor transaction's position, the chain id and the sender take part in the comparison across sources.

| Object | Must equal | Reported by |
|---|---|---|
| block number | the anchor height | block `number`; `blockNumber` of the transaction, the receipt, every receipt log and every `eth_getLogs` entry |
| block hash | one value | block `hash`; `blockHash` of the transaction, the receipt, every receipt log and every `eth_getLogs` entry |
| chain id | 5042002 | `eth_chainId`; the transaction's `chainId` |
| anchor transaction | the requested hash | transaction `hash`; receipt `transactionHash`; `transactionHash` of every receipt log |
| anchor transaction's position in the block | one value | its place in the block's `transactions`; `transactionIndex` of the transaction, the receipt, and every receipt log and `eth_getLogs` entry of that transaction |
| contract | `0x19fcc7ee…57d2` | transaction `to`; receipt `to`; `address` of every `eth_getLogs` entry |
| sender | one value | transaction `from`; receipt `from`; `who` of each `Anchored` log copy |

Two relations over the same answers:
- **one transaction per position, one position per transaction:** over every (`transactionHash`, `transactionIndex`) pair that the block's `transactions` list, the transaction, the receipt, the receipt logs and the `eth_getLogs` entries report;
- **one log per `logIndex`:** every receipt log and `eth_getLogs` entry with the same `logIndex` must be the same log (address, topics, data, block number and hash, transaction hash, `removed`).

Supplementary checks are not needed for `PASS_REDUCED`. A supplementary check that fails on a well-formed answer still produces `REJECT`.

### 5. Across sources

chain id, code hash, block hash and timestamp, anchor transaction position, sender, calldata, log index, event topics and data, and anchored root must be identical on every source that served them.

### 6. `--expected` compares exactly these

- Against the file: batch ID, record count, segment roots, batch root.
- Against `batch.json`: anchor transaction hash and block number.
- Against each source: block hash, log index, sender, meta, event timestamp, and the anchored root against the expected batch root. Each is compared with every value that a well-formed answer of the source reports for it, whether or not the transaction or the block was served and whether or not the minimum anchor evidence is complete:
  - block hash: every answer listed for it under identity;
  - log index: each `Anchored` log copy;
  - sender: transaction `from`, receipt `from`, `who` of each `Anchored` log copy;
  - meta: the calldata, and `meta` of each `Anchored` log copy;
  - event timestamp: the block timestamp, and the `ts` word of each `Anchored` log copy;
  - anchored root: the calldata root, and `root` of each `Anchored` log copy.

  If any of these values differs from the expected value, the result is `REJECT`. If none was reported, the comparison did not run.

## Verdicts and exit codes

| exit | verdict | meaning |
|---|---|---|
| 0 | `PASS` | the roots match, and **every** check ran and passed on **every** source contacted (a source is one `--rpc` URL; see "Sources are counted by URL" under General limits) |
| 4 | `PASS_REDUCED` | the roots match and nothing failed, at least one source supplied the full minimum anchor evidence, but some checks could not run. The verdict lists, per source, the checks not run and the answers that were missing or malformed |
| 1 | `REJECT` | the roots differ, the batch file is invalid, a listed check fails on a well-formed answer, sources disagree, or a value differs from `--expected` |
| 2 | `INCOMPLETE` | nothing failed, but no source supplied the minimum anchor evidence |
| 3 | — | input error: an input check of section 1 failed (malformed, unreadable or repeated input, unsupported anchor contract, usage error). Raised before any RPC call. Also when the pinned M1 verifier (`verifier/m1_public_verifier.py`) cannot be read or its SHA-256 differs: it is not loaded and nothing runs |

**How unusable answers are treated.**
- A missing answer (null, an RPC error or a transport failure) makes the dependent checks `UNAVAILABLE`.
- An answer that breaks the body rules, the envelope or the schema is `INVALID`. None of its fields is used, either as evidence or as a contradiction.
- Neither can produce `PASS`.
- A listed check that fails on a well-formed answer produces `REJECT`, even when other calls on that source failed and even when another source passed. Lack of evidence gives `INCOMPLETE` or `PASS_REDUCED`; a failed check gives `REJECT`.

## Recorded result (2026-12-16 UTC, `output/`)

All verify runs used `--expected`, except the tampered batch.

| Run | Verdict | Sources |
|---|---|---|
| batch 5641 | **PASS_REDUCED** (exit 4) | `rpc.testnet.arc.io`: 43/43. `rpc.blockdaemon.testnet.arc.io`: insufficient; it serves history only from block 77,000,000 and no state for that height |
| batch 5642 | **PASS_REDUCED** (exit 4) | `rpc.testnet.arc.io`: 43/43. `rpc.blockdaemon.testnet.arc.io`: insufficient (same history limit) |
| batch 5643 | **PASS** (exit 0) | both sources 43/43; 11/11 identifiers agree across sources |
| tampered 5643 | **REJECT** (exit 1) | both sources 36/37: the only failing check is the root comparison, recomputed `d159268e…3deb` ≠ anchored `806d4625…6a8e` |
| self-test | OK | |
| negative controls | all detected | 81 RPC-answer cases (recorded answers with injected faults), 22 JSON-RPC body, method and retry cases, 65 input cases and 13 command-line option and output-file cases each reached their stated verdict (181 in all). The input cases run through the verify path from the bytes of each file; all 33 input errors ended with 0 RPC calls. Without `--expected`, 164 cases were run (48 input cases, 27 input errors with 0 RPC calls); five RPC-answer cases that differ from `--expected` give `REJECT` with it and `INCOMPLETE` without it, as stated, and all other verdicts are the same |

So 5641 and 5642 were fully checked on one endpoint and 5643 on two.

**Results vary between runs.** The same endpoints have at times not returned a receipt, and the second endpoint's history window moves forward over time.

### Tamper test

`tests/tampered-5643` is batch 5643 with one bit flipped in the leaf of record index 1 (0-based, the second record): byte 96, `0x7d` → `0x7c`.

Its `batch.json` carries the tampered file's SHA-256, so the file checks pass and the rejection comes from the root comparison alone. This shows that this change is rejected; see "What the anchor root does and does not identify" for changes that are not.

## Where the published records come from

- **The evidence files are unchanged.** Each `segment0.evidence.bin` is byte-for-byte the operating pipeline's segment file.
- **The hashes match the batch-time record.** Each file's SHA-256 equals the evidence hash written into the batch manifest when the batch was built.
- **The batch manifest itself is not published,** because it holds internal storage paths. Its SHA-256 is given in `expected/m3_expected.json` as a provenance reference.
- **These are operator statements.** They can be checked against `SHA256SUMS` and the anchors only as far as described above.

## What the leaf is

The device messages are not published.

**From the ingest source code (not verified against the batch data):**
- **What the leaf is a digest of.** The leaf slot is BLAKE3 over the UTF-8 bytes of a JSON message that the ingest service assembles: `{schema_version "MG_FOUNDRY_V1", asset_id, device_id, node_id, lane, event_code, msg_seq, client_ts, measurements}`. That is not the raw bytes the device sent.
- **Where the values come from.** `device_id` and `event_code` come from the MQTT topic and its event mapping; `asset_id`, `msg_seq`, `client_ts` and `measurements` come from the message body.
- **How the record fields are made.** In the same step, the record's time field is `client_ts` in microseconds, its identifier fields are XXH64 of the same `asset_id` (the device ID if no asset ID is given) and `device_id`, and its sequence and event-code fields are the same values.
- **No ingest-time fallback on this path.** Its replay guard rejects a message without a valid `client_ts` before any record is written.
- **Not shown:** that the installed native writer was built from exactly this source.

**Checked in the published files:**
- the identifier hashes in all nine records equal XXH64 of `MGAST_EV_BAT_0001` and `MGVDEV_EV_0001` (`9b04f6cd8ae06869`, `58fb6a8c38b49930`);
- all nine times are whole milliseconds.

These are facts about the record fields only. Without the messages, a reader of this package cannot check that a record's fields or its leaf correspond to any particular message.

## Sender

`who` in the event is the address that sent the anchor transaction. The contract is permissionless: anyone can call `anchor()`.

The sender is the same address for all three batches (`0xc627…42b8`). `expected/m3_expected.json` records it as the operator's sending address. That this address belongs to FidoMota is an operator statement, not something this package proves.

## General limits

- **The endpoints are trusted.** Results depend on which endpoints are reachable and on what they report, including the finalized height and how much history they keep.
- **Sources are counted by URL.** A source is one `--rpc` value. Different URLs do not mean different or independent operators: two URLs can reach the same server or the same provider, and the verifier does not tell. "Every source" in `PASS` and "N of N sources" in a verdict count the URLs given.
- **Testnet only.** This is not a mainnet record.
