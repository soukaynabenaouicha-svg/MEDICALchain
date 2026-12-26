"""Détection du contexte médical. Fonction pure de (transaction, état) : chaque validateur la
recalcule, donc un leader ne peut pas faire passer une donnée génétique pour de la routine.
Tout est en entiers (pour mille) pour rester déterministe d'une machine à l'autre."""
from .policy import LEVEL, ROUTINE, SENSITIVE, STRICT, URGENT

SENSITIVITY = {"admin": 100, "research_anon": 300, "imaging": 500, "clinical": 500, "genetic": 1000}
W_SENS, W_RISK, W_ACT = 500, 300, 200
T_SENSITIVE, T_STRICT = 200_000, 650_000   # seuils sur une échelle de 0 à 1 000 000


def features(tx, st) -> dict:
    d, rec = tx["data"], None
    if "record" in d:
        rec = st.records.get(d["record"])
    who = st.identities.get(tx["from"], {})
    dtype = rec["dtype"] if rec else d.get("dtype", "admin")
    external = bool(rec and who.get("inst") and who["inst"] != rec["custodian"])
    actors = {x for x in (who.get("inst"), rec and rec["custodian"]) if x} | set(map(str, d.get("parties", [])[:5]))
    risk = 400 * external + 300 * (d.get("purpose") == "RESEARCH") + 100 * min(3, st.denied.get(tx["from"], 0))
    return {"dtype": dtype, "sens": SENSITIVITY.get(dtype, 1000), "risk": min(1000, risk),
            "actors": min(1000, 500 * max(0, len(actors) - 1)), "n_actors": len(actors)}


def score(f) -> int:
    return W_SENS * f["sens"] + W_RISK * f["risk"] + W_ACT * f["actors"]


def classify(tx, st) -> str:
    if tx["kind"] in ("BREAK_GLASS", "CONSENT_REVOKE"):
        return URGENT      # une révocation protège le patient : elle passe elle aussi en tête
    f = features(tx, st)
    if f["dtype"] == "genetic":
        base = STRICT      # plancher non négociable
    else:
        s = score(f)
        base = STRICT if s >= T_STRICT else SENSITIVE if s >= T_SENSITIVE else ROUTINE
    if st.alert and base != STRICT:
        base = STRICT if base == SENSITIVE else SENSITIVE
    return base


def allowed_in(mode: str, tx_mode: str) -> bool:
    """Une transaction peut être traitée plus strictement que nécessaire, jamais moins."""
    return LEVEL[mode] >= LEVEL[tx_mode]
