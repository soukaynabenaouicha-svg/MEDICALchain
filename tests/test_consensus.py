import copy
import pytest
from helpers import Config, Workload, assert_safe, done, genesis, inject, key, network, push, vid
from medchain.consensus.context import classify
from medchain.consensus.engine import Engine, leader
from medchain.core.types import block_hash, make_block
from medchain.network.sim import SimNet
from medchain.storage.chainstore import ChainStore


def test_reseau_sain():
    net = network(7)
    sent = inject(net, Workload(7), 60, 4)
    net.run(8)
    nodes = list(net.nodes.values())
    assert_safe(nodes)
    assert all(done(x) == set(sent) for x in nodes)


@pytest.mark.parametrize("kind,mode", [("ADMIN", "ROUTINE"), ("clinical", "SENSITIVE"), ("genetic", "STRICT"),
                                       ("URGENT", "URGENT")])
def test_un_flux_homogene_utilise_son_mode(kind, mode):
    net = network(7)
    sent = inject(net, Workload(7, mix={kind: 1}), 60, 2)
    net.run(6)
    n = net.nodes[vid(0)]
    assert done(n) == set(sent) and {b["header"]["mode"] for b in n.chain} == {mode}


@pytest.mark.parametrize("kind", ["crash", "mute", "equivocate", "downgrade"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_trois_byzantins_sur_dix(kind, seed):
    net = network(10, 3, kind, seed)
    sent = inject(net, Workload(10, seed=seed), 40, 6)
    net.run(25)
    ok = [net.nodes[vid(i)] for i in range(3, 10)]
    assert_safe(ok)
    assert all(done(x) == set(sent) for x in ok)
    if kind == "equivocate":
        assert {w for _, w in ok[0].state.slash_log} <= {vid(i) for i in range(3)} and ok[0].state.slash_log


def test_quatre_sur_douze_bloque_mais_reste_sur():
    """À exactement un tiers, sans historique, le réseau s'arrête : il ne diverge pas."""
    net = network(12, 4, "crash")
    inject(net, Workload(12), 20, 3)
    net.run(15)
    ok = [net.nodes[vid(i)] for i in range(4, 12)]
    assert_safe(ok)
    assert max(len(x.chain) for x in ok) == 0


def test_partition_puis_reprise():
    net = network(10)
    sent = inject(net, Workload(10), 30, 9)
    net.run(2)
    small, big = {vid(i) for i in range(3)}, {vid(i) for i in range(3, 10)}
    net.partition = [small, big]
    net.run(6)
    a, b = net.nodes[vid(0)], net.nodes[vid(5)]
    assert len(b.chain) > len(a.chain) + 2
    net.partition = None
    net.run(25)
    assert_safe(list(net.nodes.values()))
    assert all(done(x) == set(sent) for x in net.nodes.values())


def test_partition_moitie_moitie_aucune_divergence():
    net = network(10)
    sent = inject(net, Workload(10), 30, 9)
    net.run(2)
    net.partition = [{vid(i) for i in range(5)}, {vid(i) for i in range(5, 10)}]
    net.run(3)
    h = max(len(x.chain) for x in net.nodes.values())
    net.run(8)
    assert max(len(x.chain) for x in net.nodes.values()) <= h
    net.partition = None
    net.run(40)
    assert_safe(list(net.nodes.values()))
    assert all(done(x) == set(sent) for x in net.nodes.values())


def test_mode_sous_evalue_rejete():
    net = network(4)
    n = net.nodes[vid(0)]
    tx = Workload(4).tx("DR00a", "ACCESS", {"record": "PAT000/genetic", "purpose": "CARE"}, 0)
    mk = lambda mode: make_block(1, n.state.last_hash, 1, mode, vid(0), [tx], None, [], n.state.digest)
    assert classify(tx, n.state) == "STRICT"
    assert n._valid_block(mk("STRICT")) and not n._valid_block(mk("ROUTINE")) and not n._valid_block(mk("SENSITIVE"))


def test_bloc_altere_rejete():
    net = network(4)
    n, wl = net.nodes[vid(0)], Workload(4)
    tx = wl.tx("DR00a", "ADMIN", {"dtype": "admin"}, 0)
    b = make_block(1, n.state.last_hash, 1, "ROUTINE", vid(0), [tx], None, [], n.state.digest)
    assert n._valid_block(b)
    for change in (lambda x: x["txs"][0]["data"].update(op="falsifié"), lambda x: x["header"].update(prev="0" * 64),
                   lambda x: x["txs"].append(x["txs"][0]), lambda x: x["header"].update(ts=10**9),
                   lambda x: x["header"].update(state_digest="0" * 64)):
        c = copy.deepcopy(b)
        change(c)
        assert not n._valid_block(c)


def test_rejeu_et_signature_fausse():
    net, wl = network(4), Workload(4)
    tx = wl.tx("DR00a", "ADMIN", {"dtype": "admin"}, 0)
    push(net, tx); net.run(2); push(net, tx)
    push(net, {**tx, "from": "DR01a"}); net.run(4)
    n = net.nodes[vid(0)]
    assert [t["id"] for b in n.chain for t in b["txs"]] == [tx["id"]]


def test_preautorisation_plus_rapide_que_la_finalite():
    net, wl, got = network(10), Workload(10), []
    net.client = lambda m: got.append(net.now_)
    fin = []
    for x in net.nodes.values():
        x.on_commit = lambda *a: fin.append(net.now_)
    push(net, wl.tx("DR01a", "BREAK_GLASS", {"record": "PAT000/clinical", "reason": "AVC"}, 0))
    net.run(3)
    assert len(got) == 10 and sorted(got)[3] < min(fin)


def test_arrivee_et_depart_de_validateurs():
    g = genesis(4, extra=2)
    net = network(4, gen=g)
    for i in (4, 5):
        net.add(vid(i), Engine(vid(i), key(vid(i)), g, net.env(vid(i))))
    wl = Workload(4)
    sent = inject(net, wl, 30, 6)
    net.run(1)
    for i, c in ((4, "CLINIQUE"), (5, "HOPITAL")):
        push(net, wl.tx("REG", "VAL_JOIN", {"id": vid(i), "pub": key(vid(i)).pub, "cat": c}, net.now_))
    net.run(3)
    push(net, wl.tx("REG", "VAL_LEAVE", {"id": vid(1)}, net.now_))
    net.run(12)
    assert_safe(list(net.nodes.values()))
    n = net.nodes[vid(0)]
    assert sorted(n.vals) == [vid(0), vid(2), vid(3), vid(4), vid(5)] and set(sent) <= done(n)
    assert any(b["header"]["proposer"] in (vid(4), vid(5)) for b in n.chain)


def test_leader_pondere():
    vals = {"A": (3000, "", "", True), "B": (1000, "", "", True)}
    n = sum(leader(vals, h, 0) == "A" for h in range(4000))
    assert 0.72 < n / 4000 < 0.78
    assert all(leader(vals, h, 0) != leader(vals, h, 1) for h in range(50))
    vals["A"] = (3000, "", "", False)          # vient de rater son tour
    assert all(leader(vals, h, 0) == "B" and leader(vals, h, 1) == "A" and leader(vals, h, 2) for h in range(50))


def test_redemarrage_depuis_le_disque(tmp_path):
    net, g, p = SimNet(1), genesis(4), str(tmp_path / "e00.jsonl")
    for i in range(4):
        net.add(vid(i), Engine(vid(i), key(vid(i)), g, net.env(vid(i)), Config(), ChainStore(p) if i == 0 else None))
    inject(net, Workload(4), 30, 2)
    net.run(5)
    a = net.nodes[vid(0)]
    b = Engine(vid(0), key(vid(0)), g, net.env(vid(0)), Config(), ChainStore(p))
    assert len(b.chain) == len(a.chain) > 0 and b.state.digest == a.state.digest
    s = open(p).read()
    open(p, "w").write(s.replace("rdv", "xxx", 1))
    with pytest.raises(ValueError):
        Engine(vid(0), key(vid(0)), g, net.env(vid(0)), Config(), ChainStore(p))


def test_alerte_et_retour_au_calme():
    net, wl = network(7), Workload(7, mix={"ADMIN": 1})
    sent = inject(net, wl, 40, 30)
    for k in range(12):
        net.at(2 + k * .05, lambda k=k: push(net, wl.attack(net.now_, f"DR{k % 6 + 1:02d}{'ab'[k // 6]}")[1]))
    net.run(35)
    log = net.nodes[vid(0)].state.alert_log
    assert [on for _, on in log] == [True, False]
    assert set(sent) <= done(net.nodes[vid(0)])
    assert net.nodes[vid(0)].stats["timeouts"] == 0      # le basculement ne coûte aucune vue


@pytest.mark.parametrize("seed", range(6))
def test_pannes_successives_au_dela_d_un_tiers(seed):
    """Quatre pannes espacées sur dix : la réputation ajuste les poids et la chaîne continue,
    même si une panne survient entre PREPARE et COMMIT d'un bloc strict."""
    net = network(10, seed=seed)
    mix = {"ADMIN": .5, "clinical": .3, "genetic": .2}
    inject(net, Workload(10, seed=seed, mix=mix), 60, 30)
    for k in range(4):
        net.at(6 * (k + 1), lambda k=k: setattr(net.nodes[vid(k)], "halted", True))
    net.run(26)
    ok = [net.nodes[vid(i)] for i in range(4, 10)]
    h = max(len(x.chain) for x in ok)
    net.run(40)
    assert_safe(ok)
    assert max(len(x.chain) for x in ok) > h + 5


def test_certificat_de_reprise_exige_l_accord_strict():
    net = network(10)
    n = net.nodes[vid(0)]
    tx = Workload(10).tx("DR00a", "ACCESS", {"record": "PAT000/genetic", "purpose": "CARE"}, 0)
    b = make_block(1, n.state.last_hash, 1, "STRICT", vid(0), [tx], None, [], n.state.digest)
    bh = block_hash(b)

    def qc(v, k, phase="PREPARE", **extra):
        sig = {vid(i): key(vid(i)).sign(["VOTE", phase, 1, v, bh]) for i in range(k)}
        return {"h": 1, "v": v, "phase": phase, "hash": bh, "sigs": sig, **extra}
    assert n._check_qc(qc(0, 8), b) and not n._check_qc(qc(0, 7), b)
    assert n._check_qc(qc(1, 7, origin=qc(0, 8)), b)
    assert not n._check_qc(qc(1, 7, origin=qc(0, 7)), b) and not n._check_qc(qc(0, 7, origin=qc(1, 8)), b)
    assert n._check_qc(qc(0, 7, "COMMIT"), b) and not n._check_qc(qc(0, 6, "COMMIT"), b)


def test_les_urgences_n_affament_pas_les_autres_voies():
    net = network(7)
    wl = Workload(7, mix={"URGENT": .5, "ADMIN": .2, "clinical": .2, "genetic": .1})
    sent = inject(net, wl, 300, 5)
    net.run(5.0)
    n = net.nodes[vid(0)]
    late = [t for t, k in sent.items() if t not in done(n)]
    assert len(late) < 0.35 * len(sent)
    net.run(9)
    assert done(n) == set(sent)
