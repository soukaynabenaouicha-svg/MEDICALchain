"""Application web de bout en bout : comptes, consentement, urgence, revue, redémarrage."""
import json
import threading
import urllib.error
import urllib.request
import pytest
from medchain.app.network import LocalNetwork
from medchain.app.web import App, serve


class Client:
    def __init__(self, port):
        self.base, self.cookie = f"http://127.0.0.1:{port}", ""

    def __call__(self, path, body=None, **headers):
        h = {"Cookie": self.cookie, "Content-Type": "application/json", **headers}
        r = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), h)
        try:
            with urllib.request.urlopen(r) as f:
                if f.headers.get("Set-Cookie"):
                    self.cookie = f.headers["Set-Cookie"].split(";")[0]
                return f.status, json.loads(f.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def login(self, email):
        assert self("/app/login", {"email": email, "password": "demo1234"})[0] == 200
        return self


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("web"))
    net = LocalNetwork(7, d).start()
    app = App(net, d)
    srv = serve(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield lambda: Client(srv.server_port), app, d
    srv.shutdown()
    net.stop()


def test_parcours_complet(web):
    new, app, _ = web
    pat, doc = new().login("ahmed@demo.ma"), new().login("karim@demo.ma")
    rec = pat("/app/patient/home")[1]["records"][0]["id"]
    assert pat("/app/patient/read", {"record": rec})[1]["content"]["blood"] == "O-"
    assert doc("/app/doctor/open", {"record": rec, "purpose": "CARE"}) == (403, {"error": "aucun consentement"})
    assert doc("/app/doctor/request", {"record": rec, "purpose": "CARE", "note": "suivi"})[0] == 200
    r = pat("/app/patient/home")[1]["requests"][0]
    assert r["doctor_name"] == "Dr Karim Idrissi"
    g = {"record": rec, "to": r["doctor"], "purposes": ["CARE"], "minutes": 60, "uses": 3}
    assert pat("/app/patient/grant", g)[0] == 200 and pat("/app/patient/home")[1]["requests"] == []
    assert doc("/app/doctor/open", {"record": rec, "purpose": "CARE"})[1]["content"]["allergies"] == "Penicillin"
    assert doc("/app/doctor/open", {"record": rec, "purpose": "RESEARCH"})[1]["error"] == "finalité non autorisée"
    assert pat("/app/patient/revoke", g)[0] == 200
    assert doc("/app/doctor/open", {"record": rec, "purpose": "CARE"})[0] == 403

    assert doc("/app/doctor/emergency", {"record": rec, "reason": " "})[0] == 400
    e = doc("/app/doctor/emergency", {"record": rec, "reason": "Arrêt cardiaque, patient inconscient"})[1]
    assert e["content"]["blood"] == "O-" and e["votes"] >= 3
    j = pat("/app/patient/home")[1]["journal"][0]
    assert j["kind"] == "BREAK_GLASS" and j["reason"]["text"].startswith("Arrêt cardiaque")
    # Le motif en clair n'est jamais sur la chaîne.
    assert "cardiaque" not in json.dumps(app.net.on_loop(lambda: app.net.view.chain[:]), ensure_ascii=False)

    for i, mail in enumerate(("comite1@demo.ma", "comite2@demo.ma")):
        com = new().login(mail)
        case = com("/app/committee/home")[1]["cases"][0]
        assert case["votes"] == i
        assert com("/app/committee/review", {"tx": case["tx"], "justified": False})[0] == 200
    assert doc("/app/me")[1]["user"]["suspended"]
    assert doc("/app/doctor/open", {"record": rec, "purpose": "CARE"})[1]["error"] == "praticien suspendu"
    assert com("/app/committee/reinstate", {"id": "DR-KARIM"})[0] == 200


def test_inscription_medecin_validee_par_son_hopital(web):
    new, _, _ = web
    d, h, other = new(), new().login("hopital.rabat@demo.ma"), new().login("clinique.marrakech@demo.ma")
    form = {"role": "doctor", "name": "Dr Test", "email": "t@x.ma", "password": "motdepasse", "inst": "E00"}
    assert d("/app/signup", form)[1]["status"] == "PENDING"
    assert d("/app/doctor/home")[0] == 403
    did = next(x["id"] for x in h("/app/hospital/home")[1]["doctors"] if x["name"] == "Dr Test")
    assert other("/app/hospital/approve", {"id": did, "accept": True})[0] == 400
    assert h("/app/hospital/approve", {"id": did, "accept": True, "emergency": False})[0] == 200
    assert d("/app/doctor/home")[0] == 200
    pid = d("/app/doctor/search", {"q": "ahmed"})[1][0]["id"]
    rid = d("/app/doctor/patient", {"id": pid})[1]["records"][0]["id"]
    assert d("/app/doctor/emergency", {"record": rid, "reason": "urgence vitale"})[0] == 403
    assert d("/app/doctor/record", {"patient": pid, "type": "imaging", "title": "IRM"})[0] == 200
    assert new()("/app/signup", form)[0] == 400


def test_cloisonnement(web):
    new, app, _ = web
    anon = new()
    assert anon("/app/me")[1]["user"] is None and anon("/app/overview")[0] == 401
    assert anon("/app/login", {"email": "ahmed@demo.ma", "password": "faux"})[0] == 403
    pat = new().login("ahmed@demo.ma")
    for p in ("/app/overview", "/app/doctor/home", "/app/hospital/home", "/app/committee/home"):
        assert pat(p)[0] == 403
    p2 = new()
    assert p2("/app/signup", {"role": "patient", "name": "Sara Test", "email": "s@x.ma", "password": "motdepasse"})[0] == 200
    rec = pat("/app/patient/home")[1]["records"][0]["id"]
    assert p2("/app/patient/read", {"record": rec})[0] == 403
    assert p2("/app/patient/grant", {"record": rec, "to": "DR-KARIM", "purposes": ["CARE"], "minutes": 9, "uses": 1})[0] == 403
    assert p2("/app/signup", {"role": "hospital", "name": "Faux", "email": "h@x.ma", "password": "motdepasse"})[0] == 400
    # L'identité FHIR vient de la session, pas de l'en-tête.
    code, b = p2("/fhir/AuditEvent", None, **{"X-Patient": "PAT-AHMED"})
    assert code == 200 and b["total"] == 0
    assert pat("/app/patient/home", None, Host="mechant.example")[0] == 403
    assert "motdepasse" not in open(app.acc.path, encoding="utf-8").read()


def test_page_unique(web):
    new, app, _ = web
    c = new().login("ahmed@demo.ma")
    # Hors démonstration, l'en-tête est ignoré et la page n'existe pas.
    assert c("/app/doctor/home", None, **{"X-Act-As": "DR-KARIM"})[0] == 403 and c("/app/demo/home")[0] == 404
    app.demo = True
    try:
        assert new()("/app/demo/home")[0] == 401
        pid = c("/app/demo/new", {"role": "patient", "name": "Lina Test"})[1]["id"]
        did = c("/app/demo/new", {"role": "doctor", "name": "Dr Demo", "inst": "E06", "emergency": True})[1]["id"]
        d, p = {"X-Act-As": did}, {"X-Act-As": pid}
        assert c("/app/doctor/record", {"patient": pid, "type": "clinical", "title": "Note", "blood": "A+"}, **d)[0] == 200
        rec = c("/app/patient/home", None, **p)[1]["records"][0]["id"]
        # Les règles de la blockchain s'appliquent aussi à la page unique.
        assert c("/app/doctor/open", {"record": rec, "purpose": "CARE"}, **d)[1]["error"] == "aucun consentement"
        assert c("/app/doctor/emergency", {"record": rec, "reason": "Accident grave"}, **d)[1]["content"]["blood"] == "A+"
        h = c("/app/demo/home")[1]
        assert h["cases"][0]["patient_name"] == "Lina Test" and h["overview"]["blocs"][0]["signataires"]
    finally:
        app.demo = False


def test_scenarios_rejouables(web):
    new, _, _ = web
    h = new().login("hopital.rabat@demo.ma")
    for _ in range(4):
        assert all(s["ok"] for s in h("/app/scenario", {"name": "revocation"})[1])
    assert h("/app/overview")[1]["totaux"]["patients"] >= 1


def test_tout_survit_a_un_redemarrage(tmp_path):
    d = str(tmp_path)
    net = LocalNetwork(7, d).start()
    app = App(net, d)
    u = app.acc.by_id("PAT-AHMED")
    rec = app.records(u["id"])[0]["id"]
    n = len(net.view.chain)
    net.stop()
    with open(tmp_path / "E01.jsonl", "a") as f:
        f.write('[{"header"')                      # coupure de courant pendant une écriture
    net = LocalNetwork(7, d).start()
    try:
        app = App(net, d)
        assert len(net.view.chain) >= n and app.read_own(u, {"record": rec})["content"]["blood"] == "O-"
        app.grant(u, {"record": rec, "to": "DR-KARIM", "purposes": ["CARE"], "minutes": 5, "uses": 1})
        assert app.open(app.acc.by_id("DR-KARIM"), {"record": rec, "purpose": "CARE"})["content"]["blood"] == "O-"
    finally:
        net.stop()
