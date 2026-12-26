from medchain.app.genesis import Workload, genesis, key, vid
from medchain.consensus.byzantine import BEHAVIORS
from medchain.consensus.engine import Config, Engine
from medchain.core.types import block_hash
from medchain.network.sim import SimNet


def network(n, byz=0, kind="honest", seed=1, cfg=None, gen=None):
    net, g = SimNet(seed), gen or genesis(n)
    for i in range(n):
        cls = BEHAVIORS[kind] if i < byz else Engine
        net.add(vid(i), cls(vid(i), key(vid(i)), g, net.env(vid(i)), cfg or Config()))
    return net


def inject(net, wl, rate, until, start=0.0):
    sent = {}

    def go():
        k, tx = wl.next(net.now_)
        sent[tx["id"]] = k
        for i in net.nodes:
            net.send("client", i, {"t": "TX", "tx": tx})
        if net.now_ < until:
            net.at(net.now_ + 1 / rate, go)
    net.at(start, go)
    return sent


def push(net, tx):
    for i in net.nodes:
        net.send("client", i, {"t": "TX", "tx": tx})
    return tx["id"]


def assert_safe(nodes):
    """Aucune paire de noeuds honnêtes ne diverge, et mêmes états à hauteur égale."""
    for h in range(max(len(x.chain) for x in nodes)):
        assert len({block_hash(x.chain[h]) for x in nodes if len(x.chain) > h}) == 1
    top = {}
    for x in nodes:
        assert top.setdefault(len(x.chain), x.state.digest) == x.state.digest


def done(node):
    return {t["id"] for b in node.chain for t in b["txs"]}


__all__ = ["Workload", "genesis", "key", "vid", "Config", "Engine", "network", "inject", "push", "assert_safe", "done"]
