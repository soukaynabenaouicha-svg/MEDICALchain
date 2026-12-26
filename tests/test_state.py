"""Règles métier, contexte et réputation, sans réseau."""
from helpers import Workload, genesis, vid
from medchain.consensus import reputation as rep
from medchain.consensus.context import allowed_in, classify
from medchain.consensus.policy import POLICIES, exceeds_third, quorum_ok
from medchain.core.types import make_block
from medchain.execution.state import BG_REVIEW_DEADLINE, State


class Bench:
    def __init__(self):
        self.st, self.wl, self.t = State(genesis(7)), Workload(7), 1000

    def do(self, who, kind, dt=1000, **data):
        self.t += dt
        tx = self.wl.tx(who, kind, data, self.t / 1000)
        b = make_block(self.st.height + 1, self.st.last_hash, self.t, "ROUTINE", vid(0), [tx], None, [], self.st.digest)
        (_, ok, why), = self.st.apply_block(b)
        self.last = tx["id"]
        return ok, why


REC = "PAT000/clinical"


def test_consentement_granulaire():
    b = Bench()
    assert b.do("DR01a", "ACCESS", record=REC, purpose="CARE") == (False, "aucun consentement")
    assert not b.do("DR01a", "CONSENT_GRANT", record=REC, to="DR01a", purposes=["CARE"], uses=9, expiry=10**9)[0]
    assert b.do("PAT000", "CONSENT_GRANT", record=REC, to="DR01a", purposes=["CARE"], uses=2, expiry=b.t + 60_000)[0]
    assert b.do("DR01a", "ACCESS", record=REC, purpose="RESEARCH")[1] == "finalité non autorisée"
    assert b.do("DR01a", "ACCESS", record=REC, purpose="CARE")[0]
    assert b.st.has_grant("DR01a", REC, b.t)
    assert b.do("DR01a", "ACCESS", record=REC, purpose="CARE")[0]
    assert b.do("DR01a", "ACCESS", record=REC, purpose="CARE")[1] == "quota épuisé"


def test_expiration_et_revocation():
    b = Bench()
    b.do("PAT000", "CONSENT_GRANT", record=REC, to="DR01a", purposes=["CARE"], uses=5, expiry=b.t + 5_000)
    assert b.do("DR01a", "ACCESS", record=REC, purpose="CARE")[0]
    assert b.do("DR01a", "ACCESS", dt=5_000, record=REC, purpose="CARE")[1] == "consentement expiré"
    b.do("PAT000", "CONSENT_GRANT", record=REC, to="DR02a", purposes=["CARE"], uses=5, expiry=b.t + 10**6)
    assert b.do("DR02a", "ACCESS", record=REC, purpose="CARE")[0]
    assert b.do("PAT000", "CONSENT_REVOKE", record=REC, to="DR02a")[0]
    assert not b.st.has_grant("DR02a", REC, b.t)
    assert not b.do("DR02a", "ACCESS", record=REC, purpose="CARE")[0]


def test_suspension_apres_refus_repetes():
    b = Bench()
    i0 = b.st.validators["E03"]["I"]
    for _ in range(5):
        b.do("DR03b", "ACCESS", record=REC, purpose="CARE")
    assert b.st.identities["DR03b"]["suspended"] and b.st.validators["E03"]["I"] < i0
    assert b.do("DR03b", "ACCESS", record=REC, purpose="CARE")[1] == "praticien suspendu"
    assert b.do("REG", "REINSTATE", id="DR03b")[0] and not b.st.identities["DR03b"]["suspended"]


def test_bris_de_glace():
    b = Bench()
    assert not b.do("DR01b", "BREAK_GLASS", record=REC, reason="x")[0]          # non urgentiste
    assert b.do("DR01a", "BREAK_GLASS", record=REC, reason="arrêt cardiaque")[0]
    bg = b.last
    assert b.st.audit[-1]["level"] == "RENFORCE" and len(b.st.notifications) == 4
    for r in ("REV1", "REV2"):
        assert b.do(r, "BG_REVIEW", bg=bg, justified=False)[0]
    assert b.st.bg[bg]["status"] == "ABUSIF" and b.st.identities["DR01a"]["suspended"]
    assert not b.st.has_grant("DR01a", REC, b.t)
    assert b.do("DR02a", "BREAK_GLASS", record=REC, reason="AVC")[0]
    bg2 = b.last
    b.do("DR00a", "ADMIN", dt=BG_REVIEW_DEADLINE + 1, dtype="admin")
    assert b.st.bg[bg2]["status"] == "NON_REVU"


def test_roles():
    b = Bench()
    for k, d in (("REGISTER", {"id": "X", "role": "PATIENT", "pub": "00"}), ("VAL_LEAVE", {"id": "E01"}),
                 ("INCIDENT", {"id": "E01"}), ("CERT", {"id": "E01", "until": 1})):
        assert b.do("DR00a", k, **d)[1] == "rôle non autorisé"


def test_entree_malformee_ne_casse_pas_l_etat():
    b = Bench()
    for d in ({}, {"record": None}, {"record": REC, "purpose": []}, {"record": REC, "to": 3}):
        for k in ("ACCESS", "BREAK_GLASS", "CONSENT_REVOKE", "CONSENT_GRANT", "BG_REVIEW", "RECORD_MINT"):
            assert not b.do("DR00a", k, **d)[0]


def test_classification():
    b = Bench()
    c = lambda who, kind, **d: classify(b.wl.tx(who, kind, d, 1), b.st)
    assert c("DR00a", "ADMIN", dtype="admin") == "ROUTINE"
    assert c("DR00a", "ACCESS", record=REC, purpose="CARE") == "SENSITIVE"
    assert c("DR00a", "ACCESS", record="PAT000/genetic", purpose="CARE") == "STRICT"
    assert c("DR01a", "BREAK_GLASS", record=REC, reason="x") == "URGENT"
    b.st.denied["DR01a"] = 3       # tiers + recherche + refus récents : la même donnée devient stricte
    assert c("DR01a", "ACCESS", record=REC, purpose="RESEARCH") == "STRICT"
    b.st.alert = True
    assert c("DR00a", "ADMIN", dtype="admin") == "SENSITIVE"
    assert allowed_in("STRICT", "ROUTINE") and not allowed_in("ROUTINE", "STRICT") and allowed_in("SENSITIVE", "URGENT")


def test_quorums():
    vals = {vid(i): (1000, "ABCDE"[i % 5], "") for i in range(10)}
    s = lambda n: [vid(i) for i in range(n)]
    assert not quorum_ok(s(6), vals, POLICIES["ROUTINE"]) and quorum_ok(s(7), vals, POLICIES["ROUTINE"])
    assert not quorum_ok(s(7), vals, POLICIES["STRICT"]) and quorum_ok(s(8), vals, POLICIES["STRICT"])
    assert not quorum_ok([vid(0)] * 10, vals, POLICIES["ROUTINE"])      # signataire répété
    assert not exceeds_third(s(3), vals) and exceeds_third(s(4), vals)
    nine = {k: vals[k] for k in s(9)}
    assert not quorum_ok(s(6), nine, POLICIES["ROUTINE"])               # exactement 2/3 : insuffisant
    two = {vid(i): (1000, "AB"[i > 7], "") for i in range(10)}
    assert not quorum_ok(s(8), two, POLICIES["STRICT"])                 # une seule catégorie


def test_deux_quorums_se_coupent_sur_plus_d_un_tiers():
    import random
    rng, pols = random.Random(0), list(POLICIES.values())
    seen = 0
    for _ in range(4000):
        n = rng.randint(4, 12)
        vals = {vid(i): (rng.randint(20_000, 10**6), "ABCDE"[i % 5], "") for i in range(n)}
        a, b = (rng.sample(sorted(vals), rng.randint(1, n)) for _ in range(2))
        if quorum_ok(a, vals, rng.choice(pols)) and quorum_ok(b, vals, rng.choice(pols)):
            seen += 1
            assert exceeds_third(set(a) & set(b), vals)
    assert seen > 100


def test_reputation():
    v = {vid(i): rep.new_validator("", "A", 0, 10**9) for i in range(4)}
    w0 = rep.weight(v["E00"], 1)
    for h in range(1, 40):
        rep.on_block(v, h, "E01", ["E01", "E02"], [])
    assert rep.weight(v["E00"], 40) < w0 / 10 and rep.weight(v["E01"], 40) > w0
    rep.slash(v["E01"], 40)
    assert rep.weight(v["E01"], 41) == 0 and rep.weight(v["E01"], 40 + rep.JAIL) > 0
    w = rep.weight(v["E02"], 41)
    v["E02"]["cert"] = 5
    assert rep.weight(v["E02"], 41) < w
