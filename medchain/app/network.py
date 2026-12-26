"""Réseau local complet : n établissements sur de vraies connexions TCP + passerelle hospitalière."""
import asyncio
import json
import os
import secrets
import socket
import threading
import time
from ..consensus.byzantine import BEHAVIORS
from ..consensus.engine import Config
from ..consensus.policy import exceeds_third
from ..core.types import make_tx
from ..crypto import envelope, shamir
from ..crypto.primitives import sha, verify
from ..network.tcp import Peer
from ..storage.chainstore import ChainStore
from ..storage.offchain import ContentStore
from .genesis import genesis, key, vid
from .keyguard import KeyGuard, open_record, threshold


def _ports(n):
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


class LocalNetwork:
    """Usage : démonstration et tests. Les clés de test sont déterministes, jamais pour un vrai usage."""

    def __init__(self, n=7, datadir="data", behaviors=None):
        os.makedirs(datadir, exist_ok=True)
        self.n, self.lock = n, threading.Lock()
        gpath = os.path.join(datadir, "genesis.json")
        if os.path.exists(gpath):
            with open(gpath) as f:
                self.genesis = json.load(f)
        else:
            self.genesis = genesis(n, patients=n, ts=int(time.time() * 1000))
            with open(gpath, "w") as f:
                json.dump(self.genesis, f)
        ids = [vid(i) for i in range(n)]
        if sorted(self.genesis["validators"]) != ids:
            raise ValueError("le dossier de données correspond à un autre nombre de noeuds")
        ports = _ports(n + 1)
        peers = {i: ("127.0.0.1", p, key(i).pub) for i, p in zip(ids + ["client"], ports)}
        self.peers = {i: Peer(i, key(i), peers) for i in peers}
        self.nodes, self.guards = {}, {}
        for i in ids:
            cls = BEHAVIORS[(behaviors or {}).get(i, "honest")]
            self.nodes[i] = cls(i, key(i), self.genesis, self.peers[i], Config(),
                                ChainStore(os.path.join(datadir, f"{i}.jsonl")))
            self.peers[i].handler = self.nodes[i].on_message
            self.guards[i] = KeyGuard(self.nodes[i], os.path.join(datadir, f"{i}.parts"))
        self.store = ContentStore(os.path.join(datadir, "offchain"))
        self.preauth, self.sent, self.committed = {}, {}, {}
        self.view = self.nodes[next(i for i in ids if (behaviors or {}).get(i, "honest") == "honest")]
        self.view.on_commit = self._on_commit
        self.peers["client"].handler = self._on_client
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)

    def start(self):
        self.thread.start()
        for p in self.peers.values():
            asyncio.run_coroutine_threadsafe(p.start(), self.loop).result(5)
        time.sleep(0.5)
        return self

    def stop(self):
        for p in self.peers.values():
            asyncio.run_coroutine_threadsafe(p.stop(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)

    def on_loop(self, fn):
        """Exécute fn dans la boucle réseau : aucun accès concurrent à l'état des noeuds."""
        async def run():
            return fn()
        return asyncio.run_coroutine_threadsafe(run(), self.loop).result(10)

    def _on_commit(self, node, block, receipts, qc):
        for txid, ok, why in receipts:
            self.committed[txid] = {"ok": ok, "why": why, "height": block["header"]["height"],
                                    "mode": block["header"]["mode"], "at": time.time()}

    def _on_client(self, m, src):
        if m["t"] == "PREAUTH" and m["tx"] in self.sent and src == m["from"] \
                and verify(key(src).pub, ["preauth", m["tx"]], m["sig"]):
            c = self.preauth.setdefault(m["tx"], {"tx": self.sent[m["tx"]][0], "sigs": {}, "at": None})
            c["sigs"][src] = m["sig"]
            if c["at"] is None and exceeds_third(c["sigs"], self.view.state.valset()):
                c["at"] = time.time()

    # ---- opérations de la passerelle ----
    def submit(self, sender, kind, data, wait=True):
        tx = make_tx(key(sender), sender, kind, data, secrets.token_hex(8), int(time.time() * 1000))
        self.sent[tx["id"]] = (tx, time.time())
        self.on_loop(lambda: [self.peers["client"].send(i, {"t": "TX", "tx": tx}) for i in self.nodes])
        return self.wait(tx["id"]) if wait else tx["id"]

    def wait(self, txid, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if txid in self.committed:
                r = self.committed[txid]
                return {**r, "tx": txid, "ms": round(1000 * (r["at"] - self.sent[txid][1]))}
            time.sleep(0.004)
        raise TimeoutError("transaction non finalisée")

    def mint(self, doctor, patient, dtype, document: dict):
        """Chiffre côté client, dépose hors chaîne, répartit la clé, inscrit l'empreinte."""
        record = f"{patient}/{dtype}-{secrets.token_hex(3)}"
        plain = json.dumps(document, ensure_ascii=False).encode()
        k, blob = envelope.encrypt(plain, record.encode())
        cid = self.store.put(blob)
        for g, s in zip(self.guards.values(), shamir.split(k, threshold(self.n), self.n)):
            self.on_loop(lambda g=g, s=s: g.store(record, s))
        r = self.submit(doctor, "RECORD_MINT", {"record": record, "owner": patient, "dtype": dtype,
                                               "hash": sha(blob), "cid": cid})
        return {**r, "record": record}

    def read(self, doctor, record, cert=None):
        """Demande les parts de clé aux gardiens, puis déchiffre chez le praticien."""
        box = envelope.BoxKey()
        req = {"who": doctor, "record": record, "box": box.pub.hex()}
        sig = key(doctor).sign(["release", req])
        parts = self.on_loop(lambda: [g.release(req, sig, cert) for g in self.guards.values()])
        rec = self.on_loop(lambda: self.view.state.records.get(record))
        if not rec:
            raise PermissionError("dossier inconnu")
        return json.loads(open_record(parts, box, threshold(self.n), self.store.get(rec["cid"]), record))

    def emergency(self, doctor, record, reason):
        """Bris de glace : rend la main dès le certificat > 1/3, sans attendre le bloc."""
        txid = self.submit(doctor, "BREAK_GLASS", {"record": record, "reason": reason}, wait=False)
        end = time.time() + 5
        while time.time() < end:
            c = self.preauth.get(txid)
            if c and c["at"]:
                return {"tx": txid, "ms": round(1000 * (c["at"] - self.sent[txid][1]), 1),
                        "cert": {"tx": c["tx"], "sigs": dict(c["sigs"])}}
            time.sleep(0.001)
        raise PermissionError("pré-autorisation refusée")

    def settle(self, timeout=5):
        """Attend que tous les noeuds en marche soient à la même hauteur."""
        end = time.time() + timeout
        while time.time() < end:
            if len({len(x.chain) for x in self.nodes.values() if not x.halted}) == 1:
                return
            time.sleep(0.02)
