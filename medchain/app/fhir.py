"""Passerelle hospitalière simulée : sous-ensemble de ressources HL7 FHIR R4 et tableau de bord.

    python -m medchain.app.fhir [--port 8080] [--noeuds 7] [--malveillant]

Écoute sur 127.0.0.1 seulement. L'en-tête X-Practitioner / X-Patient remplace ici une vraie
authentification (SMART on FHIR) : c'est une simulation, avec des clés de test."""
import argparse
import calendar
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from ..consensus import reputation as rep
from .network import LocalNetwork
from .scenarios import ALL

PURPOSE = {"TREAT": "CARE", "HRESCH": "RESEARCH", "HOPERAT": "ADMIN"}   # codes v3-ActReason
HTML = os.path.join(os.path.dirname(__file__), "dashboard.html")


def outcome(text, code="forbidden"):
    return {"resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": code, "diagnostics": text}]}


def audit_event(e):
    return {"resourceType": "AuditEvent", "id": e["tx"][:16], "recorded": iso(e["ts"]),
            "outcome": "0" if e["ok"] else "8", "outcomeDesc": e["why"],
            "agent": [{"who": {"reference": f"Practitioner/{e['who']}"}, "requestor": True}],
            "purposeOfEvent": [{"text": e["purpose"] or e["kind"]}],
            "entity": [{"what": {"reference": f"DocumentReference/{e['record']}"}, "description": e["level"]}]}


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def status(net):
    st = net.view.state
    vals = [{"id": i, "cat": v["cat"], "poids": rep.weight(v, st.height + 1) / 1e6, "P": v["P"] / 1e6,
             "C": v["C"] / 1e6, "I": v["I"] / 1e6, "quarantaine": max(0, v["jail"] - st.height)}
            for i, v in sorted(st.validators.items())]
    blocks = [{"h": b["header"]["height"], "mode": b["header"]["mode"], "leader": b["header"]["proposer"],
               "tx": len(b["txs"]), "votes": len(q["sigs"]), "vue": q["v"], "signataires": sorted(q["sigs"]), "preuves": len(b["evidence"])}
              for b, q in list(zip(net.view.chain, net.view.qcs))[-12:]]
    return {"hauteur": st.height, "alerte": st.alert, "validateurs": vals, "blocs": blocks[::-1],
            "audit": st.audit[-12:][::-1]}


class Handler(BaseHTTPRequestHandler):
    net, demo_lock = None, threading.Lock()

    def log_message(self, *a):
        pass

    def reply(self, code, obj, ctype="application/fhir+json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ValueError("corps trop volumineux")
        return json.loads(self.rfile.read(n) or b"{}")

    def run(self, fn):
        try:
            fn()
        except PermissionError as e:
            self.reply(403, outcome(str(e)))
        except (KeyError, ValueError, TypeError) as e:
            self.reply(400, outcome(f"requête invalide : {e}", "invalid"))
        except TimeoutError as e:
            self.reply(504, outcome(str(e), "timeout"))

    def do_GET(self):
        self.run(self._get)

    def do_POST(self):
        self.run(self._post)

    def _get(self):
        u = urlparse(self.path)
        path, qs, net = unquote(u.path), parse_qs(u.query), self.net
        if path == "/":
            with open(HTML, "rb") as f:
                return self.reply(200, f.read(), "text/html")
        if path == "/api/status":
            return self.reply(200, net.on_loop(lambda: status(net)), "application/json")
        if path == "/fhir/metadata":
            res = [{"type": t} for t in ("DocumentReference", "Consent", "AuditEvent")]
            return self.reply(200, {"resourceType": "CapabilityStatement", "status": "draft", "kind": "instance",
                                    "fhirVersion": "4.0.1", "format": ["json"], "date": "2026-12-23",
                                    "rest": [{"mode": "server", "resource": res}]})
        if path == "/fhir/AuditEvent":
            who = self.headers["X-Patient"]
            ev = net.on_loop(lambda: net.view.state.audit_for_patient(who))
            return self.reply(200, {"resourceType": "Bundle", "type": "searchset", "total": len(ev),
                                    "entry": [{"resource": audit_event(e)} for e in ev]})
        if path.startswith("/fhir/DocumentReference/"):
            return self.read_doc(path.removeprefix("/fhir/DocumentReference/"), qs)
        self.reply(404, outcome("ressource inconnue", "not-found"))

    def read_doc(self, record, qs):
        net, who = self.net, self.headers["X-Practitioner"]
        reason = (qs.get("emergency") or [None])[0]
        if reason:
            e = net.emergency(who, record, reason)
            return self.reply(200, net.read(who, record, e["cert"]))
        r = net.submit(who, "ACCESS", {"record": record, "purpose": PURPOSE[(qs.get("purpose") or ["TREAT"])[0]]})
        if not r["ok"]:
            raise PermissionError(r["why"])
        net.settle()
        self.reply(200, net.read(who, record))

    def _post(self):
        path, net = unquote(urlparse(self.path).path), self.net
        if path.startswith("/demo/"):
            name = path.removeprefix("/demo/")
            if name not in ALL:
                return self.reply(404, outcome("scénario inconnu", "not-found"))
            with self.demo_lock:
                return self.reply(200, ALL[name](net), "application/json")
        d = self.body()
        if path == "/fhir/DocumentReference":
            pat = d["subject"]["reference"].removeprefix("Patient/")
            r = net.mint(self.headers["X-Practitioner"], pat, d["type"]["text"], d)
            if not r["ok"]:
                raise PermissionError(r["why"])
            return self.reply(201, {"resourceType": "DocumentReference", "id": r["record"], "status": "current"})
        if path == "/fhir/Consent":
            pat, prov = self.headers["X-Patient"], d["provision"]
            data = {"record": prov["data"][0]["reference"]["reference"].removeprefix("DocumentReference/"),
                    "to": prov["actor"][0]["reference"]["reference"].removeprefix("Practitioner/")}
            if d["status"] == "inactive":
                r = net.submit(pat, "CONSENT_REVOKE", data)
            else:
                end = calendar.timegm(time.strptime(prov["period"]["end"], "%Y-%m-%dT%H:%M:%SZ")) * 1000
                r = net.submit(pat, "CONSENT_GRANT", {**data, "expiry": end, "uses": int(d.get("uses", 10)),
                                                      "purposes": [PURPOSE[c["code"]] for c in prov["purpose"]]})
            if not r["ok"]:
                raise PermissionError(r["why"])
            return self.reply(201, {"resourceType": "Consent", "id": r["tx"][:16], "status": d["status"]})
        self.reply(404, outcome("ressource inconnue", "not-found"))


def serve(net, port):
    Handler.net = net
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--noeuds", type=int, default=7)
    a.add_argument("--malveillant", action="store_true", help="un établissement signe des blocs contradictoires")
    a = a.parse_args()
    with tempfile.TemporaryDirectory() as d:
        net = LocalNetwork(a.noeuds, d, {"E05": "equivocate"} if a.malveillant else None).start()
        print(f"Tableau de bord : http://127.0.0.1:{a.port}")
        try:
            serve(net, a.port).serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            net.stop()


if __name__ == "__main__":
    main()
