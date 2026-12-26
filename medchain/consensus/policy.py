"""Politiques de validation : ce qui change d'un mode à l'autre, et ce qui ne change jamais.

Invariant de sûreté : tout quorum pèse STRICTEMENT plus de 2/3 du poids total. Deux quorums,
même de modes différents, partagent donc plus de 1/3 du poids, soit au moins un noeud honnête.
"""
from dataclasses import dataclass

URGENT, ROUTINE, SENSITIVE, STRICT = "URGENT", "ROUTINE", "SENSITIVE", "STRICT"
MODES = (URGENT, ROUTINE, SENSITIVE, STRICT)
LEVEL = {URGENT: 0, ROUTINE: 0, SENSITIVE: 1, STRICT: 2}


@dataclass(frozen=True)
class Policy:
    q_num: int          # quorum de poids : > 2/3 toujours, et >= q_num/q_den
    q_den: int
    head_num: int       # part minimale des établissements actifs (en nombre)
    head_den: int
    categories: int     # nombre minimal de catégories d'établissements signataires
    batch: int          # taille maximale du bloc
    wait: float         # attente de remplissage (s)
    linear: bool        # True : votes agrégés par le leader ; False : diffusion à tous


POLICIES = {
    URGENT:    Policy(2, 3, 0, 1, 1, 1000, 0.00, False),
    ROUTINE:   Policy(2, 3, 0, 1, 1, 1000, 0.25, True),
    SENSITIVE: Policy(2, 3, 1, 2, 2, 1000, 0.10, False),
    STRICT:    Policy(3, 4, 2, 3, 3, 200, 0.10, False),
}


def quorum_ok(signers, vals: dict, pol: Policy) -> bool:
    """vals : identifiant -> (poids entier, catégorie, clé publique) des validateurs actifs."""
    s = [i for i in set(signers) if i in vals]
    total = sum(v[0] for v in vals.values())
    w = sum(vals[i][0] for i in s)
    if total == 0 or 3 * w <= 2 * total or pol.q_den * w < pol.q_num * total:
        return False
    if pol.head_den * len(s) < pol.head_num * len(vals):
        return False
    available = len({v[1] for v in vals.values()})
    return len({vals[i][1] for i in s}) >= min(pol.categories, available)


def exceeds_third(signers, vals: dict) -> bool:
    """Plus de 1/3 du poids : au moins un signataire honnête (pré-autorisation d'urgence)."""
    total = sum(v[0] for v in vals.values())
    return total > 0 and 3 * sum(vals[i][0] for i in set(signers) if i in vals) > total
