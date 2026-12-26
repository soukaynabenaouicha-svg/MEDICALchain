"""Partage de secret de Shamir sur un corps premier (clé de 256 bits)."""
import secrets

P = 2**521 - 1


def split(secret: bytes, t: int, n: int) -> list[tuple[int, int]]:
    if not 1 <= t <= n:
        raise ValueError("seuil invalide")
    s = int.from_bytes(secret, "big")
    if s >= P:
        raise ValueError("secret trop grand")
    coef = [s] + [secrets.randbelow(P) for _ in range(t - 1)]
    out = []
    for x in range(1, n + 1):
        y = 0
        for c in reversed(coef):
            y = (y * x + c) % P
        out.append((x, y))
    return out


def combine(shares: list[tuple[int, int]], length: int = 32) -> bytes:
    if len({x for x, _ in shares}) != len(shares):
        raise ValueError("parts dupliquées")
    s = 0
    for i, (xi, yi) in enumerate(shares):
        num = den = 1
        for j, (xj, _) in enumerate(shares):
            if i != j:
                num = num * -xj % P
                den = den * (xi - xj) % P
        s = (s + yi * num * pow(den, -1, P)) % P
    if s.bit_length() > 8 * length:
        raise ValueError("reconstruction impossible : parts insuffisantes ou altérées")
    return s.to_bytes(length, "big")
