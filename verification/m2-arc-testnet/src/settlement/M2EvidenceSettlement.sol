// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

import {M2Attestation} from "../M2Attestation.sol";

/// @notice The fixed-token operations this contract performs. Strict bool return is a deliberate
///         simplification for the fixed Arc USDC interface, not a generic ERC-20 compatibility claim.
interface IM2SettlementToken {
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

/// @title M2EvidenceSettlement — M2 4-2 offline reference (ARCHIE spec v2.2).
/// @notice Direct payer deposit, verifier-signed evidence registration, permissionless release,
///         timeout refund and bounded evidence consumption (policy B: per payer/payee pair + content).
///         Non-upgradeable. No admin, pause, sweep, fee, dispute, rotate, payer signature or ERC-1271.
///         No evidence catalog and no policy allowlist: the contract checks an authenticated designated-
///         verifier signature against immutable deposit terms; it does NOT independently establish the
///         truth of the signed result. A valid signature from a dishonest designated verifier over a
///         structurally matching record is accepted (trust boundary, spec v2.2 §1-§2).
/// @dev    TESTNET REFERENCE ONLY. Not audited (4-3), not deployed, no real funds.
contract M2EvidenceSettlement {
    // ------------------------------------------------------------------ configuration
    /// @notice Arc Testnet chain and its USDC ERC-20 interface (6 decimals). The only production configuration.
    uint256 public constant ARC_TESTNET_CHAIN_ID = 5042002;
    address public constant ARC_TESTNET_USDC = 0x3600000000000000000000000000000000000000;
    uint8 public constant USDC_DECIMALS = 6;
    /// @notice Local in-process test chain (Foundry default). Only here may a labeled offline mock token be configured.
    uint256 public constant LOCAL_OFFLINE_TEST_CHAIN_ID = 31337;

    uint64 public constant VERIFIER_EPOCH = 1;
    uint64 public constant MAX_ATTESTATION_VALIDITY = 2592000; // 30 days, upper bound (v2.2)

    // ------------------------------------------------------------------ settlement typed data (spec §3-§4)
    string public constant SETTLEMENT_DOMAIN_NAME = "FidoMota M2 Settlement Evidence";
    string public constant SETTLEMENT_DOMAIN_VERSION = "2";
    string public constant SETTLEMENT_EVIDENCE_TYPE = "SettlementEvidence(bytes32 termsHash,bytes32 attestationHash)";
    bytes32 public constant SETTLEMENT_EVIDENCE_TYPEHASH = keccak256(bytes(SETTLEMENT_EVIDENCE_TYPE));

    bytes32 public constant TARGET_TAG = keccak256("FIDOMOTA_M2_TARGET_V1");
    bytes32 public constant CONTENT_TAG = keccak256("FIDOMOTA_M2_CONTENT_V1");
    bytes32 public constant USE_TAG = keccak256("FIDOMOTA_M2_CONSUMPTION_V1");
    bytes32 public constant TERMS_TAG = keccak256("FIDOMOTA_M2_SETTLEMENT_TERMS_V2");

    address public immutable TOKEN;

    // ------------------------------------------------------------------ state
    enum Status {
        NONE,
        DEPOSITED,
        PAYABLE,
        PAID,
        REFUNDED
    }

    /// @notice Stored states plus the derived REFUNDABLE (DEPOSITED and now > deadline).
    enum DerivedState {
        NONE,
        DEPOSITED,
        PAYABLE,
        PAID,
        REFUNDED,
        REFUNDABLE
    }

    struct Target {
        uint256 sourceChainId;
        address anchorContract;
        bytes32 anchorTxHash;
        uint256 anchorLogIndex;
        bytes32 batchIdHash;
        bytes32 batchRoot;
    }

    struct Deposit {
        Status status;
        uint64 deadline;
        address payer;
        address payee;
        address verifier;
        address token;
        uint256 amount;
        bytes32 policyHash;
        Target target;
        uint64 registeredAt;
        bytes32 attestationHash;
        bytes32 attestationId;
        bytes32 resultHash;
    }

    uint256 public lastDepositId; // deposit IDs start at 1; 0 is never a deposit
    uint256 public totalLocked; // sum of DEPOSITED and PAYABLE amounts
    mapping(uint256 => Deposit) internal _deposits;
    mapping(bytes32 => uint256) public activeDeposit; // consumptionKey => depositId holding the reservation
    mapping(bytes32 => bool) public consumed; // consumptionKey => evidence economically used

    uint256 private _lock = 1;

    // ------------------------------------------------------------------ events
    event Deposited(
        uint256 indexed depositId,
        address indexed payer,
        address indexed payee,
        address verifier,
        uint256 amount,
        uint64 deadline,
        bytes32 policyHash,
        bytes32 targetHash,
        bytes32 termsHash,
        bytes32 evidenceKey,
        bytes32 consumptionKey
    );
    event EvidenceRegistered(
        uint256 indexed depositId,
        bytes32 indexed consumptionKey,
        bytes32 attestationHash,
        bytes32 attestationId,
        bytes32 resultHash,
        uint64 registeredAt
    );
    event Released(uint256 indexed depositId, address indexed payee, uint256 amount);
    event Refunded(uint256 indexed depositId, address indexed payer, uint256 amount);

    // ------------------------------------------------------------------ errors
    error ZeroAddress();
    error UnsupportedDeploymentChain(uint256 chainId);
    error TokenNotApprovedForChain(uint256 chainId, address token);
    error Reentrancy();
    error ZeroAmount();
    error PayerIsPayee();
    error VerifierIsParty();
    error PartyIsSettlementContract();
    error InvalidTarget();
    error ZeroPolicyHash();
    error DeadlineNotInFuture();
    error ReservationActive(uint256 depositId);
    error EvidenceAlreadyConsumed();
    error InvalidStatus(uint256 depositId, Status status);
    error ReservationMismatch();
    error DeadlinePassed();
    error DeadlineNotPassed();
    error SourceChainMismatch();
    error AnchorContractMismatch();
    error AnchorTxMismatch();
    error AnchorLogIndexMismatch();
    error BatchIdMismatch();
    error BatchRootMismatch();
    error PolicyHashMismatch();
    error NotVerified(uint8 outcome);
    error InvalidVerifierEpoch(uint64 epoch);
    error InvalidValidityWindow();
    error ValidityTooLong(uint256 duration);
    error NotYetValid();
    error Expired();
    error ZeroResultHash();
    error ZeroAttestationId();
    error UnauthorizedSigner(address signer);
    error SignerIsParty();
    error TokenCallFailed();
    error TokenReturnInvalid();
    error BalanceDeltaMismatch();
    error InsufficientBacking();

    // ------------------------------------------------------------------ construction
    /// @param token_ Arc Testnet: must be ARC_TESTNET_USDC. Local test chain only: a labeled offline mock.
    constructor(address token_) {
        if (token_ == address(0)) revert ZeroAddress();
        if (block.chainid == ARC_TESTNET_CHAIN_ID) {
            if (token_ != ARC_TESTNET_USDC) revert TokenNotApprovedForChain(block.chainid, token_);
        } else if (block.chainid != LOCAL_OFFLINE_TEST_CHAIN_ID) {
            revert UnsupportedDeploymentChain(block.chainid);
        }
        TOKEN = token_;
    }

    modifier nonReentrant() {
        if (_lock != 1) revert Reentrancy();
        _lock = 2;
        _;
        _lock = 1;
    }

    // ------------------------------------------------------------------ mutating entrypoints
    /// @notice Payer = msg.sender. Terms are fixed here and never derived from later evidence.
    function deposit(
        address payee,
        address verifier,
        uint256 amount,
        uint64 deadline,
        bytes32 policyHash,
        Target calldata target
    ) external nonReentrant returns (uint256 depositId) {
        address payer = msg.sender;
        if (amount == 0) revert ZeroAmount();
        if (payee == address(0) || verifier == address(0)) revert ZeroAddress();
        if (payer == payee) revert PayerIsPayee();
        if (verifier == payer || verifier == payee) revert VerifierIsParty();
        if (payer == address(this) || payee == address(this)) revert PartyIsSettlementContract();
        if (
            target.sourceChainId == 0 || target.anchorContract == address(0) || target.anchorTxHash == bytes32(0)
                || target.batchIdHash == bytes32(0) || target.batchRoot == bytes32(0)
        ) revert InvalidTarget(); // anchorLogIndex 0 is permitted
        if (policyHash == bytes32(0)) revert ZeroPolicyHash(); // any nonzero policy; no allowlist
        if (deadline <= block.timestamp) revert DeadlineNotInFuture();

        bytes32 ck = consumptionKey(payer, payee, evidenceKey(target.sourceChainId, target.anchorContract, target.batchRoot));
        uint256 holder = activeDeposit[ck];
        if (holder != 0) revert ReservationActive(holder);
        if (consumed[ck]) revert EvidenceAlreadyConsumed();

        // effects
        depositId = ++lastDepositId;
        Deposit storage d = _deposits[depositId];
        d.status = Status.DEPOSITED;
        d.deadline = deadline;
        d.payer = payer;
        d.payee = payee;
        d.verifier = verifier;
        d.token = TOKEN;
        d.amount = amount;
        d.policyHash = policyHash;
        d.target = target;
        activeDeposit[ck] = depositId;
        totalLocked += amount;

        // interaction: exact pull, payer -amount, contract +amount
        _pullExact(payer, amount);
        _emitDeposited(depositId, d, ck);
    }

    /// @notice Anyone may submit; only the stored verifier's settlement signature over these terms is accepted.
    function registerEvidence(uint256 depositId, M2Attestation.Attestation calldata a, bytes calldata signature)
        external
        nonReentrant
    {
        Deposit storage d = _deposits[depositId];
        if (d.status != Status.DEPOSITED) revert InvalidStatus(depositId, d.status);
        bytes32 ck = _storedConsumptionKey(d);
        if (activeDeposit[ck] != depositId) revert ReservationMismatch();
        if (consumed[ck]) revert EvidenceAlreadyConsumed();
        if (block.timestamp > d.deadline) revert DeadlinePassed();

        _checkTargetAndPolicy(d, a);
        if (a.outcome != M2Attestation.OUTCOME_VERIFIED) revert NotVerified(a.outcome);
        if (a.verifierEpoch != VERIFIER_EPOCH) revert InvalidVerifierEpoch(a.verifierEpoch);
        if (a.expiresAt <= a.issuedAt) revert InvalidValidityWindow(); // ordering checked before subtraction
        if (a.expiresAt - a.issuedAt > MAX_ATTESTATION_VALIDITY) revert ValidityTooLong(a.expiresAt - a.issuedAt);
        if (block.timestamp < a.issuedAt) revert NotYetValid();
        if (block.timestamp >= a.expiresAt) revert Expired();
        if (a.resultHash == bytes32(0)) revert ZeroResultHash();
        if (a.attestationId == bytes32(0)) revert ZeroAttestationId();

        bytes32 attHash = M2Attestation.structHash(a);
        address signer = M2Attestation.recoverStrict(_settlementDigest(termsHashOf(depositId), attHash), signature);
        if (signer != d.verifier) revert UnauthorizedSigner(signer);
        if (signer == d.payer || signer == d.payee) revert SignerIsParty();

        // effects only (no external call): atomic consumption and PAYABLE
        consumed[ck] = true;
        delete activeDeposit[ck];
        d.status = Status.PAYABLE;
        d.registeredAt = uint64(block.timestamp);
        d.attestationHash = attHash;
        d.attestationId = a.attestationId;
        d.resultHash = a.resultHash;
        emit EvidenceRegistered(depositId, ck, attHash, a.attestationId, a.resultHash, uint64(block.timestamp));
    }

    /// @notice Anyone; PAYABLE only; no deadline, expiry or oracle recheck; fixed recipient = payee.
    function release(uint256 depositId) external nonReentrant {
        Deposit storage d = _deposits[depositId];
        if (d.status != Status.PAYABLE) revert InvalidStatus(depositId, d.status);
        d.status = Status.PAID;
        totalLocked -= d.amount;
        _pushExact(d.payee, d.amount);
        emit Released(depositId, d.payee, d.amount);
    }

    /// @notice Anyone; DEPOSITED and now > deadline only; fixed recipient = payer; never refunds PAYABLE.
    function refund(uint256 depositId) external nonReentrant {
        Deposit storage d = _deposits[depositId];
        if (d.status != Status.DEPOSITED) revert InvalidStatus(depositId, d.status);
        if (block.timestamp <= d.deadline) revert DeadlineNotPassed();
        bytes32 ck = _storedConsumptionKey(d);
        if (activeDeposit[ck] != depositId) revert ReservationMismatch();
        d.status = Status.REFUNDED;
        delete activeDeposit[ck]; // cleared without consuming: a later deposit may retry
        totalLocked -= d.amount;
        _pushExact(d.payer, d.amount);
        emit Refunded(depositId, d.payer, d.amount);
    }

    // ------------------------------------------------------------------ views and pure encoders
    function getDeposit(uint256 depositId) external view returns (Deposit memory) {
        return _deposits[depositId];
    }

    function statusOf(uint256 depositId) external view returns (Status) {
        return _deposits[depositId].status;
    }

    function derivedStateOf(uint256 depositId) external view returns (DerivedState) {
        Deposit storage d = _deposits[depositId];
        if (d.status == Status.DEPOSITED && block.timestamp > d.deadline) return DerivedState.REFUNDABLE;
        return DerivedState(uint8(d.status));
    }

    function isProductionConfiguration() external view returns (bool) {
        return block.chainid == ARC_TESTNET_CHAIN_ID && TOKEN == ARC_TESTNET_USDC;
    }

    function targetHash(Target memory t) public pure returns (bytes32) {
        return keccak256(
            abi.encode(
                TARGET_TAG, t.sourceChainId, t.anchorContract, t.anchorTxHash, t.anchorLogIndex, t.batchIdHash, t.batchRoot
            )
        );
    }

    function evidenceKey(uint256 sourceChainId, address anchorContract, bytes32 batchRoot) public pure returns (bytes32) {
        return keccak256(abi.encode(CONTENT_TAG, sourceChainId, anchorContract, batchRoot));
    }

    function consumptionKey(address payer, address payee, bytes32 evidenceKey_) public pure returns (bytes32) {
        return keccak256(abi.encode(USE_TAG, payer, payee, evidenceKey_));
    }

    /// @notice termsHash recomputed from storage (spec §4). All 12 members are static, so the two abi.encode
    ///         halves concatenate to exactly abi.encode(all 12) (split only for the legacy-codegen stack limit).
    function termsHashOf(uint256 depositId) public view returns (bytes32) {
        Deposit storage d = _deposits[depositId];
        bytes memory head = abi.encode(TERMS_TAG, block.chainid, address(this), depositId, d.payer, d.payee);
        bytes memory tail = abi.encode(d.token, d.amount, d.deadline, targetHash(d.target), d.policyHash, d.verifier);
        return keccak256(bytes.concat(head, tail));
    }

    function settlementDomainSeparator() public view returns (bytes32) {
        return keccak256(
            abi.encode(
                M2Attestation.DOMAIN_TYPEHASH,
                keccak256(bytes(SETTLEMENT_DOMAIN_NAME)),
                keccak256(bytes(SETTLEMENT_DOMAIN_VERSION)),
                block.chainid,
                address(this)
            )
        );
    }

    function settlementStructHash(bytes32 termsHash_, bytes32 attestationHash_) public pure returns (bytes32) {
        return keccak256(abi.encode(SETTLEMENT_EVIDENCE_TYPEHASH, termsHash_, attestationHash_));
    }

    function attestationHashOf(M2Attestation.Attestation calldata a) external pure returns (bytes32) {
        return M2Attestation.structHash(a);
    }

    function settlementDigestOf(uint256 depositId, M2Attestation.Attestation calldata a) external view returns (bytes32) {
        return _settlementDigest(termsHashOf(depositId), M2Attestation.structHash(a));
    }

    // ------------------------------------------------------------------ internals
    function _settlementDigest(bytes32 termsHash_, bytes32 attestationHash_) internal view returns (bytes32) {
        return M2Attestation.digest(settlementDomainSeparator(), settlementStructHash(termsHash_, attestationHash_));
    }

    function _storedConsumptionKey(Deposit storage d) internal view returns (bytes32) {
        return consumptionKey(d.payer, d.payee, evidenceKey(d.target.sourceChainId, d.target.anchorContract, d.target.batchRoot));
    }

    function _checkTargetAndPolicy(Deposit storage d, M2Attestation.Attestation calldata a) internal view {
        Target storage t = d.target;
        if (a.sourceChainId != t.sourceChainId) revert SourceChainMismatch();
        if (a.anchorContract != t.anchorContract) revert AnchorContractMismatch();
        if (a.anchorTxHash != t.anchorTxHash) revert AnchorTxMismatch();
        if (a.anchorLogIndex != t.anchorLogIndex) revert AnchorLogIndexMismatch();
        if (a.batchIdHash != t.batchIdHash) revert BatchIdMismatch();
        if (a.batchRoot != t.batchRoot) revert BatchRootMismatch();
        if (a.policyHash != d.policyHash) revert PolicyHashMismatch();
    }

    function _emitDeposited(uint256 depositId, Deposit storage d, bytes32 ck) internal {
        emit Deposited(
            depositId,
            d.payer,
            d.payee,
            d.verifier,
            d.amount,
            d.deadline,
            d.policyHash,
            targetHash(d.target),
            termsHashOf(depositId),
            evidenceKey(d.target.sourceChainId, d.target.anchorContract, d.target.batchRoot),
            ck
        );
    }

    /// @dev strict: call must succeed and return exactly one 32-byte word equal to 1 (true).
    function _callToken(bytes memory data) internal {
        (bool ok, bytes memory ret) = TOKEN.call(data);
        if (!ok) revert TokenCallFailed();
        if (ret.length != 32 || abi.decode(ret, (uint256)) != 1) revert TokenReturnInvalid();
    }

    function _balance(address who) internal view returns (uint256) {
        return IM2SettlementToken(TOKEN).balanceOf(who);
    }

    function _pullExact(address from, uint256 amount) internal {
        uint256 fromBefore = _balance(from);
        uint256 selfBefore = _balance(address(this));
        _callToken(abi.encodeCall(IM2SettlementToken.transferFrom, (from, address(this), amount)));
        uint256 fromAfter = _balance(from);
        uint256 selfAfter = _balance(address(this));
        if (fromAfter > fromBefore || fromBefore - fromAfter != amount) revert BalanceDeltaMismatch();
        if (selfAfter < selfBefore || selfAfter - selfBefore != amount) revert BalanceDeltaMismatch();
        if (selfAfter < totalLocked) revert InsufficientBacking();
    }

    function _pushExact(address to, uint256 amount) internal {
        uint256 toBefore = _balance(to);
        uint256 selfBefore = _balance(address(this));
        _callToken(abi.encodeCall(IM2SettlementToken.transfer, (to, amount)));
        uint256 toAfter = _balance(to);
        uint256 selfAfter = _balance(address(this));
        if (selfAfter > selfBefore || selfBefore - selfAfter != amount) revert BalanceDeltaMismatch();
        if (toAfter < toBefore || toAfter - toBefore != amount) revert BalanceDeltaMismatch();
        if (selfAfter < totalLocked) revert InsufficientBacking();
    }
}
