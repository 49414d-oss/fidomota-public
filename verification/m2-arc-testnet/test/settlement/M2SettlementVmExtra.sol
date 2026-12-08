// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

/// @notice Additional Foundry cheatcode needed only by the M2 4-2 settlement tests. The baseline
///         test/utils/Vm.sol (six cheatcodes) is NOT modified. Signature verified as a literal in the pinned
///         forge binary (sha256 53fdff34...): "function expectEmit(address emitter) external;" selector
///         0x86b9620d (independently recomputed). See out-logs-m24-2/11_cheatcode_signature_verification.txt.
interface M2SettlementVmExtra {
    function expectEmit(address emitter) external;
}
