#!/usr/bin/env python3
"""Property tests of the verdict: the closing criteria as properties of the judging function, tested by mutating a
recording, every answer and every field of it, in every source (and in all sources at once).

  P1 never more success: no mutation of the answers makes a check, a domain or the run MORE successful
     (success level: PASS 2 > PASS_REDUCED 1 > INCOMPLETE, REJECT 0). Deleting or damaging evidence never helps.
  P2 a defect is never success: a required field deleted, made null or not of its format leaves no check that read it
     at PASS or PASS_REDUCED (except FAST_ANCHOR, where the unmodified M3 verifier decides; see the guide).
  P3 irrelevant fields change nothing: deleting, damaging or changing a field the guide does not enumerate, or adding an
     unknown field, gives exactly the same verdicts.
  P4 a contradiction is not hidden by a defect: a changed value that makes the run REJECT, combined with another field of
     the same answer damaged, never leaves the run successful when the answer is a DEEP or settlement answer (strict). For a
     FAST answer (M3 decides; defects do not demote it) and when the other sources' answers are taken away (a cross-source
     contradiction then has no other side), the cases that end successful are printed for review.
  P5 changed values: every change of an enumerated value is listed with its verdict (REJECT expected; the others are
     printed for review, with the reason the guide gives).
  P6 the same recording gives the same result twice.

usage: python3 -I -B tests/properties.py --replay RECORDING --reverifier-build DIR [--profile FULL] [--out FILE]
RECEIPT does not read the RPC answers: it is run once, for real, and its result is reused for every mutation."""
import argparse, copy, importlib.util, json, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location("fidomota_verify", os.path.join(PKG, "verifier", "fidomota_verify.py"))
fv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fv)

LEVEL = {"PASS": 2, "PASS_REDUCED": 1, "INCOMPLETE": 0, "REJECT": 0}
# the fields the guide enumerates (section 2.7); a receipt's contractAddress and type only for an M1 transaction's receipt
ENUM = {"block": {"number", "hash", "timestamp", "transactions"},
        "tx": {"hash", "blockNumber", "blockHash", "transactionIndex", "from", "to", "input", "chainId", "value"},
        "receipt": {"transactionHash", "blockNumber", "blockHash", "transactionIndex", "status", "from", "to", "logs"},
        "m1receipt": {"transactionHash", "blockNumber", "blockHash", "transactionIndex", "status", "from", "to", "logs", "contractAddress", "type"},
        "log": {"address", "topics", "data", "blockNumber", "blockHash", "transactionHash", "logIndex", "removed", "transactionIndex"}}
KIND_OF = {"eth_getBlockByNumber": "block", "eth_getTransactionByHash": "tx", "eth_getTransactionReceipt": "receipt"}


def verdicts(res):
    v = {c["check"]: c["verdict"] for c in res["checks"]}
    v.update({"domain " + k: x for k, x in res["domains"].items()})
    v["FINAL"] = res["verdict"]
    if "settlement_batch_relation" in res:
        v["relation"] = res["settlement_batch_relation"]["status"]
    return v


def changed(v):
    """another well-formed value of the same kind (None: no such change)"""
    if isinstance(v, bool):
        return not v
    if isinstance(v, int):
        return v + 1
    if isinstance(v, str) and v.startswith("0x"):
        if v == "0x":
            return "0x00"
        return v[:-1] + ("1" if v[-1] == "0" else "0")
    if isinstance(v, list) and v:
        return v[:-1] if len(v) > 1 or isinstance(v[0], dict) else [changed(v[0])]
    return None


NULLABLE = {"to", "contractAddress"}  # null is a value of these fields, not a defect
M1_TXS = set()


def mutations(rec):
    """-> [(label, kind, section, source index or None (all sources), call key, fn(result) -> result | outcome)] """
    out = []
    for sec in ("fast", "deep", "settlement"):
        for si, (url, calls) in enumerate(rec[sec]):
            for ci, (m, p, o) in enumerate(calls):
                if "ok" not in o:
                    continue
                key = (m, json.dumps(p, sort_keys=True))
                lab = f"{sec}[{url}] {m}{json.dumps(p)[:70]}"
                for name, new in (("unavailable", {"unavailable": "mutated"}), ("invalid", {"invalid": "mutated"}), ("null", {"ok": None})):
                    out.append((f"{lab} -> {name}", "remove", sec, si, key, ("outcome", new)))
                r = o["ok"]
                kind = KIND_OF.get(m)
                if isinstance(r, str):
                    out.append((f"{lab} -> changed value", "change", sec, si, key, ("set", [], changed(r))))
                    out.append((f"{lab} -> not hex", "damage", sec, si, key, ("set", [], "zz")))
                if isinstance(r, dict) and kind:
                    k2 = "m1receipt" if kind == "receipt" and sec == "settlement" and p and p[0] in M1_TXS else kind
                    out += field_mutations(lab, sec, si, key, r, k2, [])
                    if kind == "receipt" and isinstance(r.get("logs"), list):
                        for li, lg in enumerate(r["logs"]):
                            if isinstance(lg, dict):
                                out += field_mutations(f"{lab} log[{li}]", sec, si, key, lg, "log", ["logs", li])
                if isinstance(r, list) and m == "eth_getLogs":
                    for li, lg in enumerate(r):
                        if isinstance(lg, dict):
                            out += field_mutations(f"{lab} [{li}]", sec, si, key, lg, "log", [li])
                    if r:
                        out.append((f"{lab} -> last entry dropped", "change", sec, si, key, ("set", [], r[:-1])))
                        out.append((f"{lab} -> first entry duplicated", "change", sec, si, key, ("set", [], [r[0]] + r)))
                    out.append((f"{lab} -> not a list", "damage", sec, si, key, ("set", [], {"x": 1})))
    # the same mutation in every source of the section that has the same call
    both = []
    for lab, kind, sec, si, key, act in out:
        if si == 0 and len(rec[sec]) > 1:
            both.append((lab.replace(f"[{rec[sec][0][0]}]", "[EVERY SOURCE]"), kind, sec, None, key, act))
    return out + both


def field_mutations(lab, sec, si, key, obj, kind, path):
    out = []
    for f, v in obj.items():
        rel = "enumerated" if f in ENUM[kind] else "not enumerated"
        out.append((f"{lab} .{f} ({rel}) -> deleted", "remove" if rel == "enumerated" else "irrelevant", sec, si, key, ("del", path + [f])))
        out.append((f"{lab} .{f} ({rel}) -> null", ("change" if f in NULLABLE else "damage") if rel == "enumerated" else "irrelevant",
                    sec, si, key, ("set", path + [f], None)))
        out.append((f"{lab} .{f} ({rel}) -> 'zz'", "damage" if rel == "enumerated" else "irrelevant", sec, si, key, ("set", path + [f], "zz")))
        cv = changed(v)
        if cv is not None and cv != v:
            out.append((f"{lab} .{f} ({rel}) -> changed value", "change" if rel == "enumerated" else "irrelevant", sec, si, key,
                        ("set", path + [f], cv)))
    out.append((f"{lab} + unknown field", "irrelevant", sec, si, key, ("set", path + ["xUnknownField"], "0x1")))
    return out


def apply(rec, mut):
    lab, kind, sec, si, key, act = mut
    r = copy.deepcopy(rec)
    for i, (url, calls) in enumerate(r[sec]):
        if si is not None and i != si:
            continue
        for c in calls:
            if (c[0], json.dumps(c[1], sort_keys=True)) != key or "ok" not in c[2]:
                continue
            if act[0] == "outcome":
                c[2] = copy.deepcopy(act[1])
                continue
            path = act[1]
            if not path:
                c[2] = {"ok": copy.deepcopy(act[2])}
                continue
            o = c[2]["ok"]
            try:
                for p in path[:-1]:
                    o = o[p]
                if act[0] == "del":
                    o.pop(path[-1], None) if isinstance(o, dict) else None
                else:
                    o[path[-1]] = copy.deepcopy(act[2])
            except (KeyError, IndexError, TypeError):
                pass
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", required=True)
    ap.add_argument("--reverifier-build", required=True)
    ap.add_argument("--profile", default="FULL")
    ap.add_argument("--target", default=os.path.join(PKG, "targets", "batch-5643.json"))
    ap.add_argument("--policy", default=os.path.join(PKG, "policy", "trust_policy_v2.json"))
    ap.add_argument("--rpc-arc", action="append")
    ap.add_argument("--out")
    ap.add_argument("--combos", type=int, default=2, help="P4: damaged other fields per contradiction")
    a = ap.parse_args()
    inp = fv.load_inputs(a.target, a.policy, a.profile)
    if inp["m1"] is not None:
        M1_TXS.update(t["tx_hash"] for t in inp["m1"]["transactions"] if "tx_hash" in t)
    rec, _ = fv.parse_recording(fv.read_file(a.replay, "responses file")[0])
    real = fv.check_receipt
    cached = {}

    def receipt_once(inp_, roots, build):
        if "c" not in cached:
            cached["c"] = real(inp_, roots, build)
        return copy.deepcopy(cached["c"])
    fv.check_receipt = receipt_once

    def judge(r):
        src = {}
        for sec in ("fast", "deep", "settlement"):
            urls, mk = fv.replay_source(r, sec, a.rpc_arc if sec != "deep" else None)
            src[sec] = (urls, mk if sec == "fast" else (lambda u, mk=mk: fv.Once(mk(u))))
        res, _ = fv.run(inp, a.profile, a.reverifier_build, src)
        return res
    t0 = time.time()
    base_res = judge(rec)
    base = verdicts(base_res)
    again = verdicts(judge(rec))
    log = open(a.out, "w") if a.out else None

    def say(line):
        if log:
            log.write(line + "\n")
    print(f"baseline {a.profile}: " + ", ".join(f"{k} {v}" for k, v in base.items()))
    fails = {"P1": [], "P2": [], "P3": [], "P4": [], "P6": []}
    if again != base:
        fails["P6"].append("the same recording gave another result")
    muts = mutations(rec)
    if a.rpc_arc:  # only the answers of the sources this run reads
        muts = [m for m in muts if m[2] == "deep" or m[3] is None or rec[m[2]][m[3]][0] in a.rpc_arc]
    print(f"{len(muts)} mutations")
    changes, rejecting = [], []
    for n, m in enumerate(muts):
        lab, kind = m[0], m[1]
        try:
            v = verdicts(judge(apply(rec, m)))
        except Exception as e:
            fails["P1"].append(f"{lab}: the judging function raised {type(e).__name__}: {e}")
            say(f"{kind}\t{lab}\tEXCEPTION {type(e).__name__}: {e}")
            continue
        say(f"{kind}\t{lab}\t" + " ".join(f"{k}={x}" for k, x in v.items()))
        better = [k for k in base if k != "relation" and k in v and LEVEL[v[k]] > LEVEL[base[k]]]
        if better:
            fails["P1"].append(f"{lab}: more success in {better}")
        if kind in ("remove", "damage") and "relation" in v and base.get("relation") == "UNDETERMINED" and v["relation"] != "UNDETERMINED":
            fails["P1"].append(f"{lab}: relation became {v['relation']}")
        if kind == "damage":
            sec_checks = {"fast": [], "deep": ["DEEP_ANCHOR"], "settlement": ["SETTLEMENT_REFERENCE"]}[m[2]]
            for c in sec_checks:
                if c in v and LEVEL[v[c]] > 0 and "xUnknownField" not in lab:
                    fails["P2"].append(f"{lab}: {c} {v[c]} with a defective answer")
        if kind == "irrelevant" and v != base:
            fails["P3"].append(f"{lab}: " + ", ".join(f"{k} {base[k]} -> {v.get(k)}" for k in base if v.get(k) != base[k]))
        if kind == "change":
            changes.append((lab, v))
            if v["FINAL"] == "REJECT":
                rejecting.append(m)
        if n % 2000 == 0:
            print(f"  {n}/{len(muts)} ({time.time() - t0:.0f} s)", flush=True)
    # P4: a contradiction stays when another field of the same answer is damaged, and is never success without the others
    rnd = random.Random(20261218)
    p4 = p4_kept = 0
    review = []
    for m in rejecting:
        lab, kind, sec, si, key, act = m
        if si is None:
            continue
        r1 = apply(rec, m)
        if act[0] == "set" and act[1]:
            obj_path = act[1][:-1]
            call = next(c for u, calls in [r1[sec][si]] for c in calls if (c[0], json.dumps(c[1], sort_keys=True)) == key)
            o = call[2]["ok"]
            for p in obj_path:
                o = o[p]
            others = [f for f in o if f != act[1][-1]] if isinstance(o, dict) else []
            for f in rnd.sample(others, min(a.combos, len(others))):
                try:
                    v = verdicts(judge(apply(r1, (lab, "damage", sec, si, key, ("set", obj_path + [f], "zz")))))
                except Exception as e:
                    fails["P4"].append(f"{lab} + .{f} damaged: the judging function raised {type(e).__name__}: {e}")
                    continue
                p4 += 1
                say(f"P4\t{lab} + .{f} 'zz'\t" + " ".join(f"{k}={x}" for k, x in v.items()))
                p4_kept += v["FINAL"] == "REJECT"
                if LEVEL[v["FINAL"]] > 0:
                    (review if sec == "fast" else fails["P4"]).append(f"{lab} + .{f} damaged: {v['FINAL']}")
        others = [i for i in range(len(rec[sec])) if i != si]
        if others:
            r2 = copy.deepcopy(r1)
            for i in others:
                r2[sec][i] = (r2[sec][i][0], [[mm, pp, {"unavailable": "taken away"}] for mm, pp, _ in r2[sec][i][1]])
            try:
                v = verdicts(judge(r2))
            except Exception as e:
                fails["P4"].append(f"{lab} + every other source unavailable: the judging function raised {type(e).__name__}: {e}")
                continue
            p4 += 1
            say(f"P4\t{lab} + other sources unavailable\t" + " ".join(f"{k}={x}" for k, x in v.items()))
            p4_kept += v["FINAL"] == "REJECT"
            if LEVEL[v["FINAL"]] > 0:
                review.append(f"{lab} + every other source unavailable: {v['FINAL']}")
    print(f"P4: {p4} combined cases, {p4_kept} still REJECT; successful, for review ({len(review)}):")
    for x in review:
        print("   " + x)
    print("P5: changed enumerated values that did not make the run REJECT (review: each must be a value no claim relates):")
    for lab, v in changes:
        if v["FINAL"] != "REJECT":
            print(f"  {v['FINAL']}: {lab}")
    print(f"P5: {sum(v['FINAL'] == 'REJECT' for _, v in changes)} of {len(changes)} changed values REJECT")
    for k in ("P1", "P2", "P3", "P4", "P6"):
        print(f"{k}: {'HOLDS' if not fails[k] else str(len(fails[k])) + ' VIOLATION(S)'}")
        for x in fails[k][:30]:
            print("   " + x)
    print(f"{len(muts)} mutations, {p4} combined cases, {time.time() - t0:.0f} s")
    ok = not any(fails.values())
    print("PROPERTIES: " + ("ALL HOLD" if ok else "VIOLATED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
