"""Primitives : sérialisation canonique, SHA-256, signatures Ed25519, racine de Merkle."""
import hashlib
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

RAW = dict(separators=(",", ":"), sort_keys=True)


def canon(obj) -> bytes:
    return json.dumps(obj, **RAW).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hobj(obj) -> str:
    return sha(canon(obj))


def merkle_root(leaves):
    """Racine de Merkle ; feuilles et noeuds internes ont des préfixes distincts."""
    level = [hashlib.sha256(b"\x00" + x.encode()).digest() for x in leaves]
    if not level:
        return sha(b"empty")
    while len(level) > 1:
        nxt = [hashlib.sha256(b"\x01" + level[i] + level[i + 1]).digest() for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])  # noeud impair promu, jamais dupliqué
        level = nxt
    return level[0].hex()


class KeyPair:
    def __init__(self, seed: bytes | None = None):
        self._sk = Ed25519PrivateKey.from_private_bytes(seed) if seed else Ed25519PrivateKey.generate()
        self.pub = self._sk.public_key().public_bytes_raw().hex()

    @classmethod
    def from_label(cls, label: str):
        """Clé déterministe, réservée aux tests et aux simulations reproductibles."""
        return cls(hashlib.sha256(b"medchain-test|" + label.encode()).digest())

    def sign(self, obj) -> str:
        return self._sk.sign(canon(obj)).hex()


_cache: dict = {}


def verify(pub: str, obj, sig: str) -> bool:
    """Vérifie une signature. Un cache évite de refaire le même calcul pour les noeuds
    simulés dans un même processus ; le coût CPU simulé, lui, est facturé à chaque noeud."""
    if not isinstance(sig, str) or not isinstance(pub, str):
        return False
    data = canon(obj)
    key = (pub, data, sig)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(bytes.fromhex(sig), data)
        ok = True
    except (InvalidSignature, ValueError):
        ok = False
    if len(_cache) > 200_000:
        _cache.clear()
    _cache[key] = ok
    return ok
