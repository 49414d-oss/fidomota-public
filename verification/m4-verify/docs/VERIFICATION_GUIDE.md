# FidoMota evidence verification guide

This guide describes the verifier `verification/m4-verify/verifier/fidomota_verify.py` (version string `fidomota-m4-verify/1.3-draft`, section 14), the trust policy `verification/m4-verify/policy/trust_policy_v2.json` and the targets in `verification/m4-verify/targets/`, at the commit that contains this guide. The batch 5643 evidence it verifies is in `verification/m4-batch-5643/`.

It is written for someone outside FidoMota who wants to verify FidoMota evidence and its Arc and Sepolia anchors on their own: with this guide, the files it names, Python 3, a Rust toolchain and public JSON-RPC endpoints. Nothing made by FidoMota is run: no result, no binary, no build.

| Section | |
|---|---|
| [1](#1-quick-start) | Quick start |
| [2](#2-what-a-pass-claims) | What a PASS claims (the whole guarantee) |
| [3](#3-how-the-verdict-is-decided) | How the verdict is decided |
| [4](#4-data-formats) | Data formats |
| [5](#5-hashing-rules) | Hashing rules |
| [6](#6-merkle-root-rebuild) | Merkle root rebuild |
| [7](#7-the-native-verifier-result-receipt) | The native verifier result (RECEIPT) |
| [8](#8-inputs-target-and-trust-policy) | Inputs: target and trust policy |
| [9](#9-running) | Running |
| [10](#10-results) | Results, and how to accept one |
| [11](#11-reproduce-everything) | Reproduce everything |
| [12](#12-tests-of-the-verifier) | Tests of the verifier |
| [13](#13-trust-and-limits) | Trust and limits |
| [14](#14-version) | Version |

---

## 1. Quick start

You need: Linux (x86_64 tested), **Python 3** (3.13.3 tested; standard library only), **Rust with cargo** (1.95.0 tested; only to build the receipt re-verifier, which downloads crates from crates.io), `git`, `sha256sum`, and network access to public JSON-RPC endpoints for live runs.

```sh
git clone https://github.com/49414d-oss/fidomota-public.git fidomota && cd fidomota
git checkout COMMIT        # the commit you chose to verify: it fixes every file below, the trust policy included
bash verification/m4-verify/tests/reproduce.sh /tmp/fidomota-repro      # a NEW directory outside the repository
```

The last line says whether the whole verification was reproduced (section 11). To verify by hand, from `verification/m4-verify`:

```sh
python3 -I -B verifier/fidomota_verify.py build-reverifier --policy policy/trust_policy_v2.json --out /tmp/my-reverifier
python3 -I -B verifier/fidomota_verify.py verify --profile FULL --target targets/batch-5643.json \
    --policy policy/trust_policy_v2.json --reverifier-build /tmp/my-reverifier --out-json /tmp/result.json
echo "exit $?"
```

The last console line is `OVERALL <verdict> (exit N)`. `-I -B`: Python ignores your environment and user site packages and writes no bytecode.

---

## 2. What a PASS claims

**Your trust anchors are the release you chose and its trust policy, never the evidence.** The *target* says what is verified and where its evidence is; the *trust policy* says what it is verified against. No value the target or the evidence states about itself is used as an expectation.

Six checks. A **profile** is a fixed set of them:

| Profile | Checks |
|---|---|
| `FAST` | BATCH_RECOMPUTE, FAST_ANCHOR |
| `DEEP` | BATCH_RECOMPUTE (it builds the expected journal), RECEIPT, DEEP_ANCHOR |
| `DUAL` | BATCH_RECOMPUTE, FAST_ANCHOR, RECEIPT, DEEP_ANCHOR, BATCH_BINDING |
| `SETTLEMENT` | SETTLEMENT_REFERENCE |
| `FULL` | all six |

The facts and relations listed in 2.1–2.7 are **the whole guarantee**. Nothing else an RPC answer holds is judged.

### 2.1 BATCH_RECOMPUTE

- The batch descriptor `batch.json` has the MerklePress `blake3_v1` format (section 4.1); each segment file has its stated record count (72-byte records), SHA-256 and record version 2.
- The leaf slots (record bytes 24–55) rebuild the segment roots and the batch root by the rule of section 6.
- If the trust policy's published expectations (`m3_expected.json`, pinned by SHA-256) list the batch: its slug, record count, segment roots, batch root and FAST anchor transaction and block equal theirs.
- This is the unmodified code of the hash-pinned M3 verifier. A failure is REJECT.

### 2.2 FAST_ANCHOR (Arc Testnet)

The **unmodified M3 verifier** (`verification/m3-arc-testnet/verifier/m3_batch_verifier.py`, SHA-256 `93742b02…5a7f`) decides FAST_ANCHOR exactly as it always has (M3 README, "What is checked"): chain ID, the anchor contract's code hash, the block and the transaction, `anchor(root, meta)` calldata, the `Anchored` event (root, meta, who, ts) and **its root = the recomputed batch root**, the published record. Its minimum evidence, on one source: chain ID, code, block, transaction, and the `Anchored` log from the receipt **or** from `eth_getLogs` (two copies are compared when both are served). Finality is supplementary.

In the same answers, this program also looks for **contradictions** (section 3.4), each judged on the values it compares: the anchor transaction's calldata and every copy of the anchor's `Anchored` log are compared with the recomputed batch root and the published record **even when M3 sets that answer aside as malformed** (a malformed field elsewhere in the same answer, or in the same log, does not hide them). A contradiction makes FAST_ANCHOR REJECT; otherwise the verdict is M3's. Nothing else this program finds (for example a malformed field) changes M3's verdict. The result shows M3's verdict (`m3_verdict`) and the final one apart.

### 2.3 RECEIPT (the native verifier result, its cryptographic part)

- A re-verifier that **you built** with `build-reverifier`, from the source the trust policy pins (official `risc0-zkvm` 3.0.5), unchanged since, verifies the RISC Zero receipt for the trust-policy image ID: seal, claim, image ID and journal digest (`receipt.verify(image_id)`).
- Its journal equals, byte for byte, the 109-byte journal built here (section 4.4) from the recomputed segment and batch roots and the trust-policy values.
- The re-verifier's own report names the same receipt file SHA-256, image ID, journal and library version; and the binary that ran is the one your build wrote (section 7).
- The operational native verifier is **not** run. Section 7 says what this does and does not show.

### 2.4 DEEP_ANCHOR (Ethereum Sepolia)

The target gives the locator: transaction `T`, block number `N`, block hash `H`. The trust policy gives chain `C`, contract `A`, authorized sender `S` and the contract's runtime code SHA-256. **On at least one source, every row below holds** (required); on every source, nothing contradicts.

| Evidence (one source) | Holds |
|---|---|
| `eth_chainId` | `C` |
| `eth_getCode(A, N)` | its SHA-256 = the trust-policy code hash |
| block at `N` | number `N`, hash `H`, its transaction list contains `T`, and it reports its timestamp |
| transaction `T` | hash `T`, block `N`/`H`, `to = A`, `from = S`, input = `anchorZkReceipt(bytes32×6)` (selector and length). When reported: `chainId = C`, `value = 0`, `transactionIndex` = `T`'s position in the block's list |
| receipt of `T` | transaction `T`, block `N`/`H`, `status = 1`, `to = A`, `from = S`; every log in it names `T`, `N`, `H` and is not removed; exactly one `ZkReceiptAnchored` log of `A`, of the event's ABI (4 topics, 5 data words, anchorer an address), anchorer = `S`, and it **reports** `removed: false` (a log without `removed` is a defect) |
| `eth_getLogs` (A, block N, topic0) | every entry is of `A`, block `N`/`H`, topic0; exactly one log of `T`; it **reports** `removed: false` (absent: a defect); it is at the same position (block hash, logIndex) as the receipt's copy |
| the event's `ts` | = the timestamp of the block at `N` that **this source** reported |
| six commitments | the calldata's six arguments = the event's six values (both copies) = the six independent values below |
| supplementary | the finalized height this source reports is `>= N` (a lower reported height contradicts) |

The six independent values: `payload_hash` (recomputed from the payload file, section 5), `batch_root` (recomputed), `receipt_hash` (SHA-256 of the receipt wrapper file), `journal_hash` (SHA-256 of the journal built here), `guest_image_id` and `verifier_program_hash` (trust policy). The payload file is also compared locally: its own `payload_hash` = the recomputed one; and its `batch_slug`, `commitments.{receipt_hash, journal_hash, guest_image_id, verifier_program_hash, batch_root, segment_root}`, `public_inputs.{batch_root, hash_world, lane, record_version}` and `root_anchor.batch_root` equal the independent or trust-policy values (12 comparisons). If only calldata was served, a commitment that differs is still a contradiction; the calldata alone does not establish the event.

### 2.5 BATCH_BINDING

Requires BATCH_RECOMPUTE and RECEIPT `PASS`, FAST_ANCHOR and DEEP_ANCHOR `PASS` or `PASS_REDUCED` (a premise that is REJECT makes the binding REJECT; one that is INCOMPLETE makes it INCOMPLETE). Then:

- every FAST `Anchored` root observed, the DEEP event `batchRoot` (every copy) and journal bytes 45–76 equal the recomputed batch root; journal bytes 13–44 equal the segment root;
- the payload's `root_anchor` names the FAST transaction, chain ID, contract and block number of `batch.json`, and its block hash is the FAST block hash observed;
- the FAST block timestamp is earlier than the DEEP block timestamp (trust-policy ordering `CROSS_CHAIN_FAST_INCLUSION_COMMITTED_BEFORE_ZK`);
- if the target provides the FAST evidence file: its SHA-256 = `payload.root_anchor.root_anchor_evidence_sha256` (a difference is REJECT).

Because `payload_hash` is anchored on Sepolia, the DEEP record also binds the FAST Arc transaction and block. The envelope and the acceptance record feed notes only (section 10.2); they never change a verdict.

### 2.6 SETTLEMENT_REFERENCE (Arc Testnet)

The target names M2 deposits (here 1 and 2), their stated status and amount, the M1 anchor each targets, their transactions and the terminal block; the M1 file names the M1 anchors. The trust policy names the settlement contract, token, tags, accepted policy hash and the M1 deployment. Each source's state is read at **the block it reports as finalized, by that block's hash** (`{"blockHash": H}`, EIP-1898). **On at least one source, every row holds** (required); on every source, nothing contradicts.

| Evidence (one source) | Holds |
|---|---|
| chain, state block | `eth_chainId` = the policy chain; the finalized block `(N, H)` = the block this source serves at `N`; `N` is no lower than the target's terminal blocks and the blocks of the M1 anchors the deposits name; the contract has code at `H` (and, if the policy pins a code hash, that hash). Sources that report the **same** `H` must report the same code (its SHA-256 is a fact of the state at `H`, 3.2); code at different state blocks is not compared |
| `getDeposit(i)` at `H` | 18 ABI words. `status` and `amount` = the target; `token` and `policyHash` = the trust policy; `target.sourceChainId` and `anchorContract` = the trust-policy M1 deployment; `anchorTxHash` = the M1 file's transaction; `anchorLogIndex` = the target; `batchIdHash` = Keccak-256(batch ID); `batchRoot` = Keccak-256(M1 preimage). Registered deposit: `resultHash` = the target and `registeredAt > 0`; unregistered: `registeredAt = 0` and `attestationHash`, `attestationId`, `resultHash` zero |
| `consumed(key)` at `H` | registered deposit: = the target (required). Unregistered: `false` (supplementary): this `false` is the claim itself, never the target's word (a target that states `expected_consumed: true` for an unregistered deposit is an input error). `key` = the consumption key from the stored payer and payee (section 5) |
| M1 anchor | the `Anchored` log at the target's `anchorLogIndex` of the M1 anchor transaction, from its receipt **or** from `eth_getLogs` of the M1 block: of the M1 contract, root = Keccak-256(M1 preimage), meta and who = the M1 file (which must state them: input error otherwise), ts = its block's timestamp, and it reports `removed: false`. Each of these values is compared on its own, also in a copy whose other fields are malformed. A receipt that is served must have `status = 1` (the anchor succeeded: this is the claim, whatever the M1 file records; an M1 file that records another status for an anchor a deposit names is an input error) and agree with the M1 file where it records them: block number and hash, from, to, contractAddress, number of logs, type; and hold that log. A non-empty `eth_getLogs` answer must hold it (an empty answer is "not provided", 3.1); every entry is of the M1 contract and the M1 block. Every log of the M1 contract is an `Anchored` log of its ABI (its layout judged part by part also when its topic0 cannot be read, 3.1) |
| M1 block | the block this source serves at the M1 height has the M1 file's hash, lists the M1 transaction, and is no later than `N` |
| `Deposited` | the requested receipt: the transaction asked for, `status = 1`, exactly one `Deposited` log of the contract, of deposit `i`. Its values: amount = the target, policyHash = the trust policy, `targetHash`, `evidenceKey` and `consumptionKey` = recomputed (section 5, from the target, trust policy, M1 file and the event's own payer and payee); payer, payee, verifier, deadline = every stored copy |
| `EvidenceRegistered` (registered deposits) | the same receipt rule. `resultHash` = the target, `registeredAt > 0`, `consumptionKey` = the key from the stored and the `Deposited` payer and payee; `attestationHash`, `attestationId`, `resultHash`, `registeredAt` = every stored copy |
| `Released` / `Refunded` (as the target states) | the same receipt rule; in the target's terminal block. Party = the stored payee (Released) or payer (Refunded), and the `Deposited` event's; amount = the target and every stored copy |
| event blocks | for each event receipt, the block this source serves at its height has its hash, lists the transaction, and is no later than `N` |
| order | (block, logIndex): `Deposited` < `EvidenceRegistered` < terminal event, among the events served (on each source and across all) |

Every log of every receipt this check reads (the event receipts and the M1 anchor receipt) names its transaction, is in its block, and **reports** `removed: false` (a log without `removed` is a defect). Every log of the settlement contract with the topic0 of one of its four events has that event's ABI layout. The values are compared whether or not the other evidence was served: a stored deposit, an event or a block that contradicts is REJECT even if something else is missing.

**Observed values.** `lastDepositId` (when provided: at least every target deposit ID), `totalLocked` and `activeDeposit(key)` are checked for their ABI format; their absence changes nothing. Sources that report the **same** state block `H` must give the same contract code, `getDeposit` words, `consumed`, `lastDepositId`, `totalLocked` and `activeDeposit`; values at different state blocks are never compared. The contract's code hash is otherwise recorded as observed only (no trusted deployment record states it; the trust policy pins none): code at different state blocks may differ without a contradiction.

**FULL and the batch.** A FULL verdict says that both scopes were verified. **It never says that the batch was settled.** `settlement_batch_relation` (FULL only) is:
- `BOUND`: at least one deposit's stored target is this batch's FAST chain, contract, transaction and recomputed root, under the trust-policy policy hash;
- `NOT_BOUND`: every referenced deposit's stored target differs from it;
- `UNDETERMINED` (cause `CONTRADICTION` or `INSUFFICIENT_EVIDENCE`): otherwise.

Both `BOUND` and `NOT_BOUND` require SETTLEMENT_REFERENCE `PASS` or `PASS_REDUCED` (every deposit established), BATCH_RECOMPUTE `PASS` and FAST_ANCHOR `PASS` or `PASS_REDUCED`. For batch 5643 the relation is `NOT_BOUND`: the M2 deposits target M1 synthetic anchors. Today's settlement check cannot reach `BOUND` from real evidence, because it binds deposits to M1 anchors (a Keccak preimage), not to a MerklePress root.

### 2.7 The RPC fields that are read

Only these fields of an answer are read. Any other field (`stateRoot`, `extraData`, `parentHash`, `miner`, `nonce`, `gas`, `gasUsed`, `effectiveGasPrice`, `type` (except an M1 receipt's), `logsBloom`, `baseFeePerGas`, a provider's extension field, ...) changes no verdict, whatever it holds or whether it is there.

| Answer | Fields read |
|---|---|
| block | `number`, `hash`, `transactions` (hashes, in order), `timestamp` |
| transaction (anchor transactions) | `hash`, `blockNumber`, `blockHash`, `transactionIndex`, `from`, `to`, `input`, `chainId`, `value` |
| receipt | `transactionHash`, `blockNumber`, `blockHash`, `transactionIndex`, `status`, `from`, `to`, `logs`; for an M1 transaction also `contractAddress` and `type` |
| log | `address`, `topics`, `data`, `blockNumber`, `blockHash`, `transactionHash`, `logIndex`, `removed`, `transactionIndex` |
| `eth_chainId`, `eth_getCode`, `eth_call` | the hex value |

Each is read in its format: quantities as integers (`0x` hex, no leading zero), hashes, addresses and data as bytes (in lower case); a log's topics are read one by one (a malformed topic does not make the others unreadable), and so are its data words. A value can be **unreadable** (a malformed field: a defect) or **established absent**: a list or data that can be read and does not have it (a log with two topics has no third topic). An established absence is evidence, not a defect: a topic or data word that the ABI requires and that a readable log lacks is a departure from the ABI (3.1). Within each check, a field that a row needs is **required** (absent: a defect, section 3.1); `transactionIndex`, `chainId`, `value`, a block's `timestamp` where no row needs it, and the finalized block's `hash`, `timestamp` and `transactions` (FAST, DEEP) are **compared when reported** (absent: nothing; present but malformed: a defect). `removed` is **required** where a row claims that a log is not removed: both copies of the DEEP event (2.4), every log of a receipt SETTLEMENT_REFERENCE reads, and the M1 anchor log when it is established from `eth_getLogs` (2.6). Elsewhere it is compared when reported (`true` is a contradiction where a row claims the log); in FAST_ANCHOR, M3's rule is unchanged (a log without `removed` was not removed).

---

## 3. How the verdict is decided

### 3.1 Three things an answer can be

| | What | Effect |
|---|---|---|
| **not provided** | a transport failure, a JSON-RPC error (an endpoint without EIP-1898 support, history pruned, ...), `result: null` for an object or value query, a call not in the recording. An empty list is an answer (its count is judged), except the M1 `eth_getLogs` rule of 2.6 | that source lacks the evidence: it does not count as complete |
| **defective** | a result was returned but a field a row needs is missing, a field read is not of its format (a field that is `null` where a value is required included), the result is not the object or list expected (`result: null` for `eth_getLogs` included), or the JSON-RPC answer is malformed | **the check cannot succeed** (INCOMPLETE at best), whatever the other sources show |
| **a contradiction** | a value read in its format that breaks a relation of section 2: against the request, the trusted inputs (target, trust policy, M1 file, batch descriptor, published record), the independent values, or another answer about the same object (3.2) | **REJECT** |

A contradiction is judged on the values it compares, each read in its own format: a defect or a missing answer elsewhere, even in the same answer or the same log, never hides it. Only a relation whose own values cannot be read is left undecided (a defect). A claim that a list of logs holds exactly one designated log (the `Anchored` log of a FAST anchor or an M1 anchor, the `ZkReceiptAnchored` log, a settlement event) is judged the same way: a log is ruled out by a readable value that is not the designated one's (its transaction, contract, topic0, position), or by its established absence (a readable empty topic list has no topic0); only an unreadable value rules nothing out. The claim is contradicted when no log of the list may be the designated one, or when more than one certainly is, and is otherwise undecided while a value is unreadable.

An event's ABI layout is judged part by part, on what can be read: the number of topics (when the topic list can be read), each readable topic's type, the data length and each data word's type (when the data can be read). Each departure a readable part shows is a contradiction, whatever another part holds. A log of a contract that emits only one event (the anchor contracts) with another topic0, or with no topic at all, is not that event: a contradiction. Its contract identifies such a log as that event, so its layout is judged part by part also when its topic0 cannot be read (a malformed topic0 beside three topics, or beside 64 bytes of data, is a contradiction); topic0 is needed only to attribute its values to the designated log. The values of an event (its topics and data words) are each compared on their own, so a malformed topic does not hide a data word that contradicts (a Deposited amount, a DEEP commitment).

### 3.2 One value per fact

For each chain, every value the run reads about one object is a **fact**, and a fact has one value: within one source, across sources, across the checks that read the same chain (FAST_ANCHOR and SETTLEMENT_REFERENCE on Arc), and against the trusted inputs. The facts:

| Object | Facts |
|---|---|
| block at height `n` | its hash, its timestamp (the `ts` of every `Anchored` and `ZkReceiptAnchored` log in it too), its transaction list (in order) |
| block hash `h` | its number |
| transaction `t` | its block number, block hash and position (from its object, its receipt, its logs, and every transaction list that contains it), `from`, `to`, `input`, `chainId`, `value` |
| receipt of `t` | `status`; the positions (block hash, logIndex) of the logs it lists; for an M1 transaction `contractAddress`, `type` and its number of logs |
| log at (block hash, logIndex) | `address`, each topic and their number, `data`, `blockNumber`, `transactionHash`, `removed`, `transactionIndex` |
| log of transaction `t` at logIndex `i` | the same fields, and `blockHash`. A log in the receipt of `t` is a log of `t`, in `t`'s block, because the request named `t`, even when its own `transactionHash`, `blockNumber` or `blockHash` is unreadable |
| state of contract `c` at block hash `H` | its code (SHA-256); each `eth_call` value (per function and argument) |

The trusted inputs state facts too: the published record states the anchor's `Anchored` log (contract, topics, `ts`, block, transaction) at its position (published block hash, `log_index`), and the M1 file with the target states each named M1 anchor log (contract, topics with root, meta and who, block, transaction) at (its block hash, `anchorLogIndex`). Every log served at such a position is compared with it value by value.

Two values for one fact are a contradiction in every check that reported one of them. Three more relations are contradictions: a transaction placed at a height whose block (as served) does not list it; a log of transaction `t` at a position that a receipt of `t` (as served) does not list; and two entries at one position in one list of logs (a receipt's, or an `eth_getLogs` answer).

### 3.3 The verdict of a check (DEEP_ANCHOR, SETTLEMENT_REFERENCE)

In this order:

1. a contradiction: **REJECT** (exit 1);
2. a defective answer, or a local value missing (no recomputed root, no receipt, ...): **INCOMPLETE** (2);
3. no source on which every required row holds: **INCOMPLETE** (2);
4. every source holds every row, supplementary rows included: **PASS** (0);
5. otherwise: **PASS_REDUCED** (4). A source could not serve everything (an endpoint that prunes history, for example), or a supplementary row (anchor finality) was not established.

PASS_REDUCED therefore never covers a defective answer, and evidence from several incomplete sources is never pooled into one complete source. Anchor finality is supplementary (PASS_REDUCED does not prove it); settlement finality is required.

### 3.4 FAST_ANCHOR

M3's verdict, unless this program finds a contradiction in the answers M3 received: then REJECT. The contradictions it looks for: an answer about another block or transaction than requested (block number, transaction hash, receipt transaction hash); a chain ID, `to`, or reported `chainId` other than the anchor's; a receipt with `status` other than 1; a log in the receipt of another transaction; an `eth_getLogs` entry outside its filter (contract, block); a receipt of the anchor transaction, or an `eth_getLogs` answer, that does not hold exactly one `Anchored` log of the anchor transaction, at the published position when there is a record (M3's rule, judged as in 3.1 also when M3 sets the answer aside); a log of the anchor contract that is not an `Anchored` log of its ABI, a readable empty topic list included (the contract emits only `Anchored`; the layout is judged part by part, also when topic0 cannot be read, 3.1); calldata that is not `anchor(bytes32 root, bytes32 meta)`, or whose root is not the recomputed (and published) batch root, or whose meta is not the published meta; and every fact of 3.2.

**The anchor's `Anchored` log** is a log of `T` (in `T`'s receipt, or naming `T`) with the `Anchored` topic0, of the anchor contract or at the published position. In every copy (receipt, `eth_getLogs`, every source), each of its values that can be read is compared on its own: root with the recomputed and the published batch root, meta, who (an address word) and ts with the published record, ts with the block timestamp, logIndex with the published `log_index`, its block with the anchor block, `removed` not `true`. A copy that M3 sets aside (a malformed field) is compared all the same. Every root observed this way is also one of the FAST roots BATCH_BINDING compares (2.5). M3's own verdicts are unchanged: on the published M3 recordings this program gives exactly M3's verdicts (5641, 5642 PASS_REDUCED; 5643 PASS; tampered REJECT).

### 3.5 BATCH_RECOMPUTE, RECEIPT, BATCH_BINDING

BATCH_RECOMPUTE: PASS or REJECT. RECEIPT: PASS; REJECT when the receipt was verified and failed (`receipt.verify` failed, journal length or bytes differ, a fake receipt); INCOMPLETE when nothing was verified (section 7). BATCH_BINDING: section 2.5.

### 3.6 Profiles, domains, exit codes

A check the profile needs but the target gives no evidence for is **not performed** and is INCOMPLETE. The checks form two domains, **batch** (the first five) and **settlement**; a domain's verdict, and the run's, is the worst of its checks: REJECT > INCOMPLETE > PASS_REDUCED > PASS. A contradiction in one domain never changes the other domain's verdict, except a contradiction in a fact both domains read (3.2), which is in both.

| Exit | Verdict | Meaning |
|---:|---|---|
| 0 | PASS | every check established on every source |
| 4 | PASS_REDUCED | every check established; source coverage or supplementary evidence reduced |
| 2 | INCOMPLETE | not established: evidence missing or defective, a check not performed, or no result delivered (an internal error, an interrupted run, an output that could not be written) |
| 1 | REJECT | a contradiction |
| 3 | input error | the command or an input file is not acceptable (section 8); nothing was run, no output file |

An internal error is never REJECT or PASS: it is INCOMPLETE with `VERDICT INCOMPLETE: ...` on standard error and no result file.

---

## 4. Data formats

### 4.1 Batch descriptor and segment files

`batch.json` (`fidomota.m3.public_batch.v1`): batch reference and slug, the format constants, the segments (file, record count, SHA-256), the FAST anchor locator (chain ID, contract, transaction hash, block number). It holds **no root**.

A segment file is a sequence of 72-byte records, big-endian:

| Bytes | Field |
|---|---|
| 0–7 | observation time (µs) |
| 8–15 | asset identifier hash: XXH64 (seed `0x4d47545255544831`) |
| 16–23 | device identifier hash: XXH64 (same seed) |
| 24–55 | **leaf slot**: BLAKE3-256 of the ingest message, as written by the writer |
| 56–59 | message sequence |
| 60–61 | event code |
| 62 | record version (2 = `blake3_v1`) |
| 63 | flags |
| 64–71 | reserved |

### 4.2 Receipt wrapper

`mg.zkvm.receipt.pending.v1` (batch 5643: 572,538 bytes, SHA-256 `0d82d69b…2cf6`). The RISC Zero receipt is the string `risc0_receipt.cryptographic_receipt_json` (format `risc0_receipt_serde_json_v1`). The rest (paths, host information, the receipt's own image ID and journal) is reported and never used as an expectation.

### 4.3 ZK receipt anchor payload

`mg.zk_receipt_anchor_payload.v1`, `payload_hash_algorithm` `sha256_canonical_json_v1`. Fields read: `batch_slug`, `payload_hash`, `commitments` (receipt, journal, image, verifier program, batch and segment roots; `envelope_hash` and `receipt_claimed_envelope_hash` for the envelope note), `public_inputs` (batch root, hash world, lane, record version), `root_anchor` (FAST transaction, chain ID, contract, block number, block hash, FAST evidence file hash, batch root).

### 4.4 Journal `MG_RISC0_JOURNAL_V1_FIXED_BYTES`, 109 bytes

| Bytes | Value |
|---|---|
| 0–3 | ASCII `MGJ0` |
| 4–5 | u16 little-endian version = 1 |
| 6 | 1 |
| 7–8 | u16 little-endian code ACCEPTED = 1 |
| 9 | hash world code (`blake3_v1` = 2) |
| 10 | lane code (`main` = 2) |
| 11 | record version (2) |
| 12 | 0 |
| 13–44 | segment root |
| 45–76 | batch root |
| 77–108 | verifier program hash |

The layout is the operational guest's (private source); the trust policy names it and this guide publishes it. The expected journal is built from it, never read from the receipt. It holds one segment root: a batch of more than one segment has no expected journal (RECEIPT and DEEP_ANCHOR INCOMPLETE).

### 4.5 Chain records

| Record | Layout |
|---|---|
| FAST: Arc Testnet 5042002, `MotionGateAnchorV0` `0x19fcc7ee…57d2` | calldata `anchor(bytes32 root, bytes32 meta)` (selector `0xa21f3c6a`); event `Anchored(bytes32,bytes32,address,uint256)`: topics `[sig, root, meta, who]`, data `ts` |
| DEEP: Ethereum Sepolia 11155111, `MotionGateZkReceiptAnchorV1` `0x76f09023…5f6f` | calldata `anchorZkReceipt(bytes32×6)`: payloadHash, batchRoot, receiptHash, journalHash, guestImageId, verifierProgramHash; event `ZkReceiptAnchored(bytes32×6,address,uint256)`: topics `[sig, payloadHash, batchRoot, receiptHash]`, data `journalHash, guestImageId, verifierProgramHash, anchorer, ts` (topic0 `0x60164b0e…aa2d`) |
| M2 settlement: Arc Testnet, `M2EvidenceSettlement` `0x0acc4bcd…2b25` (source in `verification/m2-arc-testnet/`) | `getDeposit(uint256)` returns 18 words: `status (u8), deadline (u64), payer, payee, verifier, token, amount, policyHash, target.{sourceChainId, anchorContract, anchorTxHash, anchorLogIndex, batchIdHash, batchRoot}, registeredAt (u64), attestationHash, attestationId, resultHash`. Status 3 = PAID, 4 = REFUNDED. Also `consumed(bytes32)` (bool), `activeDeposit(bytes32)`, `lastDepositId()`, `totalLocked()` (uint256). Events `Deposited(uint256 indexed depositId, address indexed payer, address indexed payee, address verifier, uint256 amount, uint64 deadline, bytes32 policyHash, bytes32 targetHash, bytes32 termsHash, bytes32 evidenceKey, bytes32 consumptionKey)`, `EvidenceRegistered(uint256 indexed depositId, bytes32 indexed consumptionKey, bytes32 attestationHash, bytes32 attestationId, bytes32 resultHash, uint64 registeredAt)`, `Released(uint256 indexed depositId, address indexed payee, uint256 amount)`, `Refunded(uint256 indexed depositId, address indexed payer, uint256 amount)` |
| M1: `verification/m1-arc-testnet/expected/m1_expected.json` | the M1 deployment (the same contract as FAST) and its transactions: hash, block number and hash, receipt fields, and each anchor's preimage, root, meta and who |

An ABI word of type address has 12 zero bytes first; `uint64` and `uint8` words are below 2⁶⁴ and 2⁸.

---

## 5. Hashing rules

| Hash | Over | Used for |
|---|---|---|
| BLAKE3-256 | `left ‖ right`, two raw 32-byte values | Merkle nodes (section 6). Leaves are written by the pipeline; the verifier does not hash messages |
| XXH64, seed `0x4d47545255544831` | asset ID, device ID | record bytes 8–23; not a root input |
| SHA-256 | file bytes | `receipt_hash` = SHA-256 of the **receipt wrapper file**; segment files; every evidence file; manifests |
| SHA-256 | canonical JSON of the payload without the keys `payload_hash` and `output_path` | `payload_hash`. Canonical JSON: keys sorted, no whitespace, UTF-8 with non-ASCII not escaped, integers only (a float is an input error) |
| SHA-256 | the 109-byte journal built here | `journal_hash` |
| SHA-256 | one private source file, `native/l2_verifier/src/lib.rs` | `verifier_program_hash` (trust policy). It binds those 9 lines of module declarations only, not the verification logic |
| RISC Zero image ID | the guest program | `guest_image_id`, eight u32 words `%08x` (`365a458a…621b`; digest-bytes form `8a455a36…66fb`) |
| SHA-256 | the contract's runtime code | DEEP contract (= trust policy); M2 contract (observed only) |
| Keccak-256 | UTF-8 strings | M1 anchor root = keccak256(preimage); M2 `batchIdHash` = keccak256(batch ID); each M2 tag term `TAG` = keccak256(tag string) |
| Keccak-256 | 32-byte ABI words | `targetHash` = keccak(TARGET_TAG ‖ sourceChainId ‖ anchorContract ‖ anchorTxHash ‖ anchorLogIndex ‖ batchIdHash ‖ batchRoot); `evidenceKey` = keccak(CONTENT_TAG ‖ sourceChainId ‖ anchorContract ‖ batchRoot); `consumptionKey` = keccak(USE_TAG ‖ payer ‖ payee ‖ evidenceKey). Tags (trust policy): `FIDOMOTA_M2_TARGET_V1`, `FIDOMOTA_M2_CONTENT_V1`, `FIDOMOTA_M2_CONSUMPTION_V1` |

`python3 -I -B verifier/fidomota_verify.py selftest` checks these rules on fixed vectors (Keccak-256, BLAKE3, the worked example of section 6, the 5643 journal, canonical JSON, the event and function identifiers).

---

## 6. Merkle root rebuild

1. The leaves are bytes 24–55 of each record, in file order.
2. A node is `BLAKE3(left ‖ right)`.
3. An odd last node is paired with itself.
4. A single node is its own root.
5. The segment root is built over the leaves; the batch root the same way over the segment roots, in segment order.

Batch 5643: one segment, 216 bytes, 3 records, SHA-256 `32586de2…cdaa`:

```
leaf[0] = bytes  24..55  = bf8e22e7c2b429e17846ffe4e8906205eca1ddb0564931bb533cc2e6cc9b0651
leaf[1] = bytes  96..127 = 7da172460e178458445b7492fa15fe0f1198501e20c181db7b1fe4100a1629b2
leaf[2] = bytes 168..199 = 96a48e823e2715a645f9e17cc67f6c416b6fc17442c6f3c7d25dd42da45ba9b4
BLAKE3(leaf0 ‖ leaf1)    = f02b65a4b2f22ec047397fd2ef5d54992c345b31a159170471129cea34eb6fad
BLAKE3(leaf2 ‖ leaf2)    = ec31cb2f004d61b6f6172365be43db9c4f7cc9e7666296e6f7bae49a13afaed7
root                     = 806d46257edb14f5bb7123fb7fa27d7b191d027cba279309e1b14e70e5566a8e   (segment root = batch root)
```

What a matching root does not identify: the rule has no domain separation and no leaf-count commitment (`[a,b,c]` and `[a,b,c,c]` give the same root); record bytes outside the leaf slot are not root inputs; several segment roots have been combined only in the M3 self-test's synthetic batch. These limits belong to the existing anchor format, which is not changed.

---

## 7. The native verifier result (RECEIPT)

**Build it yourself, once:**

```sh
python3 -I -B verifier/fidomota_verify.py build-reverifier --policy policy/trust_policy_v2.json --out NEW_DIR
```

- It reads the re-verifier source (`verification/mission-001/verifier-assurance/reverify/`: `Cargo.toml`, `Cargo.lock`, `src/main.rs`), checks each file against the SHA-256 the trust policy pins (a difference: nothing is built, exit 3), and copies exactly those bytes into `NEW_DIR/source`.
- `NEW_DIR` must not exist, and must be outside the repository. The build refuses to start (exit 3) when a file that could configure it exists: `.cargo/config(.toml)` or `rust-toolchain(.toml)` in the build directory or any directory above it, or `config(.toml)` in `CARGO_HOME`. It checks again after copying and after the build. (Only these files are checked; your Rust toolchain is your choice, and the build record names its version.)
- It runs `cargo build --release --locked` there, with a new target directory and an environment without `RUSTFLAGS` or wrappers. Crates come from crates.io, pinned by checksum in `Cargo.lock`. Set `CARGO_HOME` to an empty directory to start from an empty crate cache.
- Only after a successful build does it write the binary `NEW_DIR/reverifier` (mode 0500) and, last, the build record `NEW_DIR/reverifier_build.json` (mode 0400): the pinned source digests, the binary's SHA-256 and the identity of the file it wrote (device, inode, ctime). A failed build leaves no record (exit 2).
- Your binary's SHA-256 depends on your build environment (the crate cache path is embedded). No common hash is required. For example, one build on Linux x86_64 wrote a binary with SHA-256 `51fa30e6…164f`.

**Provenance.** `verify --reverifier-build NEW_DIR` runs the binary only if: the directory is not a link, is yours, and nobody else can write it; the record is a build record of this version that found no configuration file and names exactly the source files and binary name this trust policy pins; and the binary is a regular file of yours without write permission, **the very file the build wrote** (same device, inode, ctime: a copy, an extracted archive or a replaced file is not), with the recorded SHA-256. The program hashes the binary through one open file descriptor and executes that descriptor (`/proc/self/fd/N`, Linux), so the bytes hashed are the bytes run. Otherwise the binary is not run and RECEIPT is INCOMPLETE. No option and no field of the evidence can name a binary.

**The run.** `reverifier <receipt wrapper> <trust-policy image ID> <expected journal hex>`. It deserializes the receipt, refuses dev mode and fake receipts, calls `receipt.verify(image_id)` and compares the journal bytes. RECEIPT is PASS only with `RECEIPT_VERIFY_OK` and a report that names this receipt file's SHA-256, the image ID, the expected journal and `risc0-zkvm=3.0.5`. `receipt.verify` failing, a different journal (length or bytes) or a fake receipt is REJECT. Anything else (provenance not established, a receipt that does not deserialize, dev mode, an abnormal exit, a signal, a time-out after 300 s, a report that names other inputs) is INCOMPLETE. The result records whether the binary's identity was established, whether it started, whether it completed and whether its report was attributed to these inputs.

**What this shows.** With RECEIPT PASS, **you** verified, with the official RISC Zero library you built, that the receipt is valid for the trust-policy image ID and that its journal is the journal built here from the recomputed roots. This is the cryptographic part of the native verifier result; the receipt's scope is `IMAGE_AND_JOURNAL_ROOTS_ONLY`. The operational native verifier is not run, and the guest's behaviour is bound only through the image ID (Mission-001's verifier-assurance package records that the guest ELF and image ID were rebuilt exactly from the private source). It rests on what you chose to trust: the release, your toolchain and operating system, and crates.io serving the crates `Cargo.lock` pins. It does not protect against someone who can run programs as your user.

---

## 8. Inputs: target and trust policy

| Input | It says | Files |
|---|---|---|
| `--target` (`fidomota.m4.target.v1`) | what is verified and where its evidence is: `batch.dir`, `receipt.file`, `deep_anchor` (locator, payload file), `supplementary_files` (envelope, FAST evidence, acceptance record), `settlement_reference` (deposits, M1 file). Every section is optional | `targets/batch-5643.json` (all), `batch-5641.json`, `batch-5642.json`, `tampered-5643.json` (batch only) |
| `--policy` (`fidomota.m4.trust_policy.v2`) | what it is verified against; every value states its source | `policy/trust_policy_v2.json` |

**Input errors (exit 3, before any network call, no output file):**
- a file that cannot be read, is not a regular file (a FIFO is refused at once), or is not strict JSON (a duplicate key, NaN, nesting deeper than 64);
- an unknown key anywhere in the target, the trust policy or the M1 file (declared metadata keys, such as `description`, `*_source`, `*_meaning`, are allowed);
- a path that is absolute, has a backslash, NUL, empty or `.` component, or leads (links resolved) outside the release: the `verification/` directory of the program. To verify evidence of your own, put it inside your copy of `verification/`;
- one file named for two roles;
- a file the trust policy pins (the published batch expectations, the re-verifier source) that differs from its pin;
- a target whose DEEP or settlement deployment, or an M1 file whose deployment, is not the trust policy's;
- an M1 file that disagrees with itself (root ≠ keccak256(preimage), input ≠ `anchor(root, meta)`, two hashes for one block, ...) or states another ABI or code than the pinned M3 code; an M1 anchor a deposit names without its `meta` or `who`, or with a recorded receipt `status` other than `0x1`;
- a deposit without `register_tx` (unregistered) whose `expected_consumed` is `true` (the claim for it is `false`, 2.6);
- trusted inputs that disagree with each other (one transaction at two heights, one height with two hashes);
- a payload with a float, a receipt wrapper or payload of another type than the trust policy names;
- a trust policy without a section the profile needs, or with a value this program does not implement (journal layout, payload hash algorithm, ordering, DEEP ABI);
- the command: an option the profile does not use (`--reverifier-build` with FAST or SETTLEMENT, `--rpc-sepolia` without DEEP_ANCHOR, `--rpc-arc` without an Arc check), an option given twice or abbreviated, one URL given twice, `--timeout` outside 1–600 (or with `--replay`), an output file that exists, a recording that is not of an accepted type or lacks a section a performed check reads.

A target section a profile needs but the target lacks is not an input error: that check is not performed (INCOMPLETE).

---

## 9. Running

```sh
python3 -I -B verifier/fidomota_verify.py verify --profile FAST|DEEP|DUAL|SETTLEMENT|FULL --target FILE --policy FILE \
    [--reverifier-build DIR] [--rpc-arc URL ...] [--rpc-sepolia URL ...] [--replay FILE] \
    [--out-json FILE] [--save-responses FILE] [--timeout N] [--verbose]
```

- Default endpoints: Arc `https://rpc.testnet.arc.io`, `https://rpc.blockdaemon.testnet.arc.io`; Sepolia `https://sepolia.gateway.tenderly.co`, `https://sepolia.drpc.org`. Each `--rpc-arc` / `--rpc-sepolia` replaces the defaults (repeatable). FAST_ANCHOR and SETTLEMENT_REFERENCE use the Arc endpoints; DEEP_ANCHOR the Sepolia ones.
- Only read methods are called: `eth_chainId`, `eth_getCode`, `eth_getBlockByNumber`, `eth_getTransactionByHash`, `eth_getTransactionReceipt`, `eth_getLogs`, `eth_call`. HTTP 429 and JSON-RPC error -32005 are retried with back-off.
- `--timeout` seconds per call (default 20).
- **Live and replay.** A live run reads the endpoints now. `--save-responses FILE` writes every answer the run read (`fidomota.m4.responses.v2`). `--replay FILE` judges a recorded file instead of the network: the same answers give the same result (apart from times). In a replay, `--rpc-arc URL` restricts a check to the recorded answers of that URL. A replay shows what the recording holds, not what the chain holds now. Besides `fidomota.m4.responses.v2`, the program accepts recordings of type `fidomota.m4.batch5643.responses.v1` and M3 recordings (the FAST section), such as those in `verification/m3-arc-testnet/output/`.
- The answers are collected first and judged afterwards by the same functions, live or replayed.

---

## 10. Results

### 10.1 Console

One line per check (`[VERDICT] CHECK: reason`), its contradictions, defects and gaps, each source's rows that did not hold, the domain verdicts, the relation (FULL), and last `OVERALL <verdict> (exit N)`. `--verbose` lists every row.

### 10.2 Result file (`--out-json`, `fidomota.m4.verify_result.v2`)

| Field | |
|---|---|
| `program`, `program_sha256`, `m3_sha256` | this program and the M3 module it loaded |
| `command.argv`, `command.profile` | the verify arguments, as given |
| `inputs` | target and trust-policy SHA-256, the policy ID, the replayed file's SHA-256, and the inventory `files`: **every** file the run read, in one form (role, path in the release or absolute path outside it, SHA-256, size): the program files (this program, the pinned M3 module, the M1 module it loads), the target, the trust policy, the published batch expectations, the batch descriptor and segments, the receipt wrapper, the payload, the supplementary files, the M1 file, the replayed responses, and, when RECEIPT read them, the re-verifier build record and binary |
| `mode`, `started`, `finished`, `sources` | live or replay; the endpoints of each section |
| `checks[]` | per check: `verdict`, `reason`, `performed`, `contradictions`, `defects`, `gaps`, per source the rows (`item`, `status`: ok, missing, defect, contra; `supplementary`; `detail`), `detail` (FAST: `m3_verdict`, M3's whole result and, per source, M3's status; RECEIPT: provenance, with `read_files`: the build files it read, by role, and the SHA-256 of the bytes it read, whether or not it was then established, and execution; BATCH_RECOMPUTE: the root and M3's local checks; DEEP: the independent values) |
| `domains`, `verdict`, `exit_code` | |
| `settlement_batch_relation` | FULL only (2.6) |
| `notes` | not verdicts: the envelope note (whether the payload commits to the provided envelope, and how it relates to the receipt's) and the acceptance-record note (whether the preserved operational acceptance record agrees with the values reproduced here) |
| `saved_responses_sha256` | the SHA-256 of the responses file this run wrote, or null |

**Rows.** DEEP_ANCHOR and SETTLEMENT_REFERENCE record, for every source, every row of the check by these names (the evidence of 2.4 and 2.6), whatever the verdict; a row not established on that source is recorded `missing`, `defect` or `contra`, never left out. Supplementary rows are marked. The rows are the **row plan**: they follow from the target and the trust policy alone.

| Check | Rows (supplementary in italics) |
|---|---|
| DEEP_ANCHOR | `chain id = trust policy`; `contract code SHA-256 = trust policy`; `locator block: number N, hash H, lists T, timestamp`; `transaction: hash T, block N/H, to A, from S, anchorZkReceipt(6 x bytes32)`; `receipt: tx T, block N/H, status 1, to A, from S`; `receipt: every log names T, N, H; exactly one ZkReceiptAnchored log of A (ABI, anchorer S), not removed`; `eth_getLogs: every entry within its filter (A, N, topic0); exactly one log of T, at the receipt copy's position, not removed`; `commitments: calldata = event (both copies) = independent values`; `event ts = locator block timestamp (this source's)`; *`finalized block >= N (supplementary)`* |
| SETTLEMENT_REFERENCE | `chain id = trust policy`; `state block: finalized (N, H) = the block served at N`; `state block N >= the target's terminal blocks and the M1 anchor blocks`; `contract code at H: not empty` (with ` and = trust policy` when the trust policy pins the code). Then for each target deposit `i`, in order, prefixed `deposit i: `: `getDeposit at H = target, trust policy and M1 anchor`; `consumed(consumptionKey) at H = target` (registered) or *`consumed(consumptionKey) at H = false (supplementary)`* (unregistered); `M1 anchor log (receipt or eth_getLogs) = M1 file`; `M1 block: the M1 file's hash, lists the M1 tx, <= N`; for each event `E` of the deposit (`Deposited`, `EvidenceRegistered` when registered, the target's terminal event): `E receipt: the requested tx, status 1, exactly one E log, of deposit i` and `E block: the block served at its height has its hash and lists the tx, <= N`; `event order: Deposited < EvidenceRegistered < terminal` |

A row outside the plan is recorded only for a departure (`defect` or `contra`): a reported `chainId` or `value` of the DEEP transaction that contradicts, and the observed values of 2.6 (`lastDepositId`, `totalLocked`, `activeDeposit`) when their answer is defective or not of the ABI. Every `contra` row is one of the check's `contradictions` (`<source>: <row>: <detail>`), every `defect` row one of its `defects` (`<source>: <row>: ...`).

### 10.3 Accepting a result

A result is the result of a run only when it was **delivered**: the program writes the responses file and the result file (each to a temporary file, then renamed into place), then the console report. If any of that fails, it sets the written files aside as `*.undelivered`, writes `VERDICT INCOMPLETE: ...` to standard error and exits 2.

Accept a result only when the whole **run contract** holds: the command you gave, the scope it requires, the files it read and the files it wrote are the ones the result states.

| Term | Holds when |
|---|---|
| delivery | the result file is complete strict JSON of type `fidomota.m4.verify_result.v2`, written by the verifier of this package (`program_sha256`) with the pinned M3 module; its `verdict` and `exit_code`, the process exit code and the last console line `OVERALL <verdict> (exit N)` agree |
| command | `command.argv` = the arguments you gave, `command.profile` = their `--profile`; the result file is the one their `--out-json` names |
| scope | the checks are exactly the profile's (section 2), in order; each is `performed` exactly when the target names the evidence it needs (section 8), and one not performed is INCOMPLETE; each performed network check read exactly the sources of its section: the URLs you gave, else (replay) the recorded file's, else the default endpoints (section 9); each domain's verdict is the worst of its checks and the run's the worst of its domains (3.6) |
| inputs | the inventory (10.2) is **exactly** the files a run of these arguments reads, derived by the check itself from the command, the target, the trust policy and the batch descriptor (the files of section 8, the program files, the replayed file), and the re-verifier build files of `--reverifier-build` that RECEIPT's provenance records it read (`read_files`), whether or not the provenance was then established; an established provenance read both, the build record before the binary; a file it did not read is not required, and no other file is listed. Every file of the inventory has, now, the SHA-256 and size the result states; each build file also the SHA-256 the provenance read, and the build record and binary the provenance names are the ones it read. The mode is `replay` exactly when you gave `--replay` |
| records | each performed check's execution record agrees with its verdict: the records the verdict needs are there, in their form, and the verdict is the one its recorded findings give by the precedence of 3.3–3.5: a contradiction recorded: REJECT; else a defect or a gap: INCOMPLETE; else DEEP_ANCHOR and SETTLEMENT_REFERENCE by their rows (3.3), the others PASS; FAST_ANCHOR: REJECT exactly when a contradiction is recorded, otherwise M3's recorded verdict. In detail: **DEEP_ANCHOR, SETTLEMENT_REFERENCE**: every source records every row of the row plan (10.2, derived by the check from the target and the trust policy) once, with its supplementary flag; a row outside the plan is a departure; every `contra` row is among the contradictions and every `defect` row among the defects; PASS: every row of every source holds; PASS_REDUCED: every required row of at least one source, not every row of every source. **FAST_ANCHOR**: one recorded M3 verdict (the check's, its detail's and M3's recorded result's), and the check's verdict is REJECT when a contradiction of this program is recorded, otherwise that M3 verdict. What M3's result holds beyond its verdict (its sources and their statuses) is the judgement of the pinned M3 module, whose SHA-256 the delivery term checks: the check does not compare it with M3's verdict, as it does not judge the evidence. **BATCH_RECOMPUTE** PASS: the recomputed root and M3's local checks, each passed. **RECEIPT**: the provenance and the four execution facts are stated and in order (identity established exactly when the provenance is; started only with an identity; completed only when started; attributed only when completed); a provenance not established names its reason; PASS: an established provenance and a started, completed and attributed run, exit 0, the report `RECEIPT_VERIFY_OK` naming the receipt file, the image ID and the journal, the binary and receipt file of the inventory, the trust-policy image ID, and the 109-byte journal built here, equal to the receipt's; REJECT: a completed run of an established re-verifier, exit 1, `RECEIPT_VERIFY_FAIL` |
| outputs | with `--save-responses`: you name that same file to the check, and its SHA-256 is `saved_responses_sha256`; without it: `saved_responses_sha256` is null |

`python3 -I -B tests/accept.py --exit N --stdout FILE --result FILE [--responses FILE] -- <the verify arguments>`, run in the directory where you ran `verify`, checks exactly this: last line `DELIVERED <verdict> (exit N)` (exit 0) or `NOT DELIVERED: <why>` (exit 1). It does not judge the evidence: it reads no answer, judges no row and recomputes no value. It reads only the command, the files and the result's own records, and checks that the records the verdicts need are there, that each verdict follows from its check's recorded findings by the precedence of 3.3–3.5, and that the stated verdicts aggregate as in 3.6. `--responses` is required exactly when the arguments save responses. A result file alone does not prove that a verification ran; each verifier runs it.

---

## 11. Reproduce everything

Run from the repository root, in one shell:

```sh
bash verification/m4-verify/tests/reproduce.sh WORK_DIR      # WORK_DIR: a new directory outside the repository
```

The script is short; read it first. Its steps:

| Step | What | Expected |
|---|---|---|
| 1 | `sha256sum --strict -c SHA256SUMS` in every package it uses (M1, M2, M3, Mission-001, its verifier-assurance package, the batch 5643 evidence, this package) | every file as listed |
| 2 | `m3_batch_verifier.py selftest`, `fidomota_verify.py selftest` | `SELFTEST PASS` |
| 3 | `build-reverifier` with `CARGO_HOME` set to an empty directory (`Cargo.lock` pins 152 packages; 131 crates were downloaded on Linux x86_64) | `REVERIFIER BUILT` |
| 4 | replays of `recordings/live_FULL_20261218.rpc_responses.json` (no network) | below |
| 4 | FAST replays of the published M3 recordings | 5641 PASS_REDUCED (4), 5642 PASS_REDUCED (4), 5643 PASS (0), tampered REJECT (1) |
| 5 | live FULL on batch 5643 (saving its responses); live FAST on the tampered batch; the replay of the live run's own recording | FULL PASS or PASS_REDUCED; tampered REJECT; the replay gives the live verdict, and it read the very file the live run saved (its SHA-256 = the live result's `saved_responses_sha256`) |

Replays of the recording (step 4):

| Profile | Every recorded source | Arc = `rpc.testnet.arc.io` only |
|---|---|---|
| FAST | PASS_REDUCED (4) | PASS (0) |
| DEEP | PASS (0) | (no Arc source) |
| DUAL | PASS_REDUCED (4) | PASS (0) |
| SETTLEMENT | PASS_REDUCED (4) | PASS (0) |
| FULL | PASS_REDUCED (4), relation NOT_BOUND | PASS (0), relation NOT_BOUND |

PASS_REDUCED with every source: in this recording, `rpc.blockdaemon.testnet.arc.io` did not serve the FAST transaction, the M1 anchors or the M2 events.

Every run is checked with `tests/accept.py` (10.3), with its saved responses file when it saves one, before its exit code is read. Every step of the table is **required**: the script lists them (`REQUIRED`), and the reproduction succeeds only when each was done and was as expected (29 steps). The last line and the exit status:

| Status | Last line | Meaning |
|---:|---|---|
| 0 | `REPRODUCED: N steps as expected; live evidence established (2 live runs)` | the whole verification was reproduced, live chain evidence included |
| 2 | `REPRODUCED OFFLINE ONLY: ...` | every step as expected, but a live run was INCOMPLETE (the endpoints did not serve enough, or could not be reached): run again where they answer |
| 1 | `NOT REPRODUCED: K of N step(s) not as expected (listed above)`, or `NOT REPRODUCED: required step(s) not done as expected: ...` | each failed step is printed `NOT AS EXPECTED`, with its log in WORK_DIR |

A live run is correct when its verdict follows from what the endpoints serve at that moment; it need not equal the recorded verdict (coverage changes). A live REJECT for 5643, or a live PASS for the tampered batch, is not as expected.

**Success criterion:** a reviewer outside FidoMota, with this guide and the files of this repository only, obtains status 0.

---

## 12. Tests of the verifier

These test the verifier, not the evidence. They need the re-verifier you built.

```sh
cd verification/m4-verify
python3 -I -B tests/properties.py --replay recordings/live_FULL_20261218.rpc_responses.json --reverifier-build DIR
python3 -I -B tests/cli_controls.py --work NEW_DIR --reverifier-build DIR --replay recordings/live_FULL_20261218.rpc_responses.json
python3 -I -B tests/relations.py --work NEW_DIR --reverifier-build DIR --replay recordings/live_FULL_20261218.rpc_responses.json
```

`properties.py` mutates the recording, every answer and every field of it (deleted, null, malformed, changed, an unknown field added; one source, then every source), and checks the closing criteria as properties of the verdict: **P1** no mutation makes any check, domain or the run more successful; **P2** a defective answer never leaves its check successful; **P3** a field outside 2.7 changes nothing; **P4** a contradiction combined with damage to another field of the same answer never leaves the run successful when the answer is a DEEP or settlement answer (where a defect already rules out success); for a FAST answer (M3 decides) and when the other sources' answers are taken away (a cross-source contradiction then has no other side) the successful cases are printed for review; **P5** every changed value is listed with its verdict (the values no claim relates, such as the finalized block's hash or a token `Transfer` log, are printed for review); **P6** a replay is deterministic. Last line `PROPERTIES: ALL HOLD`.

`cli_controls.py` runs the command on a copy of the release: the input errors of section 8, the provenance rules of section 7 (a copied build, a link, a replaced binary, no build: INCOMPLETE and never run), receipt contradictions (another image ID, another journal: REJECT), an output that cannot be written (exit 2, no result at the path), replay determinism, and the run contract of 10.3 (one delivered run, then one change per term: responses not named or changed, a copied result, other arguments, a check removed or not performed, other sources, a verdict that is not the worst of its checks, another program, an input or replayed file changed, a file the run reads left out of the inventory or replaced by another, a file it does not read added, and a check whose recorded execution does not agree with its verdict (RECEIPT, FAST_ANCHOR, DEEP_ANCHOR, SETTLEMENT_REFERENCE, BATCH_RECOMPUTE, a success that records a contradiction; a row of the row plan left out, a source with no rows, a contradicted or defective row the check's lists do not name, rows that give another verdict, a RECEIPT PASS without its journals, its report or the trust-policy image ID, a FAST verdict that is not the rule's (a contradiction recorded beside a success; a recorded M3 verdict other than the check's), a local check that did not pass, and a run whose provenance read the build record and was then not established, with that record left out of the inventory, another record named, or the binary it did not read listed: each NOT DELIVERED; and, as controls, a FAST result whose recorded M3 sources were edited (all INSUFFICIENT, one FAIL) without its M3 verdict: DELIVERED, M3's own judgement is not checked). Last line `CLI CONTROLS: ALL AS EXPECTED (N cases)`.

`relations.py` holds one run per relation, in which that relation decides: two sources at one state block with different code (REJECT) and the same at different blocks (not compared); FAST anchor values in a copy M3 sets aside (REJECT); an unregistered deposit consumed, a failed M1 anchor receipt with no status recorded, a changed M1 meta (REJECT), and the input errors of 2.6 and 8; DEEP and settlement logs that do not report `removed` (INCOMPLETE); a contradiction beside a malformed field in the same answer, and a list that cannot hold the designated log (REJECT); a readable empty topic list or a wrong readable topic count or data length beside a malformed field, and an event value compared beside a malformed topic (REJECT); a log of the FAST anchor contract or the M1 contract with a malformed topic0 and a readable topic count or data length not of the `Anchored` ABI (REJECT). Each edited recording is written out (`WORK_DIR/cases/`), and each result is accepted with `accept.py`. Last line `RELATIONS: ALL AS EXPECTED (N cases)`.

---

## 13. Trust and limits

- **The endpoints are trusted** for chain membership, block contents, finality and contract state. Agreement between sources is checked; their independence is not: several URLs may be one operator, and no answer is a consensus proof. A source that consistently lies about a chain cannot be detected by comparing fields.
- **Not claimed:** the binding of record bytes outside the leaf slot and of the leaf count to the anchors; the truth of the physical observations; what the private guest does inside its execution; the identity of the whole verifier program through `verifier_program_hash`; a run of the operational native verifier; the EIP-712 attestation signatures (the attestation hash is compared between storage and event only); the settlement contract's logic, and that its deployed code is the published source.
- **The settlement reference is M2's synthetic evidence**: the deposits target M1 synthetic anchors. No settlement of an M3 batch is claimed.
- **Envelope.** The SHA-256 of the envelope file in `verification/m4-batch-5643/evidence/` is `ae54aa56…99a2`. It equals the payload's `commitments.envelope_hash`, which is inside the anchored `payload_hash`: it is committed indirectly. The receipt wrapper records another envelope hash, `eae310ad…fb11` (the payload records it as `receipt_claimed_envelope_hash`). No file with that hash is part of this repository. The envelope is not a guest input and not one of the six commitments. Notes only.
- **A result file** is not a proof to anyone else that a verification ran.
- **Multi-segment batches** have no expected journal (one segment root in the journal layout).
- **Tested environment:** Linux x86_64 (Ubuntu), Python 3.13.3, rustc and cargo 1.95.0.

---

## 14. Version

`fidomota-m4-verify/1.3-draft` is the version string of the program (`VERSION` in `verifier/fidomota_verify.py`); each result states it as `program`. What identifies the program you ran is its SHA-256, which each result states as `program_sha256`: `22077a10908647ad42a51874d22d755f99bfb406edd9b19bf1c01d6bec03e32b` for the file this guide describes. The trust policy is `fidomota-m4-trust-policy-v2`, SHA-256 `8019e8891d47e36d669b84d5cfdbf2bf40786e7c07a41fe8a1613cb42dbc2e2a` (`inputs` of each result). Both are listed in `verification/m4-verify/SHA256SUMS`.

The program verifies what sections 2 and 3 state, and nothing more. The descriptive text fields of the trust policy and the targets (`status`, `note`, `description`, `*_source`, `*_meaning`, ...) are part of those files' bytes, and so of their SHA-256, but they are not values a check compares.
