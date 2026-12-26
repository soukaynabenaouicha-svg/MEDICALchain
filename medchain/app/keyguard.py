"""Déchiffrement conditionnel : chaque établissement garde une part de la clé d'un dossier et ne
la remet que si SA copie de la chaîne montre une autorisation valide, ou sur certificat de
pré-autorisation d'urgence. Seuil t = floor(n/3)+1 : la minorité byzantine ne suffit pas."""
import json
import os
from ..consensus.policy import exceeds_third
from ..crypto import envelope, shamir
from ..crypto.primitives import verify


def threshold(n):
    return n // 3 + 1


class KeyGuard:
    def __init__(self, engine, path=None):
        self.engine, self.shares, self.path = engine, {}, path
        if path and os.path.exists(path):       # les parts survivent à un redémarrage
            with open(path) as f:
                for line in f:
                    record, x, y = json.loads(line)
                    self.shares[record] = (x, int(y, 16))

    def store(self, record, share):
        if record in self.shares:
            return
        self.shares[record] = share
        if self.path:
            with open(self.path, "a") as f:
                f.write(json.dumps([record, share[0], hex(share[1])]) + "\n")

    def release(self, req, sig, cert=None):
        """req = {who, record, box} signé par le praticien ; renvoie la part scellée ou None."""
        st, who, record = self.engine.state, req["who"], req["record"]
        pub = st.pub_of(who)
        if not pub or not verify(pub, ["release", req], sig) or record not in self.shares:
            return None
        rec = st.records.get(record)
        # Le patient lit toujours ses propres dossiers ; les autres doivent être autorisés.
        ok = bool(rec and rec["owner"] == who) or st.has_grant(who, record, int(self.engine.env.now() * 1000))
        if not ok and cert:
            ok = self._cert_ok(cert, who, record)
        if not ok:
            return None
        x, y = self.shares[record]
        return envelope.seal(bytes.fromhex(req["box"]), x.to_bytes(2, "big") + y.to_bytes(66, "big"))

    def _cert_ok(self, cert, who, record):
        tx, st = cert["tx"], self.engine.state
        from ..core.types import tx_signed_by, tx_wellformed
        now = int(self.engine.env.now() * 1000)
        # Une fois la transaction exécutée, seul l'état de la chaîne fait foi (revue, suspension).
        if (tx["kind"] != "BREAK_GLASS" or tx["from"] != who or tx["data"].get("record") != record
                or not tx_wellformed(tx) or not tx_signed_by(tx, st.pub_of(who))
                or tx["id"] in st.seen or abs(now - tx["ts"]) > 60_000 or not st.can_break_glass(tx)):
            return False
        vals = st.valset()
        good = [i for i, s in cert["sigs"].items() if i in vals and verify(vals[i][2], ["preauth", tx["id"]], s)]
        return exceeds_third(good, vals)


def open_record(shares_sealed, box, t, blob, record):
    parts = []
    for s in shares_sealed:
        if s:
            raw = box.open(s)
            parts.append((int.from_bytes(raw[:2], "big"), int.from_bytes(raw[2:], "big")))
    if len(parts) < t:
        raise PermissionError(f"{len(parts)} part(s) de clé obtenue(s), {t} nécessaires")
    return envelope.decrypt(shamir.combine(parts[:t]), blob, record.encode())
