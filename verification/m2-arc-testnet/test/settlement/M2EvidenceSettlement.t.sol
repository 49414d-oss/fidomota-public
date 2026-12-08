// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

import {TestBase} from "../utils/Vm.sol";
import {M2Vectors} from "../generated/M2Vectors.sol";
import {M2Attestation} from "../../src/M2Attestation.sol";
import {M2EvidenceSettlement as S} from "../../src/settlement/M2EvidenceSettlement.sol";
import {MockSettlementToken as T} from "./M2SettlementMocks.sol";
import {M2SettlementVectors as SV} from "./generated/M2SettlementVectors.sol";
import {M2SettlementVmExtra} from "./M2SettlementVmExtra.sol";

/// @notice M2 4-2 offline acceptance tests (ARCHIE spec v2.2 §7). Test names carry the requirement ID
///         (A<§7 item>_<n>). Local chain 31337, LABELED OFFLINE MOCK TOKEN (not Arc USDC), public-label
///         TEST-ONLY keys, time-warp only inside this offline suite. Fixed E6c evidence timestamps are never
///         changed; synthetic attestation variants are explicitly labeled and are never authentic M1 evidence.
contract M2EvidenceSettlementTest is TestBase {
    S internal s;
    T internal token;

    uint256 internal pkVerifier;
    uint256 internal pkUnauth;
    uint256 internal pkRotated;
    uint256 internal pkPayer;
    uint256 internal pkPayee;
    address internal verifier;
    address internal payer;
    address internal payee;
    address internal payer2;
    address internal payee2;
    address internal relayer;

    uint64 internal constant ISSUED = 1795422805; // E6c fixed issuedAt (2026-11-23 08:33:25 UTC)
    uint64 internal constant EXPIRES = 1798014805; // E6c fixed expiresAt (2026-12-23 08:33:25 UTC, exclusive)
    uint64 internal constant T_DEPOSIT = ISSUED + 3600;
    uint256 internal constant FUND = 1_000_000_000_000; // 1,000,000.000000 mock units (6 decimals)
    string internal constant NON_E6C_POLICY_LABEL = "FIDOMOTA-M2-4-2-SYNTHETIC-NON-E6C-POLICY-STRUCTURAL-TEST-ONLY";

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

    function setUp() public {
        vm.chainId(31337);
        vm.warp(T_DEPOSIT);
        token = new T(); // CREATE nonce 1
        s = new S(address(token)); // CREATE nonce 2
        pkVerifier = uint256(keccak256(bytes(M2Vectors.LABEL_DESIGNATED_VERIFIER)));
        pkUnauth = uint256(keccak256(bytes(M2Vectors.LABEL_UNAUTHORIZED)));
        pkRotated = uint256(keccak256(bytes(M2Vectors.LABEL_ROTATED_VERIFIER)));
        pkPayer = uint256(keccak256(bytes(M2Vectors.LABEL_PAYER)));
        pkPayee = uint256(keccak256(bytes("FIDOMOTA-M2-4-2-TEST-ONLY-PAYEE-KEY-V1")));
        verifier = vm.addr(pkVerifier);
        payer = vm.addr(pkPayer);
        payee = vm.addr(pkPayee);
        payer2 = vm.addr(uint256(keccak256(bytes("FIDOMOTA-M2-4-2-TEST-ONLY-PAYER2-KEY-V1"))));
        payee2 = vm.addr(uint256(keccak256(bytes("FIDOMOTA-M2-4-2-TEST-ONLY-PAYEE2-KEY-V1"))));
        relayer = vm.addr(uint256(keccak256(bytes("FIDOMOTA-M2-4-2-TEST-ONLY-RELAYER-KEY-V1"))));
        _fund(payer);
        _fund(payer2);
        _fund(payee);
    }

    // ================================================================== helpers
    function _fund(address who) internal {
        token.mint(who, FUND);
        vm.prank(who);
        token.approve(address(s), type(uint256).max);
    }

    function _party(string memory role, uint256 i) internal pure returns (address a) {
        a = vm.addr(uint256(keccak256(abi.encode("FIDOMOTA-M2-4-2-TEST-ONLY-PARTY", role, i))));
    }

    function _t(M2Attestation.Attestation memory a) internal pure returns (S.Target memory t) {
        t = S.Target(a.sourceChainId, a.anchorContract, a.anchorTxHash, a.anchorLogIndex, a.batchIdHash, a.batchRoot);
    }

    function _depFull(address p, address q, address v, uint256 amt, uint64 dl, bytes32 pol, S.Target memory t)
        internal
        returns (uint256 id)
    {
        vm.prank(p);
        id = s.deposit(q, v, amt, dl, pol, t);
    }

    function _depVec(address p, address q, SV.SVector memory x) internal returns (uint256) {
        return _depFull(p, q, verifier, x.amount, x.deadline, x.policyHash, _t(x.att));
    }

    /// deep copy (a memory-to-memory struct assignment would alias the vector)
    function _cp(M2Attestation.Attestation memory a) internal pure returns (M2Attestation.Attestation memory) {
        return abi.decode(abi.encode(a), (M2Attestation.Attestation));
    }

    function _sig(SV.SVector memory x) internal pure returns (bytes memory) {
        return abi.encodePacked(x.r, x.s, x.v);
    }

    function _signDigest(uint256 pk, bytes32 d) internal pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 ss) = vm.sign(pk, d);
        return abi.encodePacked(r, ss, v);
    }

    function _signFor(uint256 pk, uint256 id, M2Attestation.Attestation memory a) internal view returns (bytes memory) {
        return _signDigest(pk, s.settlementDigestOf(id, a));
    }

    function _rec(bytes32 d, bytes memory sig) internal pure returns (address) {
        bytes32 r;
        bytes32 ss;
        uint8 v;
        assembly {
            r := mload(add(sig, 0x20))
            ss := mload(add(sig, 0x40))
            v := byte(0, mload(add(sig, 0x60)))
        }
        return ecrecover(d, v, r, ss);
    }

    function _reg(uint256 id, M2Attestation.Attestation memory a, bytes memory sig) internal {
        vm.prank(relayer);
        s.registerEvidence(id, a, sig);
    }

    function _fails(address target, bytes memory data, bytes memory err, string memory m) internal {
        (bool ok, bytes memory ret) = target.call(data);
        assertTrue(!ok, string.concat(m, " (call succeeded)"));
        assertEq(keccak256(ret), keccak256(err), string.concat(m, " (revert data)"));
    }

    function _regFails(uint256 id, M2Attestation.Attestation memory a, bytes memory sig, bytes memory err, string memory m)
        internal
    {
        _fails(address(s), abi.encodeCall(S.registerEvidence, (id, a, sig)), err, m);
    }

    /// UnauthorizedSigner(recovered) where recovered is computed independently for this deposit/attestation
    function _regFailsSigner(uint256 id, M2Attestation.Attestation memory a, bytes memory sig, string memory m) internal {
        address r = _rec(s.settlementDigestOf(id, a), sig);
        _regFails(id, a, sig, abi.encodeWithSelector(S.UnauthorizedSigner.selector, r), m);
    }

    /// deposit calldata
    function _dd(address q, address v, uint256 amt, uint64 dl, bytes32 pol, S.Target memory t)
        internal
        pure
        returns (bytes memory)
    {
        return abi.encodeCall(S.deposit, (q, v, amt, dl, pol, t));
    }

    function _depFails(address p, bytes memory data, bytes memory err, string memory m) internal {
        vm.prank(p);
        _fails(address(s), data, err, m);
    }

    function _e(bytes4 sel) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(sel);
    }

    function _st(uint256 id, S.Status st) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(S.InvalidStatus.selector, id, st);
    }

    function _status(uint256 id) internal view returns (uint256) {
        return uint256(uint8(s.statusOf(id)));
    }

    function _ck(address p, address q, M2Attestation.Attestation memory a) internal view returns (bytes32) {
        return s.consumptionKey(p, q, s.evidenceKey(a.sourceChainId, a.anchorContract, a.batchRoot));
    }

    /// sum over all deposits of DEPOSITED/PAYABLE amounts (independent recount of totalLocked)
    function _lockedRecount() internal view returns (uint256 sum) {
        for (uint256 i = 1; i <= s.lastDepositId(); i++) {
            S.Deposit memory d = s.getDeposit(i);
            if (d.status == S.Status.DEPOSITED || d.status == S.Status.PAYABLE) sum += d.amount;
        }
    }

    function _invariants(string memory m) internal view {
        assertEq(s.totalLocked(), _lockedRecount(), string.concat(m, ": totalLocked == recount"));
        assertTrue(token.balanceOf(address(s)) >= s.totalLocked(), string.concat(m, ": balance >= totalLocked"));
    }

    /// labeled SYNTHETIC structural attestation: E6c vector 0 fields with a replaced window/policy/target
    function _synth(uint64 issuedAt, uint64 expiresAt) internal pure returns (M2Attestation.Attestation memory a) {
        a = M2Vectors.get(0).att;
        a.issuedAt = issuedAt;
        a.expiresAt = expiresAt;
    }

    struct Snap {
        uint256 lastId;
        uint256 locked;
        uint256 balS;
        uint256 balPayer;
        uint256 balPayee;
        uint256 status1;
        uint256 active;
        bool consumed;
    }

    function _snap(bytes32 ck) internal view returns (Snap memory x) {
        x.lastId = s.lastDepositId();
        x.locked = s.totalLocked();
        x.balS = token.balanceOf(address(s));
        x.balPayer = token.balanceOf(payer);
        x.balPayee = token.balanceOf(payee);
        x.status1 = _status(1);
        x.active = s.activeDeposit(ck);
        x.consumed = s.consumed(ck);
    }

    function _sameSnap(Snap memory a, Snap memory b, string memory m) internal pure {
        assertEq(keccak256(abi.encode(a)), keccak256(abi.encode(b)), string.concat(m, ": full rollback"));
    }

    // ================================================================== §7.1
    /// A1_01 deposit / register (producer-issued Python signatures) / permissionless release, anchors 1..3
    function test_A1_01_depositRegisterReleaseProducerVectors() public {
        for (uint256 i = 0; i < SV.count(); i++) {
            SV.SVector memory x = SV.get(i);
            assertEq(_depVec(payer, payee, x), x.depositId, "A1_01 deposit id order");
        }
        assertEq(s.totalLocked(), 42_500_000, "A1_01 locked");
        vm.warp(SV.get(0).observedAt);
        for (uint256 i = 0; i < SV.count(); i++) {
            SV.SVector memory x = SV.get(i);
            _reg(x.depositId, x.att, _sig(x));
            assertEq(_status(x.depositId), uint256(S.Status.PAYABLE), "A1_01 PAYABLE");
            assertTrue(s.consumed(x.consumptionKey), "A1_01 consumed");
            assertEq(s.activeDeposit(x.consumptionKey), 0, "A1_01 reservation cleared");
            S.Deposit memory d = s.getDeposit(x.depositId);
            assertEq(d.attestationHash, x.attestationHash, "A1_01 stored attestationHash");
            assertEq(d.attestationId, x.att.attestationId, "A1_01 stored attestationId");
            assertEq(d.resultHash, x.att.resultHash, "A1_01 stored resultHash");
            assertEq(uint256(d.registeredAt), uint256(x.observedAt), "A1_01 registeredAt");
        }
        for (uint256 i = 0; i < SV.count(); i++) {
            SV.SVector memory x = SV.get(i);
            uint256 before = token.balanceOf(payee);
            vm.prank(relayer);
            s.release(x.depositId);
            assertEq(token.balanceOf(payee) - before, x.amount, "A1_01 payee +amount");
            assertEq(_status(x.depositId), uint256(S.Status.PAID), "A1_01 PAID");
            _invariants("A1_01");
        }
        assertEq(s.totalLocked(), 0, "A1_01 all released");
        assertEq(token.balanceOf(address(s)), 0, "A1_01 contract empty");
    }

    /// A1_02 genuine STRICT MISSING and labeled synthetic FAILED/UNSPECIFIED/out-of-range outcomes are rejected
    ///       even with a valid designated-verifier signature; then permissionless timeout refund.
    function test_A1_02_missingFailedRejectedThenTimeoutRefund() public {
        M2Attestation.Attestation memory a = M2Vectors.get(3).att; // actual fixed STRICT anchor1 = MISSING
        assertEq(uint256(a.outcome), 3, "A1_02 genuine STRICT outcome MISSING");
        uint64 dl = SV.get(0).deadline;
        uint256 id = _depFull(payer, payee, verifier, 5_000_000, dl, a.policyHash, _t(a));
        vm.warp(SV.get(0).observedAt);
        _regFails(id, a, _signFor(pkVerifier, id, a), abi.encodeWithSelector(S.NotVerified.selector, uint8(3)), "A1_02 MISSING");
        uint8[3] memory bad = [uint8(2), uint8(0), uint8(4)]; // FAILED (labeled synthetic), UNSPECIFIED, out of range
        for (uint256 i = 0; i < 3; i++) {
            a.outcome = bad[i];
            _regFails(id, a, _signFor(pkVerifier, id, a), abi.encodeWithSelector(S.NotVerified.selector, bad[i]), "A1_02 outcome");
        }
        assertEq(_status(id), uint256(S.Status.DEPOSITED), "A1_02 still DEPOSITED");
        assertEq(uint256(uint8(s.derivedStateOf(id))), uint256(S.DerivedState.DEPOSITED), "A1_02 not yet refundable");
        vm.warp(uint256(dl) + 1);
        assertEq(uint256(uint8(s.derivedStateOf(id))), uint256(S.DerivedState.REFUNDABLE), "A1_02 REFUNDABLE derived");
        uint256 before = token.balanceOf(payer);
        vm.prank(relayer);
        s.refund(id);
        assertEq(token.balanceOf(payer) - before, 5_000_000, "A1_02 payer refunded");
        assertEq(_status(id), uint256(S.Status.REFUNDED), "A1_02 REFUNDED");
        bytes32 ck = _ck(payer, payee, a);
        assertTrue(!s.consumed(ck) && s.activeDeposit(ck) == 0, "A1_02 not consumed, reservation cleared");
        _invariants("A1_02");
    }

    /// A1_03 release after timely registration despite later attestation expiry and deadline; no recheck
    function test_A1_03_releaseAfterExpiryAndDeadlineNoRecheck() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        _reg(id, x.att, _sig(x));
        vm.warp(uint256(EXPIRES) + 10 days); // > deadline and >= expiresAt
        _fails(address(s), abi.encodeCall(S.refund, (id)), _st(id, S.Status.PAYABLE), "A1_03 never refund PAYABLE");
        vm.prank(relayer);
        s.release(id);
        assertEq(_status(id), uint256(S.Status.PAID), "A1_03 PAID after expiry");
    }

    /// A1_04 no second payer approval: anyone registers, anyone releases; payer makes exactly one call (deposit)
    function test_A1_04_noSecondPayerApproval() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        vm.prank(payee); // even the payee may submit; signature is the only gate
        s.registerEvidence(id, x.att, _sig(x));
        vm.prank(_party("stranger", 1));
        s.release(id);
        assertEq(_status(id), uint256(S.Status.PAID), "A1_04 released without payer action");
    }

    /// A1_05 required events with exact fields
    function test_A1_05_eventsEmitted() public {
        SV.SVector memory x = SV.get(0);
        M2SettlementVmExtra ext = M2SettlementVmExtra(address(vm));
        ext.expectEmit(address(s));
        emit Deposited(1, payer, payee, verifier, x.amount, x.deadline, x.policyHash, x.targetHash, x.termsHash, x.evidenceKey, x.consumptionKey);
        _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        ext.expectEmit(address(s));
        emit EvidenceRegistered(1, x.consumptionKey, x.attestationHash, x.att.attestationId, x.att.resultHash, x.observedAt);
        _reg(1, x.att, _sig(x));
        ext.expectEmit(address(s));
        emit Released(1, payee, x.amount);
        s.release(1);
        SV.SVector memory y = SV.get(1);
        uint256 id2 = _depVec(payer, payee, y);
        vm.warp(uint256(y.deadline) + 1);
        ext.expectEmit(address(s));
        emit Refunded(id2, payer, y.amount);
        s.refund(id2);
    }

    // ================================================================== §7.2
    /// A2_01 cross-deposit replay and every immutable term: the vector signature binds deposit 1's exact terms
    function test_A2_01_wrongDepositOrTermsRejected() public {
        SV.SVector memory x = SV.get(0);
        S.Target memory t = _t(x.att);
        // each deposit differs from the vector's deposit-1 terms in one term (fresh pairs keep reservations apart)
        uint256[4] memory ids;
        ids[0] = _depFull(payer, payee, verifier, x.amount + 1, x.deadline, x.policyHash, t); // amount
        ids[1] = _depFull(payer2, payee, verifier, x.amount, x.deadline, x.policyHash, t); // payer + depositId
        ids[2] = _depFull(payer, payee2, verifier, x.amount, x.deadline, x.policyHash, t); // payee + depositId
        _fund(_party("p", 4));
        ids[3] = _depFull(_party("p", 4), payee, verifier, x.amount, x.deadline + 1, x.policyHash, t); // deadline
        vm.warp(x.observedAt);
        for (uint256 i = 0; i < 4; i++) {
            _regFailsSigner(ids[i], x.att, _sig(x), "A2_01 term/replay");
        }
        {
            // verifier term: a deposit naming another verifier rejects the designated signature
            _fund(_party("p", 5));
            uint256 a5 = _depFull(_party("p", 5), payee, vm.addr(pkRotated), x.amount, x.deadline, x.policyHash, t);
            _regFails(a5, x.att, _signFor(pkVerifier, a5, x.att), abi.encodeWithSelector(S.UnauthorizedSigner.selector, verifier), "A2_01 verifier term");
        }
        // and the correct per-deposit signature works (control)
        _reg(ids[1], x.att, _signFor(pkVerifier, ids[1], x.att));
        assertEq(_status(ids[1]), uint256(S.Status.PAYABLE), "A2_01 control");
    }

    /// A2_02 wrong domain name/version, wrong chain, wrong contract, E6c attestation-domain signature
    function test_A2_02_wrongDomainChainContractRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        {
            bytes32 sh = s.settlementStructHash(s.termsHashOf(id), x.attestationHash);
            bytes32[5] memory ds = [
                _dom("FidoMota M2 Settlement Evidence", "1", block.chainid, address(s)), // old version
                _dom("FidoMota M2 Evidence Attestation", "2", block.chainid, address(s)), // attestation name
                _dom("FidoMota M2 Settlement Evidence", "2", 5042002, address(s)), // other chain
                _dom("FidoMota M2 Settlement Evidence", "2", block.chainid, address(token)), // other contract
                M2Attestation.domainSeparator(block.chainid, address(s)) // existing E6c attestation domain
            ];
            for (uint256 i = 0; i < 5; i++) {
                _regFailsSigner(id, x.att, _signDigest(pkVerifier, M2Attestation.digest(ds[i], sh)), "A2_02 domain");
            }
        }
        {
            // the E6c attestation signature itself (attestation domain, no terms) is not a settlement signature
            M2Vectors.Vector memory e = M2Vectors.get(0);
            _regFailsSigner(id, x.att, abi.encodePacked(e.r, e.s, e.v), "A2_02 E6c sig");
        }
        _otherDeploymentRejects(x);
        // other chain at runtime: same contract, chainid changed -> vector signature fails
        vm.chainId(5042002);
        _regFailsSigner(id, x.att, _sig(x), "A2_02 other chain");
        vm.chainId(31337);
        _reg(id, x.att, _sig(x));
        assertEq(_status(id), uint256(S.Status.PAYABLE), "A2_02 control on the right chain");
    }

    /// other deployment (other verifyingContract): same terms, the vector signature fails there
    function _otherDeploymentRejects(SV.SVector memory x) internal {
        S s2 = new S(address(token));
        vm.prank(payer);
        token.approve(address(s2), type(uint256).max);
        vm.prank(payer);
        uint256 id2 = s2.deposit(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att));
        bytes memory vsig = _sig(x);
        address r = _rec(s2.settlementDigestOf(id2, x.att), vsig);
        _fails(address(s2), abi.encodeCall(S.registerEvidence, (id2, x.att, vsig)),
            abi.encodeWithSelector(S.UnauthorizedSigner.selector, r), "A2_02 other contract");
    }

    function _dom(string memory n, string memory v, uint256 cid, address c) internal pure returns (bytes32) {
        return keccak256(abi.encode(M2Attestation.DOMAIN_TYPEHASH, keccak256(bytes(n)), keccak256(bytes(v)), cid, c));
    }

    /// A2_03 each target field and the policy must equal stored terms, even with a fresh valid signature
    function test_A2_03_eachTargetFieldAndPolicyMismatch() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        bytes4[7] memory errs = [
            S.SourceChainMismatch.selector,
            S.AnchorContractMismatch.selector,
            S.AnchorTxMismatch.selector,
            S.AnchorLogIndexMismatch.selector,
            S.BatchIdMismatch.selector,
            S.BatchRootMismatch.selector,
            S.PolicyHashMismatch.selector
        ];
        for (uint256 i = 0; i < 7; i++) {
            M2Attestation.Attestation memory a = _cp(x.att);
            if (i == 0) a.sourceChainId += 1;
            if (i == 1) a.anchorContract = address(uint160(a.anchorContract) ^ 1);
            if (i == 2) a.anchorTxHash = M2Vectors.get(1).att.anchorTxHash;
            if (i == 3) a.anchorLogIndex += 1;
            if (i == 4) a.batchIdHash = M2Vectors.get(1).att.batchIdHash;
            if (i == 5) a.batchRoot = M2Vectors.get(1).att.batchRoot;
            if (i == 6) a.policyHash = M2Vectors.POLICY_HASH_STRICT; // stored policy REDUCED
            _regFails(id, a, _signFor(pkVerifier, id, a), _e(errs[i]), "A2_03 field");
        }
        assertEq(_status(id), uint256(S.Status.DEPOSITED), "A2_03 unchanged");
    }

    /// A2_04 the old signature fails after any change of resultHash / attestationId / outcome / epoch / time
    function test_A2_04_oldSignatureAfterFieldChangeRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        bytes memory old = _sig(x);
        for (uint256 i = 0; i < 4; i++) {
            M2Attestation.Attestation memory a = _cp(x.att);
            if (i == 0) a.resultHash = M2Vectors.UPGRADED_RESULT_HASH_ANCHOR1; // E6c forgery negative control
            if (i == 1) a.attestationId = keccak256("other attestation id");
            if (i == 2) a.issuedAt += 1;
            if (i == 3) a.expiresAt -= 1;
            _regFailsSigner(id, a, old, "A2_04 changed field");
        }
        // epoch: a signature made over epoch 2 does not authorize the epoch-1 record
        M2Attestation.Attestation memory e2 = _cp(x.att);
        e2.verifierEpoch = 2;
        bytes memory sigE2 = _signFor(pkVerifier, id, e2);
        _regFailsSigner(id, x.att, sigE2, "A2_04 epoch");
        _regFails(id, e2, sigE2, abi.encodeWithSelector(S.InvalidVerifierEpoch.selector, uint64(2)), "A2_04 epoch 2 itself");
        // outcome: genuine MISSING signed, presented as VERIFIED
        M2Attestation.Attestation memory m = M2Vectors.get(3).att;
        uint256 idS = _depFull(payer2, payee, verifier, 1_000_000, x.deadline, m.policyHash, _t(m));
        bytes memory sigM = _signFor(pkVerifier, idS, m);
        m.outcome = 1;
        _regFailsSigner(idS, m, sigM, "A2_04 outcome");
        _reg(id, x.att, old);
        assertEq(_status(id), uint256(S.Status.PAYABLE), "A2_04 control");
    }

    /// A2_05 malformed / high-s / off-curve / wrong-signer signatures
    function test_A2_05_malformedHighSAndWrongSignerRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        uint256 n = M2Attestation.SECP256K1_N;
        _regFails(id, x.att, "", abi.encodeWithSelector(M2Attestation.InvalidSignatureLength.selector, uint256(0)), "len0");
        _regFails(id, x.att, abi.encodePacked(x.r, x.s), abi.encodeWithSelector(M2Attestation.InvalidSignatureLength.selector, uint256(64)), "len64");
        _regFails(id, x.att, abi.encodePacked(x.r, x.s, x.v, uint8(0)), abi.encodeWithSelector(M2Attestation.InvalidSignatureLength.selector, uint256(66)), "len66");
        _regFails(id, x.att, abi.encodePacked(x.r, x.s, uint8(1)), abi.encodeWithSelector(M2Attestation.InvalidSignatureV.selector, uint8(1)), "v1");
        _regFails(id, x.att, abi.encodePacked(x.r, x.s, uint8(29)), abi.encodeWithSelector(M2Attestation.InvalidSignatureV.selector, uint8(29)), "v29");
        _regFails(id, x.att, abi.encodePacked(bytes32(0), x.s, x.v), _e(M2Attestation.InvalidSignatureRS.selector), "r0");
        _regFails(id, x.att, abi.encodePacked(bytes32(n), x.s, x.v), _e(M2Attestation.InvalidSignatureRS.selector), "r=n");
        _regFails(id, x.att, abi.encodePacked(x.r, bytes32(0), x.v), _e(M2Attestation.InvalidSignatureRS.selector), "s0");
        uint8 flipped = x.v == 27 ? 28 : 27;
        _regFails(id, x.att, abi.encodePacked(x.r, bytes32(n - uint256(x.s)), flipped), _e(M2Attestation.MalleableSignature.selector), "high-s twin");
        _regFails(id, x.att, abi.encodePacked(M2Vectors.OFF_CURVE_R, x.s, x.v), _e(M2Attestation.InvalidSignatureRecovery.selector), "off-curve r");
        uint256[3] memory wrong = [pkUnauth, pkPayer, pkPayee];
        for (uint256 i = 0; i < 3; i++) {
            _regFails(id, x.att, _signFor(wrong[i], id, x.att), abi.encodeWithSelector(S.UnauthorizedSigner.selector, vm.addr(wrong[i])), "wrong signer");
        }
        assertEq(_status(id), uint256(S.Status.DEPOSITED), "A2_05 unchanged");
    }

    /// A2_06 verifier must differ from payer and payee (so the recovered signer can never be a party)
    function test_A2_06_verifierEqualsPayerOrPayeeRejected() public {
        S.Target memory t = _t(SV.get(0).att);
        uint64 dl = SV.get(0).deadline;
        bytes32 pol = SV.get(0).policyHash;
        _depFails(payer, _dd(payee, payer, 1, dl, pol, t), _e(S.VerifierIsParty.selector), "verifier=payer");
        _depFails(payer, _dd(payee, payee, 1, dl, pol, t), _e(S.VerifierIsParty.selector), "verifier=payee");
        assertEq(s.lastDepositId(), 0, "A2_06 nothing created");
    }

    /// A2_07 invalid / zero / self inputs at deposit; logIndex 0 allowed
    function test_A2_07_invalidZeroAndSelfInputsRejected() public {
        SV.SVector memory x = SV.get(0);
        S.Target memory t = _t(x.att);
        uint64 dl = x.deadline;
        bytes32 pol = x.policyHash;
        _depFails(payer, _dd(payee, verifier, 0, dl, pol, t), _e(S.ZeroAmount.selector), "amount 0");
        _depFails(payer, _dd(address(0), verifier, 1, dl, pol, t), _e(S.ZeroAddress.selector), "payee 0");
        _depFails(payer, _dd(payee, address(0), 1, dl, pol, t), _e(S.ZeroAddress.selector), "verifier 0");
        _depFails(payer, _dd(payer, verifier, 1, dl, pol, t), _e(S.PayerIsPayee.selector), "payer=payee");
        _depFails(payer, _dd(address(s), verifier, 1, dl, pol, t), _e(S.PartyIsSettlementContract.selector), "payee=contract");
        _depFails(address(s), _dd(payee, verifier, 1, dl, pol, t), _e(S.PartyIsSettlementContract.selector), "payer=contract");
        _depFails(payer, _dd(payee, verifier, 1, dl, bytes32(0), t), _e(S.ZeroPolicyHash.selector), "policy 0");
        _depFails(payer, _dd(payee, verifier, 1, uint64(block.timestamp), pol, t), _e(S.DeadlineNotInFuture.selector), "deadline=now");
        _depFails(payer, _dd(payee, verifier, 1, uint64(block.timestamp - 1), pol, t), _e(S.DeadlineNotInFuture.selector), "deadline<now");
        for (uint256 i = 0; i < 5; i++) {
            S.Target memory z = _t(x.att);
            if (i == 0) z.sourceChainId = 0;
            if (i == 1) z.anchorContract = address(0);
            if (i == 2) z.anchorTxHash = bytes32(0);
            if (i == 3) z.batchIdHash = bytes32(0);
            if (i == 4) z.batchRoot = bytes32(0);
            _depFails(payer, _dd(payee, verifier, 1, dl, pol, z), _e(S.InvalidTarget.selector), "zero target field");
        }
        assertEq(s.lastDepositId(), 0, "A2_07 nothing created");
        assertEq(s.totalLocked(), 0, "A2_07 nothing locked");
        S.Target memory li0 = _t(x.att);
        li0.anchorLogIndex = 0;
        assertEq(_depFull(payer, payee, verifier, 1, dl, pol, li0), 1, "A2_07 logIndex 0 permitted");
    }

    /// A2_08 zero resultHash / attestationId rejected even when signed
    function test_A2_08_zeroResultHashOrAttestationIdRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        M2Attestation.Attestation memory a = _cp(x.att);
        a.resultHash = bytes32(0);
        _regFails(id, a, _signFor(pkVerifier, id, a), _e(S.ZeroResultHash.selector), "zero resultHash");
        a = _cp(x.att);
        a.attestationId = bytes32(0);
        _regFails(id, a, _signFor(pkVerifier, id, a), _e(S.ZeroAttestationId.selector), "zero attestationId");
    }

    /// A2_09 LABELED OFFLINE SYNTHETIC STRUCTURAL TEST ONLY: a nonzero policy outside the E6c pins is accepted by
    ///       deposit and, with a matching structurally valid attestation signed by the designated verifier, by
    ///       registration. No claim that this policy is supported; the E6c producer refuses it (Python N2).
    function test_A2_09_nonE6cPolicyAcceptedStructuralOnly_LABELED_SYNTHETIC() public {
        bytes32 pol = keccak256(bytes(NON_E6C_POLICY_LABEL));
        assertTrue(pol != M2Vectors.POLICY_HASH_REDUCED && pol != M2Vectors.POLICY_HASH_STRICT, "A2_09 outside pins");
        M2Attestation.Attestation memory a = M2Vectors.get(0).att;
        a.policyHash = pol;
        uint256 id = _depFull(payer, payee, verifier, 2_000_000, SV.get(0).deadline, pol, _t(a));
        vm.warp(SV.get(0).observedAt);
        _reg(id, a, _signFor(pkVerifier, id, a));
        assertEq(_status(id), uint256(S.Status.PAYABLE), "A2_09 structurally accepted");
    }

    /// A2_10 a different policy from the stored terms is rejected (including a genuine E6c STRICT record)
    function test_A2_10_storedPolicyMismatchRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x); // stored REDUCED
        vm.warp(x.observedAt);
        M2Attestation.Attestation memory a = M2Vectors.get(3).att; // genuine STRICT anchor1 record
        _regFails(id, a, _signFor(pkVerifier, id, a), _e(S.PolicyHashMismatch.selector), "A2_10 STRICT vs REDUCED");
        M2Attestation.Attestation memory b = _cp(x.att);
        b.policyHash = keccak256(bytes(NON_E6C_POLICY_LABEL));
        _regFails(id, b, _signFor(pkVerifier, id, b), _e(S.PolicyHashMismatch.selector), "A2_10 non-E6c vs REDUCED");
    }

    /// A2_11 LABELED TRUST-BOUNDARY TEST (ADVERSARIAL FIXTURE, NOT AUTHENTIC M1 EVIDENCE, NOT INDEPENDENT PROOF):
    ///       a dishonest designated verifier signs the genuinely MISSING STRICT anchor1 record as VERIFIED and the
    ///       contract ACCEPTS it, because all structural checks match. The contract cannot detect this; only an
    ///       honest independent payer-designated verifier (or a future approved proof gate) can.
    function test_A2_11_dishonestDesignatedVerifierAccepted_TRUST_BOUNDARY() public {
        SV.SVector memory x = SV.adversarial();
        M2Attestation.Attestation memory genuine = M2Vectors.get(3).att;
        assertEq(uint256(genuine.outcome), 3, "A2_11 genuine outcome MISSING");
        assertEq(uint256(x.att.outcome), 1, "A2_11 false claim VERIFIED");
        genuine.outcome = 1;
        assertEq(M2Attestation.structHash(genuine), x.attestationHash, "A2_11 differs from genuine only in outcome");
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        _reg(id, x.att, _sig(x));
        assertEq(_status(id), uint256(S.Status.PAYABLE), "A2_11 accepted: oracle trust boundary");
    }

    // ================================================================== §7.3
    /// A3_01 registration at deadline exactly accepted; deadline + 1 rejected
    function test_A3_01_deadlineEqualityAcceptedPlusOneRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id1 = _depVec(payer, payee, x);
        uint256 id2 = _depVec(payer2, payee, x);
        vm.warp(x.deadline);
        _reg(id1, x.att, _sig(x));
        assertEq(_status(id1), uint256(S.Status.PAYABLE), "A3_01 == deadline accepted");
        vm.warp(uint256(x.deadline) + 1);
        _regFails(id2, x.att, _signFor(pkVerifier, id2, x.att), _e(S.DeadlinePassed.selector), "A3_01 deadline+1");
    }

    /// A3_02 refund only when now > deadline
    function test_A3_02_refundOnlyAfterDeadline() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        _fails(address(s), abi.encodeCall(S.refund, (id)), _e(S.DeadlineNotPassed.selector), "A3_02 before");
        vm.warp(x.deadline);
        _fails(address(s), abi.encodeCall(S.refund, (id)), _e(S.DeadlineNotPassed.selector), "A3_02 at deadline");
        vm.warp(uint256(x.deadline) + 1);
        s.refund(id);
        assertEq(_status(id), uint256(S.Status.REFUNDED), "A3_02 after");
    }

    /// A3_03 expiry equality rejected (half-open), expiresAt - 1 accepted; future issuedAt rejected, equality accepted
    function test_A3_03_expiryEqualityAndFutureIssuedAt() public {
        M2Attestation.Attestation memory a = SV.get(0).att; // genuine E6c window, unchanged
        uint64 far = EXPIRES + 10 days;
        uint256 id1 = _depFull(payer, payee, verifier, 1_000_000, far, a.policyHash, _t(a));
        uint256 id2 = _depFull(payer2, payee, verifier, 1_000_000, far, a.policyHash, _t(a));
        vm.warp(EXPIRES);
        _regFails(id1, a, _signFor(pkVerifier, id1, a), _e(S.Expired.selector), "A3_03 now == expiresAt");
        vm.warp(EXPIRES - 1);
        _reg(id1, a, _signFor(pkVerifier, id1, a));
        assertEq(_status(id1), uint256(S.Status.PAYABLE), "A3_03 expiresAt-1 accepted");
        // LABELED SYNTHETIC window variants (signed fresh); fixed E6c evidence timestamps are not modified
        M2Attestation.Attestation memory f = _synth(uint64(block.timestamp) + 1, uint64(block.timestamp) + 1 days);
        _regFails(id2, f, _signFor(pkVerifier, id2, f), _e(S.NotYetValid.selector), "A3_03 future issuedAt");
        f = _synth(uint64(block.timestamp), uint64(block.timestamp) + 1 days);
        _reg(id2, f, _signFor(pkVerifier, id2, f));
        assertEq(_status(id2), uint256(S.Status.PAYABLE), "A3_03 issuedAt == now accepted");
    }

    /// A3_04 validity duration: positive shorter and exactly 2592000 accepted; zero, reversed, 2592001 rejected;
    ///       ordering checked before subtraction (reversed gives InvalidValidityWindow, not an arithmetic panic)
    function test_A3_04_durationBoundsAndOrdering_LABELED_SYNTHETIC_WINDOWS() public {
        uint64 now_ = uint64(block.timestamp);
        uint64 far = EXPIRES + 60 days;
        bytes32 pol = SV.get(0).policyHash;
        S.Target memory t = _t(SV.get(0).att);
        uint64[3] memory okDur = [uint64(1), uint64(3600), uint64(2592000)];
        for (uint256 i = 0; i < 3; i++) {
            address p = _party("dur", i);
            _fund(p);
            uint256 id = _depFull(p, payee, verifier, 1_000_000, far, pol, t);
            M2Attestation.Attestation memory a = _synth(now_, now_ + okDur[i]);
            _reg(id, a, _signFor(pkVerifier, id, a));
            assertEq(_status(id), uint256(S.Status.PAYABLE), "A3_04 accepted duration");
        }
        uint256 idx = _depFull(payer, payee, verifier, 1_000_000, far, pol, t);
        M2Attestation.Attestation memory b = _synth(now_, now_ + 2592001);
        _regFails(idx, b, _signFor(pkVerifier, idx, b), abi.encodeWithSelector(S.ValidityTooLong.selector, uint256(2592001)), "A3_04 30d+1s");
        b = _synth(now_, now_);
        _regFails(idx, b, _signFor(pkVerifier, idx, b), _e(S.InvalidValidityWindow.selector), "A3_04 zero");
        b = _synth(now_, now_ - 1);
        _regFails(idx, b, _signFor(pkVerifier, idx, b), _e(S.InvalidValidityWindow.selector), "A3_04 reversed (no panic)");
        b = _synth(now_ + 5, 0);
        _regFails(idx, b, _signFor(pkVerifier, idx, b), _e(S.InvalidValidityWindow.selector), "A3_04 reversed to 0");
    }

    /// A3_05 original E6c issuedAt/expiresAt preserved in producer vectors (no re-dating) and attestation hash = E6c
    function test_A3_05_originalE6cTimesPreservedNoRedating() public pure {
        for (uint256 i = 0; i < SV.count(); i++) {
            SV.SVector memory x = SV.get(i);
            M2Vectors.Vector memory e = M2Vectors.get(i);
            assertEq(uint256(x.att.issuedAt), uint256(e.att.issuedAt), "A3_05 issuedAt");
            assertEq(uint256(x.att.expiresAt), uint256(e.att.expiresAt), "A3_05 expiresAt");
            assertEq(uint256(x.att.issuedAt), uint256(ISSUED), "A3_05 fixed issuedAt");
            assertEq(uint256(x.att.expiresAt), uint256(EXPIRES), "A3_05 fixed expiresAt");
            assertEq(x.attestationHash, e.structHash, "A3_05 attestationHash == E6c structHash");
            assertEq(M2Attestation.structHash(x.att), e.structHash, "A3_05 whole record unchanged");
        }
    }

    /// A3_06 unknown / default IDs cannot execute anything
    function test_A3_06_unknownIdsRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256[2] memory ids = [uint256(0), uint256(42)];
        for (uint256 i = 0; i < 2; i++) {
            _regFails(ids[i], x.att, _sig(x), _st(ids[i], S.Status.NONE), "A3_06 register");
            _fails(address(s), abi.encodeCall(S.release, (ids[i])), _st(ids[i], S.Status.NONE), "A3_06 release");
            _fails(address(s), abi.encodeCall(S.refund, (ids[i])), _st(ids[i], S.Status.NONE), "A3_06 refund");
        }
        assertEq(s.lastDepositId(), 0, "A3_06 counter starts at 0");
        assertEq(_depVec(payer, payee, x), 1, "A3_06 first id is 1");
    }

    /// A3_07 duplicate register/release/refund and both terminal cross-paths; at most one terminal transition
    function test_A3_07_duplicateAndCrossTerminalTransitions() public {
        SV.SVector memory x = SV.get(0);
        uint256 id1 = _depVec(payer, payee, x);
        uint256 id2 = _depVec(payer2, payee, x);
        _fails(address(s), abi.encodeCall(S.release, (id1)), _st(id1, S.Status.DEPOSITED), "release DEPOSITED");
        vm.warp(x.observedAt);
        _reg(id1, x.att, _sig(x));
        _regFails(id1, x.att, _sig(x), _st(id1, S.Status.PAYABLE), "register twice");
        vm.warp(uint256(x.deadline) + 1);
        _fails(address(s), abi.encodeCall(S.refund, (id1)), _st(id1, S.Status.PAYABLE), "refund PAYABLE");
        s.release(id1);
        _fails(address(s), abi.encodeCall(S.release, (id1)), _st(id1, S.Status.PAID), "release twice");
        _fails(address(s), abi.encodeCall(S.refund, (id1)), _st(id1, S.Status.PAID), "refund PAID");
        _regFails(id1, x.att, _sig(x), _st(id1, S.Status.PAID), "register PAID");
        s.refund(id2);
        _fails(address(s), abi.encodeCall(S.refund, (id2)), _st(id2, S.Status.REFUNDED), "refund twice");
        _fails(address(s), abi.encodeCall(S.release, (id2)), _st(id2, S.Status.REFUNDED), "release REFUNDED");
        _regFails(id2, x.att, _sig(x), _st(id2, S.Status.REFUNDED), "register REFUNDED");
        _invariants("A3_07");
    }

    // ================================================================== §7.4
    /// A4_01 same pair + same content: second deposit rejected while the first is active (any other term changed)
    function test_A4_01_samePairConcurrentDepositRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        bytes memory err = abi.encodeWithSelector(S.ReservationActive.selector, id);
        S.Target memory t = _t(x.att);
        _depFails(payer, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, t), err, "same terms");
        _depFails(payer, _dd(payee, vm.addr(pkRotated), 7, x.deadline + 5, M2Vectors.POLICY_HASH_STRICT, t), err, "other terms");
        S.Target memory re = _t(x.att);
        re.anchorTxHash = keccak256("re-anchor tx");
        re.anchorLogIndex = 99;
        re.batchIdHash = keccak256("other batch id");
        _depFails(payer, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, re), err, "reanchor same root");
    }

    /// A4_02 different address pairs are independent (ordered pair: payer/payee swap is a different pair)
    function test_A4_02_differentPairIndependence() public {
        SV.SVector memory x = SV.get(0);
        uint256 a = _depVec(payer, payee, x);
        uint256 b = _depVec(payer2, payee, x);
        uint256 c = _depVec(payer, payee2, x);
        uint256 d = _depVec(payee, payer, x);
        vm.warp(x.observedAt);
        _reg(a, x.att, _sig(x));
        uint256[3] memory others = [b, c, d];
        for (uint256 i = 0; i < 3; i++) {
            _reg(others[i], x.att, _signFor(pkVerifier, others[i], x.att));
            assertEq(_status(others[i]), uint256(S.Status.PAYABLE), "A4_02 independent pair");
        }
        _invariants("A4_02");
    }

    /// A4_03 cross-deposit replay: deposit 1's signature never authorizes another deposit of the same evidence
    function test_A4_03_crossDepositReplayRejected() public {
        SV.SVector memory x = SV.get(0);
        uint256 a = _depVec(payer, payee, x);
        uint256 b = _depVec(payer2, payee, x);
        vm.warp(x.observedAt);
        _reg(a, x.att, _sig(x));
        bytes memory sig = _sig(x);
        _regFailsSigner(b, x.att, sig, "A4_03 replay");
    }

    /// A4_04 refund of an unconsumed attempt permits a later deposit and registration of the same evidence
    function test_A4_04_unconsumedRefundPermitsRetry() public {
        SV.SVector memory x = SV.get(0);
        uint256 a = _depVec(payer, payee, x);
        vm.warp(uint256(x.deadline) + 1);
        s.refund(a);
        uint64 dl2 = uint64(block.timestamp) + 1 days; // still < genuine expiresAt
        uint256 b = _depFull(payer, payee, verifier, x.amount, dl2, x.policyHash, _t(x.att));
        assertEq(b, 2, "A4_04 retry deposit");
        _reg(b, x.att, _signFor(pkVerifier, b, x.att));
        assertEq(_status(b), uint256(S.Status.PAYABLE), "A4_04 retry registered");
    }

    /// A4_05 consumed use cannot be reopened by reissue, re-anchor, changed batch, policy, verifier or terms
    function test_A4_05_consumedUseCannotReopen() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        _reg(id, x.att, _sig(x));
        bytes memory err = _e(S.EvidenceAlreadyConsumed.selector);
        uint64 dl = x.deadline;
        S.Target memory t = _t(x.att);
        _depFails(payer, _dd(payee, verifier, x.amount, dl, x.policyHash, t), err, "reissue");
        S.Target memory re = _t(x.att);
        re.anchorTxHash = keccak256("re-anchor tx");
        re.anchorLogIndex = 3;
        _depFails(payer, _dd(payee, verifier, x.amount, dl, x.policyHash, re), err, "reanchor");
        re.batchIdHash = keccak256("changed batch id");
        _depFails(payer, _dd(payee, verifier, x.amount, dl, x.policyHash, re), err, "changed batch");
        _depFails(payer, _dd(payee, verifier, x.amount, dl, M2Vectors.POLICY_HASH_STRICT, t), err, "changed policy");
        _depFails(payer, _dd(payee, vm.addr(pkRotated), x.amount, dl, x.policyHash, t), err, "changed verifier");
        _depFails(payer, _dd(payee, verifier, 1, dl + 1, x.policyHash, t), err, "changed amount/deadline");
        s.release(id);
        _depFails(payer, _dd(payee, verifier, x.amount, dl, x.policyHash, t), err, "after release");
    }

    /// A4_06 SCOPE BOUNDARY (documented non-guarantees): changed root / anchor contract / source chain, another
    ///       pair or another deployment are NOT deduplicated against the consumed use
    function test_A4_06_scopeBoundaryChangedNamespaceAddressesDeployment() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        _reg(id, x.att, _sig(x));
        for (uint256 i = 0; i < 3; i++) {
            S.Target memory t = _t(x.att);
            if (i == 0) t.batchRoot = keccak256("changed root");
            if (i == 1) t.anchorContract = address(0xA11CE);
            if (i == 2) t.sourceChainId = 1;
            assertTrue(_depFull(payer, payee, verifier, 1, x.deadline, x.policyHash, t) > 0, "A4_06 namespace not deduplicated");
        }
        assertTrue(_depVec(payer2, payee, x) > 0, "A4_06 other pair not deduplicated");
        S s2 = new S(address(token));
        vm.prank(payer);
        token.approve(address(s2), type(uint256).max);
        vm.prank(payer);
        assertEq(s2.deposit(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), 1, "A4_06 other deployment");
    }

    // ================================================================== §7.5
    /// A5_01 exact balances and totalLocked across multiple deposits and mixed terminal paths
    function test_A5_01_exactAccountingAcrossMultipleDeposits() public {
        uint256 p0 = token.balanceOf(payer);
        for (uint256 i = 0; i < SV.count(); i++) {
            _depVec(payer, payee, SV.get(i));
            _invariants("A5_01 deposit");
        }
        uint256 extra = _depVec(payer2, payee, SV.get(0));
        assertEq(token.balanceOf(payer), p0 - 42_500_000, "A5_01 payer debited exactly");
        assertEq(token.balanceOf(address(s)), 42_500_000 + 25_000_000, "A5_01 contract credited exactly");
        assertEq(s.totalLocked(), 67_500_000, "A5_01 totalLocked");
        vm.warp(SV.get(0).observedAt);
        _reg(1, SV.get(0).att, _sig(SV.get(0)));
        _reg(2, SV.get(1).att, _sig(SV.get(1)));
        s.release(1);
        _invariants("A5_01 release");
        vm.warp(uint256(SV.get(0).deadline) + 1);
        s.refund(3);
        s.refund(extra);
        _invariants("A5_01 refunds");
        assertEq(s.totalLocked(), 10_000_000, "A5_01 only PAYABLE #2 locked");
        assertEq(token.balanceOf(payer), p0 - 25_000_000 - 10_000_000, "A5_01 payer net");
        s.release(2);
        assertEq(token.balanceOf(address(s)), 0, "A5_01 drained exactly");
        assertEq(token.balanceOf(payee), FUND + 35_000_000, "A5_01 payee received exactly");
    }

    /// A5_02 allowance / balance failures revert the deposit with no state change
    function test_A5_02_allowanceAndBalanceFailuresRollBack() public {
        SV.SVector memory x = SV.get(0);
        address p = _party("noallow", 0);
        token.mint(p, FUND);
        _depFails(p, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), _e(S.TokenCallFailed.selector), "no allowance");
        address q = _party("poor", 0);
        vm.prank(q);
        token.approve(address(s), type(uint256).max);
        _depFails(q, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), _e(S.TokenCallFailed.selector), "no balance");
        assertEq(s.lastDepositId(), 0, "A5_02 no id consumed");
        assertEq(s.totalLocked(), 0, "A5_02 nothing locked");
        assertEq(s.activeDeposit(_ck(p, payee, x.att)), 0, "A5_02 no reservation");
    }

    /// A5_03 false / revert / empty / short / non-bool / long returns on deposit, release and refund:
    ///       full rollback of state, accounting and consumption; the claim is preserved and later succeeds
    function test_A5_03_tokenReturnFaultsFullRollback() public {
        SV.SVector memory x = SV.get(0);
        SV.SVector memory y = SV.get(1);
        T.Mode[6] memory modes = [T.Mode.RETURN_FALSE, T.Mode.REVERT, T.Mode.RETURN_EMPTY, T.Mode.RETURN_SHORT, T.Mode.RETURN_TWO, T.Mode.RETURN_LONG];
        for (uint256 i = 0; i < 6; i++) {
            bytes memory err = _e(i == 1 ? S.TokenCallFailed.selector : S.TokenReturnInvalid.selector);
            token.setModes(T.Mode.NORMAL, modes[i]);
            Snap memory before = _snap(x.consumptionKey);
            _depFails(payer, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), err, "deposit fault");
            _sameSnap(before, _snap(x.consumptionKey), "A5_03 deposit");
        }
        token.setModes(T.Mode.NORMAL, T.Mode.NORMAL);
        _depVec(payer, payee, x);
        _depVec(payer, payee, y);
        vm.warp(x.observedAt);
        _reg(1, x.att, _sig(x));
        vm.warp(uint256(x.deadline) + 1);
        for (uint256 i = 0; i < 6; i++) {
            bytes memory err = _e(i == 1 ? S.TokenCallFailed.selector : S.TokenReturnInvalid.selector);
            token.setModes(modes[i], T.Mode.NORMAL);
            Snap memory b1 = _snap(x.consumptionKey);
            _fails(address(s), abi.encodeCall(S.release, (1)), err, "release fault");
            _sameSnap(b1, _snap(x.consumptionKey), "A5_03 release");
            Snap memory b2 = _snap(y.consumptionKey);
            _fails(address(s), abi.encodeCall(S.refund, (2)), err, "refund fault");
            _sameSnap(b2, _snap(y.consumptionKey), "A5_03 refund");
            assertEq(_status(2), uint256(S.Status.DEPOSITED), "A5_03 refund claim preserved");
        }
        token.setModes(T.Mode.NORMAL, T.Mode.NORMAL);
        s.release(1);
        s.refund(2);
        assertEq(s.totalLocked(), 0, "A5_03 claims honoured after faults cleared");
    }

    /// A5_04 short credit, over-debit and true-without-movement are rejected on every transfer path
    function test_A5_04_balanceDeltaMismatchRejected() public {
        SV.SVector memory x = SV.get(0);
        SV.SVector memory y = SV.get(1);
        T.Mode[3] memory modes = [T.Mode.TRUE_NO_MOVE, T.Mode.SHORT_CREDIT, T.Mode.OVER_DEBIT];
        bytes memory err = _e(S.BalanceDeltaMismatch.selector);
        for (uint256 i = 0; i < 3; i++) {
            token.setModes(T.Mode.NORMAL, modes[i]);
            Snap memory b0 = _snap(x.consumptionKey);
            _depFails(payer, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), err, "deposit delta");
            _sameSnap(b0, _snap(x.consumptionKey), "A5_04 deposit");
        }
        token.setModes(T.Mode.NORMAL, T.Mode.NORMAL);
        _depVec(payer, payee, x);
        _depVec(payer, payee, y);
        token.mint(address(s), 5); // surplus present: it must not mask a delta mismatch
        vm.warp(x.observedAt);
        _reg(1, x.att, _sig(x));
        vm.warp(uint256(x.deadline) + 1);
        for (uint256 i = 0; i < 3; i++) {
            token.setModes(modes[i], T.Mode.NORMAL);
            Snap memory b1 = _snap(x.consumptionKey);
            _fails(address(s), abi.encodeCall(S.release, (1)), err, "release delta");
            _sameSnap(b1, _snap(x.consumptionKey), "A5_04 release");
            Snap memory b2 = _snap(y.consumptionKey);
            _fails(address(s), abi.encodeCall(S.refund, (2)), err, "refund delta");
            _sameSnap(b2, _snap(y.consumptionKey), "A5_04 refund");
        }
    }

    /// A5_05 reentry from the token into every mutating entrypoint is blocked by the shared guard
    function test_A5_05_reentryBlockedOnAllPaths() public {
        SV.SVector memory x = SV.get(0);
        SV.SVector memory y = SV.get(1);
        _depVec(payer, payee, x); // 1
        _depVec(payer, payee, y); // 2
        vm.warp(x.observedAt);
        _reg(1, x.att, _sig(x)); // 1 PAYABLE
        bytes memory reent = _e(S.Reentrancy.selector);
        bytes memory regData = abi.encodeCall(S.registerEvidence, (2, y.att, _signFor(pkVerifier, 2, y.att)));
        bytes memory depData = abi.encodeCall(S.deposit, (payee2, verifier, 1, x.deadline, x.policyHash, _t(x.att)));
        // outer deposit (transferFrom) -> inner release(1) / register(2) / deposit
        bytes[3] memory inner1 = [abi.encodeCall(S.release, (1)), regData, depData];
        for (uint256 i = 0; i < 3; i++) {
            token.setModes(T.Mode.NORMAL, T.Mode.REENTER);
            token.setReenter(address(s), inner1[i]);
            _depVec(payer2, payee, SV.get(2 - (i % 2)));
            _checkReenter(reent, "outer deposit");
            if (i == 0) {
                vm.warp(uint256(x.deadline) + 1);
                s.refund(s.lastDepositId()); // free payer2's reservation for the next round
                vm.warp(x.observedAt);
            }
            if (i == 1) {
                vm.warp(uint256(x.deadline) + 1);
                s.refund(s.lastDepositId());
                vm.warp(x.observedAt);
            }
        }
        assertEq(_status(1), uint256(S.Status.PAYABLE), "A5_05 #1 not paid by reentry");
        assertEq(_status(2), uint256(S.Status.DEPOSITED), "A5_05 #2 not registered by reentry");
        // outer release(1) (transfer) -> inner release(1): double-pay attempt
        token.setModes(T.Mode.REENTER, T.Mode.NORMAL);
        token.setReenter(address(s), abi.encodeCall(S.release, (1)));
        uint256 pb = token.balanceOf(payee);
        s.release(1);
        _checkReenter(reent, "outer release");
        assertEq(token.balanceOf(payee) - pb, x.amount, "A5_05 paid exactly once");
        // outer refund(2) (transfer) -> inner refund(2): double-refund attempt
        vm.warp(uint256(y.deadline) + 1);
        token.setReenter(address(s), abi.encodeCall(S.refund, (2)));
        uint256 pp = token.balanceOf(payer);
        s.refund(2);
        _checkReenter(reent, "outer refund");
        assertEq(token.balanceOf(payer) - pp, y.amount, "A5_05 refunded exactly once");
        _invariants("A5_05");
    }

    function _checkReenter(bytes memory reent, string memory m) internal view {
        assertTrue(token.reenterAttempted(), string.concat(m, ": reentry attempted"));
        assertTrue(!token.reenterSucceeded(), string.concat(m, ": reentry blocked"));
        assertEq(keccak256(token.reenterReturn()), keccak256(reent), string.concat(m, ": Reentrancy()"));
    }

    /// A5_06 failed registration attempts leave state, reservation and consumption untouched
    function test_A5_06_failedRegistrationNoStateOrConsumptionChange() public {
        SV.SVector memory x = SV.get(0);
        uint256 id = _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        Snap memory b = _snap(x.consumptionKey);
        M2Attestation.Attestation memory a = _cp(x.att);
        a.outcome = 3;
        _regFails(id, a, _signFor(pkVerifier, id, a), abi.encodeWithSelector(S.NotVerified.selector, uint8(3)), "A5_06 missing");
        _regFails(id, x.att, _signFor(pkUnauth, id, x.att), abi.encodeWithSelector(S.UnauthorizedSigner.selector, vm.addr(pkUnauth)), "A5_06 signer");
        _sameSnap(b, _snap(x.consumptionKey), "A5_06");
        assertEq(s.activeDeposit(x.consumptionKey), id, "A5_06 reservation kept");
        assertTrue(!s.consumed(x.consumptionKey), "A5_06 not consumed");
        S.Deposit memory d = s.getDeposit(id);
        assertEq(uint256(d.registeredAt), 0, "A5_06 no registration stored");
    }

    /// A5_07 unsolicited surplus creates no entitlement, no backing for a short transfer, and is not withdrawable
    function test_A5_07_unsolicitedSurplusNoEntitlement() public {
        token.mint(address(s), 1234);
        assertEq(s.totalLocked(), 0, "A5_07 surplus not locked");
        SV.SVector memory x = SV.get(0);
        token.setModes(T.Mode.NORMAL, T.Mode.SHORT_CREDIT);
        _depFails(payer, _dd(payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)), _e(S.BalanceDeltaMismatch.selector), "A5_07 short not covered");
        token.setModes(T.Mode.NORMAL, T.Mode.NORMAL);
        _depVec(payer, payee, x);
        vm.warp(x.observedAt);
        _reg(1, x.att, _sig(x));
        uint256 pb = token.balanceOf(payee);
        s.release(1);
        assertEq(token.balanceOf(payee) - pb, x.amount, "A5_07 exact amount, no surplus share");
        assertEq(token.balanceOf(address(s)), 1234, "A5_07 surplus stays (unrecoverable)");
        assertEq(s.totalLocked(), 0, "A5_07 no obligation");
    }

    /// A5_08 no admin / sweep / pause / upgrade / rotate paths; nonpayable; no native receive
    function test_A5_08_noAdminPathsNonpayableNoNative() public {
        assertTrue(address(this).balance > 1 ether, "A5_08 test has native balance (meaningful value checks)");
        string[12] memory sigs = [
            "owner()", "pause()", "unpause()", "withdraw(address,uint256)", "sweep(address)", "rescue(address,uint256)",
            "setVerifier(uint256,address)", "rotateVerifier(address)", "revokeVerifier()", "upgradeTo(address)",
            "transferOwnership(address)", "setToken(address)"
        ];
        for (uint256 i = 0; i < 12; i++) {
            (bool ok,) = address(s).call(abi.encodeWithSignature(sigs[i], address(this), 1));
            assertTrue(!ok, string.concat("A5_08 no ", sigs[i]));
        }
        (bool okNative,) = address(s).call{value: 1}("");
        assertTrue(!okNative, "A5_08 no native receive");
        // each value-carrying call comes from this funded test contract and the identical call without value
        // succeeds right after, so the only cause of failure is nonpayability
        _fund(address(this));
        SV.SVector memory x = SV.get(0);
        SV.SVector memory y = SV.get(1);
        bytes memory dep1 = abi.encodeCall(S.deposit, (payee, verifier, x.amount, x.deadline, x.policyHash, _t(x.att)));
        bytes memory dep2 = abi.encodeCall(S.deposit, (payee, verifier, y.amount, y.deadline, y.policyHash, _t(y.att)));
        _valueFailsThenPlainSucceeds(dep1, "deposit");
        _valueFailsThenPlainSucceeds(dep2, "deposit 2");
        vm.warp(x.observedAt);
        _valueFailsThenPlainSucceeds(abi.encodeCall(S.registerEvidence, (1, x.att, _signFor(pkVerifier, 1, x.att))), "register");
        _valueFailsThenPlainSucceeds(abi.encodeCall(S.release, (1)), "release");
        vm.warp(uint256(y.deadline) + 1);
        _valueFailsThenPlainSucceeds(abi.encodeCall(S.refund, (2)), "refund");
        assertEq(address(s).balance, 0, "A5_08 no native held");
    }

    function _valueFailsThenPlainSucceeds(bytes memory data, string memory m) internal {
        (bool okVal,) = address(s).call{value: 1}(data);
        assertTrue(!okVal, string.concat("A5_08 nonpayable: ", m));
        (bool ok,) = address(s).call(data);
        assertTrue(ok, string.concat("A5_08 plain call succeeds: ", m));
    }

    // ================================================================== §7.6
    /// A6_01 pinned E6c records, policies and type string reused unchanged
    function test_A6_01_pinnedE6cInputsReused() public pure {
        assertEq(keccak256(bytes(SV.ATTESTATION_TYPE)), M2Attestation.ATTESTATION_TYPEHASH, "A6_01 attestation type");
        assertEq(keccak256(bytes(SV.ATTESTATION_TYPE)), M2Vectors.PY_TYPE_HASH, "A6_01 E6c python type hash");
        for (uint256 i = 0; i < SV.count(); i++) {
            assertEq(SV.get(i).policyHash, M2Vectors.POLICY_HASH_REDUCED, "A6_01 REDUCED pin");
        }
        assertEq(SV.adversarial().policyHash, M2Vectors.POLICY_HASH_STRICT, "A6_01 STRICT pin");
        assertEq(SV.VERIFIER, M2Vectors.ADDR_DESIGNATED_VERIFIER, "A6_01 designated test key");
        assertEq(SV.PAYER, M2Vectors.ADDR_PAYER, "A6_01 payer test key");
    }

    /// A6_02 independent Python/Solidity cross-check: tags, type string/hash, target/evidence/consumption keys,
    ///       termsHash, domain separator, struct hash, digest and signature recovery
    function test_A6_02_pythonSolidityEncodingCrossCheck() public {
        assertEq(address(s), SV.SETTLEMENT, "A6_02 settlement address");
        assertEq(address(token), SV.TOKEN, "A6_02 token address");
        assertEq(payer, SV.PAYER, "A6_02 payer");
        assertEq(payee, SV.PAYEE, "A6_02 payee");
        assertEq(s.TARGET_TAG(), SV.TARGET_TAG, "A6_02 TARGET_TAG");
        assertEq(s.CONTENT_TAG(), SV.CONTENT_TAG, "A6_02 CONTENT_TAG");
        assertEq(s.USE_TAG(), SV.USE_TAG, "A6_02 USE_TAG");
        assertEq(s.TERMS_TAG(), SV.TERMS_TAG, "A6_02 TERMS_TAG");
        assertEq(keccak256(bytes(SV.TARGET_TAG_STRING)), s.TARGET_TAG(), "A6_02 TARGET_TAG string");
        assertEq(keccak256(bytes(SV.TERMS_TAG_STRING)), s.TERMS_TAG(), "A6_02 TERMS_TAG string");
        assertEq(keccak256(bytes(s.SETTLEMENT_EVIDENCE_TYPE())), keccak256(bytes(SV.SETTLEMENT_EVIDENCE_TYPE)), "A6_02 type string");
        assertEq(s.SETTLEMENT_EVIDENCE_TYPEHASH(), SV.SETTLEMENT_EVIDENCE_TYPEHASH, "A6_02 type hash");
        for (uint256 i = 0; i < SV.count(); i++) {
            SV.SVector memory x = SV.get(i);
            _depVec(payer, payee, x);
            assertEq(s.targetHash(_t(x.att)), x.targetHash, "A6_02 targetHash");
            assertEq(s.evidenceKey(x.att.sourceChainId, x.att.anchorContract, x.att.batchRoot), x.evidenceKey, "A6_02 evidenceKey");
            assertEq(s.consumptionKey(payer, payee, x.evidenceKey), x.consumptionKey, "A6_02 consumptionKey");
            assertEq(s.termsHashOf(x.depositId), x.termsHash, "A6_02 termsHash");
            assertEq(s.attestationHashOf(x.att), x.attestationHash, "A6_02 attestationHash");
            assertEq(s.settlementDomainSeparator(), x.domainSeparator, "A6_02 domain separator");
            assertEq(s.settlementStructHash(x.termsHash, x.attestationHash), x.structHash, "A6_02 struct hash");
            assertEq(s.settlementDigestOf(x.depositId, x.att), x.digest, "A6_02 digest");
            assertEq(_rec(x.digest, _sig(x)), SV.VERIFIER, "A6_02 python signature recovers designated");
            assertTrue(uint256(x.s) <= M2Attestation.SECP256K1_HALF_N, "A6_02 low-s");
        }
    }

    /// A6_03 immutable token configuration and the production configuration boundary
    function test_A6_03_immutableTokenAndProductionBoundary() public {
        assertEq(s.TOKEN(), address(token), "A6_03 immutable token");
        assertTrue(!s.isProductionConfiguration(), "A6_03 local mock config is not production");
        assertEq(s.ARC_TESTNET_CHAIN_ID(), 5042002, "A6_03 Arc chain");
        assertEq(s.ARC_TESTNET_USDC(), 0x3600000000000000000000000000000000000000, "A6_03 Arc USDC");
        assertEq(uint256(s.USDC_DECIMALS()), 6, "A6_03 decimals");
        assertEq(s.getDeposit(0).token, address(0), "A6_03 no default record");
        _ctorFails(address(0), _e(S.ZeroAddress.selector), "A6_03 zero token");
        vm.chainId(5042002);
        _ctorFails(address(token), abi.encodeWithSelector(S.TokenNotApprovedForChain.selector, uint256(5042002), address(token)), "A6_03 mock on Arc");
        S prod = new S(0x3600000000000000000000000000000000000000);
        assertTrue(prod.isProductionConfiguration(), "A6_03 Arc + USDC is production config");
        vm.chainId(1);
        _ctorFails(0x3600000000000000000000000000000000000000, abi.encodeWithSelector(S.UnsupportedDeploymentChain.selector, uint256(1)), "A6_03 other chain");
        vm.chainId(31337);
        _depVec(payer, payee, SV.get(0));
        assertEq(s.getDeposit(1).token, address(token), "A6_03 token persisted per deposit");
    }

    function _ctorFails(address tok, bytes memory err, string memory m) internal {
        try new S(tok) returns (S created) {
            created;
            _fail(string.concat(m, " (constructed)"));
        } catch (bytes memory ret) {
            assertEq(keccak256(ret), keccak256(err), m);
        }
    }

    /// A6_04 no catalog / hidden whitelist: an arbitrary synthetic nonzero target and policy are accepted
    ///       structurally (LABELED SYNTHETIC); acceptance is decided only by terms + designated signature
    function test_A6_04_noCatalogOrHiddenWhitelist_LABELED_SYNTHETIC() public {
        M2Attestation.Attestation memory a = _synth(uint64(block.timestamp), uint64(block.timestamp) + 1 days);
        a.sourceChainId = 77;
        a.anchorContract = address(0xBEEF);
        a.anchorTxHash = keccak256("tx");
        a.anchorLogIndex = 0;
        a.batchIdHash = keccak256("batch");
        a.batchRoot = keccak256("root");
        a.policyHash = keccak256("arbitrary policy");
        a.resultHash = keccak256("result");
        a.attestationId = keccak256("id");
        uint256 id = _depFull(payer, payee, verifier, 3, SV.get(0).deadline, a.policyHash, _t(a));
        _reg(id, a, _signFor(pkVerifier, id, a));
        assertEq(_status(id), uint256(S.Status.PAYABLE), "A6_04 no whitelist");
    }
}
