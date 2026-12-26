"""Stockage hors chaîne adressé par contenu (à la manière d'IPFS) : ne voit que du chiffré."""
import hashlib
import os


class ContentStore:
    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def put(self, blob: bytes) -> str:
        cid = hashlib.sha256(blob).hexdigest()
        with open(os.path.join(self.root, cid), "wb") as f:
            f.write(blob)
        return cid

    def get(self, cid: str) -> bytes:
        if len(cid) != 64 or any(c not in "0123456789abcdef" for c in cid):
            raise ValueError("identifiant de contenu invalide")
        with open(os.path.join(self.root, cid), "rb") as f:
            blob = f.read()
        if hashlib.sha256(blob).hexdigest() != cid:
            raise ValueError("contenu altéré")
        return blob
