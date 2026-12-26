"""Chiffrement côté client (AES-256-GCM) et scellement d'une part de clé vers un praticien (X25519)."""
import os
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def encrypt(plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
    """Renvoie (clé de données, nonce||chiffré). aad lie le chiffré à l'identifiant du dossier."""
    key, nonce = AESGCM.generate_key(256), os.urandom(12)
    return key, nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def decrypt(key: bytes, blob: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad)


class BoxKey:
    def __init__(self):
        self._sk = X25519PrivateKey.generate()
        self.pub = self._sk.public_key().public_bytes_raw()

    def open(self, box: bytes) -> bytes:
        shared = self._sk.exchange(X25519PublicKey.from_public_bytes(box[:32]))
        return AESGCM(_kdf(shared, box[:32] + self.pub)).decrypt(box[32:44], box[44:], None)


def _kdf(shared, info):
    return HKDF(hashes.SHA256(), 32, None, b"medchain-box" + info).derive(shared)


def seal(pub: bytes, data: bytes) -> bytes:
    eph = X25519PrivateKey.generate()
    epub = eph.public_key().public_bytes_raw()
    nonce = os.urandom(12)
    key = _kdf(eph.exchange(X25519PublicKey.from_public_bytes(pub)), epub + pub)
    return epub + nonce + AESGCM(key).encrypt(nonce, data, None)
