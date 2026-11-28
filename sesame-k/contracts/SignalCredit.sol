// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// SESAME-K Signal Credit (SKC): minimal ERC-20 used as prepaid credits for
/// paid market signals. TESTNET DEMO, not audited.
///  - Owner (the signal server) mints SKC 1:1 for each paid KAS signal.
///  - A holder burns SKC to "buy" a signal: emits SignalBought(buyer, signalId, amount).
contract SignalCredit {
    string public constant name = "SESAME-K Signal Credit";
    string public constant symbol = "SKC";
    uint8 public constant decimals = 18;

    // Provenance: this is the SESAME-K project's token, not a lookalike.
    string public constant project = "SESAME-K - GDG EPITA x Kaspa hackathon 2026-11-28";
    string public constant repo = "github.com/SwannC-F/build-ai-on-kaspa";
    /// Kaspa L1 (testnet-10) txid whose payload commits to this contract; set once by the owner.
    bytes32 public kaspaAnchorTx;

    uint256 public totalSupply;
    address public owner;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event KaspaAnchorSet(bytes32 indexed txid);
    event SignalBought(address indexed buyer, bytes32 indexed signalId, uint256 amount);

    constructor() { owner = msg.sender; }

    function setKaspaAnchor(bytes32 txid) external {
        require(msg.sender == owner, "owner only");
        require(kaspaAnchorTx == bytes32(0), "anchor set");
        require(txid != bytes32(0), "zero");
        kaspaAnchorTx = txid;
        emit KaspaAnchorSet(txid);
    }

    function transferOwnership(address newOwner) external {
        require(msg.sender == owner, "owner only");
        require(newOwner != address(0), "zero owner");
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }

    /// Credit an agent after a signal was paid in KAS (kasTxid is logged for audit).
    function mint(address to, uint256 amount) external {
        require(msg.sender == owner, "owner only");
        totalSupply += amount;
        balanceOf[to] += amount;
        emit Transfer(address(0), to, amount);
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        _move(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        uint256 a = allowance[from][msg.sender];
        if (a != type(uint256).max) {
            require(a >= amount, "allowance");
            allowance[from][msg.sender] = a - amount;
        }
        _move(from, to, amount);
        return true;
    }

    /// Burn credits to buy a signal; the event is the receipt.
    function buySignal(bytes32 signalId, uint256 amount) external {
        require(balanceOf[msg.sender] >= amount, "balance");
        balanceOf[msg.sender] -= amount;
        totalSupply -= amount;
        emit Transfer(msg.sender, address(0), amount);
        emit SignalBought(msg.sender, signalId, amount);
    }

    function _move(address from, address to, uint256 amount) internal {
        require(balanceOf[from] >= amount, "balance");
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        emit Transfer(from, to, amount);
    }
}
