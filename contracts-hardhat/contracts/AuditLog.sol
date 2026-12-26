// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {MedRoles} from "./MedRoles.sol";

/// @title Journal d'accès en ajout seul, chaîné par empreinte
contract AuditLog {
    enum Level { NORMAL, RENFORCE }

    struct Entry {
        address who;
        uint64 at;
        Level level;
        bool allowed;
        uint8 purpose;
        uint256 recordId;
        bytes32 reason;
    }

    MedRoles public immutable roles;
    bytes32 public head;
    Entry[] private _entries;
    mapping(uint256 => uint256[]) private _byRecord;

    event Logged(uint256 indexed index, uint256 indexed recordId, address indexed who, bool allowed, Level level);

    constructor(MedRoles r) {
        roles = r;
    }

    function append(address who, uint256 recordId, uint8 purpose, bool allowed, bytes32 reason, Level level) external {
        require(roles.hasRole(roles.SYSTEM(), msg.sender), "role non autorise");
        Entry memory e = Entry(who, uint64(block.timestamp), level, allowed, purpose, recordId, reason);
        head = keccak256(abi.encode(head, e));
        _byRecord[recordId].push(_entries.length);
        emit Logged(_entries.length, recordId, who, allowed, level);
        _entries.push(e);
    }

    function count() external view returns (uint256) {
        return _entries.length;
    }

    function entry(uint256 i) external view returns (Entry memory) {
        return _entries[i];
    }

    /// @notice Historique paginé d'un dossier, pour le patient.
    function ofRecord(uint256 id, uint256 from, uint256 max) external view returns (Entry[] memory out) {
        uint256[] storage idx = _byRecord[id];
        uint256 n = from >= idx.length ? 0 : idx.length - from;
        if (n > max) n = max;
        out = new Entry[](n);
        for (uint256 i; i < n; ++i) out[i] = _entries[idx[from + i]];
    }
}
