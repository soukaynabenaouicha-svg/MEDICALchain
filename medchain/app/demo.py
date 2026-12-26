"""Démonstration en ligne de commande : python -m medchain.app.demo [scénario]"""
import sys
import tempfile
from .network import LocalNetwork
from .scenarios import ALL


def main():
    names = sys.argv[1:] or list(ALL)
    if any(x not in ALL for x in names):
        sys.exit("scénarios : " + ", ".join(ALL))
    bad = 0
    with tempfile.TemporaryDirectory() as d:
        net = LocalNetwork(7, d, {"E05": "equivocate"}).start()
        try:
            for name in names:
                print(f"\n=== {name.upper()} ===")
                for s in ALL[name](net):
                    bad += not s["ok"]
                    print(f"  [{'OK' if s['ok'] else 'ECHEC'}] {s['etape']} : {s['detail']}")
        finally:
            net.stop()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
