"""Pseudonymes par domaine : deux établissements ne peuvent pas rapprocher un même patient
sans une attestation de lien signée par ce patient (corrélation contrôlée)."""
import hashlib
import hmac
from .primitives import verify


def pseudonym(secret: bytes, domain: str) -> str:
    return "P-" + hmac.new(secret, b"pseudo|" + domain.encode(), hashlib.sha256).hexdigest()[:24]


def link_attestation(key_a, key_b, pa: str, pb: str, purpose: str, expiry: int) -> dict:
    """Le patient signe avec les clés de ses DEUX pseudonymes."""
    body = {"a": pa, "b": pb, "purpose": purpose, "expiry": expiry}
    return {**body, "sa": key_a.sign(body), "sb": key_b.sign(body)}


def check_link(att: dict, pub_a: str, pub_b: str, now: int) -> bool:
    body = {k: att[k] for k in ("a", "b", "purpose", "expiry")}
    return now < att["expiry"] and verify(pub_a, body, att["sa"]) and verify(pub_b, body, att["sb"])
