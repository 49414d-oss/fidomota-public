# FidoMota — Circle Arc Grant M2: payer-controlled USDC settlement reference

This package contains the M2 reference settlement contract `M2EvidenceSettlement`, its offline test suite and the Foundry profile used to build and test it. The rules the contract enforces are stated in the [M2 rule specification](../../specifications/M2_PAYER_CONTROLLED_SETTLEMENT_RULES.md).

**Scope.** The contract holds a payer's USDC deposit and pays the payee only after a VERIFIED result, signed by the verifier the payer designated at deposit, is registered for that exact deposit. If no acceptable result is registered by the deadline, the deposit can be refunded to the payer. Evidence is the synthetic, explicitly labeled M1 test evidence on Arc Testnet (chain id 5042002). The contract is for Arc Testnet only.

## Contents

| Path | What |
|---|---|
| `src/settlement/M2EvidenceSettlement.sol` | Settlement contract (Solidity 0.8.33, non-upgradeable, no admin) |
| `src/M2Attestation.sol` | Attestation type and EIP-712 hashing library used by the contract |
| `test/settlement/M2EvidenceSettlement.t.sol` | 41 settlement tests (`A1_01` … `A6_04`) cited in the rule specification |
| `test/settlement/M2SettlementMocks.sol` | Labeled mock USDC token used only by the offline tests |
| `test/settlement/M2SettlementVmExtra.sol`, `test/utils/Vm.sol` | Minimal Foundry cheatcode interface (no forge-std) |
| `test/generated/M2Vectors.sol`, `test/settlement/generated/M2SettlementVectors.sol` | Fixed test vectors: synthetic M1 evidence, expected hashes and keys |
| `foundry.toml` | Compiler and test profile |
| `SHA256SUMS` | SHA-256 manifest of every file above |

## Reproduce

```sh
# 1. integrity of this package
sha256sum -c SHA256SUMS

# 2. build and run the offline tests (Foundry; downloads solc 0.8.33 if not installed)
forge test -vv
```

Expected result: `41 passed; 0 failed; 0 skipped`. The tests run locally with a labeled mock token. They need no network, wallet, RPC endpoint or API key.

Compiler settings: solc 0.8.33, optimizer off, `evm_version = "prague"`, `bytecode_hash = "none"`, `cbor_metadata = false`.

## Test keys

All keys in the tests are derived from public labels such as `FIDOMOTA-M2-1-TEST-ONLY-DESIGNATED-VERIFIER-KEY-V1`. Anyone can recompute them. They exist only to sign local test vectors and must never hold funds.

## Arc Testnet demonstration

One payout (anchor1, 1 test USDC) and one timeout refund (anchor2, 1 test USDC) will be executed on Arc Testnet through Circle Wallets. Transaction hashes, balance changes and the recording will be added to this directory after execution.
