// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title Jeton de droit médical (ERC-20, indivisible, non transférable)
/// @notice Déployé trois fois : consentement (CONS), accès temporaire (ACC), droit de recherche (RECH).
///         Le solde compte des droits. Les conditions (dossier, finalité, durée) sont dans ConsentManager.
contract MedToken is ERC20, AccessControl {
    bytes32 public constant MINTER = keccak256("MINTER");

    error NonTransferable();

    constructor(string memory n, string memory s, address admin) ERC20(n, s) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function decimals() public pure override returns (uint8) {
        return 0;
    }

    function mint(address to, uint256 v) external onlyRole(MINTER) {
        _mint(to, v);
    }

    function burn(address from, uint256 v) external onlyRole(MINTER) {
        _burn(from, v);
    }

    function _update(address from, address to, uint256 v) internal override {
        if (from != address(0) && to != address(0)) revert NonTransferable();
        super._update(from, to, v);
    }
}
