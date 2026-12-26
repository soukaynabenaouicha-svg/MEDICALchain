"""Campagne d'expérimentation complète et reproductible.

    python3 experiments/run.py [nom ...]     résultats dans experiments/results/*.json
"""
import json
import os
import statistics as S
import sys
import tempfile
import time
from collections import Counter, defaultdict
from multiprocessing import Pool
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from medchain.app.genesis import CATS, Workload, genesis, key, vid  # noqa: E402
from medchain.consensus.byzantine import BEHAVIORS  # noqa: E402
from medchain.consensus.engine import Config, Engine  # noqa: E402
from medchain.consensus.policy import exceeds_third  # noqa: E402
from medchain.core.types import block_hash  # noqa: E402
from medchain.network.sim import SimNet  # noqa: E402

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
CFG = {"cmc": {}, "cmc_poids_egaux": {"static_weights": True},
       "bft": {"adaptive": False, "static_weights": True}, "cmc_sans_hysteresis": {"hysteresis": False}}
DEADLINE = 5.0          # une transaction « réussit » si elle est finale en moins de 5 s


class Run:
    def __init__(self, n=10, cfg="cmc", byz=0, kind="honest", seed=0, rate=100, T=10, mix=None, extra=0,
                 attack_from=0.0, warm=1.0):
        self.net, self.T, self.warm = SimNet(seed), T, warm
        g, c = genesis(n, extra=extra, ts=seed), Config(**CFG[cfg])
        self.honest, self.byz = [vid(i) for i in range(byz, n)], [vid(i) for i in range(byz)]
        for i in range(n):
            e = (BEHAVIORS[kind] if i < byz else Engine)(vid(i), key(vid(i)), g, self.net.env(vid(i)), c)
            if i < byz:
                e.attack_from = e.down_at = attack_from
            self.net.add(vid(i), e)
        self.g, self.c, self.f = g, c, (n - 1) // 3
        self.wl = Workload(n, seed=seed, mix=mix)
        self.sub, self.fin, self.seen, self.pre, self.psig = {}, {}, Counter(), {}, defaultdict(set)
        self.heights = {}
        for i in self.honest:
            self.hook(i)
        self.net.client = self.on_client
        self.net.at(0, lambda: self.inject(rate))

    def hook(self, i):
        self.net.nodes[i].on_commit = self.on_commit

    def on_client(self, m):
        s = self.psig[m["tx"]]
        s.add(m["from"])
        if m["tx"] not in self.pre and exceeds_third(s, self.net.nodes[self.honest[-1]].vals):
            self.pre[m["tx"]] = self.net.now_

    def on_commit(self, node, b, receipts, qc):
        h = b["header"]["height"]
        self.seen[h] += 1
        if self.seen[h] == self.f + 1:          # au moins un noeud honnête de plus que f l'a exécuté
            self.heights[h] = (self.net.now_, b["header"]["mode"], b["header"]["proposer"], len(b["txs"]), qc["v"])
            for t in b["txs"]:
                self.fin[t["id"]] = self.net.now_

    def push(self, k, tx):
        self.sub[tx["id"]] = (k, self.net.now_)
        for i in self.net.nodes:
            self.net.send("client", i, {"t": "TX", "tx": tx})

    def inject(self, rate):
        if self.net.now_ < self.T:
            self.push(*self.wl.next(self.net.now_))
            self.net.at(self.net.now_ + self.wl.rng.expovariate(rate), lambda: self.inject(rate))

    def go(self, extra=DEADLINE):
        self.net.run(self.T + extra)
        return self

    # ---- mesures ----
    def lat(self, kind=None):
        return [1000 * (self.fin[t] - s) for t, (k, s) in self.sub.items()
                if t in self.fin and s >= self.warm and (kind is None or k == kind)]

    def prelat(self):
        return [1000 * (self.pre[t] - s) for t, (k, s) in self.sub.items() if t in self.pre and s >= self.warm]

    def tps(self):
        return sum(self.warm <= t <= self.T for t in self.fin.values()) / (self.T - self.warm)

    def success(self, kind=None):
        x = [t in self.fin and self.fin[t] - s <= DEADLINE for t, (k, s) in self.sub.items()
             if s >= self.warm and (kind is None or k == kind)]
        return 100 * sum(x) / len(x)

    def forks(self):
        ch = [self.net.nodes[i].chain for i in self.honest]
        return sum(len({block_hash(c[h]) for c in ch if len(c) > h}) > 1 for h in range(max(map(len, ch))))

    def node(self):
        return max((self.net.nodes[i] for i in self.honest), key=lambda x: len(x.chain))


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else None


KINDS = ("ADMIN", "clinical", "imaging", "genetic", "URGENT")


# ------------------------------------------------------------------ expériences
def charge(a):
    cfg, rate, seed = a
    r = Run(cfg=cfg, rate=rate, seed=seed, T=6).go(0)
    return dict(cfg=cfg, rate=rate, seed=seed, tps=r.tps(), p50=q(r.lat(), .5), p95=q(r.lat(), .95),
                urg50=q(r.lat("URGENT"), .5), urg95=q(r.lat("URGENT"), .95), pre50=q(r.prelat(), .5),
                pre95=q(r.prelat(), .95), forks=r.forks())


def modes(a):
    cfg, seed = a
    r = Run(cfg=cfg, rate=200, seed=seed, T=20).go()
    c, tx = Counter(), Counter()
    for _, m, _, n, _ in r.heights.values():
        c[m] += 1
        tx[m] += n
    return dict(cfg=cfg, seed=seed, lat={k: r.lat(k) for k in KINDS}, pre=r.prelat(), blocks=c, txs=tx,
                net=r.net.by_mode, msgs=r.net.msgs, bytes=r.net.bytes, total=len(r.fin), forks=r.forks())


def voies(a):
    """Un seul type de flux à la fois : coût et latence propres à chaque mode."""
    kind, seed = a
    r = Run(cfg="bft" if kind == "bft" else "cmc", rate=200, seed=seed, T=15,
            mix={"ADMIN" if kind == "bft" else kind: 1}).go()
    (mode, (m, b)), = r.net.by_mode.items()
    return dict(kind=kind, mode=mode, seed=seed, lat=r.lat(), pre=r.prelat(), blocs=len(r.heights), txs=len(r.fin),
                msgs=m, octets=b, total=r.net.msgs, total_octets=r.net.bytes)


def byzantins(a):
    cfg, kind, n, b, seed = a
    r = Run(n=n, cfg=cfg, byz=b, kind=kind, seed=seed, rate=100, T=20, attack_from=3.0, warm=3.0).go()
    x = r.node()
    det = {}
    for h, who in x.state.slash_log:
        first = r.net.nodes[who].stats.get("first_attack")
        if first is not None:
            det[who] = r.heights[h][0] - first if h in r.heights else None
    after = [v for h, (t, *_, v) in r.heights.items() if t > 3]
    return dict(cfg=cfg, kind=kind, n=n, b=b, seed=seed, success=r.success(), tps=r.tps(), p50=q(r.lat(), .5),
                p95=q(r.lat(), .95), forks=r.forks(), detection=det, vues=sum(after), blocs=len(after),
                strict=r.success("genetic"), urg=r.success("URGENT"), pre50=q(r.prelat(), .5), pre95=q(r.prelat(), .95),
                injustes=[w for _, w in x.state.slash_log if w in r.honest])


def pannes(a):
    """Un établissement tombe toutes les 8 s (n = 10) : le réseau tient-il avec et sans réputation ?"""
    cfg, seed = a
    r = Run(cfg=cfg, rate=60, seed=seed, T=56)
    for k in range(5):
        r.net.at(8 * (k + 1), lambda k=k: setattr(r.net.nodes[vid(k)], "halted", True))
    r.f = 0
    r.honest = r.honest[5:]
    r.go()
    ser = [sum(int(t) == s for t in r.fin.values()) for s in range(60)]
    ok = [100 * S.mean([t in r.fin and r.fin[t] - s <= DEADLINE for t, (_, s) in r.sub.items() if 8 * w + 1 <= s < 8 * w + 8])
          for w in range(7)]
    return dict(cfg=cfg, seed=seed, serie=ser, succes=ok, forks=r.forks(),
                gen=r.success("genetic"), poids=[v[0] / 1e6 for v in r.node().vals.values()])


def echelle(a):
    n, seed = a
    r = Run(n=n, rate=200, seed=seed, T=6).go(2)
    return dict(n=n, seed=seed, tps=r.tps(), p50=q(r.lat(), .5), p95=q(r.lat(), .95), pre50=q(r.prelat(), .5),
                msgs=r.net.msgs / max(1, len(r.fin)), forks=r.forks())


def dynamique(seed):
    """7 validateurs, 6 arrivées puis 6 départs."""
    r = Run(n=7, extra=6, rate=100, seed=seed, T=32)
    size = []
    for i in range(7, 13):
        e = Engine(vid(i), key(vid(i)), r.g, r.net.env(vid(i)), r.c)
        r.net.add(vid(i), e)
        d = {"id": vid(i), "pub": key(vid(i)).pub, "cat": CATS[i % 5]}
        r.net.at(2 + 2 * (i - 7), lambda d=d: r.push("REG", r.wl.tx("REG", "VAL_JOIN", d, r.net.now_)))
        r.net.at(17 + 2 * (i - 7), lambda i=i: r.push("REG", r.wl.tx("REG", "VAL_LEAVE", {"id": vid(i)}, r.net.now_)))
    for s in range(32):
        r.net.at(s + .5, lambda: size.append(len(r.node().vals)))
    r.go()
    p = [[1000 * (r.fin[t] - x) for t, (_, x) in r.sub.items() if t in r.fin and int(x) == s] for s in range(32)]
    return dict(seed=seed, taille=size, p50=[q(x, .5) for x in p], succes=r.success(), forks=r.forks())


def attaque(a):
    """Vague d'accès non autorisés (t = 8 à 20 s) d'intensité variable, proche du seuil d'alerte."""
    cfg, seed = a
    r = Run(cfg=cfg, rate=100, seed=seed, T=45)

    def hit():
        if r.net.now_ < 20:
            i = r.wl.rng.randrange(20)
            r.push(*r.wl.attack(r.net.now_, f"DR{i // 2:02d}{'ab'[i % 2]}"))
            r.net.at(r.net.now_ + r.wl.rng.expovariate(2 if int(r.net.now_) % 4 < 2 else 9), hit)
    r.net.at(8, hit)
    r.go()
    st = r.node().state
    log = [(r.heights[h][0], on) for h, on in st.alert_log if h in r.heights]
    att = [t for t, (k, _) in r.sub.items() if k == "ATTACK"]
    ok = {e["tx"]: e["ok"] for e in st.audit}
    sus = sum(bool(i.get("suspended")) for i in st.identities.values())
    hist = [(t, m) for t, m, *_ in r.heights.values()]
    return dict(cfg=cfg, seed=seed, transitions=log, attaques=len(att), reussies=sum(ok.get(t, False) for t in att),
                auditees=sum(t in ok for t in att), suspendus=sus, blocs=hist, succes=r.success("ADMIN"),
                p50={k: q(r.lat(k), .5) for k in KINDS}, forks=r.forks())


def equite(seed):
    r = Run(rate=100, seed=seed, T=60).go()
    got, exp = Counter(), Counter()
    for h, (_, _, who, _, _) in r.heights.items():
        got[who] += 1
    x = r.node()
    w = {i: v[0] for i, v in x.vals.items()}
    tot = sum(w.values())
    for i in w:
        exp[i] = w[i] / tot * len(r.heights)
    ratio = [got[i] / exp[i] for i in w]
    return dict(seed=seed, blocs=len(r.heights), parts={i: got[i] for i in w}, poids=w,
                jain=sum(ratio) ** 2 / (len(ratio) * sum(z * z for z in ratio)))


def micro():
    """Coûts CPU réels de la machine : ils calibrent le simulateur."""
    from medchain.crypto import envelope, shamir, zkp
    from medchain.crypto.primitives import KeyPair, canon
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    k, o = KeyPair(), {"kind": "ACCESS", "data": {"record": "PAT000/clinical", "purpose": "CARE"}, "nonce": "1", "ts": 1}

    def bench(fn, n):
        xs = []
        for _ in range(n):
            t = time.perf_counter()
            fn()
            xs.append(time.perf_counter() - t)
        return S.median(xs)
    sig, pub = bytes.fromhex(k.sign(o)), Ed25519PublicKey.from_public_bytes(bytes.fromhex(k.pub))
    r = Run(n=4, rate=300, T=4).go()
    b, st = r.node().chain, r.g
    from medchain.execution.state import State
    t0, s = time.perf_counter(), State(st)
    for x in b:
        s.apply_block(x)
    ex = (time.perf_counter() - t0) / sum(len(x["txs"]) for x in b)
    C, rr = zkp.commit(3)
    pr = zkp.prove(3, rr, [1, 2, 3], "c")
    parts = shamir.split(b"x" * 32, 4, 10)
    doc = os.urandom(1_000_000)
    return {"sign": bench(lambda: k.sign(o), 2000), "verify": bench(lambda: pub.verify(sig, canon(o)), 2000), "exec": ex,
            "zkp_prove": bench(lambda: zkp.prove(3, rr, [1, 2, 3], "c"), 10),
            "zkp_check": bench(lambda: zkp.check(C, [1, 2, 3], pr, "c"), 10),
            "shamir_split": bench(lambda: shamir.split(b"x" * 32, 4, 10), 200),
            "shamir_combine": bench(lambda: shamir.combine(parts[:4]), 200),
            "aes_1mo": bench(lambda: envelope.encrypt(doc, b"a"), 50)}


def tcp():
    """Mesure sur le réseau TCP réel (7 noeuds, une seule machine)."""
    from medchain.app.network import LocalNetwork
    out = defaultdict(list)
    with tempfile.TemporaryDirectory() as d:
        net = LocalNetwork(7, d).start()
        try:
            recs = {t: f"PAT000/{t}" for t in ("clinical", "genetic")}
            for i in range(60):
                out["ROUTINE"].append(net.submit("DR00a", "ADMIN", {"dtype": "admin"})["ms"])
                out["SENSITIVE"].append(net.submit("DR00a", "ACCESS", {"record": recs["clinical"], "purpose": "CARE"})["ms"])
                out["STRICT"].append(net.submit("DR00a", "ACCESS", {"record": recs["genetic"], "purpose": "CARE"})["ms"])
                e = net.emergency("DR01a", recs["clinical"], "test")
                out["PREAUTH"].append(e["ms"])
                out["URGENT"].append(net.wait(e["tx"])["ms"])
        finally:
            net.stop()
    return {k: {"p50": q(v, .5), "p95": q(v, .95), "n": len(v)} for k, v in out.items()}


R5, R3 = range(5), range(3)
PLAN = {
    "charge": (charge, [(c, r, s) for c in ("cmc", "bft") for r in (3200, 1600, 800, 400, 200, 100, 50) for s in R3]),
    "modes": (modes, [(c, s) for c in ("cmc", "bft") for s in R3]),
    "voies": (voies, [(k, s) for k in ("ADMIN", "clinical", "genetic", "URGENT", "bft") for s in R3]),
    "byzantins": (byzantins, [(c, k, 10, b, s) for c in ("cmc", "cmc_poids_egaux", "bft") for k in ("crash", "equivocate")
                              for b in range(4) for s in R5]
                  + [("cmc", k, 12, 4, s) for k in ("crash", "equivocate") for s in R5]
                  + [("cmc", "downgrade", 10, 3, s) for s in R5]),
    "pannes": (pannes, [(c, s) for c in ("cmc", "cmc_poids_egaux") for s in R5]),
    "echelle": (echelle, [(n, s) for n in (31, 25, 16, 10, 7, 4) for s in R3]),
    "dynamique": (dynamique, list(R3)),
    "attaque": (attaque, [(c, s) for c in ("cmc", "cmc_sans_hysteresis") for s in R5]),
    "equite": (equite, list(R5)),
}

if __name__ == "__main__":
    os.makedirs(RES, exist_ok=True)
    want = sys.argv[1:] or ["micro", "tcp", *PLAN]
    for name in want:
        t = time.time()
        if name in PLAN:
            fn, args = PLAN[name]
            with Pool() as p:
                res = p.map(fn, args, chunksize=1)
        else:
            res = {"micro": micro, "tcp": tcp}[name]()
        with open(os.path.join(RES, name + ".json"), "w") as f:
            json.dump(res, f)
        print(f"{name:10s} {time.time() - t:6.1f} s", flush=True)
