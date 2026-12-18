#!/usr/bin/env python3
"""Controls of the command line: input errors, delivery of the result, re-verifier provenance, receipt contradictions.
Each case runs the program as a separate process, in a COPY of the release made in WORK_DIR (a new directory outside the
repository), so the checkout is never written.

usage: python3 -I -B tests/cli_controls.py --work NEW_DIR --reverifier-build DIR --replay RECORDING
Last line: "CLI CONTROLS: ALL AS EXPECTED (N cases)" (exit 0) or "CLI CONTROLS: K OF N NOT AS EXPECTED" (exit 1)."""
import argparse, copy, hashlib, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REL = os.path.dirname(os.path.dirname(HERE))  # verification/
PACKAGES = ("m1-arc-testnet", "m3-arc-testnet", "m4-batch-5643", "mission-001", "m4-verify")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--reverifier-build", required=True)
    ap.add_argument("--replay", required=True)
    a = ap.parse_args()
    if os.path.lexists(a.work):
        print(f"--work {a.work}: give a new directory"); return 1
    W = os.path.abspath(a.work)
    C = os.path.join(W, "verification")
    for p in PACKAGES:
        shutil.copytree(os.path.join(REL, p), os.path.join(C, p), symlinks=True,
                        ignore=shutil.ignore_patterns("output") if p == "m4-verify" else None)
    P = os.path.join(C, "m4-verify")
    rec = os.path.abspath(a.replay)
    shutil.copyfile(rec, os.path.join(W, "rec.json"))
    rec = os.path.join(W, "rec.json")
    RB = os.path.abspath(a.reverifier_build)
    results = []
    n = [0]

    def run(args, stdout=None):
        n[0] += 1
        out = os.path.join(W, f"case{n[0]}")
        cmd = ["python3", "-I", "-B", "verifier/fidomota_verify.py"] + args
        if stdout:
            p = subprocess.run(cmd, cwd=P, stdout=stdout, stderr=subprocess.PIPE, text=True)
            return p.returncode, "", p.stderr
        p = subprocess.run(cmd, cwd=P, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def case(name, ok, detail):
        results.append((name, ok))
        print(f"{'AS EXPECTED' if ok else 'NOT AS EXPECTED'}: {name}" + ("" if ok else f"  [{detail}]"))

    def jload(path):
        return json.load(open(path))

    def jsave(path, obj):
        with open(path, "w") as f:
            json.dump(obj, f, indent=1)

    T = os.path.join(P, "targets", "batch-5643.json")
    POL = os.path.join(P, "policy", "trust_policy_v2.json")
    base = ["verify", "--profile", "FULL", "--target", T, "--policy", POL, "--reverifier-build", RB, "--replay", rec]

    def input_error(name, args, where=None):
        out = os.path.join(W, f"ie{n[0]}.json")
        rc, so, se = run(args + ["--out-json", out])
        last = so.strip().splitlines()[-1] if so.strip() else ""
        case("input error: " + name, rc == 3 and last.startswith("INPUT ERROR") and not os.path.exists(out),
             f"exit {rc}, last line {last!r}, output file {'written' if os.path.exists(out) else 'absent'}")

    def variant(src, edit, name):
        d = jload(src)
        edit(d)
        path = os.path.join(os.path.dirname(src), name)
        jsave(path, d)
        return path

    # ---- input errors (exit 3, before any network call, no output file)
    t = variant(T, lambda d: d.update(extra_key=1), "t_unknown.json")
    input_error("an unknown key in the target", ["verify", "--profile", "FAST", "--target", t, "--policy", POL])
    p = variant(POL, lambda d: d["deep"].update(extra=1), "p_unknown.json")
    input_error("an unknown key in the trust policy", ["verify", "--profile", "FAST", "--target", T, "--policy", p])
    t = variant(T, lambda d: d["batch"].update(dir="../../../../etc"), "t_outside.json")
    input_error("a path outside the release", ["verify", "--profile", "FAST", "--target", t, "--policy", POL])
    t = variant(T, lambda d: d["receipt"].update(file=d["deep_anchor"]["payload_file"]), "t_tworoles.json")
    input_error("one file named for two roles", ["verify", "--profile", "DEEP", "--target", t, "--policy", POL, "--reverifier-build", RB])
    t = variant(T, lambda d: d["deep_anchor"].update(contract="0x" + "11" * 20), "t_deploy.json")
    input_error("a DEEP deployment other than the trust policy's", ["verify", "--profile", "DEEP", "--target", t, "--policy", POL,
                                                                       "--reverifier-build", RB])
    p = variant(POL, lambda d: d["published_batch_expectations"].update(sha256="0" * 64), "p_pin.json")
    input_error("a pinned file that differs from its pin", ["verify", "--profile", "FAST", "--target", T, "--policy", p])
    with open(os.path.join(P, "targets", "t_dup.json"), "w") as f:
        f.write(open(T).read().replace('"type": "fidomota.m4.target.v1",', '"type": "fidomota.m4.target.v1", "type": "fidomota.m4.target.v1",'))
    input_error("a duplicate JSON key", ["verify", "--profile", "FAST", "--target", os.path.join(P, "targets", "t_dup.json"), "--policy", POL])
    m1 = os.path.join(C, "m1-arc-testnet", "expected", "m1_expected.json")
    m1v = variant(m1, lambda d: d["transactions"][1]["anchor"].update(root="0x" + "22" * 32), "m1_badroot.json")
    t = variant(T, lambda d: d["settlement_reference"].update(m1_expected_file="../../m1-arc-testnet/expected/m1_badroot.json"), "t_m1root.json")
    input_error("an M1 file that disagrees with itself (root)", ["verify", "--profile", "SETTLEMENT", "--target", t, "--policy", POL])
    m1v = variant(m1, lambda d: d["transactions"][1]["receipt"].update(gas_used=1), "m1_unknown.json")
    t = variant(T, lambda d: d["settlement_reference"].update(m1_expected_file="../../m1-arc-testnet/expected/m1_unknown.json"), "t_m1key.json")
    input_error("an unknown key in the M1 file", ["verify", "--profile", "SETTLEMENT", "--target", t, "--policy", POL])
    t = variant(T, lambda d: d["settlement_reference"]["deposits"][0].update(terminal_tx="0x4a50e85bbb93d6aae4e714bec1889783bdd3372541cebb33d9a42bb9d4e37122"), "t_place.json")
    input_error("trusted inputs that place one transaction at two heights", ["verify", "--profile", "SETTLEMENT", "--target", t, "--policy", POL])
    pl = os.path.join(C, "m4-batch-5643", "evidence",
                      "MG_BATCH_blake3_v1_20261214_1797272130227_segment0_record0.rust.full.zk_receipt_anchor_payload.json")
    with open(os.path.join(os.path.dirname(pl), "payload_float.json"), "w") as f:
        f.write(open(pl).read().replace('"leaf_index": 0', '"leaf_index": 0.5'))
    t = variant(T, lambda d: d["deep_anchor"].update(payload_file="../../m4-batch-5643/evidence/payload_float.json"), "t_float.json")
    input_error("a float in the payload (canonical JSON allows integers only)", ["verify", "--profile", "DEEP", "--target", t, "--policy", POL,
                                                                                 "--reverifier-build", RB])
    input_error("an option the profile does not use", ["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--reverifier-build", RB])
    input_error("--timeout 0", ["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--timeout", "0"])
    input_error("--timeout 601", ["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--timeout", "601"])
    input_error("one URL given twice", ["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--rpc-arc", "https://a.example",
                                        "--rpc-arc", "https://a.example"])
    input_error("an option given twice", ["verify", "--profile", "FAST", "--profile", "FAST", "--target", T, "--policy", POL])
    input_error("an abbreviated option", ["verify", "--prof", "FAST", "--target", T, "--policy", POL])
    exists = os.path.join(W, "exists.json")
    open(exists, "w").close()
    rc, so, se = run(["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--replay", rec, "--out-json", exists])
    case("input error: an output file that exists is never overwritten", rc == 3 and os.path.getsize(exists) == 0, f"exit {rc}")
    r = jload(rec)
    r["deep"] = []
    jsave(os.path.join(W, "rec_nodeep.json"), r)
    input_error("a recording without the section a performed check reads", ["verify", "--profile", "DEEP", "--target", T, "--policy", POL,
                                                                             "--reverifier-build", RB, "--replay", os.path.join(W, "rec_nodeep.json")])
    r = jload(rec)
    r["type"] = "something else"
    jsave(os.path.join(W, "rec_type.json"), r)
    input_error("a recording of another type", ["verify", "--profile", "FAST", "--target", T, "--policy", POL, "--replay", os.path.join(W, "rec_type.json")])
    fifo = os.path.join(W, "fifo.json")
    os.mkfifo(fifo)
    input_error("a FIFO as the target (refused at once, never waited on)", ["verify", "--profile", "FAST", "--target", fifo, "--policy", POL])
    m3 = os.path.join(C, "m3-arc-testnet", "verifier", "m3_batch_verifier.py")
    keep = open(m3, "rb").read()
    open(m3, "ab").write(b"\n# changed\n")
    rc, so, se = run(["selftest"])
    open(m3, "wb").write(keep)
    case("input error: an M3 verifier that is not the pinned file is not loaded", rc == 3 and "INPUT ERROR" in so, f"exit {rc}")

    # ---- the receipt re-verifier: provenance (INCOMPLETE, never run) and contradictions (REJECT)
    def receipt(args_extra, policy=POL, target=T, build=RB):
        out = os.path.join(W, f"rc{n[0]}.json")
        rc, so, se = run(["verify", "--profile", "DEEP", "--target", target, "--policy", policy, "--reverifier-build", build,
                          "--replay", rec, "--out-json", out] + args_extra)
        if not os.path.exists(out):
            return rc, None
        ch = {c["check"]: c for c in jload(out)["checks"]}["RECEIPT"]
        return rc, ch
    rc, ch = receipt([])
    case("RECEIPT PASS with the build given", rc == 0 and ch["verdict"] == "PASS" and ch["detail"]["execution"]["attributed"], f"exit {rc}")
    cp = os.path.join(W, "copied_build")
    shutil.copytree(RB, cp, symlinks=True, copy_function=shutil.copy2)
    rc, ch = receipt([], build=cp)
    case("RECEIPT INCOMPLETE with a copied build directory (not the file the build wrote; not run)",
         ch and ch["verdict"] == "INCOMPLETE" and not ch["detail"]["execution"]["started"], f"exit {rc} {ch and ch['reason']}")
    rc, ch = receipt([], build=os.path.join(W, "no_such_build"))
    case("RECEIPT INCOMPLETE without a build", ch and ch["verdict"] == "INCOMPLETE" and not ch["detail"]["execution"]["started"], f"exit {rc}")
    os.symlink(RB, os.path.join(W, "linked_build"))
    rc, ch = receipt([], build=os.path.join(W, "linked_build"))
    case("RECEIPT INCOMPLETE with a symbolic link as the build directory", ch and ch["verdict"] == "INCOMPLETE", f"exit {rc}")
    fake = os.path.join(W, "fake_build")
    shutil.copytree(RB, fake, symlinks=True)
    os.chmod(os.path.join(fake, "reverifier"), 0o700)
    with open(os.path.join(fake, "reverifier"), "wb") as f:
        f.write(b"#!/bin/sh\necho RECEIPT_VERIFY_OK\n")
    os.chmod(os.path.join(fake, "reverifier"), 0o500)
    rc, ch = receipt([], build=fake)
    case("RECEIPT INCOMPLETE with a replaced binary (never run)", ch and ch["verdict"] == "INCOMPLETE" and not ch["detail"]["execution"]["started"],
         f"exit {rc}")
    p = variant(POL, lambda d: d["receipt"].update(verifier_program_hash="00" * 32), "p_vph.json")
    rc, ch = receipt([], policy=p)
    case("RECEIPT REJECT when the journal built here differs from the receipt's (journal bytes mismatch)",
         rc == 1 and ch and ch["verdict"] == "REJECT", f"exit {rc} {ch and ch['reason']}")
    p = variant(POL, lambda d: d["receipt"].update(guest_image_id="11" * 32), "p_image.json")
    rc, ch = receipt([], policy=p)
    case("RECEIPT REJECT for another image ID (receipt.verify fails)", rc == 1 and ch and ch["verdict"] == "REJECT",
         f"exit {rc} {ch and ch['reason']}")

    # ---- delivery: a result that is not delivered is never a result
    out = os.path.join(W, "full_devfull.json")
    with open("/dev/full", "w") as devfull:
        rc, so, se = run(base[:] + ["--out-json", out], stdout=devfull)
    case("standard output that cannot be written: exit 2, no result file at the path, VERDICT INCOMPLETE on stderr",
         rc == 2 and not os.path.exists(out) and "VERDICT INCOMPLETE" in se, f"exit {rc}, file {os.path.exists(out)}, stderr {se[-200:]!r}")
    outs = {}
    for k in ("a", "b"):
        outs[k] = os.path.join(W, f"det_{k}.json")
        rc, so, se = run(base + ["--out-json", outs[k], "--save-responses", outs[k] + ".rpc"])
    da, db = jload(outs["a"]), jload(outs["b"])
    for d in (da, db):
        for k in ("started", "finished", "command"):
            d.pop(k)
    case("the same recording replayed twice gives the same result (apart from times and output names)", da == db, "results differ")
    rs = os.path.join(W, "det_a.json.rpc")
    out = os.path.join(W, "replay_of_save.json")
    rc2, so, se = run(base[:-2] + ["--replay", rs, "--out-json", out])
    dc = jload(out)
    case("a saved recording replays to the same verdicts", [c["verdict"] for c in dc["checks"]] == [c["verdict"] for c in da["checks"]]
         and dc["verdict"] == da["verdict"], "verdicts differ")
    case("the result names the SHA-256 of the responses it saved",
         jload(outs["a"])["saved_responses_sha256"] == hashlib.sha256(open(rs, "rb").read()).hexdigest(), "differs")

    # ---- acceptance (guide 10.3): every term of the run contract is checked; a result that breaks one is not delivered
    for name, want, line in acceptance_controls(P, os.path.join(W, "acceptance"), RB, rec):
        case(f"accept: {name}", line.startswith("DELIVERED") == want, line)

    bad = [x for x, ok in results if not ok]
    print(f"CLI CONTROLS: ALL AS EXPECTED ({len(results)} cases)" if not bad else f"CLI CONTROLS: {len(bad)} OF {len(results)} NOT AS EXPECTED")
    return 0 if not bad else 1


def acceptance_controls(P, W, RB, rec):
    """one delivered run, then one change per term of the run contract. -> [(name, delivered expected, accept.py's last line)].
    P: the package directory (in a copy of the release) whose verifier and accept.py are used."""
    os.makedirs(W)
    # a copy of the target, beside the original (it names its files relative to itself)
    t = os.path.join(P, "targets", "acc_target.json")
    shutil.copyfile(os.path.join(P, "targets", "batch-5643.json"), t)
    r = os.path.join(W, "rec.json")
    shutil.copyfile(rec, r)
    res, out, saved = os.path.join(W, "r.json"), os.path.join(W, "o.txt"), os.path.join(W, "s.json")
    args = ["--profile", "FULL", "--target", t, "--policy", os.path.join(P, "policy", "trust_policy_v2.json"), "--reverifier-build", RB,
            "--replay", r, "--out-json", res, "--save-responses", saved]
    p = subprocess.run(["python3", "-I", "-B", "verifier/fidomota_verify.py", "verify"] + args, cwd=P, capture_output=True, text=True)
    open(out, "w").write(p.stdout)
    code = str(p.returncode)
    orig = json.load(open(res))

    def accept(result=res, stdout=out, responses=saved, cmd=args, ex=code):
        o = ["--exit", ex, "--stdout", stdout, "--result", result] + (["--responses", responses] if responses else [])
        a = subprocess.run(["python3", "-I", "-B", "tests/accept.py"] + o + ["--"] + cmd, cwd=P, capture_output=True, text=True)
        return (a.stdout.strip().splitlines() or [""])[-1]

    def tampered(name, edit):
        d = copy.deepcopy(orig)
        edit(d)
        path = os.path.join(W, f"r_{name}.json")
        with open(path, "w") as f:
            json.dump(d, f, indent=1, sort_keys=True)
        # the tampered file stands in the place the arguments name (--out-json), the original is kept aside
        os.replace(res, res + ".orig")
        shutil.copyfile(path, res)
        line = accept()
        os.replace(res + ".orig", res)
        return line

    out_cases = [("the run as it was, with its saved responses", True, accept())]
    out_cases.append(("saved responses, but --responses not given", False, accept(responses=None)))
    other = os.path.join(W, "s_other.json")
    with open(other, "w") as f:
        f.write(open(saved).read() + " ")
    out_cases.append(("--responses names another file", False, accept(responses=other)))
    cp = os.path.join(W, "r_copy.json")
    shutil.copyfile(res, cp)
    out_cases.append(("--result is a copy, not the file --out-json names", False, accept(result=cp)))
    out_cases.append(("another exit code", False, accept(ex="0")))
    out_cases.append(("other verify arguments (--rpc-arc added)", False, accept(cmd=args + ["--rpc-arc", "https://rpc.testnet.arc.io"])))
    out_cases.append(("a check removed from the result", False,
                      tampered("nocheck", lambda d: d.update(checks=[c for c in d["checks"] if c["check"] != "BATCH_BINDING"]))))
    out_cases.append(("a check's performed flag changed", False,
                      tampered("performed", lambda d: d["checks"][1].update(performed=False))))
    out_cases.append(("FAST read other sources than the result states", False,
                      tampered("sources", lambda d: d["sources"].update(fast=d["sources"]["fast"][:1]))))
    out_cases.append(("a check's verdict changed (domains no longer its worst)", False,
                      tampered("verdict", lambda d: [c.update(verdict="PASS") for c in d["checks"] if c["check"] == "FAST_ANCHOR"])))
    out_cases.append(("written by another program", False, tampered("program", lambda d: d.update(program_sha256="0" * 64))))
    out_cases.append(("an evidence file's SHA-256 not the one read (the receipt, in the inventory)", False,
                      tampered("inventory", lambda d: [e.update(sha256="0" * 64) for e in d["inputs"]["files"] if e["role"] == "receipt"])))
    out_cases.append(("the replayed file named as live", False, tampered("mode", lambda d: d.update(mode="live"))))

    # the inventory is exactly the files a run of these arguments reads (version 1.2)
    def inv_edit(fn):
        def edit(d):
            fs = d["inputs"]["files"]
            fs[:] = fn(fs)
        return edit
    out_cases.append(("a file the run reads left out of the inventory (the segment)", False,
                      tampered("inv_missing", inv_edit(lambda fs: [e for e in fs if not e["role"].startswith("segment")]))))
    env = next(e for e in orig["inputs"]["files"] if e["role"] == "envelope")
    out_cases.append(("an inventory entry naming another file, with that file's hash (payload -> the envelope file)", False,
                      tampered("inv_other", inv_edit(lambda fs: [dict(e, file=env["file"], sha256=env["sha256"], bytes=env["bytes"])
                                                               if e["role"] == "payload" else e for e in fs]))))
    t41 = os.path.join(P, "targets", "batch-5641.json")
    out_cases.append(("an inventory entry for a file the run does not read", False,
                      tampered("inv_extra", inv_edit(lambda fs: fs + [{"role": "target", "file": "m4-verify/targets/batch-5641.json",
                                                                       "sha256": hashlib.sha256(open(t41, "rb").read()).hexdigest(),
                                                                       "bytes": os.path.getsize(t41)}]))))

    # each performed check's execution record agrees with its verdict (version 1.2)
    def chk(name, fn):
        return lambda d: fn(next(c for c in d["checks"] if c["check"] == name))
    out_cases.append(("RECEIPT PASS whose run is recorded not attributed to these inputs", False,
                      tampered("rc_attr", chk("RECEIPT", lambda c: c["detail"]["execution"].update(attributed=False)))))
    out_cases.append(("RECEIPT PASS whose re-verifier provenance is recorded not established", False,
                      tampered("rc_prov", chk("RECEIPT", lambda c: c["detail"]["provenance"].update(status="NOT_ESTABLISHED")))))
    out_cases.append(("RECEIPT PASS whose recorded receipt file hash is not the inventory's", False,
                      tampered("rc_file", chk("RECEIPT", lambda c: c["detail"].update(receipt_file_sha256="0" * 64)))))
    out_cases.append(("FAST_ANCHOR not M3's verdict, with no contradiction recorded", False,
                      tampered("fast_m3", chk("FAST_ANCHOR", lambda c: c.update(m3_verdict="PASS")))))
    out_cases.append(("DEEP_ANCHOR PASS with a row recorded not established", False,
                      tampered("deep_row", chk("DEEP_ANCHOR", lambda c: c["sources"][0]["items"][0].update(status="missing")))))
    out_cases.append(("SETTLEMENT_REFERENCE PASS_REDUCED with no source recorded holding every required row", False,
                      tampered("settle_row", chk("SETTLEMENT_REFERENCE", lambda c: [next(i for i in s_["items"] if not i["supplementary"]).update(
                          status="missing") for s_ in c["sources"]]))))
    out_cases.append(("a successful check that records a contradiction", False,
                      tampered("ok_contra", chk("SETTLEMENT_REFERENCE", lambda c: c["contradictions"].append("edited")))))
    out_cases.append(("BATCH_RECOMPUTE PASS with no recomputed root recorded", False,
                      tampered("br_root", chk("BATCH_RECOMPUTE", lambda c: c["detail"].update(batch_root=None)))))

    # version 1.3: each record a verdict needs is there, in its form, and the verdict is the one its records give
    def drop_row(c, k):  # source k without its first required row
        its = c["sources"][k]["items"]
        its.remove(next(i for i in its if not i["supplementary"]))

    def bd_row(status):  # the first required row of the second Arc source, recorded `status`, nothing else changed
        def edit(c):
            next(i for i in c["sources"][1]["items"] if not i["supplementary"]).update(status=status, detail="edited")
        return edit
    out_cases.append(("DEEP_ANCHOR PASS with a required row left out of one source's record", False,
                      tampered("deep_norow", chk("DEEP_ANCHOR", lambda c: drop_row(c, 0)))))
    out_cases.append(("SETTLEMENT_REFERENCE PASS_REDUCED: one source's rows all left out (no row to fail), the other's first "
                      "required row not established", False,
                      tampered("settle_empty", chk("SETTLEMENT_REFERENCE", lambda c: (c["sources"][1].update(items=[]),
                                                                                    c["sources"][0]["items"][0].update(status="missing"))))))
    out_cases.append(("a row recorded contradicted that is not among the check's contradictions (SETTLEMENT_REFERENCE still "
                      "PASS_REDUCED)", False, tampered("settle_rowcontra", chk("SETTLEMENT_REFERENCE", bd_row("contra")))))
    out_cases.append(("a row recorded defective that is not among the check's defects (SETTLEMENT_REFERENCE still "
                      "PASS_REDUCED)", False, tampered("settle_rowdefect", chk("SETTLEMENT_REFERENCE", bd_row("defect")))))
    out_cases.append(("SETTLEMENT_REFERENCE PASS_REDUCED whose rows are recorded all holding on every source (they give PASS)",
                      False, tampered("settle_allok", chk("SETTLEMENT_REFERENCE", lambda c: [i.update(status="ok", detail="")
                                                                                       for s_ in c["sources"] for i in s_["items"]]))))
    out_cases.append(("RECEIPT PASS with neither the journal built here nor the receipt's journal recorded", False,
                      tampered("rc_nojournal", chk("RECEIPT", lambda c: [c["detail"].pop(k) for k in ("expected_journal_hex",
                                                                                                         "receipt_journal_hex")]))))
    out_cases.append(("RECEIPT PASS with no re-verifier report recorded", False,
                      tampered("rc_noreport", chk("RECEIPT", lambda c: c["detail"].pop("reverifier_stdout")))))
    out_cases.append(("RECEIPT PASS recording another image ID than the trust policy's", False,
                      tampered("rc_image", chk("RECEIPT", lambda c: c["detail"].update(image_id="11" * 32)))))

    def m3_sources(st):
        def edit(c):
            for s_, p_ in zip(c["sources"], c["detail"]["m3_result"]["sources"]):
                s_["m3_status"] = p_["status"] = st
        return edit
    out_cases.append(("FAST_ANCHOR whose recorded M3 result states another verdict than its M3 verdict", False,
                      tampered("fast_m3res", chk("FAST_ANCHOR", lambda c: c["detail"]["m3_result"].update(verdict="PASS")))))

    # version 1.3, M4_NEW_REPORT_05: FAST is accepted when it is REJECT with a contradiction recorded, otherwise the recorded
    # M3 verdict. What M3's result holds beyond its verdict is the pinned M3's own judgement: it does not decide acceptance
    def m3_verdict_everywhere(v):
        def edit(c):
            c["m3_verdict"] = c["detail"]["m3_verdict"] = c["detail"]["m3_result"]["verdict"] = v
        return edit

    def m3_source(k, st):
        def edit(c):
            c["sources"][k]["m3_status"] = c["detail"]["m3_result"]["sources"][k]["status"] = st
        return edit
    out_cases.append(("FAST_ANCHOR PASS_REDUCED with a contradiction of this program recorded (the rule gives REJECT)", False,
                      tampered("fast_contra", chk("FAST_ANCHOR", lambda c: c["contradictions"].append("edited")))))
    out_cases.append(("FAST_ANCHOR PASS_REDUCED, no contradiction, the recorded M3 verdict PASS in every copy (the rule gives "
                      "PASS)", False, tampered("fast_m3pass", chk("FAST_ANCHOR", m3_verdict_everywhere("PASS")))))
    out_cases.append(("FAST_ANCHOR M3 PASS_REDUCED whose recorded M3 sources are all INSUFFICIENT: M3's own judgement, not "
                      "checked (TAKI, R05)", True, tampered("fast_m3src", chk("FAST_ANCHOR", m3_sources("INSUFFICIENT")))))
    out_cases.append(("FAST_ANCHOR M3 PASS_REDUCED whose second recorded M3 source is FAIL: M3's own judgement, not checked "
                      "(TAKI, R05)", True, tampered("fast_m3fail", chk("FAST_ANCHOR", m3_source(1, "FAIL")))))
    out_cases.append(("BATCH_RECOMPUTE PASS recording a local check that did not pass", False,
                      tampered("br_item", chk("BATCH_RECOMPUTE", lambda c: c["detail"]["items"][0].update(result="FAIL")))))

    # version 1.3: the build files RECEIPT read are in the inventory also when the provenance is then not established.
    # A DEEP run with a copied build directory: the build record is read, the binary is not (not the file the build wrote)
    cpb = os.path.join(W, "copied_build")
    shutil.copytree(RB, cpb, symlinks=True, copy_function=shutil.copy2)
    res2, out2 = os.path.join(W, "r2.json"), os.path.join(W, "o2.txt")
    args2 = ["--profile", "DEEP", "--target", t, "--policy", os.path.join(P, "policy", "trust_policy_v2.json"), "--reverifier-build",
             cpb, "--replay", r, "--out-json", res2]
    p2 = subprocess.run(["python3", "-I", "-B", "verifier/fidomota_verify.py", "verify"] + args2, cwd=P, capture_output=True, text=True)
    open(out2, "w").write(p2.stdout)
    orig2 = json.load(open(res2))

    def tampered2(name, edit):
        d = copy.deepcopy(orig2)
        edit(d)
        path = os.path.join(W, f"r2_{name}.json")
        with open(path, "w") as f:
            json.dump(d, f, indent=1, sort_keys=True)
        os.replace(res2, res2 + ".orig")
        shutil.copyfile(path, res2)
        line = accept(result=res2, stdout=out2, responses=None, cmd=args2, ex=str(p2.returncode))
        os.replace(res2 + ".orig", res2)
        return line
    bin_ = os.path.join(cpb, "reverifier")
    out_cases.append(("a DEEP run whose provenance read the build record and then was not established, as it was", True,
                      accept(result=res2, stdout=out2, responses=None, cmd=args2, ex=str(p2.returncode))))
    out_cases.append(("that run, with the build record it read left out of the inventory", False,
                      tampered2("build_missing", inv_edit(lambda fs: [e for e in fs if e["role"] != "re-verifier build record"]))))
    out_cases.append(("that run, with its provenance naming another build record than the one it read", False,
                      tampered2("build_other", chk("RECEIPT", lambda c: c["detail"]["provenance"].update(build_record_sha256="0" * 64)))))
    out_cases.append(("that run, with the binary it did not read listed in the inventory", False,
                      tampered2("build_extra", inv_edit(lambda fs: fs + [{"role": "re-verifier binary", "file": os.path.realpath(bin_),
                                                                         "sha256": hashlib.sha256(open(bin_, "rb").read()).hexdigest(),
                                                                         "bytes": os.path.getsize(bin_)}]))))

    with open(t, "a") as f:
        f.write("\n")
    out_cases.append(("the target changed after the run", False, accept()))
    shutil.copyfile(os.path.join(P, "targets", "batch-5643.json"), t)
    with open(r, "a") as f:
        f.write("\n")
    out_cases.append(("the replayed file changed after the run", False, accept()))
    shutil.copyfile(rec, r)
    with open(saved, "a") as f:
        f.write("\n")
    out_cases.append(("the saved responses changed after the run", False, accept()))
    return out_cases


if __name__ == "__main__":
    sys.exit(main())
