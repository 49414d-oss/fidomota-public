#!/usr/bin/env python3
"""FidoMota M4 verifier: verify one piece of FidoMota evidence and its Arc and Sepolia anchors yourself.

What a verdict claims is written in docs/VERIFICATION_GUIDE.md ("What a PASS claims"). That list, and nothing else,
is what this program guarantees. In short:

  BATCH_RECOMPUTE      the batch file's 72-byte records rebuild the batch root (BLAKE3 Merkle rule, unmodified M3 code)
  FAST_ANCHOR          the Arc Anchored event carries that root (judged by the unmodified, hash-pinned M3 verifier;
                       contradictions this program finds in the same answers make it REJECT)
  RECEIPT              the RISC Zero receipt verifies for the trust-policy image ID and its journal is the journal built
                       here, by a re-verifier you built yourself from the pinned source
  DEEP_ANCHOR          the Sepolia ZkReceiptAnchored record holds the six commitments recomputed here or pinned
  BATCH_BINDING        FAST, DEEP and the journal carry one batch root; the DEEP payload names the FAST anchor; FAST first
  SETTLEMENT_REFERENCE the referenced M2 deposits have the stated state at a finalized Arc block, bound to their events

Verdicts and exit codes: PASS 0, PASS_REDUCED 4, REJECT 1, INCOMPLETE 2, input error 3.

Design (see the guide, "How the verdict is decided"):
  1. Every input file is read and validated before any network call (input error, exit 3).
  2. The answers are collected (live, or from a recording), then judged by pure functions of the answers.
  3. Only the fields the guide enumerates are read. A field that is required but missing, or present but not of its
     format, is a DEFECT: the check cannot succeed. A value that disagrees with the request, the trusted inputs, or
     another answer about the same object is a CONTRADICTION: REJECT.
  4. One table of facts per chain holds every enumerated value of every answer of the run (all sources, all checks)
     and of the trusted inputs; two values for one fact are a contradiction in every check that reported one of them.

Usage:
  python3 -I -B fidomota_verify.py build-reverifier --policy FILE --out NEW_DIR
  python3 -I -B fidomota_verify.py verify --profile FAST|DEEP|DUAL|SETTLEMENT|FULL --target FILE --policy FILE
                [--reverifier-build DIR] [--rpc-arc URL ...] [--rpc-sepolia URL ...] [--replay FILE]
                [--out-json FILE] [--save-responses FILE] [--timeout N] [--verbose]
  python3 -I -B fidomota_verify.py selftest
Python 3 standard library only.
"""
import argparse, copy, functools, gzip, hashlib, importlib.util, json, os, re, stat, subprocess, sys, tempfile, time
import urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
RELEASE_ROOT = os.path.dirname(PKG)  # the verification/ directory: every file the inputs name must be inside it
M3_FILE = os.path.join(RELEASE_ROOT, "m3-arc-testnet", "verifier", "m3_batch_verifier.py")
M3_SHA256 = "93742b025e991864ef6fba02bebbdc6fea9fe951a4fcfc959ec9a595e2665a7f"  # m3-arc-testnet-v1.0
VERSION = "fidomota-m4-verify/1.3-draft"
RESULT_TYPE = "fidomota.m4.verify_result.v2"
RECORDING_TYPE = "fidomota.m4.responses.v2"
RECORDING_TYPE_V1 = "fidomota.m4.batch5643.responses.v1"
TARGET_TYPE = "fidomota.m4.target.v1"
POLICY_TYPE = "fidomota.m4.trust_policy.v2"
CODE = {"PASS": 0, "PASS_REDUCED": 4, "REJECT": 1, "INCOMPLETE": 2}
RANK = {"PASS": 0, "PASS_REDUCED": 1, "INCOMPLETE": 2, "REJECT": 3}


def _load_m3():
    try:
        with open(M3_FILE, "rb") as f:
            raw = f.read()
    except OSError as e:
        print(f"INPUT ERROR: the M3 verifier cannot be read ({e}); nothing was run")
        sys.exit(3)
    if hashlib.sha256(raw).hexdigest() != M3_SHA256:
        print(f"INPUT ERROR: the M3 verifier is not the pinned file (sha256 {M3_SHA256}); nothing was run")
        sys.exit(3)
    spec = importlib.util.spec_from_file_location("m3_batch_verifier", M3_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # it loads the M1 verifier it pins, in turn
    return mod, raw


m3, M3_RAW = _load_m3()
m1 = m3.m1
InputError = m3.InputError
DEFAULT_ARC = list(m1.DEFAULT_RPCS)
DEFAULT_SEPOLIA = ["https://sepolia.gateway.tenderly.co", "https://sepolia.drpc.org"]
READ_METHODS = frozenset({"eth_chainId", "eth_getCode", "eth_getBlockByNumber", "eth_getTransactionByHash",
                          "eth_getTransactionReceipt", "eth_getLogs", "eth_call"})


# ------------------------------------------------------------------ hashing
def sha(b):
    return hashlib.sha256(b).hexdigest()


@functools.lru_cache(maxsize=4096)
def kec(b):
    """Keccak-256 (the pinned M1 implementation); a pure function, so its results are kept"""
    return m1.keccak256(bytes(b))


def sig_topic(sig):
    return "0x" + kec(sig.encode()).hex()


def selector(sig):
    return "0x" + kec(sig.encode()).hex()[:8]


def word(n):
    return n.to_bytes(32, "big")


def addr_word(a):
    return bytes(12) + bytes.fromhex(a[2:])


def canonical_json(obj):
    """sha256_canonical_json_v1 preimage: keys sorted, no whitespace, UTF-8 (non-ASCII not escaped), integers only"""
    stack = [obj]
    while stack:
        v = stack.pop()
        if isinstance(v, float):
            raise InputError("payload: a float is not allowed in canonical JSON")
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------ input files
_HEX32 = re.compile(r"^[0-9a-f]{64}$")
_HASH = re.compile(r"^0x[0-9a-f]{64}$")
_ADDR = re.compile(r"^0x[0-9a-f]{40}$")
_need, _int = m3._need, m3._int
_str = lambda v: isinstance(v, str) and v != ""
_hex32 = lambda v: isinstance(v, str) and bool(_HEX32.fullmatch(v))
_hash = lambda v: isinstance(v, str) and bool(_HASH.fullmatch(v))
_addr = lambda v: isinstance(v, str) and bool(_ADDR.fullmatch(v))
_byte = lambda v: _int(v) and 0 <= v <= 255
_pos = lambda v: _int(v) and v > 0
_nonneg = lambda v: _int(v) and v >= 0
_obj = lambda v: isinstance(v, dict)
_decstr = lambda v: isinstance(v, str) and v.isdigit()


def read_file(path, what, limit=None):
    """the one rule for every file this program reads: opened without blocking, a regular file. -> (bytes, (dev, ino))"""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0))
    except (OSError, ValueError, TypeError) as e:
        raise InputError(f"{what}: {e}")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise InputError(f"{what}: {path}: a regular file is required")
        chunks, n = [], 0
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                return b"".join(chunks), (st.st_dev, st.st_ino)
            chunks.append(b)
            n += len(b)
            if limit is not None and n > limit:
                raise InputError(f"{what}: {path}: more than {limit} bytes")
    except OSError as e:
        raise InputError(f"{what}: {e}")
    finally:
        os.close(fd)


def _inside_release(real):
    root = os.path.realpath(RELEASE_ROOT)
    return real == root or real.startswith(root + os.sep)


def _rel(v):
    """a relative POSIX path: no absolute path, backslash, NUL, empty or '.' component ('..' allowed)"""
    return _str(v) and "\0" not in v and "\\" not in v and not v.startswith("/") and all(c not in ("", ".") for c in v.split("/"))


def _resolve(base, rel, what):
    p = os.path.normpath(os.path.join(base, rel))
    if not _inside_release(os.path.realpath(p)):
        raise InputError(f"{what}: {rel!r} resolves outside the release (the verification/ directory of this program)")
    return p


def read_release_file(path, what):
    real = os.path.realpath(path)
    if not _inside_release(real):
        raise InputError(f"{what}: {path} resolves outside the release (the verification/ directory of this program)")
    if not os.path.exists(real):
        raise InputError(f"{what}: no such file: {path}")
    raw, ident = read_file(real, what)
    try:
        now = os.stat(real)
    except OSError as e:
        raise InputError(f"{what}: {e}")
    if ident != (now.st_dev, now.st_ino):
        raise InputError(f"{what}: {path} was replaced while it was read")
    return raw


def parse_json(raw, what):
    return m3.parse_input_json(raw, what)


def _keys(obj, allowed, where, metadata=()):
    extra = sorted(set(obj) - set(allowed) - set(metadata))
    if extra:
        raise InputError(f"{where}: unknown key(s) {', '.join(extra)}")


FN_SIG = "anchorZkReceipt(bytes32,bytes32,bytes32,bytes32,bytes32,bytes32)"
EV_SIG = "ZkReceiptAnchored(bytes32,bytes32,bytes32,bytes32,bytes32,bytes32,address,uint256)"
ZK_ARGS = ["payloadHash", "batchRoot", "receiptHash", "journalHash", "guestImageId", "verifierProgramHash"]
ZK_LAYOUT = "topics=[sig, payloadHash, batchRoot, receiptHash]; data=journalHash, guestImageId, verifierProgramHash, anchorer, ts"
COMMIT_KEYS = ["payload_hash", "batch_root", "receipt_hash", "journal_hash", "guest_image_id", "verifier_program_hash"]
ANCHORED_SIG = "Anchored(bytes32,bytes32,address,uint256)"
ANCHORED_LAYOUT = "topics=[sig, root, meta, who]; data=uint256 ts (block.timestamp)"
M1_STORAGE = "none: anchor() only emits Anchored; the anchor record is the event log"
JOURNAL_LAYOUT = "MG_RISC0_JOURNAL_V1_FIXED_BYTES"
PAYLOAD_HASH_ALGORITHM = "sha256_canonical_json_v1"
ORDERING = "CROSS_CHAIN_FAST_INCLUSION_COMMITTED_BEFORE_ZK"


def validate_policy(p):
    w = "trust policy"
    if not isinstance(p, dict) or p.get("type") != POLICY_TYPE:
        raise InputError(f"{w}: an object of type {POLICY_TYPE} is required")
    _keys(p, ("type", "policy_id", "published_batch_expectations", "fast", "receipt", "deep", "binding", "settlement"), w,
          ("status", "note", "path_rule"))
    _need(p, "policy_id", _str, "non-empty string", w)
    if "published_batch_expectations" in p:
        pe = _need(p, "published_batch_expectations", _obj, "object", w)
        _keys(pe, ("file", "sha256"), w + ".published_batch_expectations", ("use", "source"))
        _need(pe, "file", _rel, "relative path", w + ".published_batch_expectations")
        _need(pe, "sha256", _hex32, "64 lowercase hex", w + ".published_batch_expectations")
    if "fast" in p:
        f = _need(p, "fast", _obj, "object", w)
        _keys(f, ("chain_id", "contract"), w + ".fast", ("network", "contract_name", "source"))
        _need(f, "chain_id", _pos, "positive integer", w + ".fast")
        _need(f, "contract", _addr, "lowercase 0x address", w + ".fast")
        if f["chain_id"] != m3.ARC_CHAIN_ID or f["contract"] != m3.ANCHOR_CONTRACT:
            raise InputError(f"{w}.fast: the pinned M3 code supports only chain {m3.ARC_CHAIN_ID}, contract {m3.ANCHOR_CONTRACT}")
    if "receipt" in p:
        r = _need(p, "receipt", _obj, "object", w)
        wr = w + ".receipt"
        _keys(r, ("guest_image_id", "guest_image_id_source", "verifier_program_hash", "receipt_wrapper_format", "journal_policy",
                  "reverifier"), wr, ("guest_image_id_form", "verifier_program_hash_meaning", "verifier_program_hash_source"))
        for k in ("guest_image_id", "verifier_program_hash"):
            _need(r, k, _hex32, "64 lowercase hex", wr)
        for k in ("guest_image_id_source", "receipt_wrapper_format"):
            _need(r, k, _str, "non-empty string", wr)
        jp = _need(r, "journal_policy", _obj, "object", wr)
        _keys(jp, ("layout", "hash_world", "lane", "hash_world_code", "lane_code", "record_version"), wr + ".journal_policy",
              ("layout_description", "source"))
        if jp.get("layout") != JOURNAL_LAYOUT:
            raise InputError(f"{wr}.journal_policy.layout: only {JOURNAL_LAYOUT} is supported")
        for k in ("hash_world", "lane"):
            _need(jp, k, _str, "non-empty string", wr + ".journal_policy")
        for k in ("hash_world_code", "lane_code", "record_version"):
            _need(jp, k, _byte, "integer 0..255", wr + ".journal_policy")
        rv = _need(r, "reverifier", _obj, "object", wr)
        wv = wr + ".reverifier"
        _keys(rv, ("risc0_zkvm", "source_dir", "source_files", "binary_name"), wv, ("build", "source"))
        _need(rv, "risc0_zkvm", _str, "non-empty string", wv)
        _need(rv, "source_dir", _rel, "relative path", wv)
        sf = _need(rv, "source_files", lambda v: isinstance(v, dict) and len(v) > 0, "non-empty object", wv)
        for k, v in sf.items():
            if not (_rel(k) and ".." not in k.split("/")) or not _hex32(v):
                raise InputError(f"{wv}.source_files: {k!r} must be a path below source_dir pinned by 64 lowercase hex")
        for k in ("Cargo.toml", "Cargo.lock"):
            if k not in sf:
                raise InputError(f"{wv}.source_files: {k} must be pinned")
        _need(rv, "binary_name", lambda v: _str(v) and all(c.isalnum() or c in "_-" for c in v), "a cargo binary name", wv)
    if "deep" in p:
        d = _need(p, "deep", _obj, "object", w)
        wd = w + ".deep"
        _keys(d, ("network", "chain_id", "contract", "sender", "contract_code_sha256", "payload_format"), wd,
              ("contract_name", "contract_code_source", "function", "function_argument_order", "event", "event_layout", "sender_source"))
        _need(d, "network", _str, "non-empty string", wd)
        _need(d, "chain_id", _pos, "positive integer", wd)
        for k in ("contract", "sender"):
            _need(d, k, _addr, "lowercase 0x address", wd)
        _need(d, "contract_code_sha256", _hex32, "64 lowercase hex", wd)
        for k, want in (("function", FN_SIG), ("function_argument_order", ZK_ARGS), ("event", EV_SIG), ("event_layout", ZK_LAYOUT)):
            if k in d and d[k] != want:
                raise InputError(f"{wd}.{k}: this program implements {want!r}")
        pf = _need(d, "payload_format", _obj, "object", wd)
        _keys(pf, ("type", "payload_hash_algorithm"), wd + ".payload_format", ("payload_hash_rule",))
        _need(pf, "type", _str, "non-empty string", wd + ".payload_format")
        if pf.get("payload_hash_algorithm") != PAYLOAD_HASH_ALGORITHM:
            raise InputError(f"{wd}.payload_format.payload_hash_algorithm: only {PAYLOAD_HASH_ALGORITHM} is supported")
    if "binding" in p:
        bd = _need(p, "binding", _obj, "object", w)
        _keys(bd, ("ordering",), w + ".binding", ("ordering_rule", "source"))
        if bd.get("ordering") != ORDERING:
            raise InputError(f"{w}.binding.ordering: only {ORDERING} is implemented")
    if "settlement" in p:
        s = _need(p, "settlement", _obj, "object", w)
        ws = w + ".settlement"
        _keys(s, ("network", "chain_id", "contract", "token", "token_name", "contract_code_sha256", "contract_code_sha256_source",
                  "tags", "policy_hash", "m1_anchor_deployment"), ws, ("contract_source",))
        for k in ("network", "token_name", "contract_code_sha256_source"):
            _need(s, k, _str, "non-empty string", ws)
        _need(s, "chain_id", _pos, "positive integer", ws)
        for k in ("contract", "token"):
            _need(s, k, _addr, "lowercase 0x address", ws)
        _need(s, "contract_code_sha256", lambda v: v is None or _hex32(v), "null or 64 lowercase hex", ws)
        t = _need(s, "tags", _obj, "object", ws)
        _keys(t, ("TARGET_TAG", "CONTENT_TAG", "USE_TAG"), ws + ".tags")
        for k in ("TARGET_TAG", "CONTENT_TAG", "USE_TAG"):
            _need(t, k, _str, "non-empty string", ws + ".tags")
        ph = _need(s, "policy_hash", _obj, "object", ws)
        _keys(ph, ("name", "value", "meaning"), ws + ".policy_hash")
        _need(ph, "name", _str, "non-empty string", ws + ".policy_hash")
        _need(ph, "value", _hash, "lowercase 0x 32-byte hash", ws + ".policy_hash")
        _need(ph, "meaning", _str, "non-empty string", ws + ".policy_hash")
        md = _need(s, "m1_anchor_deployment", _obj, "object", ws)
        wm = ws + ".m1_anchor_deployment"
        _keys(md, ("network", "chain_id", "contract", "contract_name"), wm, ("source",))
        for k in ("network", "contract_name"):
            _need(md, k, _str, "non-empty string", wm)
        _need(md, "chain_id", _pos, "positive integer", wm)
        _need(md, "contract", _addr, "lowercase 0x address", wm)
        if md["chain_id"] != s["chain_id"]:
            raise InputError(f"{wm}.chain_id: must be the settlement chain")
    return p


DEPOSIT_KEYS = ("deposit_id", "expected_status", "expected_status_code", "amount", "m1_anchor", "batch_id", "anchor_log_index",
                "deposit_tx", "terminal_tx", "terminal_event", "terminal_block", "expected_consumed", "register_tx", "result_hash")
DEPOSIT_METADATA = ("batch_id_source", "result_hash_meaning", "result_hash_source")


def validate_target(t):
    w = "target"
    if not isinstance(t, dict) or t.get("type") != TARGET_TYPE:
        raise InputError(f"{w}: an object of type {TARGET_TYPE} is required")
    _keys(t, ("type", "target_id", "package", "batch", "receipt", "deep_anchor", "supplementary_files", "settlement_reference"), w,
          ("description",))
    _need(t, "target_id", _str, "non-empty string", w)
    pk = _need(t, "package", _obj, "object", w)
    _keys(pk, ("name", "parts"), w + ".package")
    _need(pk, "name", _str, "non-empty string", w + ".package")
    _need(pk, "parts", lambda v: isinstance(v, list) and v and all(_str(x) for x in v), "non-empty array of strings", w + ".package")
    for sec, key in (("batch", "dir"), ("receipt", "file")):
        if sec in t:
            o = _need(t, sec, _obj, "object", w)
            _keys(o, (key,), f"{w}.{sec}")
            _need(o, key, _rel, "relative path", f"{w}.{sec}")
    if "deep_anchor" in t:
        d = _need(t, "deep_anchor", _obj, "object", w)
        wd = w + ".deep_anchor"
        _keys(d, ("network", "chain_id", "contract", "tx_hash", "block_number", "block_hash", "payload_file"), wd, ("locator_source",))
        _need(d, "network", _str, "non-empty string", wd)
        _need(d, "chain_id", _pos, "positive integer", wd)
        _need(d, "contract", _addr, "lowercase 0x address", wd)
        for k in ("tx_hash", "block_hash"):
            _need(d, k, _hash, "lowercase 0x 32-byte hash", wd)
        _need(d, "block_number", _pos, "positive integer", wd)
        _need(d, "payload_file", _rel, "relative path", wd)
        _need(d, "locator_source", _str, "non-empty string", wd)
    if "supplementary_files" in t:
        sf = _need(t, "supplementary_files", _obj, "object", w)
        _keys(sf, ("envelope", "fast_evidence", "acceptance"), w + ".supplementary_files")
        for k in sf:
            _need(sf, k, _rel, "relative path", w + ".supplementary_files")
    if "settlement_reference" in t:
        s = _need(t, "settlement_reference", _obj, "object", w)
        ws = w + ".settlement_reference"
        _keys(s, ("network", "chain_id", "contract", "m1_expected_file", "deposits"), ws, ("description",))
        _need(s, "network", _str, "non-empty string", ws)
        _need(s, "chain_id", _pos, "positive integer", ws)
        _need(s, "contract", _addr, "lowercase 0x address", ws)
        _need(s, "m1_expected_file", _rel, "relative path", ws)
        deps = _need(s, "deposits", lambda v: isinstance(v, list) and len(v) > 0, "non-empty array", ws)
        ids = []
        for i, dep in enumerate(deps):
            wd = f"{ws}.deposits[{i}]"
            if not isinstance(dep, dict):
                raise InputError(f"{wd}: object required")
            _keys(dep, DEPOSIT_KEYS, wd, DEPOSIT_METADATA)
            ids.append(_need(dep, "deposit_id", _pos, "positive integer", wd))
            _need(dep, "expected_status", lambda v: v in ("PAID", "REFUNDED"), "PAID or REFUNDED", wd)
            _need(dep, "expected_status_code", lambda v: _int(v) and v in (3, 4), "3 or 4", wd)
            if {"PAID": 3, "REFUNDED": 4}[dep["expected_status"]] != dep["expected_status_code"]:
                raise InputError(f"{wd}: expected_status and expected_status_code disagree")
            _need(dep, "amount", _pos, "positive integer", wd)
            for k in ("m1_anchor", "batch_id"):
                _need(dep, k, _str, "non-empty string", wd)
            _need(dep, "anchor_log_index", _nonneg, "integer >= 0", wd)
            for k in ("deposit_tx", "terminal_tx"):
                _need(dep, k, _hash, "lowercase 0x 32-byte hash", wd)
            _need(dep, "terminal_event", lambda v: v in ("Released", "Refunded"), "Released or Refunded", wd)
            if {"PAID": "Released", "REFUNDED": "Refunded"}[dep["expected_status"]] != dep["terminal_event"]:
                raise InputError(f"{wd}: expected_status and terminal_event disagree")
            _need(dep, "terminal_block", _pos, "positive integer", wd)
            _need(dep, "expected_consumed", lambda v: isinstance(v, bool), "boolean", wd)
            _need(dep, "register_tx", lambda v: v is None or _hash(v), "null or lowercase 0x 32-byte hash", wd)
            _need(dep, "result_hash", lambda v: v is None or _hash(v), "null or lowercase 0x 32-byte hash", wd)
            if (dep["register_tx"] is None) != (dep["result_hash"] is None):
                raise InputError(f"{wd}: register_tx and result_hash must both be given or both be null")
            if dep["register_tx"] is None and dep["expected_consumed"]:
                raise InputError(f"{wd}: expected_consumed true for an unregistered deposit; the claim (guide 2.6) is consumed = false")
            for k in DEPOSIT_METADATA:
                if k in dep:
                    _need(dep, k, _str, "non-empty string", wd)
        if len(set(ids)) != len(ids):
            raise InputError(f"{ws}.deposits: each deposit_id may appear once")
    return t


M1_KEYS = {
    "top": ("schema", "scope", "run_id", "network", "contract", "transactions", "provenance"),
    "network": ("name", "chain_id", "chain_id_hex"),
    "contract": ("name", "address", "deployer", "deployer_nonce", "runtime_code_sha256", "runtime_code_bytes", "init_code_sha256",
                 "init_code_bytes", "anchor_function", "anchor_selector", "event_signature", "event_layout", "storage"),
    "tx": ("tx_id", "tx_hash", "chain_id", "type", "nonce", "from", "to", "value_wei", "gas_limit", "max_fee_per_gas_wei",
           "max_priority_fee_per_gas_wei", "input_hex", "input_sha256", "receipt", "anchor"),
    "receipt": ("status", "block_number", "block_hash", "contract_address", "log_count"),
    "anchor": ("index", "preimage_utf8", "root", "root_derivation", "meta", "meta_ascii", "who"),
}


def validate_m1(m, deposits, deployment):
    """the M1 record the settlement reference names: every key known, consistent with itself, and of the trust-policy
    M1 deployment (its anchors are evidence and are checked on chain)"""
    w = "M1 file"
    if not isinstance(m, dict):
        raise InputError(f"{w}: an object is required")
    _keys(m, M1_KEYS["top"], w)
    net = _need(m, "network", _obj, "object", w)
    ct = _need(m, "contract", _obj, "object", w)
    _keys(net, M1_KEYS["network"], w + ".network")
    _keys(ct, M1_KEYS["contract"], w + ".contract")
    _need(net, "chain_id", _pos, "positive integer", w + ".network")
    _need(ct, "address", _addr, "lowercase 0x address", w + ".contract")
    if net["chain_id"] != deployment["chain_id"] or ct["address"] != deployment["contract"]:
        raise InputError(f"{w}: network.chain_id and contract.address must be the trust-policy M1 deployment "
                         f"(chain {deployment['chain_id']}, {deployment['contract']})")
    if "chain_id_hex" in net and net["chain_id_hex"] != hex(net["chain_id"]):
        raise InputError(f"{w}.network.chain_id_hex is not chain_id: the M1 file disagrees with itself")
    for k, want in (("event_signature", ANCHORED_SIG), ("event_layout", ANCHORED_LAYOUT), ("storage", M1_STORAGE),
                    ("anchor_selector", "0x" + m3.ANCHOR_SELECTOR), ("anchor_function", "anchor(bytes32,bytes32)")):
        if k in ct and ct[k] != want:
            raise InputError(f"{w}.contract.{k}: this program implements {want!r}")
    if "runtime_code_sha256" in ct and ct["runtime_code_sha256"] != m3.ANCHOR_CODE_SHA256:
        raise InputError(f"{w}.contract.runtime_code_sha256 is not the code the pinned M3 verifier pins for this contract")
    txs = _need(m, "transactions", lambda v: isinstance(v, list) and len(v) > 0, "non-empty array", w)
    by_id, placed = {}, {}
    for i, t in enumerate(txs):
        wt = f"{w}.transactions[{i}]"
        if not isinstance(t, dict):
            raise InputError(f"{wt}: object required")
        _keys(t, M1_KEYS["tx"], wt)
        tid = _need(t, "tx_id", _str, "non-empty string", wt)
        if tid in by_id:
            raise InputError(f"{w}.transactions: tx_id {tid!r} appears twice")
        by_id[tid] = t
        for k, test, what in (("tx_hash", _hash, "lowercase 0x 32-byte hash"), ("chain_id", lambda v: v == net["chain_id"], "network.chain_id"),
                              ("type", _nonneg, "integer >= 0"), ("nonce", _nonneg, "integer >= 0"), ("gas_limit", _pos, "positive integer"),
                              ("value_wei", _decstr, "decimal string"), ("max_fee_per_gas_wei", _decstr, "decimal string"),
                              ("max_priority_fee_per_gas_wei", _decstr, "decimal string"),
                              ("input_hex", lambda v: isinstance(v, str) and bool(m3._DATA.fullmatch(v)), "0x hex data"),
                              ("input_sha256", _hex32, "64 lowercase hex"),
                              ("from", lambda v: v is None or _addr(v), "lowercase 0x address or null"),
                              ("to", lambda v: v is None or _addr(v), "lowercase 0x address or null")):
            if k in t:
                _need(t, k, test, what, wt)
        if "input_sha256" in t and "input_hex" in t and t["input_sha256"] != sha(bytes.fromhex(t["input_hex"][2:])):
            raise InputError(f"{wt}.input_sha256 is not the SHA-256 of input_hex: the M1 file disagrees with itself")
        if "receipt" in t:
            r = _need(t, "receipt", _obj, "object", wt)
            _keys(r, M1_KEYS["receipt"], wt + ".receipt")
            for k, test, what in (("block_number", _pos, "positive integer"), ("block_hash", _hash, "lowercase 0x 32-byte hash"),
                                  ("status", lambda v: v in ("0x0", "0x1"), "0x0 or 0x1"), ("log_count", _nonneg, "integer >= 0"),
                                  ("contract_address", lambda v: v is None or _addr(v), "null or lowercase 0x address")):
                if k in r:
                    _need(r, k, test, what, wt + ".receipt")
            if "block_number" in r and "block_hash" in r:
                if placed.setdefault(r["block_number"], r["block_hash"]) != r["block_hash"]:
                    raise InputError(f"{w}: two block hashes for block {r['block_number']}: the M1 file disagrees with itself")
        if "anchor" in t:
            a = _need(t, "anchor", _obj, "object", wt)
            _keys(a, M1_KEYS["anchor"], wt + ".anchor")
            _need(a, "preimage_utf8", _str, "non-empty string", wt + ".anchor")
            root = "0x" + kec(a["preimage_utf8"].encode("utf-8")).hex()
            for k, test, what in (("root", _hash, "lowercase 0x 32-byte hash"), ("meta", _hash, "lowercase 0x 32-byte hash"),
                                  ("who", _addr, "lowercase 0x address")):
                if k in a:
                    _need(a, k, test, what, wt + ".anchor")
            if "root" in a and a["root"] != root:
                raise InputError(f"{wt}.anchor.root is not keccak256(utf8(preimage_utf8)): the M1 file disagrees with itself")
            if "meta_ascii" in a and ("meta" not in a or bytes.fromhex(a["meta"][2:]).rstrip(b"\0").decode("latin-1") != a["meta_ascii"]):
                raise InputError(f"{wt}.anchor.meta_ascii is not meta as ASCII: the M1 file disagrees with itself")
            if "input_hex" in t and "meta" in a and t["input_hex"] != "0x" + m3.ANCHOR_SELECTOR + root[2:] + a["meta"][2:]:
                raise InputError(f"{wt}.input_hex is not anchor(root, meta) of its anchor: the M1 file disagrees with itself")
            if "who" in a and t.get("from") is not None and a["who"] != t["from"]:
                raise InputError(f"{wt}.anchor.who is not its from: the M1 file disagrees with itself")
    for dep in deposits:
        t = by_id.get(dep["m1_anchor"])
        wt = f"{w}.transactions[{dep['m1_anchor']}]"
        if t is None:
            raise InputError(f"{wt}: missing (named by deposit {dep['deposit_id']})")
        _need(t, "tx_hash", _hash, "lowercase 0x 32-byte hash", wt)
        a = _need(t, "anchor", _obj, "object", wt)
        # the designated M1 event is compared with the M1 file's meta and who (guide 2.6): the file must state them
        _need(a, "meta", _hash, "lowercase 0x 32-byte hash (the M1 anchor a deposit names is compared with it)", wt + ".anchor")
        _need(a, "who", _addr, "lowercase 0x address (the M1 anchor a deposit names is compared with it)", wt + ".anchor")
        r = _need(t, "receipt", _obj, "object", wt)
        _need(r, "block_number", _pos, "positive integer", wt + ".receipt")
        if r.get("status", "0x1") != "0x1":
            raise InputError(f"{wt}.receipt.status: the M1 anchor a deposit names must have succeeded (status 0x1)")
    return m


def inventory(role, path, raw):
    """one entry of the run's input inventory: role, file (relative to the release, or absolute outside it), SHA-256, size"""
    real = os.path.realpath(path)
    rel = os.path.relpath(real, os.path.realpath(RELEASE_ROOT)) if _inside_release(real) else real
    return {"role": role, "file": rel, "sha256": sha(raw), "bytes": len(raw)}


def load_inputs(target_path, policy_path, profile):
    """read and validate the target, the trust policy and every file they name, before any network call"""
    t_raw = read_file(target_path, "target file")[0]
    tgt = validate_target(parse_json(t_raw, "target file"))
    p_raw = read_file(policy_path, "trust policy file")[0]
    pol = validate_policy(parse_json(p_raw, "trust policy file"))
    for c in PROFILES[profile]:
        for sec in POLICY_SECTIONS[c]:
            if sec not in pol:
                raise InputError(f"trust policy: section {sec!r} is required by profile {profile} ({c})")
    tdir, pdir = os.path.dirname(os.path.abspath(target_path)), os.path.dirname(os.path.abspath(policy_path))
    inp = {"target": tgt, "policy": pol, "target_sha256": sha(t_raw), "policy_sha256": sha(p_raw), "files": {},
           "file_list": [inventory("target", target_path, t_raw), inventory("trust policy", policy_path, p_raw)],
           "desc": None, "segments": None, "expected": None, "expected_note": None, "receipt_doc": None, "payload": None,
           "acceptance": None, "m1": None, "paths": {}}
    seen = {}

    def take(role, path, what):
        real = os.path.realpath(path)
        if real in seen:
            raise InputError(f"{what}: {path} is also named as {seen[real]}; one file may serve one role")
        raw = read_release_file(path, what)
        seen[real] = role
        inp["files"][role], inp["paths"][role] = raw, path
        inp["file_list"].append(inventory(role, path, raw))
        return raw

    if "batch" in tgt:
        bdir = _resolve(tdir, tgt["batch"]["dir"], "target.batch.dir")
        desc_raw = take("batch.json", os.path.join(bdir, "batch.json"), "batch.json")
        desc = m3.validate_descriptor(parse_json(desc_raw, "batch.json"))
        exp_raw = None
        pe = pol.get("published_batch_expectations")
        if pe:
            pe_path = _resolve(pdir, pe["file"], "trust policy.published_batch_expectations.file")
            pe_raw = read_release_file(pe_path, "published batch expectations file")
            if sha(pe_raw) != pe["sha256"]:
                raise InputError("published batch expectations file: its SHA-256 is not the trust-policy pin")
            inp["file_list"].append(inventory("published batch expectations", pe_path, pe_raw))
            doc = parse_json(pe_raw, "published batch expectations file")
            if not isinstance(doc, dict) or doc.get("type") != m3.EXPECTED_TYPE or not isinstance(doc.get("batches"), dict):
                raise InputError(f"published batch expectations file: an object of type {m3.EXPECTED_TYPE} with batches is required")
            _keys(doc, ("type", "note", "batches"), "published batch expectations file")
            listed = desc["batch_ref"] in doc["batches"]
            exp_raw = pe_raw if listed else None
            inp["expected_note"] = {"file_sha256": pe["sha256"], "batch_ref": desc["batch_ref"], "listed": listed}
        segs = {sg["file"]: take("segment " + sg["file"], os.path.join(bdir, sg["file"]), "segment file") for sg in desc["segments"]}
        prep = m3.prepare_verify(desc_raw, lambda n: segs[n], exp_raw, ["https://placeholder.invalid"])
        inp["desc"], inp["segments"], inp["expected"] = prep["desc"], prep["files"], prep["exp"]
    if "receipt" in tgt:
        raw = take("receipt", _resolve(tdir, tgt["receipt"]["file"], "target.receipt.file"), "receipt wrapper file")
        doc = parse_json(raw, "receipt wrapper")
        if not isinstance(doc, dict):
            raise InputError("receipt wrapper: a JSON object is required")
        if "receipt" in pol and doc.get("type") != pol["receipt"]["receipt_wrapper_format"]:
            raise InputError(f"receipt wrapper: type {pol['receipt']['receipt_wrapper_format']} is required (trust policy)")
        inp["receipt_doc"] = doc
    if "deep_anchor" in tgt:
        da = tgt["deep_anchor"]
        if "deep" in pol and (da["chain_id"] != pol["deep"]["chain_id"] or da["contract"] != pol["deep"]["contract"]):
            raise InputError("target.deep_anchor: chain_id and contract must be the trust-policy DEEP deployment")
        raw = take("payload", _resolve(tdir, da["payload_file"], "target.deep_anchor.payload_file"), "payload file")
        pl = parse_json(raw, "payload")
        if not isinstance(pl, dict):
            raise InputError("payload: a JSON object is required")
        if "deep" in pol:
            pf = pol["deep"]["payload_format"]
            if pl.get("type") != pf["type"] or pl.get("payload_hash_algorithm") != pf["payload_hash_algorithm"]:
                raise InputError(f"payload: type {pf['type']} with payload_hash_algorithm {pf['payload_hash_algorithm']} is required")
        canonical_json({k: v for k, v in pl.items() if k not in ("payload_hash", "output_path")})
        inp["payload"] = pl
    for role, rel in tgt.get("supplementary_files", {}).items():
        raw = take(role, _resolve(tdir, rel, f"target.supplementary_files.{role}"), f"{role} file")
        doc = parse_json(raw, f"{role} file")
        if role == "acceptance":
            if not isinstance(doc, dict):
                raise InputError("acceptance record: a JSON object is required")
            inp["acceptance"] = doc
    if "settlement_reference" in tgt:
        sr = tgt["settlement_reference"]
        if "settlement" in pol and (sr["chain_id"] != pol["settlement"]["chain_id"] or sr["contract"] != pol["settlement"]["contract"]):
            raise InputError("target.settlement_reference: chain_id and contract must be the trust-policy settlement deployment")
        raw = take("m1_file", _resolve(tdir, sr["m1_expected_file"], "target.settlement_reference.m1_expected_file"), "M1 file")
        if "settlement" in pol:
            inp["m1"] = validate_m1(parse_json(raw, "M1 file"), sr["deposits"], pol["settlement"]["m1_anchor_deployment"])
    trusted_facts(inp, Facts())  # trusted inputs that place one tx at two heights, or give one height two hashes: input error
    return inp


# ------------------------------------------------------------------ profiles
CHECKS = ("BATCH_RECOMPUTE", "FAST_ANCHOR", "RECEIPT", "DEEP_ANCHOR", "BATCH_BINDING", "SETTLEMENT_REFERENCE")
DOMAIN = {c: ("settlement" if c == "SETTLEMENT_REFERENCE" else "batch") for c in CHECKS}
PROFILES = {"FAST": ("BATCH_RECOMPUTE", "FAST_ANCHOR"),
            "DEEP": ("BATCH_RECOMPUTE", "RECEIPT", "DEEP_ANCHOR"),  # BATCH_RECOMPUTE: required dependency (expected journal)
            "DUAL": ("BATCH_RECOMPUTE", "FAST_ANCHOR", "RECEIPT", "DEEP_ANCHOR", "BATCH_BINDING"),
            "SETTLEMENT": ("SETTLEMENT_REFERENCE",),
            "FULL": CHECKS}
POLICY_SECTIONS = {"BATCH_RECOMPUTE": (), "FAST_ANCHOR": ("fast",), "RECEIPT": ("receipt",), "DEEP_ANCHOR": ("receipt", "deep"),
                   "BATCH_BINDING": ("binding",), "SETTLEMENT_REFERENCE": ("settlement",)}
NEEDS = {"BATCH_RECOMPUTE": ("batch",), "FAST_ANCHOR": ("batch",), "RECEIPT": ("receipt", "batch"),
         "DEEP_ANCHOR": ("deep_anchor", "receipt", "batch"), "BATCH_BINDING": ("batch", "receipt", "deep_anchor"),
         "SETTLEMENT_REFERENCE": ("settlement_reference",)}
SECTION_OF = {"FAST_ANCHOR": "fast", "DEEP_ANCHOR": "deep", "SETTLEMENT_REFERENCE": "settlement"}


# ------------------------------------------------------------------ answers: parsing (format) and facts (one value per fact)
MISSING = "MISSING"   # the answer was not provided (transport failure, RPC error, result null, not recorded)
BAD = "BAD"           # a defect: a required field is absent, or a field is present but not of its format
ABSENT = "ABSENT"     # an optional field that the answer does not report: neutral
NOTHERE = "NOTHERE"   # a readable list or data that does not have this element: an established absence (not unreadable)


def _lc(v):
    return v.lower() if isinstance(v, str) else None


def p_qty(v):
    x = _lc(v)
    return int(x, 16) if x is not None and m3._QTY.fullmatch(x) else BAD


def p_hash(v):
    x = _lc(v)
    return x if x is not None and _HASH.fullmatch(x) else BAD


def p_addr(v):
    x = _lc(v)
    return x if x is not None and _ADDR.fullmatch(x) else BAD


def p_addr_or_null(v):
    return None if v is None else p_addr(v)


def p_data(v):
    x = _lc(v)
    return x if x is not None and m3._DATA.fullmatch(x) else BAD


def p_bool(v):
    return v if isinstance(v, bool) else BAD


def p_hashes(v):
    if not isinstance(v, list):
        return BAD
    out = [p_hash(x) for x in v]
    return BAD if BAD in out else tuple(out)


def p_list(v):
    return v if isinstance(v, list) else BAD


KIND = {
    "block": {"number": p_qty, "hash": p_hash, "timestamp": p_qty, "transactions": p_hashes},
    "tx": {"hash": p_hash, "blockNumber": p_qty, "blockHash": p_hash, "transactionIndex": p_qty, "from": p_addr, "to": p_addr_or_null,
           "input": p_data, "chainId": p_qty, "value": p_qty},
    "receipt": {"transactionHash": p_hash, "blockNumber": p_qty, "blockHash": p_hash, "transactionIndex": p_qty, "status": p_qty,
                "from": p_addr, "to": p_addr_or_null, "contractAddress": p_addr_or_null, "type": p_qty, "logs": p_list},
    "log": {"address": p_addr, "topics": p_hashes, "data": p_data, "blockNumber": p_qty, "blockHash": p_hash,
            "transactionHash": p_hash, "logIndex": p_qty, "removed": p_bool, "transactionIndex": p_qty},
}
# which fields each use needs (missing = defect) and which it compares when reported (absent = neutral)
USE = {
    "block": (("number", "hash", "transactions"), ("timestamp",)),
    "block_ts": (("number", "hash", "transactions", "timestamp"), ()),
    "finalized": (("number",), ("hash", "timestamp", "transactions")),
    "finalized_state": (("number", "hash"), ("timestamp", "transactions")),
    "tx": (("hash", "blockNumber", "blockHash", "from", "to", "input"), ("transactionIndex", "chainId", "value")),
    "receipt": (("transactionHash", "blockNumber", "blockHash", "status", "logs"), ("transactionIndex", "from", "to")),
    "receipt_deep": (("transactionHash", "blockNumber", "blockHash", "status", "logs", "from", "to"), ("transactionIndex",)),
    "log": (("address", "topics", "data", "blockNumber", "blockHash", "transactionHash", "logIndex"), ("removed", "transactionIndex")),
    # a log whose "not removed" is claimed (a settlement receipt's logs, guide 2.6): removed must be reported
    "log_removed": (("address", "topics", "data", "blockNumber", "blockHash", "transactionHash", "logIndex", "removed"),
                    ("transactionIndex",)),
}


def parse(kind, use, v, m1_fields=()):
    """-> {field: value | BAD | ABSENT} for the fields this use reads; every field BAD when v is not an object.
    A log also gets "_topic": each topic in its own format (a tuple of hash | BAD), so that a malformed topic does not
    hide the others (the field "topics" itself is BAD then: a defect)."""
    need, opt = USE[use]
    need = tuple(need) + tuple(m1_fields)
    opt = tuple(f for f in opt if f not in need)
    if not isinstance(v, dict):
        out = {f: BAD for f in need + opt}
        if kind == "log":
            out["_topic"] = BAD
        return out
    out = {}
    for f in need + opt:
        if f not in v:
            out[f] = BAD if f in need else ABSENT
        else:
            out[f] = KIND[kind][f](v[f])
    if kind == "log":
        out["_topic"] = tuple(p_hash(x) for x in v["topics"]) if isinstance(v.get("topics"), list) else BAD
    return out


def defects(fields):
    return [f for f, x in fields.items() if x is BAD and not f.startswith("_")]


def topic(lg, k):
    """topic k of a parsed log, in its own format: a hash, BAD (the topics cannot be read, or this one is malformed), or
    NOTHERE (the topics can be read and there are fewer: established, unlike BAD)"""
    t = lg.get("_topic", BAD)
    if t is BAD:
        return BAD
    return t[k] if k < len(t) else NOTHERE


def data_word(lg, k):
    """data word k of a parsed log: "0x" + 64 hex, BAD (data unreadable) or NOTHERE (the data can be read and is shorter)"""
    d = lg["data"]
    if not known(d):
        return BAD
    return "0x" + d[2 + 64 * k: 2 + 64 * (k + 1)] if len(d) >= 2 + 64 * (k + 1) else NOTHERE


def differs(v, want):
    """a readable value that is not the wanted one, or an established absence of it: a contradiction of "it is want"."""
    return v is NOTHERE or (known(v) and v != want)


def candidates(logs, conds):
    """which logs of a list may be the designated log, and which certainly are. conds: [(value getter, wanted value)]. A log
    is ruled out only by a readable value that is not the wanted one, or by a readable list that does not have it (NOTHERE);
    an unreadable value (BAD) rules nothing out; it certainly is
    the designated log when every value is readable and wanted. "The list holds the designated log" is contradicted when no
    log may be it; "exactly one" when more than one certainly is; otherwise an unreadable value leaves it undecided"""
    maybe, sure = [], []
    for lg in logs:
        vs = [(get(lg), want) for get, want in conds]
        if any(differs(v, want) for v, want in vs):  # a readable other value, or a readable list without it
            continue
        maybe.append(lg)
        if all(known(v) for v, _ in vs):
            sure.append(lg)
    return maybe, sure


def field(k):
    return lambda lg: lg[k]


def topic_of(k):
    return lambda lg: topic(lg, k)


def known(*vals):
    return all(v is not BAD and v is not MISSING and v is not ABSENT and v is not NOTHERE for v in vals)


class Facts:
    """one value per fact. key -> {canonical value: [(check, origin)]}. Keys:
    ("blk", chain, N, "hash" | "timestamp" | "transactions"), ("bh", chain, H, "number"),
    ("tx", chain, T, field), ("rc", chain, T, field), ("log", chain, H, I, field), ("logtx", chain, T, I, field),
    ("state", chain, H, contract, call, field) (the code at H is the call "eth_getCode")"""
    def __init__(self):
        self.d = {}

    def add(self, key, value, check, origin):
        if value is BAD or value is MISSING or value is ABSENT or value is NOTHERE:
            return
        self.d.setdefault(key, {}).setdefault(json.dumps(value), []).append((check, origin))

    def values(self, key):
        return [json.loads(v) for v in self.d.get(key, {})]

    def conflicts(self):
        out = []
        for key, vals in self.d.items():
            if len(vals) > 1:
                out.append((key, vals))
        # a transaction placed at a height whose block (as served) does not list it
        for key, vals in self.d.items():
            if key[0] == "tx" and key[3] == "blockNumber":
                for v, origins in vals.items():
                    lists = self.d.get(("blk", key[1], json.loads(v), "transactions"), {})
                    for lv, lorig in lists.items():
                        if key[2] not in json.loads(lv):
                            out.append((("placement", key[1], key[2], json.loads(v)),
                                        {f"tx placed at block {json.loads(v)}": origins, "block list without it": lorig}))
        # a log of transaction t at a position that a receipt of t (as served) does not list
        for key, vals in self.d.items():
            if key[0] == "log" and key[4] == "transactionHash":
                for v, origins in vals.items():
                    t = json.loads(v)
                    for lv, lorig in self.d.get(("rc", key[1], t, "log positions"), {}).items():
                        if [key[2], key[3]] not in json.loads(lv):
                            out.append((("logplace", key[1], t, key[2], key[3]),
                                        {f"log of {t} at ({key[2]}, {key[3]})": origins, "receipt that does not list it": lorig}))
        return out


def key_text(key):
    k = list(key)
    if k[0] == "blk":
        return f"chain {k[1]} block {k[2]} {k[3]}"
    if k[0] == "bh":
        return f"chain {k[1]} block hash {k[2]} number"
    if k[0] in ("tx", "rc"):
        return f"chain {k[1]} {'transaction' if k[0] == 'tx' else 'receipt of'} {k[2]} {k[3]}"
    if k[0] == "log":
        return f"chain {k[1]} log (block {k[2]}, logIndex {k[3]}) {k[4]}"
    if k[0] == "state":
        return f"chain {k[1]} state at block {k[2]} of contract {k[3]}: {k[4]} {k[5]}"
    if k[0] == "logtx":
        return f"chain {k[1]} log (transaction {k[2]}, logIndex {k[3]}) {k[4]}"
    if k[0] == "logplace":
        return f"chain {k[1]} log of transaction {k[2]} at (block {k[3]}, logIndex {k[4]}), which its receipt does not list"
    if k[0] == "placement":
        return f"chain {k[1]} transaction {k[2]} placed in block {k[3]}, which does not list it"
    return str(key)


def add_block(F, chk, chain, b, origin):
    n = b.get("number")
    if not known(n):
        return
    F.add(("blk", chain, n, "hash"), b.get("hash"), chk, origin)
    F.add(("bh", chain, b.get("hash"), "number"), n, chk, origin) if known(b.get("hash")) else None
    F.add(("blk", chain, n, "timestamp"), b.get("timestamp"), chk, origin)
    txs = b.get("transactions")
    if known(txs):
        F.add(("blk", chain, n, "transactions"), list(txs), chk, origin)
        for i, t in enumerate(txs):
            F.add(("tx", chain, t, "blockNumber"), n, chk, origin + " (transaction list)")
            F.add(("tx", chain, t, "transactionIndex"), i, chk, origin + " (transaction list)")
            if known(b.get("hash")):
                F.add(("tx", chain, t, "blockHash"), b["hash"], chk, origin + " (transaction list)")


def add_place(F, chk, chain, txh, o, origin):
    """the block a tx, receipt or log places transaction txh in (and the block's number and hash, whatever txh is)"""
    if known(txh):
        for f in ("blockNumber", "blockHash", "transactionIndex"):
            F.add(("tx", chain, txh, f), o.get(f), chk, origin)
    if known(o.get("blockNumber"), o.get("blockHash")):
        F.add(("blk", chain, o["blockNumber"], "hash"), o["blockHash"], chk, origin)
        F.add(("bh", chain, o["blockHash"], "number"), o["blockNumber"], chk, origin)


LOG_FACTS = ("address", "data", "blockNumber", "blockHash", "transactionHash", "removed", "transactionIndex")


def log_values(lg):
    """the enumerated values of a parsed log, each in its own format: the topics one by one, and their number"""
    vals = {f: lg.get(f) for f in LOG_FACTS}
    tp = lg.get("_topic", BAD)
    if tp is not BAD:
        vals["topic count"] = len(tp)
        for k, x in enumerate(tp):
            vals[f"topic{k}"] = x
    return vals


def add_log(F, chk, chain, lg, origin, of_tx=None):
    """a log's facts, by its position (block hash, logIndex) and by (its transaction, logIndex). of_tx: the transaction whose
    receipt holds it (its request names it: the log is in that transaction's block), else the log's own transactionHash"""
    t = of_tx if of_tx is not None else lg.get("transactionHash")
    add_place(F, chk, chain, t, lg, origin)
    vals = log_values(lg)
    if known(lg.get("blockHash"), lg.get("logIndex")):
        for f, v in vals.items():
            if f != "blockHash":
                F.add(("log", chain, lg["blockHash"], lg["logIndex"], f), v, chk, origin)
    if known(t, lg.get("logIndex")):
        for f, v in vals.items():
            F.add(("logtx", chain, t, lg["logIndex"], f), v, chk, origin)


def add_receipt_logs(F, chk, chain, txh, rc, logs, origin):
    """the logs of the receipt of txh: each log's facts, and the receipt's list of log positions (a log of txh that this
    list does not hold is a contradiction: Facts.conflicts)"""
    for lg in logs:
        add_log(F, chk, chain, lg, origin + " log", of_tx=txh)
    pos = []
    for lg in logs:
        bh = lg["blockHash"] if known(lg["blockHash"]) else rc.get("blockHash")
        if not known(bh, lg["logIndex"]):
            return
        pos.append([bh, lg["logIndex"]])
    F.add(("rc", chain, txh, "log positions"), sorted(pos), chk, origin)


class Check:
    """the findings of one check. Per source: items {name: (status, detail, supplementary)}, status ok | missing | defect | contra.
    Check level: contradictions (REJECT), defects and local gaps (not success)."""
    ORDER = {"ok": 0, "missing": 1, "defect": 2, "contra": 3}

    def __init__(self, cid, sources=()):
        self.cid, self.sources = cid, list(sources)
        self.items = {u: {} for u in self.sources}
        self.contra, self.defects, self.gaps, self.info = [], [], [], {}

    def contradiction(self, msg):
        if msg not in self.contra:
            self.contra.append(msg)

    def gap(self, msg):
        if msg not in self.gaps:
            self.gaps.append(msg)

    def item(self, url, name, status, detail="", supp=False):
        d = self.items.setdefault(url, {})
        prev = d.get(name)
        if prev is None or self.ORDER[status] > self.ORDER[prev[0]]:
            d[name] = (status, detail, supp)
        if status == "defect":
            self.defects.append(f"{url}: {name}: {detail}")
        if status == "contra":
            self.contradiction(f"{url}: {name}: {detail}")

    def rel(self, url, name, parts, detail, supp=False):
        """an item made of relations, each judged on its own values: parts = [(values, relation | None)]. A relation whose
        values are all readable and that fails is a contradiction, whatever the other values are (a defect elsewhere,
        even in the same answer, does not hide it). Otherwise: a defect if a value is BAD, missing if one is MISSING,
        else ok. A part with relation None only requires its values."""
        vals = [v for vs, _ in parts for v in vs]
        failed = [i for i, (vs, ok) in enumerate(parts) if ok is not None and all(known(v) for v in vs) and not ok()]
        if failed:
            try:
                why = detail() if callable(detail) else detail
            except Exception:
                why = f"relation {failed} does not hold"
            self.item(url, name, "contra", why, supp)
            if any(v is BAD for v in vals):
                self.defects.append(f"{url}: {name}: a field it needs is missing or not of its format")
        elif any(v is BAD or v is NOTHERE for v in vals):
            self.item(url, name, "defect", "a field it needs is missing or not of its format", supp)
        elif any(v is MISSING for v in vals):
            self.item(url, name, "missing", "not provided", supp)
        else:
            self.item(url, name, "ok", "", supp)

    def verdict(self):
        if self.contra:
            return "REJECT", "contradiction: " + self.contra[0] + (f" (and {len(self.contra) - 1} more)" if len(self.contra) > 1 else "")
        if self.defects:
            return "INCOMPLETE", "defective answer (not success): " + self.defects[0]
        if self.gaps:
            return "INCOMPLETE", self.gaps[0]
        full = [u for u in self.sources if all(s == "ok" for s, _, supp in self.items[u].values() if not supp)]
        if not full:
            return "INCOMPLETE", "no source provided every required item"
        if all(all(s == "ok" for s, _, _ in self.items[u].values()) for u in self.sources):
            return "PASS", f"every item established on every source ({len(self.sources)})"
        return "PASS_REDUCED", f"every required item established on {len(full)} of {len(self.sources)} source(s); not every item on every source"


def answer(d, key):
    """the outcome of one call: (value, None) | (MISSING, why) | (BAD, why)"""
    st = d.get(key)
    if st is None:
        return MISSING, "not requested"
    if st[0] == "invalid":
        return BAD, "invalid JSON-RPC answer: " + str(st[1])[:120]
    if st[0] != "ok":
        return MISSING, f"{st[0]}: {str(st[1])[:120]}"
    if st[1] is None:
        return MISSING, "result null (not provided)"
    return st[1], None


def parsed(chk, url, d, key, kind, use, m1_fields=()):
    """-> (fields | MISSING | BAD). A defective object (not an object, or a field missing / not of its format) is recorded"""
    v, why = answer(d, key)
    if v is MISSING:
        return MISSING
    if v is BAD:
        chk.defects.append(f"{url}: {key}: {why}")
        return BAD
    f = parse(kind, use, v, m1_fields)
    bad = defects(f)
    if bad:
        chk.defects.append(f"{url}: {key}: field(s) {', '.join(bad)} missing or not of their format")
    return f


def parse_logs(chk, url, raw_logs, where, use="log"):
    """each entry of a log list, parsed; a defective entry is recorded. Two entries of one answer at one position (block hash,
    logIndex) are a contradiction: a list of logs holds each log once"""
    out, seen = [], set()
    for i, lg in enumerate(raw_logs):
        f = parse("log", use, lg)
        bad = defects(f)
        if bad:
            chk.defects.append(f"{url}: {where}[{i}]: field(s) {', '.join(bad)} missing or not of their format")
        if known(f["blockHash"], f["logIndex"]):
            if (f["blockHash"], f["logIndex"]) in seen:
                chk.contradiction(f"{url}: {where}: two entries at one position (block {f['blockHash']}, logIndex {f['logIndex']})")
            seen.add((f["blockHash"], f["logIndex"]))
        out.append(f)
    return out


def answer_list(d, key):
    """answer() for a list query (eth_getLogs): result null is not a list, so it is a defect, not 'not provided'"""
    st = d.get(key)
    if st is not None and st[0] == "ok" and st[1] is None:
        return BAD, "result null for a list query"
    return answer(d, key)


def g(f, k):
    """a field of a parsed answer, or MISSING / BAD for the whole answer"""
    if f is MISSING or f is BAD:
        return f
    return f.get(k, ABSENT)


def abi_words(data_hex, types):
    """(words, None) when hex data is exactly these ABI words, else (None, why). types: a address, u uint256, u64, u8, b bytes32, bool"""
    if len(data_hex) != 2 + 64 * len(types):
        return None, f"{(len(data_hex) - 2) // 2} bytes, the ABI has {32 * len(types)}"
    words = ["0x" + data_hex[2 + 64 * i: 2 + 64 * (i + 1)] for i in range(len(types))]
    for i, (w, t) in enumerate(zip(words, types)):
        if not word_ok(w, t):
            return None, f"word {i} is not of ABI type {t}"
    return words, None


def word_ok(w, t):
    """one 32-byte ABI word of type t (a address, u uint256, u64, u8, b bytes32, bool)"""
    return {"a": w[2:26] == "0" * 24, "u64": w[2:50] == "0" * 48, "u8": w[2:64] == "0" * 62,
            "bool": w[2:65] == "0" * 63 and w[65] in "01"}.get(t, True)


def abi_violations(lg, topic_types, data_types):
    """the departures from an event's ABI layout that the readable parts of a log establish, each part on its own: the
    number of topics (when the list can be read), each readable topic's type, the data length and each data word's type
    (when the data can be read). An unreadable part establishes nothing"""
    out = []
    tp = lg.get("_topic", BAD)
    if tp is not BAD:
        if len(tp) != 1 + len(topic_types):
            out.append(f"{len(tp)} topics, the ABI has {1 + len(topic_types)}")
        for i, ty in enumerate(topic_types):
            x = tp[i + 1] if i + 1 < len(tp) else NOTHERE
            if known(x) and not word_ok(x, ty):
                out.append(f"topic {i + 1} is not of ABI type {ty}")
    d = lg["data"]
    if known(d):
        if len(d) != 2 + 64 * len(data_types):
            out.append(f"data {(len(d) - 2) // 2} bytes, the ABI has {32 * len(data_types)}")
        else:
            out += [f"data word {i} is not of ABI type {ty}" for i, ty in enumerate(data_types)
                    if not word_ok("0x" + d[2 + 64 * i: 2 + 64 * (i + 1)], ty)]
    return out


def event_values(lg, topic_types, data_types):
    """(topics, data words) of a log as an event of this layout, each value on its own: a word, BAD or NOTHERE"""
    return [topic(lg, k) for k in range(1 + len(topic_types))], [data_word(lg, k) for k in range(len(data_types))]


ANCHORED_TYPES = (("b", "b", "a"), ("u",))
ZK_TYPES = (("b", "b", "b"), ("b", "b", "b", "a", "u"))
as_addr = lambda w: "0x" + w[26:]
as_int = lambda w: int(w, 16)
A_ = lambda w: as_addr(w) if known(w) else w  # a word read on its own: its value, or BAD / NOTHERE as it is
I_ = lambda w: as_int(w) if known(w) else w


def ne(a, b):
    """two readable values that differ (a relation judged only on what can be read)"""
    return known(a) and known(b) and a != b


# ------------------------------------------------------------------ transport
class Rpc:
    """a live JSON-RPC source (read methods only); M3's envelope rules (m3.decode_body) and retry rule (HTTP 429, -32005).
    Every call is logged once with its outcome, as in M3 recordings."""
    def __init__(self, url, timeout=20, retries=5):
        self.url, self.timeout, self.retries, self.n, self.log = url, timeout, retries, 0, []

    def call(self, method, params):
        if method not in READ_METHODS:
            raise m3.RpcInvalid(f"method {method} is not a read method")
        delay, retried = 1.0, []

        def rec(outcome, value):
            out = {outcome: value}
            if retried:
                out["retried"] = list(retried)
            self.log.append([method, copy.deepcopy(params), out])
        for attempt in range(1, self.retries + 1):
            self.n += 1
            body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}).encode()
            req = urllib.request.Request(self.url, data=body, method="POST", headers={
                "Content-Type": "application/json", "User-Agent": VERSION, "Accept-Encoding": "identity"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read()
                    enc = r.headers.get("Content-Encoding", "").lower().strip()
                    if enc == "gzip":
                        raw = gzip.decompress(raw)
                    elif enc == "br":
                        raw = m1.brotli_stored_decode(raw)
                    elif enc not in ("", "identity"):
                        raise m3.RpcUnavailable(f"unsupported Content-Encoding {enc}")
                result = m3.decode_body(raw, self.n)
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < self.retries:
                    retried.append(f"HTTP {e.code}"); time.sleep(delay); delay *= 2; continue
                rec("unavailable", f"HTTP {e.code}")
                raise m3.RpcUnavailable(f"HTTP {e.code}")
            except m3.RpcInvalid as e:
                rec("invalid", str(e)); raise
            except m3.RpcUnavailable as e:
                if m3._retryable(e) and attempt < self.retries:
                    retried.append(str(e)); time.sleep(delay); delay *= 2; continue
                rec("unavailable", str(e)); raise
            except Exception as e:
                msg = type(e).__name__ + ": " + str(e)[:200]
                rec("unavailable", msg)
                raise m3.RpcUnavailable(msg)
            rec("ok", result)
            return copy.deepcopy(result)
        raise m3.RpcUnavailable("retries exhausted")


class ReplaySource:
    """answers from a recording: the same method and params, or 'not recorded' (unavailable). Logs what it answered."""
    def __init__(self, calls):
        self.table = {(m, json.dumps(p, sort_keys=True)): o for m, p, o in calls}
        self.log = []

    def call(self, method, params):
        o = self.table.get((method, json.dumps(params, sort_keys=True)), {"unavailable": "not recorded"})
        self.log.append([method, copy.deepcopy(params), copy.deepcopy(o)])
        st = next(k for k in o if k in ("ok", "unavailable", "invalid"))
        if st == "ok":
            return copy.deepcopy(o["ok"])
        raise (m3.RpcInvalid if st == "invalid" else m3.RpcUnavailable)(o[st])


one = m3._one


def parse_recording(raw):
    """-> ({"fast": [(url, calls)], "deep": [...], "settlement": [...]}, mode). Accepted: this program's recording (and 0.x's,
    the same format), an M4-1 recording, an M3 recording (an array: the fast section)."""
    rec = parse_json(raw, "responses file")
    if isinstance(rec, list):
        return {"fast": m3.parse_recording(rec), "deep": [], "settlement": []}, "live"
    if not isinstance(rec, dict) or rec.get("type") not in (RECORDING_TYPE, RECORDING_TYPE_V1):
        raise InputError(f"responses file: type {RECORDING_TYPE} is required")
    if rec["type"] == RECORDING_TYPE_V1:
        if set(rec) != {"type", "fast", "deep", "settlement"}:
            raise InputError("responses file: exactly the keys type, fast, deep, settlement are required")
        mode = "live"
    else:
        if set(rec) != {"type", "execution_mode", "replayed_from_sha256", "fast", "deep", "settlement"}:
            raise InputError("responses file: exactly the keys type, execution_mode, replayed_from_sha256, fast, deep, settlement are required")
        mode = rec["execution_mode"]
        if mode not in ("live", "replay") or (mode == "live") != (rec["replayed_from_sha256"] is None) or \
                not (rec["replayed_from_sha256"] is None or _hex32(rec["replayed_from_sha256"])):
            raise InputError("responses file: execution_mode live with replayed_from_sha256 null, or replay with a SHA-256, is required")
    return {k: (m3.parse_recording(rec[k]) if rec[k] != [] else []) for k in ("fast", "deep", "settlement")}, mode


# ------------------------------------------------------------------ BATCH_RECOMPUTE
def roots_of(inp):
    """(M3 local checks, batch root hex | None, segment root hex | None (one segment only), detail)"""
    checks, root, detail = m3.recompute(inp["desc"], inp["segments"])
    seg = detail["segments"][0]["segment_root"] if root is not None and len(detail["segments"]) == 1 else None
    return checks, (root.hex() if root is not None else None), seg, detail


def check_recompute(inp, roots):
    checks, root, seg, detail = roots
    local = list(checks)
    if inp["expected"] is not None and root is not None:
        local += m3.check_expected_local(inp["expected"], inp["desc"], detail)
    c = Check("BATCH_RECOMPUTE")
    for x in local:
        if x["result"] != "PASS":
            c.contradiction(f"{x['name']}: expected {x['expected']}, observed {x['observed']}")
    if root is None and not c.contra:
        c.contradiction("the batch file is not a valid MerklePress blake3_v1 batch")
    c.info = {"batch_root": root, "segment_roots": [s["segment_root"] for s in detail["segments"]],
              "record_count": sum(s["record_count"] for s in detail["segments"]), "leaves": [s["leaves"] for s in detail["segments"]],
              "published_expectation": inp["expected_note"], "items": local}
    return c


def expected_journal(pol, seg_root, batch_root):
    jp = pol["receipt"]["journal_policy"]
    j = bytearray(109)
    j[0:4] = b"MGJ0"
    j[4:6] = (1).to_bytes(2, "little")
    j[6] = 1
    j[7:9] = (1).to_bytes(2, "little")
    j[9], j[10], j[11], j[12] = jp["hash_world_code"], jp["lane_code"], jp["record_version"], 0
    j[13:45] = bytes.fromhex(seg_root)
    j[45:77] = bytes.fromhex(batch_root)
    j[77:109] = bytes.fromhex(pol["receipt"]["verifier_program_hash"])
    return bytes(j)


# ------------------------------------------------------------------ FAST_ANCHOR: M3's verdict, plus contradictions in the same answers
def fast_m4(inp, roots, fetched, F):
    """the M4 relations on the answers M3 received (only contradictions count; M3 decides everything else). Each relation is
    judged on the values it compares, each in its own format: a malformed field elsewhere, even in the same answer or the
    same log, does not hide it (guide 3.4)"""
    a = inp["desc"]["anchor"]
    chain, N, T, A = a["chain_id"], a["block_number"], a["tx_hash"], a["contract"]
    c = Check("FAST_ANCHOR", [u for u, _ in fetched])
    topic0 = sig_topic(ANCHORED_SIG)
    exp = inp["expected"]["anchor"] if inp["expected"] is not None else None
    _, rroot, _, _ = roots
    root_refs = [(n, v) for n, v in (("the recomputed batch root", "0x" + rroot if rroot else None),
                                     ("the published batch root", "0x" + inp["expected"]["batch_root"] if exp is not None else None)) if v]
    sel = "0x" + m3.ANCHOR_SELECTOR
    roots_seen = set()
    # the anchor's Anchored log in a list: T's, A's, Anchored; and at the published position (when there is a record)
    of_anchor = [(field("transactionHash"), T), (field("address"), A), (topic_of(0), topic0)]
    at_record = [(field("blockHash"), exp["block_hash"]), (field("logIndex"), exp["log_index"])] if exp is not None else []
    for url, d in fetched:
        o = f"FAST {url}"

        def contra(msg, url=url):
            c.contradiction(f"{url}: {msg}")

        def holds_anchor_log(lst, what):
            """a receipt of T, or eth_getLogs of A at N, holds exactly one Anchored log of T (M3's rule), the published one at
            its position. Judged on the values that can be read, also when M3 sets the answer aside (guide 3.4)"""
            maybe, _ = candidates(lst, of_anchor + at_record)
            _, sure = candidates(lst, of_anchor)
            if not maybe:
                contra(f"{what} does not hold the anchor's Anchored log" + (" at its published position" if exp is not None else ""))
            if len(sure) > 1:
                contra(f"{what} holds {len(sure)} Anchored logs of the anchor transaction, not one")
        cid, _ = answer(d, "chain_id")
        if cid not in (MISSING, BAD) and p_qty(cid) not in (BAD, chain):
            contra(f"eth_chainId {p_qty(cid)} is not the anchor chain {chain}")
        b = parsed(c, url, d, "block", "block", "block_ts")
        if isinstance(b, dict):
            if known(b["number"]) and b["number"] != N:
                contra(f"the block answer for height {N} states number {b['number']}")
            add_block(F, "FAST_ANCHOR", chain, dict(b, number=N), o + " block")
        fz = parsed(c, url, d, "finalized", "block", "finalized")
        if isinstance(fz, dict):
            add_block(F, "FAST_ANCHOR", chain, fz, o + " finalized block")
        tx = parsed(c, url, d, "tx", "tx", "tx")
        if isinstance(tx, dict):
            if known(tx["hash"]) and tx["hash"] != T:
                contra(f"the transaction answer for {T} states hash {tx['hash']}")
            if known(tx["to"]) and tx["to"] != A:
                contra(f"the anchor transaction is sent to {tx['to']}, not the anchor contract {A}")
            if known(tx["chainId"]) and tx["chainId"] != chain:
                contra(f"the anchor transaction states chainId {tx['chainId']}, not {chain}")
            x = tx["input"]
            if known(x):  # anchor(bytes32 root, bytes32 meta): its root and meta, each against the reference values
                if len(x) != 2 + 8 + 128 or x[:10] != sel:
                    contra("the anchor transaction's input is not anchor(bytes32 root, bytes32 meta)")
                else:
                    r, m = "0x" + x[10:74], "0x" + x[74:138]
                    for n, v in root_refs:
                        if r != v:
                            contra(f"the anchor calldata's root {r} is not {n} {v}")
                    if exp is not None and m != exp["meta"]:
                        contra(f"the anchor calldata's meta {m} is not the published meta {exp['meta']}")
            add_place(F, "FAST_ANCHOR", chain, T, tx, o + " transaction")
            for f in ("from", "to", "input", "chainId", "value"):
                F.add(("tx", chain, T, f), tx[f], "FAST_ANCHOR", o + " transaction")
        logs = []  # (where, parsed log, of T by its request)
        rc = parsed(c, url, d, "receipt", "receipt", "receipt")
        if isinstance(rc, dict):
            if known(rc["transactionHash"]) and rc["transactionHash"] != T:
                contra(f"the receipt answer for {T} states transactionHash {rc['transactionHash']}")
            if known(rc["status"]) and rc["status"] != 1:
                contra(f"the anchor transaction's receipt has status {rc['status']}")
            add_place(F, "FAST_ANCHOR", chain, T, rc, o + " receipt")
            for f in ("from", "to"):
                F.add(("tx", chain, T, f), rc[f], "FAST_ANCHOR", o + " receipt")
            F.add(("rc", chain, T, "status"), rc["status"], "FAST_ANCHOR", o + " receipt")
            if known(rc["logs"]):
                rl = parse_logs(c, url, rc["logs"], "receipt.logs")
                add_receipt_logs(F, "FAST_ANCHOR", chain, T, rc, rl, o + " receipt")
                for lg in rl:
                    if known(lg["transactionHash"]) and lg["transactionHash"] != T:
                        contra(f"a log of the anchor receipt names transaction {lg['transactionHash']}")
                    logs.append(("receipt", lg, True))
                holds_anchor_log(rl, "the anchor receipt")
        gl, _ = answer(d, "logs")
        if isinstance(gl, list):
            ents = parse_logs(c, url, gl, "eth_getLogs")
            for lg in ents:
                if known(lg["address"]) and lg["address"] != A:
                    contra(f"eth_getLogs for {A} returned a log of {lg['address']}")
                if known(lg["blockNumber"]) and lg["blockNumber"] != N:
                    contra(f"eth_getLogs for block {N} returned a log of block {lg['blockNumber']}")
                logs.append(("eth_getLogs", lg, False))
            holds_anchor_log(ents, f"eth_getLogs for {A} in block {N}")
        for where, lg, of_req in logs:
            if where == "eth_getLogs":
                add_log(F, "FAST_ANCHOR", chain, lg, f"{o} {where}")
            addr, t0 = lg["address"], topic(lg, 0)
            of_A = known(addr) and addr == A
            if of_A and differs(t0, topic0):  # another topic0, or a readable topic list without any
                contra(f"{where}: a log of the anchor contract that is not Anchored ("
                       + ("no topic" if t0 is NOTHERE else f"topic0 {t0}") + "; it emits only Anchored)")
                continue
            ts = data_word(lg, 0)
            if of_A:
                # the anchor contract emits only Anchored: its contract identifies the log, so its layout is judged part by
                # part (3.1) whether or not its topic0 can be read; topic0 only identifies values for the facts below
                for why in abi_violations(lg, *ANCHORED_TYPES):
                    contra(f"{where}: an Anchored log not of the Anchored ABI ({why})")
            if of_A and known(t0):
                if known(lg["blockNumber"], ts):
                    F.add(("blk", chain, lg["blockNumber"], "timestamp"), as_int(ts), "FAST_ANCHOR", f"{o} {where} Anchored ts")
            # the anchor's Anchored log: a log of T (in T's receipt, or naming T), with the Anchored topic0, of A (or at the
            # published position). Each of its values is compared on its own
            of_T = of_req or (known(lg["transactionHash"]) and lg["transactionHash"] == T)
            at_pub = exp is not None and known(lg["logIndex"]) and lg["logIndex"] == exp["log_index"]
            if not (of_T and known(t0) and t0 == topic0 and (of_A or at_pub)):
                continue
            w0 = f"{where}: the anchor's Anchored log"
            if not of_A:  # identified at the published position, its contract unreadable: its layout all the same
                for why in abi_violations(lg, *ANCHORED_TYPES):
                    contra(f"{w0} is not of the Anchored ABI ({why})")
            r, m, who = topic(lg, 1), topic(lg, 2), topic(lg, 3)
            if known(r):
                roots_seen.add(r)
                for n, v in root_refs:
                    if r != v:
                        contra(f"{w0}: root {r} is not {n} {v}")
            if known(m) and exp is not None and m != exp["meta"]:
                contra(f"{w0}: meta {m} is not the published meta {exp['meta']}")
            if known(who):
                if who[2:26] != "0" * 24:
                    contra(f"{w0}: who {who} is not an address word (ABI)")
                else:
                    F.add(("tx", chain, T, "from"), as_addr(who), "FAST_ANCHOR", f"{o} {where} Anchored who")
                    if exp is not None and as_addr(who) != exp["sender"]:
                        contra(f"{w0}: who {as_addr(who)} is not the published sender {exp['sender']}")
            if known(ts):
                F.add(("blk", chain, N, "timestamp"), as_int(ts), "FAST_ANCHOR", f"{o} {where} Anchored ts (block {N})")
                if exp is not None and as_int(ts) != exp["event_ts"]:
                    contra(f"{w0}: ts {as_int(ts)} is not the published event_ts {exp['event_ts']}")
            if exp is not None and known(lg["logIndex"]) and lg["logIndex"] != exp["log_index"]:
                contra(f"{w0}: logIndex {lg['logIndex']} is not the published log_index {exp['log_index']}")
            if known(lg["blockNumber"]) and lg["blockNumber"] != N:
                contra(f"{w0}: it is in block {lg['blockNumber']}, not the anchor block {N}")
            if known(lg["removed"]) and lg["removed"]:
                contra(f"{w0} is reported removed")
    c.info["anchored_roots"] = sorted(roots_seen)
    return c


def check_fast(inp, roots, make_source, urls, F):
    """M3 decides FAST_ANCHOR from its answers, unmodified; the same answers are also read for M4 contradictions"""
    prep = {"desc": inp["desc"], "files": inp["segments"], "exp": inp["expected"], "rpcs": list(urls)}
    r, recording = m3.fetch_and_evaluate(prep, make_source)
    fetched = [(s["rpc"], m3.fetch_anchor(ReplaySource(s["calls"]), inp["desc"]["anchor"])) for s in recording]
    c = fast_m4(inp, roots, fetched, F)
    c.info.update(m3_verdict=r["verdict"], m3_reason=r["reason"], m3_result=r)
    return c, recording


# ------------------------------------------------------------------ RECEIPT (re-verifier provenance and run)
REVERIFY_TIMEOUT = 300
REVERIFY_REJECT = ("receipt.verify(image_id) failed:", "journal bytes mismatch", "journal length mismatch", "fake receipt refused")
BUILD_RECORD_TYPE = "fidomota.m4.reverifier_build.v4"
BUILD_RECORD = "reverifier_build.json"
BUILD_BINARY = "reverifier"
MAX_BINARY_BYTES = 512 * 1024 * 1024
_OPEN_NB = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0)


def _private(st):
    return st.st_uid == os.geteuid() and not (st.st_mode & 0o022)


def provenance(build_dir, pol):
    """-> (fd of the verified binary | None, info). The binary runs only if this program built it from the pinned source
    (build-reverifier), it is unchanged since (same file: device, inode, ctime; same SHA-256) and only this user can write
    the directory, the record and the binary. The descriptor that was hashed is the one executed."""
    rv = pol["receipt"]["reverifier"]
    # read_files: the build files it read, by role, with the SHA-256 of the bytes read, whether or not the provenance is then
    # established (guide 10.2, 10.3); _read: the same files as input inventory entries
    info = {"status": "NOT_ESTABLISHED", "read_files": {}, "_read": []}

    def was_read(entry):
        info["_read"].append(entry)
        info["read_files"][entry["role"]] = entry["sha256"]

    def no(why):
        info["reason"] = why
        return None, info
    if not build_dir:
        return no("no --reverifier-build directory was given")
    if not os.path.isdir("/proc/self/fd"):
        return no("this platform has no /proc/self/fd: the file checked cannot be the file executed")
    try:
        dfd = os.open(build_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        return no(f"the build directory cannot be opened ({e.strerror}; a symbolic link is not accepted)")
    try:
        if not _private(os.fstat(dfd)):
            return no("the build directory is not owned by this user, or others can write it")
        try:
            rfd = os.open(BUILD_RECORD, _OPEN_NB, dir_fd=dfd)
        except OSError as e:
            return no(f"no build record ({e.strerror}): build the re-verifier with build-reverifier")
        try:
            rst = os.fstat(rfd)
            if not stat.S_ISREG(rst.st_mode) or not _private(rst) or rst.st_size > 1 << 20:
                return no("the build record is not a regular file that only this user can write")
            rec_raw = os.read(rfd, (1 << 20) + 1)
        finally:
            os.close(rfd)
        was_read(inventory("re-verifier build record", os.path.join(build_dir, BUILD_RECORD), rec_raw))
        info["build_record_sha256"] = sha(rec_raw)
        try:
            rec = parse_json(rec_raw, "build record")
            fid = rec.get("file_identity") if isinstance(rec, dict) else None
            ok = isinstance(rec, dict) and rec.get("type") == BUILD_RECORD_TYPE and _hex32(rec.get("binary_sha256")) \
                and _pos(rec.get("binary_bytes")) and isinstance(fid, dict) \
                and all(_nonneg(fid.get(k)) for k in ("st_dev", "st_ino", "st_ctime_ns")) and rec.get("configuration_files_found") == []
        except InputError:
            ok = False
        if not ok:
            return no(f"the build record is not a record of type {BUILD_RECORD_TYPE} with no configuration file found: build again")
        if rec.get("source_files") != rv["source_files"] or rec.get("binary_name") != rv["binary_name"]:
            return no("the build record names other source files or another binary than the trust policy pins")
        info.update(built=rec.get("finished"), toolchain=rec.get("toolchain"),
                    builder=rec.get("builder"), source_files=rec["source_files"])
        try:
            fd = os.open(BUILD_BINARY, _OPEN_NB, dir_fd=dfd)
        except OSError as e:
            return no(f"the binary cannot be opened ({e.strerror}; a symbolic link is not accepted)")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o222:
                raise ValueError("not a regular file of this user without write permission")
            if [st.st_dev, st.st_ino, st.st_ctime_ns] != [fid["st_dev"], fid["st_ino"], fid["st_ctime_ns"]]:
                raise ValueError("not the file the build wrote (device, inode or ctime differ)")
            if st.st_size != rec["binary_bytes"] or st.st_size > MAX_BINARY_BYTES:
                raise ValueError("its size differs from the build record")
            h, n = hashlib.sha256(), 0
            while True:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                n += len(chunk)
            bp = os.path.realpath(os.path.join(build_dir, BUILD_BINARY))
            was_read({"role": "re-verifier binary", "file": bp, "sha256": h.hexdigest(), "bytes": n})
            if h.hexdigest() != rec["binary_sha256"]:
                raise ValueError("its SHA-256 differs from the build record")
        except (OSError, ValueError) as e:
            os.close(fd)
            return no(f"binary: {e}")
        info.update(status="ESTABLISHED", binary_sha256=rec["binary_sha256"])
        return fd, info
    finally:
        os.close(dfd)


def check_receipt(inp, roots, build_dir):
    pol = inp["policy"]
    rp = pol["receipt"]
    c = Check("RECEIPT")
    _, batch_root, seg_root, _ = roots
    rb = inp["files"]["receipt"]
    info = c.info = {"receipt_file_sha256": sha(rb), "receipt_file_bytes": len(rb),
                     "execution": {"identity_established": False, "started": False, "completed": False, "attributed": False}}
    fd, prov = provenance(build_dir, pol)
    inp["file_list"] += prov.pop("_read")
    info["provenance"] = prov
    info["execution"]["identity_established"] = fd is not None
    try:
        if batch_root is None or seg_root is None:
            c.gap("no expected journal: no recomputed root, or a batch of more than one segment (the journal holds one segment root)")
            return c
        j = expected_journal(pol, seg_root, batch_root)
        info.update(expected_journal_hex=j.hex(), image_id=rp["guest_image_id"])
        if fd is None:
            c.gap("re-verifier not run: provenance not established (" + prov["reason"] + ")")
            return c
        try:
            p = subprocess.run([f"/proc/self/fd/{fd}", inp["paths"]["receipt"], rp["guest_image_id"], j.hex()], pass_fds=(fd,),
                               capture_output=True, encoding="utf-8", errors="replace", timeout=REVERIFY_TIMEOUT,
                               env={"PATH": "/usr/bin:/bin"}, cwd=tempfile.gettempdir())
        except subprocess.TimeoutExpired:
            info["execution"]["started"] = True
            c.gap(f"the re-verifier did not finish within {REVERIFY_TIMEOUT} s")
            return c
        except OSError as e:
            c.gap(f"the re-verifier did not start: {e}")
            return c
    finally:
        if fd is not None:
            os.close(fd)
    info["execution"]["started"] = True
    info["execution"]["completed"] = p.returncode >= 0
    info["reverifier_sha256"] = prov["binary_sha256"]
    info["reverifier_exit"] = p.returncode
    info["reverifier_stdout"] = p.stdout.splitlines()[:40]
    lines = p.stdout.splitlines()
    kv = {}
    for ln in lines[1:]:
        k, sep, v = ln.partition("=")
        if not sep or k in kv:
            kv = None
            break
        kv[k] = v
    first = lines[0] if lines else None
    if p.returncode == 1 and first == "RECEIPT_VERIFY_FAIL" and kv and "reason" in kv:
        if kv["reason"].startswith(REVERIFY_REJECT):
            c.contradiction(f"the receipt does not verify: {kv['reason']}")
        else:
            c.gap(f"no verification result: {kv['reason']}")
        return c
    if not (p.returncode == 0 and first == "RECEIPT_VERIFY_OK" and kv):
        c.gap(f"abnormal re-verifier exit or output (exit {p.returncode}, first line {first!r}): no verification result")
        return c
    bind = [("receipt_file_sha256", sha(rb)), ("image_id_words_hex", rp["guest_image_id"]), ("journal_hex", j.hex()),
            ("crate risc0-zkvm", rp["reverifier"]["risc0_zkvm"])]
    bad = [f"{k}={kv.get(k)!r} (expected {want!r})" for k, want in bind if kv.get(k) != want]
    if bad:
        c.gap("the re-verifier's report is not attributable to these inputs: " + "; ".join(bad))
        return c
    info["execution"]["attributed"] = True
    info["receipt_journal_hex"] = kv["journal_hex"]
    info["receipt_inner_kind"] = kv.get("receipt_inner_kind")
    c.info["established"] = True
    return c


def receipt_verdict(c):
    if c.contra:
        return "REJECT", "contradiction: " + c.contra[0]
    if c.gaps:
        return "INCOMPLETE", c.gaps[0]
    return "PASS", "the receipt verifies for the trust-policy image ID and its journal is the journal built here"


# ------------------------------------------------------------------ DEEP_ANCHOR
def independent_values(inp, roots, jh):
    pol = inp["policy"]
    _, batch_root, _, _ = roots
    pre = {k: v for k, v in inp["payload"].items() if k not in ("payload_hash", "output_path")}
    rb = inp["files"].get("receipt")
    return {"payload_hash": "0x" + sha(canonical_json(pre)),
            "batch_root": "0x" + batch_root if batch_root else None,
            "receipt_hash": "0x" + sha(rb) if rb is not None else None,
            "journal_hash": "0x" + jh if jh else None,
            "guest_image_id": "0x" + pol["receipt"]["guest_image_id"],
            "verifier_program_hash": "0x" + pol["receipt"]["verifier_program_hash"]}


def _h32(v):
    if not isinstance(v, str):
        return None
    x = v.lower()
    x = x[2:] if x.startswith("0x") else x
    return "0x" + x if _HEX32.fullmatch(x) else None


def payload_checks(inp, roots, vals):
    """the payload file against the independent values (local; a difference is a contradiction)"""
    pl, jp = inp["payload"], inp["policy"]["receipt"]["journal_policy"]
    _, _, seg_root, _ = roots
    c = pl.get("commitments") if isinstance(pl.get("commitments"), dict) else {}
    pi = pl.get("public_inputs") if isinstance(pl.get("public_inputs"), dict) else {}
    ra = pl.get("root_anchor") if isinstance(pl.get("root_anchor"), dict) else {}
    br = vals["batch_root"]
    pairs = [("payload.payload_hash (as written) = recomputed", _h32(pl.get("payload_hash")), vals["payload_hash"]),
             ("payload.batch_slug = batch descriptor", pl.get("batch_slug"), inp["desc"]["batch_slug"] if inp["desc"] else None),
             ("payload.commitments.receipt_hash", _h32(c.get("receipt_hash")), vals["receipt_hash"]),
             ("payload.commitments.journal_hash", _h32(c.get("journal_hash")), vals["journal_hash"]),
             ("payload.commitments.guest_image_id", _h32(c.get("guest_image_id")), vals["guest_image_id"]),
             ("payload.commitments.verifier_program_hash", _h32(c.get("verifier_program_hash")), vals["verifier_program_hash"]),
             ("payload.commitments.batch_root", _h32(c.get("batch_root")), br),
             ("payload.commitments.segment_root", _h32(c.get("segment_root")), "0x" + seg_root if seg_root else None),
             ("payload.public_inputs.batch_root", _h32(pi.get("batch_root")), br),
             ("payload.public_inputs.hash_world", pi.get("hash_world"), jp["hash_world"]),
             ("payload.public_inputs.lane", pi.get("lane"), jp["lane"]),
             ("payload.public_inputs.record_version", pi.get("record_version"), jp["record_version"]),
             ("payload.root_anchor.batch_root", _h32(ra.get("batch_root")), br)]
    return [(n, got, want) for n, got, want in pairs]


def fetch_deep(src, da, contract):
    bn = hex(da["block_number"])
    plan = [("chain_id", "eth_chainId", []), ("code", "eth_getCode", [contract, bn]), ("block", "eth_getBlockByNumber", [bn, False]),
            ("tx", "eth_getTransactionByHash", [da["tx_hash"]]), ("receipt", "eth_getTransactionReceipt", [da["tx_hash"]]),
            ("logs", "eth_getLogs", [{"fromBlock": bn, "toBlock": bn, "address": contract, "topics": [sig_topic(EV_SIG)]}]),
            ("finalized", "eth_getBlockByNumber", ["finalized", False])]
    return {k: one(src, m, p) for k, m, p in plan}


def zk_event(c, url, lg, where, S):
    """the ZkReceiptAnchored values of a log, each read on its own: -> (ev, complete, violations). ev: {commitment: word | BAD
    | NOTHERE, "anchorer", "ts"}. Layout departures that the readable parts establish, and a readable anchorer other than S,
    are contradictions (recorded); complete when every value is read and the layout is the ABI's"""
    bad = abi_violations(lg, *ZK_TYPES)
    for why in bad:
        c.contradiction(f"{url}: {where}: a ZkReceiptAnchored log not of its ABI ({why})")
    t, dw = event_values(lg, *ZK_TYPES)
    ev = dict(zip(COMMIT_KEYS, [t[1], t[2], t[3], dw[0], dw[1], dw[2]]))
    ev["anchorer"] = as_addr(dw[3]) if known(dw[3]) and word_ok(dw[3], "a") else (BAD if known(dw[3]) else dw[3])
    ev["ts"] = as_int(dw[4]) if known(dw[4]) else dw[4]
    if known(ev["anchorer"]) and ev["anchorer"] != S:
        c.contradiction(f"{url}: {where}: anchorer {ev['anchorer']} is not the trust-policy sender {S}")
    return ev, not bad and all(known(v) for v in ev.values()), bad


def event_copy_status(lg, ev, complete, violations, S):
    """(status, detail) of one copy of the ZkReceiptAnchored event of T: removed = false must be reported (guide 2.4)"""
    if known(lg["removed"]) and lg["removed"]:
        return "contra", "the event log is reported removed"
    if violations:
        return "contra", "the event log is not of the event's ABI (" + "; ".join(violations) + ")"
    if known(ev["anchorer"]) and ev["anchorer"] != S:
        return "contra", f"anchorer {ev['anchorer']} is not the trust-policy sender"
    if not complete:
        return "defect", "a value of the event log is not readable"
    if lg["removed"] is ABSENT:
        return "defect", "the event log does not report removed (removed = false is required evidence)"
    if defects(lg):
        return "defect", "a field of the event log is missing or not of its format"
    return "ok", ""


def check_deep(inp, roots, jh, fetched, F):
    pol, da = inp["policy"]["deep"], inp["target"]["deep_anchor"]
    C, A, S, T, N, H = pol["chain_id"], pol["contract"], pol["sender"], da["tx_hash"], da["block_number"], da["block_hash"]
    c = Check("DEEP_ANCHOR", [u for u, _ in fetched])
    vals = independent_values(inp, roots, jh)
    missing_vals = [k for k, v in vals.items() if v is None]
    if missing_vals:
        c.gap("independent value(s) not available: " + ", ".join(missing_vals))
    for name, got, want in payload_checks(inp, roots, vals):
        if want is None:
            c.gap(f"{name}: independent value not available")
        elif got != want:
            c.contradiction(f"{name}: {got!r}, expected {want!r}")
    topic0 = sig_topic(EV_SIG)
    sel = selector(FN_SIG)
    events = []
    for url, d in fetched:
        o = f"DEEP {url}"
        v, why = answer(d, "chain_id")
        cid = BAD if v is BAD else (MISSING if v is MISSING else p_qty(v))
        c.rel(url, "chain id = trust policy", [([cid], lambda: cid == C)], lambda: f"eth_chainId {cid}, expected {C}")
        v, why = answer(d, "code")
        code = BAD if v is BAD else (MISSING if v is MISSING else p_data(v))
        c.rel(url, "contract code SHA-256 = trust policy", [([code], lambda: sha(bytes.fromhex(code[2:])) == pol["contract_code_sha256"])],
              lambda: f"code SHA-256 {sha(bytes.fromhex(code[2:]))}, expected {pol['contract_code_sha256']}")
        b = parsed(c, url, d, "block", "block", "block_ts")
        if isinstance(b, dict):
            add_block(F, "DEEP_ANCHOR", C, dict(b, number=N), o + f" block {N}")
        bn, bh, btx, bts = (g(b, k) for k in ("number", "hash", "transactions", "timestamp"))
        c.rel(url, "locator block: number N, hash H, lists T, timestamp",
              [([bn], lambda: bn == N), ([bh], lambda: bh == H), ([btx], lambda: T in btx), ([bts], None)],
              lambda: f"block answer number {bn}, hash {bh}, lists T: {T in btx if known(btx) else 'not readable'}")
        tx = parsed(c, url, d, "tx", "tx", "tx")
        args = None
        if isinstance(tx, dict):
            add_place(F, "DEEP_ANCHOR", C, T, tx, o + " transaction")
            for f in ("from", "to", "input", "chainId", "value"):
                F.add(("tx", C, T, f), tx[f], "DEEP_ANCHOR", o + " transaction")
            if known(tx["input"]) and len(tx["input"]) == 2 + 8 + 6 * 64 and tx["input"][:10] == sel:
                args = dict(zip(COMMIT_KEYS, ["0x" + tx["input"][10 + 64 * i: 10 + 64 * (i + 1)] for i in range(6)]))
        th, tbn, tbh, tto, tfrom, tin = (g(tx, k) for k in ("hash", "blockNumber", "blockHash", "to", "from", "input"))
        c.rel(url, "transaction: hash T, block N/H, to A, from S, anchorZkReceipt(6 x bytes32)",
              [([th], lambda: th == T), ([tbn], lambda: tbn == N), ([tbh], lambda: tbh == H), ([tto], lambda: tto == A),
               ([tfrom], lambda: tfrom == S), ([tin], lambda: args is not None)],
              lambda: f"hash {th}, block {tbn}/{tbh}, to {tto}, from {tfrom}, "
                      f"calldata {'anchorZkReceipt' if args else 'not anchorZkReceipt(6 x bytes32)'}")
        for f, want in (("chainId", C), ("value", 0)):
            v = g(tx, f)
            if known(v) and v != want:
                c.item(url, f"transaction {f} (when reported) = {want}", "contra", f"{f} {v}")
        rc = parsed(c, url, d, "receipt", "receipt", "receipt_deep")
        rlogs = []
        if isinstance(rc, dict):
            add_place(F, "DEEP_ANCHOR", C, T, rc, o + " receipt")
            for f in ("from", "to"):
                F.add(("tx", C, T, f), rc[f], "DEEP_ANCHOR", o + " receipt")
            if known(rc["logs"]):
                rlogs = parse_logs(c, url, rc["logs"], "receipt.logs")
        rh, rbn, rbh, rst, rto, rfrom = (g(rc, k) for k in ("transactionHash", "blockNumber", "blockHash", "status", "to", "from"))
        c.rel(url, "receipt: tx T, block N/H, status 1, to A, from S",
              [([rh], lambda: rh == T), ([rbn], lambda: rbn == N), ([rbh], lambda: rbh == H), ([rst], lambda: rst == 1),
               ([rto], lambda: rto == A), ([rfrom], lambda: rfrom == S)],
              lambda: f"tx {rh}, block {rbn}/{rbh}, status {rst}, to {rto}, from {rfrom}")
        # the event in the receipt: every log names T, N, H and is not removed; exactly one ZkReceiptAnchored log of A
        name = "receipt: every log names T, N, H; exactly one ZkReceiptAnchored log of A (ABI, anchorer S), not removed"
        rcopy, r_ok = None, False
        if isinstance(rc, dict):
            add_receipt_logs(F, "DEEP_ANCHOR", C, T, rc, rlogs, o + " receipt")
        for lg in rlogs:
            if (known(lg["transactionHash"]) and lg["transactionHash"] != T) or (known(lg["blockNumber"]) and lg["blockNumber"] != N) \
                    or (known(lg["blockHash"]) and lg["blockHash"] != H) or (known(lg["removed"]) and lg["removed"]):
                c.item(url, name, "contra", "a receipt log does not name T in block N/H, or is removed")
        maybe, zk = candidates(rlogs, [(field("address"), A), (topic_of(0), topic0)])
        if rc is MISSING:
            c.item(url, name, "missing", "receipt not provided")
        elif rc is BAD or not known(rc["logs"]):
            c.item(url, name, "defect", "the receipt is defective")
        elif len(zk) > 1 or not maybe:
            c.item(url, name, "contra", f"{len(zk)} ZkReceiptAnchored logs of A")
        elif len(maybe) != 1 or len(zk) != 1:
            c.item(url, name, "defect", "a receipt log cannot be read: the number of ZkReceiptAnchored logs is not established")
        else:
            lg = zk[0]
            ev, complete, viol = zk_event(c, url, lg, "receipt", S)
            rcopy = (lg, ev)  # its values are compared each on its own (each may be unreadable)
            events.append((url, "receipt", ev))
            F.add(("blk", C, N, "timestamp"), ev["ts"], "DEEP_ANCHOR", o + " receipt event ts")
            st, why = event_copy_status(lg, ev, complete, viol, S)
            if st == "ok" and any(defects(x) for x in rlogs):
                st, why = "defect", "a receipt log is defective"
            r_ok = st == "ok"
            c.item(url, name, st, why)
        # the eth_getLogs copy
        name = "eth_getLogs: every entry within its filter (A, N, topic0); exactly one log of T, at the receipt copy's position, not removed"
        gl, why = answer_list(d, "logs")
        g_ok = False
        if gl is MISSING:
            c.item(url, name, "missing", why)
        elif not isinstance(gl, list):
            c.item(url, name, "defect", "not a list")
        else:
            entries = parse_logs(c, url, gl, "eth_getLogs")
            for lg in entries:
                add_log(F, "DEEP_ANCHOR", C, lg, o + " eth_getLogs")
                t0 = topic(lg, 0)
                if (known(lg["address"]) and lg["address"] != A) or (known(lg["blockNumber"]) and lg["blockNumber"] != N) or \
                        differs(t0, topic0) or (known(lg["blockHash"]) and lg["blockHash"] != H):
                    c.item(url, name, "contra", "a log outside the filter (address A, block N, topic0)")
            maybe, mine = candidates(entries, [(field("transactionHash"), T)])
            if len(mine) > 1 or not maybe:
                c.item(url, name, "contra", f"{len(mine)} logs of T")
            elif len(maybe) != 1 or len(mine) != 1:
                c.item(url, name, "defect", "an entry's transactionHash cannot be read: the number of logs of T is not established")
            else:
                lg = mine[0]
                ev, complete, viol = zk_event(c, url, lg, "eth_getLogs", S)
                events.append((url, "eth_getLogs", ev))
                F.add(("blk", C, N, "timestamp"), ev["ts"], "DEEP_ANCHOR", o + " eth_getLogs event ts")
                st, why = event_copy_status(lg, ev, complete, viol, S)
                if st != "contra" and rcopy and known(rcopy[0]["blockHash"], rcopy[0]["logIndex"], lg["blockHash"], lg["logIndex"]) \
                        and (rcopy[0]["blockHash"], rcopy[0]["logIndex"]) != (lg["blockHash"], lg["logIndex"]):
                    st, why = "contra", "the eth_getLogs copy is at another position than the receipt copy"
                if st == "ok" and any(defects(x) for x in entries):
                    st, why = "defect", "a log entry is defective"
                if st == "ok" and not r_ok:
                    st, why = "missing", "no established receipt copy to compare it with"
                g_ok = st == "ok"
                c.item(url, name, st, why)
        # the six commitments: calldata, every event copy, independent values
        evs = [(w, ev) for u, w, ev in events if u == url]
        copies = ([("calldata", args)] if args else []) + evs
        diff = False
        for w, cv in copies:  # each readable commitment on its own (an unreadable one is a defect, recorded)
            for k in COMMIT_KEYS:
                if vals[k] is not None and known(cv[k]) and cv[k] != vals[k]:
                    diff = True
                    c.contradiction(f"{url}: {w} {k} {cv[k]}, expected {vals[k]}")
        if args:
            for w, ev in evs:
                for k in COMMIT_KEYS:
                    if known(ev[k]) and args[k] != ev[k]:
                        diff = True
                        c.contradiction(f"{url}: calldata {k} differs from the {w} event copy's")
        have = args is not None and r_ok and g_ok
        c.item(url, "commitments: calldata = event (both copies) = independent values",
               "contra" if diff else ("ok" if have and not missing_vals else "missing"),
               "a commitment differs" if diff else ("" if have and not missing_vals else "calldata, an event copy or an independent value not established"))
        ev_ts = rcopy[1]["ts"] if rcopy else MISSING
        c.rel(url, "event ts = locator block timestamp (this source's)", [([bts, ev_ts], lambda: ev_ts == bts)],
              lambda: f"event ts {ev_ts}, block timestamp {bts}")
        fz = parsed(c, url, d, "finalized", "block", "finalized")
        if isinstance(fz, dict):
            add_block(F, "DEEP_ANCHOR", C, fz, o + " finalized block")
        fzn = g(fz, "number")
        c.rel(url, "finalized block >= N (supplementary)", [([fzn], lambda: fzn >= N)], lambda: f"finalized {fzn} < {N}", supp=True)
    c.info = {"independent_values": vals, "locator": {"tx": T, "block_number": N, "block_hash": H}, "events": events}
    return c


# ------------------------------------------------------------------ SETTLEMENT_REFERENCE
DEPOSITED = "Deposited(uint256,address,address,address,uint256,uint64,bytes32,bytes32,bytes32,bytes32,bytes32)"
REGISTERED = "EvidenceRegistered(uint256,bytes32,bytes32,bytes32,bytes32,uint64)"
RELEASED = "Released(uint256,address,uint256)"
REFUNDED = "Refunded(uint256,address,uint256)"
EVENT_SIG = {"Deposited": DEPOSITED, "EvidenceRegistered": REGISTERED, "Released": RELEASED, "Refunded": REFUNDED}
EVENT_TYPES = {"Deposited": (("u", "a", "a"), ("a", "u", "u64", "b", "b", "b", "b", "b")),
               "EvidenceRegistered": (("u", "b"), ("b", "b", "b", "u64")),
               "Released": (("u", "a"), ("u",)), "Refunded": (("u", "a"), ("u",))}
GET_DEPOSIT_TYPES = ("u8", "u64", "a", "a", "a", "a", "u", "b", "u", "a", "b", "u", "b", "b", "u64", "b", "b", "b")
DEPOSIT_FIELDS = ("status", "deadline", "payer", "payee", "verifier", "token", "amount", "policyHash", "sourceChainId", "anchorContract",
                  "anchorTxHash", "anchorLogIndex", "batchIdHash", "batchRoot", "registeredAt", "attestationHash", "attestationId", "resultHash")
ZERO32 = "0x" + "00" * 32


def decode_deposit(ret):
    if not isinstance(ret, str) or not m3._DATA.fullmatch(ret.lower()) or len(ret) != 2 + 18 * 64:
        return None
    w = [ret.lower()[2 + 64 * i: 2 + 64 * (i + 1)] for i in range(18)]
    return {"payer": "0x" + w[2][24:], "payee": "0x" + w[3][24:], "status": int(w[0], 16),
            "target": {"sourceChainId": int(w[8], 16), "anchorContract": "0x" + w[9][24:], "batchRoot": "0x" + w[13]}}


def tag(s):
    return kec(s.encode())


def target_hash(t, tags):
    return "0x" + kec(tag(tags["TARGET_TAG"]) + word(t["sourceChainId"]) + addr_word(t["anchorContract"]) + bytes.fromhex(t["anchorTxHash"][2:])
                      + word(t["anchorLogIndex"]) + bytes.fromhex(t["batchIdHash"][2:]) + bytes.fromhex(t["batchRoot"][2:])).hex()


def evidence_key(t, tags):
    return kec(tag(tags["CONTENT_TAG"]) + word(t["sourceChainId"]) + addr_word(t["anchorContract"]) + bytes.fromhex(t["batchRoot"][2:]))


def consumption_key(payer, payee, ek, tags):
    return "0x" + kec(tag(tags["USE_TAG"]) + addr_word(payer) + addr_word(payee) + ek).hex()


def fetch_settlement(src, s, m1):
    """the reads of one source, in the order of 0.x (so their recordings replay): state at the finalized block BY ITS HASH
    (EIP-1898), the event receipts, the M1 anchor, and the block at every height relied on"""
    c = s["contract"]
    d = {"chain_id": one(src, "eth_chainId", []), "finalized": one(src, "eth_getBlockByNumber", ["finalized", False])}
    fv = d["finalized"][1] if d["finalized"][0] == "ok" else None
    if not (isinstance(fv, dict) and p_qty(fv.get("number")) is not BAD and p_hash(fv.get("hash")) is not BAD):
        return d
    bn = {"blockHash": fv["hash"].lower()}
    heights = {p_qty(fv["number"])}
    d["code"] = one(src, "eth_getCode", [c, bn])
    d["lastDepositId"] = one(src, "eth_call", [{"to": c, "data": selector("lastDepositId()")}, bn])
    d["totalLocked"] = one(src, "eth_call", [{"to": c, "data": selector("totalLocked()")}, bn])
    for dep in s["deposits"]:
        i = dep["deposit_id"]
        d[f"dep{i}"] = one(src, "eth_call", [{"to": c, "data": selector("getDeposit(uint256)") + word(i).hex()}, bn])
        for k in ("deposit_tx", "register_tx", "terminal_tx"):
            if dep.get(k):
                d[f"dep{i}.{k}"] = one(src, "eth_getTransactionReceipt", [dep[k]])
        anc = next(t for t in m1["transactions"] if t["tx_id"] == dep["m1_anchor"])
        d[f"dep{i}.m1_anchor_receipt"] = one(src, "eth_getTransactionReceipt", [anc["tx_hash"]])
        heights.add(anc["receipt"]["block_number"])
        abn = hex(anc["receipt"]["block_number"])
        d[f"dep{i}.m1_anchor_logs"] = one(src, "eth_getLogs", [{"fromBlock": abn, "toBlock": abn, "address": m1["contract"]["address"]}])
        st = d[f"dep{i}"]
        dec = decode_deposit(st[1]) if st[0] == "ok" else None
        if dec is not None and dec["status"] != 0:
            ck = consumption_key(dec["payer"], dec["payee"], evidence_key(dec["target"], s["tags"]), s["tags"])
            d[f"dep{i}.consumed"] = one(src, "eth_call", [{"to": c, "data": selector("consumed(bytes32)") + ck[2:]}, bn])
            d[f"dep{i}.activeDeposit"] = one(src, "eth_call", [{"to": c, "data": selector("activeDeposit(bytes32)") + ck[2:]}, bn])
        for k in ("deposit_tx", "register_tx", "terminal_tx", "m1_anchor_receipt"):
            st = d.get(f"dep{i}.{k}")
            rv = st[1] if st and st[0] == "ok" else None
            if isinstance(rv, dict) and m3._valid_receipt(rv):
                heights.add(int(rv["blockNumber"], 16))
    for h in sorted(heights):
        d[f"block{h}"] = one(src, "eth_getBlockByNumber", [hex(h), False])
    return d


def settlement_params(inp):
    sp, tgt, m1d = inp["policy"]["settlement"], inp["target"]["settlement_reference"], inp["m1"]
    return {"chain_id": sp["chain_id"], "contract": sp["contract"], "token": sp["token"], "tags": sp["tags"],
            "policy_hash": sp["policy_hash"]["value"], "code_sha256": sp["contract_code_sha256"],
            "m1_chain": sp["m1_anchor_deployment"]["chain_id"], "m1_contract": sp["m1_anchor_deployment"]["contract"],
            "deposits": tgt["deposits"], "m1": m1d}


def call_words(c, url, d, key, types, name, supp=False):
    """an eth_call answer as ABI words: (words | MISSING | BAD); a well-formed answer not of the ABI is a contradiction"""
    v, why = answer(d, key)
    if v is MISSING or v is BAD:
        if v is BAD:
            c.item(url, name, "defect", why, supp)
        return v
    x = p_data(v)
    if x is BAD:
        c.item(url, name, "defect", "the eth_call answer is not hex data", supp)
        return BAD
    w, why = abi_words(x, types)
    if why:
        c.item(url, name, "contra", f"the answer is not of the function's ABI ({why})", supp)
        return BAD
    return w


def settle_receipt(c, F, url, d, key, txh, chain, o, m1_fields=()):
    """an event receipt (or the M1 anchor receipt): -> (fields | MISSING | BAD, parsed logs). Links: the requested tx,
    every log names it and is not removed (each log must report removed: guide 2.6); facts"""
    rc = parsed(c, url, d, key, "receipt", "receipt", m1_fields)
    logs = []
    if isinstance(rc, dict):
        add_place(F, "SETTLEMENT_REFERENCE", chain, txh, rc, f"{o} {key}")
        F.add(("tx", chain, txh, "from"), rc["from"], "SETTLEMENT_REFERENCE", f"{o} {key}")
        F.add(("tx", chain, txh, "to"), rc["to"], "SETTLEMENT_REFERENCE", f"{o} {key}")
        F.add(("rc", chain, txh, "status"), rc["status"], "SETTLEMENT_REFERENCE", f"{o} {key}")
        if known(rc["transactionHash"]) and rc["transactionHash"] != txh:
            c.contradiction(f"{url}: {key}: the receipt answer for {txh} states transactionHash {rc['transactionHash']}")
        if known(rc["logs"]):
            logs = parse_logs(c, url, rc["logs"], f"{key}.logs", use="log_removed")
            add_receipt_logs(F, "SETTLEMENT_REFERENCE", chain, txh, rc, logs, f"{o} {key}")
            for lg in logs:
                if (known(lg["transactionHash"]) and lg["transactionHash"] != txh) or (known(lg["removed"]) and lg["removed"]):
                    c.contradiction(f"{url}: {key}: a log of the receipt names another transaction or is removed")
    return rc, logs


def designated(c, url, logs, contract, event, where):
    """the logs of `contract` with the event's topic0: -> [(log, topics, data words, complete)], each value read on its own
    (a word, BAD or NOTHERE). Every log of the contract with the topic0 of one of its events must hold that event's ABI:
    each departure that a readable part establishes is a contradiction (recorded). complete: every value read and the
    layout the ABI's"""
    out = []
    for lg in logs:
        t0 = topic(lg, 0)
        if not (known(lg["address"], t0) and lg["address"] == contract):
            continue
        for name, sg in EVENT_SIG.items():
            if t0 == sig_topic(sg):
                viol = abi_violations(lg, *EVENT_TYPES[name])
                for why in viol:
                    c.contradiction(f"{url}: {where}: a {name} log not of its ABI ({why})")
                if name == event:
                    t, dw = event_values(lg, *EVENT_TYPES[name])
                    out.append((lg, t, dw, not viol and all(known(v) for v in t + dw)))
    return out


def check_settlement(inp, fetched, F):
    P = settlement_params(inp)
    C, A, tags, m1d = P["chain_id"], P["contract"], P["tags"], P["m1"]
    M1C = m1d["contract"]["address"]
    c = Check("SETTLEMENT_REFERENCE", [u for u, _ in fetched])
    m1tx = {t["tx_id"]: t for t in m1d["transactions"]}
    named = [d["terminal_block"] for d in P["deposits"]] + [m1tx[d["m1_anchor"]]["receipt"]["block_number"] for d in P["deposits"]]
    anchored = sig_topic(ANCHORED_SIG)
    events = {}   # (deposit, event) -> [(url, log fields, topics, data words)]
    states = {}   # deposit -> [(url, H, words)]
    keys_seen = {}  # deposit -> set of consumption keys established
    for url, d in fetched:
        o = f"SETTLEMENT {url}"
        v, why = answer(d, "chain_id")
        cid = BAD if v is BAD else (MISSING if v is MISSING else p_qty(v))
        c.rel(url, "chain id = trust policy", [([cid], lambda: cid == C)], lambda: f"eth_chainId {cid}, expected {C}")
        fz = parsed(c, url, d, "finalized", "block", "finalized_state")
        if isinstance(fz, dict):
            add_block(F, "SETTLEMENT_REFERENCE", C, fz, o + " finalized block")
        N, H = g(fz, "number"), g(fz, "hash")
        bN = parsed(c, url, d, f"block{N}", "block", "block") if known(N, H) else MISSING
        if isinstance(bN, dict):
            add_block(F, "SETTLEMENT_REFERENCE", C, dict(bN, number=N), o + f" block {N}")
        bn, bh = g(bN, "number"), g(bN, "hash")
        c.rel(url, "state block: finalized (N, H) = the block served at N", [([N, bn], lambda: bn == N), ([H, bh], lambda: bh == H)],
              lambda: f"finalized {N}/{H}, block at {N}: {bn}/{bh}")
        c.rel(url, "state block N >= the target's terminal blocks and the M1 anchor blocks", [([N], lambda: N >= max(named))],
              lambda: f"finalized {N} < {max(named)}")

        def state_fact(call, field, value, origin=o):
            """a value of the state at H (one value per (H, contract, call, field)): sources that report one state block agree"""
            if known(H):
                F.add(("state", C, H, A, call, field), value, "SETTLEMENT_REFERENCE", origin)
        v, why = answer(d, "code")
        code = BAD if v is BAD else (MISSING if v is MISSING else p_data(v))
        c.rel(url, "contract code at H: not empty" + (" and = trust policy" if P["code_sha256"] else ""),
              [([code], lambda: len(code) > 2 and (P["code_sha256"] is None or sha(bytes.fromhex(code[2:])) == P["code_sha256"]))],
              lambda: "no code" if len(code) <= 2 else f"code SHA-256 {sha(bytes.fromhex(code[2:]))}")
        if known(code):
            if len(code) > 2:
                c.info.setdefault("code_sha256_observed", {})[url] = sha(bytes.fromhex(code[2:]))
            state_fact("eth_getCode", "SHA-256", sha(bytes.fromhex(code[2:])), o + " code at H")  # same block, same code (TAKI 4)
        lw = call_words(c, url, d, "lastDepositId", ("u",), "lastDepositId (when provided) >= every target deposit", supp=True)
        if isinstance(lw, list):
            state_fact("lastDepositId()", "value", lw[0])
            if as_int(lw[0]) < max(x["deposit_id"] for x in P["deposits"]):
                c.contradiction(f"{url}: lastDepositId {as_int(lw[0])} is below a target deposit ID")
        tw = call_words(c, url, d, "totalLocked", ("u",), "totalLocked (observed only)", supp=True)
        if isinstance(tw, list):
            state_fact("totalLocked()", "value", tw[0])
        for dep in P["deposits"]:
            i = dep["deposit_id"]
            pre = f"deposit {i}: "
            anc = m1tx[dep["m1_anchor"]]
            a1, T1, idx = anc["anchor"], anc["tx_hash"], dep["anchor_log_index"]
            m1root = "0x" + kec(a1["preimage_utf8"].encode("utf-8")).hex()
            ek = evidence_key({"sourceChainId": P["m1_chain"], "anchorContract": P["m1_contract"], "batchRoot": m1root}, tags)
            registered = dep["register_tx"] is not None
            # -- the stored deposit (getDeposit at H)
            w = call_words(c, url, d, f"dep{i}", GET_DEPOSIT_TYPES, pre + "getDeposit at H = target, trust policy and M1 anchor")
            st = None
            if isinstance(w, list):
                st = dict(zip(DEPOSIT_FIELDS, w))
                for k, x in st.items():
                    state_fact(f"getDeposit({i})", k, x)
                states.setdefault(i, []).append((url, H, st))
                want = {"status": dep["expected_status_code"], "amount": dep["amount"], "token": P["token"], "policyHash": P["policy_hash"],
                        "sourceChainId": P["m1_chain"], "anchorContract": P["m1_contract"], "anchorTxHash": T1,
                        "anchorLogIndex": idx, "batchIdHash": "0x" + kec(dep["batch_id"].encode("utf-8")).hex(),
                        "batchRoot": m1root}
                if not registered:
                    want.update(registeredAt=0, attestationHash=ZERO32, attestationId=ZERO32, resultHash=ZERO32)
                else:
                    want["resultHash"] = dep["result_hash"]
                bad = []
                for k, x in want.items():
                    got = as_int(st[k]) if isinstance(x, int) else (as_addr(st[k]) if GET_DEPOSIT_TYPES[DEPOSIT_FIELDS.index(k)] == "a" else st[k])
                    if got != x:
                        bad.append(f"{k} {got}, expected {x}")
                if registered and as_int(st["registeredAt"]) == 0:
                    bad.append("registeredAt 0 for a registered deposit")
                c.item(url, pre + "getDeposit at H = target, trust policy and M1 anchor", "contra" if bad else "ok", "; ".join(bad))
            elif w is MISSING:
                c.item(url, pre + "getDeposit at H = target, trust policy and M1 anchor", "missing", "not provided")
            # -- consumed(consumptionKey) at H: registered = the target (required); unregistered = false (supplementary). The false
            #    of an unregistered deposit is the specification's (2.5), never the target's word
            ckey_state = consumption_key(as_addr(st["payer"]), as_addr(st["payee"]), ek, tags) if st else None
            if ckey_state:
                keys_seen.setdefault(i, set()).add(ckey_state)
            want_consumed = dep["expected_consumed"] if registered else False
            name = pre + ("consumed(consumptionKey) at H = target" if registered else "consumed(consumptionKey) at H = false (supplementary)")
            if st is None:
                c.item(url, name, "missing", "no stored deposit to derive the key from", supp=not registered)
            else:
                cw = call_words(c, url, d, f"dep{i}.consumed", ("bool",), name, supp=not registered)
                if isinstance(cw, list):
                    state_fact(f"consumed({ckey_state})", "value", cw[0])
                    got = as_int(cw[0]) == 1
                    c.item(url, name, "ok" if got == want_consumed else "contra", f"consumed {got}, expected {want_consumed}", supp=not registered)
                elif cw is MISSING:
                    c.item(url, name, "missing", "not provided", supp=not registered)
                aw = call_words(c, url, d, f"dep{i}.activeDeposit", ("u",), pre + "activeDeposit (observed only)", supp=True)
                if isinstance(aw, list):
                    state_fact(f"activeDeposit({ckey_state})", "value", aw[0])
            # -- the M1 anchor: its log (receipt or eth_getLogs), its block. Its receipt, when served: status 1 (the anchor
            #    succeeded: the specification's, not the M1 file's), and the M1 file's recorded items
            m1rec = anc["receipt"]
            m1f = [f for f in ("from", "to") if f in anc] + (["contractAddress"] if "contract_address" in m1rec else []) \
                + (["type"] if "type" in anc else [])
            mr, mlogs = settle_receipt(c, F, url, d, f"dep{i}.m1_anchor_receipt", T1, C, o, m1f)
            if isinstance(mr, dict):
                for f in ("contractAddress", "type"):
                    F.add(("rc", C, T1, f), mr.get(f, ABSENT), "SETTLEMENT_REFERENCE", o + " M1 anchor receipt")
                if known(mr["logs"]):
                    F.add(("rc", C, T1, "logs"), len(mr["logs"]), "SETTLEMENT_REFERENCE", o + " M1 anchor receipt")
                if known(mr["status"]) and mr["status"] != 1:
                    c.contradiction(f"{url}: the M1 anchor receipt has status {mr['status']}: the M1 anchor did not succeed")
            gl, why = answer_list(d, f"dep{i}.m1_anchor_logs")
            glogs = []
            if gl is BAD or (gl is not MISSING and not isinstance(gl, list)):
                c.defects.append(f"{url}: M1 eth_getLogs: not a list")
            elif isinstance(gl, list):
                glogs = parse_logs(c, url, gl, "M1 eth_getLogs")
                for lg in glogs:
                    if (known(lg["address"]) and lg["address"] != M1C) or \
                            (known(lg["blockNumber"]) and lg["blockNumber"] != m1rec["block_number"]):
                        c.contradiction(f"{url}: M1 eth_getLogs returned a log outside its filter (M1 contract, M1 block)")
            found = []
            for where, lst, of_req in (("M1 anchor receipt", mlogs, True), ("M1 eth_getLogs", glogs, False)):
                for lg in lst:
                    if where == "M1 eth_getLogs":
                        add_log(F, "SETTLEMENT_REFERENCE", C, lg, f"{o} {where}")
                    addr, t0, ts = lg["address"], topic(lg, 0), data_word(lg, 0)
                    of_m1 = known(addr) and addr == M1C
                    if of_m1 and differs(t0, anchored):  # another topic0, or a readable topic list without any
                        c.contradiction(f"{url}: {where}: a log of the M1 contract that is not Anchored ("
                                        + ("no topic" if t0 is NOTHERE else f"topic0 {t0}") + "; it emits only Anchored)")
                        continue
                    layout_ok = False
                    if of_m1:  # the M1 contract emits only Anchored: its layout, part by part, whatever topic0's readability
                        viol = abi_violations(lg, *ANCHORED_TYPES)
                        layout_ok = not viol and known(lg["topics"], lg["data"])
                        for why in viol:
                            c.contradiction(f"{url}: {where}: an Anchored log not of its ABI ({why})")
                    if of_m1 and known(t0, lg["blockNumber"], ts):
                        F.add(("blk", C, lg["blockNumber"], "timestamp"), as_int(ts), "SETTLEMENT_REFERENCE", f"{o} {where} Anchored ts")
                    if not (known(lg["logIndex"]) and lg["logIndex"] == idx):
                        continue
                    if known(lg["transactionHash"]) and lg["transactionHash"] != T1:
                        c.contradiction(f"{url}: {where}: the log at anchorLogIndex {idx} is of another transaction")
                        continue
                    if not (of_req or known(lg["transactionHash"])):
                        continue  # its transaction cannot be read: the M1 file's position facts still compare its fields
                    # the designated M1 anchor log: each value against the M1 file and the recomputed root, on its own
                    r, m, who = topic(lg, 1), topic(lg, 2), topic(lg, 3)
                    # (a readable value that differs, or a readable topic list without it: differs())
                    bad = [k for k, v, want in (("contract", addr, M1C), ("event", t0, anchored), ("root", r, m1root),
                                                ("meta", m, a1["meta"]), ("who", who, "0x" + "0" * 24 + a1["who"][2:]),
                                                ("block", lg["blockNumber"], m1rec["block_number"]), ("removed", lg["removed"], False))
                           if differs(v, want)]
                    if known(ts):
                        F.add(("blk", C, m1rec["block_number"], "timestamp"), as_int(ts), "SETTLEMENT_REFERENCE", f"{o} {where} M1 anchor ts")
                    if bad:
                        c.contradiction(f"{url}: {where}: the M1 anchor log differs from the M1 file ({', '.join(bad)})")
                    elif layout_ok and of_m1 and known(lg["removed"]) and not defects(lg):
                        found.append(where)  # established: every value read and equal, and its removed = false reported
            # the M1 anchor log: T1's, at anchorLogIndex, the M1 contract's Anchored. A served receipt, and a non-empty
            # eth_getLogs answer, must hold it: contradicted when no log of it may be it (on the values that can be read)
            m1log = [(field("transactionHash"), T1), (field("logIndex"), idx), (field("address"), M1C), (topic_of(0), anchored)]
            if isinstance(mr, dict) and known(mr["logs"]) and not candidates(mlogs, m1log[1:])[0]:
                c.contradiction(f"{url}: the M1 anchor receipt does not hold the M1 anchor log (anchorLogIndex {idx})")
            if glogs and not candidates(glogs, m1log)[0]:
                c.contradiction(f"{url}: a non-empty M1 eth_getLogs answer without the M1 anchor log")
            m_def = mr is BAD or (isinstance(mr, dict) and (defects(mr) or any(defects(lg) for lg in mlogs)))
            m1ok = bool(found) and not m_def
            c.item(url, pre + "M1 anchor log (receipt or eth_getLogs) = M1 file", "ok" if m1ok else ("defect" if m_def else "missing"),
                   "" if m1ok else ("the M1 anchor receipt is defective" if m_def else "not provided, or not every value established"))
            mb = parsed(c, url, d, f"block{m1rec['block_number']}", "block", "block_ts")
            if isinstance(mb, dict):
                add_block(F, "SETTLEMENT_REFERENCE", C, dict(mb, number=m1rec["block_number"]), o + f" block {m1rec['block_number']}")
            mbn, mbh, mbtx, mbts = (g(mb, k) for k in ("number", "hash", "transactions", "timestamp"))
            c.rel(url, pre + "M1 block: the M1 file's hash, lists the M1 tx, <= N",
                  [([mbn], lambda: mbn == m1rec["block_number"]), ([mbh], lambda: "block_hash" not in m1rec or mbh == m1rec["block_hash"]),
                   ([mbtx], lambda: T1 in mbtx), ([mbts], None), ([N], lambda: m1rec["block_number"] <= N)],
                  lambda: f"block {mbn} hash {mbh}, lists the tx: {T1 in mbtx if known(mbtx) else 'not readable'}, state block {N}")
            # -- the event receipts
            evs = [("Deposited", dep["deposit_tx"]), *([("EvidenceRegistered", dep["register_tx"])] if registered else []),
                   (dep["terminal_event"], dep["terminal_tx"])]
            key_of = {"Deposited": "deposit_tx", "EvidenceRegistered": "register_tx", dep["terminal_event"]: "terminal_tx"}
            for ev, txh in evs:
                key = f"dep{i}.{key_of[ev]}"
                rc, logs = settle_receipt(c, F, url, d, key, txh, C, o)
                sig = sig_topic(EVENT_SIG[ev])
                maybe, cands = candidates(logs, [(field("address"), A), (topic_of(0), sig)])
                listed = isinstance(rc, dict) and known(rc["logs"])
                one_ev = designated(c, url, logs, A, ev, key) if isinstance(rc, dict) else []
                mine = [x for x in one_ev if known(x[1][1]) and as_int(x[1][1]) == i]
                for x in mine:
                    events.setdefault((i, ev), []).append((url,) + x[:3])
                name = pre + f"{ev} receipt: the requested tx, status 1, exactly one {ev} log, of deposit {i}"
                rst = g(rc, "status")
                why = []
                if known(rst) and rst != 1:
                    why.append(f"status {rst}")
                if listed and (len(cands) > 1 or not maybe):
                    why.append(f"{len(cands)} {ev} log(s)")
                if len(cands) == 1 and known(topic(cands[0], 1)) and as_int(topic(cands[0], 1)) != i:
                    why.append(f"the {ev} log is of deposit {as_int(topic(cands[0], 1))}")
                if rc is MISSING:
                    c.item(url, name, "missing", "not provided")
                elif why:
                    c.item(url, name, "contra", ", ".join(why))
                elif rc is BAD or defects(rc) or any(defects(x) for x in logs) or len(maybe) != 1 or len(mine) != 1 or not mine[0][3]:
                    c.item(url, name, "defect", "the receipt or one of its logs is defective")
                else:
                    c.item(url, name, "ok")
                rb, rbh = g(rc, "blockNumber"), g(rc, "blockHash")
                blk = parsed(c, url, d, f"block{rb}", "block", "block") if known(rb) else MISSING
                if isinstance(blk, dict):
                    add_block(F, "SETTLEMENT_REFERENCE", C, dict(blk, number=rb), o + f" block {rb}")
                kbn, kbh, ktx = (g(blk, k) for k in ("number", "hash", "transactions"))
                c.rel(url, pre + f"{ev} block: the block served at its height has its hash and lists the tx, <= N",
                      [([rb, kbn], lambda: kbn == rb), ([rbh, kbh], lambda: kbh == rbh), ([ktx], lambda: txh in ktx), ([rb, N], lambda: rb <= N)],
                      lambda: f"block {rb}: served {kbn}/{kbh}, receipt says {rbh}, lists the tx: "
                              f"{txh in ktx if known(ktx) else 'not readable'}, state block {N}")
                if ev == dep["terminal_event"] and known(rb) and rb != dep["terminal_block"]:
                    c.contradiction(f"{url}: {key}: the terminal event is in block {rb}, the target says {dep['terminal_block']}")
            # -- event order among this source's copies
            pos = {ev: (x[1]["blockNumber"], x[1]["logIndex"]) for (ii, ev), lst in events.items() if ii == i for x in lst
                   if x[0] == url and known(x[1]["blockNumber"], x[1]["logIndex"])}
            order = [p for p in (pos.get("Deposited"), pos.get("EvidenceRegistered"), pos.get(dep["terminal_event"])) if p is not None]
            seq_ok = all(a < b for a, b in zip(order, order[1:]))
            nexp = 3 if registered else 2
            c.item(url, pre + "event order: Deposited < EvidenceRegistered < terminal", "contra" if not seq_ok else
                   ("ok" if len(order) == nexp else "missing"), "" if seq_ok else f"positions {order}")
    # -- relations among the events and the stored values (every copy, every source)
    for dep in P["deposits"]:
        i = dep["deposit_id"]
        anc = m1tx[dep["m1_anchor"]]
        m1root = "0x" + kec(anc["anchor"]["preimage_utf8"].encode("utf-8")).hex()
        ek = evidence_key({"sourceChainId": P["m1_chain"], "anchorContract": P["m1_contract"], "batchRoot": m1root}, tags)
        want_th = target_hash({"sourceChainId": P["m1_chain"], "anchorContract": P["m1_contract"], "anchorTxHash": anc["tx_hash"],
                               "anchorLogIndex": dep["anchor_log_index"], "batchIdHash": "0x" + kec(dep["batch_id"].encode("utf-8")).hex(),
                               "batchRoot": m1root}, tags)
        sts = [st for _, _, st in states.get(i, [])]
        dps = events.get((i, "Deposited"), [])
        for url, lg, t, dw in dps:  # each relation on the values it reads (an unreadable one is a defect, recorded)
            payer, payee = A_(t[2]), A_(t[3])
            ckey = consumption_key(payer, payee, ek, tags) if known(payer, payee) else BAD
            if known(ckey):
                keys_seen.setdefault(i, set()).add(ckey)
            bad = [k for k, a, b in (("amount", I_(dw[1]), dep["amount"]), ("policyHash", dw[3], P["policy_hash"]),
                                     ("targetHash", dw[4], want_th), ("evidenceKey", dw[6], "0x" + ek.hex()),
                                     ("consumptionKey", dw[7], ckey)) if ne(a, b)]
            for st in sts:
                bad += [f"{k} (stored)" for k, a, b in (("payer", as_addr(st["payer"]), payer), ("payee", as_addr(st["payee"]), payee),
                                                        ("verifier", as_addr(st["verifier"]), A_(dw[0])),
                                                        ("deadline", st["deadline"], dw[2])) if ne(a, b)]
            if bad:
                c.contradiction(f"{url}: deposit {i}: Deposited event differs: {', '.join(bad)}")
        for url, lg, t, dw in events.get((i, "EvidenceRegistered"), []):
            bad = ["resultHash"] if ne(dw[2], dep["result_hash"]) else []
            bad += ["registeredAt > 0"] if known(dw[3]) and as_int(dw[3]) <= 0 else []
            bad += [f"consumptionKey {t[2]} is not the key {k}" for k in sorted(keys_seen.get(i, ())) if ne(t[2], k)]
            for st in sts:
                bad += [f"{k} (stored)" for k, a, b in (("attestationHash", st["attestationHash"], dw[0]), ("attestationId", st["attestationId"], dw[1]),
                                                        ("resultHash", st["resultHash"], dw[2]), ("registeredAt", st["registeredAt"], dw[3])) if ne(a, b)]
            if bad:
                c.contradiction(f"{url}: deposit {i}: EvidenceRegistered event differs: {', '.join(bad)}")
        for url, lg, t, dw in events.get((i, dep["terminal_event"]), []):
            party = A_(t[2])
            role = "payee" if dep["terminal_event"] == "Released" else "payer"
            bad = ["amount"] if ne(I_(dw[0]), dep["amount"]) else []
            for st in sts:
                bad += [f"{k} (stored)" for k, a, b in ((role, as_addr(st[role]), party), ("amount", st["amount"], dw[0])) if ne(a, b)]
            for _, _, t2, _ in dps:
                if ne(A_(t2[2 if role == "payer" else 3]), party):
                    bad.append(f"{role} (Deposited event)")
            if bad:
                c.contradiction(f"{url}: deposit {i}: {dep['terminal_event']} event differs: {', '.join(bad)}")
        if len(keys_seen.get(i, ())) > 1:
            c.contradiction(f"deposit {i}: two consumption keys from the stored and the event payer/payee")
        # order across every copy
        pos = {}
        for ev in ("Deposited", "EvidenceRegistered", dep["terminal_event"]):
            for url, lg, _, _ in events.get((i, ev), []):
                if known(lg["blockNumber"], lg["logIndex"]):
                    pos.setdefault(ev, set()).add((lg["blockNumber"], lg["logIndex"]))
        seq = [pos.get(e) for e in ("Deposited", "EvidenceRegistered", dep["terminal_event"]) if pos.get(e)]
        if any(max(a) >= min(b) for a, b in zip(seq, seq[1:])):
            c.contradiction(f"deposit {i}: events out of order (Deposited < EvidenceRegistered < terminal): {seq}")
    c.info["state_blocks"] = {i: [(u, H) for u, H, _ in v] for i, v in states.items()}
    c.states = {i: [st for _, _, st in v] for i, v in states.items()}
    return c


# ------------------------------------------------------------------ BATCH_BINDING, relation, notes
def check_binding(inp, roots, verdicts, rc, deep, F):
    c = Check("BATCH_BINDING")
    need = {"BATCH_RECOMPUTE": ("PASS",), "FAST_ANCHOR": ("PASS", "PASS_REDUCED"), "RECEIPT": ("PASS",),
            "DEEP_ANCHOR": ("PASS", "PASS_REDUCED")}
    rej = [k for k in need if verdicts.get(k) == "REJECT"]
    gap = [k for k, ok in need.items() if verdicts.get(k) not in ok and k not in rej]
    if rej:
        c.contradiction("premises contradicted: " + ", ".join(rej) + " REJECT")
    if gap:
        c.gap("premises not established: " + ", ".join(f"{k} {verdicts.get(k)}" for k in gap))
    _, root, seg, _ = roots
    a = inp["desc"]["anchor"]
    Carc, Csep = a["chain_id"], inp["policy"]["deep"]["chain_id"]
    if root:
        # every Anchored root observed: M3's, and every copy of the anchor's Anchored log this program read (guide 3.4)
        fr = c.info["fast_roots"] = sorted({p["identity"]["anchored_root"] for p in rc["FAST_ANCHOR"].info["m3_result"]["sources"]
                                            if p["identity"].get("anchored_root")}
                                           | {r[2:] for r in rc["FAST_ANCHOR"].info.get("anchored_roots", [])})
        if fr and fr != [root]:
            c.contradiction(f"FAST anchored root(s) {fr} != recomputed {root}")
        if not fr:
            c.gap("no FAST source served the anchored root")
        dr = c.info["deep_roots"] = sorted({ev["batch_root"] for _, _, ev in deep.info.get("events", []) if known(ev["batch_root"])})
        if dr and dr != ["0x" + root]:
            c.contradiction(f"DEEP event batchRoot(s) {dr} != recomputed 0x{root}")
        if not dr:
            c.gap("no DEEP source served the event")
        jh = rc["RECEIPT"].info.get("receipt_journal_hex")
        if jh:
            jb = bytes.fromhex(jh)
            if jb[45:77].hex() != root or jb[13:45].hex() != seg:
                c.contradiction("receipt journal bytes 45..76 / 13..44 are not the recomputed batch / segment root")
        else:
            c.gap("no attributed receipt journal")
    pl = inp["payload"]
    ra = pl.get("root_anchor") if isinstance(pl.get("root_anchor"), dict) else {}
    for name, got, want in (("root_anchor_tx", _lc(ra.get("root_anchor_tx")), a["tx_hash"]),
                            ("root_anchor_chain_id", str(ra.get("root_anchor_chain_id")), str(a["chain_id"])),
                            ("root_anchor_contract", _lc(ra.get("root_anchor_contract")), a["contract"]),
                            ("root_anchor_block_number", str(ra.get("root_anchor_block_number")), str(a["block_number"]))):
        if got != want:
            c.contradiction(f"payload.root_anchor.{name} {got!r} != FAST {want!r}")
    fbh = F.values(("blk", Carc, a["block_number"], "hash"))
    if not fbh:
        c.gap("FAST block hash not observed")
    elif fbh != [_lc(ra.get("root_anchor_block_hash"))]:
        c.contradiction(f"payload.root_anchor.root_anchor_block_hash {ra.get('root_anchor_block_hash')!r} != observed FAST block hash {fbh}")
    fts = F.values(("blk", Carc, a["block_number"], "timestamp"))
    dts = F.values(("blk", Csep, inp["target"]["deep_anchor"]["block_number"], "timestamp"))
    if len(fts) != 1 or len(dts) != 1:
        c.gap(f"block timestamps not established (FAST {fts}, DEEP {dts})")
    elif not fts[0] < dts[0]:
        c.contradiction(f"ordering: FAST block timestamp {fts[0]} is not earlier than DEEP block timestamp {dts[0]}")
    fe = inp["files"].get("fast_evidence")
    if fe is not None and ra.get("root_anchor_evidence_sha256") != sha(fe):
        c.contradiction("payload.root_anchor.root_anchor_evidence_sha256 != SHA-256 of the provided FAST evidence file")
    c.info.update(fast_block_timestamp=fts, deep_block_timestamp=dts)
    return c


def binding_verdict(c):
    if c.contra:
        return "REJECT", "contradiction: " + c.contra[0]
    if c.gaps:
        return "INCOMPLETE", c.gaps[0]
    return "PASS", "FAST, DEEP and the receipt journal carry the recomputed root; the payload names the FAST anchor; FAST is earlier"


def relation(inp, roots, verdicts, settle):
    """BOUND / NOT_BOUND / UNDETERMINED (FULL only), from the final verdicts"""
    a = inp["desc"]["anchor"] if inp["desc"] else None
    _, root, _, _ = roots
    if settle is None or verdicts.get("SETTLEMENT_REFERENCE") not in ("PASS", "PASS_REDUCED"):
        cause = "CONTRADICTION" if verdicts.get("SETTLEMENT_REFERENCE") == "REJECT" else "INSUFFICIENT_EVIDENCE"
        return {"status": "UNDETERMINED", "cause": cause, "why": "SETTLEMENT_REFERENCE is " + str(verdicts.get("SETTLEMENT_REFERENCE"))}
    if verdicts.get("BATCH_RECOMPUTE") != "PASS" or verdicts.get("FAST_ANCHOR") not in ("PASS", "PASS_REDUCED") or not root:
        cause = "CONTRADICTION" if "REJECT" in (verdicts.get("BATCH_RECOMPUTE"), verdicts.get("FAST_ANCHOR")) else "INSUFFICIENT_EVIDENCE"
        return {"status": "UNDETERMINED", "cause": cause, "why": "the batch root or the FAST anchor is not established"}
    batch = {"sourceChainId": a["chain_id"], "anchorContract": a["contract"], "anchorTxHash": a["tx_hash"], "batchRoot": "0x" + root}
    pol = inp["policy"]["settlement"]
    per = {}
    for i, lst in settle.states.items():
        diffs = set()
        for st in lst:
            for k, v in batch.items():
                got = as_int(st[k]) if k == "sourceChainId" else (as_addr(st[k]) if k == "anchorContract" else st[k])
                if got != v:
                    diffs.add(k)
            if st["policyHash"] != pol["policy_hash"]["value"]:
                diffs.add("policyHash")
        per[i] = sorted(diffs)
    if any(not v for v in per.values()):
        return {"status": "BOUND", "deposits": per}
    if per and all(per.values()) and set(per) == {d["deposit_id"] for d in inp["target"]["settlement_reference"]["deposits"]}:
        return {"status": "NOT_BOUND", "deposits": per, "why": "every referenced deposit's stored target differs from this batch"}
    return {"status": "UNDETERMINED", "cause": "INSUFFICIENT_EVIDENCE", "why": "a deposit's stored target was not read"}


def envelope_note(inp):
    try:
        pl = inp["payload"]
        c = pl.get("commitments") if isinstance(pl.get("commitments"), dict) else {}
        env = inp["files"].get("envelope")
        rec_env = inp["receipt_doc"].get("envelope_hash") if isinstance(inp["receipt_doc"], dict) else None
        fe = sha(env) if env is not None else None
        return {"note": "not a verdict: the envelope is not a guest input, not one of the six commitments and not covered by the receipt",
                "envelope_file_sha256": fe, "payload.commitments.envelope_hash": c.get("envelope_hash"),
                "receipt_wrapper.envelope_hash": rec_env,
                "payload commits to the provided envelope (inside the anchored payload_hash)": c.get("envelope_hash") == fe,
                "payload records the receipt's envelope_hash": c.get("receipt_claimed_envelope_hash") == rec_env,
                "receipt's envelope_hash = the provided envelope": rec_env == fe}
    except Exception as e:  # a note never stops a run
        return {"note": f"not computed: {type(e).__name__}"}


def acceptance_note(inp, vals, receipt_info):
    try:
        acc, da = inp["acceptance"], inp["target"]["deep_anchor"]

        def dig(*path):
            v = acc
            for k in path:
                if not isinstance(v, dict):
                    return None
                v = v.get(k)
            return v
        ph = dig("identity", "payload_hash")
        return {"note": "not a verdict: the operational acceptance record compared with the values reproduced here",
                "expected_journal_hex = journal built here": dig("expected_journal_hex") == receipt_info.get("expected_journal_hex"),
                "input_artifacts.receipt.sha256 = receipt file": dig("input_artifacts", "receipt", "sha256") == sha(inp["files"]["receipt"]),
                "identity.batch_root = recomputed": "0x" + str(dig("identity", "batch_root")) == vals["batch_root"]
                or dig("identity", "batch_root") == vals["batch_root"],
                "identity.zk_block_hash = target DEEP block hash": dig("identity", "zk_block_hash") == da["block_hash"],
                "tx_hash = target DEEP tx": dig("tx_hash") == da["tx_hash"],
                "identity.payload_hash = recomputed payload hash": isinstance(ph, str) and "0x" + ph == vals["payload_hash"]}
    except Exception as e:
        return {"note": f"not computed: {type(e).__name__}"}


# ------------------------------------------------------------------ the run
def run(inp, profile, build_dir, sources):
    """sources: {"fast"|"deep"|"settlement": (urls, make_source)}. -> (result, recording)"""
    tgt = inp["target"]
    checks = PROFILES[profile]
    performed = {c: all(s in tgt for s in NEEDS[c]) for c in checks}
    F = Facts()
    trusted_facts(inp, F)
    res, recording = {}, {"fast": [], "deep": [], "settlement": []}
    roots = roots_of(inp) if "batch" in tgt else ([], None, None, {"segments": []})
    if "BATCH_RECOMPUTE" in checks and performed["BATCH_RECOMPUTE"]:
        res["BATCH_RECOMPUTE"] = check_recompute(inp, roots)
    if "FAST_ANCHOR" in checks and performed["FAST_ANCHOR"]:
        urls, make = sources["fast"]
        res["FAST_ANCHOR"], recording["fast"] = check_fast(inp, roots, make, urls, F)
    if "RECEIPT" in checks and performed["RECEIPT"]:
        res["RECEIPT"] = check_receipt(inp, roots, build_dir)
    if "DEEP_ANCHOR" in checks and performed["DEEP_ANCHOR"]:
        urls, make = sources["deep"]
        fetched = []
        for u in urls:
            s = make(u)
            fetched.append((u, fetch_deep(s, tgt["deep_anchor"], inp["policy"]["deep"]["contract"])))
            recording["deep"].append({"rpc": u, "calls": s.log})
        _, br, seg, _ = roots
        jh = sha(expected_journal(inp["policy"], seg, br)) if br and seg else None
        res["DEEP_ANCHOR"] = check_deep(inp, roots, jh, fetched, F)
    if "SETTLEMENT_REFERENCE" in checks and performed["SETTLEMENT_REFERENCE"]:
        urls, make = sources["settlement"]
        P = settlement_params(inp)
        fetched = []
        for u in urls:
            s = make(u)
            fetched.append((u, fetch_settlement(s, P, inp["m1"])))
            recording["settlement"].append({"rpc": u, "calls": s.log})
        res["SETTLEMENT_REFERENCE"] = check_settlement(inp, fetched, F)
    # one value per fact, across every answer of the run and the trusted inputs
    for key, vals in F.conflicts():
        involved = {chk for origins in vals.values() for chk, _ in origins}
        text = key_text(key) + ": " + "; ".join(f"{v} from {', '.join(o for _, o in origins[:3])}" for v, origins in vals.items())
        for chk in involved:
            if chk in res:
                res[chk].contradiction("one value per fact: " + text)
    verdicts = {}
    for cid in checks:
        if not performed[cid]:
            continue
        c = res.get(cid)
        if cid == "FAST_ANCHOR":
            verdicts[cid] = ("REJECT", "contradiction in the answers M3 received: " + c.contra[0]) if c.contra \
                else (c.info["m3_verdict"], "M3: " + c.info["m3_reason"])
        elif cid == "RECEIPT":
            verdicts[cid] = receipt_verdict(c)
        elif cid == "BATCH_RECOMPUTE":
            verdicts[cid] = ("REJECT", c.contra[0]) if c.contra else ("PASS", "the batch root is rebuilt from the leaf slots")
        elif cid in ("DEEP_ANCHOR", "SETTLEMENT_REFERENCE"):
            verdicts[cid] = c.verdict()
    if "BATCH_BINDING" in checks and performed["BATCH_BINDING"]:
        res["BATCH_BINDING"] = check_binding(inp, roots, {k: v[0] for k, v in verdicts.items()}, res, res["DEEP_ANCHOR"], F)
        verdicts["BATCH_BINDING"] = binding_verdict(res["BATCH_BINDING"])
    for cid in checks:
        if not performed[cid]:
            verdicts[cid] = ("INCOMPLETE", "not performed: the target names no " + " / ".join(s for s in NEEDS[cid] if s not in tgt))
    out = {}
    for cid in checks:
        v, why = verdicts[cid]
        c = res.get(cid)
        rec = {"check": cid, "domain": DOMAIN[cid], "verdict": v, "reason": why, "performed": performed[cid]}
        if c is not None:
            rec.update(contradictions=c.contra, defects=c.defects, gaps=c.gaps,
                       sources=[{"rpc": u, "items": [{"item": n, "status": s, "detail": dt, "supplementary": sp}
                                                     for n, (s, dt, sp) in c.items[u].items()]} for u in c.sources])
            rec["detail"] = {k: v for k, v in c.info.items() if k not in ("m3_result", "events")}
            if cid == "FAST_ANCHOR":
                rec["m3_verdict"] = c.info["m3_verdict"]
                rec["detail"]["m3_result"] = c.info["m3_result"]
                rec["sources"] = [{"rpc": p["rpc"], "m3_status": p["status"], "items": []} for p in c.info["m3_result"]["sources"]]
        out[cid] = rec
    doms = {}
    for cid in checks:
        doms.setdefault(DOMAIN[cid], []).append(out[cid]["verdict"])
    domains = {k: max(v, key=RANK.get) for k, v in doms.items()}
    final = max(domains.values(), key=RANK.get)
    result = {"checks": [out[c] for c in checks], "domains": domains, "verdict": final, "exit_code": CODE[final]}
    if profile == "FULL":
        result["settlement_batch_relation"] = relation(inp, roots, {k: out[k]["verdict"] for k in checks}, res.get("SETTLEMENT_REFERENCE"))
    notes = {}
    if inp["payload"] is not None and inp["receipt_doc"] is not None:
        notes["envelope"] = envelope_note(inp)
    if inp["acceptance"] is not None and "DEEP_ANCHOR" in res and "RECEIPT" in res:
        notes["acceptance"] = acceptance_note(inp, res["DEEP_ANCHOR"].info["independent_values"], res["RECEIPT"].info)
    result["notes"] = notes
    return result, recording


def add_trusted_log(F, chk, chain, txh, block_hash, log_index, contract, root_meta_who, ts, block_number, origin):
    """an Anchored(root, meta, who, ts) log a trusted input states: its values at (block hash, logIndex) and (tx, logIndex)"""
    root, meta, who = root_meta_who
    vals = {"address": contract, "topic count": 4, "topic0": sig_topic(ANCHORED_SIG), "topic1": root, "topic2": meta,
            "topic3": "0x" + "0" * 24 + who[2:], "blockNumber": block_number, "transactionHash": txh, "removed": False}
    if ts is not None:
        vals["data"] = "0x" + word(ts).hex()
    for f, v in vals.items():
        if block_hash is not None:
            F.add(("log", chain, block_hash, log_index, f), v, chk, origin)
        F.add(("logtx", chain, txh, log_index, f), v, chk, origin)
    if block_hash is not None:
        F.add(("logtx", chain, txh, log_index, "blockHash"), block_hash, chk, origin)


def trusted_facts(inp, F):
    """what the trusted inputs state about blocks and transactions, as facts; a conflict among them is an input error"""
    t = inp["target"]
    if inp["desc"] is not None:
        a = inp["desc"]["anchor"]
        F.add(("tx", a["chain_id"], a["tx_hash"], "blockNumber"), a["block_number"], "FAST_ANCHOR", "trusted: batch.json")
        F.add(("tx", a["chain_id"], a["tx_hash"], "to"), a["contract"], "FAST_ANCHOR", "trusted: batch.json")
        if inp["expected"] is not None:
            e = inp["expected"]["anchor"]
            F.add(("blk", a["chain_id"], a["block_number"], "hash"), e["block_hash"], "FAST_ANCHOR", "trusted: published record")
            F.add(("bh", a["chain_id"], e["block_hash"], "number"), a["block_number"], "FAST_ANCHOR", "trusted: published record")
            F.add(("tx", a["chain_id"], a["tx_hash"], "blockHash"), e["block_hash"], "FAST_ANCHOR", "trusted: published record")
            F.add(("tx", a["chain_id"], a["tx_hash"], "from"), e["sender"], "FAST_ANCHOR", "trusted: published record")
            F.add(("blk", a["chain_id"], a["block_number"], "timestamp"), e["event_ts"], "FAST_ANCHOR", "trusted: published record")
            # the anchor's Anchored log, as the published record states it, at its position: every log served at that position
            # (or as T's log at that logIndex) is compared with it value by value (guide 3.2, 3.4)
            add_trusted_log(F, "FAST_ANCHOR", a["chain_id"], a["tx_hash"], e["block_hash"], e["log_index"], a["contract"],
                            ["0x" + inp["expected"]["batch_root"], e["meta"], e["sender"]], e["event_ts"], a["block_number"],
                            "trusted: published record")
    if "deep_anchor" in t and "deep" in inp["policy"]:
        da, pd = t["deep_anchor"], inp["policy"]["deep"]
        C = pd["chain_id"]
        F.add(("tx", C, da["tx_hash"], "blockNumber"), da["block_number"], "DEEP_ANCHOR", "trusted: target locator")
        F.add(("tx", C, da["tx_hash"], "blockHash"), da["block_hash"], "DEEP_ANCHOR", "trusted: target locator")
        F.add(("blk", C, da["block_number"], "hash"), da["block_hash"], "DEEP_ANCHOR", "trusted: target locator")
        F.add(("bh", C, da["block_hash"], "number"), da["block_number"], "DEEP_ANCHOR", "trusted: target locator")
        F.add(("tx", C, da["tx_hash"], "to"), pd["contract"], "DEEP_ANCHOR", "trusted: policy contract")
        F.add(("tx", C, da["tx_hash"], "from"), pd["sender"], "DEEP_ANCHOR", "trusted: policy sender")
    if inp["m1"] is not None:
        C = inp["policy"]["settlement"]["chain_id"]
        for tx in inp["m1"]["transactions"]:
            r = tx.get("receipt", {})
            o = f"trusted: M1 file {tx['tx_id']}"
            if "tx_hash" not in tx:
                continue
            T = tx["tx_hash"]
            if "block_number" in r:
                F.add(("tx", C, T, "blockNumber"), r["block_number"], "SETTLEMENT_REFERENCE", o)
            if "block_hash" in r:
                F.add(("tx", C, T, "blockHash"), r["block_hash"], "SETTLEMENT_REFERENCE", o)
                if "block_number" in r:
                    F.add(("blk", C, r["block_number"], "hash"), r["block_hash"], "SETTLEMENT_REFERENCE", o)
                    F.add(("bh", C, r["block_hash"], "number"), r["block_number"], "SETTLEMENT_REFERENCE", o)
            for k in ("from", "to"):
                if k in tx:
                    F.add(("tx", C, T, k), tx[k], "SETTLEMENT_REFERENCE", o)
            if "status" in r:
                F.add(("rc", C, T, "status"), int(r["status"], 16), "SETTLEMENT_REFERENCE", o)
            if "contract_address" in r:
                F.add(("rc", C, T, "contractAddress"), r["contract_address"], "SETTLEMENT_REFERENCE", o)
            if "log_count" in r:
                F.add(("rc", C, T, "logs"), r["log_count"], "SETTLEMENT_REFERENCE", o)
            if "type" in tx:
                F.add(("rc", C, T, "type"), tx["type"], "SETTLEMENT_REFERENCE", o)
        by_id = {tx["tx_id"]: tx for tx in inp["m1"]["transactions"]}
        for dep in t["settlement_reference"]["deposits"]:
            F.add(("tx", C, dep["terminal_tx"], "blockNumber"), dep["terminal_block"], "SETTLEMENT_REFERENCE",
                  f"trusted: target deposit {dep['deposit_id']}")
            # the M1 anchor log the deposit names, as the M1 file and the target state it, at its position
            anc = by_id[dep["m1_anchor"]]
            a1, r = anc["anchor"], anc["receipt"]
            add_trusted_log(F, "SETTLEMENT_REFERENCE", C, anc["tx_hash"], r.get("block_hash"), dep["anchor_log_index"],
                            inp["policy"]["settlement"]["m1_anchor_deployment"]["contract"],
                            ["0x" + kec(a1["preimage_utf8"].encode("utf-8")).hex(), a1["meta"], a1["who"]], None, r["block_number"],
                            f"trusted: M1 file {dep['m1_anchor']} and target deposit {dep['deposit_id']}")
    bad = F.conflicts()
    if bad:
        raise InputError("the trusted inputs disagree with each other: " + key_text(bad[0][0]))


class Once:
    """a source that asks each (method, params) once: a repeated call gets the first outcome and is not logged again"""
    def __init__(self, src):
        self.src, self.seen = src, {}

    @property
    def log(self):
        return self.src.log

    def call(self, method, params):
        k = (method, json.dumps(params, sort_keys=True))
        if k not in self.seen:
            try:
                self.seen[k] = ("ok", self.src.call(method, params))
            except m3.RpcInvalid as e:
                self.seen[k] = ("invalid", e)
            except m3.RpcUnavailable as e:
                self.seen[k] = ("unavailable", e)
        st, v = self.seen[k]
        if st == "ok":
            return copy.deepcopy(v)
        raise v


# ------------------------------------------------------------------ result, console, delivery
TRUST = ("The RPC sources are trusted for chain membership, block contents, finality and contract state. Sources are counted by "
         "URL: two URLs may be one operator, and no answer is a consensus proof. A replay shows what the recording holds, not what "
         "the chain holds now. What a verdict claims, and what it does not, is docs/VERIFICATION_GUIDE.md section 2 and 6.")


def own_sha256():
    return sha(read_file(os.path.abspath(__file__), "this program")[0])


def show(result, verbose):
    L = [f"FidoMota M4 verifier {result['program']} (sha256 {result['program_sha256']})",
         f"profile {result['command']['profile']}  target {result['inputs']['target_sha256'][:16]}...  "
         f"trust policy {result['inputs']['policy_id']} ({result['inputs']['policy_sha256'][:16]}...)  mode {result['mode']}"]
    if result["mode"] == "replay":
        L.append(f"replayed file sha256 {result['inputs']['recording']['file_sha256']} (recorded {result['inputs']['recording']['recorded_mode']})")
    for sec, urls in result["sources"].items():
        if urls:
            L.append(f"{sec} sources: {', '.join(urls)}")
    for ch in result["checks"]:
        extra = f" (M3 verdict {ch['m3_verdict']})" if "m3_verdict" in ch else ""
        L.append(f"\n[{ch['verdict']}] {ch['check']}{extra}: {ch['reason']}")
        for x in ch.get("contradictions", [])[: None if verbose else 8]:
            L.append(f"    contradiction: {x}")
        for x in ch.get("defects", [])[: None if verbose else 5]:
            L.append(f"    defect: {x}")
        for x in ch.get("gaps", []):
            L.append(f"    not established: {x}")
        for s in ch.get("sources", []):
            if "m3_status" in s:
                L.append(f"    source {s['rpc']}: M3 status {s['m3_status']}")
                continue
            bad = [i for i in s["items"] if i["status"] != "ok"]
            L.append(f"    source {s['rpc']}: {len(s['items']) - len(bad)}/{len(s['items'])} items established")
            for i in (s["items"] if verbose else bad):
                L.append(f"      [{i['status']}]{' (supplementary)' if i['supplementary'] else ''} {i['item']}"
                         + (f": {i['detail']}" if i["detail"] else ""))
    L.append("\ndomains: " + ", ".join(f"{k} {v}" for k, v in result["domains"].items()))
    if "settlement_batch_relation" in result:
        r = result["settlement_batch_relation"]
        L.append(f"settlement-batch relation: {r['status']}" + (f" ({r['cause']})" if "cause" in r else "")
                 + " (FULL says both scopes were verified; it never says that the batch was settled)")
    L.append(f"OVERALL {result['verdict']} (exit {result['exit_code']})")
    return "\n".join(L) + "\n"


def write_new(path, data):
    """write data to a new file at path: a temporary file beside it, fsync, then rename into place"""
    d = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".partial", dir=d)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if os.path.lexists(path):
        raise OSError(f"{path} appeared during the run; not overwritten")
    os.rename(tmp, path)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(message)


def build_parser():
    p = _Parser(prog="fidomota_verify.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    v = sub.add_parser("verify", allow_abbrev=False)
    v.add_argument("--profile", required=True, choices=sorted(PROFILES))
    v.add_argument("--target", required=True)
    v.add_argument("--policy", required=True)
    v.add_argument("--reverifier-build")
    v.add_argument("--rpc-arc", action="append")
    v.add_argument("--rpc-sepolia", action="append")
    v.add_argument("--replay")
    v.add_argument("--out-json")
    v.add_argument("--save-responses")
    v.add_argument("--timeout", type=int)
    v.add_argument("--verbose", action="store_true")
    b = sub.add_parser("build-reverifier", allow_abbrev=False)
    b.add_argument("--policy", required=True)
    b.add_argument("--out", required=True)
    sub.add_parser("selftest", allow_abbrev=False)
    return p


ONCE = ("--profile", "--target", "--policy", "--reverifier-build", "--replay", "--out-json", "--save-responses", "--timeout")


def plan(a, argv):
    """every rule decidable from the command and its files, before anything runs: -> (inputs, sources, recording meta)"""
    for o in ONCE:
        if sum(1 for x in argv if x == o or x.startswith(o + "=")) > 1:
            raise InputError(f"{o} given more than once")
    checks = PROFILES[a.profile]
    uses = {"--reverifier-build": "RECEIPT" in checks, "--rpc-sepolia": "DEEP_ANCHOR" in checks,
            "--rpc-arc": "FAST_ANCHOR" in checks or "SETTLEMENT_REFERENCE" in checks}
    for o, used in uses.items():
        if getattr(a, o[2:].replace("-", "_")) is not None and not used:
            raise InputError(f"{o}: profile {a.profile} does not use it")
    if a.timeout is not None and not 1 <= a.timeout <= 600:
        raise InputError("--timeout: whole seconds from 1 to 600 are required")
    if a.timeout is not None and a.replay is not None:
        raise InputError("--timeout: a replay makes no network call")
    outs = [x for x in (a.out_json, a.save_responses) if x is not None]
    if len({os.path.abspath(x) for x in outs}) != len(outs):
        raise InputError("--out-json and --save-responses must name different files")
    for x in outs:
        if os.path.lexists(x):
            raise InputError(f"{x}: already exists (an output file is never overwritten)")
        if not os.path.isdir(os.path.dirname(os.path.abspath(x))):
            raise InputError(f"{x}: its directory does not exist")
    for urls in (a.rpc_arc, a.rpc_sepolia):
        if urls is not None:
            m3.validate_rpc_urls(urls)
    inp = load_inputs(a.target, a.policy, a.profile)
    performed = [c for c in checks if all(s in inp["target"] for s in NEEDS[c])]
    rec, meta = None, None
    if a.replay is not None:
        raw = read_file(a.replay, "responses file")[0]
        rec, mode = parse_recording(raw)
        meta = {"file_sha256": sha(raw), "recorded_mode": mode}
        inp["file_list"].append(inventory("replayed responses", a.replay, raw))
    sources = {}
    for cid, sec, given, default in (("FAST_ANCHOR", "fast", a.rpc_arc, DEFAULT_ARC), ("DEEP_ANCHOR", "deep", a.rpc_sepolia, DEFAULT_SEPOLIA),
                                     ("SETTLEMENT_REFERENCE", "settlement", a.rpc_arc, DEFAULT_ARC)):
        if cid not in performed:
            continue
        if rec is None:
            urls = list(given or default)
            to = a.timeout or 20
            sources[sec] = (urls, (lambda u, to=to: Rpc(u, timeout=to)) if sec != "fast" else (lambda u, to=to: m3.Source(u, timeout=to)))
        else:
            sources[sec] = replay_source(rec, sec, given)
            if not sources[sec][0]:
                raise InputError(f"responses file: no source in section {sec!r}, which {cid} reads")
    return inp, {k: (u, mk if k == "fast" else (lambda url, mk=mk: Once(mk(url)))) for k, (u, mk) in sources.items()}, meta


def replay_source(rec, sec, given=None):
    """(urls, make): the given URLs, or every URL the recording holds for this section; each answers from its own calls"""
    table = {u: calls for u, calls in rec[sec]}
    return (list(given) if given else list(table)), (lambda u: ReplaySource(table.get(u, [])))


def cmd_verify(a, argv):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        inp, sources, meta = plan(a, argv)
    except InputError as e:
        print(f"INPUT ERROR: {e}")
        return 3
    try:
        result, recording = run(inp, a.profile, a.reverifier_build, sources)
        prog_raw = read_file(os.path.abspath(__file__), "this program")[0]
        prog = sha(prog_raw)
        # the program files this run read are inputs too (guide 10.2): this program, the pinned M3 module, the M1 module it loads
        inp["file_list"] += [inventory("program", os.path.abspath(__file__), prog_raw), inventory("M3 module", M3_FILE, M3_RAW),
                             inventory("M1 module (loaded by M3)", m3.M1_FILE, read_file(m3.M1_FILE, "M1 module")[0])]
        result = {"type": RESULT_TYPE, "program": VERSION, "program_sha256": prog, "m3_sha256": M3_SHA256,
                  "command": {"argv": list(argv), "profile": a.profile},
                  "inputs": {"target_sha256": inp["target_sha256"], "policy_sha256": inp["policy_sha256"],
                             "policy_id": inp["policy"]["policy_id"], "files": inp["file_list"], "recording": meta},
                  "mode": "replay" if meta else "live", "started": started,
                  "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "sources": {k: u for k, (u, _) in sources.items()}, **result, "trust": TRUST, "saved_responses_sha256": None}
        saved = None
        if a.save_responses:
            saved = (json.dumps({"type": RECORDING_TYPE, "execution_mode": "replay" if meta else "live",
                                 "replayed_from_sha256": meta["file_sha256"] if meta else None, **recording},
                                indent=1, sort_keys=True) + "\n").encode()
            result["saved_responses_sha256"] = sha(saved)
        report = show(result, a.verbose)
        doc = (json.dumps(result, indent=1, sort_keys=True) + "\n").encode()
    except KeyboardInterrupt:
        sys.stderr.write("VERDICT INCOMPLETE: interrupted; no result was delivered (exit 2)\n")
        return 2
    except Exception as e:  # an internal error is never a verdict
        sys.stderr.write(f"VERDICT INCOMPLETE: internal error ({type(e).__name__}: {str(e)[:300]}); no result was delivered (exit 2)\n")
        return 2
    written = []
    try:
        if saved is not None:
            write_new(a.save_responses, saved)
            written.append(a.save_responses)
        if a.out_json:
            write_new(a.out_json, doc)
            written.append(a.out_json)
        sys.stdout.flush()
        data = report.encode("utf-8")
        while data:  # straight to the descriptor: nothing stays buffered to be written (or to fail) after the verdict
            data = data[os.write(sys.stdout.fileno(), data):]
    except (OSError, ValueError, KeyboardInterrupt) as e:
        for x in written:  # a file of a run whose result was not delivered is set aside, never left as a result
            try:
                os.rename(x, x + ".undelivered")
            except OSError:
                pass
        try:
            sys.stderr.write(f"VERDICT INCOMPLETE: the result could not be delivered ({type(e).__name__}: {e}); "
                             f"files set aside as *.undelivered: {written} (exit 2)\n")
        except OSError:
            pass
        return 2
    return result["exit_code"]


# ------------------------------------------------------------------ build-reverifier
BUILD_ENV = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "CARGO_HOME", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN", "CARGO_NET_OFFLINE",
             "CARGO_NET_RETRY", "CARGO_HTTP_TIMEOUT", "CARGO_REGISTRIES_CRATES_IO_PROTOCOL", "http_proxy", "https_proxy",
             "HTTP_PROXY", "HTTPS_PROXY", "no_proxy", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR")


def _build_env():
    env = {k: os.environ[k] for k in BUILD_ENV if k in os.environ}
    env["CARGO_HOME"] = os.path.realpath(env.get("CARGO_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".cargo"))
    return env


def _config_files(start, env):
    """files that could configure the build: .cargo/config(.toml) and rust-toolchain(.toml) in start and above it
    (physical path), config(.toml) in CARGO_HOME. -> (number of places checked, files found)"""
    places, d = [], os.path.realpath(start)
    while True:
        places += [os.path.join(d, ".cargo", "config.toml"), os.path.join(d, ".cargo", "config"),
                   os.path.join(d, "rust-toolchain.toml"), os.path.join(d, "rust-toolchain")]
        if os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    places += [os.path.join(env["CARGO_HOME"], "config.toml"), os.path.join(env["CARGO_HOME"], "config")]
    return len(places), [x for x in places if os.path.lexists(x)]


def cmd_build_reverifier(a):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        p_raw = read_file(a.policy, "trust policy file")[0]
        pol = validate_policy(parse_json(p_raw, "trust policy file"))
        if "receipt" not in pol:
            raise InputError("trust policy: section 'receipt' (it pins the re-verifier source) is required")
        rv = pol["receipt"]["reverifier"]
        src_dir = _resolve(os.path.dirname(os.path.abspath(a.policy)), rv["source_dir"], "receipt.reverifier.source_dir")
        sources = {}
        for rel, want in sorted(rv["source_files"].items()):
            raw = read_release_file(_resolve(src_dir, rel, f"re-verifier source {rel}"), f"re-verifier source {rel}")
            if sha(raw) != want:
                raise InputError(f"re-verifier source {rel}: SHA-256 {sha(raw)} is not the trust-policy pin; nothing was built")
            sources[rel] = raw
        out = os.path.abspath(a.out)
        if os.path.lexists(out):
            raise InputError(f"--out {a.out}: already exists; a build goes into a NEW directory")
        if not os.path.isdir(os.path.dirname(out)):
            raise InputError(f"--out {a.out}: its parent directory does not exist")
        out = os.path.join(os.path.realpath(os.path.dirname(out)), os.path.basename(out))
        repo = os.path.realpath(os.path.dirname(RELEASE_ROOT))
        if out.startswith(repo + os.sep):
            raise InputError(f"--out {a.out}: inside the release ({repo}); build outside it")
        env = _build_env()
        _, found = _config_files(os.path.dirname(out), env)
        if found:
            raise InputError("files that could configure the build: " + ", ".join(found) + "; build where there are none "
                             "(set CARGO_HOME to an empty directory); nothing was built")
        os.mkdir(out, 0o700)
        os.chmod(out, 0o700)
    except InputError as e:
        print(f"INPUT ERROR: {e}")
        return 3
    except OSError as e:
        print(f"INPUT ERROR: --out {a.out}: {e}")
        return 3
    record = os.path.join(out, BUILD_RECORD)
    try:
        src = os.path.join(out, "source")
        for rel, raw in sources.items():
            dst = os.path.join(src, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
            with open(dst, "xb") as f:
                f.write(raw)
        env["CARGO_TARGET_DIR"] = os.path.join(out, "target")
        n, found = _config_files(src, env)
        if found or os.path.realpath(src) != src:
            raise RuntimeError("files that could configure the build appeared, or the directory moved: " + ", ".join(found))
        print(f"FidoMota re-verifier build ({VERSION}) started {started}")
        print(f"trust policy {pol['policy_id']} (sha256 {sha(p_raw)}); pinned source: " + ", ".join(f"{k} {v[:16]}..." for k, v in sorted(rv['source_files'].items())))
        tool = {}
        for name, cmd in (("rustc", ["rustc", "-vV"]), ("cargo", ["cargo", "-V"])):
            t = subprocess.run(cmd, cwd=src, env=env, capture_output=True, encoding="utf-8", errors="replace")
            if t.returncode != 0:
                raise RuntimeError(f"{' '.join(cmd)} exited {t.returncode}")
            tool[name] = t.stdout.strip().splitlines()[0]
        print(f"toolchain {tool['rustc']}; {tool['cargo']}; no build configuration file in {n} places checked")
        print("running cargo build --release --locked (crates from the registry, pinned by Cargo.lock)")
        sys.stdout.flush()
        b = subprocess.run(["cargo", "build", "--release", "--locked", "--manifest-path", os.path.join(src, "Cargo.toml")], cwd=src, env=env)
        if b.returncode != 0:
            raise RuntimeError(f"cargo build exited {b.returncode}")
        _, found = _config_files(src, env)
        if found or os.path.realpath(src) != src:
            raise RuntimeError("files that could configure the build appeared during it: " + ", ".join(found))
        for rel in sources:
            if sha(read_file(os.path.join(src, *rel.split("/")), rel)[0]) != rv["source_files"][rel]:
                raise RuntimeError(f"the source copy {rel} changed during the build")
        data = read_file(os.path.join(out, "target", "release", rv["binary_name"]), "cargo output", MAX_BINARY_BYTES)[0]
        if not data:
            raise RuntimeError("cargo output is empty")
        wfd = os.open(os.path.join(out, BUILD_BINARY), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(wfd, view):]
            os.fsync(wfd)
            os.fchmod(wfd, 0o500)
            st = os.fstat(wfd)
        finally:
            os.close(wfd)
        if sha(read_file(os.path.join(out, BUILD_BINARY), "binary")[0]) != sha(data):
            raise RuntimeError("the binary written differs from the cargo output")
        rec = {"type": BUILD_RECORD_TYPE, "builder": VERSION, "builder_sha256": own_sha256(), "trust_policy_sha256": sha(p_raw),
               "source_files": dict(sorted(rv["source_files"].items())), "binary_name": rv["binary_name"], "binary_sha256": sha(data),
               "binary_bytes": len(data), "file_identity": {"st_dev": st.st_dev, "st_ino": st.st_ino, "st_ctime_ns": st.st_ctime_ns},
               "toolchain": tool, "configuration_files_checked": n, "configuration_files_found": [], "build_directory": src,
               "cargo_home": env["CARGO_HOME"], "started": started, "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        rfd, tmp = tempfile.mkstemp(prefix="." + BUILD_RECORD + ".", dir=out)
        with os.fdopen(rfd, "w", encoding="utf-8") as f:
            f.write(json.dumps(rec, indent=1, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), 0o400)
        os.rename(tmp, record)  # written last: a directory without it is not a build
        dfd = os.open(out, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except (Exception, KeyboardInterrupt) as e:
        if os.path.lexists(record):  # a failed build is withdrawn: its record is renamed, so the directory is no build
            try:
                os.rename(record, record + ".withdrawn")
            except OSError:
                print(f"THE BUILD RECORD {record} COULD NOT BE WITHDRAWN: do not use {out}")
        print(f"REVERIFIER NOT BUILT: {type(e).__name__}: {str(e)[:300]}; {out} holds no build record (RECEIPT will not run it)")
        return 2
    print(f"binary sha256 {rec['binary_sha256']} ({len(data)} bytes); build record {record}")
    print(f"REVERIFIER BUILT: use --reverifier-build {a.out}")
    return 0


# ------------------------------------------------------------------ selftest (offline, fixed vectors from the guide)
def cmd_selftest(_a):
    ok = True

    def t(name, got, want):
        nonlocal ok
        good = got == want
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] {name}" + ("" if good else f": {got} != {want}"))
    t("Keccak-256 of the empty string", kec(b"").hex(), "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
    t("BLAKE3-256 of the empty input", m3.blake3(b"").hex(), "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262")
    leaves = [bytes.fromhex(x) for x in ("bf8e22e7c2b429e17846ffe4e8906205eca1ddb0564931bb533cc2e6cc9b0651",
                                         "7da172460e178458445b7492fa15fe0f1198501e20c181db7b1fe4100a1629b2",
                                         "96a48e823e2715a645f9e17cc67f6c416b6fc17442c6f3c7d25dd42da45ba9b4")]
    t("BLAKE3(leaf0 || leaf1) (guide section 5)", m3.blake3_pair(leaves[0], leaves[1]).hex(), "f02b65a4b2f22ec047397fd2ef5d54992c345b31a159170471129cea34eb6fad")
    t("BLAKE3(leaf2 || leaf2): odd last node paired with itself", m3.blake3_pair(leaves[2], leaves[2]).hex(),
      "ec31cb2f004d61b6f6172365be43db9c4f7cc9e7666296e6f7bae49a13afaed7")
    root = m3.merkle_root(leaves).hex()
    t("batch 5643 root from its three leaves", root, "806d46257edb14f5bb7123fb7fa27d7b191d027cba279309e1b14e70e5566a8e")
    t("a single node is its own root", m3.merkle_root([leaves[0]]).hex(), leaves[0].hex())
    pol = {"receipt": {"verifier_program_hash": "29ed94405f9e722f8aed9304feaa8be295c7886aa90bd4680fbfebfa77ffe015",
                       "journal_policy": {"hash_world_code": 2, "lane_code": 2, "record_version": 2}}}
    t("batch 5643 journal SHA-256 (109 bytes)", sha(expected_journal(pol, root, root)), "eddbd05339e513a50f373407a2e23885e46eb430bdeee3c9480c93d67b5b3ba4")
    t("canonical JSON", canonical_json({"b": 1, "a": ["é", {"d": None, "c": True}]}).decode(), '{"a":["é",{"c":true,"d":null}],"b":1}')
    t("ZkReceiptAnchored topic0", sig_topic(EV_SIG), "0x60164b0ee37c39b7ac75d90a3579d4b2842e0b275af5f67082412ae77944aa2d")
    t("anchor(bytes32,bytes32) selector", selector("anchor(bytes32,bytes32)"), "0x" + m3.ANCHOR_SELECTOR)
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    argv = sys.argv[1:]
    try:
        a = build_parser().parse_args(argv)
    except InputError as e:
        print(f"INPUT ERROR: {e}")
        return 3
    if a.cmd == "verify":
        return cmd_verify(a, argv[1:])
    if a.cmd == "build-reverifier":
        return cmd_build_reverifier(a)
    return cmd_selftest(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as e:  # never a verdict code for an error
        try:
            sys.stderr.write(f"VERDICT INCOMPLETE: internal error ({type(e).__name__}); no result was delivered (exit 2)\n")
        except Exception:
            pass
        sys.exit(2)
