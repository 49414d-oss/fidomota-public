// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

/// @title M2Attestation — EIP-712 typed data and strict ECDSA recovery for M2-1.
/// @notice Evidence interface only. No token, escrow, payout or replay state (M2-2/M2-3).
library M2Attestation {
    struct Attestation {
        uint256 sourceChainId;
        address anchorContract;
        bytes32 anchorTxHash;
        uint256 anchorLogIndex;
        bytes32 batchIdHash;
        bytes32 batchRoot;
        bytes32 policyHash;
        bytes32 resultHash;
        uint8 outcome;
        bytes32 attestationId;
        uint64 issuedAt;
        uint64 expiresAt;
        uint64 verifierEpoch;
    }

    /// @notice What the relying (settlement) side expects the evidence to be.
    struct Expected {
        uint256 sourceChainId;
        address anchorContract;
        bytes32 anchorTxHash;
        uint256 anchorLogIndex;
        bytes32 batchIdHash;
        bytes32 batchRoot;
        bytes32 policyHash;
        bytes32 resultHash;
    }

    uint8 internal constant OUTCOME_UNSPECIFIED = 0;
    uint8 internal constant OUTCOME_VERIFIED = 1;
    uint8 internal constant OUTCOME_FAILED = 2;
    uint8 internal constant OUTCOME_MISSING = 3;

    string internal constant DOMAIN_NAME = "FidoMota M2 Evidence Attestation";
    string internal constant DOMAIN_VERSION = "1";

    string internal constant ATTESTATION_TYPE =
        "Attestation(uint256 sourceChainId,address anchorContract,bytes32 anchorTxHash,uint256 anchorLogIndex,"
        "bytes32 batchIdHash,bytes32 batchRoot,bytes32 policyHash,bytes32 resultHash,uint8 outcome,"
        "bytes32 attestationId,uint64 issuedAt,uint64 expiresAt,uint64 verifierEpoch)";

    bytes32 internal constant ATTESTATION_TYPEHASH = keccak256(bytes(ATTESTATION_TYPE));
    bytes32 internal constant DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");

    uint256 internal constant SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141;
    uint256 internal constant SECP256K1_HALF_N = 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;

    error InvalidSignatureLength(uint256 length);
    error InvalidSignatureV(uint8 v);
    error InvalidSignatureRS();
    error MalleableSignature();
    error InvalidSignatureRecovery();

    function domainSeparator(uint256 chainId, address verifyingContract) internal pure returns (bytes32) {
        return keccak256(
            abi.encode(
                DOMAIN_TYPEHASH,
                keccak256(bytes(DOMAIN_NAME)),
                keccak256(bytes(DOMAIN_VERSION)),
                chainId,
                verifyingContract
            )
        );
    }

    /// @dev EIP-712 encodeData: every member is a static type, so the encoding is the concatenation
    ///      of 32-byte words. It is split in two abi.encode calls (identical bytes) to stay within the
    ///      legacy-codegen stack limit with optimizer=false.
    function structHash(Attestation memory a) internal pure returns (bytes32) {
        bytes memory head = abi.encode(
            ATTESTATION_TYPEHASH,
            a.sourceChainId,
            a.anchorContract,
            a.anchorTxHash,
            a.anchorLogIndex,
            a.batchIdHash,
            a.batchRoot
        );
        bytes memory tail = abi.encode(
            a.policyHash, a.resultHash, a.outcome, a.attestationId, a.issuedAt, a.expiresAt, a.verifierEpoch
        );
        return keccak256(bytes.concat(head, tail));
    }

    function digest(bytes32 domainSep, bytes32 sHash) internal pure returns (bytes32) {
        return keccak256(abi.encodePacked(hex"1901", domainSep, sHash));
    }

    /// @notice 65-byte r||s||v only, v in {27,28}, 0<r<n, 0<s<=n/2, non-zero recovery.
    function recoverStrict(bytes32 d, bytes memory sig) internal pure returns (address signer) {
        if (sig.length != 65) revert InvalidSignatureLength(sig.length);
        bytes32 r;
        bytes32 s;
        uint8 v;
        assembly {
            r := mload(add(sig, 0x20))
            s := mload(add(sig, 0x40))
            v := byte(0, mload(add(sig, 0x60)))
        }
        if (v != 27 && v != 28) revert InvalidSignatureV(v);
        if (uint256(r) == 0 || uint256(r) >= SECP256K1_N || uint256(s) == 0) revert InvalidSignatureRS();
        if (uint256(s) > SECP256K1_HALF_N) revert MalleableSignature();
        signer = ecrecover(d, v, r, s);
        if (signer == address(0)) revert InvalidSignatureRecovery();
    }
}
