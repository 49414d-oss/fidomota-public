#!/usr/bin/env python3
"""Relation contrasts: for each relation of the guide that versions 1.1-1.3 repaired, one run in which that relation is
what decides, and the verdict it must give (guide section 12).

Each case is the package recording (or a target / M1 file) with one stated edit. The edited recording is written to
WORK_DIR/cases/<case>.rpc_responses.json (inspect it), run with the real command in a COPY of the release made in WORK_DIR,
and its result accepted with tests/accept.py before its verdicts are read. Nothing in the checkout is written.

usage: python3 -I -B tests/relations.py --work NEW_DIR --reverifier-build DIR --replay recordings/live_FULL_20261218.rpc_responses.json
Last line: "RELATIONS: ALL AS EXPECTED (N cases)" (exit 0) or "RELATIONS: K OF N NOT AS EXPECTED" (exit 1)."""
import argparse, copy, hashlib, importlib.util, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
REL = os.path.dirname(PKG)
PACKAGES = ("m1-arc-testnet", "m3-arc-testnet", "m4-batch-5643", "mission-001", "m4-verify")
ARC, BD = "https://rpc.testnet.arc.io", "https://rpc.blockdaemon.testnet.arc.io"
TEN, DRPC = "https://sepolia.gateway.tenderly.co", "https://sepolia.drpc.org"
SECOND = "https://second-source.invalid"  # a second source that reports the same state block as rpc.testnet.arc.io

spec = importlib.util.spec_from_file_location("fidomota_verify", os.path.join(PKG, "verifier", "fidomota_verify.py"))
fv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fv)
T5643 = json.load(open(os.path.join(PKG, "targets", "batch-5643.json")))
DEP1, DEP2 = T5643["settlement_reference"]["deposits"]


# ------------------------------------------------------------------ edits
def calls(rec, sec, url):
    return next(s["calls"] for s in rec[sec] if s["rpc"] == url)


def answer(rec, sec, url, method, pred=lambda p: True):
    """the outcome object of the one recorded call (method, params) that pred selects"""
    found = [o for m, p, o in calls(rec, sec, url) if m == method and pred(p)]
    assert len(found) == 1, (sec, url, method, len(found))
    return found[0]


def flip(h):
    """another well-formed value: the last hex digit changed"""
    return h[:-1] + ("1" if h[-1] != "1" else "2")


def receipt_of(tx):
    return lambda p: p == [tx]


def call_of(sig):
    return lambda p: isinstance(p[0], dict) and p[0].get("data", "").startswith(fv.selector(sig))


def consumed_of(dep):
    """the consumed(key) call of a deposit: the one made after its getDeposit (the plan is in deposit order)"""
    def pick(rec, url):
        seen, out = None, None
        for m, p, o in calls(rec, "settlement", url):
            if m == "eth_call" and p[0]["data"].startswith(fv.selector("getDeposit(uint256)")):
                seen = int(p[0]["data"][10:], 16)
            if m == "eth_call" and p[0]["data"].startswith(fv.selector("consumed(bytes32)")) and seen == dep["deposit_id"]:
                out = o
        return out
    return pick


M1_ANCHOR1 = "0x4a50e85bbb93d6aae4e714bec1889783bdd3372541cebb33d9a42bb9d4e37122"


def m1_logs_call(block):
    return lambda p: isinstance(p[0], dict) and p[0].get("fromBlock") == hex(block)


def deposited_log(rc):
    return next(lg for lg in rc["logs"] if lg["topics"][0] == fv.sig_topic(fv.DEPOSITED))


def second_source(rec):
    """settlement read by rpc.testnet.arc.io and by a second source that reports the same state block and the same answers"""
    rec["settlement"] = [{"rpc": ARC, "calls": calls(rec, "settlement", ARC)},
                         {"rpc": SECOND, "calls": copy.deepcopy(calls(rec, "settlement", ARC))}]


def e_b01_same_code(rec):
    second_source(rec)


def e_b01_other_code(rec):
    second_source(rec)
    o = answer(rec, "settlement", SECOND, "eth_getCode")
    o["ok"] = flip(o["ok"])


def e_b01_other_block(rec):
    o = answer(rec, "settlement", BD, "eth_getCode")
    o["ok"] = flip(o["ok"])


def fast_receipt_log(rec):
    return answer(rec, "fast", ARC, "eth_getTransactionReceipt")["ok"]["logs"][0]


def e_b03_receipt(rec):
    lg = fast_receipt_log(rec)
    lg["logIndex"] = "zz"
    lg["topics"][2] = flip(lg["topics"][2])


def e_b03_getlogs(rec):
    lg = answer(rec, "fast", ARC, "eth_getLogs")["ok"][0]
    lg["topics"][3] = "zz"
    lg["topics"][1] = flip(lg["topics"][1])


def e_b03_receipt_other_contract(rec):
    lg = fast_receipt_log(rec)
    lg["address"] = flip(lg["address"])
    lg["logIndex"] = "zz"


def e_b03_getlogs_position(rec):
    lg = answer(rec, "fast", ARC, "eth_getLogs")["ok"][0]
    lg["logIndex"] = "0x1"
    lg["transactionHash"] = "zz"


def e_b03_calldata(rec):
    tx = answer(rec, "fast", ARC, "eth_getTransactionByHash")["ok"]
    tx["input"] = flip(tx["input"])
    tx["blockHash"] = "zz"


def e_consumed2_true(rec):
    o = consumed_of(DEP2)(rec, ARC)
    o["ok"] = "0x" + "0" * 63 + "1"


def e_m1_status_failed(rec):
    answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["status"] = "0x0"


def e_m1_meta(rec):
    for lg in answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["logs"] + \
            answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604))["ok"]:
        lg["topics"][2] = flip(lg["topics"][2])


def e_b05_deep_receipt(rec):
    for u in (TEN, DRPC):
        del answer(rec, "deep", u, "eth_getTransactionReceipt")["ok"]["logs"][0]["removed"]


def e_b05_deep_getlogs(rec):
    del answer(rec, "deep", TEN, "eth_getLogs")["ok"][0]["removed"]


def e_b05_settle_receipt(rec):
    rc = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(DEP1["deposit_tx"]))["ok"]
    del next(lg for lg in rc["logs"] if lg["topics"][0] != fv.sig_topic(fv.DEPOSITED))["removed"]


def e_b05_m1_getlogs(rec):
    answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1)).clear()
    answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["unavailable"] = "edited: not served"
    del answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604))["ok"][0]["removed"]


def e_f01_deep_tx(rec):
    tx = answer(rec, "deep", TEN, "eth_getTransactionByHash")["ok"]
    tx["hash"] = flip(tx["hash"])
    tx["blockHash"] = "zz"


def e_f01_deposited(rec):
    rc = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(DEP1["deposit_tx"]))["ok"]
    lg = deposited_log(rc)
    w = lg["data"][2:]
    lg["data"] = "0x" + w[:64] + format(int(w[64:128], 16) + 1, "064x") + w[128:]  # amount + 1
    lg["transactionIndex"] = "zz"


def e_f01_m1_receipt_other_contract(rec):
    lg = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["logs"][0]
    lg["address"] = flip(lg["address"])
    lg["logIndex"] = "zz"
    o = answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604))
    o.clear()
    o["unavailable"] = "edited: not served"


def e_f01_m1_log(rec):
    lg = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["logs"][0]
    lg["address"] = "zz"
    lg["topics"][2] = flip(lg["topics"][2])
    o = answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604))
    o.clear()
    o["unavailable"] = "edited: not served"


def unserved(o):
    o.clear()
    o["unavailable"] = "edited: not served"


def e_r2_fast_receipt_no_topics(rec):
    lg = fast_receipt_log(rec)
    lg["topics"] = []
    lg["logIndex"] = "zz"


def e_r2_fast_getlogs_topic_count(rec):
    lg = answer(rec, "fast", ARC, "eth_getLogs")["ok"][0]
    lg["topics"] = lg["topics"][:2] + ["zz"]
    lg["logIndex"] = "zz"


def e_r2_m1_receipt_no_topics(rec):
    lg = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["logs"][0]
    lg["topics"] = []
    lg["logIndex"] = "zz"
    unserved(answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604)))


def e_r2_deep_receipt_no_topics(rec):
    for u in (TEN, DRPC):
        answer(rec, "deep", u, "eth_getTransactionReceipt")["ok"]["logs"][0]["topics"] = []
        unserved(answer(rec, "deep", u, "eth_getLogs"))


def e_r2_released_abi(rec):
    rc = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(DEP1["terminal_tx"]))["ok"]
    lg = next(x for x in rc["logs"] if x["topics"][0] == fv.sig_topic(fv.RELEASED))
    lg["data"] = lg["data"] + "00" * 32
    lg["topics"][2] = "zz"


def e_r2_deep_commitment(rec):
    lg = answer(rec, "deep", TEN, "eth_getTransactionReceipt")["ok"]["logs"][0]
    lg["data"] = "0x" + flip(lg["data"][2:66]) + lg["data"][66:]  # data word 0: journalHash
    lg["topics"][3] = "zz"
    unserved(answer(rec, "deep", TEN, "eth_getLogs"))


def e_r2_deposited_amount(rec):
    rc = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(DEP1["deposit_tx"]))["ok"]
    lg = deposited_log(rc)
    w = lg["data"][2:]
    lg["data"] = "0x" + w[:64] + format(int(w[64:128], 16) + 1, "064x") + w[128:]  # amount + 1
    lg["topics"][2] = "zz"


# version 1.3: a log of a contract that emits only Anchored is judged against the Anchored ABI whether or not its topic0 can be
# read (its contract identifies it). Each edit makes topic0 unreadable, so only that judgement can decide
def e_r3_fast_receipt_topic0_count(rec):
    lg = fast_receipt_log(rec)
    lg["topics"] = ["zz"] + lg["topics"][1:3]  # topic0 malformed, 3 topics (the ABI has 4)
    lg["logIndex"] = "zz"


def e_r3_fast_getlogs_topic0_data(rec):
    lg = answer(rec, "fast", ARC, "eth_getLogs")["ok"][0]
    lg["topics"][0] = "zz"
    lg["data"] = lg["data"] + "00" * 32  # 64 bytes (the ABI has 32)
    lg["logIndex"] = "zz"


def e_r3_m1_receipt_topic0_count(rec):
    lg = answer(rec, "settlement", ARC, "eth_getTransactionReceipt", receipt_of(M1_ANCHOR1))["ok"]["logs"][0]
    lg["topics"] = ["zz"] + lg["topics"][1:3]
    lg["logIndex"] = "zz"
    unserved(answer(rec, "settlement", ARC, "eth_getLogs", m1_logs_call(73005604)))


# input edits: the target, or the M1 file (the target then names the edited copy)
def t_dep2_consumed_true(t):
    t["settlement_reference"]["deposits"][1]["expected_consumed"] = True


def m1_anchor1(m):
    return next(x for x in m["transactions"] if x["tx_id"] == "anchor1")


def m1_no_status(m):
    del m1_anchor1(m)["receipt"]["status"]


def m1_failed_status(m):
    m1_anchor1(m)["receipt"]["status"] = "0x0"


def m1_no_meta(m):
    a = m1_anchor1(m)["anchor"]
    del a["meta"], a["meta_ascii"]


S, FA, D = "SETTLEMENT_REFERENCE", "FAST_ANCHOR", "DEEP_ANCHOR"
# (id, what it shows, guide section, profile, sources (a list: --rpc-arc; a dict: option -> URLs), recording edit, target edit,
#  M1 file edit, expected {check: verdict}, exit)
CASES = [
    ("B01-same-block-same-code", "two sources report one state block and the same code: no contradiction (control)", "2.6",
     "SETTLEMENT", None, e_b01_same_code, None, None, {S: "PASS"}, 0),
    ("B01-same-block-other-code", "two sources report one state block and different code: one value per fact, REJECT", "2.6, 3.2",
     "SETTLEMENT", None, e_b01_other_code, None, None, {S: "REJECT"}, 1),
    ("B01-other-block-other-code", "different code at different state blocks is not compared (TAKI decision 4)", "2.6",
     "SETTLEMENT", None, e_b01_other_block, None, None, {S: "PASS_REDUCED"}, 4),
    ("B03-receipt-log-meta-logindex-unreadable", "the receipt's Anchored log of T, logIndex unreadable (M3 drops the receipt): "
     "its meta is still compared with the published meta", "3.4", "FAST", [ARC], e_b03_receipt, None, None, {FA: "REJECT"}, 1),
    ("B03-getlogs-root-other-topic-unreadable", "the eth_getLogs Anchored log of T, one topic unreadable (M3 drops it): its root "
     "is still compared with the recomputed and published root", "3.4", "FAST", [ARC], e_b03_getlogs, None, None, {FA: "REJECT"}, 1),
    ("B03-receipt-without-anchor-log", "the anchor receipt's only log is of another contract, its logIndex unreadable (M3 "
     "drops the receipt): the receipt does not hold the anchor's Anchored log", "3.4", "FAST", [ARC], e_b03_receipt_other_contract,
     None, None, {FA: "REJECT"}, 1),
    ("B03-getlogs-without-published-log", "an eth_getLogs answer whose only entry is at another logIndex, its transactionHash "
     "unreadable (M3 drops it): the answer does not hold the published anchor log", "3.4", "FAST", [ARC], e_b03_getlogs_position,
     None, None, {FA: "REJECT"}, 1),
    ("B03-calldata-meta-tx-defective", "the anchor calldata's meta, the transaction's blockHash unreadable (M3 drops the "
     "transaction): the calldata is still compared", "3.4", "FAST", [ARC], e_b03_calldata, None, None, {FA: "REJECT"}, 1),
    ("B04-unregistered-consumed-target-true", "an unregistered deposit whose target says consumed true: input error, the "
     "claim is consumed = false (the chain also says true here)", "2.6, 8", "SETTLEMENT", [ARC], e_consumed2_true,
     t_dep2_consumed_true, None, None, 3),
    ("B04-unregistered-consumed-true", "an unregistered deposit consumed on chain: REJECT against the constant false", "2.6",
     "SETTLEMENT", [ARC], e_consumed2_true, None, None, {S: "REJECT"}, 1),
    ("B04-m1-status-unrecorded-failed", "the M1 file records no status; the M1 anchor receipt has status 0: REJECT "
     "(status 1 is the claim, not the file's)", "2.6", "SETTLEMENT", [ARC], e_m1_status_failed, None, m1_no_status, {S: "REJECT"}, 1),
    ("B04-m1-status-recorded-failed", "an M1 file that records status 0x0 for the anchor a deposit names: input error", "8",
     "SETTLEMENT", [ARC], None, None, m1_failed_status, None, 3),
    ("B04-m1-meta-unrecorded", "an M1 file without the meta of the anchor a deposit names: input error (the chain's meta "
     "differs here)", "2.6, 8", "SETTLEMENT", [ARC], e_m1_meta, None, m1_no_meta, None, 3),
    ("B04-m1-meta-differs", "the M1 anchor log's meta differs from the M1 file: REJECT (control)", "2.6", "SETTLEMENT", [ARC],
     e_m1_meta, None, None, {S: "REJECT"}, 1),
    ("B05-deep-receipt-removed-unreported", "the DEEP event in the receipt does not report removed (every source): a defect, "
     "INCOMPLETE", "2.4", "DEEP", None, e_b05_deep_receipt, None, None, {D: "INCOMPLETE"}, 2),
    ("B05-deep-getlogs-removed-unreported", "the DEEP event from eth_getLogs does not report removed (one source): a defect, "
     "INCOMPLETE", "2.4", "DEEP", None, e_b05_deep_getlogs, None, None, {D: "INCOMPLETE"}, 2),
    ("B05-settlement-receipt-log-removed-unreported", "a log of a Deposited receipt does not report removed: a defect, "
     "INCOMPLETE", "2.6", "SETTLEMENT", [ARC], e_b05_settle_receipt, None, None, {S: "INCOMPLETE"}, 2),
    ("B05-m1-getlogs-removed-unreported", "the M1 anchor only from eth_getLogs, without removed: not established, INCOMPLETE",
     "2.6", "SETTLEMENT", [ARC], e_b05_m1_getlogs, None, None, {S: "INCOMPLETE"}, 2),
    ("F01-deep-tx-hash-with-defect", "a DEEP transaction answer for another hash, with its blockHash unreadable: REJECT "
     "(the defect does not hide the contradiction)", "3.1", "DEEP", None, e_f01_deep_tx, None, None, {D: "REJECT"}, 1),
    ("F01-deposited-amount-with-defect", "a Deposited log with another amount, its transactionIndex unreadable: REJECT",
     "3.1", "SETTLEMENT", [ARC], e_f01_deposited, None, None, {S: "REJECT"}, 1),
    ("F01-m1-receipt-without-anchor-log", "the M1 anchor receipt's only log is of another contract, its logIndex unreadable "
     "(no eth_getLogs copy): the receipt does not hold the M1 anchor log", "2.6, 3.1", "SETTLEMENT", [ARC],
     e_f01_m1_receipt_other_contract, None, None, {S: "REJECT"}, 1),
    ("F01-m1-log-meta-address-unreadable", "the M1 anchor log at its position, address unreadable, meta changed (no other "
     "copy): REJECT against the M1 file's position facts", "3.1, 3.2", "SETTLEMENT", [ARC], e_f01_m1_log, None, None, {S: "REJECT"}, 1),
    # version 1.2: a readable list without an element is an established absence; each ABI part, each event value on its own
    ("R2B02-fast-receipt-log-no-topics", "the anchor receipt's only log, of the anchor contract, has a readable empty topic "
     "list, its logIndex unreadable (M3 drops the receipt): not Anchored, and no log may be the anchor's", "3.1, 3.4", "FAST",
     [ARC], e_r2_fast_receipt_no_topics, None, None, {FA: "REJECT"}, 1),
    ("R2B02-fast-getlogs-topic-count", "the eth_getLogs Anchored log of T has 3 topics (one malformed) and an unreadable "
     "logIndex (M3 drops the answer): the readable topic count is not the Anchored ABI's", "3.4", "FAST", [ARC],
     e_r2_fast_getlogs_topic_count, None, None, {FA: "REJECT"}, 1),
    ("R2B02-m1-receipt-log-no-topics", "the M1 anchor receipt's only log has a readable empty topic list, its logIndex "
     "unreadable (no eth_getLogs copy): not Anchored, and the receipt does not hold the M1 anchor log", "2.6, 3.1", "SETTLEMENT",
     [ARC], e_r2_m1_receipt_no_topics, None, None, {S: "REJECT"}, 1),
    ("R2B02-deep-receipt-log-no-topics", "the DEEP receipt's only log has a readable empty topic list (every source, no "
     "eth_getLogs copy): the receipt holds no ZkReceiptAnchored log", "2.4, 3.1", "DEEP", None, e_r2_deep_receipt_no_topics, None, None, {D: "REJECT"}, 1),
    ("R2B02-released-abi-data-topic-unreadable", "a Released log with one data word too many and a malformed topic: the "
     "readable data length is not the ABI's", "2.6, 3.1", "SETTLEMENT", [ARC], e_r2_released_abi, None, None, {S: "REJECT"}, 1),
    ("R2F01-deep-commitment-topic-unreadable", "the only copy of the DEEP event (one source, no eth_getLogs) with another "
     "journalHash and a malformed topic: the readable commitment is compared", "2.4, 3.1", "DEEP", {"--rpc-sepolia": [TEN]},
     e_r2_deep_commitment, None, None, {D: "REJECT"}, 1),
    ("R2F01-deposited-amount-topic-unreadable", "a Deposited log with another amount and a malformed payer topic: the "
     "readable amount is compared", "2.6, 3.1", "SETTLEMENT", [ARC], e_r2_deposited_amount, None, None, {S: "REJECT"}, 1),
    # version 1.3: the ABI of a log of a single-event contract, judged whether or not its topic0 can be read
    ("R3B03-fast-receipt-topic0-unreadable-topic-count", "the anchor receipt's only log, of the anchor contract, with topic0 "
     "malformed and 3 topics, its logIndex unreadable (M3 drops the receipt): the readable topic count is not the Anchored ABI's",
     "3.1, 3.4", "FAST", [ARC], e_r3_fast_receipt_topic0_count, None, None, {FA: "REJECT"}, 1),
    ("R3B03-fast-getlogs-topic0-unreadable-data-length", "the eth_getLogs log of the anchor contract with topic0 malformed and "
     "64 bytes of data, its logIndex unreadable (M3 drops the answer): the readable data length is not the Anchored ABI's",
     "3.1, 3.4", "FAST", [ARC], e_r3_fast_getlogs_topic0_data, None, None, {FA: "REJECT"}, 1),
    ("R3B03-m1-receipt-topic0-unreadable-topic-count", "the M1 anchor receipt's only log, of the M1 contract, with topic0 "
     "malformed and 3 topics, its logIndex unreadable (no eth_getLogs copy): the readable topic count is not the Anchored ABI's",
     "2.6, 3.1", "SETTLEMENT", [ARC], e_r3_m1_receipt_topic0_count, None, None, {S: "REJECT"}, 1),
]


# ------------------------------------------------------------------ running
def copy_release(src_rel, dst):
    for p in PACKAGES:
        shutil.copytree(os.path.join(src_rel, p), os.path.join(dst, p), symlinks=True,
                        ignore=shutil.ignore_patterns("output") if p == "m4-verify" else None)


def run_cases(src_rel, work, rb, base_rec, accept=True):
    """-> [(case, exit, {check: verdict} | None, accept line | None, recording sha256 | None)]"""
    C = os.path.join(work, "verification")
    copy_release(src_rel, C)
    P = os.path.join(C, "m4-verify")
    os.makedirs(os.path.join(work, "cases"))
    base = json.load(open(base_rec))
    out = []
    for cid, _, _, prof, arc, redit, tedit, medit, _, _ in CASES:
        rec_path = os.path.join(work, "cases", cid + ".rpc_responses.json")
        rec = copy.deepcopy(base)
        if redit:
            redit(rec)
        raw = (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode()
        open(rec_path, "wb").write(raw)
        target = "targets/batch-5643.json"
        if tedit or medit:
            t = json.load(open(os.path.join(P, target)))
            if tedit:
                tedit(t)
            if medit:
                m1 = json.load(open(os.path.join(C, "m1-arc-testnet", "expected", "m1_expected.json")))
                medit(m1)
                name = f"m1_{cid}.json"
                json.dump(m1, open(os.path.join(C, "m1-arc-testnet", "expected", name), "w"), indent=1)
                t["settlement_reference"]["m1_expected_file"] = f"../../m1-arc-testnet/expected/{name}"
            target = f"targets/t_{cid}.json"
            json.dump(t, open(os.path.join(P, target), "w"), indent=1)
        args = ["--profile", prof, "--target", target, "--policy", "policy/trust_policy_v2.json"]
        if prof in ("DEEP", "DUAL", "FULL"):
            args += ["--reverifier-build", rb]
        srcs = arc if isinstance(arc, dict) else {"--rpc-arc": arc or []}
        args += ["--replay", rec_path] + sum(([opt, u] for opt, urls in srcs.items() for u in urls), [])
        res = os.path.join(work, f"{cid}.json")
        args += ["--out-json", res]
        p = subprocess.run(["python3", "-I", "-B", "verifier/fidomota_verify.py", "verify"] + args, cwd=P, capture_output=True, text=True)
        stdout = os.path.join(work, f"{cid}.txt")
        open(stdout, "w").write(p.stdout + p.stderr)
        verdicts, acc = None, None
        if os.path.exists(res):
            r = json.load(open(res))
            verdicts = {c["check"]: c["verdict"] for c in r["checks"]}
            if accept:
                a = subprocess.run(["python3", "-I", "-B", "tests/accept.py", "--exit", str(p.returncode), "--stdout", stdout,
                                    "--result", res, "--"] + args, cwd=P, capture_output=True, text=True)
                acc = (a.stdout.strip().splitlines() or [""])[-1]
        out.append((cid, p.returncode, verdicts, acc, hashlib.sha256(raw).hexdigest(),
                    (p.stdout.strip().splitlines() or [""])[-1]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--reverifier-build", required=True)
    ap.add_argument("--replay", required=True)
    a = ap.parse_args()
    if os.path.lexists(a.work):
        print(f"--work {a.work}: give a new directory")
        return 1
    W = os.path.abspath(a.work)
    results = run_cases(REL, W, os.path.abspath(a.reverifier_build), os.path.abspath(a.replay))
    bad = 0
    for (cid, what, guide, prof, *_ , expect, xcode), (_, code, verdicts, acc, rsha, last) in zip(CASES, results):
        ok = code == xcode and (expect is None or (verdicts is not None and all(verdicts.get(k) == v for k, v in expect.items())))
        ok = ok and (xcode == 3 or (acc or "").startswith("DELIVERED"))
        bad += not ok
        got = ", ".join(f"{k} {verdicts[k]}" for k in (expect or {})) if verdicts else last
        print(f"{'AS EXPECTED' if ok else 'NOT AS EXPECTED'}: {cid} [guide {guide}; {prof}]: {got} (exit {code})"
              + ("" if xcode == 3 else f"; {acc}") + f"\n    {what}\n    recording cases/{cid}.rpc_responses.json sha256 {rsha}")
    print(f"RELATIONS: ALL AS EXPECTED ({len(CASES)} cases)" if not bad else f"RELATIONS: {bad} OF {len(CASES)} NOT AS EXPECTED")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
