"""Réputation médicale des établissements (entiers, échelle PPM = 1 000 000).

  poids = P * (0,45 C + 0,35 I + 0,20 A)
  P participation, C conformité au protocole, I absence d'incidents, A certification valide.
P est multiplicatif : le poids de vote d'un établissement absent ne sert qu'à bloquer le quorum.
"""
PPM = 1_000_000
WINDOW = 10           # blocs d'absence tolérés avant décroissance
P_MIN, W_MIN = 50_000, 20_000
COOLDOWN = 20         # blocs sans rôle de leader après un tour raté
JAIL = 200            # durée de quarantaine en blocs


def new_validator(pub, category, height, cert_until):
    return {"pub": pub, "cat": category, "P": PPM, "C": 800_000, "I": PPM, "cert": cert_until,
            "seen": height, "jail": 0, "cool": 0, "slashes": 0}


def score(v, height) -> int:
    cert = PPM if v["cert"] >= height else 200_000
    return v["P"] * (45 * v["C"] + 35 * v["I"] + 20 * cert) // (100 * PPM)


def weight(v, height, static=False) -> int:
    if static:
        return PPM
    return 0 if v["jail"] > height else max(W_MIN, score(v, height))


def on_block(vals, height, proposer, signers, failed_leaders):
    """Mise à jour après application du bloc `height`, avec les signataires du bloc précédent."""
    present = set(signers) | {proposer}
    for i, v in vals.items():
        if i in present:
            v["seen"] = height
            v["P"] = min(PPM, v["P"] + 250_000)
        elif height - v["seen"] > WINDOW:
            v["P"] = max(P_MIN, v["P"] * 8 // 10)
        v["I"] = min(PPM, v["I"] + 1_000)
    if proposer in vals:
        v = vals[proposer]
        v["C"] += (PPM - v["C"]) * 5 // 100
    for i in failed_leaders:
        if i in vals:
            vals[i]["C"] = vals[i]["C"] * 85 // 100
            vals[i]["cool"] = height + COOLDOWN


def slash(v, height):
    """Preuve cryptographique de double signature : quarantaine et chute de conformité."""
    v["C"] = v["C"] * 2 // 10
    v["jail"] = height + JAIL
    v["slashes"] += 1


def incident(v, severity=1):
    for _ in range(severity):
        v["I"] = v["I"] * 6 // 10
