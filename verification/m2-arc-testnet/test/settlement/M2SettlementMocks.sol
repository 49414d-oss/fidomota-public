// SPDX-License-Identifier: MIT
pragma solidity 0.8.33;

/// @notice OFFLINE TEST MOCK ONLY — NOT Arc USDC, not a production token, never deployed.
///         6-decimal ERC-20-like ledger with configurable faulty behaviour for M2 4-2 token-result tests.
contract MockSettlementToken {
    string public constant LABEL = "OFFLINE-TEST-MOCK-NOT-ARC-USDC";
    uint8 public constant decimals = 6;

    enum Mode {
        NORMAL,
        RETURN_FALSE, // no movement, returns false
        REVERT, // reverts
        RETURN_EMPTY, // moves, returns no data
        RETURN_SHORT, // moves, returns 31 bytes
        RETURN_TWO, // moves, returns uint256(2) (not a valid bool)
        RETURN_LONG, // moves, returns 64 bytes (true, junk)
        TRUE_NO_MOVE, // returns true without moving
        SHORT_CREDIT, // debits amount, credits amount - 1 (1 unit burned)
        OVER_DEBIT, // debits amount + 1, credits amount
        REENTER // calls reenterTarget with reenterData first, records the outcome, then behaves NORMAL
    }

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    Mode public transferMode;
    Mode public transferFromMode;

    address public reenterTarget;
    bytes public reenterData;
    bool public reenterAttempted;
    bool public reenterSucceeded;
    bytes public reenterReturn;

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function setModes(Mode transferMode_, Mode transferFromMode_) external {
        transferMode = transferMode_;
        transferFromMode = transferFromMode_;
    }

    function setReenter(address target, bytes calldata data) external {
        reenterTarget = target;
        reenterData = data;
        reenterAttempted = false;
        reenterSucceeded = false;
        delete reenterReturn;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        return _run(transferMode, msg.sender, to, amount);
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        uint256 a = allowance[from][msg.sender];
        require(a >= amount, "MOCK: allowance");
        allowance[from][msg.sender] = a - amount;
        return _run(transferFromMode, from, to, amount);
    }

    function _move(address from, address to, uint256 debit, uint256 credit) internal {
        require(balanceOf[from] >= debit, "MOCK: balance");
        balanceOf[from] -= debit;
        balanceOf[to] += credit;
    }

    function _run(Mode m, address from, address to, uint256 amount) internal returns (bool) {
        if (m == Mode.RETURN_FALSE) return false;
        if (m == Mode.REVERT) revert("MOCK: forced revert");
        if (m == Mode.TRUE_NO_MOVE) return true;
        if (m == Mode.SHORT_CREDIT) {
            _move(from, to, amount, amount - 1);
            return true;
        }
        if (m == Mode.OVER_DEBIT) {
            _move(from, to, amount + 1, amount);
            return true;
        }
        if (m == Mode.REENTER) {
            reenterAttempted = true;
            (bool ok, bytes memory ret) = reenterTarget.call(reenterData);
            reenterSucceeded = ok;
            reenterReturn = ret;
        }
        _move(from, to, amount, amount);
        if (m == Mode.RETURN_EMPTY) {
            assembly {
                return(0, 0)
            }
        }
        if (m == Mode.RETURN_SHORT) {
            assembly {
                mstore(0, 1)
                return(1, 31)
            }
        }
        if (m == Mode.RETURN_TWO) {
            assembly {
                mstore(0, 2)
                return(0, 32)
            }
        }
        if (m == Mode.RETURN_LONG) {
            assembly {
                mstore(0, 1)
                mstore(32, 0xdead)
                return(0, 64)
            }
        }
        return true;
    }
}
