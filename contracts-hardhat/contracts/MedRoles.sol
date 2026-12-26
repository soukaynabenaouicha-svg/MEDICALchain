// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title Identités et rôles (couche d'identité)
/// @notice Aucune donnée nominative : une adresse est un pseudonyme.
contract MedRoles is AccessControl {
    bytes32 public constant REGULATOR = keccak256("REGULATOR");
    bytes32 public constant REVIEWER = keccak256("REVIEWER");
    bytes32 public constant SYSTEM = keccak256("SYSTEM");

    struct Practitioner {
        address institution;
        bool registered;
        bool emergency;
        bool suspended;
    }

    mapping(address => Practitioner) public practitioners;
    mapping(address => bool) public isPatient;
    mapping(address => uint8) public denied; // refus d'accès depuis la dernière réintégration

    event PractitionerRegistered(address indexed who, address indexed institution, bool emergency);
    event PractitionerSuspended(address indexed who);
    event PractitionerReinstated(address indexed who);
    event PatientRegistered(address indexed who);

    constructor(address regulator) {
        _grantRole(DEFAULT_ADMIN_ROLE, regulator);
        _grantRole(REGULATOR, regulator);
    }

    function registerPractitioner(address who, address institution, bool emergency) external onlyRole(REGULATOR) {
        require(!practitioners[who].registered && institution != address(0), "identite refusee");
        practitioners[who] = Practitioner(institution, true, emergency, false);
        emit PractitionerRegistered(who, institution, emergency);
    }

    function registerPatient(address who) external onlyRole(REGULATOR) {
        isPatient[who] = true;
        emit PatientRegistered(who);
    }

    function suspend(address who) external {
        require(hasRole(SYSTEM, msg.sender) || hasRole(REGULATOR, msg.sender), "role non autorise");
        practitioners[who].suspended = true;
        emit PractitionerSuspended(who);
    }

    function recordDenial(address who) external onlyRole(SYSTEM) returns (uint8) {
        return ++denied[who];
    }

    function reinstate(address who) external onlyRole(REGULATOR) {
        practitioners[who].suspended = false;
        denied[who] = 0;
        emit PractitionerReinstated(who);
    }

    function isActive(address who) public view returns (bool) {
        return practitioners[who].registered && !practitioners[who].suspended;
    }

    function canBreakGlass(address who) external view returns (bool) {
        return isActive(who) && practitioners[who].emergency;
    }

    function institutionOf(address who) external view returns (address) {
        return practitioners[who].institution;
    }
}
