"""Génère des séquences d'opérations aléatoires avec les décisions de la machine à états Python.
Le test Hardhat test/conformance.test.js les rejoue sur les contrats et exige les mêmes décisions."""
import json
import os
import random
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from medchain.app.genesis import Workload, genesis, vid  # noqa: E402
from medchain.core.types import make_block  # noqa: E402
from medchain.execution.state import State  # noqa: E402

DOCS, PATS = ["DR00a", "DR01a", "DR02b"], ["PAT000", "PAT001"]
RECS = [p + "/clinical" for p in PATS]


def sequence(seed, n):
    rng, g = random.Random(seed), genesis(4)
    g["consents"] = {}
    st, wl, t, ops, bgs = State(g), Workload(4), 10, [], []
    for _ in range(n):
        t += rng.choice([1, 5, 60, 400, 1000])
        r = rng.randrange(2)
        d, k = rng.choice(DOCS), rng.choices(
            ["CONSENT_GRANT", "CONSENT_REVOKE", "ACCESS", "BREAK_GLASS", "BG_REVIEW", "REINSTATE"],
            [22, 10, 42, 10, 8, 8])[0]
        who, data = d, {"record": RECS[r]}
        if k == "CONSENT_GRANT":
            who = PATS[r] if rng.random() < .9 else PATS[1 - r]
            data |= {"to": d, "purposes": rng.choice([["CARE"], ["RESEARCH"], ["CARE", "RESEARCH"]]),
                     "uses": rng.randint(1, 3), "expiry": (t + rng.choice([30, 900, 5000])) * 1000}
        elif k == "CONSENT_REVOKE":
            who, data = PATS[r], data | {"to": d}
        elif k == "ACCESS":
            data |= {"purpose": rng.choice(["CARE", "CARE", "RESEARCH", "ADMIN"])}
        elif k == "BREAK_GLASS":
            data |= {"reason": "urgence"}
        elif k == "BG_REVIEW":
            if not bgs:
                continue
            i = rng.randrange(len(bgs))
            who, data = rng.choice(["REV1", "REV2"]), {"bg": bgs[i], "justified": rng.random() < .5, "index": i}
        else:
            who, data = "REG", {"id": d}
        tx = wl.tx(who, k, data, t)
        b = make_block(st.height + 1, st.last_hash, t * 1000, "ROUTINE", vid(0), [tx], None, [], st.digest)
        ok = st.apply_block(b)[0][1]
        if k == "BREAK_GLASS" and ok:
            bgs.append(tx["id"])
        ops.append({"t": t, "who": who, "kind": k, "data": data, "ok": ok,
                    "access": [[st.has_grant(x, y, t * 1000) for y in RECS] for x in DOCS],
                    "active": [not st.identities[x].get("suspended", False) for x in DOCS]})
    return ops


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(__file__), "results", "conformance.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    seqs = [sequence(s, 60) for s in range(20)]
    with open(out, "w") as f:
        json.dump(seqs, f)
    print(len(seqs), "séquences,", sum(map(len, seqs)), "opérations,",
          sum(not o["ok"] for s in seqs for o in s), "refus")
