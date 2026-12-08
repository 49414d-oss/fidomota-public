// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

/// @notice Minimal Foundry cheatcode interface declared locally instead of forge-std
///         (forge-std 1.14.0 copy found without verifiable provenance; not adopted, see deps/).
///         Only the functions M2-1 tests use. Cheatcode address = address(uint160(uint256(keccak256("hevm cheat code")))).
interface Vm {
    function addr(uint256 privateKey) external pure returns (address keyAddr);
    function sign(uint256 privateKey, bytes32 digest) external pure returns (uint8 v, bytes32 r, bytes32 s);
    function warp(uint256 newTimestamp) external;
    function chainId(uint256 newChainId) external;
    function prank(address msgSender) external;
    function expectRevert(bytes calldata revertData) external;
}

abstract contract TestBase {
    Vm internal constant vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    function _fail(string memory m) internal pure {
        revert(string.concat("ASSERT_FAIL: ", m));
    }

    function assertEq(bytes32 a, bytes32 b, string memory m) internal pure {
        if (a != b) _fail(m);
    }

    function assertEq(address a, address b, string memory m) internal pure {
        if (a != b) _fail(m);
    }

    function assertEq(uint256 a, uint256 b, string memory m) internal pure {
        if (a != b) _fail(m);
    }

    function assertTrue(bool c, string memory m) internal pure {
        if (!c) _fail(m);
    }

    function contains(bytes memory hay, bytes memory needle) internal pure returns (bool) {
        if (needle.length > hay.length) return false;
        for (uint256 i = 0; i + needle.length <= hay.length; i++) {
            bool ok = true;
            for (uint256 j = 0; j < needle.length; j++) {
                if (hay[i + j] != needle[j]) {
                    ok = false;
                    break;
                }
            }
            if (ok) return true;
        }
        return false;
    }
}
