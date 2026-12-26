"""Recherche de contre-exemples : 200 exécutions courtes avec byzantins et partitions aléatoires.
Vérifie la sûreté (aucune divergence) et la vivacité (tout est finalisé après rétablissement)."""
import os
import random
import sys
from multiprocessing import Pool
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from helpers import Workload, assert_safe, done, inject, network, vid  # noqa: E402


def one(seed):
    rng = random.Random(seed)
    n = rng.choice([4, 7, 10, 13])
    f, kind = rng.randint(0, (n - 1) // 3), rng.choice(["crash", "mute", "equivocate", "downgrade"])
    net = network(n, f, kind, seed)
    sent = inject(net, Workload(n, seed=seed), 30, 5)
    ids = [vid(i) for i in range(n)]
    for t in (1.5, 3.0):
        def cut():
            rng.shuffle(ids)
            k = rng.randint(1, n - 1)
            net.partition = [set(ids[:k]), set(ids[k:])]
        net.at(t, cut)
        net.at(t + rng.uniform(.2, 1.4), lambda: setattr(net, "partition", None))
    net.run(75)
    ok = [net.nodes[vid(i)] for i in range(f, n)]
    try:
        assert_safe(ok)
    except AssertionError:
        return seed, n, f, kind, "DIVERGENCE"
    bad = min(len(done(x) & set(sent)) for x in ok) < len(sent)
    slashed = [w for _, w in ok[0].state.slash_log if w in [x.id for x in ok]]
    return seed, n, f, kind, "BLOCAGE" if bad else "INNOCENT PUNI" if slashed else "ok"


if __name__ == "__main__":
    with Pool() as p:
        res = p.map(one, range(200), chunksize=2)
    bad = [r for r in res if r[-1] != "ok"]
    print(len(res) - len(bad), "réussites sur", len(res))
    for r in bad:
        print(r)
    sys.exit(bool(bad))
