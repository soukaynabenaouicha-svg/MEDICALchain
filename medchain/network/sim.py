"""Réseau simulé à événements discrets. Le code du consensus est le vrai code ; seuls le temps,
la latence, le débit réseau et le coût CPU sont simulés, de façon reproductible (graine)."""
import heapq
import random


class SimNet:
    def __init__(self, seed=0, lat=(0.005, 0.040), jitter=0.15, bandwidth=125e6, costs=None):
        self.rng, self.now_, self.q, self.n = random.Random(seed), 0.0, [], 0
        self.lat, self.jitter, self.bw = lat, jitter, bandwidth
        self.costs = costs or {"verify": 120e-6, "sign": 50e-6, "exec": 20e-6}
        self.nodes, self.busy, self.up, self.base = {}, {}, {}, {}
        self.partition = None                       # liste d'ensembles, ou None
        self.msgs, self.bytes, self.by_mode = 0, 0, {}
        self.client = None

    def at(self, t, fn):
        self.n += 1
        heapq.heappush(self.q, (t, self.n, fn))

    def env(self, nid):
        return Env(self, nid)

    def add(self, nid, engine):
        self.nodes[nid], self.busy[nid], self.up[nid] = engine, 0.0, 0.0

    def latency(self, a, b):
        k = (a, b) if a < b else (b, a)
        if k not in self.base:
            r = random.Random(f"{k}")               # topologie fixe, commune à toutes les graines
            self.base[k] = r.uniform(*self.lat)
        return self.base[k] * self.rng.lognormvariate(0, self.jitter)

    @staticmethod
    def size(m):
        t = m["t"]
        if t == "TX":
            return 420
        s, blocks, qcs = 260, [], []
        if t == "PROPOSE":
            blocks, qcs = [m["block"]], [m["qc"]]
        elif t == "CERT":
            qcs = [m["qc"]]
        elif t == "NEWVIEW" and m["lock"]:
            blocks, qcs = [m["lock"]["block"]], [m["lock"]["qc"]]
        elif t == "SYNC_RESP":
            blocks, qcs = [b for b, _ in m["blocks"]], [q for _, q in m["blocks"]]
        for b in blocks:
            s += 600 + 420 * len(b["txs"]) + (140 * len(b["last_commit"]["sigs"]) if b["last_commit"] else 0)
        return s + sum(140 * len(q["sigs"]) for q in qcs if q)

    def cost(self, m, node):
        """Temps CPU : vérifications de signature réellement nécessaires + exécution."""
        c, t = self.costs, m["t"]
        if t == "TX":
            return c["verify"] if m["tx"]["id"] not in node.pooled and m["tx"]["id"] not in node.state.seen else 2e-6
        if t == "PROPOSE":
            b = m["block"]
            new = sum(1 for x in b["txs"] if x["id"] not in node.pooled)
            lc = len(b["last_commit"]["sigs"]) if b["last_commit"] else 0
            return c["sign"] + c["verify"] * (1 + new + lc) + c["exec"] * len(b["txs"])
        if t == "CERT":
            return c["sign"] + c["verify"] * len(m["qc"]["sigs"])
        return c["verify"]

    def send(self, src, dst, m):
        if self.partition and "client" not in (src, dst):
            if not any(src in g and dst in g for g in self.partition):
                return
        size, now = self.size(m), self.now_
        if src != "client":
            self.msgs += 1
            self.bytes += size
            if m["t"] in ("PROPOSE", "VOTE", "CERT"):
                self._account(src, m, size)
        start = max(now, self.up.get(src, 0.0))
        if src in self.up:
            self.up[src] = start + size / self.bw
        t = start + size / self.bw + self.latency(src, dst)
        if dst == "client":
            if self.client:
                self.at(t, lambda: self.client(m))
            return
        self.at(t, lambda: self._arrive(src, dst, m))

    def _account(self, src, m, size):
        node = self.nodes[src]
        bh = m["hash"] if m["t"] == "VOTE" else m["qc"]["hash"] if m["t"] == "CERT" else None
        b = m["block"] if bh is None else node.blocks.get(bh)
        if b:
            a = self.by_mode.setdefault(b["header"]["mode"], [0, 0])
            a[0] += 1
            a[1] += size

    def _arrive(self, src, dst, m):
        node = self.nodes.get(dst)
        if node is None:
            return
        end = max(self.now_, self.busy[dst]) + self.cost(m, node)
        self.busy[dst] = end
        self.at(end, lambda: node.on_message(m, src))

    def run(self, until):
        while self.q and self.q[0][0] <= until:
            t, _, fn = heapq.heappop(self.q)
            self.now_ = t
            fn()
        self.now_ = until


class Env:
    def __init__(self, net, nid):
        self.net, self.nid = net, nid

    def now(self):
        return self.net.now_

    def send(self, dst, m):
        self.net.send(self.nid, dst, m)

    def broadcast(self, m):
        for i in list(self.net.nodes):
            if i != self.nid:
                self.net.send(self.nid, i, m)

    def timer(self, delay, fn):
        self.net.at(self.net.now_ + delay, fn)
