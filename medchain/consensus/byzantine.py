"""Comportements byzantins injectés dans les expériences."""
from ..core.types import block_hash, make_block
from .engine import Engine
from .policy import LEVEL, ROUTINE


class Crash(Engine):
    """Panne franche : le noeud ne répond plus après `down_at` secondes."""
    down_at = 0.0

    def on_message(self, m, src):
        if self.env.now() < self.down_at:
            super().on_message(m, src)
        else:
            self.halted = True


class Mute(Engine):
    """Suit la chaîne mais ne propose ni ne vote."""
    def _send_proposal(self, block, qc): pass
    def _send_vote(self, m, bh): pass


class Equivocator(Engine):
    """Leader : deux blocs différents pour deux moitiés du réseau. Votant : signe les deux."""
    attack_from = 0.0

    def _send_proposal(self, block, qc):
        if qc or self.env.now() < self.attack_from:
            return super()._send_proposal(block, qc)
        self.stats.setdefault("first_attack", self.env.now())
        h = block["header"]
        twin = make_block(h["height"], h["prev"], h["ts"] + 1, h["mode"], self.id, block["txs"],
                          block["last_commit"], block["evidence"], h["state_digest"])
        a, b = self._proposal_msg(block, None), self._proposal_msg(twin, None)
        peers = [i for i in sorted(self.vals) if i != self.id]
        for k, i in enumerate(peers):
            self.env.send(i, a if k % 2 else b)
        for blk, m in ((block, a), (twin, b)):
            self.blocks[block_hash(blk)] = blk
            for phase in ("PREPARE", "COMMIT"):
                vm = self._vote_msg(phase, self.view, block_hash(blk), m["sig"])
                for i in peers:
                    self.env.send(i, vm)

    def _on_propose(self, m, src):
        """Complice : vote pour toute proposition reçue, verrou ou non."""
        if self.env.now() < self.attack_from:
            return super()._on_propose(m, src)
        bh = block_hash(m["block"])
        if m["from"] == self.id or m["v"] != self.view or m["from"] != self._leader(m["v"]):
            return
        self.blocks[bh] = m["block"]
        self._arm()
        for phase in ("PREPARE", "COMMIT"):
            self.env.broadcast(self._vote_msg(phase, m["v"], bh, m["sig"]))


class Downgrader(Engine):
    """Leader malveillant : étiquette des données sensibles en ROUTINE pour abaisser le quorum."""
    def _build(self, mode):
        b = super()._build(mode)
        if b and LEVEL[mode] > 0:
            h = b["header"]
            self.stats["downgrades"] += 1
            b = make_block(h["height"], h["prev"], h["ts"], ROUTINE, self.id, b["txs"], b["last_commit"],
                           b["evidence"], h["state_digest"])
        return b


BEHAVIORS = {"honest": Engine, "crash": Crash, "mute": Mute, "equivocate": Equivocator, "downgrade": Downgrader}
