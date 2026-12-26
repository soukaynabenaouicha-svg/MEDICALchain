"""Preuve à divulgation nulle : « la catégorie cachée dans l'engagement appartient à l'ensemble
autorisé », sans révéler laquelle.

Engagement de Pedersen C = g^m h^r et preuve OU de Cramer-Damgård-Schoenmakers rendue non
interactive par Fiat-Shamir, dans le sous-groupe d'ordre q du groupe MODP 2048 bits (RFC 3526).
"""
import hashlib
import secrets

p = int("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
        "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
        "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
        "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
        "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
        "15728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
q = (p - 1) // 2
g = 4  # carré, donc générateur du sous-groupe d'ordre q


def _hash_to_group(tag: bytes) -> int:
    x = b"".join(hashlib.sha256(tag + bytes([i])).digest() for i in range(9))
    return pow(int.from_bytes(x, "big") % p, 2, p)  # log_g(h) inconnu


h = _hash_to_group(b"medchain-pedersen-h")


def commit(m: int) -> tuple[int, int]:
    r = secrets.randbelow(q)
    return pow(g, m, p) * pow(h, r, p) % p, r


def _challenge(C, allowed, A, ctx: str) -> int:
    d = hashlib.sha512(repr((p, g, h, C, tuple(allowed), tuple(A), ctx)).encode()).digest()
    return int.from_bytes(d, "big") % q


def prove(m: int, r: int, allowed: list[int], ctx: str) -> dict:
    if m not in allowed:
        raise ValueError("catégorie non autorisée : aucune preuve possible")
    C = pow(g, m, p) * pow(h, r, p) % p
    A, e, z = [], [], []
    k = secrets.randbelow(q)
    for v in allowed:
        if v == m:
            A.append(pow(h, k, p)); e.append(None); z.append(None)
        else:  # branche simulée
            ei, zi = secrets.randbelow(q), secrets.randbelow(q)
            Y = C * pow(pow(g, v, p), -1, p) % p
            A.append(pow(h, zi, p) * pow(Y, -ei, p) % p); e.append(ei); z.append(zi)
    c = _challenge(C, allowed, A, ctx)
    i = allowed.index(m)
    e[i] = (c - sum(x for x in e if x is not None)) % q
    z[i] = (k + e[i] * r) % q
    return {"A": A, "e": e, "z": z}


def check(C: int, allowed: list[int], proof: dict, ctx: str) -> bool:
    A, e, z = proof["A"], proof["e"], proof["z"]
    if not len(A) == len(e) == len(z) == len(allowed):
        return False
    if not (0 < C < p and pow(C, q, p) == 1) or any(not 0 < a < p for a in A):
        return False
    if sum(e) % q != _challenge(C, allowed, A, ctx):
        return False
    for v, a, ei, zi in zip(allowed, A, e, z):
        Y = C * pow(pow(g, v, p), -1, p) % p
        if pow(h, zi, p) != a * pow(Y, ei, p) % p:
            return False
    return True
