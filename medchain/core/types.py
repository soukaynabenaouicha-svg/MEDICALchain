"""Transactions et blocs. Les objets sont des dictionnaires JSON : le même format circule
dans le simulateur et sur TCP."""
from ..crypto.primitives import KeyPair, hobj, merkle_root, verify


def make_tx(key: KeyPair, sender: str, kind: str, payload: dict, nonce: str, ts: int) -> dict:
    body = {"kind": kind, "from": sender, "data": payload, "nonce": nonce, "ts": ts}
    return {**body, "id": hobj(body), "sig": key.sign(body)}


def tx_body(tx):
    return {k: tx[k] for k in ("kind", "from", "data", "nonce", "ts")}


def tx_wellformed(tx) -> bool:
    try:
        return isinstance(tx["data"], dict) and tx["id"] == hobj(tx_body(tx)) and isinstance(tx["sig"], str)
    except (KeyError, TypeError):
        return False


def tx_signed_by(tx, pub: str) -> bool:
    return verify(pub, tx_body(tx), tx["sig"])


def make_block(height, prev, ts, mode, proposer, txs, last_commit, evidence, state_digest) -> dict:
    header = {"height": height, "prev": prev, "ts": ts, "mode": mode, "proposer": proposer,
              "tx_root": merkle_root([t["id"] + t["sig"] for t in txs]),
              "commit_root": hobj(last_commit), "evidence_root": hobj(evidence),
              "state_digest": state_digest}
    return {"header": header, "txs": txs, "last_commit": last_commit, "evidence": evidence}


def block_hash(block) -> str:
    return hobj(block["header"])


def roots_ok(b) -> bool:
    """Le contenu correspond à l'en-tête. L'identifiant de chaque transaction est recalculé : sans
    cela, un pair pourrait altérer les données d'un bloc transmis lors d'une synchronisation."""
    h = b["header"]
    return (all(tx_wellformed(t) for t in b["txs"])
            and h["tx_root"] == merkle_root([t["id"] + t["sig"] for t in b["txs"]])
            and h["commit_root"] == hobj(b["last_commit"]) and h["evidence_root"] == hobj(b["evidence"]))
