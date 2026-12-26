"""Les quatre scénarios imposés, exécutés sur le vrai réseau TCP local."""
import time


def _step(steps, label, ok, detail):
    steps.append({"etape": label, "ok": bool(ok), "detail": detail})


def _try_read(net, who, record, cert=None):
    try:
        return net.read(who, record, cert)
    except PermissionError as e:
        return str(e)


def _new(net, dtype="clinical"):
    doc = {"resourceType": "DocumentReference", "groupe_sanguin": "O-", "allergie": "pénicilline"}
    r = net.mint("DR00a", "PAT000", dtype, doc)
    return r["record"], doc


def urgence(net):
    s = []
    rec, doc = _new(net)
    _step(s, "Dossier chiffré créé, aucun consentement donné à DR01a", True, rec)
    r = _try_read(net, "DR01a", rec)
    _step(s, "Lecture sans autorisation refusée", isinstance(r, str), r)
    e = net.emergency("DR01a", rec, "arrêt cardiaque")
    _step(s, "Pré-autorisation d'urgence obtenue", True, f"{e['ms']} ms, {len(e['cert']['sigs'])} établissements")
    _step(s, "Dossier déchiffré", _try_read(net, "DR01a", rec, e["cert"]) == doc, "contenu lisible par l'urgentiste")
    f = net.wait(e["tx"])
    _step(s, "Accès inscrit définitivement", f["ok"], f"bloc {f['height']}, mode {f['mode']}, {f['ms']} ms")
    n = net.on_loop(lambda: [x["to"] for x in net.view.state.notifications[-4:]])
    _step(s, "Notification multi-parties", len(n) == 4, ", ".join(n))
    for rv in ("REV1", "REV2"):
        net.submit(rv, "BG_REVIEW", {"bg": e["tx"], "justified": True})
    st = net.on_loop(lambda: net.view.state.bg[e["tx"]]["status"])
    _step(s, "Revue a posteriori par deux relecteurs", st == "JUSTIFIE", st)
    return s


def revocation(net):
    s = []
    net.submit("REG", "REINSTATE", {"id": "DR02a"})      # rejouable : compteur de refus remis à zéro
    rec, doc = _new(net)
    far = int(time.time() * 1000) + 3_600_000
    g = net.submit("PAT000", "CONSENT_GRANT", {"record": rec, "to": "DR02a", "purposes": ["CARE"],
                                             "uses": 5, "expiry": far})
    _step(s, "Le patient consent (soins, 5 usages, 1 h)", g["ok"], f"mode {g['mode']}, {g['ms']} ms")
    a = net.submit("DR02a", "ACCESS", {"record": rec, "purpose": "CARE"})
    net.settle()
    _step(s, "Accès autorisé et déchiffré", a["ok"] and _try_read(net, "DR02a", rec) == doc, f"{a['ms']} ms")
    b = net.submit("DR02a", "ACCESS", {"record": rec, "purpose": "RESEARCH"})
    _step(s, "Finalité recherche refusée", not b["ok"], b["why"])
    v = net.submit("PAT000", "CONSENT_REVOKE", {"record": rec, "to": "DR02a"})
    net.settle()
    _step(s, "Révocation", v["ok"], f"mode {v['mode']}, {v['ms']} ms")
    r = _try_read(net, "DR02a", rec)
    _step(s, "La clé n'est plus délivrée", isinstance(r, str), r)
    c = net.submit("DR02a", "ACCESS", {"record": rec, "purpose": "CARE"})
    _step(s, "Nouvel accès refusé", not c["ok"], c["why"])
    return s


def intrusion(net):
    s = []
    net.submit("REG", "REINSTATE", {"id": "DR03b"})
    rec, _ = _new(net, "genetic")
    for k in range(5):
        r = net.submit("DR03b", "ACCESS", {"record": rec, "purpose": "RESEARCH"})
        _step(s, f"Tentative {k + 1} refusée", not r["ok"], f"{r['why']}, mode {r['mode']}")
    sus = net.on_loop(lambda: net.view.state.identities["DR03b"].get("suspended"))
    _step(s, "Praticien suspendu automatiquement", sus, "après 5 refus")
    log = net.on_loop(lambda: [e for e in net.view.state.audit_for_patient("PAT000") if e["who"] == "DR03b"])
    _step(s, "Le patient voit les tentatives dans son journal", len(log) >= 5, f"{len(log)} entrées")
    return s


def malveillant(net):
    s = []
    bad = [i for i, x in net.nodes.items() if type(x).__name__ == "Equivocator"]
    if not bad:
        _step(s, "Aucun noeud malveillant dans ce réseau", False, "relancer avec --malveillant")
        return s
    b, before = bad[0], 800_000      # conformité initiale de tout validateur
    for k in range(60):
        net.submit("DR00a", "ADMIN", {"dtype": "admin", "op": f"rdv{k}"})
        if net.on_loop(lambda: net.view.state.validators[b]["slashes"]):
            break
    v = net.on_loop(lambda: dict(net.view.state.validators[b]))
    _step(s, f"{b} signe deux blocs concurrents : preuve inscrite", v["slashes"] > 0, f"après {k + 1} blocs")
    _step(s, "Conformité dégradée et quarantaine", v["C"] < before,
          f"C : {before / 1e6:.2f} -> {v['C'] / 1e6:.2f}, exclu jusqu'au bloc {v['jail']}")
    net.settle()
    hs = net.on_loop(lambda: {x.state.digest for x in net.nodes.values() if x.id != b and len(x.chain) == len(net.view.chain)})
    _step(s, "Aucune divergence entre noeuds honnêtes", len(hs) == 1, "même empreinte d'état")
    return s


ALL = {"urgence": urgence, "revocation": revocation, "intrusion": intrusion, "malveillant": malveillant}
