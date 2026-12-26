"""Machine à états déterministe : identités, dossiers (ERC-721), consentements (ERC-20),
accès, bris de glace, audit, réputation. Miroir Python de la logique des contrats Solidity."""
import copy
from ..consensus import reputation as rep
from ..core.types import block_hash
from ..crypto.primitives import hobj, sha

PURPOSES = ("CARE", "RESEARCH", "ADMIN")
DTYPES = ("admin", "research_anon", "imaging", "clinical", "genetic")
ACCESS_TTL = 900_000        # durée de l'autorisation temporaire (ms)
BG_TTL = 3_600_000
BG_REVIEW_DEADLINE = 72 * 3_600_000
BG_REVIEWERS = 2
DENIED_LIMIT = 5            # refus avant suspension automatique du praticien
ALERT_WINDOW, ALERT_UP, ALERT_DOWN, ALERT_MIN = 10, 10, 3, 5   # blocs, %, %, refus
ALERT_HOLD = 20             # durée minimale d'une alerte, en blocs


SUSPENDED = "praticien suspendu"


class Denied(Exception):
    pass


class State:
    def __init__(self, genesis: dict, static_weights=False, hysteresis=True):
        self.static, self.hysteresis = static_weights, hysteresis
        self.height = 0
        self.last_hash = hobj(genesis)
        self.last_ts = genesis["ts"]
        self.last_mode = "ROUTINE"
        self.digest = sha(b"genesis")
        self.identities = copy.deepcopy(genesis["identities"])
        self.records = copy.deepcopy(genesis.get("records", {}))
        self.consents = copy.deepcopy(genesis.get("consents", {}))
        self.validators = {i: rep.new_validator(v["pub"], v["cat"], 0, v.get("cert", 10**9))
                           for i, v in genesis["validators"].items()}
        self.seen, self.grants, self.denied = set(), {}, {}
        self.bg, self.audit, self.notifications = {}, [], []
        self.audit_head = sha(b"audit")
        self.alert, self.alert_since, self.alert_log, self._win = False, 0, [], []
        self.slashed_keys = set()
        self.slash_log = []
        self.prev_vals = None
        self._vals = None

    # ---- ensemble de validateurs pour la hauteur suivante ----
    def valset(self) -> dict:
        if self._vals is None:
            h = self.height + 1
            self._vals = {}
            for i in sorted(self.validators):
                w = rep.weight(self.validators[i], h, self.static)
                if w > 0:
                    v = self.validators[i]
                    self._vals[i] = (w, v["cat"], v["pub"], self.static or h > v["cool"])
        return self._vals

    def pub_of(self, who):
        ident = self.identities.get(who)
        return ident["pub"] if ident else None

    # ---- application d'un bloc déjà validé ----
    def apply_block(self, block, leaders_failed=()) -> list:
        h = block["header"]
        self.prev_vals = self.valset()
        self.last_mode = h["mode"]
        self.height, now = h["height"], h["ts"]
        receipts = []
        for ev in block["evidence"]:
            v = self.validators.get(ev["who"])
            key = (ev["who"], ev["h"], ev["v"], ev["phase"])
            if v and key not in self.slashed_keys:
                self.slashed_keys.add(key)
                if v["jail"] <= self.height:
                    rep.slash(v, self.height)
                    self.slash_log.append((self.height, ev["who"]))
        denied = access = 0
        for tx in block["txs"]:
            self.seen.add(tx["id"])
            try:
                ok, why = True, getattr(self, "_do_" + tx["kind"].lower())(tx["from"], tx["data"], now, tx)
            except Denied as e:
                ok, why = False, str(e)
            except (KeyError, TypeError, ValueError, AttributeError):
                ok, why = False, "transaction invalide"
            if tx["kind"] in ("ACCESS", "BREAK_GLASS"):
                access += 1
                denied += not ok and why != SUSPENDED     # un praticien suspendu est déjà contenu
                self._log(tx, now, ok, why)
            receipts.append((tx["id"], ok, why or ""))
        self._bg_deadlines(now)
        rep.on_block(self.validators, self.height, h["proposer"],
                     (block["last_commit"] or {}).get("sigs", {}), leaders_failed)
        self._alert(denied, access)
        self.last_hash, self.last_ts, self._vals = block_hash(block), now, None
        reps = {i: rep.weight(v, self.height) for i, v in self.validators.items()}
        self.digest = hobj([self.digest, receipts, reps, self.audit_head, self.alert])
        return receipts

    def _alert(self, denied, access):
        """Escalade du réseau si les refus d'accès explosent ; hystérésis pour éviter l'oscillation."""
        self._win = (self._win + [(denied, access)])[-ALERT_WINDOW:]
        d, a = sum(x for x, _ in self._win), sum(x for _, x in self._win)
        up = d >= ALERT_MIN and 100 * d >= ALERT_UP * a
        if self.hysteresis:
            down = 100 * d <= ALERT_DOWN * a and self.height - self.alert_since >= ALERT_HOLD
        else:
            down = not up
        if (up and not self.alert) or (down and self.alert):
            self.alert, self.alert_since = not self.alert, self.height
            self.alert_log.append((self.height, self.alert))

    def _log(self, tx, now, ok, why):
        e = {"h": self.height, "ts": now, "who": tx["from"], "record": tx["data"].get("record"),
             "kind": tx["kind"], "purpose": tx["data"].get("purpose"), "ok": ok, "why": why or "",
             "level": "RENFORCE" if tx["kind"] == "BREAK_GLASS" else "NORMAL", "tx": tx["id"]}
        self.audit_head = hobj([self.audit_head, e])
        self.audit.append(e)

    def _notify(self, to, msg):
        self.notifications.append({"to": to, "h": self.height, "msg": msg})

    # ---- contrôles ----
    def _role(self, who, *roles):
        i = self.identities.get(who)
        if not i or i["role"] not in roles:
            raise Denied("rôle non autorisé")
        return i

    def _practitioner(self, who):
        i = self._role(who, "PRACTITIONER")
        if i.get("suspended"):
            raise Denied(SUSPENDED)
        return i

    def can_break_glass(self, tx) -> bool:
        i, d = self.identities.get(tx["from"]), tx["data"]
        return bool(i and i["role"] == "PRACTITIONER" and not i.get("suspended") and i.get("emergency")
                    and d.get("record") in self.records and d.get("reason"))

    def _record(self, d):
        r = self.records.get(d["record"])
        if not r:
            raise Denied("dossier inconnu")
        return r

    # ---- administration (régulateur) ----
    def _do_register(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        if d["id"] in self.identities or d["role"] not in ("PATIENT", "PRACTITIONER"):
            raise Denied("identité refusée")
        self.identities[d["id"]] = {"role": d["role"], "pub": str(d["pub"]), "inst": d.get("inst"),
                                    "emergency": bool(d.get("emergency"))}

    def _do_reinstate(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        self.identities[d["id"]]["suspended"] = False
        self.denied.pop(d["id"], None)

    def _do_val_join(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        if d["id"] in self.validators:
            raise Denied("validateur déjà présent")
        self.validators[d["id"]] = rep.new_validator(str(d["pub"]), str(d["cat"]), self.height, 10**9)

    def _do_val_leave(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        if len(self.validators) <= 4:
            raise Denied("minimum de 4 validateurs")
        del self.validators[d["id"]]

    def _do_cert(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        self.validators[d["id"]]["cert"] = int(d["until"])

    def _do_incident(self, who, d, now, tx):
        self._role(who, "REGULATOR")
        rep.incident(self.validators[d["id"]], min(3, max(1, int(d.get("severity", 1)))))

    # ---- métier ----
    def _do_admin(self, who, d, now, tx):
        self._practitioner(who)

    def _do_record_mint(self, who, d, now, tx):
        i = self._practitioner(who)
        if d["record"] in self.records or d["dtype"] not in DTYPES:
            raise Denied("dossier refusé")
        self._role(d["owner"], "PATIENT")
        self.records[d["record"]] = {"owner": d["owner"], "dtype": d["dtype"], "hash": str(d["hash"]),
                                     "cid": str(d["cid"]), "custodian": i["inst"]}

    def _do_consent_grant(self, who, d, now, tx):
        if self._record(d)["owner"] != who:
            raise Denied("seul le patient peut consentir")
        purposes = sorted(set(d["purposes"]) & set(PURPOSES))
        uses, expiry = int(d["uses"]), int(d["expiry"])
        if not purposes or uses <= 0 or expiry <= now:
            raise Denied("consentement vide ou expiré")
        self._role(d["to"], "PRACTITIONER")
        self.consents[d["record"] + "|" + d["to"]] = {"purposes": purposes, "expiry": expiry, "uses": uses}

    def _do_consent_revoke(self, who, d, now, tx):
        if self._record(d)["owner"] != who:
            raise Denied("seul le patient peut révoquer")
        k = d["record"] + "|" + d["to"]
        if k not in self.consents:
            raise Denied("aucun consentement actif")
        del self.consents[k]
        self.grants.pop(k, None)     # l'autorisation temporaire en cours tombe aussi

    def _do_access(self, who, d, now, tx):
        self._practitioner(who)
        rec, k = self._record(d), d["record"] + "|" + who
        c = self.consents.get(k)
        why = ("aucun consentement" if not c else "consentement expiré" if now >= c["expiry"]
               else "finalité non autorisée" if d["purpose"] not in c["purposes"]
               else "quota épuisé" if c["uses"] <= 0 else None)
        if why:
            self._deny(who, why)
        c["uses"] -= 1
        self.grants[k] = now + ACCESS_TTL
        return rec["dtype"]

    def _deny(self, who, why):
        n = self.denied[who] = self.denied.get(who, 0) + 1
        i = self.identities[who]
        if n >= DENIED_LIMIT and not i.get("suspended"):
            i["suspended"] = True
            self._notify("REGULATOR", f"{who} suspendu après {n} refus")
            if i["inst"] in self.validators:
                rep.incident(self.validators[i["inst"]])
        raise Denied(why)

    def _do_break_glass(self, who, d, now, tx):
        if not self.can_break_glass(tx):
            self._practitioner(who)
            self._deny(who, "urgence non recevable")
        rec = self._record(d)
        self.grants[d["record"] + "|" + who] = now + BG_TTL
        self.bg[tx["id"]] = {"who": who, "record": d["record"], "ts": now, "reviews": {}, "status": "A_REVOIR"}
        for to in (rec["owner"], rec["custodian"], self.identities[who]["inst"], "REGULATOR"):
            self._notify(to, f"bris de glace par {who} sur {d['record']}")
        return "audit renforcé"

    def _do_bg_review(self, who, d, now, tx):
        i, b = self._role(who, "REVIEWER", "REGULATOR"), self.bg[d["bg"]]
        if b["status"] != "A_REVOIR":
            raise Denied("revue close")
        if i.get("inst") and i["inst"] == self.identities[b["who"]]["inst"]:
            raise Denied("conflit d'intérêts")
        if who in b["reviews"]:
            raise Denied("déjà voté")
        b["reviews"][who] = bool(d["justified"])
        votes = list(b["reviews"].values())
        if votes.count(True) >= BG_REVIEWERS:
            b["status"] = "JUSTIFIE"
        elif votes.count(False) >= BG_REVIEWERS:
            self._bg_abuse(b, "ABUSIF")

    def _bg_abuse(self, b, status):
        b["status"] = status
        self.grants.pop(b["record"] + "|" + b["who"], None)
        i = self.identities[b["who"]]
        i["suspended"] = True
        if i["inst"] in self.validators:
            rep.incident(self.validators[i["inst"]], 2)

    def _bg_deadlines(self, now):
        for b in self.bg.values():
            if b["status"] == "A_REVOIR" and now > b["ts"] + BG_REVIEW_DEADLINE:
                self._bg_abuse(b, "NON_REVU")

    # ---- lecture ----
    def has_grant(self, who, record, now) -> bool:
        i = self.identities.get(who, {})
        return not i.get("suspended") and self.grants.get(record + "|" + who, 0) > now

    def audit_for_patient(self, patient) -> list:
        return [e for e in self.audit if e["record"] in self.records and self.records[e["record"]]["owner"] == patient]
