"""Genèse et charge de travail synthétique (aucune donnée réelle de patient)."""
import random
from ..core.types import make_tx
from ..crypto.primitives import KeyPair, sha

CATS = ["HOPITAL", "LABORATOIRE", "CLINIQUE", "REGULATEUR", "RECHERCHE"]
FAR = 10**13
_keys = {}


def key(label):
    if label not in _keys:
        _keys[label] = KeyPair.from_label(label)
    return _keys[label]


def vid(i):
    return f"E{i:02d}"


def genesis(n, patients=40, extra=0, ts=0):
    """n validateurs actifs ; `extra` établissements connus mais pas encore validateurs."""
    ids = {"REG": {"role": "REGULATOR", "pub": key("REG").pub},
           "REV1": {"role": "REVIEWER", "pub": key("REV1").pub, "inst": "COMITE"},
           "REV2": {"role": "REVIEWER", "pub": key("REV2").pub, "inst": "COMITE"}}
    vals = {vid(i): {"pub": key(vid(i)).pub, "cat": CATS[i % len(CATS)]} for i in range(n)}
    for i in range(n + extra):
        for k in range(2):
            d = f"DR{i:02d}{'ab'[k]}"
            ids[d] = {"role": "PRACTITIONER", "pub": key(d).pub, "inst": vid(i), "emergency": k == 0}
    records, consents = {}, {}
    for p in range(patients):
        pid = f"PAT{p:03d}"
        ids[pid] = {"role": "PATIENT", "pub": key(pid).pub}
        home = p % n
        for dt in ("clinical", "imaging", "genetic"):
            r = f"{pid}/{dt}"
            records[r] = {"owner": pid, "dtype": dt, "hash": sha(r.encode()), "cid": sha(r.encode()),
                          "custodian": vid(home)}
            for d in (f"DR{home:02d}a", f"DR{home:02d}b"):
                consents[f"{r}|{d}"] = {"purposes": ["CARE"], "expiry": FAR, "uses": 10**9}
    return {"ts": ts, "validators": vals, "identities": ids, "records": records, "consents": consents}


MIX = {"ADMIN": .60, "clinical": .20, "imaging": .10, "genetic": .05, "URGENT": .05}


class Workload:
    def __init__(self, n, patients=40, seed=0, mix=None):
        self.n, self.p, self.rng, self.i, self.seed = n, patients, random.Random(seed), 0, seed
        self.kinds, self.w = zip(*(mix or MIX).items())

    def tx(self, sender, kind, data, now):
        self.i += 1
        return make_tx(key(sender), sender, kind, data, f"{self.seed}-{self.i}", int(now * 1000))

    def next(self, now):
        k, p = self.rng.choices(self.kinds, self.w)[0], self.rng.randrange(self.p)
        doc = f"DR{p % self.n:02d}{self.rng.choice('ab')}"
        if k == "ADMIN":
            return k, self.tx(doc, "ADMIN", {"dtype": "admin", "op": "rdv"}, now)
        if k == "URGENT":       # praticien urgentiste d'un AUTRE établissement, sans consentement
            other = (p + 1 + self.rng.randrange(self.n - 1)) % self.n
            return k, self.tx(f"DR{other:02d}a", "BREAK_GLASS",
                              {"record": f"PAT{p:03d}/clinical", "reason": "arret cardiaque"}, now)
        return k, self.tx(doc, "ACCESS", {"record": f"PAT{p:03d}/{k}", "purpose": "CARE"}, now)

    def attack(self, now, by):
        """Accès sans consentement à un dossier tiers."""
        p = self.rng.randrange(self.p)
        return "ATTACK", self.tx(by, "ACCESS", {"record": f"PAT{p:03d}/genetic", "purpose": "RESEARCH"}, now)
