"""Application web MedChain. Par défaut, une seule page réunit patient, médecin, leader et tableau de bord
(vue de démonstration). Avec --separate, chaque utilisateur ne voit que son propre espace.

    python -m medchain.app.web                 puis http://127.0.0.1:8080
    python -m medchain.app.web --reset         repart d'une base vide

Chaque action (consentement, accès, urgence, revue) est une vraie transaction de la blockchain locale.
Écoute sur 127.0.0.1 seulement ; comptes, hôpitaux et patients sont fictifs."""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse
from . import fhir
from .accounts import Accounts
from .genesis import key
from .network import LocalNetwork
from .scenarios import ALL

STATIC = os.path.join(os.path.dirname(__file__), "static")
FILES = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
         "/app.js": ("app.js", "text/javascript"), "/icons.js": ("icons.js", "text/javascript"),
         "/fond.jpg": ("fond.jpg", "image/jpeg")}
HOSPITALS = {"E00": ("Al Amal Hospital", "Rabat"), "E01": ("Atlas Laboratory", "Casablanca"),
             "E02": ("Palmeraie Clinic", "Marrakech"), "E03": ("Health Authority", "Rabat"),
             "E04": ("Zellige Research Centre", "Fez"), "E05": ("Menara Hospital", "Marrakech"),
             "E06": ("Strait Laboratory", "Tanger")}
CARE_SITES = ("E00", "E01", "E02", "E04", "E06")
DTYPES = ("clinical", "imaging", "genetic")
DEMO_PW = "demo1234"


class App:
    """Logique de l'application, sans HTTP. Toute règle d'accès reste appliquée par la blockchain."""

    def __init__(self, net, datadir, seed=True, demo=False):
        self.net, self.demo = net, demo
        self.acc = Accounts(os.path.join(datadir, "comptes.json"))
        if seed and not self.acc.db["seeded"]:
            self.seed()

    # ---- outils ----
    def state(self, fn):
        return self.net.on_loop(lambda: fn(self.net.view.state))

    def tx(self, who, kind, data):
        r = self.net.submit(who, kind, data)
        if not r["ok"]:
            raise PermissionError(r["why"])
        self.net.settle()
        return r

    def site(self, inst):
        n, c = HOSPITALS.get(inst, (inst, ""))
        return {"id": inst, "name": n, "city": c}

    def register(self, u, emergency=False):
        data = {"id": u["id"], "role": "PATIENT" if u["role"] == "patient" else "PRACTITIONER", "pub": key(u["id"]).pub}
        if u["role"] == "doctor":
            data |= {"inst": u["inst"], "emergency": emergency}
        self.tx("REG", "REGISTER", data)

    def seed(self):
        def add(email, name, role, cid, **x):
            u = self.acc.by_id(cid) or self.acc.create(email, DEMO_PW, name, role, cid, **x)
            if role in ("patient", "doctor") and not self.state(lambda s: cid in s.identities):
                self.register(u, x.get("emergency", False))
            return u
        for inst, mail in (("E00", "hopital.rabat"), ("E02", "clinique.marrakech")):
            add(mail + "@demo.ma", HOSPITALS[inst][0], "hospital", "ADMIN-" + inst, inst=inst)
        add("comite1@demo.ma", "Nadia Berrada", "committee", "REV1")
        add("comite2@demo.ma", "Omar Tazi", "committee", "REV2")
        yas = add("yasmine@demo.ma", "Dr Yasmine Alaoui", "doctor", "DR-YASMINE", inst="E00", emergency=False)
        add("karim@demo.ma", "Dr Karim Idrissi", "doctor", "DR-KARIM", inst="E02", emergency=True)
        ahmed = add("ahmed@demo.ma", "Ahmed Bennani", "patient", "PAT-AHMED", phone="+212 6 00 00 00 00")
        if not self.records(ahmed["id"]):
            self.add_record(yas, {"patient": ahmed["id"], "type": "clinical", "title": "Health summary",
                                  "blood": "O-", "allergies": "Penicillin", "treatments": "Aspirin 75 mg",
                                  "notes": "High blood pressure, followed since 2021."})
            self.add_record(yas, {"patient": ahmed["id"], "type": "genetic", "title": "Cardiac gene panel",
                                  "notes": "Fictional result, for the demonstration."})
        self.acc.db["seeded"] = True
        self.acc.save()

    # ---- comptes ----
    def signup(self, d):
        role = d["role"]
        if role not in ("patient", "doctor"):
            raise ValueError("rôle invalide")
        code = ("PAT-" if role == "patient" else "DR-") + secrets.token_hex(4).upper()
        if role == "patient":
            u = self.acc.create(d["email"], d["password"], d["name"], role, code, phone=str(d.get("phone", ""))[:30])
            self.register(u)
            return u
        if d["inst"] not in CARE_SITES:
            raise ValueError("établissement invalide")
        # Un médecin n'existe sur la chaîne qu'après l'accord de son établissement.
        return self.acc.create(d["email"], d["password"], d["name"], role, code, inst=d["inst"],
                               speciality=str(d.get("speciality", ""))[:60], emergency=False, status="PENDING")

    def me(self, u):
        out = {k: u.get(k) for k in ("name", "email", "role", "id", "status", "emergency", "phone", "speciality")}
        if u.get("inst"):
            out["site"] = self.site(u["inst"])
        if u["role"] == "doctor" and u["status"] == "ACTIVE":
            out["suspended"] = bool(self.state(lambda s: s.identities[u["id"]].get("suspended")))
        return out

    # ---- lecture de la chaîne ----
    def index(self):
        """Hauteur, date et contenu de chaque transaction."""
        return self.net.on_loop(lambda: {t["id"]: (b["header"]["height"], b["header"]["mode"], t)
                                         for b in self.net.view.chain for t in b["txs"]})

    def records(self, patient, who=None):
        now = int(time.time() * 1000)

        def get(s):
            out = []
            for rid, r in s.records.items():
                if r["owner"] != patient or "-" not in rid.split("/")[-1]:
                    continue
                c = s.consents.get(f"{rid}|{who}")
                out.append({"id": rid, "type": r["dtype"], "site": self.site(r["custodian"]), "hash": r["hash"],
                            "consent": c and c["expiry"] > now and {**c}, "until": s.grants.get(f"{rid}|{who}", 0)})
            return out
        return self.state(get)

    def journal(self, keep, limit=60):
        idx, out = self.index(), []
        bg = self.state(lambda s: {k: dict(v) for k, v in s.bg.items()})
        for e in reversed(self.state(lambda s: list(s.audit))):
            if not keep(e):
                continue
            h, mode, _ = idx[e["tx"]]
            doc = self.acc.by_id(e["who"])
            owner = self.state(lambda s: s.records.get(e["record"], {}).get("owner"))
            out.append({"tx": e["tx"], "ts": e["ts"], "height": h, "mode": mode, "kind": e["kind"], "ok": e["ok"],
                        "why": e["why"], "purpose": e["purpose"], "doctor": self.acc.name(e["who"]), "doctor_id": e["who"],
                        "site": self.site(doc["inst"]) if doc and doc.get("inst") else None, "record": e["record"],
                        "patient": owner, "patient_name": self.acc.name(owner) if owner else "",
                        "type": self.state(lambda s: s.records.get(e["record"], {}).get("dtype")),
                        "reason": self.acc.db["reasons"].get(e["tx"]), "review": bg.get(e["tx"], {}).get("status")})
            if len(out) >= limit:
                break
        return out

    # ---- patient ----
    def patient_home(self, u):
        now = int(time.time() * 1000)

        def cons(s):
            return [{"record": k.split("|")[0], "to": k.split("|")[1], **c} for k, c in s.consents.items()
                    if s.records[k.split("|")[0]]["owner"] == u["id"]]
        consents = [{**c, "doctor": self.acc.name(c["to"]), "expired": c["expiry"] <= now or c["uses"] <= 0,
                     "site": self.site((self.acc.by_id(c["to"]) or {}).get("inst", ""))} for c in self.state(cons)]
        reqs = [self.req_view(r) for r in self.acc.db["requests"] if r["patient"] == u["id"] and r["status"] == "PENDING"]
        return {"records": self.records(u["id"]), "consents": consents, "requests": reqs,
                "journal": self.journal(lambda e: (e["record"] or "").startswith(u["id"] + "/")),
                "doctors": self.doctors(), "seen": u.get("seen", 0), "phone": u.get("phone", "")}

    def doctors(self):
        return [{"id": x["id"], "name": x["name"], "site": self.site(x["inst"])}
                for x in self.acc.db["users"].values() if x["role"] == "doctor" and x["status"] == "ACTIVE"]

    def req_view(self, r):
        d = self.acc.by_id(r["doctor"])
        return {**r, "doctor_name": d["name"], "patient_name": self.acc.name(r["patient"]), "site": self.site(d["inst"])}

    def seen(self, u):
        u["seen"] = int(time.time() * 1000)
        self.acc.save()
        return {}

    def grant(self, u, d):
        minutes, uses = int(d["minutes"]), int(d["uses"])
        if not 1 <= minutes <= 525_600 or not 1 <= uses <= 1000:
            raise ValueError("durée ou nombre d'accès invalide")
        r = self.tx(u["id"], "CONSENT_GRANT", {"record": d["record"], "to": d["to"], "purposes": list(d["purposes"]),
                                               "uses": uses, "expiry": int(time.time() * 1000) + minutes * 60_000})
        self._close(u, d["record"], d["to"], "ACCEPTED")
        return r

    def revoke(self, u, d):
        return self.tx(u["id"], "CONSENT_REVOKE", {"record": d["record"], "to": d["to"]})

    def _close(self, u, record, doctor, status):
        with self.acc.lock:
            for r in self.acc.db["requests"]:
                if r["patient"] == u["id"] and r["record"] == record and r["doctor"] == doctor and r["status"] == "PENDING":
                    r["status"] = status
            self.acc.save()
        return {}

    def decline(self, u, d):
        return self._close(u, d["record"], d["to"], "DECLINED")

    def read_own(self, u, d):
        return {"content": self.net.read(u["id"], d["record"])}

    # ---- médecin ----
    def doctor_home(self, u):
        reqs = [self.req_view(r) for r in self.acc.db["requests"] if r["doctor"] == u["id"]][-10:][::-1]
        return {"journal": self.journal(lambda e: e["who"] == u["id"], 20), "requests": reqs}

    def search(self, q):
        q = q.strip().lower()
        if len(q) < 2:
            return []
        return [{"id": x["id"], "name": x["name"]} for x in self.acc.db["users"].values()
                if x["role"] == "patient" and (q in x["name"].lower() or q == x["id"].lower())][:8]

    def patient_file(self, u, pid):
        p = self.acc.by_id(pid)
        if not p or p["role"] != "patient":
            raise ValueError("patient inconnu")
        pend = {r["record"] for r in self.acc.db["requests"] if r["doctor"] == u["id"] and r["status"] == "PENDING"}
        return {"id": pid, "name": p["name"], "records": [{**r, "pending": r["id"] in pend} for r in self.records(pid, u["id"])]}

    def open(self, u, d):
        """Relit sans nouvelle transaction si une autorisation court encore, sinon demande l'accès."""
        now = int(time.time() * 1000)
        if d["purpose"] == "CARE" and self.state(lambda s: s.has_grant(u["id"], d["record"], now)):
            r = {"ms": None}
        else:
            r = self.tx(u["id"], "ACCESS", {"record": d["record"], "purpose": d["purpose"]})
        return {"content": self.net.read(u["id"], d["record"]), "ms": r["ms"], "height": r.get("height"),
                "mode": r.get("mode"), "until": self.state(lambda s: s.grants.get(f"{d['record']}|{u['id']}", 0))}

    def emergency(self, u, d):
        reason = str(d["reason"]).strip()
        if not 5 <= len(reason) <= 300:
            raise ValueError("motif obligatoire (5 caractères au minimum)")
        if not u.get("emergency"):
            raise PermissionError("médecin non habilité aux urgences")
        # Le motif est une donnée de santé : la chaîne n'en garde qu'une empreinte salée.
        salt = secrets.token_hex(8)
        e = self.net.emergency(u["id"], d["record"], "sha256:" + hashlib.sha256((salt + reason).encode()).hexdigest())
        content = self.net.read(u["id"], d["record"], e["cert"])
        with self.acc.lock:
            self.acc.db["reasons"][e["tx"]] = {"text": reason, "salt": salt}
            self.acc.save()
        f = self.net.wait(e["tx"])
        self.net.settle()
        return {"content": content, "preauth_ms": e["ms"], "votes": len(e["cert"]["sigs"]), "ms": f["ms"],
                "height": f["height"], "mode": f["mode"],
                "until": self.state(lambda s: s.grants.get(f"{d['record']}|{u['id']}", 0))}

    def request(self, u, d):
        owner = self.state(lambda s: s.records[d["record"]]["owner"])
        if d["purpose"] not in ("CARE", "RESEARCH"):
            raise ValueError("finalité invalide")
        with self.acc.lock:
            if any(r["doctor"] == u["id"] and r["record"] == d["record"] and r["status"] == "PENDING"
                   for r in self.acc.db["requests"]):
                raise ValueError("demande déjà envoyée")
            self.acc.db["requests"].append({"id": secrets.token_hex(6), "doctor": u["id"], "patient": owner,
                                            "record": d["record"], "purpose": d["purpose"], "status": "PENDING",
                                            "note": str(d.get("note", ""))[:200], "ts": int(time.time() * 1000)})
            self.acc.save()
        return {}

    def add_record(self, u, d):
        p = self.acc.by_id(d["patient"])
        if not p or p["role"] != "patient" or d["type"] not in DTYPES:
            raise ValueError("dossier invalide")
        doc = {k: str(d.get(k, "")).strip()[:2000] for k in ("title", "blood", "allergies", "treatments", "notes")}
        if not doc["title"]:
            raise ValueError("titre obligatoire")
        doc |= {"resourceType": "DocumentReference", "author": u["name"], "date": time.strftime("%Y-%m-%d")}
        r = self.net.mint(u["id"], p["id"], d["type"], doc)
        if not r["ok"]:
            raise PermissionError(r["why"])
        self.net.settle()
        return r

    # ---- hôpital ----
    def hospital_home(self, u):
        inst, now = u["inst"], int(time.time() * 1000)
        docs = []
        for x in self.acc.db["users"].values():
            if x["role"] == "doctor" and x["inst"] == inst:
                sus = self.state(lambda s: bool(s.identities.get(x["id"], {}).get("suspended")))
                docs.append({"id": x["id"], "name": x["name"], "email": x["email"], "status": x["status"],
                             "speciality": x.get("speciality", ""), "emergency": x["emergency"], "suspended": sus})
        mine = {x["id"] for x in docs}
        recs = self.state(lambda s: [{"id": k, "type": r["dtype"], "patient": r["owner"], "hash": r["hash"]}
                                     for k, r in s.records.items() if r["custodian"] == inst and "-" in k.split("/")[-1]])
        held = {r["id"] for r in recs}
        return {"site": self.site(inst), "doctors": docs, "records": recs, "now": now,
                "journal": self.journal(lambda e: e["who"] in mine or e["record"] in held, 40),
                "reputation": next(v for v in self.net.on_loop(lambda: fhir.status(self.net))["validateurs"] if v["id"] == inst)}

    def approve(self, u, d):
        x = self.acc.by_id(d["id"])
        if not x or x["role"] != "doctor" or x["inst"] != u["inst"] or x["status"] != "PENDING":
            raise ValueError("demande introuvable")
        if d["accept"]:
            self.register(x, bool(d.get("emergency")))
            x["emergency"], x["status"] = bool(d.get("emergency")), "ACTIVE"
        else:
            x["status"] = "REJECTED"
        self.acc.save()
        return {}

    # ---- comité ----
    def committee_home(self, u):
        rows = self.journal(lambda e: e["kind"] == "BREAK_GLASS" and e["ok"], 60)
        votes = self.state(lambda s: {k: list(v["reviews"]) for k, v in s.bg.items()})
        sus = self.state(lambda s: [k for k, i in s.identities.items() if i.get("suspended")])
        return {"cases": [{**r, "votes": len(votes[r["tx"]]), "voted": u["id"] in votes[r["tx"]]}
                          for r in rows if self.acc.by_id(r["doctor_id"])],
                "suspended": [{"id": k, "name": self.acc.name(k), "site": self.site(self.acc.by_id(k)["inst"])}
                              for k in sus if self.acc.by_id(k)]}

    def review(self, u, d):
        return self.tx(u["id"], "BG_REVIEW", {"bg": d["tx"], "justified": bool(d["justified"])})

    def reinstate(self, u, d):
        return self.tx("REG", "REINSTATE", {"id": d["id"]})

    # ---- vue d'ensemble ----
    def overview(self, u):
        st = self.net.on_loop(lambda: fhir.status(self.net))
        for v in st["validateurs"]:
            v["site"] = self.site(v["id"])
        users = list(self.acc.db["users"].values())
        a = self.state(lambda s: list(s.audit))
        st["totaux"] = {"patients": sum(x["role"] == "patient" for x in users),
                        "medecins": sum(x["role"] == "doctor" and x["status"] == "ACTIVE" for x in users),
                        "dossiers": self.state(lambda s: sum("-" in k.split("/")[-1] for k in s.records)),
                        "autorises": sum(e["ok"] and e["kind"] == "ACCESS" for e in a),
                        "refuses": sum(not e["ok"] for e in a),
                        "urgences": sum(e["ok"] and e["kind"] == "BREAK_GLASS" for e in a)}
        return st


    # ---- page unique (vue de démonstration) ----
    def demo_home(self, u):
        users = list(self.acc.db["users"].values())
        sus = self.state(lambda s: {k for k, i in s.identities.items() if i.get("suspended")})
        docs = [{"id": x["id"], "name": x["name"], "site": self.site(x["inst"]), "emergency": x["emergency"],
                 "status": x["status"], "suspended": x["id"] in sus} for x in users if x["role"] == "doctor" and x["status"] != "REJECTED"]
        cases = [c for c in self.committee_home(u)["cases"] if c["review"] == "A_REVOIR"]
        return {"patients": [{"id": x["id"], "name": x["name"], "phone": x.get("phone", "")} for x in users if x["role"] == "patient"],
                "doctors": docs, "cases": cases, "overview": self.overview(u), "journal": self.journal(lambda e: True, 15)}

    def demo_new(self, u, d):
        """Ajoute un patient, ou un médecin validé d'office : raccourci réservé à la démonstration."""
        role = d["role"]
        code = ("PAT-" if role == "patient" else "DR-") + secrets.token_hex(4).upper()
        data = {"email": code.lower() + "@demo.ma", "password": secrets.token_hex(12), "name": d["name"], "role": role,
                "phone": d.get("phone", ""), "inst": d.get("inst")}
        x = self.signup(data)
        if role == "doctor":
            self.demo_approve(u, {"id": x["id"], "emergency": d.get("emergency")})
        return {"id": x["id"]}

    def demo_approve(self, u, d):
        x = self.acc.by_id(d["id"])
        if not x or x["role"] != "doctor":
            raise ValueError("demande introuvable")
        return self.approve({"inst": x["inst"]}, {"id": d["id"], "accept": True, "emergency": bool(d.get("emergency"))})


DEMO_GET = {"demo/home": App.demo_home}
DEMO_POST = {"demo/new": App.demo_new, "demo/approve": App.demo_approve}
GET = {"patient/home": ("patient", App.patient_home), "doctor/home": ("doctor", App.doctor_home),
       "hospital/home": ("hospital", App.hospital_home), "committee/home": ("committee", App.committee_home),
       "overview": ("hospital committee", App.overview)}
POST = {"patient/seen": ("patient", lambda a, u, d: a.seen(u)), "patient/grant": ("patient", App.grant),
        "patient/revoke": ("patient", App.revoke), "patient/decline": ("patient", App.decline),
        "patient/read": ("patient", App.read_own),
        "doctor/search": ("doctor", lambda a, u, d: a.search(d["q"])),
        "doctor/patient": ("doctor", lambda a, u, d: a.patient_file(u, d["id"])),
        "doctor/open": ("doctor", App.open), "doctor/emergency": ("doctor", App.emergency),
        "doctor/request": ("doctor", App.request), "doctor/record": ("doctor", App.add_record),
        "hospital/approve": ("hospital", App.approve), "committee/review": ("committee", App.review),
        "committee/reinstate": ("committee", App.reinstate),
        "scenario": ("hospital committee", lambda a, u, d: ALL[d["name"]](a.net))}


class Handler(fhir.Handler):
    app, write_lock = None, threading.Lock()

    def reply(self, code, obj, ctype="application/json", cookie=None):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("" if ctype.startswith("image") else "; charset=utf-8"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(data)

    def token(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c["medchain"].value if "medchain" in c else ""

    def user(self):
        return self.app.acc.user(self.token())

    def guard(self):
        """Refuse les autres noms d'hôte (DNS rebinding)."""
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            raise PermissionError("hôte refusé")

    def fhir_identity(self):
        """L'API FHIR prend l'identité de la session, jamais celle d'un en-tête envoyé par le client."""
        u = self.user()
        if not u or u["role"] not in ("patient", "doctor") or u["status"] != "ACTIVE":
            raise PermissionError("connexion requise")
        for h, role in (("X-Patient", "patient"), ("X-Practitioner", "doctor")):
            del self.headers[h]
            self.headers[h] = u["id"] if u["role"] == role else ""

    def call(self, table, name, *args):
        demo = {**DEMO_GET, **DEMO_POST}.get(name) if self.app.demo else None
        if name not in table and not demo:
            return self.reply(404, {"error": "page inconnue"})
        u = self.user()
        if not u:
            return self.reply(401, {"error": "connexion requise"})
        if demo:
            return self.reply(200, demo(self.app, u, *args))
        roles, fn = table[name]
        act = self.headers.get("X-Act-As")
        if act and self.app.demo:       # page unique : une session agit pour chaque rôle, les règles restent
            u = self.app.acc.by_id(act) or u
        if u["role"] not in roles.split() or u["status"] != "ACTIVE":
            raise PermissionError("rôle non autorisé")
        self.reply(200, fn(self.app, u, *args))

    def run(self, fn):
        try:
            self.guard()
            fn()
        except PermissionError as e:
            self.reply(403, {"error": str(e)})
        except (KeyError, ValueError, TypeError) as e:
            self.reply(400, {"error": str(e) if isinstance(e, ValueError) else "requête invalide"})
        except TimeoutError as e:
            self.reply(504, {"error": str(e)})

    def _get(self):
        path = urlparse(self.path).path
        if path in FILES:
            name, ctype = FILES[path]
            with open(os.path.join(STATIC, name), "rb") as f:
                return self.reply(200, f.read(), ctype)
        if path == "/app/me":
            u = self.user()
            return self.reply(200, {"user": self.app.me(u) if u else None,
                                    "demo": self.app.demo, "sites": [self.app.site(i) for i in CARE_SITES]})
        if path.startswith("/app/"):
            return self.call(GET, path[5:])
        if path.startswith("/fhir/"):
            self.fhir_identity()
            return super()._get()
        self.reply(404, {"error": "page inconnue"})

    def _post(self):
        path = urlparse(self.path).path
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise ValueError("JSON attendu")
        if path.startswith("/fhir/"):
            self.fhir_identity()
            return super()._post()
        d = self.body()
        if path in ("/app/login", "/app/signup"):
            u = self.app.acc.login(str(d["email"]), str(d["password"])) if path == "/app/login" else self.app.signup(d)
            c = f"medchain={self.app.acc.open_session(u)}; HttpOnly; SameSite=Strict; Path=/"
            return self.reply(200, self.app.me(u), cookie=c)
        if path == "/app/logout":
            self.app.acc.sessions.pop(self.token(), None)
            return self.reply(200, {}, cookie="medchain=; Max-Age=0; Path=/")
        if path.startswith("/app/"):
            return self.call(POST, path[5:], d)
        self.reply(404, {"error": "page inconnue"})


def serve(app, port):
    Handler.app, Handler.net = app, app.net
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--data", default="data_app", help="dossier où tout est conservé")
    a.add_argument("--reset", action="store_true", help="efface ce dossier et recommence")
    a.add_argument("--sans-malveillant", action="store_true", help="aucun établissement malveillant simulé")
    a.add_argument("--separate", action="store_true", help="un espace séparé par rôle, sans page unique")
    a.add_argument("--sans-navigateur", action="store_true")
    a = a.parse_args()
    marker = os.path.join(a.data, "genesis.json")
    if a.reset and os.path.isdir(a.data):
        if not os.path.exists(marker):
            raise SystemExit(f"{a.data} n'est pas un dossier MedChain : rien n'a été effacé")
        shutil.rmtree(a.data)
    print("Starting the 7 hospitals...", flush=True)
    net = LocalNetwork(7, a.data, None if a.sans_malveillant else {"E05": "equivocate"}).start()
    app = App(net, a.data, demo=not a.separate)
    srv, url = serve(app, a.port), f"http://127.0.0.1:{a.port}"
    print(f"MEDICALchain is ready: {url}\nPress Ctrl + C to stop.", flush=True)
    if not a.sans_navigateur:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        net.stop()


if __name__ == "__main__":
    main()
