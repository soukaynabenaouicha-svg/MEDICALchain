"""Bout en bout : vrais sockets TCP, chiffrement, gardiens de clé, passerelle FHIR."""
import json
import threading
import urllib.error
import urllib.request
import pytest
from medchain.app.fhir import serve
from medchain.app.network import LocalNetwork
from medchain.app.scenarios import ALL


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    n = LocalNetwork(7, str(tmp_path_factory.mktemp("d")), {"E05": "equivocate"}).start()
    yield n
    n.stop()


@pytest.fixture(scope="module")
def http(net):
    srv = serve(net, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}",
                                   json.dumps(body).encode() if body is not None else None,
                                   {k.replace("_", "-"): v for k, v in headers.items()})
        try:
            with urllib.request.urlopen(r) as f:
                return f.status, json.loads(f.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    yield call
    srv.shutdown()


@pytest.mark.parametrize("name", ["urgence", "revocation", "intrusion", "malveillant"])
def test_scenarios(net, name):
    assert [s for s in ALL[name](net) if not s["ok"]] == []


def test_parcours_fhir(http):
    doc = {"resourceType": "DocumentReference", "status": "current", "type": {"text": "imaging"},
           "subject": {"reference": "Patient/PAT001"}, "description": "IRM"}
    code, r = http("/fhir/DocumentReference", doc, X_Practitioner="DR01a")
    assert code == 201
    path = "/fhir/DocumentReference/" + r["id"]
    code, err = http(path, X_Practitioner="DR02a")
    assert code == 403 and err["resourceType"] == "OperationOutcome"
    consent = {"resourceType": "Consent", "status": "active", "provision": {
        "period": {"end": "2099-01-01T00:00:00Z"}, "purpose": [{"code": "TREAT"}],
        "actor": [{"reference": {"reference": "Practitioner/DR02a"}}],
        "data": [{"reference": {"reference": "DocumentReference/" + r["id"]}}]}}
    assert http("/fhir/Consent", consent, X_Patient="PAT001")[0] == 201
    assert http(path, X_Practitioner="DR02a") == (200, doc)
    assert http(path + "?purpose=HRESCH", X_Practitioner="DR02a")[0] == 403
    assert http("/fhir/Consent", {**consent, "status": "inactive"}, X_Patient="PAT001")[0] == 201
    assert http(path, X_Practitioner="DR02a")[0] == 403
    code, b = http("/fhir/AuditEvent", X_Patient="PAT001")
    assert b["total"] == 4 and [e["resource"]["outcome"] for e in b["entry"]] == ["8", "0", "8", "8"]
    assert http("/fhir/Consent", {"x": 1}, X_Patient="PAT001")[0] == 400


def test_stockage_ne_voit_que_du_chiffre(net):
    r = net.mint("DR00a", "PAT000", "clinical", {"secret": "groupe O negatif"})
    cid = net.view.state.records[r["record"]]["cid"]
    assert b"groupe" not in net.store.get(cid)
