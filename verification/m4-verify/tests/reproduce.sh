#!/usr/bin/env bash
# The whole reproduction of docs/VERIFICATION_GUIDE.md section 11, as one script. Read it before you run it.
# Run from the repository root:   bash verification/m4-verify/tests/reproduce.sh WORK_DIR
# WORK_DIR must not exist; it must be outside the repository. Everything this script writes goes there.
# Last line, and exit status:  0 "REPRODUCED: ..."  every step as expected and the live run established its evidence
#                              2 "REPRODUCED OFFLINE ONLY: ..."  every step as expected, but the live run was INCOMPLETE
#                              1 "NOT REPRODUCED: ..."  some step was not as expected (each is printed "NOT AS EXPECTED"),
#                                or a required step (REQUIRED below) was not done
set -u
trap '' PIPE
ROOT=$(pwd -P); V="$ROOT/verification"; P="$V/m4-verify"; FV="$P/verifier/fidomota_verify.py"
W=${1:?usage: bash verification/m4-verify/tests/reproduce.sh WORK_DIR (a new directory outside the repository)}
[ -f "$FV" ] || { echo "NOT REPRODUCED: run this from the repository root"; exit 1; }
[ -e "$W" ] && { echo "NOT REPRODUCED: $W already exists; give a new directory"; exit 1; }
mkdir -p "$W" || { echo "NOT REPRODUCED: cannot create $W"; exit 1; }
W=$(cd "$W" && pwd -P)
case "$W/" in "$ROOT"/*) echo "NOT REPRODUCED: $W is inside the repository"; exit 1;; esac
NOT=0; STEPS=0; LIVE_OK=0; LIVE_INCOMPLETE=0; DONE=" "
# every step below is required: the run is reproduced only if each of them was run and was as expected (checked at the end)
REQUIRED="manifest:m1-arc-testnet manifest:m2-arc-testnet manifest:m3-arc-testnet manifest:mission-001
 manifest:mission-001/verifier-assurance manifest:m4-batch-5643 manifest:m4-verify selftest:m3 selftest:m4 build
 replay_FAST replay_arcio_FAST replay_DEEP replay_DUAL replay_arcio_DUAL replay_SETTLEMENT replay_arcio_SETTLEMENT
 replay_FULL replay_arcio_FULL relation:replay_FULL relation:replay_arcio_FULL replay_m3_batch-5641 replay_m3_batch-5642
 replay_m3_batch-5643 replay_m3_tampered-5643 live_FULL live_tampered replay_of_live_FULL recording:replay_of_live_FULL"
ok()  { STEPS=$((STEPS + 1)); DONE="$DONE$1 "; shift; echo "AS EXPECTED: $*"; }
bad() { STEPS=$((STEPS + 1)); NOT=$((NOT + 1)); shift; echo "NOT AS EXPECTED: $*"; }
step() { local id=$1 what=$2; shift 2; if "$@" > "$W/step$STEPS.log" 2>&1; then ok "$id" "$what"; else bad "$id" "$what (log: $W/step$STEPS.log)"; fi; }

echo "== 1. the files are the files of the manifests"
for pkg in m1-arc-testnet m2-arc-testnet m3-arc-testnet mission-001 mission-001/verifier-assurance m4-batch-5643 m4-verify; do
  step "manifest:$pkg" "manifest verification/$pkg/SHA256SUMS" bash -c "cd '$V/$pkg' && sha256sum --strict --quiet -c SHA256SUMS"
done

echo "== 2. hashing rules and vectors"
step selftest:m3 "M3 selftest (BLAKE3 vectors, Merkle rules, Keccak-256)" python3 -I -B "$V/m3-arc-testnet/verifier/m3_batch_verifier.py" selftest
step selftest:m4 "selftest (the worked examples of the guide)" python3 -I -B "$FV" selftest

echo "== 3. build the receipt re-verifier yourself, from the source the trust policy pins (empty crate cache)"
mkdir -p "$W/cargo-home"
RB="$W/reverifier"
if CARGO_HOME="$W/cargo-home" python3 -I -B "$FV" build-reverifier --policy "$P/policy/trust_policy_v2.json" --out "$RB" > "$W/build.log" 2>&1; then
  ok build "re-verifier built: $(grep '^binary sha256' "$W/build.log")"
else
  bad build "re-verifier build (log: $W/build.log)"
fi

# verify NAME "ACCEPTED EXITS" ARGS...: run; check with tests/accept.py that the result was delivered and is the result of
# these arguments, over their scope and files (and, when the run saves responses, of that responses file); check the exit
verify() {
  local name=$1 acc=$2; shift 2
  local args=("$@" --out-json "$W/$name.json") resp=() prev=""
  for x in "$@"; do [ "$prev" = --save-responses ] && resp=(--responses "$x"); prev=$x; done
  (cd "$P" && python3 -I -B verifier/fidomota_verify.py verify "${args[@]}") > "$W/$name.txt" 2> "$W/$name.err"; local rc=$?
  if ! (cd "$P" && python3 -I -B tests/accept.py --exit "$rc" --stdout "$W/$name.txt" --result "$W/$name.json" "${resp[@]}" -- "${args[@]}") > "$W/$name.accept" 2>&1; then
    bad "$name" "$name: $(tail -1 "$W/$name.accept") (exit $rc)"; return 2
  fi
  case " $acc " in *" $rc "*) ok "$name" "$name: $(tail -1 "$W/$name.txt")"; return 0;; esac
  bad "$name" "$name: $(tail -1 "$W/$name.txt"), expected exit $acc"; return 1
}

echo "== 4. replay the recorded answers (no network): the verdicts must be exactly these"
T=(--target targets/batch-5643.json --policy policy/trust_policy_v2.json)
REC=recordings/live_FULL_20261218.rpc_responses.json
for x in "FAST 4 0" "DEEP 0 0" "DUAL 4 0" "SETTLEMENT 4 0" "FULL 4 0"; do
  set -- $x; PR=$1; X=(); case $PR in DEEP|DUAL|FULL) X=(--reverifier-build "$RB");; esac
  verify "replay_$PR" "$2" --profile "$PR" "${T[@]}" "${X[@]}" --replay "$REC"
  [ "$PR" = DEEP ] || verify "replay_arcio_$PR" "$3" --profile "$PR" "${T[@]}" "${X[@]}" --replay "$REC" --rpc-arc https://rpc.testnet.arc.io
done
# FULL also states the settlement-batch relation: NOT_BOUND (section 2.6)
for n in replay_FULL replay_arcio_FULL; do
  r=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["settlement_batch_relation"]["status"])' "$W/$n.json" 2>/dev/null)
  if [ "$r" = NOT_BOUND ]; then ok "relation:$n" "$n: settlement-batch relation NOT_BOUND"; else bad "relation:$n" "$n: settlement-batch relation ${r:-not reported}, expected NOT_BOUND"; fi
done
for x in "batch-5641 verify_5641 4" "batch-5642 verify_5642 4" "batch-5643 verify_5643 0" "tampered-5643 tamper_5643 1"; do
  set -- $x
  verify "replay_m3_$1" "$3" --profile FAST --target "targets/$1.json" --policy policy/trust_policy_v2.json --replay "../m3-arc-testnet/output/$2.rpc_responses.json"
done

echo "== 5. live: the chain now, through public endpoints (read only)"
# live NAME "ACCEPTED EXITS" ARGS...: a delivered INCOMPLETE (exit 2) means the endpoints did not serve enough: not established
live() {
  local name=$1 acc=$2; shift 2
  verify "$name" "$acc 2" "$@" --save-responses "$W/$name.rpc.json"; local r=$?
  if [ $r = 0 ]; then
    if grep -q '^OVERALL INCOMPLETE' "$W/$name.txt"; then LIVE_INCOMPLETE=$((LIVE_INCOMPLETE + 1)); echo "   $name: live evidence NOT established (INCOMPLETE)"
    else LIVE_OK=$((LIVE_OK + 1)); fi
  fi
}
live live_FULL "0 4" --profile FULL "${T[@]}" --reverifier-build "$RB"
live live_tampered "1" --profile FAST --target targets/tampered-5643.json --policy policy/trust_policy_v2.json
# the live recording replays to the same verdict; the replay read the very file the live run saved (its SHA-256)
E=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["exit_code"])' "$W/live_FULL.json" 2>/dev/null)
if [ -f "$W/live_FULL.rpc.json" ] && [ -n "$E" ]; then
  verify replay_of_live_FULL "$E" --profile FULL "${T[@]}" --reverifier-build "$RB" --replay "$W/live_FULL.rpc.json"
  H=$(python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); print("same" if a["saved_responses_sha256"] and a["saved_responses_sha256"] == b["inputs"]["recording"]["file_sha256"] else "differ")' "$W/live_FULL.json" "$W/replay_of_live_FULL.json" 2>/dev/null)
  if [ "$H" = same ]; then ok recording:replay_of_live_FULL "replay_of_live_FULL read the responses live_FULL saved (SHA-256)"
  else bad recording:replay_of_live_FULL "replay_of_live_FULL: the replayed file is not the one live_FULL saved"; fi
else
  bad replay_of_live_FULL "replay_of_live_FULL: live_FULL delivered no result or no responses file"
fi

echo "== result"
MISSING_STEPS=""
for id in $REQUIRED; do case "$DONE" in *" $id "*) ;; *) MISSING_STEPS="$MISSING_STEPS $id";; esac; done
if [ "$NOT" != 0 ]; then echo "NOT REPRODUCED: $NOT of $STEPS step(s) not as expected (listed above)"; exit 1; fi
if [ -n "$MISSING_STEPS" ]; then echo "NOT REPRODUCED: required step(s) not done as expected:$MISSING_STEPS"; exit 1; fi
if [ "$LIVE_INCOMPLETE" != 0 ]; then
  echo "REPRODUCED OFFLINE ONLY: $STEPS steps as expected; $LIVE_INCOMPLETE live run(s) INCOMPLETE: run again where the endpoints answer"; exit 2
fi
echo "REPRODUCED: $STEPS steps as expected; live evidence established ($LIVE_OK live runs)" || exit 1
exit 0
