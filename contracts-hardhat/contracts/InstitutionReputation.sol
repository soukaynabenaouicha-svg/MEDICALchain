// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {MedRoles} from "./MedRoles.sol";

/// @title Composante « incidents et certification » de la réputation, vue par les contrats
/// @notice Participation et conformité au protocole viennent du consensus, hors de l'EVM.
contract InstitutionReputation {
    uint256 public constant PPM = 1_000_000;

    struct Rep {
        uint64 integrity;
        uint64 certUntil;
        uint32 incidents;
        bool known;
    }

    MedRoles public immutable roles;
    mapping(address => Rep) public reps;

    event Incident(address indexed institution, uint8 severity, uint64 integrity);

    constructor(MedRoles r) {
        roles = r;
    }

    modifier onlyRegulator() {
        require(roles.hasRole(roles.REGULATOR(), msg.sender), "role non autorise");
        _;
    }

    function enroll(address inst, uint64 certUntil) external onlyRegulator {
        require(!reps[inst].known, "deja inscrit");
        reps[inst] = Rep(uint64(PPM), certUntil, 0, true);
    }

    function renew(address inst, uint64 certUntil) external onlyRegulator {
        require(reps[inst].known, "inconnu");
        reps[inst].certUntil = certUntil;
    }

    function incident(address inst, uint8 severity) external {
        require(
            roles.hasRole(roles.SYSTEM(), msg.sender) || roles.hasRole(roles.REGULATOR(), msg.sender),
            "role non autorise"
        );
        require(severity > 0 && severity <= 3, "gravite invalide");
        Rep storage r = reps[inst];
        if (!r.known) return;
        for (uint8 i; i < severity; ++i) r.integrity = (r.integrity * 6) / 10;
        r.incidents++;
        emit Incident(inst, severity, r.integrity);
    }

    /// @return Score sur 1 000 000 : 80 % intégrité, 20 % certification valide.
    function score(address inst) external view returns (uint256) {
        Rep memory r = reps[inst];
        if (!r.known) return 0;
        return (80 * uint256(r.integrity) + 20 * (r.certUntil >= block.timestamp ? PPM : PPM / 5)) / 100;
    }
}
