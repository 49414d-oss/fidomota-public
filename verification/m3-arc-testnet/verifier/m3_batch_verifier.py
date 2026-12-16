#!/usr/bin/env python3
"""FidoMota Circle Arc Grant M3 - public batch re-verifier.

Recomputes a MerklePress batch root from the leaf slots of a batch file's
72-byte records and compares it, byte for byte, with the root of the batch's
Arc Testnet anchor event as served by the chosen public JSON-RPC endpoint(s).
No operational database and no stored root value are used.

What a successful result means, and only this: the root recomputed from the
leaf slots (bytes 24..55) of the given file, under the MerklePress pair rule,
equals the anchor root observed on the chosen RPC endpoint(s). Chain membership
and finality are as reported by those endpoints.

* Python standard library only (run and tested with Python 3.13.3; other
  versions not tested). BLAKE3 is implemented below and self-tested against
  the official BLAKE3 test vectors.
* Reuses the published M1 verifier (m1_public_verifier.py, pinned by SHA-256)
  for Keccak-256 and its stored-block brotli decoder. The JSON-RPC client here
  sends read methods only and checks each response envelope (jsonrpc, id,
  result xor error).

Usage:
  python3 -I -B m3_batch_verifier.py selftest
  python3 -I -B m3_batch_verifier.py verify BATCH_DIR [--expected FILE] [--rpc URL ...]
                                         [--out-json FILE] [--save-responses FILE]
  python3 -I -B m3_batch_verifier.py negative BATCH_DIR --responses FILE [--expected FILE]
      regression controls run on the bundled 5643 recording (output/verify_5643.rpc_responses.json):
      its answers with injected faults, plus malformed JSON-RPC bodies and malformed,
      repeated or inconsistent inputs; every case must reach its expected verdict.
      Other recordings are not a supported input.

Verdicts / exit codes (verify):
  0 PASS          the roots match, and every check ran and passed on every source
                  contacted (no source, datum or check missing or malformed)
  4 PASS_REDUCED  the roots match and nothing failed, at least one source supplied the
                  full minimum anchor evidence, but some checks could not be run (a source
                  or datum was unavailable or malformed). The unchecked items are listed.
  1 REJECT        the roots differ; the batch file is invalid; a listed check fails on a
                  well-formed response; sources disagree; or a value differs from --expected
  2 INCOMPLETE    nothing failed, but no source supplied the minimum anchor evidence
  3               usage or input error: a malformed or unreadable descriptor, segment file,
                  expected file or responses file, a malformed or repeated --rpc URL, an option
                  given twice, an output file that cannot be created. Raised before any RPC call.

What is checked is the list in the package README ("What is checked"); that list is the
whole of what this verifier guarantees.
"""
import argparse, gzip, hashlib, importlib.util, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
M1_FILE = os.path.join(HERE, "m1_public_verifier.py")
# SHA-256 of verification/m1-arc-testnet/verifier/m1_public_verifier.py as published for M1.
M1_SHA256 = "48dc0b21ebdd5cd95836793d4b522331dcb06bf10c095c35ca2e5194776d42fe"


def _load_m1():
    """The pinned M1 verifier is loaded only if its SHA-256 is the pinned value. Otherwise nothing
    runs and the exit code is 3, as for an input error (exit 1 would read as REJECT)."""
    try:
        with open(M1_FILE, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
    except OSError as e:
        print(f"INPUT ERROR: M1 verifier module cannot be read ({e}); nothing was run")
        sys.exit(3)
    if got != M1_SHA256:
        print(f"INPUT ERROR: M1 verifier module sha256 {got} != pinned {M1_SHA256}; not loaded, nothing was run")
        sys.exit(3)
    spec = importlib.util.spec_from_file_location("m1_public_verifier", M1_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # runs the M1 Keccak-256 self-test at import
    return mod


m1 = _load_m1()

# ------------------------------------------------------------------ constants
ARC_CHAIN_ID = 5042002
ANCHOR_CONTRACT = "0x19fcc7ee063349051441ca89dc9dc894ffa457d2"   # MotionGateAnchorV0 (M1 package)
ANCHOR_CODE_SHA256 = "298af41a62f9a192a64c4b159b27b4d9e590cdba3d9eae1350696d3dcb5f1363"
ANCHOR_SELECTOR = "a21f3c6a"                                      # anchor(bytes32,bytes32)
ANCHORED_TOPIC0 = m1.keccak256(b"Anchored(bytes32,bytes32,address,uint256)").hex()

# MerklePress native batch format (record_version 2 = blake3_v1 hash world)
RECORD_SIZE = 72
LEAF_OFFSET, LEAF_SIZE = 24, 32
VERSION_OFFSET = 62
RECORD_VERSION_BLAKE3 = 2
LEAF_ALGO = "blake3_v1"
MERKLE_ALGO = "blake3_pair_concat_hex_v1"

# ------------------------------------------------------------------ BLAKE3 (hash mode)
_IV = [0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19]
_PERM = [2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8]
_CHUNK_START, _CHUNK_END, _PARENT, _ROOT = 1, 2, 4, 8
_CHUNK_LEN, _BLOCK_LEN = 1024, 64
_W = 0xFFFFFFFF


def _rotr(x, n):
    return ((x >> n) | (x << (32 - n))) & _W


def _g(s, a, b, c, d, x, y):
    s[a] = (s[a] + s[b] + x) & _W; s[d] = _rotr(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & _W;     s[b] = _rotr(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b] + y) & _W; s[d] = _rotr(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & _W;     s[b] = _rotr(s[b] ^ s[c], 7)


def _compress(cv, m, counter, block_len, flags):
    s = list(cv) + _IV[:4] + [counter & _W, (counter >> 32) & _W, block_len, flags]
    m = list(m)
    for r in range(7):
        _g(s, 0, 4, 8, 12, m[0], m[1]);   _g(s, 1, 5, 9, 13, m[2], m[3])
        _g(s, 2, 6, 10, 14, m[4], m[5]);  _g(s, 3, 7, 11, 15, m[6], m[7])
        _g(s, 0, 5, 10, 15, m[8], m[9]);  _g(s, 1, 6, 11, 12, m[10], m[11])
        _g(s, 2, 7, 8, 13, m[12], m[13]); _g(s, 3, 4, 9, 14, m[14], m[15])
        if r < 6:
            m = [m[i] for i in _PERM]
    for i in range(8):
        s[i] ^= s[i + 8]
        s[i + 8] ^= cv[i]
    return s


def _words(block):
    block = block + b"\x00" * (_BLOCK_LEN - len(block))
    return [int.from_bytes(block[4 * i:4 * i + 4], "little") for i in range(16)]


class _Output:
    def __init__(self, cv, words, counter, block_len, flags):
        self.cv, self.words, self.counter, self.block_len, self.flags = cv, words, counter, block_len, flags

    def chaining_value(self):
        return _compress(self.cv, self.words, self.counter, self.block_len, self.flags)[:8]

    def root_bytes32(self):
        s = _compress(self.cv, self.words, 0, self.block_len, self.flags | _ROOT)
        return b"".join(w.to_bytes(4, "little") for w in s[:8])


def _chunk_output(data, counter):
    cv, blocks = list(_IV), [data[i:i + _BLOCK_LEN] for i in range(0, len(data), _BLOCK_LEN)] or [b""]
    for i, blk in enumerate(blocks[:-1]):
        cv = _compress(cv, _words(blk), counter, _BLOCK_LEN, _CHUNK_START if i == 0 else 0)[:8]
    flags = _CHUNK_END | (_CHUNK_START if len(blocks) == 1 else 0)
    return _Output(cv, _words(blocks[-1]), counter, len(blocks[-1]), flags)


def _parent_output(left_cv, right_cv):
    return _Output(list(_IV), list(left_cv) + list(right_cv), 0, _BLOCK_LEN, _PARENT)


def blake3(data: bytes) -> bytes:
    """BLAKE3 hash mode, 32-byte output (port of the BLAKE3 reference implementation)."""
    chunks = [data[i:i + _CHUNK_LEN] for i in range(0, len(data), _CHUNK_LEN)] or [b""]
    stack = []
    for n, chunk in enumerate(chunks[:-1]):
        cv, total = _chunk_output(chunk, n).chaining_value(), n + 1
        while total & 1 == 0:
            cv = _parent_output(stack.pop(), cv).chaining_value()
            total >>= 1
        stack.append(cv)
    out = _chunk_output(chunks[-1], len(chunks) - 1)
    while stack:
        out = _parent_output(stack.pop(), out.chaining_value())
    return out.root_bytes32()


# Official BLAKE3 test vectors (test_vectors/test_vectors.json of the BLAKE3 project,
# CC0-1.0): input = bytes(i % 251 for i in range(len)), hash mode, first 32 output bytes.
_B3_VECTORS = [
    (0, "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262"),
    (1, "2d3adedff11b61f14c886e35afa036736dcd87a74d27b5c1510225d0f592e213"),
    (2, "7b7015bb92cf0b318037702a6cdd81dee41224f734684c2c122cd6359cb1ee63"),
    (3, "e1be4d7a8ab5560aa4199eea339849ba8e293d55ca0a81006726d184519e647f"),
    (4, "f30f5ab28fe047904037f77b6da4fea1e27241c5d132638d8bedce9d40494f32"),
    (5, "b40b44dfd97e7a84a996a91af8b85188c66c126940ba7aad2e7ae6b385402aa2"),
    (6, "06c4e8ffb6872fad96f9aaca5eee1553eb62aed0ad7198cef42e87f6a616c844"),
    (7, "3f8770f387faad08faa9d8414e9f449ac68e6ff0417f673f602a646a891419fe"),
    (8, "2351207d04fc16ade43ccab08600939c7c1fa70a5c0aaca76063d04c3228eaeb"),
    (63, "e9bc37a594daad83be9470df7f7b3798297c3d834ce80ba85d6e207627b7db7b"),
    (64, "4eed7141ea4a5cd4b788606bd23f46e212af9cacebacdc7d1f4c6dc7f2511b98"),
    (65, "de1e5fa0be70df6d2be8fffd0e99ceaa8eb6e8c93a63f2d8d1c30ecb6b263dee"),
    (127, "d81293fda863f008c09e92fc382a81f5a0b4a1251cba1634016a0f86a6bd640d"),
    (128, "f17e570564b26578c33bb7f44643f539624b05df1a76c81f30acd548c44b45ef"),
    (129, "683aaae9f3c5ba37eaaf072aed0f9e30bac0865137bae68b1fde4ca2aebdcb12"),
    (1023, "10108970eeda3eb932baac1428c7a2163b0e924c9a9e25b35bba72b28f70bd11"),
    (1024, "42214739f095a406f3fc83deb889744ac00df831c10daa55189b5d121c855af7"),
    (1025, "d00278ae47eb27b34faecf67b4fe263f82d5412916c1ffd97c8cb7fb814b8444"),
    (2048, "e776b6028c7cd22a4d0ba182a8bf62205d2ef576467e838ed6f2529b85fba24a"),
    (2049, "5f4d72f40d7a5f82b15ca2b2e44b1de3c2ef86c426c95c1af0b6879522563030"),
    (3072, "b98cb0ff3623be03326b373de6b9095218513e64f1ee2edd2525c7ad1e5cffd2"),
    (3073, "7124b49501012f81cc7f11ca069ec9226cecb8a2c850cfe644e327d22d3e1cd3"),
    (4096, "015094013f57a5277b59d8475c0501042c0b642e531b0a1c8f58d2163229e969"),
    (4097, "9b4052b38f1c5fc8b1f9ff7ac7b27cd242487b3d890d15c96a1c25b8aa0fb995"),
    (5120, "9cadc15fed8b5d854562b26a9536d9707cadeda9b143978f319ab34230535833"),
    (5121, "628bd2cb2004694adaab7bbd778a25df25c47b9d4155a55f8fbd79f2fe154cff"),
    (6144, "3e2e5b74e048f3add6d21faab3f83aa44d3b2278afb83b80b3c35164ebeca205"),
    (6145, "f1323a8631446cc50536a9f705ee5cb619424d46887f3c376c695b70e0f0507f"),
    (7168, "61da957ec2499a95d6b8023e2b0e604ec7f6b50e80a9678b89d2628e99ada77a"),
    (7169, "a003fc7a51754a9b3c7fae0367ab3d782dccf28855a03d435f8cfe74605e7817"),
    (8192, "aae792484c8efe4f19e2ca7d371d8c467ffb10748d8a5a1ae579948f718a2a63"),
    (8193, "bab6c09cb8ce8cf459261398d2e7aef35700bf488116ceb94a36d0f5f1b7bc3b"),
    (16384, "f875d6646de28985646f34ee13be9a576fd515f76b5b0a26bb324735041ddde4"),
    (31744, "62b6960e1a44bcc1eb1a611a8d6235b6b4b78f32e7abc4fb4c6cdcce94895c47"),
    (102400, "bc3e3d41a1146b069abffad3c0d44860cf664390afce4d9661f7902e7943e085"),
]


def blake3_pair(left: bytes, right: bytes) -> bytes:
    return blake3(left + right)


def merkle_root(leaves):
    """MerklePress pair rule: BLAKE3(left || right) over raw 32-byte nodes; an odd
    last node is paired with itself; one node is its own root."""
    if not leaves:
        raise ValueError("empty leaf list")
    level = list(leaves)
    while len(level) > 1:
        level = [blake3_pair(level[i], level[i + 1] if i + 1 < len(level) else level[i])
                 for i in range(0, len(level), 2)]
    return level[0]


# ------------------------------------------------------------------ input validation
class InputError(Exception):
    pass


# An option that was not given is None. An option that was given is always read and checked,
# whatever its content: a file holding the JSON value null is not the same as no file.
MAX_JSON_DEPTH = 64


def _json_depth_ok(v, limit=MAX_JSON_DEPTH):
    stack = [(v, 1)]
    while stack:
        x, depth = stack.pop()
        if isinstance(x, (dict, list)):
            if depth > limit:
                return False
            stack.extend((y, depth + 1) for y in (x.values() if isinstance(x, dict) else x))
    return True


def load_json(raw):
    """Strict JSON from bytes: no duplicate object keys (a later value may not replace an
    earlier one), no NaN/Infinity, nesting at most MAX_JSON_DEPTH. Raises ValueError."""
    def pairs(items):
        obj = {}
        for k, val in items:
            if k in obj:
                raise ValueError(f"duplicate object key {k!r}")
            obj[k] = val
        return obj

    def const(c):
        raise ValueError(f"non-JSON constant {c}")
    try:
        v = json.loads(raw, object_pairs_hook=pairs, parse_constant=const)
    except RecursionError:
        raise ValueError(f"nested deeper than {MAX_JSON_DEPTH} levels")
    if not _json_depth_ok(v):
        raise ValueError(f"nested deeper than {MAX_JSON_DEPTH} levels")
    return v


def parse_input_json(raw, what):
    try:
        return load_json(raw)
    except ValueError as e:
        raise InputError(f"{what}: not valid JSON: {e}")


_HEX32 = re.compile(r"^[0-9a-f]{64}$")
_HASH = re.compile(r"^0x[0-9a-f]{64}$")
_ADDR = re.compile(r"^0x[0-9a-f]{40}$")
_QTY = re.compile(r"^0x(0|[1-9a-f][0-9a-f]*)$")
_DATA = re.compile(r"^0x([0-9a-f]{2})*$")
_SEGFILE = re.compile(r"^segment[0-9]+\.evidence\.bin$")
DESCRIPTOR_TYPE = "fidomota.m3.public_batch.v1"
EXPECTED_TYPE = "fidomota.m3.expected.v1"
FORMAT = {"record_size": RECORD_SIZE, "leaf_offset": LEAF_OFFSET, "leaf_size": LEAF_SIZE,
          "version_offset": VERSION_OFFSET, "record_version": RECORD_VERSION_BLAKE3,
          "leaf_hash_algorithm": LEAF_ALGO, "segment_merkle_root_algorithm": MERKLE_ALGO,
          "batch_root_algorithm": MERKLE_ALGO}


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _need(obj, key, test, what, where):
    v = obj.get(key) if isinstance(obj, dict) else None
    if not test(v):
        raise InputError(f"{where}.{key}: {what} required")
    return v


def validate_descriptor(d):
    """Types and required fields. A violation is an input error (exit 3); supported
    values are checked later, where a difference is a REJECT."""
    if not isinstance(d, dict):
        raise InputError("batch.json: top level must be a JSON object")
    s, w = (lambda v: isinstance(v, str) and v != ""), "batch.json"
    if _need(d, "type", s, "string", w) != DESCRIPTOR_TYPE:
        raise InputError(f"batch.json.type must be {DESCRIPTOR_TYPE}")
    _need(d, "batch_ref", s, "string", w)
    _need(d, "batch_slug", s, "string", w)
    fmt = _need(d, "format", lambda v: isinstance(v, dict), "object", w)
    for k, v in FORMAT.items():
        _need(fmt, k, (lambda x, v=v: _int(x)) if _int(v) else s, "integer" if _int(v) else "string", w + ".format")
    _need(d, "segment_count", _int, "integer", w)
    segs = _need(d, "segments", lambda v: isinstance(v, list) and len(v) > 0, "non-empty array", w)
    names = []
    for i, sg in enumerate(segs):
        ws = f"{w}.segments[{i}]"
        if not isinstance(sg, dict):
            raise InputError(f"{ws}: object required")
        _need(sg, "index", _int, "integer", ws)
        _need(sg, "record_count", lambda v: _int(v) and v > 0, "positive integer", ws)
        _need(sg, "file", lambda v: isinstance(v, str) and bool(_SEGFILE.fullmatch(v)), "file name segment<N>.evidence.bin", ws)
        _need(sg, "sha256", lambda v: isinstance(v, str) and bool(_HEX32.fullmatch(v)), "64 lowercase hex", ws)
        names.append(sg["file"])
    if len(set(names)) != len(names):
        raise InputError(f"{w}.segments: each segment file may appear once")
    a = _need(d, "anchor", lambda v: isinstance(v, dict), "object", w)
    _need(a, "chain_id", _int, "integer", w + ".anchor")
    _need(a, "contract", lambda v: isinstance(v, str) and bool(_ADDR.fullmatch(v)), "lowercase 0x address", w + ".anchor")
    _need(a, "tx_hash", lambda v: isinstance(v, str) and bool(_HASH.fullmatch(v)), "lowercase 0x 32-byte hash", w + ".anchor")
    _need(a, "block_number", lambda v: _int(v) and v > 0, "positive integer", w + ".anchor")
    if a["chain_id"] != ARC_CHAIN_ID or a["contract"] != ANCHOR_CONTRACT:
        raise InputError("batch.json.anchor: only the Arc Testnet MotionGateAnchorV0 deployment is supported")
    return d


def validate_rpc_urls(urls):
    """Every --rpc value must be an http(s) URL with a host and no fragment, and no value may
    be given twice. Two values are duplicates only when they are the same string; no URL is
    normalised. Values written differently are different sources, even when they reach the
    same server. A different URL does not mean an independent operator."""
    if not isinstance(urls, list) or not urls:
        raise InputError("--rpc: at least one URL required")
    seen = set()
    for u in urls:
        if not isinstance(u, str) or not re.fullmatch(r"[\x21-\x7e]+", u):
            raise InputError(f"--rpc {u!r}: printable ASCII URL without spaces required")
        try:
            sp = urllib.parse.urlsplit(u)
            sp.port  # a malformed port raises ValueError
        except ValueError as e:
            raise InputError(f"--rpc {u!r}: {e}")
        if sp.scheme.lower() not in ("http", "https") or not sp.hostname or "#" in u:
            raise InputError(f"--rpc {u!r}: http:// or https:// URL with a host and no fragment required")
        if u in seen:
            raise InputError(f"--rpc {u!r}: given more than once")
        seen.add(u)
    return urls


def validate_expected(e, ref):
    if not isinstance(e, dict) or e.get("type") != EXPECTED_TYPE or not isinstance(e.get("batches"), dict):
        raise InputError(f"expected file: object of type {EXPECTED_TYPE} with 'batches' required")
    b = e["batches"].get(ref)
    w = f"expected.batches[{ref}]"
    if not isinstance(b, dict):
        raise InputError(f"{w}: missing")
    _need(b, "batch_slug", lambda v: isinstance(v, str), "string", w)
    _need(b, "record_count", lambda v: _int(v) and v > 0, "positive integer", w)
    _need(b, "segment_roots", lambda v: isinstance(v, list) and v and all(isinstance(x, str) and _HEX32.fullmatch(x) for x in v), "array of 64-hex", w)
    _need(b, "batch_root", lambda v: isinstance(v, str) and bool(_HEX32.fullmatch(v)), "64-hex", w)
    a = _need(b, "anchor", lambda v: isinstance(v, dict), "object", w)
    wa = w + ".anchor"
    for k in ("tx_hash", "block_hash", "meta"):
        _need(a, k, lambda v: isinstance(v, str) and bool(_HASH.fullmatch(v)), "0x 32-byte hash", wa)
    _need(a, "sender", lambda v: isinstance(v, str) and bool(_ADDR.fullmatch(v)), "0x address", wa)
    for k in ("block_number", "log_index", "event_ts"):
        _need(a, k, lambda v: _int(v) and v >= 0, "integer", wa)
    return b


# ------------------------------------------------------------------ recompute (pure)
def _ck(lst, name, ok, expected, observed, required=True):
    lst.append({"name": name, "result": "PASS" if ok else "FAIL", "required": required,
                "expected": expected, "observed": observed})
    return ok


def recompute(desc, files):
    """Returns (checks, batch_root|None, detail). desc must have passed validate_descriptor."""
    checks, detail = [], {"segments": []}
    for k, v in FORMAT.items():
        _ck(checks, f"format.{k}", desc["format"][k] == v, v, desc["format"][k])
    segs = desc["segments"]
    _ck(checks, "batch.segment_count", desc["segment_count"] == len(segs), len(segs), desc["segment_count"])
    roots = []
    for i, sg in enumerate(segs):
        data = files[sg["file"]]
        n = sg["record_count"]
        good = _ck(checks, f"segment[{i}].index", sg["index"] == i, i, sg["index"])
        good &= _ck(checks, f"segment[{i}].size = record_count x {RECORD_SIZE}", len(data) == n * RECORD_SIZE, n * RECORD_SIZE, len(data))
        sha = hashlib.sha256(data).hexdigest()
        good &= _ck(checks, f"segment[{i}].sha256 = batch.json value", sha == sg["sha256"], sg["sha256"], sha)
        recs = [data[o:o + RECORD_SIZE] for o in range(0, len(data) - len(data) % RECORD_SIZE, RECORD_SIZE)]
        versions = sorted({r[VERSION_OFFSET] for r in recs})
        good &= _ck(checks, f"segment[{i}].record_version_bytes", versions == [RECORD_VERSION_BLAKE3], [RECORD_VERSION_BLAKE3], versions)
        if not good or not recs:
            continue
        leaves = [r[LEAF_OFFSET:LEAF_OFFSET + LEAF_SIZE] for r in recs]
        root = merkle_root(leaves)
        roots.append(root)
        detail["segments"].append({"index": i, "record_count": len(recs), "leaves": [x.hex() for x in leaves],
                                   "segment_root": root.hex()})
    if any(c["result"] != "PASS" for c in checks) or len(roots) != len(segs):
        return checks, None, detail
    batch_root = merkle_root(roots)
    detail["batch_root"] = batch_root.hex()
    return checks, batch_root, detail


def check_expected_local(b, desc, detail):
    out = []
    _ck(out, "expected.batch_slug", b["batch_slug"] == desc["batch_slug"], b["batch_slug"], desc["batch_slug"])
    n = sum(s["record_count"] for s in detail["segments"])
    _ck(out, "expected.record_count", b["record_count"] == n, b["record_count"], n)
    sr = [s["segment_root"] for s in detail["segments"]]
    _ck(out, "expected.segment_roots", b["segment_roots"] == sr, b["segment_roots"], sr)
    _ck(out, "expected.batch_root", b["batch_root"] == detail.get("batch_root"), b["batch_root"], detail.get("batch_root"))
    _ck(out, "expected.anchor.tx_hash = batch.json", b["anchor"]["tx_hash"] == desc["anchor"]["tx_hash"], b["anchor"]["tx_hash"], desc["anchor"]["tx_hash"])
    _ck(out, "expected.anchor.block_number = batch.json", b["anchor"]["block_number"] == desc["anchor"]["block_number"], b["anchor"]["block_number"], desc["anchor"]["block_number"])
    return out


# ------------------------------------------------------------------ JSON-RPC (read only)
READ_METHODS = frozenset({"eth_chainId", "eth_getCode", "eth_getTransactionByHash", "eth_getTransactionReceipt",
                          "eth_getBlockByNumber", "eth_getLogs"})
USER_AGENT = "fidomota-m3-batch-verifier/1"


class RpcUnavailable(Exception):
    """transport failure, timeout, or a well-formed JSON-RPC error answer. rpc_code is the
    integer error code of a JSON-RPC error answer, None otherwise."""
    def __init__(self, msg, rpc_code=None):
        super().__init__(msg)
        self.rpc_code = rpc_code


RETRY_RPC_CODE = -32005   # JSON-RPC error code that is retried (limit exceeded); HTTP 429 is the other case


def _retryable(e):
    """the only answers that are retried: HTTP status 429, and a JSON-RPC error whose integer
    code is exactly -32005. Decided on the code, never on the message text."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code == 429
    return isinstance(e, RpcUnavailable) and _int(e.rpc_code) and e.rpc_code == RETRY_RPC_CODE


class RpcInvalid(Exception):
    """the answer is not a well-formed JSON-RPC 2.0 response to this request"""


def decode_body(raw, req_id):
    """HTTP body bytes -> result, under the same strict JSON rules as the input files."""
    try:
        resp = load_json(raw)
    except ValueError as e:
        raise RpcInvalid(f"body is not valid JSON: {e}")
    return parse_envelope(resp, req_id)


def parse_envelope(resp, req_id):
    if not isinstance(resp, dict) or resp.get("jsonrpc") != "2.0" or resp.get("id") != req_id \
            or not isinstance(resp.get("id"), int) or isinstance(resp.get("id"), bool):
        raise RpcInvalid(f"envelope: jsonrpc/id do not match request id {req_id}")
    has_r, has_e = "result" in resp, "error" in resp
    if has_r == has_e:
        raise RpcInvalid("envelope: exactly one of result/error required")
    if has_e:
        err = resp["error"]
        # JSON-RPC 2.0 section 5.1: code (integer) and message (string) are required
        if not isinstance(err, dict) or not _int(err.get("code")) or not isinstance(err.get("message"), str):
            raise RpcInvalid("envelope: malformed error object (integer code and string message required)")
        raise RpcUnavailable(f"rpc error {err['code']} {err['message'][:200]}", rpc_code=err["code"])
    return resp["result"]


class Source:
    """One source instance. Every call is recorded once in self.log, with its final outcome and,
    under "retried", every earlier answer of that call that was retried (HTTP 429, error -32005)."""
    def __init__(self, url, timeout=20, retries=5):
        self.url, self.timeout, self.retries, self.n = url, timeout, retries, 0
        self.log = []  # [method, params, {"ok": result} | {"unavailable": msg} | {"invalid": msg} (+ "retried": [msg])]

    def call(self, method, params):
        if method not in READ_METHODS:
            raise RpcInvalid(f"method {method} is not on the read-only allow list")
        delay, retried = 1.0, []

        def rec(outcome, value):
            out = {outcome: value}
            if retried:
                out["retried"] = list(retried)
            self.log.append([method, params, out])
        for attempt in range(1, self.retries + 1):
            self.n += 1
            body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}).encode()
            req = urllib.request.Request(self.url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                                                  "Accept-Encoding": "identity"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read()
                    enc = r.headers.get("Content-Encoding", "").lower().strip()
                    if enc == "gzip":
                        raw = gzip.decompress(raw)
                    elif enc == "br":
                        raw = m1.brotli_stored_decode(raw)
                    elif enc not in ("", "identity"):
                        raise RpcUnavailable(f"unsupported Content-Encoding {enc}")
                result = decode_body(raw, self.n)
            except urllib.error.HTTPError as e:
                if _retryable(e) and attempt < self.retries:
                    retried.append(f"HTTP {e.code}")
                    time.sleep(delay); delay *= 2; continue
                rec("unavailable", f"HTTP {e.code}")
                raise RpcUnavailable(f"HTTP {e.code}")
            except RpcInvalid as e:
                rec("invalid", str(e))
                raise
            except RpcUnavailable as e:
                if _retryable(e) and attempt < self.retries:
                    retried.append(str(e))
                    time.sleep(delay); delay *= 2; continue
                rec("unavailable", str(e))
                raise
            except m1.RpcError as e:
                rec("invalid", str(e))
                raise RpcInvalid(str(e))
            except Exception as e:  # network / TLS / timeout
                msg = type(e).__name__ + ": " + str(e)[:200]
                rec("unavailable", msg)
                raise RpcUnavailable(msg)
            rec("ok", result)
            return result
        raise RpcUnavailable("retries exhausted")


def fetch_anchor(src, anchor):
    """Every call is made, whatever happens to the others. Returns
    {key: ("ok", value) | ("unavailable", msg) | ("invalid", msg)}."""
    bn, tx = hex(anchor["block_number"]), anchor["tx_hash"]
    plan = [("chain_id", "eth_chainId", []),
            ("code", "eth_getCode", [ANCHOR_CONTRACT, bn]),
            ("block", "eth_getBlockByNumber", [bn, False]),
            ("tx", "eth_getTransactionByHash", [tx]),
            ("receipt", "eth_getTransactionReceipt", [tx]),
            ("logs", "eth_getLogs", [{"fromBlock": bn, "toBlock": bn, "address": ANCHOR_CONTRACT}]),
            ("finalized", "eth_getBlockByNumber", ["finalized", False])]
    d = {}
    for key, method, params in plan:
        d[key] = _one(src, method, params)
    return d


def _one(src, method, params):
    try:
        return ("ok", src.call(method, params))
    except RpcInvalid as e:
        return ("invalid", str(e))
    except RpcUnavailable as e:
        return ("unavailable", str(e))


# ------------------------------------------------------------------ response schema (pure)
def _s(rx, v):
    return isinstance(v, str) and bool(rx.fullmatch(v.lower()))


def _lc(v):
    return v.lower() if isinstance(v, str) else v


def _opt(obj, key, test):
    """an optional field: absent, or present and well-formed (null is not absent)"""
    return key not in obj or test(obj[key])


def _valid_log(lg):
    return isinstance(lg, dict) and _s(_ADDR, lg.get("address")) and isinstance(lg.get("topics"), list) \
        and all(_s(_HASH, t) for t in lg["topics"]) and _s(_DATA, lg.get("data")) \
        and _s(_QTY, lg.get("blockNumber")) and _s(_HASH, lg.get("blockHash")) \
        and _s(_HASH, lg.get("transactionHash")) and _s(_QTY, lg.get("logIndex")) \
        and _opt(lg, "transactionIndex", lambda v: _s(_QTY, v)) \
        and ("removed" not in lg or isinstance(lg["removed"], bool))


def _valid_tx(t):
    return isinstance(t, dict) and _s(_HASH, t.get("hash")) and _s(_HASH, t.get("blockHash")) \
        and _s(_QTY, t.get("blockNumber")) and _s(_ADDR, t.get("from")) \
        and (t.get("to") is None or _s(_ADDR, t.get("to"))) and _s(_DATA, t.get("input")) \
        and _opt(t, "transactionIndex", lambda v: _s(_QTY, v)) and _opt(t, "chainId", lambda v: _s(_QTY, v))


def _valid_receipt(v):
    return isinstance(v, dict) and _s(_HASH, v.get("transactionHash")) \
        and _s(_HASH, v.get("blockHash")) and _s(_QTY, v.get("blockNumber")) \
        and _s(_QTY, v.get("status")) and isinstance(v.get("logs"), list) \
        and all(_valid_log(x) for x in v["logs"]) \
        and _opt(v, "transactionIndex", lambda x: _s(_QTY, x)) and _opt(v, "from", lambda x: _s(_ADDR, x)) \
        and _opt(v, "to", lambda x: x is None or _s(_ADDR, x))


SCHEMA = {
    "chain_id": lambda v: _s(_QTY, v),
    "code": lambda v: _s(_DATA, v),
    "block": lambda v: v is None or (isinstance(v, dict) and _s(_QTY, v.get("number")) and _s(_HASH, v.get("hash"))
                                     and _s(_QTY, v.get("timestamp")) and isinstance(v.get("transactions"), list)
                                     and all(_s(_HASH, x) for x in v["transactions"])),
    "tx": lambda v: v is None or _valid_tx(v),
    "receipt": lambda v: v is None or _valid_receipt(v),
    "logs": lambda v: isinstance(v, list) and all(_valid_log(x) for x in v),
    "finalized": lambda v: v is None or (isinstance(v, dict) and _s(_QTY, v.get("number"))),
}


def classify(d):
    """('ok', value) | ('null', None) | ('unavailable', msg) | ('invalid', msg) per datum."""
    out = {}
    for k, (st, v) in d.items():
        if st != "ok":
            out[k] = (st, v)
        elif not SCHEMA[k](v):
            out[k] = ("invalid", "response does not match the method's result schema")
        elif v is None:
            out[k] = ("null", None)
        else:
            out[k] = ("ok", v)
    return out


# ------------------------------------------------------------------ anchor checks (pure)
def _norm_log(lg):
    """the fields of a log the verifier reads; transactionIndex only if the answer reports it"""
    n = {"address": _lc(lg["address"]), "topics": [_lc(t) for t in lg["topics"]], "data": _lc(lg["data"]),
         "blockNumber": int(lg["blockNumber"], 16), "blockHash": _lc(lg["blockHash"]),
         "transactionHash": _lc(lg["transactionHash"]), "logIndex": int(lg["logIndex"], 16),
         "removed": bool(lg.get("removed", False))}
    if "transactionIndex" in lg:
        n["transactionIndex"] = int(lg["transactionIndex"], 16)
    return n


def _same_log(a, b):
    """equal on every field both copies report (transactionIndex may be absent from one)"""
    return all(a.get(k) == b.get(k) for k in set(a) | set(b) if k != "transactionIndex" or (k in a and k in b))


def _who(topics):
    """the address in an Anchored event's indexed 'who' word; the whole word if it is not one"""
    w = topics[3]
    return "0x" + w[26:] if w[2:26] == "0" * 24 else w


def _anchored(logs, tx):
    return [_norm_log(lg) for lg in logs if _lc(lg["transactionHash"]) == tx and _lc(lg["address"]) == ANCHOR_CONTRACT
            and lg["topics"] and _lc(lg["topics"][0]) == "0x" + ANCHORED_TOPIC0]


def check_anchor(anchor, raw, recomputed, exp=None):
    """Returns (checks, identity). Results: PASS, FAIL (a well-formed answer contradicts),
    UNAVAILABLE (datum missing), INVALID (datum malformed). required=True marks the
    minimum anchor evidence."""
    d = classify(raw)
    req_bn, tx_hash = anchor["block_number"], anchor["tx_hash"]
    checks, ident = [], {}

    def ck(name, ok, expected, observed, required=True):
        _ck(checks, name, ok, expected, observed, required)

    def miss(name, keys, required=True):
        st = [d[k][0] for k in keys if k in d and d[k][0] != "ok"]
        res = "INVALID" if "invalid" in st else "UNAVAILABLE"
        why = "; ".join(f"{k}: {d[k][0]} {d[k][1] or ''}".strip() for k in keys if k in d and d[k][0] != "ok")
        checks.append({"name": name, "result": res, "required": required, "expected": None, "observed": why})

    for k, (st, v) in d.items():
        if st == "invalid":
            checks.append({"name": f"rpc.{k} well-formed", "result": "INVALID", "required": False,
                           "expected": "schema-conforming answer", "observed": v})

    if d["chain_id"][0] == "ok":
        cid = int(d["chain_id"][1], 16)
        ident["chain_id"] = cid
        ck("chain.id", cid == ARC_CHAIN_ID, ARC_CHAIN_ID, cid)
    else:
        miss("chain.id", ["chain_id"])

    if d["code"][0] == "ok":
        h = hashlib.sha256(bytes.fromhex(d["code"][1][2:])).hexdigest()
        ident["code_sha256"] = h
        ck(f"contract.code_sha256 at block {req_bn} (MotionGateAnchorV0)", h == ANCHOR_CODE_SHA256, ANCHOR_CODE_SHA256, h)
    else:
        miss(f"contract.code_sha256 at block {req_bn} (MotionGateAnchorV0)", ["code"])

    blk = d["block"][1] if d["block"][0] == "ok" else None
    if blk:
        ident["block_hash"], ident["block_timestamp"] = _lc(blk["hash"]), int(blk["timestamp"], 16)
        ck("block.number = requested", int(blk["number"], 16) == req_bn, req_bn, int(blk["number"], 16))
        listed = tx_hash in [_lc(x) for x in blk["transactions"]]
        ck("block.lists_tx", listed, tx_hash, "listed" if listed else "not listed")
    else:
        miss("block.number = requested", ["block"]); miss("block.lists_tx", ["block"])

    # the transaction is taken only from eth_getTransactionByHash; without it the tx checks stay unchecked
    tx = d["tx"][1] if d["tx"][0] == "ok" else None
    tx_names = ["tx.hash = requested", "tx.blockNumber = requested", "tx.blockHash = block.hash", "tx.to = contract",
                "tx.calldata = anchor(root, meta)"]
    calldata_root = calldata_meta = None
    if tx:
        ident["tx_from"], ident["tx_input"] = _lc(tx["from"]), _lc(tx["input"])
        ck("tx.hash = requested", _lc(tx["hash"]) == tx_hash, tx_hash, _lc(tx["hash"]))
        ck("tx.blockNumber = requested", int(tx["blockNumber"], 16) == req_bn, req_bn, int(tx["blockNumber"], 16))
        if blk:
            ck("tx.blockHash = block.hash", _lc(tx["blockHash"]) == ident["block_hash"], ident["block_hash"], _lc(tx["blockHash"]))
        else:
            miss("tx.blockHash = block.hash", ["block"])
        ck("tx.to = contract", _lc(tx.get("to")) == ANCHOR_CONTRACT, ANCHOR_CONTRACT, _lc(tx.get("to")))
        inp = _lc(tx["input"])[2:]
        shape = len(inp) == 8 + 128 and inp[:8] == ANCHOR_SELECTOR
        ck("tx.calldata = anchor(root, meta)", shape, f"0x{ANCHOR_SELECTOR} || root || meta (68 bytes)",
           f"{len(inp) // 2} bytes, selector 0x{inp[:8]}")
        if shape:
            calldata_root, calldata_meta = inp[8:72], inp[72:136]
    else:
        for n in tx_names:
            miss(n, ["tx"])

    # the Anchored log, from the receipt and/or eth_getLogs; each available copy must agree
    copies = {}
    rc = d["receipt"][1] if d["receipt"][0] == "ok" else None
    if rc:
        ck("receipt.transactionHash = requested", _lc(rc["transactionHash"]) == tx_hash, tx_hash, _lc(rc["transactionHash"]), False)
        ck("receipt.blockNumber = requested", int(rc["blockNumber"], 16) == req_bn, req_bn, int(rc["blockNumber"], 16), False)
        if blk:
            ck("receipt.blockHash = block.hash", _lc(rc["blockHash"]) == ident["block_hash"], ident["block_hash"], _lc(rc["blockHash"]), False)
        else:
            miss("receipt.blockHash = block.hash", ["block"], False)
        ck("receipt.status = 0x1", _lc(rc["status"]) == "0x1", "0x1", rc["status"], False)
        a = _anchored(rc["logs"], tx_hash)
        ck("receipt: exactly one Anchored log", len(a) == 1, 1, len(a), False)
        if len(a) == 1:
            copies["receipt"] = a[0]
    else:
        for n in ("receipt.transactionHash = requested", "receipt.blockNumber = requested", "receipt.blockHash = block.hash",
                  "receipt.status = 0x1", "receipt: exactly one Anchored log"):
            miss(n, ["receipt"], False)
    if d["logs"][0] == "ok":
        a = _anchored(d["logs"][1], tx_hash)
        ck("eth_getLogs: exactly one Anchored log for this tx", len(a) == 1, 1, len(a), False)
        if len(a) == 1:
            copies["getLogs"] = a[0]
    else:
        miss("eth_getLogs: exactly one Anchored log for this tx", ["logs"], False)
    if len(copies) == 2:
        ck("Anchored log: receipt copy = eth_getLogs copy", _same_log(copies["receipt"], copies["getLogs"]),
           copies["receipt"], copies["getLogs"], False)

    ev = copies.get("getLogs") or copies.get("receipt")
    ev_names = ["event: available from receipt or eth_getLogs", "event.removed = false", "event.transactionHash/blockNumber",
                "event.blockHash = block.hash", "event.topic0 = Anchored", "event.meta = calldata meta",
                "event.who = tx.from", "event.ts = block.timestamp", "event.root = calldata root",
                "ROOT: recomputed batch root = anchored root"]
    anchored = None
    if ev:
        ck("event: available from receipt or eth_getLogs", True, "one Anchored log", "+".join(sorted(copies)))
        t = ev["topics"]
        ident.update({"log_index": ev["logIndex"], "event_topics": t, "event_data": ev["data"]})
        ck("event.removed = false", ev["removed"] is False, False, ev["removed"])
        ck("event.transactionHash/blockNumber", ev["transactionHash"] == tx_hash and ev["blockNumber"] == req_bn,
           [tx_hash, req_bn], [ev["transactionHash"], ev["blockNumber"]])
        if blk:
            ck("event.blockHash = block.hash", ev["blockHash"] == ident["block_hash"], ident["block_hash"], ev["blockHash"])
        else:
            miss("event.blockHash = block.hash", ["block"])
        ck("event.topic0 = Anchored", len(t) == 4 and t[0] == "0x" + ANCHORED_TOPIC0, "4 topics, topic0 0x" + ANCHORED_TOPIC0, t[:1])
        if len(t) == 4:
            anchored = t[1][2:]
            if tx:
                ck("event.meta = calldata meta", calldata_meta is not None and t[2][2:] == calldata_meta, calldata_meta, t[2][2:])
                ck("event.who = tx.from", t[3] == "0x" + "00" * 12 + _lc(tx["from"])[2:], _lc(tx["from"]), "0x" + t[3][26:])
                ck("event.root = calldata root", calldata_root is not None and anchored == calldata_root, calldata_root, anchored)
            else:
                for n in ("event.meta = calldata meta", "event.who = tx.from", "event.root = calldata root"):
                    miss(n, ["tx"])
            word = ev["data"][2:]
            if blk:
                ck("event.ts = block.timestamp", len(word) == 64 and int(word, 16) == ident["block_timestamp"],
                   ident["block_timestamp"], int(word, 16) if len(word) == 64 else ev["data"])
            else:
                miss("event.ts = block.timestamp", ["block"])
            obs = recomputed.hex() if recomputed is not None else None
            ck("ROOT: recomputed batch root = anchored root", obs == anchored, anchored, obs)
        else:
            for n in ev_names[5:]:
                ck(n, False, "4 topics", len(t))
    else:
        for n in ev_names:
            miss(n, ["receipt", "logs"])

    # the shape of every Anchored log copy, whether or not the tx or the block was served:
    # Anchored(bytes32 indexed root, bytes32 indexed meta, address indexed who, uint256 ts)
    name = "event shape (each copy): 4 topics, who an address, data one 32-byte word"
    if copies:
        bad = [f"{k}: {len(c['topics'])} topics, who word {c['topics'][3] if len(c['topics']) == 4 else '-'}, "
               f"data {(len(c['data']) - 2) // 2} bytes" for k, c in sorted(copies.items())
               if not (len(c["topics"]) == 4 and c["topics"][3][2:26] == "0" * 24 and len(c["data"]) == 66)]
        ck(name, not bad, "4 topics; who = 12 zero bytes + 20-byte address; data = 32 bytes", bad or "+".join(sorted(copies)))
    else:
        miss(name, ["receipt", "logs"])

    # identity (invariant 3). Every identifier that an answer of this source reports for one of
    # the objects below must have one value across all the answers that report it, and equal the
    # requested value where there is one. Applies whether or not the object's own answer was served.
    q = lambda v: int(v, 16)
    glogs = d["logs"][1] if d["logs"][0] == "ok" else []
    rlogs = rc["logs"] if rc else []
    lsrc = [("receipt.logs", x) for x in rlogs] + [("eth_getLogs", x) for x in glogs]
    who = [(f"event({k}).who", _who(c["topics"])) for k, c in sorted(copies.items()) if len(c["topics"]) == 4]
    objects = [
        ("block number = requested", req_bn, None,
         ([("block.number", q(blk["number"]))] if blk else []) + ([("tx.blockNumber", q(tx["blockNumber"]))] if tx else [])
         + ([("receipt.blockNumber", q(rc["blockNumber"]))] if rc else []) + [(f"{o}.blockNumber", q(x["blockNumber"])) for o, x in lsrc]),
        ("block hash is one value", None, "block_hash",
         ([("block.hash", _lc(blk["hash"]))] if blk else []) + ([("tx.blockHash", _lc(tx["blockHash"]))] if tx else [])
         + ([("receipt.blockHash", _lc(rc["blockHash"]))] if rc else []) + [(f"{o}.blockHash", _lc(x["blockHash"])) for o, x in lsrc]),
        (f"chain id = {ARC_CHAIN_ID}", ARC_CHAIN_ID, "chain_id",
         ([("eth_chainId", q(d["chain_id"][1]))] if d["chain_id"][0] == "ok" else [])
         + ([("tx.chainId", q(tx["chainId"]))] if tx and "chainId" in tx else [])),
        ("anchor tx hash = requested", tx_hash, None,
         ([("tx.hash", _lc(tx["hash"]))] if tx else []) + ([("receipt.transactionHash", _lc(rc["transactionHash"]))] if rc else [])
         + [("receipt.logs.transactionHash", _lc(x["transactionHash"])) for x in rlogs]),
        ("anchor tx position is one value", None, "tx_index",
         ([("block.transactions", i) for i, h in enumerate(blk["transactions"]) if _lc(h) == tx_hash] if blk else [])
         + ([("tx.transactionIndex", q(tx["transactionIndex"]))] if tx and "transactionIndex" in tx else [])
         + ([("receipt.transactionIndex", q(rc["transactionIndex"]))] if rc and "transactionIndex" in rc else [])
         + [(f"{o}.transactionIndex", q(x["transactionIndex"])) for o, x in lsrc
            if "transactionIndex" in x and _lc(x["transactionHash"]) == tx_hash]),
        ("contract = anchor contract", ANCHOR_CONTRACT, None,
         ([("tx.to", _lc(tx.get("to")))] if tx else []) + ([("receipt.to", _lc(rc["to"]))] if rc and "to" in rc else [])
         + [("eth_getLogs.address", _lc(x["address"])) for x in glogs]),
        ("sender is one value", None, "tx_from",
         ([("tx.from", _lc(tx["from"]))] if tx else []) + ([("receipt.from", _lc(rc["from"]))] if rc and "from" in rc else []) + who),
    ]
    for name, want, field, reps in objects:
        name = "identity: " + name
        if not reps:
            miss(name, ["block", "tx", "receipt", "logs"] if field != "chain_id" else ["chain_id", "tx"], False)
            continue
        vals = {json.dumps(v) for _, v in reps}
        ok = len(vals) == 1 and (want is None or reps[0][1] == want)
        ck(name, ok, want if want is not None else "one value", [r[1] for r in reps[:1]] if ok else [f"{o} {v}" for o, v in reps], False)
        if ok and field and field not in ident:
            ident[field] = reps[0][1]
    # relations: a position in the block holds one transaction and a transaction one position;
    # a logIndex in the block names one log
    pairs = ([("block.transactions", _lc(h), i) for i, h in enumerate(blk["transactions"])] if blk else []) \
        + ([("tx", _lc(tx["hash"]), q(tx["transactionIndex"]))] if tx and "transactionIndex" in tx else []) \
        + ([("receipt", _lc(rc["transactionHash"]), q(rc["transactionIndex"]))] if rc and "transactionIndex" in rc else []) \
        + [(o, _lc(x["transactionHash"]), q(x["transactionIndex"])) for o, x in lsrc if "transactionIndex" in x]
    name = "identity: one transaction per position and one position per transaction"
    if pairs:
        by_h, by_i = {}, {}
        for o, h, i in pairs:
            by_h.setdefault(h, set()).add(i); by_i.setdefault(i, set()).add(h)
        bad = sorted({f"{o} {h} at {i}" for o, h, i in pairs if len(by_h[h]) > 1 or len(by_i[i]) > 1})
        ck(name, not bad, "one-to-one", bad or f"{len(pairs)} report(s)", False)
    else:
        miss(name, ["block", "tx", "receipt", "logs"], False)
    name = "identity: one log per logIndex"
    if lsrc:
        by_li = {}
        for o, x in lsrc:
            n = _norm_log(x); n.pop("transactionIndex", None)
            by_li.setdefault(n["logIndex"], set()).add(json.dumps(n, sort_keys=True))
        bad = sorted(li for li, v in by_li.items() if len(v) > 1)
        ck(name, not bad, "one log per logIndex", [f"logIndex {li}: {len(by_li[li])} different logs" for li in bad]
           or f"{len(lsrc)} log report(s)", False)
    else:
        miss(name, ["receipt", "logs"], False)

    if d["finalized"][0] == "ok":
        fn = int(d["finalized"][1]["number"], 16)
        ck("block.finalized (as reported by this source)", fn >= req_bn, f">= {req_bn}", fn, False)
    else:
        miss("block.finalized (as reported by this source)", ["finalized"], False)

    if exp is not None:
        # each expected item is compared with every value that a well-formed answer of this source
        # reports for it, whether or not the tx or block was served and whether or not the minimum
        # anchor evidence is complete; any reported value that differs fails the item
        ea = exp["anchor"]
        reps_by = {o[0]: o[3] for o in objects}
        cps = sorted(copies.items())
        ts_word = lambda c: int(c["data"][2:], 16) if len(c["data"]) == 66 else None
        observed = [
            ("block_hash", ea["block_hash"], reps_by["block hash is one value"]),
            ("log_index", ea["log_index"], [(f"event({k}).logIndex", c["logIndex"]) for k, c in cps]),
            ("sender", ea["sender"], reps_by["sender is one value"]),
            ("meta", ea["meta"], ([("tx.calldata meta", "0x" + calldata_meta)] if calldata_meta else [])
             + [(f"event({k}).meta", c["topics"][2]) for k, c in cps if len(c["topics"]) == 4]),
            ("event_ts", ea["event_ts"], ([("block.timestamp", int(blk["timestamp"], 16))] if blk else [])
             + [(f"event({k}).ts", ts_word(c)) for k, c in cps if ts_word(c) is not None]),
            ("anchored_root = batch_root", exp["batch_root"], ([("tx.calldata root", calldata_root)] if calldata_root else [])
             + [(f"event({k}).root", c["topics"][1][2:]) for k, c in cps if len(c["topics"]) == 4]),
        ]
        for name, want, reps in observed:
            if not reps:
                checks.append({"name": f"expected.{name}", "result": "UNAVAILABLE", "required": False,
                               "expected": want, "observed": None})
            else:
                ok = all(v == want for _, v in reps)
                ck(f"expected.{name}", ok, want, reps[0][1] if ok else [f"{o} {v}" for o, v in reps], False)
    ident["anchored_root"] = anchored
    return checks, ident


def source_status(checks):
    res = [c["result"] for c in checks]
    if "FAIL" in res:
        return "FAIL"
    if all(r == "PASS" for r in res):
        return "PASS"
    if all(c["result"] == "PASS" for c in checks if c["required"]):
        return "PASS_REDUCED"
    return "INSUFFICIENT"


CROSS_FIELDS = ("chain_id", "code_sha256", "block_hash", "block_timestamp", "tx_index", "tx_from", "tx_input",
                "log_index", "event_topics", "event_data", "anchored_root")


def cross_source(per_source):
    """per_source is a list with one entry per source contacted, in order. Values are compared
    as a list, never keyed by URL, so no source's value can stand in for another's."""
    out = []
    for f in CROSS_FIELDS:
        vals = [[p["rpc"], p["identity"][f]] for p in per_source if p["identity"].get(f) is not None]
        if len(vals) >= 2:
            same = len({json.dumps(v, sort_keys=True) for _, v in vals}) == 1
            out.append({"name": f"sources agree: {f}", "result": "PASS" if same else "FAIL", "required": False,
                        "expected": "same value on every source that served it", "observed": vals})
    return out


def decide(local_checks, root, per_source, cross):
    """Verdict precedence: REJECT > INCOMPLETE > PASS_REDUCED > PASS."""
    if root is None or any(c["result"] == "FAIL" for c in local_checks):
        why = "batch file is not a valid MerklePress blake3_v1 batch" if root is None else "a value differs from --expected"
        return "REJECT", 1, why, []
    fails = [f"{c['name']} on {p['rpc']}" for p in per_source for c in p["checks"] if c["result"] == "FAIL"]
    fails += [c["name"] for c in cross if c["result"] == "FAIL"]
    if fails:
        rootfail = any(c["name"].startswith("ROOT") and c["result"] == "FAIL" for p in per_source for c in p["checks"])
        why = "recomputed batch root does not match the Arc anchor" if rootfail else "contradiction: " + "; ".join(fails)
        return "REJECT", 1, why, []
    full = [p for p in per_source if p["status"] in ("PASS", "PASS_REDUCED")]
    unchecked = []
    for p in per_source:
        miss = [c["name"] for c in p["checks"] if c["result"] in ("UNAVAILABLE", "INVALID")]
        if miss:
            data = "; ".join(f"{k} {st}{(' (' + str(m)[:120] + ')') if m else ''}" for k, (st, m) in p["data_status"].items())
            unchecked.append(f"{p['rpc']}: {len(miss)} check(s) not run [{', '.join(miss)}]; responses not usable: {data or '-'}")
    if not full:
        return "INCOMPLETE", 2, "no source supplied the minimum anchor evidence; nothing failed", unchecked
    base = f"recomputed batch root = anchored root; minimum anchor evidence from {len(full)} of {len(per_source)} source(s)"
    if all(p["status"] == "PASS" for p in per_source):
        return "PASS", 0, base + "; every check ran and passed on every source", []
    return "PASS_REDUCED", 4, base + "; some checks not run (listed)", unchecked


def evaluate(desc, files, exp_batch, fetched):
    """Pure: descriptor + files + optional expected entry + [(rpc, raw fetch), ...] -> result.
    fetched holds one entry per source contacted, in order; each entry is evaluated and kept
    on its own, so no answer or failed check of one source can replace another's."""
    local, root, detail = recompute(desc, files)
    if exp_batch is not None and root is not None:
        local += check_expected_local(exp_batch, desc, detail)
    per_source = []
    if root is not None:
        for url, raw in fetched:
            checks, ident = check_anchor(desc["anchor"], raw, root, exp_batch)
            ds = {k: v for k, v in classify(raw).items() if v[0] != "ok"}
            per_source.append({"rpc": url, "status": source_status(checks), "checks": checks, "identity": ident,
                               "data_status": ds})
    cross = cross_source(per_source)
    verdict, code, why, unchecked = decide(local, root, per_source, cross)
    return {"verifier": USER_AGENT, "batch_ref": desc["batch_ref"], "batch_slug": desc["batch_slug"],
            "anchor": desc["anchor"], "recomputed": detail, "local_checks": local, "sources": per_source,
            "cross_source_checks": cross, "verdict": verdict, "exit_code": code, "reason": why,
            "not_checked": unchecked}


# ------------------------------------------------------------------ commands
def _print_result(r, verbose):
    print(f"batch {r['batch_ref']}  {r['batch_slug']}")
    a = r["anchor"]
    print(f"anchor Arc Testnet chain {a['chain_id']}  contract {a['contract']}  tx {a['tx_hash']}  block {a['block_number']}")
    print("\n[1] batch root recomputed from the leaf slots of the records (no stored root is read)")
    for s in r["recomputed"]["segments"]:
        print(f"  segment {s['index']}: {s['record_count']} records")
        for j, lf in enumerate(s["leaves"]):
            o = j * RECORD_SIZE + LEAF_OFFSET
            print(f"    leaf[{j}] = bytes {o}..{o + LEAF_SIZE - 1} = {lf}")
        print(f"    segment root  = {s['segment_root']}")
    for c in r["local_checks"]:
        if c["result"] != "PASS" or verbose:
            print(f"  [{c['result']}] {c['name']}  expected {c['expected']}  observed {c['observed']}")
    print(f"  batch root (recomputed) = {r['recomputed'].get('batch_root', 'NOT COMPUTED: batch file invalid')}")
    if r["sources"]:
        print("\n[2] anchor as served by each JSON-RPC source")
    for p in r["sources"]:
        n = {k: sum(c["result"] == k for c in p["checks"]) for k in ("PASS", "FAIL", "UNAVAILABLE", "INVALID")}
        print(f"  source {p['rpc']}: {p['status']}  pass {n['PASS']}/{len(p['checks'])}, fail {n['FAIL']}, "
              f"unavailable {n['UNAVAILABLE']}, invalid {n['INVALID']}")
        for c in p["checks"]:
            if c["result"] != "PASS" or verbose or c["name"].startswith("ROOT"):
                print(f"    [{c['result']}]{'' if c['required'] else ' (supplementary)'} {c['name']}\n"
                      f"        expected {c['expected']}\n        observed {c['observed']}")
    for c in r["cross_source_checks"]:
        if c["result"] != "PASS" or verbose:
            print(f"  [{c['result']}] {c['name']}: {c['observed']}")
    if r["cross_source_checks"]:
        print(f"  cross-source: {sum(c['result'] == 'PASS' for c in r['cross_source_checks'])}/{len(r['cross_source_checks'])} identifiers agree")
    print(f"\nVERDICT {r['verdict']}: {r['reason']}")
    for u in r["not_checked"]:
        print(f"  not checked: {u}")


def _read_bytes(path, what):
    try:
        with open(path, "rb") as f:
            return f.read()
    except (OSError, ValueError) as e:
        raise InputError(f"{what}: {e}")


def prepare_verify(desc_raw, read_file, exp_raw, rpcs, timeout=None):
    """Invariant 1: every input is parsed and validated here, before any RPC source exists.
    desc_raw and exp_raw are file bytes. exp_raw is None only when --expected was not given;
    a given file is always validated, whatever it holds (null included)."""
    desc = validate_descriptor(parse_input_json(desc_raw, "batch.json"))
    files = {sg["file"]: read_file(sg["file"]) for sg in desc["segments"]}
    exp_b = None
    if exp_raw is not None:
        exp_b = validate_expected(parse_input_json(exp_raw, "expected file"), desc["batch_ref"])
    validate_rpc_urls(rpcs)
    if timeout is not None and not (_int(timeout) and 1 <= timeout <= 600):
        raise InputError("--timeout: whole seconds from 1 to 600 required")
    return {"desc": desc, "files": files, "exp": exp_b, "rpcs": list(rpcs)}


def fetch_and_evaluate(prep, make_source):
    """One source instance per --rpc value, each fetched and kept on its own."""
    _, root, _ = recompute(prep["desc"], prep["files"])
    fetched, recording = [], []
    if root is not None:
        for url in prep["rpcs"]:
            src = make_source(url)
            fetched.append((url, fetch_anchor(src, prep["desc"]["anchor"])))
            recording.append({"rpc": url, "calls": src.log})
    return evaluate(prep["desc"], prep["files"], prep["exp"], fetched), recording


def _open_outputs(paths):
    """Output files are created (exclusively) before any RPC call; failure is an input error."""
    given = [p for p in paths if p is not None]
    if len({os.path.abspath(p) for p in given}) != len(given):
        raise InputError("--out-json and --save-responses must name different files")
    out = []
    try:
        for p in paths:
            out.append(open(p, "x") if p is not None else None)
    except (OSError, ValueError) as e:
        for f, p in zip(out, paths):
            if f:
                f.close(); os.remove(p)
        raise InputError(f"output file: {e}")
    return out


def cmd_verify(args):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        desc_raw = _read_bytes(os.path.join(args.batch_dir, "batch.json"), "batch.json")
        exp_raw = _read_bytes(args.expected, "expected file") if args.expected is not None else None
        prep = prepare_verify(desc_raw, lambda name: _read_bytes(os.path.join(args.batch_dir, name), "segment file"),
                              exp_raw, args.rpc if args.rpc is not None else list(m1.DEFAULT_RPCS), args.timeout)
        outs = _open_outputs([args.out_json, args.save_responses])
    except InputError as e:
        print(f"INPUT ERROR: {e}")
        return 3
    r, recording = fetch_and_evaluate(prep, lambda url: Source(url, timeout=args.timeout))
    print(f"FidoMota M3 batch re-verifier  started {started}")
    print(f"verifier sha256 {hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()}")
    r["started"] = started
    _print_result(r, args.verbose)
    for f, obj in zip(outs, (r, recording)):
        if f:
            with f:
                json.dump(obj, f, indent=1, sort_keys=True)
                f.write("\n")
    return r["exit_code"]


# ------------------------------------------------------------------ negative controls (offline)
_OUTCOMES = ("ok", "unavailable", "invalid")


def parse_recording(rec):
    """A --save-responses file: [{"rpc": url, "calls": [[method, params, {outcome: value}], ...]}, ...].
    Each source's calls are kept separately; a call recorded twice for one source is refused."""
    if not isinstance(rec, list):
        raise InputError("responses file: array of {rpc, calls} required")
    out = []
    for i, s in enumerate(rec):
        if not isinstance(s, dict) or set(s) != {"rpc", "calls"} or not isinstance(s["calls"], list):
            raise InputError(f"responses file[{i}]: object with rpc and calls required")
        seen = set()
        for c in s["calls"]:
            if not (isinstance(c, list) and len(c) == 3 and isinstance(c[0], str) and isinstance(c[1], list)
                    and isinstance(c[2], dict) and len(set(c[2]) & set(_OUTCOMES)) == 1
                    and set(c[2]) <= set(_OUTCOMES) | {"retried"}
                    and isinstance(c[2].get("retried", []), list)):
                raise InputError(f"responses file[{i}]: each call must be [method, params, {{outcome: value}}]")
            key = (c[0], json.dumps(c[1], sort_keys=True))
            if key in seen:
                raise InputError(f"responses file[{i}]: {c[0]} {key[1]} recorded twice")
            seen.add(key)
        out.append((s["rpc"], s["calls"]))
    validate_rpc_urls([u for u, _ in out])
    return out


def _replay(calls):
    """Recorded calls of one source (parse_recording) -> a source that answers as recorded."""
    table = {(m, json.dumps(p, sort_keys=True)): next((k, v) for k, v in o.items() if k in _OUTCOMES)
             for m, p, o in calls}

    class _Src:
        log = []

        def call(self, method, params):
            st, v = table.get((method, json.dumps(params, sort_keys=True)), ("unavailable", "not recorded"))
            if st == "ok":
                return v
            raise (RpcInvalid if st == "invalid" else RpcUnavailable)(v)
    return _Src()


def _negative_cases(has_exp):
    """RPC-answer cases. Each mutates f = [[rpc, raw fetch], ...] (index 0 = source A, 1 = B).
    A case whose verdict depends on --expected gives (with, without)."""
    import copy

    def setv(i, key, value):
        return lambda f: f[i][1].__setitem__(key, ("ok", value))

    def sete(i, key, st="unavailable"):
        return lambda f: f[i][1].__setitem__(key, (st, "injected"))

    def edit(i, key, fn):
        def m(f):
            v = copy.deepcopy(f[i][1][key][1]); fn(v); f[i][1][key] = ("ok", v)
        return m

    def all_(*ms):
        return lambda f: [m(f) for m in ms]

    def logs_edit(i, fn):
        return all_(edit(i, "logs", lambda v: [fn(x) for x in v]),
                    edit(i, "receipt", lambda v: [fn(x) for x in v["logs"]]))

    def bump_hash(h):
        return h[:-1] + ("0" if h[-1] != "0" else "1")

    def other_block_hash(i):
        def m(f):
            h = bump_hash(f[i][1]["block"][1]["hash"])
            edit(i, "block", lambda v: v.__setitem__("hash", h))(f)
            edit(i, "tx", lambda v: v.__setitem__("blockHash", h))(f)
            edit(i, "receipt", lambda v: (v.__setitem__("blockHash", h), [x.__setitem__("blockHash", h) for x in v["logs"]]))(f)
            edit(i, "logs", lambda v: [x.__setitem__("blockHash", h) for x in v])(f)
        return m

    def ix(n):
        return lambda x: x.__setitem__("transactionIndex", hex(n))

    def other_position(i, n):
        """the anchor tx at position n, consistently in every answer of source i"""
        def m(f):
            tx = f[i][1]["tx"][1]["hash"]
            edit(i, "block", lambda v: v.__setitem__("transactions", [bump_hash(tx)] * n + [tx]))(f)
            edit(i, "tx", ix(n))(f)
            edit(i, "receipt", lambda v: (ix(n)(v), [ix(n)(x) for x in v["logs"]]))(f)
            edit(i, "logs", lambda v: [ix(n)(x) for x in v])(f)
        return m

    def second_instance_of_a(f):
        """the same URL as two source instances: the first with chain id 1, the second as recorded"""
        bad = copy.deepcopy(f[0][1]); bad["chain_id"] = ("ok", "0x1")
        f[:] = [[f[0][0], bad], [f[0][0], f[0][1]]]

    def another_log(i, **kw):
        def m(f):
            def add(v):
                x = dict(copy.deepcopy(v[0]), **kw)
                x["transactionHash"] = bump_hash(v[0]["transactionHash"])
                v.append(x)
            edit(i, "logs", add)(f)
        return m

    def single(f):
        del f[1:]

    calls = ("chain_id", "code", "block", "tx", "receipt", "logs", "finalized")
    A, B = 0, 1
    return [(n, m, (w if isinstance(w, str) else w[0 if has_exp else 1])) for n, m, w in [
            ("baseline replay", None, "PASS"),
            ("receipt null on one source", setv(A, "receipt", None), "PASS_REDUCED"),
            ("receipt null on both sources", all_(setv(A, "receipt", None), setv(B, "receipt", None)), "PASS_REDUCED"),
            ("block null on one source", setv(A, "block", None), "PASS_REDUCED"),
            ("block null on both sources", all_(setv(A, "block", None), setv(B, "block", None)), "INCOMPLETE"),
            ("eth_getLogs null (schema violation) on one source", setv(A, "logs", None), "PASS_REDUCED"),
            ("eth_getLogs [] while the receipt holds the log", setv(A, "logs", []), "REJECT"),
            ("eth_getLogs null and receipt null on both sources",
             all_(setv(A, "logs", None), setv(B, "logs", None), setv(A, "receipt", None), setv(B, "receipt", None)), "INCOMPLETE"),
            ("block call fails on one source", sete(A, "block"), "PASS_REDUCED"),
            ("block call fails and chain id is 1 on that source", all_(sete(A, "block"), setv(A, "chain_id", "0x1")), "REJECT"),
            ("every call fails on both sources", all_(*[sete(u, k) for u in (A, B) for k in calls]), "INCOMPLETE"),
            ("malformed answer (invalid) for every call on one source", all_(*[sete(A, k, "invalid") for k in calls]), "PASS_REDUCED"),
            ("sources report different block hashes (each self-consistent)", other_block_hash(B), "REJECT"),
            ("tx object carries another hash", edit(A, "tx", lambda v: v.__setitem__("hash", bump_hash(v["hash"]))), "REJECT"),
            ("block.number differs from the requested height", edit(A, "block", lambda v: v.__setitem__("number", hex(int(v["number"], 16) + 1))), "REJECT"),
            ("receipt.transactionHash differs", edit(A, "receipt", lambda v: v.__setitem__("transactionHash", bump_hash(v["transactionHash"]))), "REJECT"),
            ("receipt status 0x0", edit(A, "receipt", lambda v: v.__setitem__("status", "0x0")), "REJECT"),
            ("log removed = true", logs_edit(A, lambda x: x.__setitem__("removed", True)), "REJECT"),
            ("event meta differs from calldata meta", logs_edit(A, lambda x: x["topics"].__setitem__(2, "0x" + "11" * 32)), "REJECT"),
            ("receipt log and eth_getLogs log differ (logIndex)", edit(A, "logs", lambda v: [x.__setitem__("logIndex", hex(int(x["logIndex"], 16) + 1)) for x in v]), "REJECT"),
            ("no contract code at the anchor height", setv(A, "code", "0x"), "REJECT"),
            ("finalized block below the anchor height", edit(A, "finalized", lambda v: v.__setitem__("number", "0x1")), "REJECT"),
            ("event timestamp differs from block timestamp", logs_edit(A, lambda x: x.__setitem__("data", "0x" + "00" * 31 + "01")), "REJECT"),
            ("tx null on one source (no block-body substitute is used)", setv(A, "tx", None), "PASS_REDUCED"),
            ("tx null on both sources", all_(setv(A, "tx", None), setv(B, "tx", None)), "INCOMPLETE"),
            ("block unavailable; that source's tx reports another blockHash",
             all_(sete(A, "block"), edit(A, "tx", lambda v: v.__setitem__("blockHash", bump_hash(v["blockHash"])))), "REJECT"),
            ("block unavailable; that source's tx, receipt and logs agree on another block hash",
             all_(other_block_hash(A), sete(A, "block")), "REJECT"),
            ("an eth_getLogs entry of another tx reports another block hash",
             edit(A, "logs", lambda v: v.append(dict(v[0], transactionHash=bump_hash(v[0]["transactionHash"]),
                                                     blockHash=bump_hash(v[0]["blockHash"]),
                                                     logIndex=hex(int(v[0]["logIndex"], 16) + 1)))), "REJECT"),
            ("tx.hash with a trailing newline (malformed answer)", edit(A, "tx", lambda v: v.__setitem__("hash", v["hash"] + "\n")), "PASS_REDUCED"),
            ("receipt.blockHash with a trailing newline (malformed answer)", edit(A, "receipt", lambda v: v.__setitem__("blockHash", v["blockHash"] + "\n")), "PASS_REDUCED"),
            # re-audit 02, F1: transaction position
            ("eth_getLogs transactionIndex differs from the tx position (re-audit 02 F1)", edit(A, "logs", lambda v: [ix(5)(x) for x in v]), "REJECT"),
            ("tx.transactionIndex differs from the position in the block", edit(A, "tx", ix(1)), "REJECT"),
            ("receipt.transactionIndex differs", edit(A, "receipt", ix(1)), "REJECT"),
            ("receipt log transactionIndex differs", edit(A, "receipt", lambda v: [ix(1)(x) for x in v["logs"]]), "REJECT"),
            ("block lists the anchor tx at another position than tx/receipt/logs report",
             edit(A, "block", lambda v: v.__setitem__("transactions", [bump_hash(v["transactions"][0])] + v["transactions"])), "REJECT"),
            ("block unavailable; tx and eth_getLogs report different positions", all_(sete(A, "block"), edit(A, "logs", lambda v: [ix(1)(x) for x in v])), "REJECT"),
            ("an eth_getLogs entry of another tx claims the anchor tx position", another_log(A, logIndex="0x63"), "REJECT"),
            ("two different logs reported with one logIndex", another_log(A, data="0x" + "00" * 32, transactionIndex="0x1"), "REJECT"),
            ("sources report different anchor tx positions (each self-consistent)", other_position(B, 1), "REJECT"),
            ("tx.transactionIndex malformed (leading zero)", edit(A, "tx", lambda v: v.__setitem__("transactionIndex", "0x00")), "PASS_REDUCED"),
            # identifiers of chain, contract and sender reported by more than one answer
            ("tx.chainId differs from the chain id", edit(A, "tx", lambda v: v.__setitem__("chainId", "0x1")), "REJECT"),
            ("receipt.from differs from tx.from", edit(A, "receipt", lambda v: v.__setitem__("from", "0x" + "11" * 20)), "REJECT"),
            ("receipt.to is another contract", edit(A, "receipt", lambda v: v.__setitem__("to", "0x" + "11" * 20)), "REJECT"),
            ("an eth_getLogs entry from another contract", another_log(A, address="0x" + "11" * 20, logIndex="0x63", transactionIndex="0x1"), "REJECT"),
            # re-audit 02, F2: one source instance per --rpc value, evaluated on its own
            ("same URL as two source instances: the first instance's chain id 1 is kept (re-audit 02 F2)", second_instance_of_a, "REJECT"),
            # minimum anchor evidence, one item each
            ("block does not list the anchor tx", edit(A, "block", lambda v: v.__setitem__("transactions", [bump_hash(v["transactions"][0])])), "REJECT"),
            ("tx.blockNumber differs from the requested height", edit(A, "tx", lambda v: v.__setitem__("blockNumber", hex(int(v["blockNumber"], 16) + 1))), "REJECT"),
            ("tx.blockHash differs from block.hash (block served)", edit(A, "tx", lambda v: v.__setitem__("blockHash", bump_hash(v["blockHash"]))), "REJECT"),
            ("tx.to is another address", edit(A, "tx", lambda v: v.__setitem__("to", "0x" + "11" * 20)), "REJECT"),
            ("calldata has another selector", edit(A, "tx", lambda v: v.__setitem__("input", "0x00000000" + v["input"][10:])), "REJECT"),
            ("calldata one byte short", edit(A, "tx", lambda v: v.__setitem__("input", v["input"][:-2])), "REJECT"),
            ("two Anchored logs for the tx in eth_getLogs", edit(A, "logs", lambda v: v.append(dict(v[0], logIndex=hex(int(v[0]["logIndex"], 16) + 1)))), "REJECT"),
            ("event topic0 is not Anchored (both copies)", logs_edit(A, lambda x: x["topics"].__setitem__(0, "0x" + "22" * 32)), "REJECT"),
            ("event root differs from calldata root (both copies)", logs_edit(A, lambda x: x["topics"].__setitem__(1, "0x" + "33" * 32)), "REJECT"),
            ("event who differs from tx.from (both copies)", logs_edit(A, lambda x: x["topics"].__setitem__(3, "0x" + "00" * 12 + "44" * 20)), "REJECT"),
            ("event blockHash differs from block.hash (both copies)", logs_edit(A, lambda x: x.__setitem__("blockHash", bump_hash(x["blockHash"]))), "REJECT"),
            ("Anchored log with 3 topics (both copies)", logs_edit(A, lambda x: x["topics"].pop()), "REJECT"),
            # event shape in each copy, whether or not the tx or the block was served
            ("single source; block unavailable; event data 31 bytes (both copies)",
             all_(single, sete(A, "block"), logs_edit(A, lambda x: x.__setitem__("data", x["data"][:-2]))), "REJECT"),
            ("single source; tx unavailable, receipt without from; who word not an address (both copies)",
             all_(single, sete(A, "tx"), edit(A, "receipt", lambda v: v.pop("from")),
                  logs_edit(A, lambda x: x["topics"].__setitem__(3, "0x" + "ff" * 12 + x["topics"][3][26:]))), "REJECT"),
            ("event data two 32-byte words (both copies; block served)", logs_edit(A, lambda x: x.__setitem__("data", x["data"] + "00" * 32)), "REJECT"),
            ("who word with nonzero leading bytes (both copies; tx served)",
             logs_edit(A, lambda x: x["topics"].__setitem__(3, "0x" + "ff" * 12 + x["topics"][3][26:])), "REJECT"),
            ("only the eth_getLogs copy has 3 topics", edit(A, "logs", lambda v: [x["topics"].pop() for x in v]), "REJECT"),
            ("event blockNumber differs (both copies)", logs_edit(A, lambda x: x.__setitem__("blockNumber", hex(int(x["blockNumber"], 16) + 1))), "REJECT"),
            # supplementary checks
            ("receipt.blockNumber differs", edit(A, "receipt", lambda v: v.__setitem__("blockNumber", hex(int(v["blockNumber"], 16) + 1))), "REJECT"),
            ("receipt.blockHash differs from block.hash", edit(A, "receipt", lambda v: v.__setitem__("blockHash", bump_hash(v["blockHash"]))), "REJECT"),
            ("receipt holds no Anchored log", edit(A, "receipt", lambda v: v.__setitem__("logs", [])), "REJECT"),
            ("a receipt log names another transaction", edit(A, "receipt", lambda v: [x.__setitem__("transactionHash", bump_hash(x["transactionHash"])) for x in v["logs"]]), "REJECT"),
            ("receipt.to null for a call to the contract", edit(A, "receipt", lambda v: v.__setitem__("to", None)), "REJECT"),
            # across sources: source B self-consistent but different from A
            ("sources report different block timestamps (block and event ts agree on each)",
             all_(edit(B, "block", lambda v: v.__setitem__("timestamp", hex(int(v["timestamp"], 16) + 1))),
                  logs_edit(B, lambda x: x.__setitem__("data", "0x%064x" % (int(x["data"], 16) + 1)))), "REJECT"),
            ("sources report different senders (tx.from, receipt.from and who agree on each)",
             all_(edit(B, "tx", lambda v: v.__setitem__("from", "0x" + "55" * 20)), edit(B, "receipt", lambda v: v.__setitem__("from", "0x" + "55" * 20)),
                  logs_edit(B, lambda x: x["topics"].__setitem__(3, "0x" + "00" * 12 + "55" * 20))), "REJECT"),
            ("sources report different meta (calldata and event agree on each)",
             all_(edit(B, "tx", lambda v: v.__setitem__("input", v["input"][:-64] + "66" * 32)), logs_edit(B, lambda x: x["topics"].__setitem__(2, "0x" + "66" * 32))), "REJECT"),
            ("sources report different log indexes (receipt and eth_getLogs agree on each)",
             logs_edit(B, lambda x: x.__setitem__("logIndex", hex(int(x["logIndex"], 16) + 7))), "REJECT"),
            # unusable answers: not evidence, not contradiction
            ("tx malformed (from) while carrying another blockHash: not used either way",
             edit(A, "tx", lambda v: (v.__setitem__("from", "0x12"), v.__setitem__("blockHash", bump_hash(v["blockHash"])))), "PASS_REDUCED"),
            ("eth_getLogs transactionIndex null (null is not absent)", edit(A, "logs", lambda v: [x.__setitem__("transactionIndex", None) for x in v]), "PASS_REDUCED"),
            ("block.timestamp malformed", edit(A, "block", lambda v: v.__setitem__("timestamp", "0x0" + v["timestamp"][2:])), "PASS_REDUCED"),
            ("receipt.from malformed", edit(A, "receipt", lambda v: v.__setitem__("from", "0x12")), "PASS_REDUCED"),
            # --expected against what each answer reports, also without the tx or the block (re-audit 03);
            # single source, so no cross-source comparison is involved
            ("single source; tx unavailable; both log copies report a meta other than expected (re-audit 03)",
             all_(single, sete(A, "tx"), logs_edit(A, lambda x: x["topics"].__setitem__(2, "0x" + "11" * 32))), ("REJECT", "INCOMPLETE")),
            ("single source; block unavailable; both log copies report a ts other than expected (re-audit 03)",
             all_(single, sete(A, "block"), logs_edit(A, lambda x: x.__setitem__("data", "0x" + "00" * 31 + "01"))), ("REJECT", "INCOMPLETE")),
            ("single source; tx and block unavailable; both log copies report a log index other than expected",
             all_(single, sete(A, "tx"), sete(A, "block"), logs_edit(A, lambda x: x.__setitem__("logIndex", hex(int(x["logIndex"], 16) + 7)))), ("REJECT", "INCOMPLETE")),
            ("single source; tx unavailable; receipt.from and who report a sender other than expected",
             all_(single, sete(A, "tx"), edit(A, "receipt", lambda v: v.__setitem__("from", "0x" + "55" * 20)),
                  logs_edit(A, lambda x: x["topics"].__setitem__(3, "0x" + "00" * 12 + "55" * 20))), ("REJECT", "INCOMPLETE")),
            ("single source; block unavailable; tx, receipt and logs agree on a block hash other than expected",
             all_(single, other_block_hash(A), sete(A, "block")), ("REJECT", "INCOMPLETE"))]]


def _failed_checks(r, urls):
    """every failed check of a result, by name: local, per source (A = first source, B = second),
    across sources"""
    lab = {u: "AB"[i] for i, u in enumerate(urls)}
    out = [c["name"] for c in r["local_checks"] if c["result"] == "FAIL"]
    out += [f"{c['name']} @{lab.get(p['rpc'], p['rpc'])}" for p in r["sources"] for c in p["checks"] if c["result"] == "FAIL"]
    out += [c["name"] for c in r["cross_source_checks"] if c["result"] == "FAIL"]
    return out


def cmd_negative(args):
    import copy

    def read_disk(name):
        return _read_bytes(os.path.join(args.batch_dir, name), "segment file")
    try:
        desc_raw = _read_bytes(os.path.join(args.batch_dir, "batch.json"), "batch.json")
        exp_raw0 = _read_bytes(args.expected, "expected file") if args.expected is not None else None
        rec = parse_recording(parse_input_json(_read_bytes(args.responses, "responses file"), "responses file"))
        if len(rec) != 2:
            raise InputError("the responses file must hold two sources")
        prep = prepare_verify(desc_raw, read_disk, exp_raw0, [u for u, _ in rec])
    except InputError as e:
        print(f"INPUT ERROR: {e}")
        return 3
    desc0, files0, exp_b = prep["desc"], prep["files"], prep["exp"]
    exp0 = load_json(exp_raw0) if exp_raw0 is not None else None
    urls = [u for u, _ in rec]
    base = [[u, fetch_anchor(_replay(c), desc0["anchor"])] for u, c in rec]
    if any(st != "ok" or v is None for _, raw in base for st, v in raw.values()):
        print("INPUT ERROR: negative controls need a recording in which both sources answered every call "
              "(for example output/verify_5643.rpc_responses.json)")
        return 3
    bad = 0
    print(f"negative controls  batch {desc0['batch_ref']}  responses {os.path.basename(args.responses)}  sources {urls[0]} | {urls[1]}")
    print("\n[1] RPC answers (recorded answers with injected faults; source A = first, B = second)")
    for name, mut, want in _negative_cases(exp_b is not None):
        f = copy.deepcopy(base)
        if mut:
            mut(f)
        r = evaluate(desc0, files0, exp_b, [(u, raw) for u, raw in f])
        got = r["verdict"]
        ok = got == want
        bad += not ok
        print(f"  [{'OK' if ok else 'BAD'}] {name}: expected {want}, got {got}"
              + (f"  | failed: {'; '.join(_failed_checks(r, urls))}" if got == "REJECT" else ""))

    print("\n[2] JSON-RPC response body (bytes as received), method allow list, which answers are retried")
    deep = b"[" * 100000 + b"]" * 100000
    env_cases = [("id differs from request", json.dumps({"jsonrpc": "2.0", "id": 2, "result": "0x1"}).encode(), RpcInvalid),
                 ("jsonrpc field missing", json.dumps({"id": 1, "result": "0x1"}).encode(), RpcInvalid),
                 ("both result and error", json.dumps({"jsonrpc": "2.0", "id": 1, "result": "0x1", "error": {"code": 1}}).encode(), RpcInvalid),
                 ("neither result nor error", json.dumps({"jsonrpc": "2.0", "id": 1}).encode(), RpcInvalid),
                 ("JSON array instead of object", b"[]", RpcInvalid),
                 ("well-formed error answer", json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "x"}}).encode(), RpcUnavailable),
                 ("result given twice (duplicate key)", b'{"jsonrpc": "2.0", "id": 1, "result": "0x1", "result": "0x4cef52"}', RpcInvalid),
                 ("body nested 100000 levels", deep, RpcInvalid),
                 ("NaN in the body", b'{"jsonrpc": "2.0", "id": 1, "result": NaN}', RpcInvalid),
                 ("error object without message (re-audit 03)", b'{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000}}', RpcInvalid),
                 ("error message is a number (re-audit 03)", b'{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": 5}}', RpcInvalid),
                 ("error code is a string", b'{"jsonrpc": "2.0", "id": 1, "error": {"code": "-32000", "message": "x"}}', RpcInvalid),
                 ("error code is a boolean", b'{"jsonrpc": "2.0", "id": 1, "error": {"code": true, "message": "x"}}', RpcInvalid),
                 ("error is not an object", b'{"jsonrpc": "2.0", "id": 1, "error": "x"}', RpcInvalid),
                 ("error with the optional data member", b'{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "x", "data": null}}', RpcUnavailable),
                 ("a method outside the read-only list is refused before sending", None, RpcInvalid)]
    for name, body, want in env_cases:
        try:
            if body is None:
                Source("http://127.0.0.1:9").call("eth_sendRawTransaction", ["0x00"]); got = "accepted"
            else:
                decode_body(body, 1); got = "accepted"
        except (RpcInvalid, RpcUnavailable) as e:
            got = type(e).__name__
        ok = got == want.__name__
        bad += not ok
        print(f"  [{'OK' if ok else 'BAD'}] {name}: expected {want.__name__}, got {got}")
    # which answers are retried: decided by the same function the client uses, on the answer itself
    err = lambda code, msg: json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": msg}}).encode()
    retry_cases = [("error code -32005: retried", err(-32005, "limit exceeded"), True),
                   ("error code -32000 whose message quotes 'rpc error -32005': not retried (re-audit 04)", err(-32000, "upstream: rpc error -32005"), False),
                   ("error code -320050 (prefix -32005): not retried (re-audit 04)", err(-320050, "app"), False),
                   ("error code -32000: not retried", err(-32000, "failed"), False),
                   ("HTTP 429: retried", 429, True),
                   ("HTTP 500: not retried", 500, False)]
    for name, body, want in retry_cases:
        if isinstance(body, int):
            e = urllib.error.HTTPError("http://127.0.0.1:9", body, "status", {}, None)
        else:
            try:
                decode_body(body, 1); e = None
            except (RpcInvalid, RpcUnavailable) as x:
                e = x
        got = bool(e is not None and _retryable(e))
        ok = got == want
        bad += not ok
        print(f"  [{'OK' if ok else 'BAD'}] {name}: expected {'retried' if want else 'not retried'}, got {'retried' if got else 'not retried'}")

    print("\n[3] inputs (batch.json, segment file, --expected, --rpc), through the verify path"
          " (bytes as read from disk; RPC answers replayed; calls counted)")
    calls_by_url = dict(rec)

    def through_verify(desc_raw, fl, exp_raw, rpcs, timeout=None, alias=False):
        calls = [0]

        def make_source(url):
            # alias: a fixed test URL replays the recording of the first source
            src = _replay(calls_by_url[url] if not alias else calls_by_url[urls[0]])
            inner = src.call

            def counted(method, params):
                calls[0] += 1
                return inner(method, params)
            src.call = counted
            return src

        def read_file(name):
            if name not in fl:
                raise InputError("segment file missing")
            return fl[name]
        try:
            r, _ = fetch_and_evaluate(prepare_verify(desc_raw, read_file, exp_raw, rpcs, timeout), make_source)
            return r["verdict"], calls[0], _failed_checks(r, urls)
        except InputError as e:
            return "INPUT_ERROR", calls[0], [str(e)]

    sg0 = desc0["segments"][0]["file"]
    nl = "\n"

    def resha(d, fl):
        d["segments"][0]["sha256"] = hashlib.sha256(fl[sg0]).hexdigest()

    def setfile(fl, data):
        fl[sg0] = data

    def dup_key(obj, key):
        return ('{"%s": "x", ' % key + json.dumps(obj)[1:]).encode()

    d_cases = [
        ("top level is an array", lambda d, fl, e: {"desc_raw": json.dumps([d]).encode()}, "INPUT_ERROR"),
        ("format is an array", lambda d, fl, e: d.__setitem__("format", [1]), "INPUT_ERROR"),
        ("record_count is a string", lambda d, fl, e: d["segments"][0].__setitem__("record_count", "3"), "INPUT_ERROR"),
        ("file name with a path", lambda d, fl, e: d["segments"][0].__setitem__("file", "../" + sg0), "INPUT_ERROR"),
        ("file name with a trailing newline", lambda d, fl, e: d["segments"][0].__setitem__("file", sg0 + nl), "INPUT_ERROR"),
        ("sha256 with a trailing newline", lambda d, fl, e: d["segments"][0].__setitem__("sha256", d["segments"][0]["sha256"] + nl), "INPUT_ERROR"),
        ("anchor tx_hash malformed", lambda d, fl, e: d["anchor"].__setitem__("tx_hash", "0x1234"), "INPUT_ERROR"),
        ("anchor tx_hash with a trailing newline", lambda d, fl, e: d["anchor"].__setitem__("tx_hash", d["anchor"]["tx_hash"] + nl), "INPUT_ERROR"),
        ("anchor on another contract", lambda d, fl, e: d["anchor"].__setitem__("contract", "0x" + "11" * 20), "INPUT_ERROR"),
        ("segment file missing", lambda d, fl, e: fl.pop(sg0), "INPUT_ERROR"),
        ("batch.json holds null", lambda d, fl, e: {"desc_raw": b"null"}, "INPUT_ERROR"),
        ("batch.json nested 100000 levels", lambda d, fl, e: {"desc_raw": deep}, "INPUT_ERROR"),
        ("batch.json with a key given twice", lambda d, fl, e: {"desc_raw": dup_key(d, "batch_ref")}, "INPUT_ERROR"),
        ("two segments name one file", lambda d, fl, e: (d.__setitem__("segment_count", 2),
                                                         d["segments"].append(dict(d["segments"][0], index=1))), "INPUT_ERROR"),
        ("--expected file holds null (re-audit 02 F5)", lambda d, fl, e: {"exp_raw": b"null"}, "INPUT_ERROR"),
        ("--expected file is empty", lambda d, fl, e: {"exp_raw": b""}, "INPUT_ERROR"),
        ("--expected file nested 100000 levels (re-audit 02 F5)", lambda d, fl, e: {"exp_raw": deep}, "INPUT_ERROR"),
        ("--expected file is an array", lambda d, fl, e: {"exp_raw": b"[]"}, "INPUT_ERROR"),
        ("same --rpc URL twice (re-audit 02 F2)", lambda d, fl, e: {"rpcs": [urls[0], urls[0]]}, "INPUT_ERROR"),
        # alias cases: fixed test URL pairs that do not depend on the recording's URLs; every alias
        # replays the first source's recorded answers (the .invalid names are never contacted)
        ("same server written differently (upper-case host, :443, trailing /): two sources",
         lambda d, fl, e: {"rpcs": ["https://alias.invalid", "https://ALIAS.INVALID:443/"], "alias": True, "calls": 14}, "PASS"),
        ("/rpc and /rpc? are two sources (re-audit 05)",
         lambda d, fl, e: {"rpcs": ["https://alias.invalid/rpc", "https://alias.invalid/rpc?"], "alias": True, "calls": 14}, "PASS"),
        ("/rpc and :443/rpc are two sources (re-audit 05)",
         lambda d, fl, e: {"rpcs": ["https://alias.invalid/rpc", "https://alias.invalid:443/rpc"], "alias": True, "calls": 14}, "PASS"),
        ("/rpc and /rpc?view= are two sources (re-audit 05)",
         lambda d, fl, e: {"rpcs": ["https://alias.invalid/rpc", "https://alias.invalid/rpc?view="], "alias": True, "calls": 14}, "PASS"),
        ("--rpc not an http(s) URL", lambda d, fl, e: {"rpcs": ["ftp://" + urls[0].split("://", 1)[1], urls[1]]}, "INPUT_ERROR"),
        ("--rpc with a trailing newline", lambda d, fl, e: {"rpcs": [urls[0] + nl, urls[1]]}, "INPUT_ERROR"),
        ("batch.json with NaN", lambda d, fl, e: {"desc_raw": json.dumps(d).replace('"segment_count": 1', '"segment_count": NaN').encode()}, "INPUT_ERROR"),
        ("--rpc with a fragment", lambda d, fl, e: {"rpcs": [urls[0] + "#x", urls[1]]}, "INPUT_ERROR"),
        ("--rpc with an empty fragment (trailing #) (re-audit 04)", lambda d, fl, e: {"rpcs": [urls[0] + "/#", urls[1]]}, "INPUT_ERROR"),
        ("--rpc without a host", lambda d, fl, e: {"rpcs": ["https:///", urls[1]]}, "INPUT_ERROR"),
        ("--rpc with user information added: two sources",
         lambda d, fl, e: {"rpcs": ["https://alias.invalid/rpc", "https://user:pw@alias.invalid/rpc"], "alias": True, "calls": 14}, "PASS"),
        ("--timeout 0", lambda d, fl, e: {"timeout": 0}, "INPUT_ERROR"),
        ("--timeout 601", lambda d, fl, e: {"timeout": 601}, "INPUT_ERROR"),
        ("--timeout 600 (upper bound accepted)", lambda d, fl, e: {"timeout": 600}, "PASS"),
        ("batch.json carrying a batch_root field (not read: the root is recomputed)", lambda d, fl, e: d.__setitem__("batch_root", "0" * 64), "PASS"),
        ("segment index 1 for the first segment", lambda d, fl, e: d["segments"][0].__setitem__("index", 1), "REJECT"),
        ("record_size declared 73", lambda d, fl, e: d["format"].__setitem__("record_size", 73), "REJECT"),
        ("leaf_offset declared 0", lambda d, fl, e: d["format"].__setitem__("leaf_offset", 0), "REJECT"),
        ("version_offset declared 0", lambda d, fl, e: d["format"].__setitem__("version_offset", 0), "REJECT"),
        ("leaf_size declared 31", lambda d, fl, e: d["format"].__setitem__("leaf_size", 31), "REJECT"),
        ("record_version declared 1", lambda d, fl, e: d["format"].__setitem__("record_version", 1), "REJECT"),
        ("leaf_hash_algorithm declared sha256", lambda d, fl, e: d["format"].__setitem__("leaf_hash_algorithm", "sha256"), "REJECT"),
        ("segment_merkle_root_algorithm declared another rule", lambda d, fl, e: d["format"].__setitem__("segment_merkle_root_algorithm", "x"), "REJECT"),
        ("batch_root_algorithm declared another rule", lambda d, fl, e: d["format"].__setitem__("batch_root_algorithm", "x"), "REJECT"),
        ("segment_count 2 with one segment", lambda d, fl, e: d.__setitem__("segment_count", 2), "REJECT"),
        ("sha256 differs from the file", lambda d, fl, e: d["segments"][0].__setitem__("sha256", "0" * 64), "REJECT"),
        ("file one byte short", lambda d, fl, e: setfile(fl, fl[sg0][:-1]), "REJECT"),
        ("record version byte 1", lambda d, fl, e: (setfile(fl, fl[sg0][:62] + b"\x01" + fl[sg0][63:]), resha(d, fl)), "REJECT"),
        ("leaf bit flipped, sha256 updated", lambda d, fl, e: (setfile(fl, fl[sg0][:24] + bytes([fl[sg0][24] ^ 1]) + fl[sg0][25:]), resha(d, fl)), "REJECT"),
    ]
    if exp0 is not None:
        ref = desc0["batch_ref"]
        d_cases += [
            ("--expected block_hash differs", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("block_hash", "0x" + "00" * 32), "REJECT"),
            ("--expected block_hash with a trailing newline", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("block_hash", e["batches"][ref]["anchor"]["block_hash"] + nl), "INPUT_ERROR"),
            ("--expected segment root with a trailing newline", lambda d, fl, e: e["batches"][ref]["segment_roots"].__setitem__(0, e["batches"][ref]["segment_roots"][0] + nl), "INPUT_ERROR"),
            ("--expected entry lacks batch_root", lambda d, fl, e: e["batches"][ref].pop("batch_root"), "INPUT_ERROR"),
            ("--expected file with a key given twice", lambda d, fl, e: {"exp_raw": dup_key(e, "type")}, "INPUT_ERROR"),
            ("--expected file of another type", lambda d, fl, e: e.__setitem__("type", "x"), "INPUT_ERROR"),
            ("--expected file has no entry for this batch", lambda d, fl, e: e["batches"].pop(ref), "INPUT_ERROR"),
            ("--expected batch_slug differs", lambda d, fl, e: e["batches"][ref].__setitem__("batch_slug", "x"), "REJECT"),
            ("--expected record_count differs", lambda d, fl, e: e["batches"][ref].__setitem__("record_count", 4), "REJECT"),
            ("--expected segment root differs", lambda d, fl, e: e["batches"][ref]["segment_roots"].__setitem__(0, "0" * 64), "REJECT"),
            ("--expected batch_root differs", lambda d, fl, e: e["batches"][ref].__setitem__("batch_root", "0" * 64), "REJECT"),
            ("--expected tx_hash differs from batch.json", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("tx_hash", "0x" + "00" * 32), "REJECT"),
            ("--expected block_number differs from batch.json", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("block_number", 1), "REJECT"),
            ("--expected log_index differs", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("log_index", 99), "REJECT"),
            ("--expected sender differs", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("sender", "0x" + "11" * 20), "REJECT"),
            ("--expected meta differs", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("meta", "0x" + "11" * 32), "REJECT"),
            ("--expected event_ts differs", lambda d, fl, e: e["batches"][ref]["anchor"].__setitem__("event_ts", 1), "REJECT"),
        ]
    for name, fn, want in d_cases:
        d, fl, e = copy.deepcopy(desc0), dict(files0), copy.deepcopy(exp0)
        out = fn(d, fl, e)
        out = out if isinstance(out, dict) else {}
        desc_raw_c = out.get("desc_raw", json.dumps(d).encode())
        exp_raw_c = out["exp_raw"] if "exp_raw" in out else (json.dumps(e).encode() if exp0 is not None else None)
        got, calls, why = through_verify(desc_raw_c, fl, exp_raw_c, out.get("rpcs", urls), out.get("timeout"), out.get("alias", False))
        ok = got == want and (got != "INPUT_ERROR" or calls == 0) and calls == out.get("calls", calls)
        bad += not ok
        print(f"  [{'OK' if ok else 'BAD'}] {name}: expected {want}, got {got}; RPC calls {calls}"
              + (f"  | {'failed' if got == 'REJECT' else 'error'}: {'; '.join(why)}" if got in ("REJECT", "INPUT_ERROR") else ""))

    print("\n[4] command-line options (the command's own parser) and output files (the function verify uses;"
          " nothing is written)")
    rp, ep = args.responses, args.expected or "expected.json"
    o_cases = [
        ("--timeout given once", ["verify", "b", "--timeout", "20"], "PARSED"),
        ("--timeout twice, first value = default (20 then 30)", ["verify", "b", "--timeout", "20", "--timeout", "30"], "INPUT_ERROR"),
        ("--timeout twice, first value not default (25 then 30)", ["verify", "b", "--timeout", "25", "--timeout", "30"], "INPUT_ERROR"),
        ("--timeout twice, as --timeout=20 and an abbreviation", ["verify", "b", "--timeout=20", "--time", "30"], "INPUT_ERROR"),
        ("--expected twice, same file", ["verify", "b", "--expected", ep, "--expected", ep], "INPUT_ERROR"),
        ("--out-json twice", ["verify", "b", "--out-json", "a.json", "--out-json", "b.json"], "INPUT_ERROR"),
        ("--save-responses twice, same file", ["verify", "b", "--save-responses", "a.json", "--save-responses", "a.json"], "INPUT_ERROR"),
        ("negative --responses twice, same file", ["negative", "b", "--responses", rp, "--responses", rp], "INPUT_ERROR"),
        ("negative --expected twice, same file", ["negative", "b", "--responses", rp, "--expected", ep, "--expected", ep], "INPUT_ERROR"),
        ("--rpc twice (repeatable; endpoints are checked later)", ["verify", "b", "--rpc", "https://a.example", "--rpc", "https://b.example"], "PARSED"),
        ("unknown option", ["verify", "b", "--bogus"], "INPUT_ERROR"),
    ]
    nowhere = os.path.join(os.path.dirname(os.path.abspath(rp)), "m3-negative-never-created.json")
    o_cases += [
        ("--out-json names an existing file", ("out", [rp, None], "File exists"), "INPUT_ERROR"),
        ("--out-json and --save-responses name one file", ("out", [nowhere, nowhere], "different files"), "INPUT_ERROR"),
    ]
    for name, argv, want in o_cases:
        try:
            if argv[0] == "out":
                try:
                    _open_outputs(argv[1]); got = "OPENED"
                except InputError as e:
                    got = "INPUT_ERROR" if argv[2] in str(e) else f"INPUT_ERROR ({e})"
                if os.path.exists(nowhere):
                    got += " but a file was created"
            else:
                build_parser().parse_args(argv); got = "PARSED"
        except _UsageError:
            got = "INPUT_ERROR"
        ok = got == want
        bad += not ok
        print(f"  [{'OK' if ok else 'BAD'}] {name}: expected {want}, got {got}")
    print(f"\nNEGATIVE CONTROLS {'ALL DETECTED' if not bad else str(bad) + ' NOT AS EXPECTED'}")
    return 0 if not bad else 1


def cmd_selftest(_args):
    ok = True
    for n, want in _B3_VECTORS:
        got = blake3(bytes(i % 251 for i in range(n))).hex()
        good = got == want
        ok &= good
        print(f"blake3(len {n:>6}) = {got}  {'OK' if good else 'BAD expected ' + want}")
    a, b, c = (bytes([x]) * 32 for x in (1, 2, 3))
    r3 = merkle_root([a, b, c])
    want3 = blake3(blake3(a + b) + blake3(c + c))
    good = r3 == want3 and merkle_root([a]) == a
    ok &= good
    print(f"merkle rule (pair concat, odd last node duplicated, single node = root) {'OK' if good else 'BAD'}")
    # multi-segment aggregation is not exercised by the published batches (one segment each);
    # it is checked here on a synthetic two-segment batch against the rule written out.
    def rec(leaf):
        return b"\x00" * 24 + leaf + b"\x00" * 6 + bytes([RECORD_VERSION_BLAKE3]) + b"\x00" * 9
    s0, s1 = rec(a) + rec(b) + rec(c), rec(c) + rec(a)
    desc = {"format": dict(FORMAT), "segment_count": 2,
            "segments": [{"index": 0, "file": "segment0.evidence.bin", "record_count": 3, "sha256": hashlib.sha256(s0).hexdigest()},
                         {"index": 1, "file": "segment1.evidence.bin", "record_count": 2, "sha256": hashlib.sha256(s1).hexdigest()}]}
    _, got2, _ = recompute(desc, {"segment0.evidence.bin": s0, "segment1.evidence.bin": s1})
    good = got2 == blake3(want3 + blake3(c + a))
    ok &= good
    print(f"two-segment batch root = BLAKE3(segment_root0 || segment_root1) (synthetic) {'OK' if good else 'BAD'}")
    # known structural property of the rule (documented, not a defect of this verifier):
    # [a,b,c], [a,b,c,c] and the two-node list [H(a||b), H(c||c)] share one root.
    good = merkle_root([a, b, c, c]) == r3 and merkle_root([blake3(a + b), blake3(c + c)]) == r3
    ok &= good
    print(f"rule property: [a,b,c] = [a,b,c,c] = [H(a||b), H(c||c)] as roots {'OK (as documented)' if good else 'BAD'}")
    print(f"keccak256(\"Anchored(bytes32,bytes32,address,uint256)\") = 0x{ANCHORED_TOPIC0}")
    print(f"M1 module pinned sha256 {M1_SHA256} OK (Keccak-256 self-test ran at import)")
    print("SELFTEST " + ("OK" if ok else "FAILED"))
    return 0 if ok else 1


class _UsageError(InputError):
    def __init__(self, parser, message):
        super().__init__(message)
        self.parser = parser


class _Parser(argparse.ArgumentParser):
    """usage errors are input errors: exit 3 (argparse's own 2 would read as INCOMPLETE)"""
    def error(self, message):
        raise _UsageError(self, message)


class _Once(argparse.Action):
    """a single-value option given twice is an input error, not 'the last one wins'. Whether
    the option was given is recorded per option, whatever its first value (a first value
    equal to the default counts as given)."""
    def __call__(self, parser, namespace, values, option_string=None):
        given = namespace.__dict__.setdefault("_options_given", set())
        if self.dest in given:
            parser.error(f"{option_string} given more than once")
        given.add(self.dest)
        setattr(namespace, self.dest, values)


def build_parser():
    ap = _Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    for name in ("verify", "negative"):
        p = sp.add_parser(name)
        p.add_argument("batch_dir")
        p.add_argument("--expected", action=_Once, help="optional: expected values file (expected/m3_expected.json)")
        if name == "verify":
            p.add_argument("--rpc", action="append", help="JSON-RPC URL (repeatable, each exact URL string once); default: the two M1 Arc Testnet endpoints")
            p.add_argument("--timeout", type=int, default=20, action=_Once)
            p.add_argument("--out-json", action=_Once)
            p.add_argument("--save-responses", action=_Once)
            p.add_argument("--verbose", action="store_true")
        else:
            p.add_argument("--responses", required=True, action=_Once, help="the bundled recording output/verify_5643.rpc_responses.json")
    return ap


def main():
    try:
        args = build_parser().parse_args()
    except _UsageError as e:
        e.parser.print_usage(sys.stderr)
        print(f"INPUT ERROR: {e}")
        return 3
    return {"verify": cmd_verify, "negative": cmd_negative, "selftest": cmd_selftest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
