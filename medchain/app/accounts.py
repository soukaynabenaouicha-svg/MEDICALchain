"""Comptes de l'application web : noms, mots de passe et sessions restent hors de la blockchain.

La chaîne ne voit que l'identifiant pseudonyme (PAT-..., DR-...). Prototype : le serveur garde les
clés de signature à la place des utilisateurs ; en production, chacun garderait la sienne."""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

SESSION = 8 * 3600
MAX_FAIL, LOCK_S = 5, 30


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


class Accounts:
    def __init__(self, path):
        self.path, self.lock, self.sessions, self.fails = path, threading.RLock(), {}, {}
        self.db = {"users": {}, "requests": [], "reasons": {}, "seeded": False}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.db = json.load(f)

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.db, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    def create(self, email, password, name, role, chain_id, **extra):
        email, name = email.strip().lower(), name.strip()
        if "@" not in email or len(email) > 120 or not 2 <= len(name) <= 80:
            raise ValueError("nom ou adresse e-mail invalide")
        if not 8 <= len(password) <= 200:
            raise ValueError("mot de passe : 8 caractères au minimum")
        salt = secrets.token_hex(16)
        u = {"email": email, "name": name, "role": role, "id": chain_id, "salt": salt,
             "hash": _hash(password, salt), "status": "ACTIVE", "seen": 0, **extra}
        with self.lock:
            if email in self.db["users"]:
                raise ValueError("cette adresse a déjà un compte")
            self.db["users"][email] = u
            self.save()
        return u

    def login(self, email, password):
        email = email.strip().lower()
        n, since = self.fails.get(email, (0, 0))
        if n >= MAX_FAIL and time.time() - since < LOCK_S:
            raise PermissionError("trop d'essais : attendez 30 secondes")
        u = self.db["users"].get(email)
        good = hmac.compare_digest(_hash(password, u["salt"] if u else "00" * 16), u["hash"] if u else "")
        if not good:
            self.fails[email] = ((n if n < MAX_FAIL else 0) + 1, time.time())
            raise PermissionError("e-mail ou mot de passe incorrect")
        self.fails.pop(email, None)
        return u

    def open_session(self, u):
        t = secrets.token_urlsafe(32)
        self.sessions[t] = (u["email"], time.time() + SESSION)
        return t

    def user(self, token):
        email, end = self.sessions.get(token, (None, 0))
        if time.time() > end:
            self.sessions.pop(token, None)
            return None
        return self.db["users"].get(email)

    def by_id(self, chain_id):
        return next((u for u in self.db["users"].values() if u["id"] == chain_id), None)

    def name(self, chain_id):
        u = self.by_id(chain_id)
        return u["name"] if u else chain_id
