"""Consensus Médical Contextuel (CMC) : moteur d'un noeud validateur.

Coeur commun à tous les modes : BFT à deux phases avec verrou (PREPARE puis COMMIT), une
hauteur à la fois. Le mode du bloc, déduit du contexte, règle le quorum, la taille du bloc,
l'attente et le schéma de diffusion. Le moteur ne connaît ni sockets ni horloge : tout passe
par `env` (now, send, broadcast, timer), fourni par le simulateur ou par TCP.
"""
import hashlib
from collections import OrderedDict, defaultdict
from ..core.types import block_hash, make_block, roots_ok, tx_signed_by, tx_wellformed
from ..crypto.primitives import KeyPair, verify
from ..execution.state import State
from . import reputation as rep
from .context import allowed_in, classify
from .policy import MODES, POLICIES, ROUTINE, SENSITIVE, STRICT, URGENT, Policy, exceeds_third, quorum_ok

PREPARE, COMMIT = "PREPARE", "COMMIT"
HEARTBEAT, SLOW_HEARTBEAT = 0.25, 5.0   # intervalle des blocs de battement (s)
PRESENCE = 8              # un établissement non vu depuis 8 blocs est présumé absent
STRICT_MAX_WAIT = 1.0     # au-delà, un bloc strict passe même si des urgences attendent
STATIC = Policy(2, 3, 0, 1, 1, 1000, 0.10, False)   # référence : BFT uniforme, file unique


class Config:
    def __init__(self, adaptive=True, static_weights=False, hysteresis=True, timeout=1.0):
        self.adaptive, self.static_weights = adaptive, static_weights
        self.hysteresis, self.timeout = hysteresis, timeout


def leader(vals, h, v, chain=""):
    """Tirage pondéré par la réputation, sans remise entre les vues d'une même hauteur.
    Un établissement qui vient de rater son tour est écarté du rôle de leader pendant COOLDOWN
    blocs (il continue à voter) ; il ne revient qu'à défaut d'autre candidat.
    La graine (chaîne, hauteur, vue) ne dépend pas du bloc précédent : un leader ne peut pas la manipuler."""
    def fresh():
        return ({i: vals[i][0] for i in sorted(vals) if vals[i][3]},
                {i: vals[i][0] for i in sorted(vals) if not vals[i][3]})
    pool, spare = fresh()
    who = None
    for k in range(v + 1):
        if not pool:
            pool, spare = spare, {}
        if not pool:
            pool, spare = fresh()
            pool, spare = (pool, spare) if pool else (spare, {})
        r = int.from_bytes(hashlib.sha256(f"leader|{chain}|{h}|{k}".encode()).digest(), "big") % sum(pool.values())
        for i, w in pool.items():
            if r < w:
                who = i
                break
            r -= w
        del pool[who]
    return who


class Engine:
    def __init__(self, nid: str, key: KeyPair, genesis: dict, env, cfg: Config | None = None, store=None):
        self.id, self.key, self.env, self.cfg = nid, key, env, cfg or Config()
        self.state = State(genesis, self.cfg.static_weights, self.cfg.hysteresis)
        self.chain_id = self.state.last_hash[:16]
        self.store, self.on_commit, self.halted = store, None, False
        self.chain, self.qcs = [], []            # blocs et certificats, hauteurs 1..n
        self.pool = {m: OrderedDict() for m in MODES}   # txid -> (tx, arrivée)
        self.pooled = {}
        self.evidence, self.future, self.preauth_sent = {}, defaultdict(list), set()
        self.defer_until = defaultdict(float)    # voie -> date de reprise
        self.stats = defaultdict(int)
        self.syncing = -1.0
        self.wake_at, self.last_time, self.strict_failures = None, env.now(), 0
        if store:
            for b, qc in store.load():
                if not (roots_ok(b) and self._check_qc(qc, b)):
                    raise ValueError("journal local corrompu")
                self._apply(b, qc)
        self._new_height()

    # ---------------------------------------------------------------- utilitaires
    @property
    def height(self):
        return self.state.height + 1

    @property
    def vals(self):
        return self.state.valset()

    def policy(self, mode):
        return POLICIES[mode] if self.cfg.adaptive else STATIC

    def _new_height(self):
        self.view, self.lock, self.proposals, self.blocks = 0, None, {}, {}
        self.approved = {}        # bloc -> premier certificat PREPARE au quorum du mode
        self.votes = {PREPARE: defaultdict(dict), COMMIT: defaultdict(dict)}
        self.vote_seen, self.voted, self.nv = {}, {PREPARE: set(), COMMIT: set()}, defaultdict(dict)
        self.certified, self.proposed, self.pending = set(), set(), defaultdict(list)
        self.timer_view = None
        self.wake_at = None

    def _active(self):
        return self.id in self.vals

    def _lead(self, vals, h, v):
        return leader(vals, h, v, self.chain_id)

    def _leader(self, v=None):
        return self._lead(self.vals, self.height, self.view if v is None else v)

    def _bcast(self, msg):
        self.env.broadcast(msg)
        self.on_message(msg, self.id)

    # ---------------------------------------------------------------- mempool
    def _pub(self, tx):
        return self.state.pub_of(tx["from"])

    def add_tx(self, tx):
        if not tx_wellformed(tx) or tx["id"] in self.state.seen or tx["id"] in self.pooled:
            return False
        pub = self._pub(tx)
        if not pub or not tx_signed_by(tx, pub):
            self.stats["rejected"] += 1
            return False
        mode = classify(tx, self.state) if self.cfg.adaptive else ROUTINE
        self.pool[mode][tx["id"]] = (tx, self.env.now())
        self.pooled[tx["id"]] = mode
        if tx["kind"] == "BREAK_GLASS" and self.cfg.adaptive and self._active() \
                and tx["id"] not in self.preauth_sent and self.state.can_break_glass(tx):
            # Pré-autorisation : le noeud s'engage à faire inscrire la transaction. Il la relaie.
            self.preauth_sent.add(tx["id"])
            self.env.broadcast({"t": "TX", "tx": tx})
            self.env.send("client", {"t": "PREAUTH", "tx": tx["id"], "from": self.id,
                                     "sig": self.key.sign(["preauth", tx["id"]])})
        self._poke()
        return True

    def _reclassify(self):
        items = sorted((x for q in self.pool.values() for x in q.values()), key=lambda x: x[1])
        for q in self.pool.values():
            q.clear()
        for tx, t in items:
            m = classify(tx, self.state) if self.cfg.adaptive else ROUTINE
            self.pool[m][tx["id"]], self.pooled[tx["id"]] = (tx, t), m

    def _drop(self, txid):
        m = self.pooled.pop(txid, None)
        if m:
            self.pool[m].pop(txid, None)

    def _lane(self):
        """Voie à servir : (mode, None) si prête, (None, délai) s'il faut attendre, (None, None) si vide.

        Une transaction urgente n'attend jamais, mais elle ne monopolise pas la chaîne : elle
        voyage dans le prochain bloc, quel que soit son mode (sauf STRICT, qui peut échouer)."""
        now, best, wait, urgent = self.env.now(), None, None, bool(self.pool[URGENT])
        for m in (ROUTINE, SENSITIVE, STRICT):
            lane = self.pool[m]
            if not lane:
                continue
            if self.defer_until[m] > now:
                d = self.defer_until[m] - now
                wait = d if wait is None else min(wait, d)
                continue
            pol, age = self.policy(m), now - next(iter(lane.values()))[1]
            if m == STRICT and (urgent and age < STRICT_MAX_WAIT or not self._strict_feasible()):
                continue
            if len(lane) >= pol.batch or age >= pol.wait - 1e-9:
                key = age * (1.5 if m == SENSITIVE else 1.0)
                if best is None or key > best[0]:
                    best = (key, m)
            else:
                d = pol.wait - age
                wait = d if wait is None else min(wait, d)
        if best is None and urgent:
            return URGENT, None
        if best is None and self.evidence:
            return ROUTINE, None
        if best is None and self.pool[STRICT]:
            # Bloc de battement : la chaîne avance à vide, l'absence des noeuds muets est constatée,
            # leur poids baisse, et le quorum strict redevient atteignable.
            d = self.last_time + self._heartbeat() - now
            if d <= 1e-9:
                return ROUTINE, None
            wait = d if wait is None else min(wait, d)
        return (best[1], None) if best else (None, wait)

    def _absent(self):
        st = self.state
        return [i for i in self.vals if self.height - st.validators[i]["seen"] > PRESENCE]

    def _strict_feasible(self) -> bool:
        """Inutile de gaspiller une vue si les établissements vus récemment n'atteignent pas le quorum."""
        absent = set(self._absent())
        return quorum_ok([i for i in self.vals if i not in absent], self.vals, self.policy(STRICT))

    def _heartbeat(self) -> float:
        """Rapide tant qu'un poids d'absent peut encore baisser, lent ensuite."""
        return HEARTBEAT if any(self.state.validators[i]["P"] > rep.P_MIN for i in self._absent()) \
            or self._strict_feasible() else SLOW_HEARTBEAT

    # ---------------------------------------------------------------- proposition
    def _poke(self):
        """Avance si possible : propose quand on est leader, arme le minuteur sinon."""
        if self.halted or not self._active():
            return
        mode, wait = self._lane()
        if self.view == 0 and mode is None and self.lock is None:
            if wait is not None:
                t = self.env.now() + wait
                if self.wake_at is None or t < self.wake_at - 1e-6:
                    self.wake_at = t
                    h = self.height
                    self.env.timer(wait + 1e-4, lambda: self._wake(h, t))
            return
        self._arm()
        if self._leader() == self.id and self.view not in self.proposed:
            if self.view == 0:
                self._propose(mode)
            elif quorum_ok(self.nv[self.view], self.vals, STATIC):
                self._propose(mode)

    def _wake(self, h, t):
        if h == self.height and self.wake_at == t:
            self.wake_at = None
            self._poke()

    def _arm(self):
        if self.timer_view == self.view:
            return
        self.timer_view = self.view
        h, v = self.height, self.view
        self.env.timer(self.cfg.timeout * min(8, 1.5 ** max(0, v - len(self.vals) // 3)), lambda: self._timeout(h, v))

    def _select(self, mode):
        """Urgences d'abord, puis la voie choisie, puis les voies moins exigeantes s'il reste de la place."""
        pol, out = self.policy(mode), []
        if not self.cfg.adaptive:
            lanes = (mode,)
        elif mode == STRICT:
            lanes = (STRICT,)
        else:
            lanes = (URGENT, SENSITIVE, ROUTINE) if mode == SENSITIVE else (URGENT, ROUTINE)
        for lane in lanes:
            for txid, (tx, t) in list(self.pool[lane].items()):
                if len(out) >= pol.batch:
                    return out
                real = classify(tx, self.state) if self.cfg.adaptive else lane
                if real != lane:                       # le contexte a changé : on change de voie
                    del self.pool[lane][txid]
                    self.pool[real][txid], self.pooled[txid] = (tx, t), real
                    if not allowed_in(mode, real):
                        continue
                out.append(tx)
        return out

    def _build(self, mode):
        ev = [e for e in self.evidence.values() if self._evidence_ok(e)][:10]
        txs = self._select(mode)
        if not txs and not ev and not self.pool[STRICT]:
            return None
        lc = None
        if self.qcs:
            lc = dict(self.qcs[-1])
        ts = max(self.state.last_ts + 1, int(self.env.now() * 1000))
        return make_block(self.height, self.state.last_hash, ts, mode, self.id, txs, lc, ev, self.state.digest)

    def _propose(self, mode):
        block = qc = None
        if self.view > 0:       # reprendre le verrou le plus récent annoncé
            best = max((m["lock"] for m in self.nv[self.view].values() if m["lock"]),
                       key=lambda l: l["qc"]["v"], default=None)
            if self.lock and (best is None or self.lock["qc"]["v"] > best["qc"]["v"]):
                best = self.lock
            if best:
                block, qc = best["block"], best["qc"]
        for _ in range(4):      # une voie peut se vider si le contexte a changé : on en reprend une
            if block is None:
                block = self._build(mode or ROUTINE)
                mode = self._lane()[0]
        if block is None:
            return
        self.proposed.add(self.view)
        self._send_proposal(block, qc)

    def _proposal_msg(self, block, qc):
        bh = block_hash(block)
        return {"t": "PROPOSE", "h": self.height, "v": self.view, "from": self.id, "block": block, "qc": qc,
                "sig": self.key.sign(["PROPOSE", self.height, self.view, bh])}

    def _send_proposal(self, block, qc):
        self._bcast(self._proposal_msg(block, qc))

    # ---------------------------------------------------------------- réception
    def on_message(self, m, src):
        if self.halted:
            return
        t = m["t"]
        if t == "TX":
            self.add_tx(m["tx"]); return
        if t == "EVID":
            self._add_evidence(m["ev"], relay=False); return
        if t == "SYNC_REQ":
            lo = int(m["from_h"]) - 1
            part = [[b, q] for b, q in zip(self.chain[lo:lo + 50], self.qcs[lo:lo + 50])]
            if part and src != self.id:
                self.env.send(src, {"t": "SYNC_RESP", "blocks": part})
            return
        if t == "SYNC_RESP":
            self._on_sync(m, src); return
        h = m["h"]
        if h < self.height:
            if t == "VOTE" and m["phase"] == COMMIT and h == self.height - 1:
                self._late_commit(m)
            elif t == "NEWVIEW" and src != self.id:
                self.env.send(src, {"t": "SYNC_RESP", "blocks": [[b, q] for b, q in
                              zip(self.chain[h - 1:h + 19], self.qcs[h - 1:h + 19])]})
            return
        if h > self.height:
            if h <= self.height + 3 and len(self.future[h]) < 400:
                self.future[h].append((m, src))
            self._want_sync(h, src)
            return
        getattr(self, "_on_" + t.lower())(m, src)

    def _want_sync(self, h, src):
        if self.syncing > self.env.now():
            return
        self.syncing = self.env.now() + 0.25

        def go():
            if self.height < h:
                self.env.send(src, {"t": "SYNC_REQ", "from_h": self.height})
        self.env.timer(0.2, go)

    def _on_sync(self, m, src):
        moved = False
        for b, qc in m["blocks"]:
            if b["header"]["height"] != self.height:
                continue
            if not (roots_ok(b) and self._check_qc(qc, b) and b["header"]["prev"] == self.state.last_hash):
                return
            self._apply(b, qc); self._new_height(); moved = True
        if moved:
            self.env.send(src, {"t": "SYNC_REQ", "from_h": self.height})
            self._after_height()

    def _on_propose(self, m, src):
        v = m["v"]
        if v > self.view:
            self.pending[v].append((m, src)); return
        vals = self.vals
        if m["from"] != self._lead(vals, self.height, v):
            return
        b = m["block"]
        bh = block_hash(b)
        if not verify(vals[m["from"]][2], ["PROPOSE", self.height, v, bh], m["sig"]):
            return
        self._note_proposal(v, bh, m["sig"], m["from"])
        if v != self.view or self.proposals[v][0] != bh or v in self.voted[PREPARE] or not self._active():
            return
        qc = m["qc"]
        qc_valid = bool(qc) and qc["hash"] == bh and qc["phase"] == PREPARE and qc["v"] < v and self._check_qc(qc, b)
        if self.lock and self.lock["hash"] != bh and not (qc_valid and qc["v"] >= self.lock["qc"]["v"]):
            return
        if bh not in self.blocks and not self._valid_block(b):
            self.stats["invalid_blocks"] += 1
            return
        self.blocks[bh] = b
        if qc_valid:
            self.approved.setdefault(bh, qc.get("origin") or qc)
        self._arm()
        self._vote(PREPARE, v, bh, m["sig"])
        self._recheck(v, bh)

    def _valid_block(self, b) -> bool:
        h, st = b["header"], self.state
        if (h["height"] != self.height or h["prev"] != st.last_hash or h["state_digest"] != st.digest
                or h["ts"] <= st.last_ts or h["ts"] > self.env.now() * 1000 + 2000 or h["mode"] not in MODES
                or not roots_ok(b)):
            return False
        if len(b["txs"]) > self.policy(h["mode"]).batch:
            return False
        lc = b["last_commit"]
        if self.chain:
            if not lc or not self._check_qc(lc, self.chain[-1], st.prev_vals) or lc["phase"] != COMMIT:
                return False
        elif lc is not None:
            return False
        if not all(self._evidence_ok(e) for e in b["evidence"]):
            return False
        ids = set()
        for tx in b["txs"]:
            if not tx_wellformed(tx) or tx["id"] in ids or tx["id"] in st.seen:
                return False
            ids.add(tx["id"])
            pub = st.pub_of(tx["from"])
            if not pub or not tx_signed_by(tx, pub):
                return False
            if self.cfg.adaptive and not allowed_in(h["mode"], classify(tx, st)):
                return False       # mode sous-évalué : proposition rejetée
        return True

    # ---------------------------------------------------------------- votes
    def _vote_msg(self, phase, v, bh, psig=None):
        return {"t": "VOTE", "h": self.height, "v": v, "phase": phase, "hash": bh, "from": self.id,
                "psig": psig, "sig": self.key.sign(["VOTE", phase, self.height, v, bh])}

    def _vote(self, phase, v, bh, psig=None):
        if v in self.voted[phase] or not self._active():
            return
        self.voted[phase].add(v)
        self._send_vote(self._vote_msg(phase, v, bh, psig), bh)

    def _send_vote(self, m, bh):
        if self.policy(self.blocks[bh]["header"]["mode"]).linear:
            to = self._leader(m["v"])
            self.on_message(m, self.id) if to == self.id else self.env.send(to, m)
        else:
            self._bcast(m)

    def _on_vote(self, m, src):
        who, phase, v, bh = m["from"], m["phase"], m["v"], m["hash"]
        vals = self.vals
        if who not in vals or phase not in (PREPARE, COMMIT) \
                or not verify(vals[who][2], ["VOTE", phase, self.height, v, bh], m["sig"]):
            return
        old = self.vote_seen.setdefault((phase, v, who), (bh, m["sig"]))
        if old[0] != bh:
            self._add_evidence({"who": who, "h": self.height, "v": v, "phase": phase,
                                "a": list(old), "b": [bh, m["sig"]], "pub": vals[who][2]})
        if m.get("psig"):
            lead = self._lead(vals, self.height, v)
            if verify(vals[lead][2], ["PROPOSE", self.height, v, bh], m["psig"]):
                self._note_proposal(v, bh, m["psig"], lead)
        self.votes[phase][(v, bh)][who] = m["sig"]
        self._recheck(v, bh)

    def _recheck(self, v, bh):
        b = self.blocks.get(bh)
        if b is None:
            return
        pol = self.policy(b["header"]["mode"])
        if pol.linear and self._leader(v) != self.id:
            return
        h0 = self.height
        for phase in (PREPARE, COMMIT):
            sigs = self.votes[phase][(v, bh)]
            # L'exigence du mode porte sur l'accord (PREPARE). Une fois prouvée, la finalisation et
            # les reprises de vue se font au quorum de base : sinon un bloc strict verrouillé
            # bloquerait la chaîne si un établissement tombe entre les deux phases.
            approved = phase == COMMIT or (self.approved.get(bh) or {"v": v})["v"] < v
            if (phase, v, bh) in self.certified or not quorum_ok(sigs, self.vals, STATIC if approved else pol):
                continue
            self.certified.add((phase, v, bh))
            qc = {"h": self.height, "v": v, "phase": phase, "hash": bh, "sigs": dict(sigs)}
            if phase == PREPARE and not quorum_ok(sigs, self.vals, pol):
                qc["origin"] = self.approved[bh]
            if pol.linear:
                self.env.broadcast({"t": "CERT", "h": self.height, "from": self.id, "qc": qc, "block": None})
            self._use_qc(qc, b)
            if self.height != h0:
                return

    def _check_qc(self, qc, b, vals=None) -> bool:
        vals = self.vals if vals is None else vals
        try:
            if qc["h"] != b["header"]["height"] or qc["hash"] != block_hash(b):
                return False
            good = [i for i, s in qc["sigs"].items() if i in vals
                    and verify(vals[i][2], ["VOTE", qc["phase"], qc["h"], qc["v"], qc["hash"]], s)]
        except (KeyError, TypeError, AttributeError):
            return False
        if len(good) != len(qc["sigs"]) or not quorum_ok(good, vals, STATIC):
            return False
        if qc["phase"] == COMMIT or quorum_ok(good, vals, self.policy(b["header"]["mode"])):
            return True
        o = qc.get("origin")
        return bool(o) and "origin" not in o and o["phase"] == PREPARE and o["v"] < qc["v"] \
            and self._check_qc(o, b, vals)

    def _on_cert(self, m, src):
        qc = m["qc"]
        b = self.blocks.get(qc["hash"])
        if b is None:           # certificat reçu avant la proposition
            if qc["phase"] == COMMIT:
                self._want_sync(self.height + 1, src)
            return
        if self._check_qc(qc, b):
            self._use_qc(qc, b)

    def _use_qc(self, qc, b):
        if qc["phase"] == COMMIT:
            self._decide(b, qc); return
        self.approved.setdefault(qc["hash"], qc.get("origin") or qc)
        if self.lock is None or qc["v"] > self.lock["qc"]["v"]:
            self.lock = {"hash": qc["hash"], "block": b, "qc": qc}
        if qc["v"] == self.view and self.lock["hash"] == qc["hash"]:
            self._vote(COMMIT, qc["v"], qc["hash"])

    # ---------------------------------------------------------------- décision
    def _apply(self, b, qc):
        lc, failed, alert = b["last_commit"], [], self.state.alert
        if lc and lc["v"]:
            failed = [self._lead(self.state.prev_vals, lc["h"], k) for k in range(lc["v"])]
        receipts = self.state.apply_block(b, failed)
        self.chain.append(b); self.qcs.append(qc)
        self.last_time = self.env.now()
        if b["header"]["mode"] == STRICT:
            self.strict_failures = 0
        for tx in b["txs"]:
            self._drop(tx["id"])
        if self.state.alert != alert:
            self._reclassify()
        for e in b["evidence"]:
            self.evidence.pop(self._ev_key(e), None)
        self.evidence = {k: e for k, e in self.evidence.items() if self._evidence_ok(e)}
        if self.on_commit:
            self.on_commit(self, b, receipts, qc)

    def _decide(self, b, qc):
        self._apply(b, qc)
        if self.store:
            self.store.append(b, qc)
        self._new_height()
        self._after_height()

    def _after_height(self):
        h = self.height
        for k in [k for k in self.future if k < h]:
            del self.future[k]
        for m, src in self.future.pop(h, []):
            if self.height == h:
                self.on_message(m, src)
        self._poke()

    def _late_commit(self, m):
        """Vote arrivé après la décision : il sera crédité au signataire dans le bloc suivant."""
        qc, vals = self.qcs[-1], self.state.prev_vals
        if m["hash"] == qc["hash"] and m["v"] == qc["v"] and m["from"] in vals and m["from"] not in qc["sigs"] \
                and verify(vals[m["from"]][2], ["VOTE", COMMIT, m["h"], m["v"], m["hash"]], m["sig"]):
            self.qcs[-1] = {**qc, "sigs": {**qc["sigs"], m["from"]: m["sig"]}}

    # ---------------------------------------------------------------- changement de vue
    def _timeout(self, h, v):
        if self.halted or h != self.height or v != self.view:
            return
        if self.lock is None and not any(self.pool.values()) and not self.proposals:
            self.timer_view = None
            return
        self.stats["timeouts"] += 1
        self._enter(v + 1)

    def _enter(self, v):
        p = self.proposals.get(self.view)
        if p and p[0] in self.blocks and self.blocks[p[0]]["header"]["mode"] == STRICT and self.lock is None:
            # Ne pas bloquer les autres voies : la voie stricte attend 3 s, puis 6, 12... (60 s max).
            self.defer_until[STRICT] = self.env.now() + min(60.0, 3.0 * 2 ** self.strict_failures)
            self.strict_failures += 1
        if not self._active():
            self.view = v
            return
        seen = {"v": self.view, "hash": p[0], "sig": p[1]} if p else None
        self.view = v
        lock = {"block": self.lock["block"], "qc": self.lock["qc"]} if self.lock else None
        self._arm()
        self._bcast({"t": "NEWVIEW", "h": self.height, "v": v, "from": self.id, "lock": lock, "seen": seen,
                     "sig": self.key.sign(["NEWVIEW", self.height, v, lock["qc"]["hash"] if lock else None])})
        for m, src in self.pending.pop(v, []):
            if m["h"] == self.height:
                self._on_propose(m, src)

    def _on_newview(self, m, src):
        who, v, lk, vals = m["from"], m["v"], m["lock"], self.vals
        if who not in vals or v < self.view or \
                not verify(vals[who][2], ["NEWVIEW", self.height, v, lk["qc"]["hash"] if lk else None], m["sig"]):
            return
        if lk and not (lk["qc"]["phase"] == PREPARE and self._check_qc(lk["qc"], lk["block"])):
            return
        s = m["seen"]
        if s:
            lead = self._lead(vals, self.height, s["v"])
            if verify(vals[lead][2], ["PROPOSE", self.height, s["v"], s["hash"]], s["sig"]):
                self._note_proposal(s["v"], s["hash"], s["sig"], lead)
        self.nv[v][who] = m
        if v > self.view and exceeds_third(self.nv[v], vals):
            self._enter(v)
        elif v == self.view and self._leader() == self.id and v not in self.proposed \
                and quorum_ok(self.nv[v], vals, STATIC):
            self._propose(self._lane()[0] or next((x for x in MODES if self.pool[x]
                                                   and self.defer_until[x] <= self.env.now()), None))

    # ---------------------------------------------------------------- preuves de double signature
    def _note_proposal(self, v, bh, sig, who):
        old = self.proposals.setdefault(v, (bh, sig))
        if old[0] != bh:
            self._add_evidence({"who": who, "h": self.height, "v": v, "phase": "PROPOSE",
                                "a": list(old), "b": [bh, sig], "pub": self.vals[who][2]})

    @staticmethod
    def _ev_key(e):
        return (e["who"], e["h"], e["v"], e["phase"])

    def _evidence_ok(self, e) -> bool:
        try:
            v = self.state.validators.get(e["who"])
            if not v or v["pub"] != e["pub"] or v["jail"] > self.height or self._ev_key(e) in self.state.slashed_keys:
                return False
            (ha, sa), (hb, sb) = e["a"], e["b"]
            head = ["PROPOSE"] if e["phase"] == "PROPOSE" else ["VOTE", e["phase"]]
            return ha != hb and all(verify(v["pub"], head + [e["h"], e["v"], x], s) for x, s in ((ha, sa), (hb, sb)))
        except (KeyError, TypeError, ValueError):
            return False

    def _add_evidence(self, e, relay=True):
        if not self._evidence_ok(e) or self._ev_key(e) in self.evidence:
            return
        self.evidence[self._ev_key(e)] = e
        if relay:
            self.env.broadcast({"t": "EVID", "ev": e})
        self.env.timer(0, self._poke)
