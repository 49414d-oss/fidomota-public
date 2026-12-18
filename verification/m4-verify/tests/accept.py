#!/usr/bin/env python3
"""Was this run's result delivered, and is it the result of this command, over this scope and these files? (guide 10.3)

usage (from the directory the verify command was run in):
  python3 -I -B tests/accept.py --exit N --stdout FILE --result FILE [--responses FILE] -- <the verify arguments>

Exit 0 and the last line "DELIVERED <verdict> (exit N)" only when every term of the run contract holds:
  delivery   the result file is complete strict JSON of type fidomota.m4.verify_result.v2, written by the verifier of this
             package (program_sha256) with the pinned M3 module; its verdict, its exit_code, the process exit code and the
             last console line "OVERALL <verdict> (exit N)" agree;
  command    its command.argv is exactly the verify arguments after "--", and command.profile is their --profile;
             --result is the file their --out-json names;
  scope      its checks are exactly the profile's (guide 2), in order; each is performed exactly when the target names the
             evidence it needs, and a check not performed is INCOMPLETE; each performed network check read exactly the
             sources of its section, and those are the given URLs, else the replayed file's, else the default endpoints;
             each domain's verdict is the worst of its checks and the run's verdict the worst of its domains;
  inputs     the inventory is exactly the files a run of these arguments reads (the input plan, derived here from the command,
             the target, the trust policy and the batch descriptor; and the re-verifier build files RECEIPT's provenance
             records it read, whether or not it was then established: both when established), and each has, now, the SHA-256
             and size the result states, the build files also the SHA-256 the provenance read; the mode is replay exactly
             when --replay is given;
  records    each performed check's execution record agrees with its verdict: the records the verdict needs are there, in
             their form, and the verdict is the one its recorded findings give by the precedence of guide 3.3-3.5 (a
             contradiction: REJECT; else a defect or a gap: INCOMPLETE; FAST: M3's recorded verdict, one value; what M3's
             result holds beyond its verdict is the pinned M3's own judgement and is not checked here). DEEP and settlement: every source records every row of the row plan (derived here from the target
             and the trust policy), each contradicted or defective row is among the check's contradictions or defects, a PASS
             has every row of every source holding, a PASS_REDUCED every required row of one source. RECEIPT: provenance and
             execution in order; a PASS records an established, started, completed, attributed run, exit 0, its report, the
             inventory's binary and receipt, the trust-policy image ID and the 109-byte journal built here, equal to the
             receipt's; a REJECT a completed run that failed verification. BATCH_RECOMPUTE: a PASS records the root and local
             checks that passed;
  outputs    --responses is given exactly when the arguments save responses, names the same file, and that file's SHA-256 is
             saved_responses_sha256 (null when nothing was saved).
Otherwise exit 1 and "NOT DELIVERED: <why>". It does not judge the evidence: no check's verdict is computed here. It reads
the command, the files and the result's own records: how the stated verdicts aggregate (worst of, guide 3.6) and whether
each agrees with its recorded execution."""
import collections, hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
RELEASE = os.path.dirname(PKG)
RESULT_TYPE = "fidomota.m4.verify_result.v2"
M3_FILE = os.path.join(RELEASE, "m3-arc-testnet", "verifier", "m3_batch_verifier.py")
M1_MODULE = os.path.join(RELEASE, "m3-arc-testnet", "verifier", "m1_public_verifier.py")  # the M1 module the pinned M3 loads
VERIFIER = os.path.join(PKG, "verifier", "fidomota_verify.py")
CODE = {"PASS": 0, "PASS_REDUCED": 4, "REJECT": 1, "INCOMPLETE": 2}
RANK = {"PASS": 0, "PASS_REDUCED": 1, "INCOMPLETE": 2, "REJECT": 3}
# guide section 2 (profiles), 3.6 (domains), 8 (the evidence each check needs), 9 (sections and default endpoints)
PROFILES = {"FAST": ["BATCH_RECOMPUTE", "FAST_ANCHOR"], "DEEP": ["BATCH_RECOMPUTE", "RECEIPT", "DEEP_ANCHOR"],
            "DUAL": ["BATCH_RECOMPUTE", "FAST_ANCHOR", "RECEIPT", "DEEP_ANCHOR", "BATCH_BINDING"],
            "SETTLEMENT": ["SETTLEMENT_REFERENCE"],
            "FULL": ["BATCH_RECOMPUTE", "FAST_ANCHOR", "RECEIPT", "DEEP_ANCHOR", "BATCH_BINDING", "SETTLEMENT_REFERENCE"]}
NEEDS = {"BATCH_RECOMPUTE": ["batch"], "FAST_ANCHOR": ["batch"], "RECEIPT": ["receipt", "batch"],
         "DEEP_ANCHOR": ["deep_anchor", "receipt", "batch"], "BATCH_BINDING": ["batch", "receipt", "deep_anchor"],
         "SETTLEMENT_REFERENCE": ["settlement_reference"]}
SECTION = {"FAST_ANCHOR": ("fast", "--rpc-arc"), "DEEP_ANCHOR": ("deep", "--rpc-sepolia"), "SETTLEMENT_REFERENCE": ("settlement", "--rpc-arc")}
DEFAULTS = {"--rpc-arc": ["https://rpc.testnet.arc.io", "https://rpc.blockdaemon.testnet.arc.io"],
            "--rpc-sepolia": ["https://sepolia.gateway.tenderly.co", "https://sepolia.drpc.org"]}
VALUED = ("--profile", "--target", "--policy", "--reverifier-build", "--rpc-arc", "--rpc-sepolia", "--replay", "--out-json",
          "--save-responses", "--timeout")


class No(Exception):
    pass


def sha_file(path, what):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise No(f"cannot read {what} {path}: {e}")
    return hashlib.sha256(raw).hexdigest(), len(raw), raw


def strict_json(raw, what):
    def pairs(ps):
        d = {}
        for k, v in ps:
            if k in d:
                raise ValueError(f"duplicate key {k}")
            d[k] = v
        return d
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    except ValueError as e:
        raise No(f"{what} is not strict JSON: {e}")


def parse_verify_args(cmd):
    """the verify arguments -> {option: [values]} (flags: [True]); only the options of `verify` (guide 9)"""
    out, i = {}, 0
    while i < len(cmd):
        x = cmd[i]
        name, eq, val = x.partition("=")
        if name == "--verbose" and not eq:
            out.setdefault(name, []).append(True)
            i += 1
        elif name in VALUED:
            if not eq:
                if i + 1 >= len(cmd):
                    raise No(f"the verify arguments end after {name}")
                val, i = cmd[i + 1], i + 1
            out.setdefault(name, []).append(val)
            i += 1
        else:
            raise No(f"{x!r} is not an argument of verify")
    for o in VALUED:
        if o not in ("--rpc-arc", "--rpc-sepolia") and len(out.get(o, [])) > 1:
            raise No(f"{o} is given more than once")
    return out


def recorded_urls(raw):
    """the source URLs of each section of a responses file (an M3 recording is the fast section)"""
    rec = strict_json(raw, "the replayed file")
    if isinstance(rec, list):
        return {"fast": [s["rpc"] for s in rec], "deep": [], "settlement": []}
    return {k: [s["rpc"] for s in rec.get(k, [])] for k in ("fast", "deep", "settlement")}


def same_file(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def inv_path(p):
    """a file as the inventory names it: relative to the release when inside it, else absolute (links resolved)"""
    real, root = os.path.realpath(p), os.path.realpath(RELEASE)
    return os.path.relpath(real, root) if real.startswith(root + os.sep) else real


def input_plan(target_path, policy_path, replay, tgt, pol):
    """the files a run of these arguments reads, as (role, file), derived here from the command, the target, the trust policy
    and the batch descriptor (guide 8, 10.2), never from the result: the program files; the target and the trust policy; the
    files the target names (batch descriptor and its segments, published batch expectations of the trust policy, receipt,
    payload, supplementary files, M1 file); the replayed file. The re-verifier build files are added by the caller"""
    tdir, pdir = os.path.dirname(os.path.abspath(target_path)), os.path.dirname(os.path.abspath(policy_path))
    plan = [("program", VERIFIER), ("M3 module", M3_FILE), ("M1 module (loaded by M3)", M1_MODULE),
            ("target", target_path), ("trust policy", policy_path)]
    if "batch" in tgt:
        bdir = os.path.join(tdir, tgt["batch"]["dir"])
        plan.append(("batch.json", os.path.join(bdir, "batch.json")))
        pe = pol.get("published_batch_expectations")
        if pe is not None:
            plan.append(("published batch expectations", os.path.join(pdir, pe["file"])))
        desc = strict_json(sha_file(os.path.join(bdir, "batch.json"), "the batch descriptor")[2], "the batch descriptor")
        plan += [("segment " + sg["file"], os.path.join(bdir, sg["file"])) for sg in desc["segments"]]
    if "receipt" in tgt:
        plan.append(("receipt", os.path.join(tdir, tgt["receipt"]["file"])))
    if "deep_anchor" in tgt:
        plan.append(("payload", os.path.join(tdir, tgt["deep_anchor"]["payload_file"])))
    plan += [(role, os.path.join(tdir, rel)) for role, rel in (tgt.get("supplementary_files") or {}).items()]
    if "settlement_reference" in tgt:
        plan.append(("m1_file", os.path.join(tdir, tgt["settlement_reference"]["m1_expected_file"])))
    if replay is not None:
        plan.append(("replayed responses", replay))
    return [(role, inv_path(p)) for role, p in plan]


HEX64 = re.compile(r"[0-9a-f]{64}")
JOURNAL_HEX = 2 * 109  # the journal is 109 bytes (guide 4.4)
STATUS = ("ok", "missing", "defect", "contra")
BUILD_FILES = {"re-verifier build record": "reverifier_build.json", "re-verifier binary": "reverifier"}
DEEP_ROWS = [("chain id = trust policy", False), ("contract code SHA-256 = trust policy", False),
             ("locator block: number N, hash H, lists T, timestamp", False),
             ("transaction: hash T, block N/H, to A, from S, anchorZkReceipt(6 x bytes32)", False),
             ("receipt: tx T, block N/H, status 1, to A, from S", False),
             ("receipt: every log names T, N, H; exactly one ZkReceiptAnchored log of A (ABI, anchorer S), not removed", False),
             ("eth_getLogs: every entry within its filter (A, N, topic0); exactly one log of T, at the receipt copy's position, "
              "not removed", False),
             ("commitments: calldata = event (both copies) = independent values", False),
             ("event ts = locator block timestamp (this source's)", False), ("finalized block >= N (supplementary)", True)]


def row_plan(name, tgt, pol):
    """the rows a DEEP_ANCHOR or SETTLEMENT_REFERENCE run records for every source, as (row, supplementary), derived here from
    the target and the trust policy (guide 10.2), never from the result"""
    if name == "DEEP_ANCHOR":
        return list(DEEP_ROWS)
    code = pol["settlement"]["contract_code_sha256"]
    rows = [("chain id = trust policy", False), ("state block: finalized (N, H) = the block served at N", False),
            ("state block N >= the target's terminal blocks and the M1 anchor blocks", False),
            ("contract code at H: not empty" + (" and = trust policy" if code else ""), False)]
    for dep in tgt["settlement_reference"]["deposits"]:
        i, reg = dep["deposit_id"], dep["register_tx"] is not None
        pre = f"deposit {i}: "
        rows += [(pre + "getDeposit at H = target, trust policy and M1 anchor", False),
                 (pre + "consumed(consumptionKey) at H = target", False) if reg else
                 (pre + "consumed(consumptionKey) at H = false (supplementary)", True),
                 (pre + "M1 anchor log (receipt or eth_getLogs) = M1 file", False),
                 (pre + "M1 block: the M1 file's hash, lists the M1 tx, <= N", False)]
        for ev in ["Deposited"] + (["EvidenceRegistered"] if reg else []) + [dep["terminal_event"]]:
            rows += [(pre + f"{ev} receipt: the requested tx, status 1, exactly one {ev} log, of deposit {i}", False),
                     (pre + f"{ev} block: the block served at its height has its hash and lists the tx, <= N", False)]
        rows.append((pre + "event order: Deposited < EvidenceRegistered < terminal", False))
    return rows


def strings(x):
    return isinstance(x, list) and all(isinstance(s, str) for s in x)


def rows_agree(c, tgt, pol):
    """DEEP_ANCHOR, SETTLEMENT_REFERENCE: every source records every row of the plan once, with its supplementary flag; a row
    outside the plan records a departure (defect or contradiction), never a holding row; a contradicted row is one of the
    check's contradictions and a defective row one of its defects. -> (sources on which every required row holds, every row
    of every source holds)"""
    name, plan = c["check"], row_plan(c["check"], tgt, pol)
    full, every = 0, True
    for s in c["sources"]:
        url, items = s.get("rpc"), s.get("items")
        if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("item"), str) and i.get("status") in STATUS
                                                  and isinstance(i.get("supplementary"), bool) and isinstance(i.get("detail"), str)
                                                  for i in items):
            raise No(f"{name}: the rows of {url} are not rows of the result form (item, status, supplementary, detail)")
        rows = {}
        for i in items:
            if i["item"] in rows:
                raise No(f"{name}: {url} records the row {i['item']!r} twice")
            rows[i["item"]] = i
        for row, supp in plan:
            if row not in rows or rows[row]["supplementary"] is not supp:
                raise No(f"{name}: {url} does not record the row {row!r}" + ("" if row not in rows else " with its supplementary flag"))
        planned = {row for row, _ in plan}
        for i in items:
            if i["item"] not in planned and i["status"] not in ("defect", "contra"):
                raise No(f"{name}: {url} records the row {i['item']!r}, outside the rows of the check, as {i['status']}")
            if i["status"] == "contra" and f"{url}: {i['item']}: {i['detail']}" not in c["contradictions"]:
                raise No(f"{name}: {url} records the row {i['item']!r} contradicted, but the check's contradictions do not name it")
            if i["status"] == "defect" and not any(d.startswith(f"{url}: {i['item']}: ") for d in c["defects"]):
                raise No(f"{name}: {url} records the row {i['item']!r} defective, but the check's defects do not name it")
        full += all(i["status"] == "ok" for i in items if not i["supplementary"])
        every = every and all(i["status"] == "ok" for i in items)
    return full, every


def records_agree(c, inv, tgt, pol):
    """a performed check's execution record and its verdict, as the result states them, agree (guide 10.3): each record a
    verdict needs is there, in its form, and the verdict is the one its recorded findings give by the precedence of guide
    3.3-3.5 (a contradiction: REJECT; else a defect or gap: INCOMPLETE; else the rows). It does not judge the evidence: it
    reads no answer and decides no row; it reads only the result's own records"""
    name, v = c["check"], c.get("verdict")
    for k in ("contradictions", "defects", "gaps"):
        if not strings(c.get(k)):
            raise No(f"{name}: its {k} are not a list of findings")
    contra, faults = c["contradictions"], c["defects"] + c["gaps"]
    d = c.get("detail")
    if not isinstance(d, dict):
        raise No(f"{name}: no execution record (detail)")
    if name == "FAST_ANCHOR":
        # REJECT when this program recorded a contradiction, otherwise the recorded M3 verdict (guide 3.4). The recorded M3
        # verdict is one value (the check's, its detail's and M3's result's). What M3's result holds beyond its verdict (its
        # sources, their statuses) is the pinned M3's own judgement (its SHA-256 is checked under delivery): not checked here
        m3v, m3r = c.get("m3_verdict"), d.get("m3_result")
        if m3v not in CODE or d.get("m3_verdict") != m3v or not isinstance(m3r, dict) or m3r.get("verdict") != m3v:
            raise No("FAST_ANCHOR: its record does not state one M3 verdict")
        want = "REJECT" if contra else m3v
    elif contra:
        want = "REJECT"
    elif faults:
        want = "INCOMPLETE"
    elif name in ("DEEP_ANCHOR", "SETTLEMENT_REFERENCE"):
        full, every = rows_agree(c, tgt, pol)
        want = "PASS" if every else "PASS_REDUCED" if full else "INCOMPLETE"
    else:
        want = "PASS"
    if name in ("DEEP_ANCHOR", "SETTLEMENT_REFERENCE") and (contra or faults):
        rows_agree(c, tgt, pol)
    if v != want:
        raise No(f"{name} is {v}, its recorded findings give {want} (contradictions {len(contra)}, defects {len(c['defects'])}, "
                 f"gaps {len(c['gaps'])}" + (f", M3 {c.get('m3_verdict')}" if name == "FAST_ANCHOR" else "") + ")")
    if name == "BATCH_RECOMPUTE" and v == "PASS":
        items = d.get("items")
        if not (isinstance(d.get("batch_root"), str) and HEX64.fullmatch(d["batch_root"])) or not isinstance(items, list) \
                or not items or not all(isinstance(x, dict) and x.get("result") == "PASS" for x in items):
            raise No("BATCH_RECOMPUTE is PASS but its record names no recomputed batch root, or a local check that did not pass")
    if name == "RECEIPT":
        ex, prov = d.get("execution"), d.get("provenance")
        keys = ("identity_established", "started", "completed", "attributed")
        if not isinstance(ex, dict) or not all(isinstance(ex.get(k), bool) for k in keys) or not isinstance(prov, dict) \
                or prov.get("status") not in ("ESTABLISHED", "NOT_ESTABLISHED"):
            raise No("RECEIPT: its record does not state the provenance and the four execution facts")
        if ex["identity_established"] != (prov["status"] == "ESTABLISHED") or (ex["started"] and not ex["identity_established"]) \
                or (ex["completed"] and not ex["started"]) or (ex["attributed"] and not ex["completed"]):
            raise No("RECEIPT: its execution record is not in order (identity, then started, completed, attributed)")
        if prov["status"] == "NOT_ESTABLISHED" and not (isinstance(prov.get("reason"), str) and prov["reason"]):
            raise No("RECEIPT: the provenance is not established and its record names no reason")
        out = d.get("reverifier_stdout")
        if v in ("PASS", "REJECT") and not (ex["completed"] and isinstance(out, list) and out and strings(out)):
            raise No(f"RECEIPT is {v} but its record names no completed run of an established re-verifier with its report")
        if v == "REJECT" and (d.get("reverifier_exit") != 1 or out[0] != "RECEIPT_VERIFY_FAIL"):
            raise No("RECEIPT is REJECT but its run record is not a failed verification (exit 1, RECEIPT_VERIFY_FAIL)")
        if v == "PASS":
            if not all(ex[k] for k in keys):
                raise No("RECEIPT is PASS but its record does not name an established, started, completed and attributed run")
            jr, je = d.get("receipt_journal_hex"), d.get("expected_journal_hex")
            if not (isinstance(je, str) and len(je) == JOURNAL_HEX and all(ch in "0123456789abcdef" for ch in je)):
                raise No("RECEIPT is PASS but its record names no journal built here (109 bytes)")
            if d.get("reverifier_exit") != 0 or out[0] != "RECEIPT_VERIFY_OK" \
                    or not (isinstance(d.get("reverifier_sha256"), str) and HEX64.fullmatch(d["reverifier_sha256"])) \
                    or d["reverifier_sha256"] != prov.get("binary_sha256") or prov.get("binary_sha256") != inv.get("re-verifier binary") \
                    or d.get("receipt_file_sha256") != inv.get("receipt") or d.get("image_id") != pol["receipt"]["guest_image_id"] \
                    or jr != je or not {f"journal_hex={je}", f"receipt_file_sha256={d['receipt_file_sha256']}",
                                         f"image_id_words_hex={d['image_id']}"} <= set(out):
                raise No("RECEIPT is PASS but its run record (exit, report, binary, receipt file, image ID, journal) does not "
                         "agree with it or with the input inventory")


def check(o, cmd):
    code = int(o["--exit"])
    try:
        with open(o["--stdout"], encoding="utf-8") as f:
            lines = f.read().splitlines()
        with open(o["--result"], "rb") as f:
            raw = f.read()
    except (OSError, ValueError) as e:
        raise No(f"cannot read the run's outputs: {e}")
    r = strict_json(raw, "the result file")
    # -- delivery
    if not isinstance(r, dict) or r.get("type") != RESULT_TYPE:
        raise No(f"the result file is not a {RESULT_TYPE} result")
    prog = sha_file(VERIFIER, "the verifier")[0]
    if r.get("program_sha256") != prog or r.get("m3_sha256") != sha_file(M3_FILE, "the M3 module")[0]:
        raise No("the result was not written by the verifier of this package with its pinned M3 module")
    v = r.get("verdict")
    if v not in CODE or r.get("exit_code") != CODE[v] or code != CODE[v]:
        raise No(f"verdict {v!r}, exit_code {r.get('exit_code')!r} and process exit {code} do not agree")
    if not lines or lines[-1] != f"OVERALL {v} (exit {code})":
        raise No(f"the last console line is {lines[-1] if lines else None!r}, not 'OVERALL {v} (exit {code})'")
    # -- command
    cmdr = r.get("command") or {}
    if cmdr.get("argv") != cmd:
        raise No("the result is not the result of these verify arguments")
    a = parse_verify_args(cmd)
    one = lambda k: a.get(k, [None])[0]
    prof = one("--profile")
    if prof not in PROFILES or cmdr.get("profile") != prof:
        raise No(f"the result's profile {cmdr.get('profile')!r} is not the arguments' {prof!r}")
    if one("--out-json") is None or not same_file(one("--out-json"), o["--result"]):
        raise No("--result is not the file the arguments' --out-json names")
    # -- inputs
    t_sha, _, t_raw = sha_file(one("--target"), "the target")
    p_sha = sha_file(one("--policy"), "the trust policy")[0]
    inputs = r.get("inputs") or {}
    if inputs.get("target_sha256") != t_sha or inputs.get("policy_sha256") != p_sha:
        raise No("the target or the trust policy is not the file the result names (SHA-256)")
    files = inputs.get("files")
    if not isinstance(files, list) or not files:
        raise No("the result has no input inventory")
    for e in files:
        path = e.get("file") if isinstance(e, dict) else None
        if not isinstance(path, str):
            raise No("an inventory entry names no file")
        h, n, _ = sha_file(path if os.path.isabs(path) else os.path.join(RELEASE, path), f"input ({e.get('role')})")
        if (h, n) != (e.get("sha256"), e.get("bytes")):
            raise No(f"input {e.get('role')} {path}: its SHA-256 or size is not the one the result states")
    rep = one("--replay")
    rec_urls = None
    if rep is not None:
        h, n, rraw = sha_file(rep, "the replayed file")
        if r.get("mode") != "replay" or (inputs.get("recording") or {}).get("file_sha256") != h:
            raise No("the result is not a replay of the file the arguments name")
        if not any(e.get("role") == "replayed responses" and (e.get("sha256"), e.get("bytes")) == (h, n) for e in files):
            raise No("the input inventory does not list the replayed file")
        rec_urls = recorded_urls(rraw)
    elif r.get("mode") != "live" or inputs.get("recording") is not None:
        raise No("the arguments name no --replay, but the result is not a live run")
    # -- inputs: the inventory is exactly the files a run of these arguments reads (the input plan)
    tgt = strict_json(t_raw, "the target")
    pol = strict_json(sha_file(one("--policy"), "the trust policy")[2], "the trust policy")
    if not isinstance(tgt, dict) or not isinstance(pol, dict):
        raise No("the target or the trust policy is not a JSON object")
    required = input_plan(one("--target"), one("--policy"), rep, tgt, pol)
    # the re-verifier build files: those RECEIPT's provenance records it read (read_files), whether or not the provenance was
    # then established; an established provenance read both. A file it did not read is not required
    rb = one("--reverifier-build")
    rc = [c for c in r.get("checks") or [] if isinstance(c, dict) and c.get("check") == "RECEIPT" and c.get("performed")]
    prov = ((rc[0].get("detail") or {}).get("provenance") or {}) if rc else {}
    read = prov.get("read_files") if rc else {}
    if not isinstance(read, dict) or not set(read) <= set(BUILD_FILES) \
            or not all(isinstance(h, str) and HEX64.fullmatch(h) for h in read.values()):
        raise No("RECEIPT: its provenance record does not state the build files it read (read_files)")
    if read and rb is None:
        raise No("RECEIPT records build files read, but the arguments name no --reverifier-build")
    if ("re-verifier binary" in read and "re-verifier build record" not in read) \
            or (prov.get("status") == "ESTABLISHED" and set(read) != set(BUILD_FILES)):
        raise No("RECEIPT: the build files its provenance read are not those its record requires "
                 "(the record before the binary; both when established)")
    if prov.get("build_record_sha256", read.get("re-verifier build record")) != read.get("re-verifier build record") \
            or (prov.get("status") == "ESTABLISHED" and prov.get("binary_sha256") != read.get("re-verifier binary")):
        raise No("RECEIPT: the build record or binary its provenance names is not the file it read")
    build = [(role, inv_path(os.path.join(rb, BUILD_FILES[role]))) for role in sorted(read)]
    got = collections.Counter((e.get("role"), e.get("file")) for e in files)
    want = collections.Counter(required + build)
    if want - got:
        raise No("the input inventory does not list " + ", ".join(f"{r_} {f_}" for r_, f_ in sorted(want - got)))
    if got - want:
        raise No("the input inventory lists files a run of these arguments does not read: "
                 + ", ".join(f"{r_} {f_}" for r_, f_ in sorted(got - want)))
    inv = {e["role"]: e["sha256"] for e in files}
    for role, h in read.items():
        if inv[role] != h:
            raise No(f"the input inventory's {role} is not the file RECEIPT's provenance read (SHA-256)")
    # -- scope: the checks, performed or not, their sources; the aggregation of the verdicts
    checks = r.get("checks")
    if not isinstance(checks, list) or [c.get("check") for c in checks if isinstance(c, dict)] != PROFILES[prof]:
        raise No(f"the result's checks are not the checks of profile {prof}")
    sources = r.get("sources")
    if not isinstance(sources, dict):
        raise No("the result names no sources")
    performed_sections = set()
    for c in checks:
        perf = all(s in tgt for s in NEEDS[c["check"]]) if isinstance(tgt, dict) else False
        if c.get("performed") is not perf:
            raise No(f"{c['check']}: performed is {c.get('performed')!r}, the target says {perf}")
        if not perf and c.get("verdict") != "INCOMPLETE":
            raise No(f"{c['check']} was not performed but its verdict is {c.get('verdict')!r}")
        if perf and c["check"] in SECTION:
            sec, opt = SECTION[c["check"]]
            performed_sections.add(sec)
            want = a.get(opt) or (rec_urls[sec] if rec_urls is not None else DEFAULTS[opt])
            if sources.get(sec) != want:
                raise No(f"{c['check']} read the sources {sources.get(sec)}, the run contract gives {want}")
            if [s.get("rpc") for s in c.get("sources", [])] != want:
                raise No(f"{c['check']}: the sources it reports are not the sources of its section")
    if set(sources) != performed_sections:
        raise No(f"the result names sources for {sorted(sources)}, the performed checks read {sorted(performed_sections)}")
    doms = {}
    for c in checks:
        if c.get("verdict") not in RANK or c.get("domain") != ("settlement" if c["check"] == "SETTLEMENT_REFERENCE" else "batch"):
            raise No(f"{c['check']}: verdict {c.get('verdict')!r} or domain {c.get('domain')!r} is not one the guide defines")
        doms.setdefault(c["domain"], []).append(c["verdict"])
    worst = {k: max(vs, key=RANK.get) for k, vs in doms.items()}
    if r.get("domains") != worst or v != max(worst.values(), key=RANK.get):
        raise No(f"the domains {r.get('domains')} and verdict {v} are not the worst of the checks' verdicts {worst}")
    # -- execution records: each performed check's record agrees with its verdict
    for c in checks:
        if c.get("performed"):
            records_agree(c, inv, tgt, pol)
        if c["check"] == "RECEIPT" and c.get("performed") and rb is None and \
                ((c.get("detail") or {}).get("provenance") or {}).get("reason") != "no --reverifier-build directory was given":
            raise No("no --reverifier-build was given, but the result names another reason")
    # -- outputs
    save = one("--save-responses")
    if save is not None:
        if "--responses" not in o or not same_file(o["--responses"], save):
            raise No("the arguments save responses: --responses FILE must name that file")
        if r.get("saved_responses_sha256") != sha_file(save, "the responses file")[0]:
            raise No("the responses file is not the one the result names")
    else:
        if "--responses" in o:
            raise No("--responses is given, but the arguments save no responses")
        if r.get("saved_responses_sha256") is not None:
            raise No("the result names saved responses, but the arguments save none")
    return v, code


def main(argv):
    if "--" not in argv:
        return "usage: ... -- <the verify arguments>"
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    o = dict(zip(opts[0::2], opts[1::2]))
    if len(opts) % 2 or len(o) * 2 != len(opts) or not {"--exit", "--stdout", "--result"} <= set(o) \
            or not set(o) <= {"--exit", "--stdout", "--result", "--responses"} or not o["--exit"].lstrip("-").isdigit():
        return "usage: --exit N --stdout FILE --result FILE [--responses FILE] -- <the verify arguments>"
    try:
        v, code = check(o, cmd)
    except No as e:
        return str(e)
    except (KeyError, TypeError, AttributeError) as e:
        return f"the result does not have the form of a verify result ({type(e).__name__}: {e})"
    print(f"DELIVERED {v} (exit {code})")
    return None


if __name__ == "__main__":
    why = main(sys.argv[1:])
    if why:
        print(f"NOT DELIVERED: {why}")
        sys.exit(1)
    sys.exit(0)
