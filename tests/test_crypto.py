import random
import pytest
from cryptography.exceptions import InvalidTag
from medchain.crypto import envelope, pseudonym, shamir, zkp
from medchain.crypto.primitives import KeyPair, merkle_root, verify


def test_signature():
    k = KeyPair()
    s = k.sign({"a": 1})
    assert verify(k.pub, {"a": 1}, s) and not verify(k.pub, {"a": 2}, s) and not verify(k.pub, {"a": 1}, "zz")


def test_merkle_sensible_a_l_ordre_et_au_doublon():
    assert merkle_root(["a", "b", "c"]) != merkle_root(["b", "a", "c"])
    assert merkle_root(["a", "b", "c"]) != merkle_root(["a", "b", "c", "c"])


def test_shamir_seuil():
    s = bytes(range(32))
    parts = shamir.split(s, 4, 10)
    for _ in range(5):
        assert shamir.combine(random.sample(parts, 4)) == s
    with pytest.raises(ValueError):
        shamir.combine(parts[:3])


def test_enveloppe_liee_au_dossier():
    k, blob = envelope.encrypt("résultat".encode(), b"dossier-1")
    assert envelope.decrypt(k, blob, b"dossier-1").decode() == "résultat"
    with pytest.raises(InvalidTag):
        envelope.decrypt(k, blob, b"dossier-2")
    b = envelope.BoxKey()
    assert b.open(envelope.seal(b.pub, b"part")) == b"part"
    with pytest.raises(InvalidTag):
        envelope.BoxKey().open(envelope.seal(b.pub, b"part"))


def test_zkp_appartenance():
    C, r = zkp.commit(3)
    pr = zkp.prove(3, r, [1, 2, 3], "req-1")
    assert zkp.check(C, [1, 2, 3], pr, "req-1")
    assert not zkp.check(C, [1, 2, 3], pr, "req-2")      # preuve liée à la requête
    assert not zkp.check(C, [1, 2, 4], pr, "req-1")
    assert not zkp.check(zkp.commit(5)[0], [1, 2, 3], pr, "req-1")
    with pytest.raises(ValueError):
        zkp.prove(5, r, [1, 2, 3], "x")
    pr["z"][0] += 1
    assert not zkp.check(C, [1, 2, 3], pr, "req-1")


def test_pseudonymes():
    s = b"secret-patient"
    a, b = pseudonym.pseudonym(s, "E00"), pseudonym.pseudonym(s, "E01")
    assert a != b and a == pseudonym.pseudonym(s, "E00")
    ka, kb = KeyPair(), KeyPair()
    att = pseudonym.link_attestation(ka, kb, a, b, "CARE", 100)
    assert pseudonym.check_link(att, ka.pub, kb.pub, 50)
    assert not pseudonym.check_link(att, ka.pub, kb.pub, 100)
    assert not pseudonym.check_link({**att, "purpose": "RESEARCH"}, ka.pub, kb.pub, 50)
