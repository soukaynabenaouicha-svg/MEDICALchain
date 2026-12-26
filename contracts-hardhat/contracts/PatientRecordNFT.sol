// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import {MedRoles} from "./MedRoles.sol";

/// @title Dossier patient tokenisé (ERC-721)
/// @notice Le jeton ne contient que l'empreinte et l'adresse du contenu chiffré hors chaîne.
///         Il est lié au patient : un dossier médical ne se vend pas.
contract PatientRecordNFT is ERC721 {
    enum Sensitivity { ADMIN, RESEARCH_ANON, IMAGING, CLINICAL, GENETIC }

    struct Record {
        bytes32 dataHash;
        bytes32 cid;
        address custodian;
        uint64 createdAt;
        Sensitivity sensitivity;
    }

    MedRoles public immutable roles;
    uint256 public nextId = 1;
    mapping(uint256 => Record) private _records;

    event RecordMinted(uint256 indexed id, address indexed patient, address indexed custodian, Sensitivity sensitivity);
    event RecordRecovered(uint256 indexed id, address indexed from, address indexed to);

    error Soulbound();

    constructor(MedRoles r) ERC721("Dossier Patient", "DPAT") {
        roles = r;
    }

    function mint(address patient, bytes32 dataHash, bytes32 cid, Sensitivity s) external returns (uint256 id) {
        require(roles.isActive(msg.sender), "praticien inactif");
        require(roles.isPatient(patient), "patient inconnu");
        id = nextId++;
        _records[id] = Record(dataHash, cid, roles.institutionOf(msg.sender), uint64(block.timestamp), s);
        _mint(patient, id);
        emit RecordMinted(id, patient, _records[id].custodian, s);
    }

    /// @notice Perte de clé : le régulateur rattache le dossier à la nouvelle adresse du patient.
    function recover(uint256 id, address to) external {
        require(roles.hasRole(roles.REGULATOR(), msg.sender), "role non autorise");
        require(roles.isPatient(to), "patient inconnu");
        address from = ownerOf(id);
        _update(to, id, address(0));
        emit RecordRecovered(id, from, to);
    }

    function recordOf(uint256 id) external view returns (Record memory) {
        _requireOwned(id);
        return _records[id];
    }

    /// @dev Bloque transferFrom / safeTransferFrom ; seuls mint et recover (auth nul) passent.
    function _update(address to, uint256 id, address auth) internal override returns (address) {
        if (auth != address(0)) revert Soulbound();
        return super._update(to, id, auth);
    }
}
