// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {MedRoles} from "./MedRoles.sol";
import {PatientRecordNFT} from "./PatientRecordNFT.sol";
import {MedToken} from "./MedToken.sol";
import {AuditLog} from "./AuditLog.sol";
import {InstitutionReputation} from "./InstitutionReputation.sol";

/// @title Politiques de consentement, contrôle d'accès et bris de glace
/// @notice Un refus d'accès ne fait PAS échouer la transaction : la tentative doit rester au journal.
contract ConsentManager {
    enum Purpose { CARE, RESEARCH, ADMIN }
    enum Status { NONE, PENDING, JUSTIFIED, ABUSIVE, UNREVIEWED }

    struct Consent {
        uint64 expiry;
        uint32 uses;
        uint8 purposes; // masque de bits
    }

    struct BreakGlass {
        address who;
        uint64 at;
        Status status;
        uint8 yes;
        uint8 no;
        uint256 recordId;
        bytes32 reasonHash;
    }

    uint64 public constant ACCESS_TTL = 15 minutes;
    uint64 public constant BG_TTL = 1 hours;
    uint64 public constant REVIEW_DEADLINE = 72 hours;
    uint8 public constant REVIEWERS = 2;
    uint8 public constant DENIED_LIMIT = 5;

    MedRoles public immutable roles;
    PatientRecordNFT public immutable records;
    MedToken public immutable consentToken;
    MedToken public immutable accessToken;
    MedToken public immutable researchToken;
    AuditLog public immutable audit;
    InstitutionReputation public immutable reputation;

    mapping(uint256 => mapping(address => Consent)) public consents;
    mapping(uint256 => mapping(address => uint64)) public grants; // fin d'autorisation temporaire
    BreakGlass[] public breakGlasses;
    mapping(uint256 => mapping(address => bool)) public reviewed;

    event ConsentGranted(uint256 indexed id, address indexed to, uint8 purposes, uint32 uses, uint64 expiry);
    event ConsentRevoked(uint256 indexed id, address indexed to);
    event AccessDecided(uint256 indexed id, address indexed who, bool allowed, bytes32 reason);
    event GlassBroken(uint256 indexed bg, uint256 indexed id, address indexed who, address patient, address custodian);
    event GlassReviewed(uint256 indexed bg, Status status);

    constructor(
        MedRoles r, PatientRecordNFT n, MedToken c, MedToken a, MedToken rs, AuditLog l, InstitutionReputation rep
    ) {
        (roles, records, consentToken, accessToken, researchToken, audit, reputation) = (r, n, c, a, rs, l, rep);
    }

    modifier onlyPatient(uint256 id) {
        require(records.ownerOf(id) == msg.sender, "seul le patient");
        _;
    }

    // ------------------------------------------------------------ consentement
    function grant(uint256 id, address to, uint8 purposes, uint32 uses, uint64 expiry) external onlyPatient(id) {
        require(purposes > 0 && purposes < 8 && uses > 0 && expiry > block.timestamp, "consentement invalide");
        (, bool registered,,) = roles.practitioners(to);
        require(registered, "destinataire inconnu");
        _clear(id, to);
        consents[id][to] = Consent(expiry, uses, purposes);
        _rightsToken(purposes).mint(to, uses);
        emit ConsentGranted(id, to, purposes, uses, expiry);
    }

    function revoke(uint256 id, address to) external onlyPatient(id) {
        _endGrant(id, to);
        require(consents[id][to].expiry != 0, "aucun consentement actif");
        _clear(id, to);
        emit ConsentRevoked(id, to);
    }

    /// @dev Un consentement limité à la recherche est représenté par le jeton de recherche.
    function _rightsToken(uint8 purposes) private view returns (MedToken) {
        return purposes == uint8(1 << uint8(Purpose.RESEARCH)) ? researchToken : consentToken;
    }

    function _clear(uint256 id, address to) private {
        Consent memory c = consents[id][to];
        if (c.uses > 0) _rightsToken(c.purposes).burn(to, c.uses);
        delete consents[id][to];
    }

    function _setGrant(uint256 id, address who, uint64 until) private {
        if (grants[id][who] == 0) accessToken.mint(who, 1);
        grants[id][who] = until;
    }

    function _endGrant(uint256 id, address who) private {
        if (grants[id][who] != 0) {
            accessToken.burn(who, 1);
            delete grants[id][who];
        }
    }

    /// @notice Brûle le jeton d'une autorisation expirée. Ouvert à tous : nettoyage sans privilège.
    function sweep(uint256 id, address who) external {
        require(grants[id][who] != 0 && grants[id][who] <= block.timestamp, "autorisation active");
        _endGrant(id, who);
    }

    // ------------------------------------------------------------ accès
    function check(uint256 id, address who, Purpose p) public view returns (bytes32) {
        Consent memory c = consents[id][who];
        if (c.expiry == 0) return "aucun consentement";
        if (block.timestamp >= c.expiry) return "expire";
        if (c.purposes & (1 << uint8(p)) == 0) return "finalite";
        if (c.uses == 0) return "quota";
        return 0;
    }

    function requestAccess(uint256 id, Purpose p) external returns (bool ok) {
        records.ownerOf(id); // le dossier existe
        bytes32 why = roles.isActive(msg.sender) ? check(id, msg.sender, p) : bytes32("inactif");
        ok = why == 0;
        if (ok) {
            Consent storage c = consents[id][msg.sender];
            c.uses--;
            _rightsToken(c.purposes).burn(msg.sender, 1);
            _setGrant(id, msg.sender, uint64(block.timestamp) + ACCESS_TTL);
        } else if (why != "inactif") {
            _deny(msg.sender);
        }
        audit.append(msg.sender, id, uint8(p), ok, why, AuditLog.Level.NORMAL);
        emit AccessDecided(id, msg.sender, ok, why);
    }

    function _deny(address who) private {
        if (roles.recordDenial(who) >= DENIED_LIMIT) {
            roles.suspend(who);
            reputation.incident(roles.institutionOf(who), 1);
        }
    }

    function hasAccess(uint256 id, address who) external view returns (bool) {
        return roles.isActive(who) && grants[id][who] > block.timestamp;
    }

    // ------------------------------------------------------------ bris de glace
    function breakGlass(uint256 id, bytes32 reasonHash) external returns (bool ok) {
        address patient = records.ownerOf(id);
        ok = roles.canBreakGlass(msg.sender) && reasonHash != 0;
        if (ok) {
            _setGrant(id, msg.sender, uint64(block.timestamp) + BG_TTL);
            emit GlassBroken(breakGlasses.length, id, msg.sender, patient, records.recordOf(id).custodian);
            breakGlasses.push(BreakGlass(msg.sender, uint64(block.timestamp), Status.PENDING, 0, 0, id, reasonHash));
        } else if (roles.isActive(msg.sender)) {
            _deny(msg.sender);
        }
        audit.append(msg.sender, id, uint8(Purpose.CARE), ok, reasonHash, AuditLog.Level.RENFORCE);
    }

    function review(uint256 bg, bool justified) external {
        require(roles.hasRole(roles.REVIEWER(), msg.sender), "role non autorise");
        BreakGlass storage b = breakGlasses[bg];
        require(b.status == Status.PENDING, "revue close");
        require(!reviewed[bg][msg.sender], "deja vote");
        reviewed[bg][msg.sender] = true;
        if (justified) b.yes++;
        else b.no++;
        if (b.yes >= REVIEWERS) {
            b.status = Status.JUSTIFIED;
            emit GlassReviewed(bg, b.status);
        } else if (b.no >= REVIEWERS) {
            _abuse(bg, Status.ABUSIVE);
        }
    }

    /// @notice Sans revue dans les 72 h, l'accès est traité comme un incident.
    function expireReview(uint256 bg) external {
        BreakGlass storage b = breakGlasses[bg];
        require(b.status == Status.PENDING && block.timestamp > b.at + REVIEW_DEADLINE, "delai non ecoule");
        _abuse(bg, Status.UNREVIEWED);
    }

    function _abuse(uint256 bg, Status s) private {
        BreakGlass storage b = breakGlasses[bg];
        b.status = s;
        _endGrant(b.recordId, b.who);
        roles.suspend(b.who);
        reputation.incident(roles.institutionOf(b.who), 2);
        emit GlassReviewed(bg, s);
    }
}
