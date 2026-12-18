# FidoMota — M4 verifier (`fidomota-m4-verify/1.3-draft`)

A read-only verifier for FidoMota evidence and its Arc Testnet and Ethereum Sepolia anchors, with its trust policy, targets, a recorded live run and the whole reproduction. It verifies real pipeline batch 5643 (evidence in [`../m4-batch-5643/`](../m4-batch-5643/README.md)): the batch root recomputed from the batch file, its FAST anchor on Arc, the RISC Zero receipt with a re-verifier you build yourself, its DEEP anchor on Sepolia and the binding between them; and, as a separate reference, the M2 settlement deposits on Arc.

**Start here: [docs/VERIFICATION_GUIDE.md](docs/VERIFICATION_GUIDE.md).** It says what a verdict claims, how it is decided, the data formats and hashing rules, how to rebuild the Merkle root, how to check the receipt (the cryptographic part of the native verifier result), how to read the settlement reference status, and how to reproduce everything from the beginning.

```sh
# from the repository root; WORK is a new directory outside the repository
bash verification/m4-verify/tests/reproduce.sh WORK          # everything: manifests, vectors, build, replays, live
```

One verification, by hand (from `verification/m4-verify`):

```sh
python3 -I -B verifier/fidomota_verify.py build-reverifier --policy policy/trust_policy_v2.json --out NEW_DIR_OUTSIDE_THE_REPOSITORY
python3 -I -B verifier/fidomota_verify.py verify --profile FULL --target targets/batch-5643.json \
    --policy policy/trust_policy_v2.json --reverifier-build NEW_DIR_OUTSIDE_THE_REPOSITORY
```

| File | What it is |
|---|---|
| `verifier/fidomota_verify.py` | the verifier (Python 3 standard library). It loads the unmodified M3 verifier `../m3-arc-testnet/verifier/m3_batch_verifier.py` only if its SHA-256 is the pinned one |
| `policy/trust_policy_v2.json` | the trust policy: what evidence is verified **against** |
| `targets/*.json` | what is verified: batch 5643 (all checks), 5641 and 5642 (FAST), the tampered M3 control batch (FAST, expected REJECT) |
| `recordings/` | the RPC answers of a live run of this version, for offline replay |
| `docs/VERIFICATION_GUIDE.md` | the documentation |
| `tests/reproduce.sh` | the whole reproduction (guide section 11) |
| `tests/accept.py` | was a run's result delivered, and is it the result of this command, scope and files (the run contract, guide section 10.3) |
| `tests/properties.py`, `tests/cli_controls.py`, `tests/relations.py` | tests of the verifier itself (guide section 12) |
| `SHA256SUMS` | the manifest of this package |

The re-verifier source the trust policy pins is in [`../mission-001/verifier-assurance/reverify/`](../mission-001/verifier-assurance/README.md). The M1 and M3 files this verifier reads are in `../m1-arc-testnet/` and `../m3-arc-testnet/`; the source of the M2 settlement contract is in `../m2-arc-testnet/`.
